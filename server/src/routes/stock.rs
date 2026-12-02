//! Stock & inventory: levels, receiving, adjustments, stock counts, barcode
//! items, movement history and the stock position report. All changes go
//! through `inventory::apply` (ledger + locked projection).

use axum::extract::{Path, Query, State};
use axum::routing::{get, post};
use axum::{Json, Router};
use chrono::{DateTime, NaiveDate, Utc};
use rust_decimal::Decimal;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::PgConnection;
use uuid::Uuid;

use super::{like, Counted, Outcome, Page, Paged, Period};
use crate::audit::{self, Entry};
use crate::auth::Ctx;
use crate::error::{bad, rule, AppError, AppResult, refused};
use crate::inventory::{self, Check, Movement};
use crate::notify::{self, Note};
use crate::routes::approvals::ApprovalRow;
use crate::settings::{self, BarcodeRequirement, QuantityEntry, TenantSettings, Valuation};
use crate::state::AppState;
use crate::util::local_range;
use crate::workflow;

pub fn routes() -> Router<AppState> {
    Router::new()
        .route("/stock", get(levels))
        .route("/stock/availability/{product_id}", get(availability))
        .route("/stock/receive", post(receive))
        .route("/stock/receive/batch", post(receive_batch))
        .route("/stock/movements", get(movements))
        .route("/stock/items", get(items))
        .route("/stock/barcode/{code}", get(barcode_history))
        .route("/stock/items/{id}/history", get(item_history))
        .route("/stock/adjustments", get(list_adjustments).post(create_adjustment))
        .route("/stock/count", post(stock_count))
        .route("/stock/count/compare", post(count_compare))
        .route("/stock/count/pending", get(count_pending))
        .route("/stock/receive/pending", get(receive_pending))
        .route("/stock/barcodes/{product_id}", get(barcode_stock))
        .route("/stock/barcode-reconciliation", get(barcode_reconciliation))
        .route("/stock/receive/pending/{id}/notify", post(receive_pending_notify))
        .route("/stock/position", get(position))
}

// ───────────────────────────── Levels ─────────────────────────────

#[derive(Serialize, sqlx::FromRow)]
pub struct LevelRow {
    pub product_id: Uuid,
    pub code: String,
    pub name: String,
    pub nickname: String,
    pub category_name: Option<String>,
    pub track_items: bool,
    pub is_active: bool,
    /// Roadmap 131: None = no selling price set yet.
    pub marked_price: Option<Decimal>,
    pub cost_price: Option<Decimal>,
    pub on_hand: i32,
    pub reserved: i32,
    pub available: i32,
    pub low_threshold: i32,
    /// None when valued at cost and costs are hidden from this user.
    pub value: Option<Decimal>,
    pub primary_photo_id: Option<Uuid>,
    /// Roadmap 98: the product has a product-level barcode (stock takes may require counting it by barcode).
    pub has_barcode: bool,
    /// Roadmap 176: with *All accessible branches*, the branches holding it (name, on hand, available).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub branches: Option<Value>,
}

#[derive(Deserialize)]
struct LevelQuery {
    q: Option<String>,
    category_id: Option<Uuid>,
    branch_id: Option<Uuid>,
    /// Roadmap 176: every branch the person may see, added up (`branch_id` is then ignored).
    all: Option<bool>,
    /// in | low | out | all
    status: Option<String>,
    /// Roadmap 200: inactive products are left out of stock searches and listings unless asked for.
    #[serde(default, deserialize_with = "super::de::opt_bool")]
    include_inactive: Option<bool>,
    #[serde(flatten)]
    page: Page,
}

/// The unit value of stock at `branch` (an SQL expression): cost, or the selling price at that branch (roadmap 176).
fn value_expr(v: Valuation, branch: &str) -> String {
    match v {
        Valuation::Cost => format!("COALESCE(p.cost_price, effective_price(p.id, {branch}, p.marked_price))"),
        Valuation::Selling => format!("effective_price(p.id, {branch}, p.marked_price)"),
    }
}

async fn levels(State(state): State<AppState>, ctx: Ctx, Query(q): Query<LevelQuery>) -> AppResult<Json<Paged<LevelRow>>> {
    ctx.require("stock.view")?;
    // Roadmap 176: one branch (default: the Current Branch) or every branch the person may see, added up. Filtering only
    // changes what is shown — never the branch stock is received, adjusted or transferred at.
    let all = q.all.unwrap_or(false);
    let branches = if all { ctx.branch_ids.clone() } else { vec![ctx.branch_or_current(q.branch_id)?] };
    let mut conn = state.db.acquire().await?;
    let s = settings::load(&mut conn, ctx.tenant_id).await?;
    let price = value_expr(s.stock.valuation, "sl.branch_id");
    let mut rows: Vec<Counted<LevelRow>> = sqlx::query_as(&format!(
        "WITH lv AS (
             SELECT sl.product_id, SUM(sl.on_hand)::int AS on_hand, SUM(sl.reserved)::int AS reserved,
                    SUM(GREATEST(sl.on_hand,0) * {price}) AS value,
                    jsonb_agg(jsonb_build_object('branch_id', b.id, 'branch_name', b.name, 'on_hand', sl.on_hand,
                              'available', sl.on_hand - sl.reserved) ORDER BY b.created_at)
                        FILTER (WHERE sl.on_hand <> 0 OR sl.reserved <> 0) AS branches
             FROM stock_levels sl JOIN products p ON p.id = sl.product_id JOIN branches b ON b.id = sl.branch_id
             WHERE sl.tenant_id = $1 AND sl.branch_id = ANY($2)
             GROUP BY sl.product_id)
         SELECT COUNT(*) OVER() AS total_count, p.id AS product_id, p.code, p.name, p.nickname, c.name AS category_name,
                p.track_items, p.is_active,
                CASE WHEN cardinality($2::uuid[]) = 1 THEN effective_price(p.id, ($2::uuid[])[1], p.marked_price) ELSE p.marked_price END AS marked_price,
                p.cost_price,
                COALESCE(lv.on_hand,0) AS on_hand, COALESCE(lv.reserved,0) AS reserved,
                COALESCE(lv.on_hand,0) - COALESCE(lv.reserved,0) AS available,
                COALESCE(p.low_stock_threshold, $4) AS low_threshold,
                COALESCE(lv.value, 0)::numeric(14,2) AS value,
                (SELECT ph.id FROM product_photos ph WHERE ph.product_id = p.id ORDER BY ph.is_primary DESC, ph.sort_order LIMIT 1) AS primary_photo_id,
                p.barcode IS NOT NULL AS has_barcode,
                CASE WHEN $9 THEN COALESCE(lv.branches, '[]'::jsonb) END AS branches
         FROM products p
         LEFT JOIN categories c ON c.id = p.category_id
         LEFT JOIN lv ON lv.product_id = p.id
         WHERE p.tenant_id = $1 AND (p.is_active OR $10)
           AND (p.all_branches OR EXISTS (SELECT 1 FROM product_branches pb WHERE pb.product_id = p.id AND pb.branch_id = ANY($2)))
           AND ($3::text IS NULL OR p.name ILIKE $3 OR p.code ILIKE $3 OR p.nickname ILIKE $3 OR p.barcode ILIKE $3)
           AND ($5::uuid IS NULL OR p.category_id = $5)
           AND (CASE $6
                  WHEN 'out' THEN COALESCE(lv.on_hand,0) - COALESCE(lv.reserved,0) <= 0
                  WHEN 'low' THEN COALESCE(lv.on_hand,0) - COALESCE(lv.reserved,0) > 0
                              AND COALESCE(lv.on_hand,0) - COALESCE(lv.reserved,0) <= COALESCE(p.low_stock_threshold, $4)
                  WHEN 'in' THEN COALESCE(lv.on_hand,0) - COALESCE(lv.reserved,0) > 0
                  ELSE true END)
         ORDER BY p.is_active DESC, p.name LIMIT $7 OFFSET $8"
    ))
    .bind(ctx.tenant_id)
    .bind(&branches)
    .bind(like(&q.q))
    .bind(s.stock.low_stock_threshold)
    .bind(q.category_id)
    .bind(q.status.as_deref().unwrap_or("all"))
    .bind(q.page.limit())
    .bind(q.page.offset())
    .bind(all)
    .bind(q.include_inactive.unwrap_or(false))
    .fetch_all(&mut *conn)
    .await?;
    if super::costs_hidden(&mut conn, &ctx).await? {
        let by_cost = s.stock.valuation == Valuation::Cost;
        for r in rows.iter_mut() {
            r.row.cost_price = None;
            if by_cost {
                r.row.value = None;
            }
        }
    }
    Ok(Json(rows.into()))
}

/// Cross-branch visibility: available stock per branch, Current Branch first.
async fn availability(State(state): State<AppState>, ctx: Ctx, Path(product_id): Path<Uuid>) -> AppResult<Json<Vec<Value>>> {
    ctx.require_any(&["stock.view", "sales.create"])?;
    let rows: Vec<(Uuid, String, i32, i32)> = sqlx::query_as(
        "SELECT b.id, b.name, COALESCE(sl.on_hand,0), COALESCE(sl.reserved,0)
         FROM branches b
         JOIN products p ON p.id = $2 AND p.tenant_id = $1
         LEFT JOIN stock_levels sl ON sl.branch_id = b.id AND sl.product_id = p.id
         WHERE b.tenant_id = $1 AND b.is_active
           AND (p.all_branches OR EXISTS (SELECT 1 FROM product_branches pb WHERE pb.product_id = p.id AND pb.branch_id = b.id))
         ORDER BY (b.id = $3) DESC, b.name",
    )
    .bind(ctx.tenant_id)
    .bind(product_id)
    .bind(ctx.branch_id)
    .fetch_all(&state.db)
    .await?;
    Ok(Json(
        rows.into_iter()
            .map(|(id, name, on_hand, reserved)| {
                json!({ "branch_id": id, "branch_name": name, "available": (on_hand - reserved).max(0), "on_hand": on_hand,
                        "is_current": id == ctx.branch_id, "accessible": ctx.has_branch(id) })
            })
            .collect(),
    ))
}

// ───────────────────────────── Receive stock ─────────────────────────────

#[derive(Deserialize, Serialize, Clone)]
pub struct ReceiveBody {
    pub product_id: Uuid,
    pub branch_id: Option<Uuid>,
    pub quantity: i32,
    #[serde(default)]
    pub barcodes: Vec<String>,
    pub cost_price: Option<Decimal>,
    pub marked_price: Option<Decimal>,
    pub max_discount: Option<Decimal>,
    pub supplier_id: Option<Uuid>,
    #[serde(default)]
    pub reference: String,
    pub date_received: Option<NaiveDate>,
    #[serde(default)]
    pub activate: bool,
    /// "received" (default) or "opening" for first-time stock loads.
    pub kind: Option<String>,
    /// Roadmap 135: for barcodes S'Shop generated — the labels are on the items (and were scanned to verify them).
    #[serde(default)]
    pub labels_attached: bool,
    #[serde(default)]
    pub labels_verified: bool,
    /// Roadmap 137: how each scanned barcode arrived (same order as `barcodes`): scanner | camera | manual.
    #[serde(default)]
    pub barcode_sources: Vec<String>,
    /// Roadmap 173: a shared-barcode product received under several of its barcodes — units per barcode (they add up to
    /// `quantity`, and are noted on the movement).
    #[serde(default)]
    pub barcode_counts: std::collections::BTreeMap<String, i32>,
    /// Roadmap 197: new shared barcodes the person confirmed for this product (*Add barcode & continue*) — registered
    /// only when the receipt is posted (or finally approved); a refused or rejected receipt registers nothing.
    #[serde(default)]
    pub add_barcodes: Vec<String>,
    /// Roadmap 176: set by the server (never taken from the client) when the receipt changes the selling price —
    /// `branch` (the receiving branch's own price: it has one, or the business has several branches) or `default`.
    #[serde(default)]
    pub price_scope: Option<String>,
}

#[derive(sqlx::FromRow)]
struct ProductInfo {
    name: String,
    barcode: Option<String>,
    track_items: bool,
    is_active: bool,
    marked_price: Option<Decimal>,
    cost_price: Option<Decimal>,
}

async fn product_info(conn: &mut PgConnection, tenant_id: Uuid, id: Uuid) -> AppResult<ProductInfo> {
    sqlx::query_as("SELECT name, barcode, track_items, is_active, marked_price, cost_price FROM products WHERE id=$1 AND tenant_id=$2")
        .bind(id)
        .bind(tenant_id)
        .fetch_optional(&mut *conn)
        .await?
        .ok_or(AppError::NotFound("Product"))
}

/// Validates a receipt against settings; normalises barcodes. Shared by request and approval execution.
/// A receipt checked and recorded inside the caller's transaction, without its own approval (onboarding imports,
/// approved as a batch). The same rules as Stock → Receive stock.
pub async fn receive_in_tx(conn: &mut PgConnection, ctx: &Ctx, s: &TenantSettings, b: &mut ReceiveBody) -> AppResult<Value> {
    let p = product_info(conn, ctx.tenant_id, b.product_id).await?;
    check_receipt(conn, ctx, s, b, &p).await?;
    execute_receipt(conn, ctx, b, None).await
}

async fn check_receipt(conn: &mut PgConnection, ctx: &Ctx, s: &TenantSettings, b: &mut ReceiveBody, p: &ProductInfo) -> AppResult<()> {
    // Roadmap 121: stock is never received into a closed period.
    s.books.check(b.date_received.unwrap_or_else(|| ctx.today()), "stock received")?;
    if b.quantity <= 0 {
        return Err(bad("Quantity must be at least 1"));
    }
    if s.stock.quantity_entry == QuantityEntry::Locked && b.quantity != 1 {
        return Err(rule("Quantity entry is locked: capture each item individually"));
    }
    b.barcodes = b.barcodes.iter().map(|c| c.trim().to_string()).filter(|c| !c.is_empty()).collect();
    if s.stock.barcode_requirement == BarcodeRequirement::Disabled {
        b.barcodes.clear();
    }
    for c in &b.barcodes {
        crate::util::clean_barcode(c)?;
    }
    if p.track_items {
        if b.barcodes.len() != b.quantity as usize {
            return Err(rule(format!("Scan one barcode per item: {} scanned for {} item(s)", b.barcodes.len(), b.quantity)));
        }
        let mut sorted = b.barcodes.clone();
        sorted.sort();
        sorted.dedup();
        if sorted.len() != b.barcodes.len() {
            return Err(rule("The same barcode was scanned twice"));
        }
        let taken: Vec<String> = sqlx::query_scalar(
            "SELECT barcode FROM stock_items WHERE tenant_id=$1 AND barcode = ANY($2) AND status IN ('in_stock','reserved','in_transit')
             UNION SELECT barcode FROM products WHERE tenant_id=$1 AND barcode = ANY($2)",
        )
        .bind(ctx.tenant_id)
        .bind(&b.barcodes)
        .fetch_all(&mut *conn)
        .await?;
        if !taken.is_empty() {
            return Err(rule(format!("Barcode already in use: {}", taken.join(", "))));
        }
        // Roadmap 133: never a code issued to another business or product, and never one used on an item before.
        super::barcodes::check_new_item_codes(conn, ctx.tenant_id, b.product_id, &b.barcodes).await?;
    } else {
        // Roadmap 173: one product may have several shared barcodes. Each scanned code must be one of them — except a
        // product with none yet, whose first code becomes its main barcode. A code of another product is refused.
        let scanned = b.barcodes.first();
        if s.stock.barcode_requirement == BarcodeRequirement::Required && scanned.is_none() && p.barcode.is_none() {
            return Err(rule("A barcode is required for this product"));
        }
        for (i, code) in b.barcodes.iter().enumerate() {
            if super::catalog::is_product_barcode(conn, ctx.tenant_id, b.product_id, code).await? {
                continue;
            }
            if let Some(other) = super::catalog::barcode_taken_by(conn, ctx.tenant_id, b.product_id, code).await? {
                return Err(refused("Barcode belongs to another product", format!("{code} is {other}'s barcode, not {}'s.", p.name)));
            }
            if b.add_barcodes.contains(code) {
                if p.barcode.is_some() && !s.product.multiple_barcodes {
                    return Err(refused(
                        "One barcode per product",
                        format!("{} already has its barcode. Your business allows one barcode per product (Settings → Products → Allow Multiple Barcodes per Product).", p.name),
                    ));
                }
                continue;
            }
            if !(i == 0 && p.barcode.is_none()) {
                return Err(refused(
                    "Barcode not on this product",
                    format!("{code} is not one of {}'s barcodes. Add it to the product first (Receive stock offers this), then scan again.", p.name),
                ));
            }
        }
        if !b.barcode_counts.is_empty() {
            let total: i32 = b.barcode_counts.values().sum();
            if b.barcode_counts.values().any(|n| *n < 0) || total != b.quantity || b.barcode_counts.keys().any(|c| !b.barcodes.contains(c)) {
                return Err(bad("The counts per barcode must add up to the quantity received"));
            }
        }
    }
    if let (Some(mp), Some(md)) = (b.marked_price.or(p.marked_price), b.max_discount) {
        if md > mp {
            return Err(bad("Maximum discount cannot exceed the marked price"));
        }
    }
    if b.activate && !p.is_active && !ctx.can("products.deactivate") {
        return Err(AppError::Forbidden("You cannot activate products".into()));
    }
    // Roadmap 200: no new stock for an inactive product unless it is reactivated with this receipt.
    if !p.is_active && !b.activate {
        return Err(crate::error::refused("Product inactive", format!("{} — {}", p.name, super::catalog::INACTIVE)));
    }
    match b.kind.as_deref() {
        None | Some("received") | Some("opening") => Ok(()),
        _ => Err(bad("Unknown receipt type")),
    }
}

async fn receive(State(state): State<AppState>, ctx: Ctx, Json(mut b): Json<ReceiveBody>) -> AppResult<Json<Outcome<Value>>> {
    ctx.require("stock.add")?;
    crate::geo::require_on_site(&mut *state.db.acquire().await?, &ctx, "stock").await?;
    let branch = ctx.branch_or_current(b.branch_id)?;
    b.branch_id = Some(branch);
    let mut tx = state.db.begin().await?;
    let s = settings::load(&mut tx, ctx.tenant_id).await?;
    let outcome = receive_line(&mut tx, &ctx, &s, &mut b).await?;
    tx.commit().await?;
    match outcome.approval_id {
        Some(approval) => super::approvals::notify_approvers(&state, &ctx, approval).await,
        None => state.emit(ctx.tenant_id, None, "stock", json!({ "branch_id": branch, "product_id": b.product_id })),
    }
    Ok(Json(outcome))
}

/// Roadmap 153: one delivery scanned in one session — every line is checked and recorded by the same rules as a single
/// receipt, in **one transaction**: if any line is refused nothing is received. Each line needing approval becomes its
/// own request and stays out of stock until it is approved; a rejected request never adds stock.
#[derive(Deserialize)]
struct ReceiveBatchBody {
    branch_id: Option<Uuid>,
    supplier_id: Option<Uuid>,
    #[serde(default)]
    reference: String,
    date_received: Option<NaiveDate>,
    lines: Vec<ReceiveBatchLine>,
}

#[derive(Deserialize)]
struct ReceiveBatchLine {
    product_id: Uuid,
    quantity: i32,
    /// The shared barcode scanned, when it was scanned.
    barcode: Option<String>,
    /// scanner | camera | manual.
    barcode_source: Option<String>,
}

async fn receive_batch(State(state): State<AppState>, ctx: Ctx, Json(body): Json<ReceiveBatchBody>) -> AppResult<Json<Value>> {
    ctx.require("stock.add")?;
    crate::geo::require_on_site(&mut *state.db.acquire().await?, &ctx, "stock").await?;
    let branch = ctx.branch_or_current(body.branch_id)?;
    if body.lines.is_empty() {
        return Err(bad("Scan at least one product"));
    }
    if body.lines.len() > 200 {
        return Err(bad("Up to 200 products in one delivery"));
    }
    let mut seen = std::collections::HashSet::new();
    if !body.lines.iter().all(|l| seen.insert(l.product_id)) {
        return Err(bad("A product appears twice in this delivery"));
    }
    let mut tx = state.db.begin().await?;
    let s = settings::load(&mut tx, ctx.tenant_id).await?;
    let (mut received, mut pending, mut units) = (0i64, 0i64, 0i64);
    let mut lines = Vec::new();
    let mut approvals = Vec::new();
    for l in body.lines {
        let name: Option<String> = sqlx::query_scalar("SELECT name FROM products WHERE id = $1 AND tenant_id = $2").bind(l.product_id).bind(ctx.tenant_id).fetch_optional(&mut *tx).await?;
        let name = name.ok_or(AppError::NotFound("Product"))?;
        let mut b = ReceiveBody {
            barcode_counts: Default::default(),
            price_scope: None,
            product_id: l.product_id,
            branch_id: Some(branch),
            quantity: l.quantity,
            barcodes: l.barcode.into_iter().collect(),
            cost_price: None,
            marked_price: None,
            max_discount: None,
            supplier_id: body.supplier_id,
            reference: body.reference.clone(),
            date_received: body.date_received,
            activate: false,
            kind: None,
            labels_attached: false,
            labels_verified: false,
            barcode_sources: l.barcode_source.into_iter().collect(),
            add_barcodes: Vec::new(),
        };
        // The message names the product: the whole delivery waits for this one line to be corrected.
        let outcome = receive_line(&mut tx, &ctx, &s, &mut b).await.map_err(|e| match e {
            AppError::Rule(m) | AppError::BadRequest(m) => refused("Nothing was received", format!("{name}: {m}")),
            AppError::Refused { title, message } => refused(title, format!("{name}: {message}")),
            other => other,
        })?;
        match outcome.approval_id {
            Some(id) => {
                pending += 1;
                approvals.push(id);
            }
            None => {
                received += 1;
                units += i64::from(l.quantity);
            }
        }
        lines.push(json!({ "product_id": l.product_id, "name": name, "quantity": l.quantity, "pending_approval": outcome.pending_approval, "result": outcome.result }));
    }
    tx.commit().await?;
    for id in approvals {
        super::approvals::notify_approvers(&state, &ctx, id).await;
    }
    state.emit(ctx.tenant_id, None, "stock", json!({ "branch_id": branch }));
    Ok(Json(json!({ "received": received, "pending_approval": pending, "units_received": units, "lines": lines })))
}

/// One receipt inside the caller's transaction: checked, then recorded or sent for approval.
async fn receive_line(tx: &mut PgConnection, ctx: &Ctx, s: &TenantSettings, b: &mut ReceiveBody) -> AppResult<Outcome<Value>> {
    let branch = b.branch_id.unwrap_or(ctx.branch_id);
    // Roadmap 197: a product sold at other branches can be received here too — it becomes available at this branch when
    // the receipt is posted (see `execute_receipt`); other branches' stock is never touched.
    let mut p = product_info(&mut *tx, ctx.tenant_id, b.product_id).await?;
    b.add_barcodes.retain(|c| b.barcodes.contains(c));
    for c in &b.add_barcodes {
        crate::util::clean_barcode(c).map_err(|e| bad(e.to_string()))?;
    }
    if !s.stock.capture_cost {
        b.cost_price = None;
    }
    // Roadmap 176: the price shown when receiving is the receiving branch's price; only a different one is a change — it
    // needs *Set selling prices* and, with several branches, changes this branch's price only.
    let (own, default) = super::prices::at(&mut *tx, ctx.tenant_id, b.product_id, branch).await?;
    p.marked_price = own.or(default);
    b.price_scope = None;
    if b.marked_price.is_some() && b.marked_price != p.marked_price {
        if !ctx.can("products.price") {
            return Err(crate::error::AppError::Forbidden("You cannot change selling prices — leave the price as it is".into()));
        }
        let branches: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM branches WHERE tenant_id = $1 AND is_active").bind(ctx.tenant_id).fetch_one(&mut *tx).await?;
        b.price_scope = Some(if own.is_some() || branches > 1 { "branch" } else { "default" }.to_string());
    } else {
        b.marked_price = None;
    }
    // Roadmap 137: with manual entry during receiving switched off, barcodes are scanned or generated, never typed.
    if !s.stock.manual_barcode_entry && b.barcode_sources.iter().any(|x| x == "manual") {
        return Err(refused("Scan required", "Typing barcodes is switched off for stock receiving — scan the labels or generate new ones"));
    }
    check_receipt(&mut *tx, ctx, s, b, &p).await?;
    // Roadmap 203: never the same stock twice while a receipt of it waits for approval.
    refuse_pending(&mut *tx, ctx, s, b, p.track_items, branch).await?;
    // Roadmap 135: printing a label is not attaching it — newly generated labels are confirmed (and verified when the
    // business requires it) before the items count as received.
    if p.track_items && super::barcodes::generated_count(&mut *tx, ctx.tenant_id, &b.barcodes).await? > 0 {
        if !b.labels_attached {
            return Err(rule("Confirm that a label is attached to each item before receiving"));
        }
        if s.stock.require_label_verification && !b.labels_verified {
            return Err(rule("Scan each new label to verify it before completing the receipt"));
        }
    }

    // Roadmap 131: with neither a cost nor a selling price the receipt has no value (never an invented one).
    let unit_value = b.cost_price.or(p.cost_price).or(b.marked_price).or(p.marked_price).unwrap_or(Decimal::ZERO);
    let amount = unit_value * Decimal::from(b.quantity);
    // Roadmap 197: registering a new barcode needs *Edit products*; without it the receipt waits for approval.
    let barcode_approval = !b.add_barcodes.is_empty() && !ctx.can("products.edit");
    if barcode_approval || workflow::needs_approval(&mut *tx, ctx, "stock.add", workflow::Gate::branch(branch).amount(amount)).await? {
        let custom = workflow::rule_for(&mut *tx, ctx.tenant_id, "stock.add").await?.is_some_and(|r| r.enabled && !r.levels.is_empty());
        let approval = workflow::submit(
            &mut *tx,
            ctx,
            workflow::Request {
                action: "stock.add",
                entity_type: "product",
                entity_id: b.product_id,
                branch_id: Some(branch),
                summary: if b.add_barcodes.is_empty() {
                    format!("Receive {} × {}", b.quantity, p.name)
                } else {
                    format!("Receive {} × {} — new barcode {}", b.quantity, p.name, b.add_barcodes.join(", "))
                },
                amount: Some(amount),
                payload: serde_json::to_value(&*b).unwrap_or_default(),
            },
        )
        .await?;
        if !custom {
            sqlx::query("UPDATE approvals SET steps = $2 WHERE id = $1")
                .bind(approval)
                .bind(sqlx::types::Json(vec![workflow::Level::single("admin")]))
                .execute(&mut *tx)
                .await?;
        }
        return Ok(Outcome::pending(approval));
    }
    Ok(Outcome::done(execute_receipt(&mut *tx, ctx, b, None).await?))
}

async fn execute_receipt(conn: &mut PgConnection, ctx: &Ctx, b: &ReceiveBody, approval_id: Option<Uuid>) -> AppResult<Value> {
    let branch = b.branch_id.unwrap_or(ctx.branch_id);
    // Roadmap 197: the product becomes available at the receiving branch (if it was limited to other branches).
    if inventory::make_available(conn, ctx.tenant_id, b.product_id, branch).await? {
        audit::record(conn, ctx, Entry::new("products", "branch_added", "product", b.product_id).branch(branch).after(json!({ "branch_id": branch, "by": "receiving stock" })).approval(approval_id)).await?;
    }
    // Roadmap 197: new shared barcodes confirmed with the receipt are registered now (checked again: one barcode, one product).
    for code in &b.add_barcodes {
        if super::catalog::is_product_barcode(conn, ctx.tenant_id, b.product_id, code).await? {
            continue;
        }
        if let Some(other) = super::catalog::barcode_taken_by(conn, ctx.tenant_id, b.product_id, code).await? {
            return Err(refused("Barcode already in use", format!("{code} belongs to {other}. One barcode identifies one product.")));
        }
        let main: Option<String> = sqlx::query_scalar("SELECT barcode FROM products WHERE id = $1 AND tenant_id = $2 FOR UPDATE").bind(b.product_id).bind(ctx.tenant_id).fetch_one(&mut *conn).await?;
        if main.is_none() {
            sqlx::query("UPDATE products SET barcode = $3, updated_at = now() WHERE id = $1 AND tenant_id = $2").bind(b.product_id).bind(ctx.tenant_id).bind(code).execute(&mut *conn).await?;
        } else {
            sqlx::query("INSERT INTO product_barcodes (tenant_id, product_id, barcode, created_by) VALUES ($1, $2, $3, $4)")
                .bind(ctx.tenant_id)
                .bind(b.product_id)
                .bind(code)
                .bind(ctx.user_id)
                .execute(&mut *conn)
                .await?;
        }
        audit::record(conn, ctx, Entry::new("products", "barcode_added", "product", b.product_id).branch(branch).after(json!({ "barcode": code, "main": main.is_none(), "by": "receiving stock" })).approval(approval_id)).await?;
    }
    let p = product_info(conn, ctx.tenant_id, b.product_id).await?;
    let kind = b.kind.as_deref().unwrap_or("received");
    // Roadmap 176: a price change captured with the receipt applies to the receiving branch's own price, or (one branch)
    // to the default price.
    let to_branch = b.price_scope.as_deref() == Some("branch");
    if to_branch && b.marked_price.is_some() {
        super::prices::set(conn, ctx, b.product_id, branch, b.marked_price, approval_id, "Price changed when receiving stock").await?;
    }
    let marked = match b.marked_price {
        Some(m) => Some(m),
        None => super::prices::effective(conn, ctx.tenant_id, b.product_id, branch).await?,
    };

    // Price changes captured with the receipt update the catalogue (audited below).
    sqlx::query(
        "UPDATE products SET marked_price = COALESCE($3, marked_price), max_discount = COALESCE($4, max_discount),
                cost_price = COALESCE($5, cost_price), barcode = COALESCE(barcode, $6),
                is_active = is_active OR $7, updated_at = now()
         WHERE id = $1 AND tenant_id = $2",
    )
    .bind(b.product_id)
    .bind(ctx.tenant_id)
    .bind(if to_branch { None } else { b.marked_price })
    .bind(b.max_discount)
    .bind(b.cost_price)
    .bind(if p.track_items { None } else { b.barcodes.first().cloned() })
    .bind(b.activate)
    .execute(&mut *conn)
    .await?;

    let mut notes = if b.reference.is_empty() { String::new() } else { format!("Ref: {}", b.reference) };
    // Roadmap 173: which barcodes the units came under (one movement, one stock balance — never counted twice).
    if !p.track_items && b.barcode_counts.len() > 1 {
        let per: Vec<String> = b.barcode_counts.iter().filter(|(_, n)| **n > 0).map(|(c, n)| format!("{c} × {n}")).collect();
        notes = [notes, format!("Barcodes: {}", per.join(" · "))].into_iter().filter(|s| !s.is_empty()).collect::<Vec<_>>().join(" · ");
    }
    let mut level = None;
    if p.track_items {
        for code in &b.barcodes {
            let item_id: Uuid = sqlx::query_scalar(
                "INSERT INTO stock_items (tenant_id, product_id, branch_id, barcode, cost_price) VALUES ($1,$2,$3,$4,$5) RETURNING id",
            )
            .bind(ctx.tenant_id)
            .bind(b.product_id)
            .bind(branch)
            .bind(code)
            .bind(b.cost_price)
            .fetch_one(&mut *conn)
            .await?;
            super::barcodes::assign(conn, ctx.tenant_id, b.product_id, item_id, code).await?;
            let mut m = Movement::new(branch, b.product_id, kind, 1).item(Some(item_id)).cost(b.cost_price).price(marked).notes(&notes);
            m.supplier_id = b.supplier_id;
            m.occurred_on = b.date_received;
            level = Some(inventory::apply(conn, ctx.tenant_id, Some(ctx.user_id), true, Check::None, m).await?.1);
        }
    } else {
        // Roadmap 206: shared barcodes received are held under each barcode at this branch (several barcodes: their
        // counts; one barcode: all the units). Without a barcode the units are unassigned.
        let codes = inventory::product_codes(conn, ctx.tenant_id, b.product_id).await?;
        let only_code = if codes.len() == 1 { codes.into_iter().next() } else { None };
        let split: Vec<(Option<&str>, i32)> = if !b.barcode_counts.is_empty() {
            b.barcode_counts.iter().filter(|(_, n)| **n > 0).map(|(c, n)| (Some(c.as_str()), *n)).collect()
        } else if b.barcodes.len() == 1 {
            vec![(Some(b.barcodes[0].as_str()), b.quantity)]
        } else if inventory::barcode_counted(conn, branch, b.product_id).await? {
            // Roadmap 207: counted by barcode here — units received without a barcode would belong to no barcode.
            match only_code.as_deref() {
                Some(code) => vec![(Some(code), b.quantity)],
                None => {
                    return Err(refused(
                        "Scan the barcode",
                        format!("{}'s stock is kept per barcode at this branch — scan the barcode of the units received (or enter the units per barcode).", p.name),
                    ))
                }
            }
        } else {
            vec![(None, b.quantity)]
        };
        for (code, n) in split {
            let mut m = Movement::new(branch, b.product_id, kind, n).cost(b.cost_price).price(marked).notes(&notes).barcode(code);
            m.supplier_id = b.supplier_id;
            m.occurred_on = b.date_received;
            level = Some(inventory::apply(conn, ctx.tenant_id, Some(ctx.user_id), true, Check::None, m).await?.1);
        }
    }
    let level = level.expect("at least one movement");

    audit::record(
        conn,
        ctx,
        Entry::new("stock", "receive", "product", b.product_id)
            .branch(branch)
            .before(json!({ "marked_price": p.marked_price, "cost_price": p.cost_price }))
            .after({
                // Roadmap 136: item barcodes appear masked in the audit trail too.
                let mut shown = serde_json::to_value(b).unwrap_or_default();
                if p.track_items {
                    shown["barcodes"] = json!(b.barcodes.iter().map(|c| super::barcodes::mask(c)).collect::<Vec<_>>());
                }
                shown
            })
            .approval(approval_id),
    )
    .await?;
    Ok(json!({ "product_id": b.product_id, "branch_id": branch, "on_hand": level.on_hand, "available": level.available() }))
}

// ───────────────────────────── Movements & items ─────────────────────────────

#[derive(Serialize, sqlx::FromRow)]
struct MovementRow {
    id: Uuid,
    created_at: DateTime<Utc>,
    business_date: NaiveDate,
    occurred_on: NaiveDate,
    branch_name: String,
    product_id: Uuid,
    product_name: String,
    kind: String,
    quantity: i32,
    unit_cost: Option<Decimal>,
    unit_price: Option<Decimal>,
    barcode: Option<String>,
    ref_type: Option<String>,
    ref_id: Option<Uuid>,
    notes: String,
    user_name: Option<String>,
    /// Roadmap 172: the latest deletion request on this receipt line (pending, completed, rejected, withdrawn) …
    void_status: Option<String>,
    /// … and how many of its units were reversed (the line stays, marked *Reversed*).
    reversed_qty: i32,
}

#[derive(Deserialize)]
struct MovementQuery {
    branch_id: Option<Uuid>,
    product_id: Option<Uuid>,
    kind: Option<String>,
    /// Roadmap 206: one shared barcode's history.
    barcode: Option<String>,
    #[serde(flatten)]
    period: Period,
    #[serde(flatten)]
    page: Page,
}

async fn movements(State(state): State<AppState>, ctx: Ctx, Query(q): Query<MovementQuery>) -> AppResult<Json<Paged<MovementRow>>> {
    ctx.require("stock.view")?;
    let branches = ctx.branch_scope(q.branch_id)?;
    let (from, to) = q.period.resolve(ctx.today(), "month");
    let mut rows: Vec<Counted<MovementRow>> = sqlx::query_as(
        "SELECT COUNT(*) OVER() AS total_count, m.id, m.created_at, m.business_date, m.occurred_on, b.name AS branch_name, m.product_id,
                p.name AS product_name, m.kind, m.quantity, m.unit_cost, m.unit_price, COALESCE(mask_item(si.barcode), m.barcode) AS barcode, m.ref_type, m.ref_id,
                m.notes, u.name AS user_name,
                (SELECT v.status FROM stock_voids v WHERE v.movement_id = m.id ORDER BY v.created_at DESC LIMIT 1) AS void_status,
                COALESCE((SELECT SUM(v.quantity) FROM stock_voids v WHERE v.movement_id = m.id AND v.status = 'completed'), 0)::int AS reversed_qty
         FROM stock_movements m
         JOIN branches b ON b.id = m.branch_id JOIN products p ON p.id = m.product_id
         LEFT JOIN stock_items si ON si.id = m.stock_item_id LEFT JOIN users u ON u.id = m.user_id
         WHERE m.tenant_id = $1 AND m.branch_id = ANY($2) AND m.business_date BETWEEN $3 AND $4
           AND ($5::uuid IS NULL OR m.product_id = $5) AND ($6::text IS NULL OR m.kind = $6)
           AND ($9::text IS NULL OR m.barcode = $9)
         ORDER BY m.created_at DESC LIMIT $7 OFFSET $8",
    )
    .bind(ctx.tenant_id)
    .bind(&branches)
    .bind(from)
    .bind(to)
    .bind(q.product_id)
    .bind(&q.kind)
    .bind(q.page.limit())
    .bind(q.page.offset())
    .bind(q.barcode.as_deref().map(str::trim).filter(|c| !c.is_empty()))
    .fetch_all(&state.db)
    .await?;
    if super::costs_hidden(&mut *state.db.acquire().await?, &ctx).await? {
        rows.iter_mut().for_each(|r| r.row.unit_cost = None);
    }
    Ok(Json(rows.into()))
}

#[derive(Serialize, sqlx::FromRow)]
struct ItemRow {
    id: Uuid,
    barcode: String,
    status: String,
    product_id: Uuid,
    product_name: String,
    branch_id: Uuid,
    branch_name: String,
    cost_price: Option<Decimal>,
    created_at: DateTime<Utc>,
    updated_at: DateTime<Utc>,
}

#[derive(Deserialize)]
struct ItemQuery {
    product_id: Option<Uuid>,
    branch_id: Option<Uuid>,
    status: Option<String>,
    q: Option<String>,
    #[serde(flatten)]
    page: Page,
}

async fn items(State(state): State<AppState>, ctx: Ctx, Query(q): Query<ItemQuery>) -> AppResult<Json<Paged<ItemRow>>> {
    ctx.require_any(&["stock.view", "sales.create"])?;
    let branches = ctx.branch_scope(q.branch_id)?;
    let mut rows: Vec<Counted<ItemRow>> = sqlx::query_as(
        "SELECT COUNT(*) OVER() AS total_count, si.id, mask_item(si.barcode) AS barcode, si.status, si.product_id, p.name AS product_name,
                si.branch_id, b.name AS branch_name, si.cost_price, si.created_at, si.updated_at
         FROM stock_items si JOIN products p ON p.id = si.product_id JOIN branches b ON b.id = si.branch_id
         WHERE si.tenant_id = $1 AND si.branch_id = ANY($2) AND ($3::uuid IS NULL OR si.product_id = $3)
           AND ($4::text IS NULL OR si.status = $4) AND ($5::text IS NULL OR si.barcode ILIKE $5)
         ORDER BY si.updated_at DESC LIMIT $6 OFFSET $7",
    )
    .bind(ctx.tenant_id)
    .bind(&branches)
    .bind(q.product_id)
    .bind(&q.status)
    .bind(like(&q.q))
    .bind(q.page.limit())
    .bind(q.page.offset())
    .fetch_all(&state.db)
    .await?;
    if super::costs_hidden(&mut *state.db.acquire().await?, &ctx).await? {
        rows.iter_mut().for_each(|r| r.row.cost_price = None);
    }
    Ok(Json(rows.into()))
}

/// Full audit trail of a scanned barcode: every unit that carried it (labels replaced since included) and every movement.
async fn barcode_history(State(state): State<AppState>, ctx: Ctx, Path(code): Path<String>) -> AppResult<Json<Value>> {
    ctx.require("stock.view")?;
    trace(&state, &ctx, code.trim()).await
}

/// Roadmap 136: the same trail from the item list, which only shows masked barcodes.
async fn item_history(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>) -> AppResult<Json<Value>> {
    ctx.require("stock.view")?;
    let code: String = sqlx::query_scalar("SELECT barcode FROM stock_items WHERE id = $1 AND tenant_id = $2")
        .bind(id)
        .bind(ctx.tenant_id)
        .fetch_optional(&state.db)
        .await?
        .ok_or(AppError::NotFound("Item"))?;
    trace(&state, &ctx, &code).await
}

async fn trace(state: &AppState, ctx: &Ctx, code: &str) -> AppResult<Json<Value>> {
    let mut items: Vec<ItemRow> = sqlx::query_as(
        "SELECT si.id, mask_item(si.barcode) AS barcode, si.status, si.product_id, p.name AS product_name, si.branch_id, b.name AS branch_name,
                si.cost_price, si.created_at, si.updated_at
         FROM stock_items si JOIN products p ON p.id = si.product_id JOIN branches b ON b.id = si.branch_id
         WHERE si.tenant_id = $1 AND (si.barcode = $2
                OR si.id IN (SELECT stock_item_id FROM stock_item_barcode_history WHERE tenant_id = $1 AND barcode = $2))
         ORDER BY si.created_at",
    )
    .bind(ctx.tenant_id)
    .bind(code)
    .fetch_all(&state.db)
    .await?;
    let ids: Vec<Uuid> = items.iter().map(|i| i.id).collect();
    let mut history: Vec<MovementRow> = sqlx::query_as(
        "SELECT m.id, m.created_at, m.business_date, m.occurred_on, b.name AS branch_name, m.product_id, p.name AS product_name, m.kind, m.quantity,
                m.unit_cost, m.unit_price, mask_item(si.barcode) AS barcode, m.ref_type, m.ref_id, m.notes, u.name AS user_name,
                (SELECT v.status FROM stock_voids v WHERE v.movement_id = m.id ORDER BY v.created_at DESC LIMIT 1) AS void_status,
                COALESCE((SELECT SUM(v.quantity) FROM stock_voids v WHERE v.movement_id = m.id AND v.status = 'completed'), 0)::int AS reversed_qty
         FROM stock_movements m JOIN branches b ON b.id = m.branch_id JOIN products p ON p.id = m.product_id
         LEFT JOIN stock_items si ON si.id = m.stock_item_id LEFT JOIN users u ON u.id = m.user_id
         WHERE m.stock_item_id = ANY($1) ORDER BY m.created_at",
    )
    .bind(&ids)
    .fetch_all(&state.db)
    .await?;
    if super::costs_hidden(&mut *state.db.acquire().await?, ctx).await? {
        items.iter_mut().for_each(|i| i.cost_price = None);
        history.iter_mut().for_each(|m| m.unit_cost = None);
    }
    let product: Option<(Uuid, String)> = sqlx::query_as("SELECT id, name FROM products WHERE tenant_id = $1 AND barcode = $2")
        .bind(ctx.tenant_id)
        .bind(code)
        .fetch_optional(&state.db)
        .await?;
    // A product's own (shared) barcode is printed on every pack — only item barcodes are concealed.
    let shown = if items.is_empty() { code.to_string() } else { super::barcodes::mask(code) };
    Ok(Json(json!({
        "barcode": shown,
        "items": items,
        "history": history,
        "product_barcode_of": product.map(|(id, name)| json!({ "id": id, "name": name })),
    })))
}

// ───────────────────────────── Adjustments & counts ─────────────────────────────

#[derive(Deserialize, Serialize, Clone)]
pub struct AdjustBody {
    pub product_id: Uuid,
    pub branch_id: Option<Uuid>,
    /// count | damage | loss | customer_return | supplier_return | manual | write_off | other
    pub kind: String,
    /// Roadmap 171: for `other`, `in` (added to stock) or `out` (removed).
    #[serde(default)]
    pub direction: Option<String>,
    /// For `count`: the physically counted quantity.
    pub counted_qty: Option<i32>,
    /// Units affected (positive) for damage/loss/returns/write-off; signed delta for `manual`.
    pub quantity: Option<i32>,
    /// Individually tracked items are identified by barcode. Roadmap 206: for a shared-barcode product, the barcode the
    /// units are written off / returned / added under (optional).
    pub barcode: Option<String>,
    pub reason: String,
    /// Roadmap 206: a count of a shared-barcode product — the units counted under each barcode (the rest of the counted
    /// total is unassigned).
    #[serde(default)]
    pub barcode_counts: Option<std::collections::BTreeMap<String, i32>>,
}

/// Roadmap 142: one row of an uploaded stock balance sheet — the balance becomes `target` through an audited count
/// adjustment. Refused when stock moved since the upload was checked (`expected`), so an old sheet never overwrites
/// newer sales or receipts. Units added are valued at `unit_cost` (recorded product costs are not revalued).
#[allow(clippy::too_many_arguments)]
pub async fn balance_adjust(
    conn: &mut PgConnection,
    ctx: &Ctx,
    batch: Uuid,
    product: Uuid,
    branch: Uuid,
    target: i32,
    expected: i32,
    as_of: NaiveDate,
    unit_cost: Option<Decimal>,
    reason: &str,
) -> AppResult<(Uuid, i32)> {
    ctx.ensure_branch(branch)?;
    let p = product_info(conn, ctx.tenant_id, product).await?;
    let level = inventory::lock(conn, ctx.tenant_id, branch, product).await?;
    if level.on_hand != expected {
        return Err(refused(
            "Data changed",
            format!("{}: stock moved since the upload was checked ({expected} then, {} now) — check the upload again", p.name, level.on_hand),
        ));
    }
    let delta = target - level.on_hand;
    if target < 0 || delta == 0 {
        return Err(bad("Nothing to adjust"));
    }
    let adj: Uuid = sqlx::query_scalar(
        "INSERT INTO stock_adjustments (tenant_id, branch_id, product_id, kind, previous_qty, delta, new_qty, reason, status, created_by,
                                        decided_by, decided_at, import_batch_id, effective_date)
         VALUES ($1,$2,$3,'count',$4,$5,$6,$7,'applied',$8,$8,now(),$9,$10) RETURNING id",
    )
    .bind(ctx.tenant_id)
    .bind(branch)
    .bind(product)
    .bind(level.on_hand)
    .bind(delta)
    .bind(target)
    .bind(reason)
    .bind(ctx.user_id)
    .bind(batch)
    .bind(as_of)
    .fetch_one(&mut *conn)
    .await?;
    let s = settings::load(conn, ctx.tenant_id).await?;
    let mut m = Movement::new(branch, product, "count_variance", delta).reference("stock_adjustment", adj).notes(reason);
    if delta > 0 {
        m = m.cost(unit_cost.or(p.cost_price));
    }
    m.occurred_on = Some(as_of);
    m.effective_date = Some(as_of);
    inventory::apply(conn, ctx.tenant_id, Some(ctx.user_id), s.stock.allow_negative, Check::None, m).await?;
    sqlx::query("UPDATE stock_movements SET import_batch_id = $1 WHERE ref_type = 'stock_adjustment' AND ref_id = $2").bind(batch).bind(adj).execute(&mut *conn).await?;
    audit::record(
        conn,
        ctx,
        Entry::new("stock", "balance_upload", "stock_adjustment", adj)
            .branch(branch)
            .before(json!({ "quantity": level.on_hand }))
            .after(json!({ "quantity": target, "delta": delta, "product_id": product, "effective_date": as_of, "import_batch_id": batch, "unit_cost": unit_cost }))
            .comments(reason),
    )
    .await?;
    Ok((adj, delta))
}

fn movement_kind(adj: &str) -> &'static str {
    match adj {
        "count" => "count_variance",
        "damage" => "damage",
        "loss" => "loss",
        "write_off" => "write_off",
        "customer_return" => "customer_return",
        "supplier_return" => "supplier_return",
        _ => "adjustment",
    }
}

async fn create_adjustment(State(state): State<AppState>, ctx: Ctx, Json(b): Json<AdjustBody>) -> AppResult<Json<Outcome<Value>>> {
    crate::geo::require_on_site(&mut *state.db.acquire().await?, &ctx, "stock").await?;
    let (outcome, branch) = {
        let mut tx = state.db.begin().await?;
        let (outcome, branch) = submit_adjustment(&mut tx, &ctx, b).await?;
        tx.commit().await?;
        if let Some(id) = outcome.approval_id {
            super::approvals::notify_approvers(&state, &ctx, id).await;
        }
        (outcome, branch)
    };
    state.emit(ctx.tenant_id, None, "stock", json!({ "branch_id": branch }));
    Ok(Json(outcome))
}

/// Records an adjustment and applies it (or parks it for approval).
async fn submit_adjustment(conn: &mut PgConnection, ctx: &Ctx, b: AdjustBody) -> AppResult<(Outcome<Value>, Uuid)> {
    let action = if b.kind == "write_off" { "stock.write_off" } else { "stock.adjust" };
    ctx.require(action)?;
    if b.reason.trim().is_empty() {
        return Err(bad("A reason is required for every adjustment"));
    }
    // Roadmap 171: "Others" says in words what happened — a real explanation, not a placeholder.
    if b.kind == "other" && b.reason.split_whitespace().collect::<String>().chars().count() < 10 {
        return Err(bad("Specify the adjustment reason: explain what happened (at least 10 characters)"));
    }
    let branch = ctx.branch_or_current(b.branch_id)?;
    let p = product_info(conn, ctx.tenant_id, b.product_id).await?;
    let level = inventory::lock(conn, ctx.tenant_id, branch, b.product_id).await?;

    let qty = b.quantity.unwrap_or(0);
    let delta = match b.kind.as_str() {
        "count" => b.counted_qty.ok_or_else(|| bad("Enter the counted quantity"))?.max(0) - level.on_hand,
        "damage" | "loss" | "write_off" | "supplier_return" if qty > 0 => -qty,
        "customer_return" if qty > 0 => qty,
        "manual" if qty != 0 => qty,
        "other" if qty > 0 => match b.direction.as_deref() {
            Some("in") => qty,
            Some("out") => -qty,
            _ => return Err(bad("Choose whether stock is added or removed")),
        },
        "damage" | "loss" | "write_off" | "supplier_return" | "customer_return" | "manual" | "other" => {
            return Err(bad("Enter the quantity affected"))
        }
        _ => return Err(bad("Unknown adjustment type")),
    };
    // Roadmap 206/207: a count per barcode accounts for every unit counted — none is left unassigned for one barcode to
    // sell later. Once a product has been counted by barcode at the branch, it is always counted that way.
    let mut counts = b.barcode_counts.clone().unwrap_or_default();
    let mut by_barcode = false;
    if b.kind == "count" && !p.track_items {
        let counted = b.counted_qty.unwrap_or(0).max(0);
        let codes = inventory::product_codes(conn, ctx.tenant_id, b.product_id).await?;
        let strict = inventory::barcode_counted(conn, branch, b.product_id).await?;
        if counts.values().any(|n| *n < 0) {
            return Err(bad("The units counted per barcode cannot be negative"));
        }
        if !counts.is_empty() || (strict && !codes.is_empty()) {
            let sum: i32 = counts.values().sum();
            if sum != counted {
                if codes.len() == 1 && counts.keys().all(|c| *c == codes[0]) {
                    // One barcode: every unit counted carries it.
                    counts = std::collections::BTreeMap::from([(codes[0].clone(), counted)]);
                } else if counts.is_empty() {
                    return Err(refused(
                        "Count by barcode",
                        format!("{} is counted by barcode at this branch — scan each unit to count it, so every barcode keeps its own quantity.", p.name),
                    ));
                } else {
                    return Err(refused(
                        "Count every unit by barcode",
                        format!(
                            "{}: {sum} of {counted} units were counted by barcode — scan the other {} so every unit is counted under its own barcode.",
                            p.name,
                            (counted - sum).abs()
                        ),
                    ));
                }
            }
            by_barcode = true;
        }
    }
    if delta == 0 && !by_barcode {
        return Err(rule("No change: the quantity matches the current stock"));
    }
    // Roadmap 206: a shared barcode named on a removal or a return (never for counts, which use barcode_counts).
    let shared_barcode = if p.track_items || b.kind == "count" { None } else { b.barcode.as_deref().map(str::trim).filter(|c| !c.is_empty()).map(str::to_string) };

    let mut item_id = None;
    if p.track_items {
        if matches!(b.kind.as_str(), "count" | "manual") {
            return Err(rule("Individually tracked items are adjusted by scanning each barcode (damage, loss, write-off or return)"));
        }
        if delta.abs() != 1 {
            return Err(rule("Scan and adjust tracked items one at a time"));
        }
        let code = b.barcode.as_deref().map(str::trim).filter(|c| !c.is_empty()).ok_or_else(|| rule("Scan the item's barcode"))?;
        let expected = if delta < 0 { "in_stock" } else { "sold" };
        let found: Option<Uuid> = sqlx::query_scalar(
            "SELECT id FROM stock_items WHERE tenant_id=$1 AND product_id=$2 AND barcode=$3 AND status=$4
               AND ($4 = 'sold' OR branch_id = $5) ORDER BY updated_at DESC LIMIT 1",
        )
        .bind(ctx.tenant_id)
        .bind(b.product_id)
        .bind(code)
        .bind(expected)
        .bind(branch)
        .fetch_optional(&mut *conn)
        .await?;
        item_id = Some(found.ok_or_else(|| rule(format!("No {} item with barcode {code} for {}", expected.replace('_', " "), p.name)))?);
    }

    let adj_id: Uuid = sqlx::query_scalar(
        "INSERT INTO stock_adjustments (tenant_id, branch_id, product_id, stock_item_id, kind, previous_qty, delta, new_qty, reason, created_by,
                                        shared_barcode, barcode_counts)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12) RETURNING id",
    )
    .bind(ctx.tenant_id)
    .bind(branch)
    .bind(b.product_id)
    .bind(item_id)
    .bind(&b.kind)
    .bind(level.on_hand)
    .bind(delta)
    .bind(level.on_hand + delta)
    .bind(b.reason.trim())
    .bind(ctx.user_id)
    .bind(&shared_barcode)
    .bind(if by_barcode { Some(sqlx::types::Json(&counts)) } else { None })
    .fetch_one(&mut *conn)
    .await?;

    if workflow::needs_approval(conn, ctx, action, workflow::Gate::branch(branch)).await? {
        let approval = workflow::submit(
            conn,
            ctx,
            workflow::Request {
                action,
                entity_type: "stock_adjustment",
                entity_id: adj_id,
                branch_id: Some(branch),
                summary: format!("{} {:+} × {} — {}", if b.kind == "other" { "Others".to_string() } else { b.kind.replace('_', " ") }, delta, p.name, b.reason.trim()),
                amount: None,
                payload: json!({}),
            },
        )
        .await?;
        return Ok((Outcome::pending(approval), branch));
    }
    let result = apply_adjustment(conn, ctx, adj_id, None).await?;
    Ok((Outcome::done(result), branch))
}

async fn apply_adjustment(conn: &mut PgConnection, ctx: &Ctx, adj_id: Uuid, approval_id: Option<Uuid>) -> AppResult<Value> {
    #[allow(clippy::type_complexity)]
    let (branch, product, item, kind, delta, new_qty, reason, status, shared_barcode, barcode_counts): (
        Uuid, Uuid, Option<Uuid>, String, i32, i32, String, String, Option<String>, Option<sqlx::types::Json<std::collections::BTreeMap<String, i32>>>,
    ) = sqlx::query_as(
            "SELECT branch_id, product_id, stock_item_id, kind, delta, new_qty, reason, status, shared_barcode, barcode_counts FROM stock_adjustments
             WHERE id = $1 AND tenant_id = $2 FOR UPDATE",
        )
        .bind(adj_id)
        .bind(ctx.tenant_id)
        .fetch_one(&mut *conn)
        .await?;
    if status != "pending" {
        return Err(rule("This adjustment was already processed"));
    }
    let level = inventory::lock(conn, ctx.tenant_id, branch, product).await?;
    // A count states the physical truth: re-derive the delta against stock as it is now.
    let delta = if kind == "count" { new_qty - level.on_hand } else { delta };
    let s = settings::load(conn, ctx.tenant_id).await?;

    if let Some(counts) = barcode_counts.as_ref().filter(|_| kind == "count" && item.is_none()) {
        // Roadmap 206: counted per barcode — each barcode becomes its counted units, the rest of the total unassigned.
        inventory::set_counts(conn, ctx.tenant_id, Some(ctx.user_id), branch, product, movement_kind(&kind), "stock_adjustment", adj_id, &reason, new_qty.max(0), &counts.0).await?;
    } else if delta != 0 {
        if let Some(item_id) = item {
            let new_status = match kind.as_str() {
                "customer_return" => "in_stock",
                // Roadmap 171: "Others" adding a unit brings it back into stock; removing one writes it off.
                "other" if delta > 0 => "in_stock",
                "supplier_return" => "returned_to_supplier",
                _ => "written_off",
            };
            sqlx::query("UPDATE stock_items SET status = $2, branch_id = $3, updated_at = now() WHERE id = $1 AND tenant_id = $4")
                .bind(item_id)
                .bind(new_status)
                .bind(branch)
                .bind(ctx.tenant_id)
                .execute(&mut *conn)
                .await?;
        }
        let check = if kind == "count" { Check::None } else { Check::OnHand };
        let m = Movement::new(branch, product, movement_kind(&kind), delta).item(item).reference("stock_adjustment", adj_id).notes(&reason).barcode(shared_barcode.as_deref());
        inventory::apply(conn, ctx.tenant_id, Some(ctx.user_id), s.stock.allow_negative, check, m).await?;
    }
    sqlx::query(
        "UPDATE stock_adjustments SET status='applied', previous_qty=$2, delta=$3, new_qty=$4, decided_by=$5, decided_at=now() WHERE id=$1 AND tenant_id = $6",
    )
    .bind(adj_id)
    .bind(level.on_hand)
    .bind(delta)
    .bind(level.on_hand + delta)
    .bind(ctx.user_id)
    .bind(ctx.tenant_id)
    .execute(&mut *conn)
    .await?;
    audit::record(
        conn,
        ctx,
        Entry::new("stock", "adjust", "stock_adjustment", adj_id)
            .branch(branch)
            .before(json!({ "quantity": level.on_hand }))
            .after(json!({ "quantity": level.on_hand + delta, "delta": delta, "kind": kind, "product_id": product }))
            .approval(approval_id)
            .comments(&reason),
    )
    .await?;
    Ok(json!({ "id": adj_id, "previous_qty": level.on_hand, "delta": delta, "new_qty": level.on_hand + delta }))
}

#[derive(Deserialize)]
struct CountLine {
    product_id: Uuid,
    /// Product-level stock: the counted quantity (ignored for tracked products: their units are counted).
    #[serde(default)]
    counted: i32,
    /// Roadmap 98: the product was identified by scanning or entering its barcode (required when the business says so).
    #[serde(default)]
    scanned: bool,
    /// Roadmap 98: individually tracked products — the unit barcodes found on the shelf (each once).
    barcodes: Option<Vec<String>>,
    /// Roadmap 206: shared-barcode products — the units counted under each barcode (scanned); the rest of `counted` is
    /// unassigned.
    #[serde(default)]
    barcode_counts: Option<std::collections::BTreeMap<String, i32>>,
}

#[derive(Deserialize)]
struct CountBody {
    branch_id: Option<Uuid>,
    lines: Vec<CountLine>,
    reason: String,
}

#[derive(Deserialize)]
struct CompareBody {
    product_id: Uuid,
    branch_id: Option<Uuid>,
    #[serde(default)]
    barcodes: Vec<String>,
}

/// Roadmap 153: individually tracked stock take — the units scanned against the units expected at this branch: which
/// are missing, and which do not belong here (masked; nothing changes). Unknown to this business stays `unknown`.
/// Roadmap 164: refused when the business has switched stock taking off. Checked on the server, so no request can get round it.
async fn require_stock_taking(conn: &mut sqlx::PgConnection, tenant: Uuid) -> AppResult<()> {
    if settings::load(conn, tenant).await?.stock.stock_taking {
        return Ok(());
    }
    Err(refused("Stock taking is off", "This business has switched stock taking off. An administrator can switch it on in Settings → Stock."))
}

/// Roadmap 164: count adjustments waiting for approval across the business (shown before stock taking is switched off).
async fn count_pending(State(state): State<AppState>, ctx: Ctx) -> AppResult<Json<Value>> {
    ctx.require("stock.view")?;
    let pending: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM stock_adjustments WHERE tenant_id = $1 AND kind = 'count' AND status = 'pending'")
        .bind(ctx.tenant_id)
        .fetch_one(&state.db)
        .await?;
    Ok(Json(json!({ "pending": pending })))
}

async fn count_compare(State(state): State<AppState>, ctx: Ctx, Json(b): Json<CompareBody>) -> AppResult<Json<Value>> {
    ctx.require("stock.adjust")?;
    let branch = ctx.branch_or_current(b.branch_id)?;
    let mut conn = state.db.acquire().await?;
    require_stock_taking(&mut conn, ctx.tenant_id).await?;
    let here: Vec<String> = sqlx::query_scalar("SELECT barcode FROM stock_items WHERE tenant_id = $1 AND product_id = $2 AND branch_id = $3 AND status = 'in_stock' ORDER BY barcode")
        .bind(ctx.tenant_id)
        .bind(b.product_id)
        .bind(branch)
        .fetch_all(&mut *conn)
        .await?;
    let mask = super::barcodes::mask;
    let missing: Vec<String> = here.iter().filter(|c| !b.barcodes.contains(c)).map(|c| mask(c)).collect();
    let mut unexpected = Vec::new();
    for code in b.barcodes.iter().filter(|c| !here.contains(c)) {
        let row: Option<(String, String, String, Uuid)> = sqlx::query_as(
            "SELECT p.name, si.status, br.name, si.branch_id FROM stock_items si JOIN products p ON p.id = si.product_id JOIN branches br ON br.id = si.branch_id
              WHERE si.tenant_id = $1 AND si.barcode = $2 ORDER BY (si.status = 'in_stock') DESC, si.updated_at DESC LIMIT 1",
        )
        .bind(ctx.tenant_id)
        .bind(code)
        .fetch_optional(&mut *conn)
        .await?;
        unexpected.push(match row {
            Some((product, status, branch_name, at)) => json!({ "barcode": mask(code), "kind": if status == "in_stock" && at != branch { "misplaced" } else { "unexpected" }, "product": product, "status": status, "branch": branch_name }),
            None => json!({ "barcode": mask(code), "kind": "unknown" }),
        });
    }
    Ok(Json(json!({ "expected": here.len(), "found": b.barcodes.len() - unexpected.len(), "missing": missing, "unexpected": unexpected })))
}

/// Physical stock take: one count adjustment per line with a variance.
async fn stock_count(State(state): State<AppState>, ctx: Ctx, Json(b): Json<CountBody>) -> AppResult<Json<Value>> {
    ctx.require("stock.adjust")?;
    require_stock_taking(&mut *state.db.acquire().await?, ctx.tenant_id).await?;
    crate::geo::require_on_site(&mut *state.db.acquire().await?, &ctx, "stock").await?;
    let branch = ctx.branch_or_current(b.branch_id)?;
    if b.lines.is_empty() {
        return Err(bad("Add at least one counted product"));
    }
    let reason = if b.reason.trim().is_empty() { "Stock take".to_string() } else { b.reason.trim().to_string() };
    if b.lines.iter().any(|l| l.counted < 0) {
        return Err(bad("A counted quantity cannot be negative"));
    }
    let mut tx = state.db.begin().await?;
    let (mut applied, mut pending, mut unchanged) = (0, 0, 0);
    let mut variances = Vec::new();
    let mut approvals = Vec::new();
    let s = settings::load(&mut tx, ctx.tenant_id).await?;
    for line in &b.lines {
        let (name, track, barcode): (String, bool, Option<String>) =
            sqlx::query_as("SELECT name, track_items, barcode FROM products WHERE id = $1 AND tenant_id = $2")
                .bind(line.product_id)
                .bind(ctx.tenant_id)
                .fetch_optional(&mut *tx)
                .await?
                .ok_or(AppError::NotFound("Product"))?;
        if track {
            // Individually tracked: every unit in stock here that was not found is recorded as lost (one adjustment per
            // unit, approvals as configured). Units found must be this product's, in stock at this branch, each once.
            let Some(scans) = line.barcodes.clone() else {
                return Err(refused("Scan each item", format!("{name} is tracked per item — count it by scanning each unit's barcode")));
            };
            // Roadmap 135: stock from before individual tracking has no labels to scan — label it first, or the count
            // would record it as lost.
            let (on_hand, units): (i64, i64) = sqlx::query_as(
                "SELECT COALESCE((SELECT on_hand FROM stock_levels WHERE tenant_id = $1 AND branch_id = $2 AND product_id = $3), 0)::bigint,
                        (SELECT COUNT(*) FROM stock_items WHERE tenant_id = $1 AND branch_id = $2 AND product_id = $3 AND status = 'in_stock')",
            )
            .bind(ctx.tenant_id)
            .bind(branch)
            .bind(line.product_id)
            .fetch_one(&mut *tx)
            .await?;
            if on_hand > units {
                return Err(refused(
                    "Label existing stock first",
                    format!("{} {name} on hand have no barcode yet — open the product → Barcode labels → Label existing stock, then count", on_hand - units),
                ));
            }
            let mut found: Vec<String> = Vec::new();
            for c in scans {
                let c = crate::util::clean_barcode(&c)?;
                if found.contains(&c) {
                    return Err(refused("Scanned twice", format!("{c} was counted twice for {name}")));
                }
                found.push(c);
            }
            let here: Vec<String> = sqlx::query_scalar(
                "SELECT barcode FROM stock_items WHERE tenant_id = $1 AND product_id = $2 AND branch_id = $3 AND status = 'in_stock'",
            )
            .bind(ctx.tenant_id)
            .bind(line.product_id)
            .bind(branch)
            .fetch_all(&mut *tx)
            .await?;
            let strangers: Vec<&String> = found.iter().filter(|c| !here.contains(c)).collect();
            if !strangers.is_empty() {
                return Err(refused(
                    "Check these items",
                    format!(
                        "{} not in stock for {name} at this branch: {} — remove them from the count and check them from the Stock page",
                        if strangers.len() == 1 { "This item is" } else { "These items are" },
                        strangers.iter().map(|s| s.as_str()).collect::<Vec<_>>().join(", ")
                    ),
                ));
            }
            let missing: Vec<&String> = here.iter().filter(|c| !found.contains(c)).collect();
            if missing.is_empty() {
                unchanged += 1;
                continue;
            }
            for code in &missing {
                let body = AdjustBody {
                    direction: None,
                    product_id: line.product_id,
                    branch_id: Some(branch),
                    kind: "loss".into(),
                    counted_qty: None,
                    quantity: Some(1),
                    barcode: Some((*code).clone()),
                    reason: format!("{reason}: not found on the shelf"),
                    barcode_counts: None,
                };
                let (outcome, _) = submit_adjustment(&mut tx, &ctx, body).await?;
                match outcome.approval_id {
                    Some(id) => {
                        pending += 1;
                        approvals.push(id);
                    }
                    None => applied += 1,
                }
            }
            variances.push(json!({ "product_id": line.product_id, "system": here.len(), "counted": found.len(), "variance": found.len() as i64 - here.len() as i64, "missing": missing }));
            continue;
        }
        if s.stock.require_barcode_stocktake && barcode.is_some() && !line.scanned {
            return Err(refused("Scan to count", format!("Scan or enter {name}'s barcode to count it")));
        }
        let level = inventory::lock(&mut tx, ctx.tenant_id, branch, line.product_id).await?;
        let by_barcode = line.barcode_counts.as_ref().is_some_and(|c| !c.is_empty());
        if line.counted == level.on_hand && !by_barcode {
            unchanged += 1;
            continue;
        }
        let body = AdjustBody {
                    direction: None,
            product_id: line.product_id,
            branch_id: Some(branch),
            kind: "count".into(),
            counted_qty: Some(line.counted),
            quantity: None,
            barcode: None,
            reason: reason.clone(),
            barcode_counts: line.barcode_counts.clone(),
        };
        let (outcome, _) = submit_adjustment(&mut tx, &ctx, body).await?;
        variances.push(json!({ "product_id": line.product_id, "system": level.on_hand, "counted": line.counted, "variance": line.counted - level.on_hand }));
        match outcome.approval_id {
            Some(id) => {
                pending += 1;
                approvals.push(id);
            }
            None => applied += 1,
        }
    }
    tx.commit().await?;
    for id in approvals {
        super::approvals::notify_approvers(&state, &ctx, id).await;
    }
    state.emit(ctx.tenant_id, None, "stock", json!({ "branch_id": branch }));
    Ok(Json(json!({ "applied": applied, "pending_approval": pending, "unchanged": unchanged, "variances": variances })))
}

#[derive(Serialize, sqlx::FromRow)]
struct AdjustmentRow {
    id: Uuid,
    created_at: DateTime<Utc>,
    branch_name: String,
    product_name: String,
    barcode: Option<String>,
    kind: String,
    previous_qty: i32,
    delta: i32,
    new_qty: i32,
    reason: String,
    status: String,
    created_by_name: Option<String>,
    decided_by_name: Option<String>,
}

#[derive(Deserialize)]
struct AdjListQuery {
    branch_id: Option<Uuid>,
    status: Option<String>,
    kind: Option<String>,
    #[serde(flatten)]
    period: Period,
    #[serde(flatten)]
    page: Page,
}

async fn list_adjustments(State(state): State<AppState>, ctx: Ctx, Query(q): Query<AdjListQuery>) -> AppResult<Json<Paged<AdjustmentRow>>> {
    ctx.require("stock.view")?;
    let branches = ctx.branch_scope(q.branch_id)?;
    let (from, to) = q.period.resolve(ctx.today(), "month");
    let (start, end) = local_range(from, to, ctx.tz);
    let rows: Vec<Counted<AdjustmentRow>> = sqlx::query_as(
        "SELECT COUNT(*) OVER() AS total_count, a.id, a.created_at, b.name AS branch_name, p.name AS product_name, mask_item(si.barcode) AS barcode,
                a.kind, a.previous_qty, a.delta, a.new_qty, a.reason, a.status, cu.name AS created_by_name, du.name AS decided_by_name
         FROM stock_adjustments a JOIN branches b ON b.id = a.branch_id JOIN products p ON p.id = a.product_id
         LEFT JOIN stock_items si ON si.id = a.stock_item_id
         LEFT JOIN users cu ON cu.id = a.created_by LEFT JOIN users du ON du.id = a.decided_by
         WHERE a.tenant_id = $1 AND a.branch_id = ANY($2) AND a.created_at >= $3 AND a.created_at < $4
           AND ($5::text IS NULL OR a.status = $5) AND ($6::text IS NULL OR a.kind = $6)
         ORDER BY a.created_at DESC LIMIT $7 OFFSET $8",
    )
    .bind(ctx.tenant_id)
    .bind(&branches)
    .bind(start)
    .bind(end)
    .bind(&q.status)
    .bind(&q.kind)
    .bind(q.page.limit())
    .bind(q.page.offset())
    .fetch_all(&state.db)
    .await?;
    Ok(Json(rows.into()))
}

/// Executes approved stock requests.
pub async fn on_approved(conn: &mut PgConnection, ctx: &Ctx, a: &ApprovalRow) -> AppResult<()> {
    match a.action.as_str() {
        "stock.add" => {
            let mut body: ReceiveBody = serde_json::from_value(a.payload.clone()).map_err(|_| bad("Stored stock receipt is invalid"))?;
            let s = settings::load(conn, ctx.tenant_id).await?;
            let mut p = product_info(conn, ctx.tenant_id, body.product_id).await?;
            // Re-validate: barcodes may have been used since the request was raised.
            // The requester's activation rights were checked when the request was made.
            let activate = body.activate;
            // Roadmap 200/203: a receipt that reactivates the product is not refused as "inactive" when approved.
            if activate {
                p.is_active = true;
            }
            body.activate = false;
            check_receipt(conn, ctx, &s, &mut body, &p).await?;
            body.activate = activate;
            execute_receipt(conn, ctx, &body, Some(a.id)).await?;
        }
        "stock.adjust" | "stock.write_off" => {
            apply_adjustment(conn, ctx, a.entity_id, Some(a.id)).await?;
        }
        _ => {}
    }
    Ok(())
}

// ───────────────────────────── Stock position ─────────────────────────────

#[derive(Serialize, sqlx::FromRow)]
pub struct PositionRow {
    pub product_id: Uuid,
    pub code: String,
    pub name: String,
    pub category_name: Option<String>,
    pub opening: i64,
    pub added: i64,
    pub transfers_in: i64,
    pub transfers_out: i64,
    pub sold: i64,
    pub returns: i64,
    pub adjustments: i64,
    pub damaged_written_off: i64,
    pub closing: i64,
    pub reserved: i64,
    pub available_now: i64,
    pub low_threshold: i32,
    pub value: Decimal,
}

#[derive(Deserialize, Default)]
pub struct PositionQuery {
    pub branch_id: Option<Uuid>,
    pub category_id: Option<Uuid>,
    pub product_id: Option<Uuid>,
    /// low | out
    pub status: Option<String>,
    #[serde(flatten)]
    pub period: Period,
}

pub async fn position_rows(conn: &mut PgConnection, ctx: &Ctx, q: &PositionQuery) -> AppResult<(NaiveDate, NaiveDate, Vec<PositionRow>)> {
    let branches = ctx.branch_scope(q.branch_id)?;
    let (from, to) = q.period.resolve(ctx.today(), "month");
    let s = settings::load(conn, ctx.tenant_id).await?;
    let price = value_expr(s.stock.valuation, "mb.branch_id");
    let rows = sqlx::query_as(&format!(
        "WITH mb AS (
            SELECT product_id, branch_id, SUM(quantity) FILTER (WHERE business_date <= $4) AS closing
            FROM stock_movements WHERE tenant_id = $1 AND branch_id = ANY($2) GROUP BY product_id, branch_id),
         val AS (
            -- Roadmap 176: closing stock valued at each branch's own price.
            SELECT mb.product_id, SUM(GREATEST(COALESCE(mb.closing,0),0) * {price}) AS value
            FROM mb JOIN products p ON p.id = mb.product_id GROUP BY mb.product_id),
         m AS (
            SELECT product_id,
              SUM(quantity) FILTER (WHERE business_date < $3) AS opening,
              SUM(quantity) FILTER (WHERE business_date BETWEEN $3 AND $4 AND kind IN ('received','opening')) AS added,
              SUM(quantity) FILTER (WHERE business_date BETWEEN $3 AND $4 AND kind = 'transfer_in') AS t_in,
              -SUM(quantity) FILTER (WHERE business_date BETWEEN $3 AND $4 AND kind = 'transfer_out') AS t_out,
              -SUM(quantity) FILTER (WHERE business_date BETWEEN $3 AND $4 AND kind IN ('sale','order_completion')) AS sold,
              SUM(quantity) FILTER (WHERE business_date BETWEEN $3 AND $4 AND kind IN ('customer_return','sale_reversal')) AS returns,
              SUM(quantity) FILTER (WHERE business_date BETWEEN $3 AND $4 AND kind IN ('adjustment','count_variance','supplier_return')) AS adj,
              -SUM(quantity) FILTER (WHERE business_date BETWEEN $3 AND $4 AND kind IN ('damage','loss','write_off')) AS dmg,
              SUM(quantity) FILTER (WHERE business_date <= $4) AS closing
            FROM stock_movements WHERE tenant_id = $1 AND branch_id = ANY($2) GROUP BY product_id),
         lv AS (SELECT product_id, SUM(reserved) AS reserved, SUM(on_hand - reserved) AS available
                FROM stock_levels WHERE branch_id = ANY($2) GROUP BY product_id)
         SELECT p.id AS product_id, p.code, p.name, c.name AS category_name,
                COALESCE(m.opening,0)::bigint AS opening, COALESCE(m.added,0)::bigint AS added,
                COALESCE(m.t_in,0)::bigint AS transfers_in, COALESCE(m.t_out,0)::bigint AS transfers_out,
                COALESCE(m.sold,0)::bigint AS sold, COALESCE(m.returns,0)::bigint AS returns,
                COALESCE(m.adj,0)::bigint AS adjustments, COALESCE(m.dmg,0)::bigint AS damaged_written_off,
                COALESCE(m.closing,0)::bigint AS closing, COALESCE(lv.reserved,0)::bigint AS reserved,
                COALESCE(lv.available,0)::bigint AS available_now,
                COALESCE(p.low_stock_threshold, $5) AS low_threshold,
                COALESCE(val.value,0)::numeric(14,2) AS value
         FROM products p
         LEFT JOIN categories c ON c.id = p.category_id
         LEFT JOIN m ON m.product_id = p.id LEFT JOIN lv ON lv.product_id = p.id LEFT JOIN val ON val.product_id = p.id
         WHERE p.tenant_id = $1 AND ($6::uuid IS NULL OR p.category_id = $6) AND ($7::uuid IS NULL OR p.id = $7)
           AND (m.product_id IS NOT NULL OR p.is_active)
           AND (CASE $8 WHEN 'out' THEN COALESCE(lv.available,0) <= 0
                        WHEN 'low' THEN COALESCE(lv.available,0) > 0 AND COALESCE(lv.available,0) <= COALESCE(p.low_stock_threshold, $5)
                        ELSE true END)
         ORDER BY p.name"
    ))
    .bind(ctx.tenant_id)
    .bind(&branches)
    .bind(from)
    .bind(to)
    .bind(s.stock.low_stock_threshold)
    .bind(q.category_id)
    .bind(q.product_id)
    .bind(q.status.as_deref().unwrap_or("all"))
    .fetch_all(&mut *conn)
    .await?;
    Ok((from, to, rows))
}

async fn position(State(state): State<AppState>, ctx: Ctx, Query(q): Query<PositionQuery>) -> AppResult<Json<Value>> {
    ctx.require("stock.view")?;
    let mut conn = state.db.acquire().await?;
    let (from, to, rows) = position_rows(&mut conn, &ctx, &q).await?;
    let total_value: Decimal = rows.iter().map(|r| r.value).sum();
    let hide_value = super::costs_hidden(&mut conn, &ctx).await? && settings::load(&mut conn, ctx.tenant_id).await?.stock.valuation == Valuation::Cost;
    let mut rows = serde_json::to_value(&rows).map_err(|e| crate::error::AppError::Other(e.into()))?;
    if hide_value {
        rows.as_array_mut().into_iter().flatten().for_each(|r| r["value"] = Value::Null);
    }
    Ok(Json(json!({ "from": from, "to": to, "rows": rows, "total_value": if hide_value { None } else { Some(total_value) } })))
}

/// Raise low/out-of-stock alerts for products touched by a transaction (deduped per day).
pub async fn alert_levels(state: &AppState, tenant_id: Uuid, branch_id: Uuid, product_ids: &[Uuid]) {
    let rows: Result<Vec<(Uuid, String, i32, i32, String)>, _> = sqlx::query_as(
        "SELECT p.id, p.name, sl.on_hand - sl.reserved,
                COALESCE(p.low_stock_threshold, COALESCE((t.settings->'stock'->>'low_stock_threshold')::int, 3)), b.name
         FROM stock_levels sl JOIN products p ON p.id = sl.product_id JOIN tenants t ON t.id = p.tenant_id
         JOIN branches b ON b.id = sl.branch_id
         WHERE sl.branch_id = $1 AND sl.product_id = ANY($2) AND p.tenant_id = $3 AND p.is_active",
    )
    .bind(branch_id)
    .bind(product_ids)
    .bind(tenant_id)
    .fetch_all(&state.db)
    .await;
    let Ok(rows) = rows else { return };
    let today = chrono::Utc::now().format("%Y-%m-%d");
    for (pid, name, available, threshold, branch) in rows {
        let (kind, title) = if available <= 0 {
            ("out_of_stock", format!("Out of stock: {name}"))
        } else if available <= threshold {
            ("low_stock", format!("Low stock: {name}"))
        } else {
            continue;
        };
        notify::to_permission(
            state,
            tenant_id,
            Some(branch_id),
            "stock.add",
            Note::new(kind, title, format!("{} available at {branch}", available.max(0)), format!("/stock?product={pid}"))
                .dedupe(format!("{kind}:{branch_id}:{pid}:{today}")),
        )
        .await;
    }
}

// ───────────────────────────── Roadmap 203: receipts waiting for approval ─────────────────────────────

/// The title and message shown wherever a receipt meets one waiting for approval.
pub const PENDING_TITLE: &str = "Stock Receiving Pending Approval";
const PENDING_MESSAGE: &str = "This product or barcode is already included in a pending stock receiving request for this branch. Kindly contact the assigned approver to review and clear the pending request before submitting another stock receiving request for the same stock.";

/// A receipt waiting for approval that meets the one being received.
#[derive(Debug, Clone)]
struct Pending {
    id: Uuid,
    product_id: Uuid,
    branch_id: Option<Uuid>,
    quantity: i32,
    barcodes: Vec<String>,
    reference: String,
    requested_by: Option<Uuid>,
    /// `barcode` (a unique item label already waiting, any branch) · `duplicate` (the same delivery, same branch) ·
    /// `additional` (another delivery of the product waiting at this branch).
    kind: &'static str,
    /// Refused under the business's Stock Receiving Controls (or always: unique labels, the same delivery note).
    blocking: bool,
}

fn norm(v: &[String]) -> Vec<String> {
    let mut v: Vec<String> = v.iter().map(|c| c.trim().to_string()).filter(|c| !c.is_empty()).collect();
    v.sort();
    v.dedup();
    v
}

/// Receipts waiting for approval that meet a receipt of `product` at `branch` with `barcodes` (`tracked`: unique item
/// labels, checked across every branch). Only submissions are checked — approving a request never meets itself.
#[allow(clippy::too_many_arguments)]
async fn pending_for(
    conn: &mut PgConnection,
    tenant_id: Uuid,
    controls: &crate::settings::ReceivingControls,
    product: Uuid,
    branch: Uuid,
    tracked: bool,
    quantity: Option<i32>,
    barcodes: &[String],
    reference: &str,
    supplier: Option<Uuid>,
) -> AppResult<Vec<Pending>> {
    let codes = norm(barcodes);
    let rows: Vec<(Uuid, Value, Option<Uuid>, Option<Uuid>)> = sqlx::query_as(
        "SELECT a.id, a.payload, a.branch_id, a.requested_by FROM approvals a
          WHERE a.tenant_id = $1 AND a.action = 'stock.add' AND a.status = 'pending'
            AND (((a.payload->>'product_id')::uuid = $2 AND a.branch_id = $3)
                 OR ($4 AND cardinality($5::text[]) > 0 AND (a.payload->'barcodes') ?| $5))
          ORDER BY a.created_at",
    )
    .bind(tenant_id)
    .bind(product)
    .bind(branch)
    .bind(tracked)
    .bind(&codes)
    .fetch_all(&mut *conn)
    .await?;
    let mut out = Vec::new();
    for (id, payload, branch_id, requested_by) in rows {
        let theirs: Vec<String> = serde_json::from_value(payload["barcodes"].clone()).unwrap_or_default();
        let theirs = norm(&theirs);
        let p_id = payload["product_id"].as_str().and_then(|s| Uuid::parse_str(s).ok()).unwrap_or(product);
        let qty = payload["quantity"].as_i64().unwrap_or(0) as i32;
        let reference_their = payload["reference"].as_str().unwrap_or("").trim().to_lowercase();
        let supplier_their = payload["supplier_id"].as_str().and_then(|s| Uuid::parse_str(s).ok());
        let shared_label = tracked && theirs.iter().any(|c| codes.contains(c));
        let (kind, blocking) = if shared_label {
            ("barcode", true)
        } else if p_id == product && branch_id == Some(branch) {
            let same = quantity.is_some_and(|q| q == qty) && theirs == codes;
            let same_note = same && !reference.trim().is_empty() && reference.trim().to_lowercase() == reference_their && supplier == supplier_their;
            if same_note {
                ("duplicate", true)
            } else if same {
                ("duplicate", controls.block_duplicates)
            } else {
                ("additional", controls.block_pending_product)
            }
        } else {
            continue;
        };
        if !controls.check_pending && !blocking {
            continue;
        }
        out.push(Pending { id, product_id: p_id, branch_id, quantity: qty, barcodes: theirs, reference: reference_their, requested_by, kind, blocking });
    }
    Ok(out)
}

/// Roadmap 203: refuses a receipt that repeats one waiting for approval (checked inside the submitting transaction, after
/// locking the product — and each unique label — so two people submitting the same delivery at once cannot both pass).
async fn refuse_pending(conn: &mut PgConnection, ctx: &Ctx, s: &TenantSettings, b: &ReceiveBody, tracked: bool, branch: Uuid) -> AppResult<()> {
    let mut keys = vec![format!("rcv:{}:{}", ctx.tenant_id, b.product_id)];
    if tracked {
        keys.extend(norm(&b.barcodes).into_iter().map(|c| format!("rcv:{}:code:{c}", ctx.tenant_id)));
    }
    keys.sort();
    for k in &keys {
        sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))").bind(k).execute(&mut *conn).await?;
    }
    let found = pending_for(conn, ctx.tenant_id, &s.stock.receiving, b.product_id, branch, tracked, Some(b.quantity), &b.barcodes, &b.reference, b.supplier_id).await?;
    if let Some(p) = found.iter().find(|p| p.blocking) {
        let reference = format!("REQ-{}", p.id.simple().to_string()[..8].to_uppercase());
        let message = if p.kind == "barcode" {
            format!("A barcode scanned here is already in a pending stock receiving request ({reference}). Kindly contact the assigned approver to review and clear the pending request before submitting another stock receiving request for the same stock.")
        } else {
            format!("{PENDING_MESSAGE} ({reference})")
        };
        return Err(refused(PENDING_TITLE, message));
    }
    Ok(())
}

#[derive(Deserialize)]
struct PendingQuery {
    product_id: Uuid,
    branch_id: Option<Uuid>,
    /// Comma-separated codes being received (unique item labels are checked across every branch).
    #[serde(default)]
    barcodes: String,
    quantity: Option<i32>,
    #[serde(default)]
    reference: String,
    supplier_id: Option<Uuid>,
}

/// Roadmap 203: receipts waiting for approval that meet this one — shown when a product is chosen or a label scanned.
async fn receive_pending(State(state): State<AppState>, ctx: Ctx, Query(q): Query<PendingQuery>) -> AppResult<Json<Value>> {
    ctx.require("stock.add")?;
    let branch = ctx.branch_or_current(q.branch_id)?;
    let mut conn = state.db.acquire().await?;
    let s = settings::load(&mut conn, ctx.tenant_id).await?;
    let p = product_info(&mut conn, ctx.tenant_id, q.product_id).await?;
    let codes: Vec<String> = q.barcodes.split(',').map(str::to_string).collect();
    let found = pending_for(&mut conn, ctx.tenant_id, &s.stock.receiving, q.product_id, branch, p.track_items, q.quantity, &codes, &q.reference, q.supplier_id).await?;
    let reveal = ctx.can("barcodes.reveal");
    let mut items = Vec::new();
    for f in found {
        let (product_name, product_code): (String, String) =
            sqlx::query_as("SELECT name, code FROM products WHERE id = $1 AND tenant_id = $2").bind(f.product_id).bind(ctx.tenant_id).fetch_one(&mut *conn).await?;
        let (created_at, requester, branch_name): (DateTime<Utc>, Option<String>, Option<String>) = sqlx::query_as(
            "SELECT a.created_at, u.name, b.name FROM approvals a LEFT JOIN users u ON u.id = a.requested_by LEFT JOIN branches b ON b.id = a.branch_id WHERE a.id = $1",
        )
        .bind(f.id)
        .fetch_one(&mut *conn)
        .await?;
        // Request details follow the person's access: their own request, approvers and auditors see who decides it.
        let may_view = f.requested_by == Some(ctx.user_id) || ctx.can("approvals.approve") || ctx.can("audit.view");
        let position = super::approvals::waiting_on(&mut conn, ctx.tenant_id, f.id).await?;
        let tracked_codes = p.track_items || f.kind == "barcode";
        items.push(json!({
            "id": f.id,
            "reference": format!("REQ-{}", f.id.simple().to_string()[..8].to_uppercase()),
            "kind": f.kind,
            "blocking": f.blocking,
            "product_name": product_name,
            "product_code": product_code,
            "barcodes": f.barcodes.iter().map(|c| if tracked_codes && !reveal { super::barcodes::mask(c) } else { c.clone() }).collect::<Vec<_>>(),
            "branch_id": f.branch_id,
            "branch_name": branch_name,
            "quantity": f.quantity,
            "delivery_note": if f.reference.is_empty() { None } else { Some(f.reference.clone()) },
            "submitted_by": requester,
            "submitted_at": created_at,
            "status": "pending",
            "level": position.as_ref().map(|p| p.0),
            "levels": position.as_ref().map(|p| p.1),
            "approvers": if may_view { position.map(|p| p.2) } else { None },
            "may_view": may_view,
        }));
    }
    Ok(Json(json!({
        "items": items,
        "controls": s.stock.receiving,
        "title": PENDING_TITLE,
        "message": PENDING_MESSAGE,
    })))
}

/// Roadmap 203: *Notify approver* — the people who may decide the waiting receipt's current step are reminded (once
/// every 10 minutes per request and person), and the reminder is audited.
async fn receive_pending_notify(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>) -> AppResult<Json<Value>> {
    ctx.require("stock.add")?;
    let mut conn = state.db.acquire().await?;
    let s = settings::load(&mut conn, ctx.tenant_id).await?;
    if !s.stock.receiving.notify_approvers {
        return Err(refused("Notifying approvers is off", "Your business does not allow notifying approvers from stock receiving"));
    }
    let row: Option<(Option<Uuid>, String)> =
        sqlx::query_as("SELECT branch_id, summary FROM approvals WHERE id = $1 AND tenant_id = $2 AND action = 'stock.add' AND status = 'pending'")
            .bind(id)
            .bind(ctx.tenant_id)
            .fetch_optional(&mut *conn)
            .await?;
    let Some((branch, summary)) = row else {
        return Err(rule("That request is no longer waiting for approval"));
    };
    if let Some(b) = branch {
        if !ctx.branch_ids.contains(&b) {
            return Err(AppError::Forbidden("That request is at a branch you do not work at".into()));
        }
    }
    let recent: bool = sqlx::query_scalar(
        "SELECT EXISTS (SELECT 1 FROM audit_log WHERE tenant_id = $1 AND user_id = $2 AND action = 'approver_reminded' AND entity_id = $3
                         AND created_at > now() - interval '10 minutes')",
    )
    .bind(ctx.tenant_id)
    .bind(ctx.user_id)
    .bind(id)
    .fetch_one(&mut *conn)
    .await?;
    if recent {
        return Err(rule("The approvers were notified a few minutes ago — please wait before notifying them again"));
    }
    audit::record(&mut conn, &ctx, Entry::new("stock", "approver_reminded", "approval", id).after(json!({ "summary": summary, "from": "stock receiving" }))).await?;
    drop(conn);
    super::approvals::notify_approvers(&state, &ctx, id).await;
    Ok(Json(json!({ "notified": true })))
}

// ───────────────────────────── Roadmap 206: barcode-level stock ─────────────────────────────

/// A product's stock per shared barcode at each branch the person may see: received, sold, returned, transferred,
/// adjusted and on hand, with the units not assigned to a barcode — the product's total is their sum.
/// Roadmap 207: barcode stock reconciliation (read-only — nothing is cancelled, moved or corrected here).
///
/// * `sales` — completed sale lines since barcode-level stock went live (roadmap 206) that sold more units under a scanned
///   shared barcode than the barcode held at the branch (the rest came from units not assigned to any barcode).
///   `counted_before` = the product had been counted by barcode at that branch before the sale: those sales exceeded the
///   barcode's counted stock (the reported fault); the others sold unassigned stock of a product not yet counted.
/// * `positions` — products counted by barcode at a branch that still hold units under no barcode, or whose barcode
///   balances do not add up to the stock level.
async fn barcode_reconciliation(State(state): State<AppState>, ctx: Ctx) -> AppResult<Json<Value>> {
    ctx.require_any(&["stock.view", "stock.adjust"])?;
    let mut conn = state.db.acquire().await?;
    let since: Option<chrono::DateTime<chrono::Utc>> = sqlx::query_scalar("SELECT installed_on FROM _sqlx_migrations WHERE version = 64")
        .fetch_optional(&mut *conn)
        .await?;
    #[allow(clippy::type_complexity)]
    let sales: Vec<(Uuid, String, chrono::DateTime<chrono::Utc>, Uuid, String, Uuid, String, String, i32, i64, bool)> = sqlx::query_as(
        // Per sale, product and barcode, net of returns and corrections (units added by an approved Edit Sale are
        // allocated to the sale, not to one line).
        "WITH sold AS (
             SELECT s.id AS sale_id, s.tenant_id, s.receipt_no, s.created_at, s.branch_id, si.product_id, si.barcode,
                    SUM(si.quantity - si.returned_qty)::int AS sold
               FROM sale_items si JOIN sales s ON s.id = si.sale_id JOIN products p ON p.id = si.product_id
              WHERE s.tenant_id = $1 AND s.branch_id = ANY($2) AND s.status <> 'cancelled' AND s.created_at >= COALESCE($3, now())
                AND si.stock_item_id IS NULL AND si.barcode IS NOT NULL
                AND (p.barcode = si.barcode OR EXISTS (SELECT 1 FROM product_barcodes pb WHERE pb.product_id = si.product_id AND pb.barcode = si.barcode))
              GROUP BY s.id, s.tenant_id, s.receipt_no, s.created_at, s.branch_id, si.product_id, si.barcode),
         checked AS (
             SELECT x.*, COALESCE((SELECT SUM(a.quantity - a.returned) FROM stock_barcode_allocations a
                                    WHERE a.ref_type = 'sale' AND a.ref_id = x.sale_id AND a.product_id = x.product_id AND a.barcode = x.barcode), 0)::bigint AS under_code
               FROM sold x)
         SELECT c.sale_id, c.receipt_no, c.created_at, b.id, b.name, p.id, p.name, c.barcode, c.sold, c.under_code,
                EXISTS (SELECT 1 FROM stock_adjustments ad
                         WHERE ad.tenant_id = c.tenant_id AND ad.branch_id = c.branch_id AND ad.product_id = c.product_id AND ad.kind = 'count'
                           AND ad.status = 'applied' AND ad.barcode_counts IS NOT NULL AND COALESCE(ad.decided_at, ad.created_at) <= c.created_at) AS counted_before
           FROM checked c JOIN products p ON p.id = c.product_id JOIN branches b ON b.id = c.branch_id
          WHERE c.sold > c.under_code
          ORDER BY counted_before DESC, c.created_at DESC
          LIMIT 500",
    )
    .bind(ctx.tenant_id)
    .bind(&ctx.branch_ids)
    .bind(since)
    .fetch_all(&mut *conn)
    .await?;
    #[allow(clippy::type_complexity)]
    let positions: Vec<(Uuid, String, Uuid, String, i32, i64, Option<chrono::DateTime<chrono::Utc>>)> = sqlx::query_as(
        "SELECT b.id, b.name, p.id, p.name, sl.on_hand,
                COALESCE((SELECT SUM(l.on_hand) FROM barcode_levels l WHERE l.branch_id = sl.branch_id AND l.product_id = sl.product_id), 0)::bigint AS held,
                sl.barcode_counted_at
           FROM stock_levels sl
           JOIN products p ON p.id = sl.product_id
           JOIN branches b ON b.id = sl.branch_id
          WHERE sl.tenant_id = $1 AND sl.branch_id = ANY($2) AND NOT p.track_items AND sl.barcode_counted_at IS NOT NULL
            AND sl.on_hand <> COALESCE((SELECT SUM(l.on_hand) FROM barcode_levels l WHERE l.branch_id = sl.branch_id AND l.product_id = sl.product_id), 0)
          ORDER BY b.name, p.name
          LIMIT 500",
    )
    .bind(ctx.tenant_id)
    .bind(&ctx.branch_ids)
    .fetch_all(&mut *conn)
    .await?;
    Ok(Json(json!({
        "since": since,
        "sales": sales.into_iter().map(|(sale_id, receipt_no, at, branch_id, branch_name, product_id, product_name, barcode, sold, under_code, counted_before)| {
            let excess = i64::from(sold) - under_code;
            json!({
                "sale_id": sale_id, "receipt_no": receipt_no, "at": at, "branch_id": branch_id, "branch_name": branch_name,
                "product_id": product_id, "product_name": product_name, "barcode": barcode,
                "available_before": under_code, "sold": sold, "excess": excess, "counted_before": counted_before,
                "discrepancy": if counted_before {
                    format!("{excess} unit(s) sold under {barcode} beyond its counted stock — taken from units under no barcode, so the barcode balances at {branch_name} no longer match the shelf")
                } else {
                    format!("{excess} unit(s) sold under {barcode} from units not yet assigned to any barcode (product not yet counted by barcode)")
                },
                "action": format!("Count {product_name} by barcode at {branch_name} (stock take, scanning every unit). Keep the sale as recorded; if the receipt itself is wrong, correct it through Edit Sale or a return — nothing is changed automatically."),
            })
        }).collect::<Vec<_>>(),
        "positions": positions.into_iter().map(|(branch_id, branch_name, product_id, product_name, on_hand, held, counted_at)| json!({
            "branch_id": branch_id, "branch_name": branch_name, "product_id": product_id, "product_name": product_name,
            "on_hand": on_hand, "held_by_barcodes": held, "unassigned": i64::from(on_hand) - held, "counted_at": counted_at,
            "action": format!("Count {product_name} by barcode at {branch_name}, scanning every unit — units under no barcode cannot be sold by scanning."),
        })).collect::<Vec<_>>(),
    })))
}

async fn barcode_stock(State(state): State<AppState>, ctx: Ctx, Path(product_id): Path<Uuid>) -> AppResult<Json<Value>> {
    ctx.require_any(&["stock.view", "products.view"])?;
    let mut conn = state.db.acquire().await?;
    let p = product_info(&mut conn, ctx.tenant_id, product_id).await?;
    let rows: Vec<(Uuid, String, String, i64, i64, i64, i64, i64, i32)> = sqlx::query_as(
        "WITH codes AS (
             SELECT branch_id, barcode FROM barcode_levels WHERE tenant_id = $1 AND product_id = $2 AND branch_id = ANY($3)
             UNION SELECT branch_id, barcode FROM stock_movements WHERE tenant_id = $1 AND product_id = $2 AND branch_id = ANY($3) AND barcode IS NOT NULL)
         SELECT c.branch_id, b.name, c.barcode,
                COALESCE(SUM(m.quantity) FILTER (WHERE m.kind IN ('received','opening')), 0)::bigint,
                COALESCE(-SUM(m.quantity) FILTER (WHERE m.kind IN ('sale','order_completion')), 0)::bigint,
                COALESCE(SUM(m.quantity) FILTER (WHERE m.kind IN ('sale_reversal','customer_return')), 0)::bigint,
                COALESCE(SUM(m.quantity) FILTER (WHERE m.kind IN ('transfer_in','transfer_out')), 0)::bigint,
                COALESCE(SUM(m.quantity) FILTER (WHERE m.kind NOT IN ('received','opening','sale','order_completion','sale_reversal','customer_return','transfer_in','transfer_out')), 0)::bigint,
                COALESCE((SELECT l.on_hand FROM barcode_levels l WHERE l.branch_id = c.branch_id AND l.product_id = $2 AND l.barcode = c.barcode), 0)
           FROM codes c JOIN branches b ON b.id = c.branch_id
           LEFT JOIN stock_movements m ON m.tenant_id = $1 AND m.product_id = $2 AND m.branch_id = c.branch_id AND m.barcode = c.barcode
          GROUP BY c.branch_id, b.name, c.barcode, b.created_at
          ORDER BY b.created_at, c.barcode",
    )
    .bind(ctx.tenant_id)
    .bind(product_id)
    .bind(&ctx.branch_ids)
    .fetch_all(&mut *conn)
    .await?;
    let levels: Vec<(Uuid, String, i32, i32)> = sqlx::query_as(
        "SELECT sl.branch_id, b.name, sl.on_hand, sl.reserved FROM stock_levels sl JOIN branches b ON b.id = sl.branch_id
          WHERE sl.tenant_id = $1 AND sl.product_id = $2 AND sl.branch_id = ANY($3) ORDER BY b.created_at",
    )
    .bind(ctx.tenant_id)
    .bind(product_id)
    .bind(&ctx.branch_ids)
    .fetch_all(&mut *conn)
    .await?;
    let branches: Vec<Value> = levels
        .iter()
        .map(|(id, name, on_hand, reserved)| {
            let held: i32 = rows.iter().filter(|r| r.0 == *id).map(|r| r.8).sum();
            json!({ "branch_id": id, "branch_name": name, "on_hand": on_hand, "reserved": reserved, "held_by_barcodes": held, "unassigned": (on_hand - held).max(0) })
        })
        .collect();
    Ok(Json(json!({
        "product_id": product_id,
        "tracked_per_item": p.track_items,
        "barcodes": rows.iter().map(|(bid, bname, code, received, sold, returned, transfers, other, on_hand)| json!({
            "branch_id": bid, "branch_name": bname, "barcode": code, "received": received, "sold": sold, "returned": returned,
            "transfers": transfers, "other": other, "available": on_hand,
        })).collect::<Vec<_>>(),
        "branches": branches,
    })))
}
