//! Products (master catalogue), categories, suppliers, product photos and barcode lookup.

use axum::body::Bytes;
use axum::extract::{DefaultBodyLimit, Multipart, Path, Query, State};
use axum::http::header;
use axum::response::IntoResponse;
use axum::routing::{get, post, put};
use axum::{Json, Router};
use chrono::{DateTime, Utc};
use rust_decimal::Decimal;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::PgConnection;
use uuid::Uuid;

use super::{costs_hidden, like, Counted, Outcome, Page, Paged};
use crate::audit::{self, Entry};
use crate::auth::Ctx;
use crate::error::{bad, refused, rule, AppError, AppResult};
use crate::routes::approvals::ApprovalRow;
use crate::settings;
use crate::state::AppState;
use crate::workflow;

pub fn routes() -> Router<AppState> {
    Router::new()
        .route("/products", get(list).post(create))
        .route("/products/lookup", get(lookup))
        .route("/products/generate-barcode", axum::routing::post(generate_barcode))
        .route("/products/barcode-conflicts", get(barcode_conflicts))
        .route("/products/{id}", get(detail).put(update))
        .route("/products/{id}/status", post(set_status))
        .route("/products/{id}/tracking-check", get(tracking_check))
        .route("/products/{id}/barcodes", axum::routing::post(add_barcode))
        .route("/products/{id}/barcodes/{code}", axum::routing::delete(remove_barcode))
        .route("/products/tracking-summary", get(tracking_summary))
        .route("/products/tracking/preview", post(tracking_preview))
        .route("/products/tracking/apply", post(tracking_apply))
        .route("/products/matching-ids", get(matching_ids))
        .route("/products/bulk-preview", post(bulk_preview))
        .route("/products/bulk-deactivate", post(bulk_deactivate))
        .route("/products/{id}/photos", post(upload_photo).layer(DefaultBodyLimit::max(4 * 1024 * 1024)))
        .route("/products/{id}/photos/{photo_id}", axum::routing::delete(delete_photo))
        .route("/products/{id}/photos/{photo_id}/primary", post(set_primary))
        .route("/photos/{id}", get(photo))
        .route("/categories", get(list_categories).post(create_category))
        .route("/categories/{id}", put(update_category))
        .route("/suppliers", get(list_suppliers).post(create_supplier))
        .route("/suppliers/{id}", put(update_supplier))
}

#[derive(Serialize, sqlx::FromRow)]
pub struct ProductRow {
    pub id: Uuid,
    pub code: String,
    pub name: String,
    pub nickname: String,
    pub description: String,
    pub category_id: Option<Uuid>,
    pub category_name: Option<String>,
    pub supplier_id: Option<Uuid>,
    pub supplier_name: Option<String>,
    /// Roadmap 131: None = no selling price set yet. Roadmap 176: the selling price **at the branch** (its own price,
    /// else the default) — what the till, orders and lists use.
    pub marked_price: Option<Decimal>,
    /// Roadmap 176: the product's default price (branches without their own price use it) — what the product form edits.
    pub default_price: Option<Decimal>,
    /// Roadmap 176: the branch has its own price for this product.
    pub has_branch_price: bool,
    pub max_discount: Option<Decimal>,
    pub cost_price: Option<Decimal>,
    pub barcode: Option<String>,
    pub track_items: bool,
    pub is_active: bool,
    pub available_for_orders: bool,
    pub transfer_allowed: bool,
    pub loyalty_eligible: bool,
    pub loyalty_threshold: Option<Decimal>,
    pub loyalty_points_per: Option<i32>,
    pub low_stock_threshold: Option<i32>,
    pub all_branches: bool,
    pub custom_fields: Value,
    pub on_hand: i32,
    pub reserved: i32,
    pub available: i32,
    pub primary_photo_id: Option<Uuid>,
    pub photo_count: i64,
    pub updated_at: DateTime<Utc>,
    /// Roadmap 176: with *All accessible branches*, each branch's stock and price (the row's stock is their total).
    #[sqlx(skip)]
    #[serde(skip_serializing_if = "Option::is_none")]
    pub branches: Option<Vec<Value>>,
}

/// Shared SELECT for product rows with stock and price for branch `$2`.
pub const PRODUCT_SELECT: &str = "
    SELECT p.id, p.code, p.name, p.nickname, p.description, p.category_id, c.name AS category_name,
           p.supplier_id, s.name AS supplier_name, effective_price(p.id, $2, p.marked_price) AS marked_price,
           p.marked_price AS default_price,
           EXISTS (SELECT 1 FROM product_branch_prices bp WHERE bp.product_id = p.id AND bp.branch_id = $2) AS has_branch_price,
           p.max_discount, p.cost_price, p.barcode,
           p.track_items, p.is_active, p.available_for_orders, p.transfer_allowed, p.loyalty_eligible,
           p.loyalty_threshold, p.loyalty_points_per, p.low_stock_threshold, p.all_branches, p.custom_fields,
           COALESCE(sl.on_hand, 0) AS on_hand, COALESCE(sl.reserved, 0) AS reserved,
           COALESCE(sl.on_hand, 0) - COALESCE(sl.reserved, 0) AS available,
           (SELECT ph.id FROM product_photos ph WHERE ph.product_id = p.id ORDER BY ph.is_primary DESC, ph.sort_order LIMIT 1) AS primary_photo_id,
           (SELECT COUNT(*) FROM product_photos ph WHERE ph.product_id = p.id) AS photo_count,
           p.updated_at
    FROM products p
    LEFT JOIN categories c ON c.id = p.category_id
    LEFT JOIN suppliers s ON s.id = p.supplier_id
    LEFT JOIN stock_levels sl ON sl.product_id = p.id AND sl.branch_id = $2";

#[derive(Deserialize)]
struct ListQuery {
    q: Option<String>,
    category_id: Option<Uuid>,
    status: Option<String>,
    branch_id: Option<Uuid>,
    /// Roadmap 140/151: all | set (a selling price, 0 included) | missing (no selling price yet, NULL) | zero (exactly 0)
    /// | zero_or_missing | above_zero. A price of 0 and no price are different things and stay different.
    /// Roadmap 154: missing_image (no stored photo with image data — a photo failing to load in a browser is not missing).
    price: Option<String>,
    /// Roadmap 169: all | shared | individual (Product Barcode Nature).
    tracking: Option<String>,
    /// Roadmap 176: the catalogue's branch filter — `branch` (products sold at `branch_id`, else the Current Branch, with
    /// that branch's stock and price) or `all` (products sold at any branch the person may see, stock added up, each
    /// branch's stock and price in `branches`). Absent: every product, priced at the branch (other screens' searches).
    available_at: Option<String>,
    #[serde(flatten)]
    page: Page,
}

/// Roadmap 176: products sold at one of `$11` (`$10` = branch | all); with `all`, also products not yet given a branch.
const AVAILABILITY_FILTER: &str = "($10::text IS NULL OR p.all_branches
            OR EXISTS (SELECT 1 FROM product_branches pb WHERE pb.product_id = p.id AND pb.branch_id = ANY($11))
            OR ($10 = 'all' AND NOT EXISTS (SELECT 1 FROM product_branches pb WHERE pb.product_id = p.id)))";

/// The availability mode and the branches it covers.
fn availability(ctx: &Ctx, mode: &Option<String>, branch: Uuid) -> AppResult<(Option<&'static str>, Vec<Uuid>)> {
    match mode.as_deref() {
        None | Some("") => Ok((None, vec![])),
        Some("branch") => Ok((Some("branch"), vec![branch])),
        Some("all") => Ok((Some("all"), ctx.branch_ids.clone())),
        Some(_) => Err(bad("Branch filter: branch or all")),
    }
}

/// Roadmap 200: operational searches see active products only; inactive ones are reached deliberately through
/// Products → Inactive / All (people who may view products).
fn product_status(ctx: &Ctx, status: &Option<String>) -> AppResult<String> {
    match status.as_deref() {
        None | Some("") | Some("active") => Ok("active".into()),
        Some(s @ ("inactive" | "all")) if ctx.can("products.view") => Ok(s.into()),
        Some("inactive" | "all") => Ok("active".into()),
        Some(_) => Err(bad("Status: active, inactive or all")),
    }
}

/// Roadmap 200: the message shown wherever an inactive product is scanned or chosen for a new transaction.
pub const INACTIVE: &str = "This product is inactive and must be reactivated before use.";

async fn list(State(state): State<AppState>, ctx: Ctx, Query(q): Query<ListQuery>) -> AppResult<Json<Paged<ProductRow>>> {
    ctx.require_any(&["products.view", "stock.view", "sales.create"])?;
    let status = product_status(&ctx, &q.status)?;
    let branch = ctx.branch_or_current(q.branch_id)?;
    check_price_filter(&q.price)?;
    check_tracking_filter(&q.tracking)?;
    let (mode, scope) = availability(&ctx, &q.available_at, branch)?;
    let select = PRODUCT_SELECT.replacen("SELECT", "SELECT COUNT(*) OVER() AS total_count,", 1);
    let mut rows: Vec<Counted<ProductRow>> = sqlx::query_as(&format!(
        "{select} WHERE p.tenant_id = $1
           AND ($3::text IS NULL OR p.name ILIKE $3 OR p.nickname ILIKE $3 OR p.code ILIKE $3 OR p.barcode ILIKE $3)
           AND ($4::uuid IS NULL OR p.category_id = $4)
           AND ($5::text IS NULL OR $5 = 'all' OR ($5 = 'active' AND p.is_active) OR ($5 = 'inactive' AND NOT p.is_active))
           AND {PRICE_FILTER}
           AND {TRACKING_FILTER}
           AND {AVAILABILITY_FILTER}
         ORDER BY p.is_active DESC, p.name LIMIT $6 OFFSET $7"
    ))
    .bind(ctx.tenant_id)
    .bind(branch)
    .bind(like(&q.q))
    .bind(q.category_id)
    .bind(&status)
    .bind(q.page.limit())
    .bind(q.page.offset())
    .bind(&q.price)
    .bind(&q.tracking)
    .bind(mode)
    .bind(&scope)
    .fetch_all(&state.db)
    .await?;
    if costs_hidden(&mut *state.db.acquire().await?, &ctx).await? {
        rows.iter_mut().for_each(|r| r.row.cost_price = None);
    }
    if mode == Some("all") {
        across_branches(&mut *state.db.acquire().await?, &ctx, &mut rows).await?;
    }
    Ok(Json(rows.into()))
}

/// Roadmap 176: *All accessible branches* — each product's stock and price at every branch the person may see that
/// sells it; the row's stock is their total, its price the default (each branch's own price is in `branches`).
async fn across_branches(conn: &mut PgConnection, ctx: &Ctx, rows: &mut [Counted<ProductRow>]) -> AppResult<()> {
    let ids: Vec<Uuid> = rows.iter().map(|r| r.row.id).collect();
    let per: Vec<(Uuid, Uuid, String, i32, i32, Option<Decimal>, bool)> = sqlx::query_as(
        "SELECT p.id, b.id, b.name, COALESCE(sl.on_hand,0), COALESCE(sl.reserved,0), effective_price(p.id, b.id, p.marked_price),
                EXISTS (SELECT 1 FROM product_branch_prices bp WHERE bp.product_id = p.id AND bp.branch_id = b.id)
         FROM products p JOIN branches b ON b.tenant_id = p.tenant_id AND b.is_active AND b.id = ANY($3)
         LEFT JOIN stock_levels sl ON sl.product_id = p.id AND sl.branch_id = b.id
         WHERE p.tenant_id = $1 AND p.id = ANY($2)
           AND (p.all_branches OR EXISTS (SELECT 1 FROM product_branches pb WHERE pb.product_id = p.id AND pb.branch_id = b.id))
         ORDER BY b.created_at",
    )
    .bind(ctx.tenant_id)
    .bind(&ids)
    .bind(&ctx.branch_ids)
    .fetch_all(&mut *conn)
    .await?;
    for r in rows.iter_mut() {
        let mine: Vec<_> = per.iter().filter(|x| x.0 == r.row.id).collect();
        r.row.on_hand = mine.iter().map(|x| x.3).sum();
        r.row.reserved = mine.iter().map(|x| x.4).sum();
        r.row.available = r.row.on_hand - r.row.reserved;
        r.row.marked_price = r.row.default_price;
        r.row.has_branch_price = mine.iter().any(|x| x.6);
        r.row.branches = Some(
            mine.iter()
                .map(|(_, bid, name, on_hand, reserved, price, own)| json!({
                    "branch_id": bid, "branch_name": name, "on_hand": on_hand, "available": on_hand - reserved, "price": price, "own_price": own,
                }))
                .collect(),
        );
    }
    Ok(())
}

/// Roadmap 151: the price-status filter, shared by the list and "select all matching" (`$8`).
/// Roadmap 176: the price at branch `$2` (its own price, else the default; the default when `$2` is NULL).
const PRICE_FILTER: &str = "($8::text IS NULL OR $8 = 'all'
            OR ($8 = 'set' AND effective_price(p.id, $2, p.marked_price) IS NOT NULL)
            OR ($8 = 'missing' AND effective_price(p.id, $2, p.marked_price) IS NULL)
            OR ($8 = 'zero' AND effective_price(p.id, $2, p.marked_price) = 0)
            OR ($8 = 'zero_or_missing' AND (effective_price(p.id, $2, p.marked_price) IS NULL OR effective_price(p.id, $2, p.marked_price) = 0))
            OR ($8 = 'above_zero' AND effective_price(p.id, $2, p.marked_price) > 0)
            OR ($8 = 'missing_image' AND NOT EXISTS (SELECT 1 FROM product_photos ph WHERE ph.product_id = p.id AND octet_length(ph.data) > 0 AND ph.mime LIKE 'image/%')))";

/// Roadmap 169: the barcode-tracking filter (`$9`).
const TRACKING_FILTER: &str = "($9::text IS NULL OR $9 = 'all' OR ($9 = 'individual' AND p.track_items) OR ($9 = 'shared' AND NOT p.track_items))";

fn check_tracking_filter(tracking: &Option<String>) -> AppResult<()> {
    if matches!(tracking.as_deref(), None | Some("all" | "shared" | "individual")) {
        Ok(())
    } else {
        Err(bad("Tracking: all, shared or individual"))
    }
}

fn check_price_filter(price: &Option<String>) -> AppResult<()> {
    if matches!(price.as_deref(), None | Some("all" | "set" | "missing" | "zero" | "zero_or_missing" | "above_zero" | "missing_image")) {
        Ok(())
    } else {
        Err(bad("Price status: all, set, missing, zero, zero_or_missing or above_zero"))
    }
}

/// The most products one bulk action takes.
const BULK_PRODUCTS_MAX: usize = 500;

/// Roadmap 151: *Select all matching results* — the ids of every product matching the catalogue's filters (not only
/// the page shown), up to the bulk limit; `total` says how many match.
async fn matching_ids(State(state): State<AppState>, ctx: Ctx, Query(q): Query<ListQuery>) -> AppResult<Json<Value>> {
    ctx.require("products.view")?;
    let status = product_status(&ctx, &q.status)?;
    check_price_filter(&q.price)?;
    check_tracking_filter(&q.tracking)?;
    // Roadmap 176: the same branch filter as the list (and the price filter at that branch).
    let branch = ctx.branch_or_current(q.branch_id)?;
    let (mode, scope) = availability(&ctx, &q.available_at, branch)?;
    let rows: Vec<(Uuid, i64)> = sqlx::query_as(&format!(
        "SELECT p.id, COUNT(*) OVER() FROM products p WHERE p.tenant_id = $1 AND $2::uuid IS NOT DISTINCT FROM $2
           AND ($3::text IS NULL OR p.name ILIKE $3 OR p.nickname ILIKE $3 OR p.code ILIKE $3 OR p.barcode ILIKE $3)
           AND ($4::uuid IS NULL OR p.category_id = $4)
           AND ($5::text IS NULL OR $5 = 'all' OR ($5 = 'active' AND p.is_active) OR ($5 = 'inactive' AND NOT p.is_active))
           AND {PRICE_FILTER}
           AND {TRACKING_FILTER}
           AND {AVAILABILITY_FILTER}
         ORDER BY p.is_active DESC, p.name LIMIT $6 OFFSET $7"
    ))
    .bind(ctx.tenant_id)
    .bind(if mode == Some("all") { None } else { Some(branch) })
    .bind(like(&q.q))
    .bind(q.category_id)
    .bind(&status)
    .bind(BULK_PRODUCTS_MAX as i64)
    .bind(0i64)
    .bind(&q.price)
    .bind(&q.tracking)
    .bind(mode)
    .bind(&scope)
    .fetch_all(&state.db)
    .await?;
    let total = rows.first().map(|r| r.1).unwrap_or(0);
    Ok(Json(json!({ "ids": rows.iter().map(|r| r.0).collect::<Vec<_>>(), "total": total, "capped": total as usize > BULK_PRODUCTS_MAX })))
}

#[derive(Deserialize)]
struct BulkIds {
    ids: Vec<Uuid>,
    #[serde(default)]
    reason: String,
}

fn bulk_ids(ids: &[Uuid]) -> AppResult<Vec<Uuid>> {
    let mut ids = ids.to_vec();
    ids.sort();
    ids.dedup();
    if ids.is_empty() || ids.len() > BULK_PRODUCTS_MAX {
        return Err(bad(format!("Choose 1 to {BULK_PRODUCTS_MAX} products")));
    }
    Ok(ids)
}

/// Roadmap 151: what a bulk deactivation would do, product by product — shown before it is confirmed.
async fn bulk_preview(State(state): State<AppState>, ctx: Ctx, Json(b): Json<BulkIds>) -> AppResult<Json<Value>> {
    ctx.require("products.deactivate")?;
    let ids = bulk_ids(&b.ids)?;
    let rows: Vec<(Uuid, String, bool, bool)> = sqlx::query_as(
        "SELECT p.id, p.name, p.is_active,
                EXISTS (SELECT 1 FROM approvals a WHERE a.tenant_id = p.tenant_id AND a.action = 'product.deactivate'
                          AND a.entity_id = p.id AND a.status = 'pending')
           FROM products p WHERE p.tenant_id = $1 AND p.id = ANY($2) ORDER BY p.name",
    )
    .bind(ctx.tenant_id)
    .bind(&ids)
    .fetch_all(&state.db)
    .await?;
    let approval = workflow::needs_approval(&mut *state.db.acquire().await?, &ctx, "product.deactivate", workflow::Gate::default()).await?;
    let items: Vec<Value> = rows
        .iter()
        .map(|(id, name, active, waiting)| {
            let status = if !active { "already_inactive" } else if *waiting { "already_waiting" } else { "eligible" };
            json!({ "id": id, "name": name, "status": status })
        })
        .collect();
    let missing = ids.len() - rows.len();
    Ok(Json(json!({ "items": items, "not_found": missing, "needs_approval": approval })))
}

/// Roadmap 151: deactivate several products in one submission. Each product goes through the same single-product
/// path in its own transaction (approval when the workflow asks for it — products stay active until approved; one
/// waiting request per product); nothing is skipped silently — every product gets an outcome. All requests share one
/// bulk reference. A retry is safe: already inactive / already waiting products are reported, never doubled.
async fn bulk_deactivate(State(state): State<AppState>, ctx: Ctx, Json(b): Json<BulkIds>) -> AppResult<Json<Value>> {
    ctx.require("products.deactivate")?;
    let ids = bulk_ids(&b.ids)?;
    let bulk_ref = Uuid::new_v4();
    let reason = b.reason.trim().to_string();
    let mut items = Vec::new();
    let mut approvals: Vec<Uuid> = Vec::new();
    let (mut done, mut pending, mut inactive, mut waiting, mut failed) = (0, 0, 0, 0, 0);
    for id in ids {
        // A lookup failure never stops the bulk (products already handled keep their audit and notifications).
        let row: Option<(String, bool)> = match sqlx::query_as("SELECT name, is_active FROM products WHERE id = $1 AND tenant_id = $2")
            .bind(id)
            .bind(ctx.tenant_id)
            .fetch_optional(&state.db)
            .await
        {
            Ok(r) => r,
            Err(e) => {
                failed += 1;
                items.push(json!({ "id": id, "name": null, "outcome": "failed", "message": super::approvals::bulk_failure(&AppError::Db(e), "Bulk deactivation") }));
                continue;
            }
        };
        let Some((name, active)) = row else {
            failed += 1;
            items.push(json!({ "id": id, "name": null, "outcome": "failed", "message": "Product not found" }));
            continue;
        };
        if !active {
            inactive += 1;
            items.push(json!({ "id": id, "name": name, "outcome": "already_inactive" }));
            continue;
        }
        match deactivate_one(&state, &ctx, id, &reason, Some(bulk_ref)).await {
            Ok(None) => {
                done += 1;
                items.push(json!({ "id": id, "name": name, "outcome": "deactivated" }));
            }
            Ok(Some(approval)) => {
                pending += 1;
                approvals.push(approval);
                items.push(json!({ "id": id, "name": name, "outcome": "pending_approval", "approval_id": approval }));
            }
            Err(AppError::Refused { title, message }) if title == "Already waiting for approval" => {
                waiting += 1;
                items.push(json!({ "id": id, "name": name, "outcome": "already_waiting", "message": message }));
            }
            Err(e) => {
                failed += 1;
                items.push(json!({ "id": id, "name": name, "outcome": "failed", "message": super::approvals::bulk_failure(&e, "Bulk deactivation") }));
            }
        }
    }
    let mut tx = state.db.begin().await?;
    audit::record(
        &mut tx,
        &ctx,
        Entry::new("products", "bulk_deactivate", "product", bulk_ref)
            .after(json!({
                "bulk_ref": bulk_ref, "selected": items.len(), "deactivated": done, "pending_approval": pending,
                "already_inactive": inactive, "already_waiting": waiting, "failed": failed, "session_branch": ctx.branch_id,
                "items": items.iter().map(|i| json!({ "id": i["id"], "name": i["name"], "outcome": i["outcome"] })).collect::<Vec<_>>(),
            }))
            .comments(&reason),
    )
    .await?;
    tx.commit().await?;
    // Approvers are told once for the whole submission (not once per product).
    if !approvals.is_empty() {
        super::approvals::notify_approvers_bulk(&state, &ctx, &approvals, "Bulk product deactivation").await;
    }
    if done > 0 {
        state.emit(ctx.tenant_id, None, "stock", json!({}));
        crate::notify::to_permission(
            &state,
            ctx.tenant_id,
            None,
            "products.view",
            crate::notify::Note::new("product_deactivated", format!("{done} product(s) deactivated"), format!("Deactivated together by {}", ctx.name), "/products?status=inactive"),
        )
        .await;
    }
    Ok(Json(json!({
        "bulk_ref": bulk_ref,
        "summary": { "selected": items.len(), "deactivated": done, "pending_approval": pending, "already_inactive": inactive,
                     "already_waiting": waiting, "failed": failed },
        "items": items,
    })))
}

/// Deactivate one product, or ask for approval when the workflow requires it (Some(approval id)). Shared by the
/// single-product action and bulk deactivation; refuses a second waiting request for the same product.
async fn deactivate_one(state: &AppState, ctx: &Ctx, id: Uuid, reason: &str, bulk_ref: Option<Uuid>) -> AppResult<Option<Uuid>> {
    let mut tx = state.db.begin().await?;
    let name: String = sqlx::query_scalar("SELECT name FROM products WHERE id=$1 AND tenant_id=$2 FOR UPDATE")
        .bind(id)
        .bind(ctx.tenant_id)
        .fetch_optional(&mut *tx)
        .await?
        .ok_or(AppError::NotFound("Product"))?;
    if workflow::needs_approval(&mut tx, ctx, "product.deactivate", workflow::Gate::default()).await? {
        let waiting: bool = sqlx::query_scalar(
            "SELECT EXISTS (SELECT 1 FROM approvals WHERE tenant_id = $1 AND action = 'product.deactivate' AND entity_id = $2 AND status = 'pending')",
        )
        .bind(ctx.tenant_id)
        .bind(id)
        .fetch_one(&mut *tx)
        .await?;
        if waiting {
            return Err(crate::error::refused("Already waiting for approval", format!("A request to deactivate {name} is already waiting in Approvals")));
        }
        let approval = workflow::submit(
            &mut tx,
            ctx,
            workflow::Request {
                action: "product.deactivate",
                entity_type: "product",
                entity_id: id,
                branch_id: None,
                summary: format!("Deactivate product: {name}"),
                amount: None,
                payload: json!({ "is_active": false }),
            },
        )
        .await?;
        sqlx::query("UPDATE approvals SET note = $2, bulk_ref = $3 WHERE id = $1").bind(approval).bind(reason).bind(bulk_ref).execute(&mut *tx).await?;
        tx.commit().await?;
        return Ok(Some(approval));
    }
    apply_status(&mut tx, ctx, id, false, None).await?;
    tx.commit().await?;
    Ok(None)
}

async fn detail(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>) -> AppResult<Json<Value>> {
    ctx.require_any(&["products.view", "stock.view", "sales.create"])?;
    let mut product: ProductRow = sqlx::query_as(&format!("{PRODUCT_SELECT} WHERE p.tenant_id = $1 AND p.id = $3"))
        .bind(ctx.tenant_id)
        .bind(ctx.branch_id)
        .bind(id)
        .fetch_optional(&state.db)
        .await?
        .ok_or(AppError::NotFound("Product"))?;
    if costs_hidden(&mut *state.db.acquire().await?, &ctx).await? {
        product.cost_price = None;
    }
    let photos: Vec<(Uuid, bool)> =
        sqlx::query_as("SELECT id, is_primary FROM product_photos WHERE product_id = $1 ORDER BY is_primary DESC, sort_order")
            .bind(id)
            .fetch_all(&state.db)
            .await?;
    let branch_ids: Vec<Uuid> = sqlx::query_scalar("SELECT branch_id FROM product_branches WHERE product_id = $1")
        .bind(id)
        .fetch_all(&state.db)
        .await?;
    let stock: Vec<(Uuid, String, i32, i32)> = sqlx::query_as(
        "SELECT b.id, b.name, COALESCE(sl.on_hand, 0), COALESCE(sl.reserved, 0)
         FROM branches b LEFT JOIN stock_levels sl ON sl.branch_id = b.id AND sl.product_id = $2
         WHERE b.tenant_id = $1 AND b.is_active AND b.id = ANY($3) ORDER BY b.created_at",
    )
    .bind(ctx.tenant_id)
    .bind(id)
    .bind(&ctx.branch_ids)
    .fetch_all(&state.db)
    .await?;
    let pending: Option<Uuid> = sqlx::query_scalar(
        "SELECT id FROM approvals WHERE entity_type = 'product' AND entity_id = $1 AND status = 'pending' LIMIT 1",
    )
    .bind(id)
    .fetch_optional(&state.db)
    .await?;
    let barcodes: Vec<String> = sqlx::query_scalar("SELECT barcode FROM product_barcodes WHERE product_id = $1 AND tenant_id = $2 ORDER BY created_at")
        .bind(id)
        .bind(ctx.tenant_id)
        .fetch_all(&state.db)
        .await?;
    // Roadmap 176: its price at each branch the person may see, and how many branches the business has.
    let prices = super::prices::for_product(&mut *state.db.acquire().await?, &ctx, id).await?;
    let branch_count: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM branches WHERE tenant_id = $1 AND is_active").bind(ctx.tenant_id).fetch_one(&state.db).await?;
    Ok(Json(json!({
        "product": product,
        "prices": prices,
        "branch_count": branch_count,
        // Roadmap 173: its other shared barcodes (the main one is `product.barcode`).
        "barcodes": barcodes,
        "photos": photos.into_iter().map(|(id, p)| json!({ "id": id, "is_primary": p, "url": format!("/api/photos/{id}") })).collect::<Vec<_>>(),
        "branch_ids": branch_ids,
        "stock_by_branch": stock.into_iter().map(|(bid, name, on_hand, reserved)| json!({
            "branch_id": bid, "branch_name": name, "on_hand": on_hand, "reserved": reserved, "available": on_hand - reserved,
            "is_current": bid == ctx.branch_id,
        })).collect::<Vec<_>>(),
        "pending_approval_id": pending,
    })))
}

#[derive(Deserialize, Serialize, Clone)]
pub struct ProductBody {
    pub code: Option<String>,
    pub name: String,
    #[serde(default)]
    pub nickname: String,
    #[serde(default)]
    pub description: String,
    pub category_id: Option<Uuid>,
    pub supplier_id: Option<Uuid>,
    /// Roadmap 131: blank = not set (never 0); set it any time later.
    #[serde(default)]
    pub marked_price: Option<Decimal>,
    pub max_discount: Option<Decimal>,
    pub cost_price: Option<Decimal>,
    pub barcode: Option<String>,
    /// Roadmap 168: none = the business's default for a new product (Settings → Products), the product's own on an edit.
    #[serde(default)]
    pub track_items: Option<bool>,
    #[serde(default = "yes")]
    pub is_active: bool,
    #[serde(default = "yes")]
    pub available_for_orders: bool,
    #[serde(default = "yes")]
    pub transfer_allowed: bool,
    #[serde(default = "yes")]
    pub loyalty_eligible: bool,
    pub loyalty_threshold: Option<Decimal>,
    pub loyalty_points_per: Option<i32>,
    pub low_stock_threshold: Option<i32>,
    #[serde(default = "yes")]
    pub all_branches: bool,
    #[serde(default)]
    pub branch_ids: Vec<Uuid>,
    #[serde(default)]
    pub custom_fields: serde_json::Map<String, Value>,
}

fn yes() -> bool {
    true
}

async fn validate(conn: &mut PgConnection, ctx: &Ctx, b: &mut ProductBody, existing: Option<Uuid>) -> AppResult<()> {
    b.name = b.name.trim().to_string();
    if b.name.is_empty() {
        return Err(bad("Product name is required"));
    }
    b.custom_fields = super::fields::clean(conn, ctx.tenant_id, super::fields::Kind::Product, &b.custom_fields).await?;
    if b.marked_price.is_some_and(|p| p < Decimal::ZERO) {
        return Err(bad("Price cannot be negative"));
    }
    if let (Some(d), Some(p)) = (b.max_discount, b.marked_price) {
        if d > p {
            return Err(bad("Maximum discount cannot exceed the marked price"));
        }
    }
    b.barcode = b.barcode.as_ref().map(|s| s.trim().to_string()).filter(|s| !s.is_empty());
    if let Some(code) = &b.barcode {
        crate::util::clean_barcode(code)?;
        let clash: Option<String> = sqlx::query_scalar(
            "SELECT name FROM products WHERE tenant_id = $1 AND barcode = $2 AND ($3::uuid IS NULL OR id <> $3)
             UNION ALL
             SELECT p.name FROM product_barcodes pb JOIN products p ON p.id = pb.product_id
             WHERE pb.tenant_id = $1 AND pb.barcode = $2 AND ($3::uuid IS NULL OR pb.product_id <> $3)
             UNION ALL
             SELECT p.name FROM stock_items si JOIN products p ON p.id = si.product_id
             WHERE si.tenant_id = $1 AND si.barcode = $2 AND si.status IN ('in_stock','reserved','in_transit')
               AND ($3::uuid IS NULL OR si.product_id <> $3)
             LIMIT 1",
        )
        .bind(ctx.tenant_id)
        .bind(code)
        .bind(existing)
        .fetch_optional(&mut *conn)
        .await?;
        if let Some(name) = clash {
            return Err(rule(format!("Barcode {code} already belongs to {name}")));
        }
    }
    if !b.all_branches {
        if b.branch_ids.is_empty() {
            return Err(bad("Choose at least one branch, or make the product available in all branches"));
        }
        let valid: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM branches WHERE tenant_id = $1 AND id = ANY($2)")
            .bind(ctx.tenant_id)
            .bind(&b.branch_ids)
            .fetch_one(&mut *conn)
            .await?;
        if valid != b.branch_ids.len() as i64 {
            return Err(bad("Unknown branch selected"));
        }
    }
    let s = settings::load(conn, ctx.tenant_id).await?;
    if s.stock.barcode_requirement == settings::BarcodeRequirement::Disabled {
        b.track_items = Some(false);
    } else if existing.is_none() && b.track_items.is_none() {
        // Roadmap 168: a new product follows the business's barcode setting unless a mode was chosen for it.
        b.track_items = Some(!s.product.shared_barcodes);
    }
    let code = b.code.as_ref().map(|c| c.trim().to_uppercase()).filter(|c| !c.is_empty());
    b.code = match code {
        Some(c) => Some(c),
        None if existing.is_none() => {
            let n: i64 = sqlx::query_scalar(
                "INSERT INTO doc_counters (tenant_id, kind, year, value) VALUES ($1, 'product_code', 0, 1)
                 ON CONFLICT (tenant_id, kind, year) DO UPDATE SET value = doc_counters.value + 1 RETURNING value",
            )
            .bind(ctx.tenant_id)
            .fetch_one(&mut *conn)
            .await?;
            Some(format!("{}{n:04}", s.product.auto_code_prefix))
        }
        None => None,
    };
    Ok(())
}

async fn write_branches(conn: &mut PgConnection, product_id: Uuid, b: &ProductBody) -> AppResult<()> {
    sqlx::query("DELETE FROM product_branches WHERE product_id = $1").bind(product_id).execute(&mut *conn).await?;
    if !b.all_branches {
        for br in &b.branch_ids {
            sqlx::query("INSERT INTO product_branches (product_id, branch_id) VALUES ($1,$2)")
                .bind(product_id)
                .bind(br)
                .execute(&mut *conn)
                .await?;
        }
    }
    Ok(())
}

async fn create(State(state): State<AppState>, ctx: Ctx, Json(mut b): Json<ProductBody>) -> AppResult<Json<Outcome<Value>>> {
    ctx.require("products.create")?;
    let mut tx = state.db.begin().await?;
    validate(&mut tx, &ctx, &mut b, None).await?;
    let gated = workflow::needs_approval(&mut tx, &ctx, "product.create", workflow::Gate::default()).await?;
    let desired_active = b.is_active;

    let id: Uuid = sqlx::query_scalar(
        "INSERT INTO products (tenant_id, code, name, nickname, description, category_id, supplier_id, marked_price, max_discount,
             cost_price, barcode, track_items, is_active, available_for_orders, transfer_allowed, loyalty_eligible,
             loyalty_threshold, loyalty_points_per, low_stock_threshold, all_branches, created_by, custom_fields)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22) RETURNING id",
    )
    .bind(ctx.tenant_id)
    .bind(&b.code)
    .bind(&b.name)
    .bind(b.nickname.trim())
    .bind(b.description.trim())
    .bind(b.category_id)
    .bind(b.supplier_id)
    .bind(b.marked_price)
    .bind(b.max_discount)
    .bind(b.cost_price)
    .bind(&b.barcode)
    .bind(b.track())
    .bind(desired_active && !gated)
    .bind(b.available_for_orders)
    .bind(b.transfer_allowed)
    .bind(b.loyalty_eligible)
    .bind(b.loyalty_threshold)
    .bind(b.loyalty_points_per)
    .bind(b.low_stock_threshold)
    .bind(b.all_branches)
    .bind(ctx.user_id)
    .bind(Value::Object(b.custom_fields.clone()))
    .fetch_one(&mut *tx)
    .await?;
    write_branches(&mut tx, id, &b).await?;
    audit::record(&mut tx, &ctx, Entry::new("products", "create", "product", id).after(&b)).await?;

    if gated {
        let approval = workflow::submit(
            &mut tx,
            &ctx,
            workflow::Request {
                action: "product.create",
                entity_type: "product",
                entity_id: id,
                branch_id: None,
                summary: format!("New product: {} ({})", b.name, b.code.clone().unwrap_or_default()),
                amount: None,
                payload: json!({ "is_active": desired_active }),
            },
        )
        .await?;
        tx.commit().await?;
        super::approvals::notify_approvers(&state, &ctx, approval).await;
        return Ok(Json(Outcome::pending_with(approval, json!({ "id": id, "code": b.code }))));
    }
    tx.commit().await?;
    Ok(Json(Outcome::done(json!({ "id": id, "code": b.code }))))
}

async fn update(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Json(b): Json<ProductBody>) -> AppResult<Json<Outcome<Value>>> {
    ctx.require("products.edit")?;
    match update_product(&state, &ctx, id, b).await? {
        Some(approval) => {
            super::approvals::notify_approvers(&state, &ctx, approval).await;
            Ok(Json(Outcome::pending(approval)))
        }
        None => Ok(Json(Outcome::done(json!({ "id": id })))),
    }
}

/// One product's edit, checked and applied — or sent for approval, whose id is returned (the caller tells approvers).
async fn update_product(state: &AppState, ctx: &Ctx, id: Uuid, mut b: ProductBody) -> AppResult<Option<Uuid>> {
    let ctx = ctx.clone();
    let mut tx = state.db.begin().await?;
    let (current_active, current_code, current_cost, current_track, current_price): (bool, String, Option<Decimal>, bool, Option<Decimal>) =
        sqlx::query_as("SELECT is_active, code, cost_price, track_items, marked_price FROM products WHERE id=$1 AND tenant_id=$2")
        .bind(id)
        .bind(ctx.tenant_id)
        .fetch_optional(&mut *tx)
        .await?
        .ok_or(AppError::NotFound("Product"))?;
    // Someone who cannot see the cost price must not erase it by saving the form.
    if costs_hidden(&mut tx, &ctx).await? {
        b.cost_price = current_cost;
    }
    validate(&mut tx, &ctx, &mut b, Some(id)).await?;
    if b.code.is_none() {
        b.code = Some(current_code);
    }
    // Roadmap 176: the default price is every branch's price unless a branch has its own — changing it needs *Set selling
    // prices* and every branch it would change among the person's branches.
    if b.marked_price != current_price {
        if !ctx.can("products.price") {
            return Err(AppError::Forbidden("You cannot change selling prices".into()));
        }
        if let Some(branch) = super::prices::default_blocked_by(&mut tx, &ctx, id).await? {
            return Err(refused(
                "Default price",
                format!("The default price is also the price at {branch}, which is not one of your branches. Set the price for your branch instead."),
            ));
        }
    }
    // Activation changes go through /status (their own permission and workflow).
    b.is_active = current_active;
    // Roadmap 153: a product never changes tracking model by accident (barcodes being switched off keeps its model), and
    // an edit that could not be applied is refused now, not after someone approved it.
    if b.track_items.is_none() || settings::load(&mut tx, ctx.tenant_id).await?.stock.barcode_requirement == settings::BarcodeRequirement::Disabled {
        b.track_items = Some(current_track);
    }
    if b.track() != current_track {
        let check = tracking_change(&mut tx, ctx.tenant_id, id, b.track(), None).await?;
        if let Some(first) = check.stop() {
            return Err(refused("Tracking cannot change yet", first.clone()));
        }
    }

    if workflow::needs_approval(&mut tx, &ctx, "product.edit", workflow::Gate::default()).await? {
        let approval = workflow::submit(
            &mut tx,
            &ctx,
            workflow::Request {
                action: "product.edit",
                entity_type: "product",
                entity_id: id,
                branch_id: None,
                summary: format!("Edit product: {}", b.name),
                amount: None,
                payload: serde_json::to_value(&b).unwrap_or_default(),
            },
        )
        .await?;
        tx.commit().await?;
        return Ok(Some(approval));
    }
    apply_update(&mut tx, &ctx, id, &b, None).await?;
    tx.commit().await?;
    Ok(None)
}

/// Roadmap 153: what a change of barcode tracking model runs into. `blockers` refuse the change; `notes` are what the
/// person should know before going ahead. `excluding` is the approval carrying this very change.
#[derive(Serialize)]
pub struct TrackingChange {
    /// Roadmap 170: a conflict that prevents the change (*Blocked*).
    pub(crate) blockers: Vec<String>,
    /// Roadmap 170: work in progress to finish first (*Conversion requires review*).
    pub(crate) review: Vec<String>,
    pub(crate) notes: Vec<String>,
}

impl TrackingChange {
    /// What stops the change, if anything: a conflict first, then unfinished work.
    pub(crate) fn stop(&self) -> Option<&String> {
        self.blockers.first().or(self.review.first())
    }
}

/// Roadmap 170: a product leaving individual tracking keeps its units' records. The units in stock become 'converted' —
/// labels and history kept, still scanning to the product — and the stock they made up carries on by quantity
/// (`stock_levels` already counts them: no movement, nothing counted twice). Returns how many were converted.
pub(crate) async fn convert_units(conn: &mut PgConnection, tenant_id: Uuid, product: Uuid) -> AppResult<u64> {
    Ok(sqlx::query("UPDATE stock_items SET status = 'converted', updated_at = now() WHERE tenant_id = $1 AND product_id = $2 AND status = 'in_stock'")
        .bind(tenant_id)
        .bind(product)
        .execute(&mut *conn)
        .await?
        .rows_affected())
}

impl ProductBody {
    /// The tracking mode to save: resolved before saving (business default for a new product, its own on an edit).
    fn track(&self) -> bool {
        self.track_items.unwrap_or(false)
    }
}

pub(crate) async fn tracking_change(conn: &mut PgConnection, tenant_id: Uuid, id: Uuid, to_individual: bool, excluding: Option<Uuid>) -> AppResult<TrackingChange> {
    let (mut blockers, mut review, mut notes) = (Vec::new(), Vec::new(), Vec::new());
    let pending: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM approvals WHERE tenant_id = $1 AND status = 'pending' AND action LIKE 'stock.%'
            AND (entity_id = $2 OR payload->>'product_id' = $2::text) AND id IS DISTINCT FROM $3",
    )
    .bind(tenant_id)
    .bind(id)
    .bind(excluding)
    .fetch_one(&mut *conn)
    .await?;
    if pending > 0 {
        review.push(format!("{pending} stock request(s) for this product are waiting for approval — approve or reject them first"));
    }
    let transfers: i64 = sqlx::query_scalar(
        "SELECT COUNT(DISTINCT t.id) FROM transfers t JOIN transfer_items ti ON ti.transfer_id = t.id
          WHERE t.tenant_id = $1 AND ti.product_id = $2 AND t.status IN ('pending_approval','approved','dispatched')",
    )
    .bind(tenant_id)
    .bind(id)
    .fetch_one(&mut *conn)
    .await?;
    if transfers > 0 {
        review.push(format!("{transfers} transfer(s) of this product are still open — receive or cancel them first"));
    }
    let (on_hand, reserved): (i64, i64) = sqlx::query_as("SELECT COALESCE(SUM(on_hand), 0)::bigint, COALESCE(SUM(reserved), 0)::bigint FROM stock_levels WHERE tenant_id = $1 AND product_id = $2")
        .bind(tenant_id)
        .bind(id)
        .fetch_one(&mut *conn)
        .await?;
    let (units, busy_units): (i64, i64) = sqlx::query_as(
        "SELECT COUNT(*) FILTER (WHERE status = 'in_stock'), COUNT(*) FILTER (WHERE status IN ('reserved','in_transit'))
           FROM stock_items WHERE tenant_id = $1 AND product_id = $2",
    )
    .bind(tenant_id)
    .bind(id)
    .fetch_one(&mut *conn)
    .await?;
    if to_individual {
        if reserved > 0 {
            review.push(format!("{reserved} unit(s) are reserved for orders — complete or cancel those orders first"));
        }
        if on_hand > 0 {
            notes.push(format!("{on_hand} unit(s) on hand have no barcode of their own yet: after saving, open the product → Barcode labels → Label existing stock before counting or selling them"));
        }
        notes.push("From then on every unit is received and sold by its own barcode; the shared barcode no longer identifies a unit".into());
    } else {
        // Roadmap 170: units in stock no longer stop the change — they are converted (labels and history kept). Units
        // reserved for an order or on the way to another branch are part of a transaction still running.
        if busy_units > 0 {
            review.push(format!("{busy_units} item(s) are reserved for orders or in transit — complete those orders or transfers first"));
        }
        if units > 0 {
            notes.push(format!("{units} item(s) in stock keep their count; their own barcodes stay on record and still scan to this product"));
        }
        // The product's barcode, if it has one, becomes the shared barcode: it must not be another product's, or an active unit's.
        let clash: Option<String> = sqlx::query_scalar(
            "SELECT COALESCE((SELECT o.name FROM products o WHERE o.tenant_id = p.tenant_id AND o.id <> p.id AND o.barcode = p.barcode LIMIT 1),
                             (SELECT o.name FROM stock_items si JOIN products o ON o.id = si.product_id
                               WHERE si.tenant_id = p.tenant_id AND si.barcode = p.barcode AND si.product_id <> p.id
                                 AND si.status IN ('in_stock','reserved','in_transit') LIMIT 1))
               FROM products p WHERE p.id = $1 AND p.tenant_id = $2 AND p.barcode IS NOT NULL",
        )
        .bind(id)
        .bind(tenant_id)
        .fetch_optional(&mut *conn)
        .await?
        .flatten();
        if let Some(other) = clash {
            blockers.push(format!("This product's barcode is also used by {other} — give one of them another barcode first"));
        }
        notes.push("From then on one barcode identifies the product and each scan counts one unit; the history of earlier unit barcodes is kept".into());
    }
    Ok(TrackingChange { blockers, review, notes })
}

/// Roadmap 173: `code` is one of `product`'s shared barcodes — its main one, an extra one, or the label of a unit
/// converted to the shared barcode (roadmap 170).
pub(crate) async fn is_product_barcode(conn: &mut PgConnection, tenant: Uuid, product: Uuid, code: &str) -> AppResult<bool> {
    Ok(sqlx::query_scalar(
        "SELECT EXISTS (SELECT 1 FROM products WHERE id = $2 AND tenant_id = $1 AND barcode = $3)
             OR EXISTS (SELECT 1 FROM product_barcodes WHERE tenant_id = $1 AND product_id = $2 AND barcode = $3)
             OR EXISTS (SELECT 1 FROM stock_items WHERE tenant_id = $1 AND product_id = $2 AND barcode = $3 AND status = 'converted')",
    )
    .bind(tenant)
    .bind(product)
    .bind(code)
    .fetch_one(&mut *conn)
    .await?)
}

/// Roadmap 173: who already uses `code` in this business — another product's main or extra barcode, an item in stock, or a
/// unit label converted to another product's shared barcode (it still scans to that product, roadmap 170).
pub(crate) async fn barcode_taken_by(conn: &mut PgConnection, tenant: Uuid, product: Uuid, code: &str) -> AppResult<Option<String>> {
    Ok(sqlx::query_scalar(
        "SELECT name FROM products WHERE tenant_id = $1 AND barcode = $2 AND id <> $3
         UNION ALL
         SELECT p.name FROM product_barcodes pb JOIN products p ON p.id = pb.product_id WHERE pb.tenant_id = $1 AND pb.barcode = $2 AND pb.product_id <> $3
         UNION ALL
         SELECT p.name FROM stock_items si JOIN products p ON p.id = si.product_id
          WHERE si.tenant_id = $1 AND si.barcode = $2 AND (si.status IN ('in_stock','reserved','in_transit') OR (si.status = 'converted' AND si.product_id <> $3))
         LIMIT 1",
    )
    .bind(tenant)
    .bind(code)
    .bind(product)
    .fetch_optional(&mut *conn)
    .await?)
}

#[derive(Deserialize)]
struct BarcodeBody {
    barcode: String,
}

/// Roadmap 173: another shared barcode for this product (the same item in different packaging). Refused when another
/// product, or an item in stock, already uses it; the first barcode of a product becomes its main one.
async fn add_barcode(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Json(b): Json<BarcodeBody>) -> AppResult<Json<Value>> {
    ctx.require("products.edit")?;
    let code = crate::util::clean_barcode(&b.barcode).map_err(|e| bad(e.to_string()))?;
    let mut tx = state.db.begin().await?;
    let (name, track, main): (String, bool, Option<String>) = sqlx::query_as("SELECT name, track_items, barcode FROM products WHERE id = $1 AND tenant_id = $2 FOR UPDATE")
        .bind(id)
        .bind(ctx.tenant_id)
        .fetch_optional(&mut *tx)
        .await?
        .ok_or(AppError::NotFound("Product"))?;
    if track {
        return Err(refused("Barcodes are per item", format!("{name} gives each item its own barcode. Switch it to a shared barcode first.")));
    }
    if is_product_barcode(&mut tx, ctx.tenant_id, id, &code).await? {
        return Ok(Json(json!({ "barcode": code, "already": true })));
    }
    if let Some(other) = barcode_taken_by(&mut tx, ctx.tenant_id, id, &code).await? {
        return Err(refused("Barcode already in use", format!("{code} belongs to {other}. One barcode identifies one product.")));
    }
    // Roadmap 174: with multiple barcodes switched off a product keeps one; the first one may still be given.
    if main.is_some() && !settings::load(&mut tx, ctx.tenant_id).await?.product.multiple_barcodes {
        return Err(refused(
            "One barcode per product",
            format!("{name} already has its barcode. Your business allows one barcode per product (Settings → Products → Allow Multiple Barcodes per Product)."),
        ));
    }
    if main.is_none() {
        sqlx::query("UPDATE products SET barcode = $3, updated_at = now() WHERE id = $1 AND tenant_id = $2").bind(id).bind(ctx.tenant_id).bind(&code).execute(&mut *tx).await?;
    } else {
        sqlx::query("INSERT INTO product_barcodes (tenant_id, product_id, barcode, created_by) VALUES ($1, $2, $3, $4)")
            .bind(ctx.tenant_id)
            .bind(id)
            .bind(&code)
            .bind(ctx.user_id)
            .execute(&mut *tx)
            .await?;
    }
    audit::record(&mut tx, &ctx, Entry::new("products", "barcode_added", "product", id).after(json!({ "barcode": code, "main": main.is_none() }))).await?;
    tx.commit().await?;
    Ok(Json(json!({ "barcode": code, "main": main.is_none() })))
}

/// Roadmap 173: an extra barcode removed from a product — released, so it can be given to another product.
async fn remove_barcode(State(state): State<AppState>, ctx: Ctx, Path((id, code)): Path<(Uuid, String)>) -> AppResult<Json<Value>> {
    ctx.require("products.edit")?;
    let mut tx = state.db.begin().await?;
    let n = sqlx::query("DELETE FROM product_barcodes WHERE tenant_id = $1 AND product_id = $2 AND barcode = $3")
        .bind(ctx.tenant_id)
        .bind(id)
        .bind(&code)
        .execute(&mut *tx)
        .await?
        .rows_affected();
    if n == 0 {
        return Err(AppError::NotFound("Barcode on this product"));
    }
    // Roadmap 206: units held under the removed barcode stay in stock, unassigned.
    let released = crate::inventory::release_barcodes(&mut tx, ctx.tenant_id, Some(ctx.user_id), id, Some(&code), &format!("Barcode {code} removed from the product")).await?;
    audit::record(&mut tx, &ctx, Entry::new("products", "barcode_removed", "product", id).before(json!({ "barcode": code })).after(json!({ "units_unassigned": released }))).await?;
    tx.commit().await?;
    Ok(Json(json!({ "ok": true })))
}

/// Roadmap 168/169: how this business's products are tracked now (all of them, active or not), for Settings → Products.
async fn tracking_summary(State(state): State<AppState>, ctx: Ctx) -> AppResult<Json<Value>> {
    ctx.require("products.view")?;
    let (shared, individual, multiple): (i64, i64, i64) = sqlx::query_as(
        "SELECT COUNT(*) FILTER (WHERE NOT track_items), COUNT(*) FILTER (WHERE track_items),
                COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM product_barcodes pb WHERE pb.product_id = products.id))
           FROM products WHERE tenant_id = $1",
    )
    .bind(ctx.tenant_id)
    .fetch_one(&state.db)
    .await?;
    // Roadmap 174: `multiple` — products with more than one barcode (kept when multiple barcodes are switched off).
    Ok(Json(json!({ "shared": shared, "individual": individual, "multiple": multiple })))
}

#[derive(Deserialize)]
struct BulkTracking {
    ids: Vec<Uuid>,
    /// true: Individual Items · false: Product Barcode (shared)
    individual: bool,
}

/// Roadmap 169: one product's outcome for a bulk change of barcode nature — already that way, cannot change yet (the
/// same safeguards as Products → Edit), or can change (with what the person should know).
async fn tracking_outcome(conn: &mut PgConnection, ctx: &Ctx, id: Uuid, to_individual: bool, barcodes_on: bool) -> AppResult<(String, bool, Value)> {
    let (name, track): (String, bool) = sqlx::query_as("SELECT name, track_items FROM products WHERE id = $1 AND tenant_id = $2")
        .bind(id)
        .bind(ctx.tenant_id)
        .fetch_optional(&mut *conn)
        .await?
        .ok_or(AppError::NotFound("Product"))?;
    if track == to_individual {
        return Ok((name, false, json!({ "status": "already" })));
    }
    if to_individual && !barcodes_on {
        return Ok((name, false, json!({ "status": "blocked", "reasons": ["Barcode management is off (Settings → Stock)"] })));
    }
    let check = tracking_change(conn, ctx.tenant_id, id, to_individual, None).await?;
    if !check.blockers.is_empty() {
        return Ok((name, false, json!({ "status": "blocked", "reasons": check.blockers })));
    }
    if !check.review.is_empty() {
        return Ok((name, false, json!({ "status": "review", "reasons": check.review })));
    }
    Ok((name, true, json!({ "status": "eligible", "notes": check.notes })))
}

/// Roadmap 169: what a bulk change of barcode nature would do, product by product — shown before it is confirmed.
async fn tracking_preview(State(state): State<AppState>, ctx: Ctx, Json(b): Json<BulkTracking>) -> AppResult<Json<Value>> {
    ctx.require("products.edit")?;
    let ids = bulk_ids(&b.ids)?;
    let mut conn = state.db.acquire().await?;
    let barcodes_on = settings::load(&mut conn, ctx.tenant_id).await?.stock.barcode_requirement != settings::BarcodeRequirement::Disabled;
    let mut items = Vec::new();
    for id in ids {
        match tracking_outcome(&mut conn, &ctx, id, b.individual, barcodes_on).await {
            Ok((name, _, mut v)) => {
                v["id"] = json!(id);
                v["name"] = json!(name);
                items.push(v);
            }
            Err(AppError::NotFound(_)) => items.push(json!({ "id": id, "name": null, "status": "not_found" })),
            Err(e) => return Err(e),
        }
    }
    let approval = workflow::needs_approval(&mut conn, &ctx, "product.edit", workflow::Gate::default()).await?;
    Ok(Json(json!({ "items": items, "needs_approval": approval })))
}

/// Roadmap 169: change the barcode nature of several products. Each goes through the same edit path as Products → Edit
/// (validation, safeguards checked again, approval when the business asks for it, audit), with only its tracking
/// changed; barcodes, stock and history stay as they are. Every product gets an outcome; nothing is converted silently.
async fn tracking_apply(State(state): State<AppState>, ctx: Ctx, Json(b): Json<BulkTracking>) -> AppResult<Json<Value>> {
    ctx.require("products.edit")?;
    let ids = bulk_ids(&b.ids)?;
    let bulk_ref = Uuid::new_v4();
    let barcodes_on = settings::load(&mut *state.db.acquire().await?, ctx.tenant_id).await?.stock.barcode_requirement != settings::BarcodeRequirement::Disabled;
    let mut items = Vec::new();
    let mut approvals = Vec::new();
    let (mut changed, mut pending, mut already, mut review, mut blocked, mut failed) = (0, 0, 0, 0, 0, 0);
    for id in ids {
        let mut conn = state.db.acquire().await?;
        let (name, eligible, v) = match tracking_outcome(&mut conn, &ctx, id, b.individual, barcodes_on).await {
            Ok(r) => r,
            Err(e) => {
                failed += 1;
                items.push(json!({ "id": id, "name": null, "outcome": "failed", "message": super::approvals::bulk_failure(&e, "Barcode nature") }));
                continue;
            }
        };
        if !eligible {
            match v["status"].as_str() {
                Some("already") => already += 1,
                Some("review") => review += 1,
                _ => blocked += 1,
            }
            items.push(json!({ "id": id, "name": name, "outcome": v["status"], "reasons": v.get("reasons") }));
            continue;
        }
        // The product as it is, with only its tracking changed.
        let body = async {
            let mut row: Value = sqlx::query_scalar("SELECT to_jsonb(p) FROM products p WHERE id = $1 AND tenant_id = $2")
                .bind(id)
                .bind(ctx.tenant_id)
                .fetch_one(&mut *conn)
                .await?;
            let branches: Vec<Uuid> = sqlx::query_scalar("SELECT branch_id FROM product_branches WHERE product_id = $1").bind(id).fetch_all(&mut *conn).await?;
            row["branch_ids"] = json!(branches);
            row["track_items"] = json!(b.individual);
            serde_json::from_value::<ProductBody>(row).map_err(|e| AppError::Other(anyhow::anyhow!("product {id}: {e}")))
        }
        .await;
        drop(conn);
        let result = match body {
            Ok(body) => update_product(&state, &ctx, id, body).await,
            Err(e) => Err(e),
        };
        match result {
            Ok(None) => {
                changed += 1;
                items.push(json!({ "id": id, "name": name, "outcome": "changed" }));
            }
            Ok(Some(approval)) => {
                pending += 1;
                approvals.push(approval);
                items.push(json!({ "id": id, "name": name, "outcome": "pending_approval", "approval_id": approval }));
            }
            Err(AppError::Refused { title, message }) => {
                blocked += 1;
                items.push(json!({ "id": id, "name": name, "outcome": "blocked", "reasons": [format!("{title}: {message}")] }));
            }
            Err(e) => {
                failed += 1;
                items.push(json!({ "id": id, "name": name, "outcome": "failed", "message": super::approvals::bulk_failure(&e, "Barcode nature") }));
            }
        }
    }
    let mut tx = state.db.begin().await?;
    audit::record(
        &mut tx,
        &ctx,
        Entry::new("products", "bulk_tracking", "product", bulk_ref).after(json!({
            "bulk_ref": bulk_ref, "to": if b.individual { "individual" } else { "shared" }, "selected": items.len(),
            "changed": changed, "pending_approval": pending, "already": already, "review": review, "blocked": blocked, "failed": failed,
            "items": items.iter().map(|i| json!({ "id": i["id"], "name": i["name"], "outcome": i["outcome"] })).collect::<Vec<_>>(),
        })),
    )
    .await?;
    tx.commit().await?;
    if !approvals.is_empty() {
        super::approvals::notify_approvers_bulk(&state, &ctx, &approvals, "Barcode nature change").await;
    }
    Ok(Json(json!({
        "bulk_ref": bulk_ref,
        "summary": { "selected": items.len(), "changed": changed, "pending_approval": pending, "already": already, "review": review, "blocked": blocked, "failed": failed },
        "items": items,
    })))
}

#[derive(Deserialize)]
struct TrackingQuery {
    individual: bool,
}

async fn tracking_check(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Query(q): Query<TrackingQuery>) -> AppResult<Json<TrackingChange>> {
    ctx.require("products.edit")?;
    let mut conn = state.db.acquire().await?;
    let exists: Option<Uuid> = sqlx::query_scalar("SELECT id FROM products WHERE id = $1 AND tenant_id = $2").bind(id).bind(ctx.tenant_id).fetch_optional(&mut *conn).await?;
    exists.ok_or(AppError::NotFound("Product"))?;
    Ok(Json(tracking_change(&mut conn, ctx.tenant_id, id, q.individual, None).await?))
}

async fn apply_update(conn: &mut PgConnection, ctx: &Ctx, id: Uuid, b: &ProductBody, approval_id: Option<Uuid>) -> AppResult<()> {
    let before: Value = sqlx::query_scalar("SELECT to_jsonb(p) FROM products p WHERE id = $1 FOR UPDATE")
        .bind(id)
        .fetch_one(&mut *conn)
        .await?;
    // Roadmap 135/153: checked again here — an approved edit may arrive after stock moved.
    // Roadmap 168: an edit without a tracking mode keeps the product's own; it is never reset to a default.
    let track = b.track_items.or_else(|| before.get("track_items").and_then(Value::as_bool)).unwrap_or(false);
    if b.track_items.is_some() && before.get("track_items").and_then(Value::as_bool) != b.track_items {
        let check = tracking_change(conn, ctx.tenant_id, id, b.track(), approval_id).await?;
        if let Some(first) = check.stop() {
            return Err(rule(first.clone()));
        }
    }
    let leaving_units = before.get("track_items").and_then(Value::as_bool) == Some(true) && !track;
    sqlx::query(
        "UPDATE products SET code=$3, name=$4, nickname=$5, description=$6, category_id=$7, supplier_id=$8, marked_price=$9,
             max_discount=$10, cost_price=$11, barcode=$12, track_items=$13, available_for_orders=$14, transfer_allowed=$15,
             loyalty_eligible=$16, loyalty_threshold=$17, loyalty_points_per=$18, low_stock_threshold=$19, all_branches=$20, custom_fields=$21,
             updated_at=now()
         WHERE id=$1 AND tenant_id=$2",
    )
    .bind(id)
    .bind(ctx.tenant_id)
    .bind(&b.code)
    .bind(&b.name)
    .bind(b.nickname.trim())
    .bind(b.description.trim())
    .bind(b.category_id)
    .bind(b.supplier_id)
    .bind(b.marked_price)
    .bind(b.max_discount)
    .bind(b.cost_price)
    .bind(&b.barcode)
    .bind(track)
    .bind(b.available_for_orders)
    .bind(b.transfer_allowed)
    .bind(b.loyalty_eligible)
    .bind(b.loyalty_threshold)
    .bind(b.loyalty_points_per)
    .bind(b.low_stock_threshold)
    .bind(b.all_branches)
    .bind(Value::Object(b.custom_fields.clone()))
    .execute(&mut *conn)
    .await?;
    write_branches(conn, id, b).await?;
    // Roadmap 206: a replaced main barcode (not kept as an extra one), or the product switched to individually tracked
    // items — units held under the old barcode(s) stay in stock, unassigned.
    let old_main = before.get("barcode").and_then(Value::as_str).map(str::to_string);
    if track && before.get("track_items").and_then(Value::as_bool) != Some(true) {
        crate::inventory::release_barcodes(conn, ctx.tenant_id, Some(ctx.user_id), id, None, "Product now tracked per item").await?;
    } else if let Some(old) = old_main.filter(|o| b.barcode.as_deref() != Some(o.as_str())) {
        let kept: bool = sqlx::query_scalar("SELECT EXISTS (SELECT 1 FROM product_barcodes WHERE product_id = $1 AND barcode = $2)").bind(id).bind(&old).fetch_one(&mut *conn).await?;
        if !kept {
            crate::inventory::release_barcodes(conn, ctx.tenant_id, Some(ctx.user_id), id, Some(&old), &format!("Main barcode {old} replaced")).await?;
        }
    }
    // Roadmap 170: in the same transaction as the product, so the units and the product never disagree.
    if leaving_units {
        let n = convert_units(conn, ctx.tenant_id, id).await?;
        if n > 0 {
            audit::record(conn, ctx, Entry::new("products", "units_converted", "product", id).after(json!({ "units": n, "to": "shared" })).approval(approval_id)).await?;
        }
    }
    audit::record(conn, ctx, Entry::new("products", "update", "product", id).before(before).after(b).approval(approval_id)).await
}

#[derive(Deserialize)]
struct StatusBody {
    is_active: bool,
    /// Roadmap 151: an optional reason, kept on the approval request.
    #[serde(default)]
    reason: String,
}

async fn set_status(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Json(b): Json<StatusBody>) -> AppResult<Json<Outcome<Value>>> {
    ctx.require("products.deactivate")?;
    if !b.is_active {
        // Roadmap 151: the same path as bulk deactivation (approval when required; one waiting request per product).
        let name: Option<String> = sqlx::query_scalar("SELECT name FROM products WHERE id=$1 AND tenant_id=$2").bind(id).bind(ctx.tenant_id).fetch_optional(&state.db).await?;
        let name = name.ok_or(AppError::NotFound("Product"))?;
        return match deactivate_one(&state, &ctx, id, b.reason.trim(), None).await? {
            Some(approval) => {
                super::approvals::notify_approvers(&state, &ctx, approval).await;
                Ok(Json(Outcome::pending(approval)))
            }
            None => {
                crate::notify::to_permission(
                    &state,
                    ctx.tenant_id,
                    None,
                    "products.view",
                    crate::notify::Note::new("product_deactivated", "Product deactivated", format!("{name} is no longer available for sale"), format!("/products/{id}")),
                )
                .await;
                state.emit(ctx.tenant_id, None, "stock", json!({ "product_id": id }));
                Ok(Json(Outcome::done(json!({ "id": id, "is_active": false }))))
            }
        };
    }
    let mut tx = state.db.begin().await?;
    sqlx::query_scalar::<_, String>("SELECT name FROM products WHERE id=$1 AND tenant_id=$2").bind(id).bind(ctx.tenant_id).fetch_optional(&mut *tx).await?.ok_or(AppError::NotFound("Product"))?;
    apply_status(&mut tx, &ctx, id, true, None).await?;
    tx.commit().await?;
    // Roadmap 200: every open search, till and stock screen refreshes at once.
    state.emit(ctx.tenant_id, None, "stock", json!({ "product_id": id }));
    Ok(Json(Outcome::done(json!({ "id": id, "is_active": true }))))
}

async fn apply_status(conn: &mut PgConnection, ctx: &Ctx, id: Uuid, active: bool, approval_id: Option<Uuid>) -> AppResult<()> {
    sqlx::query("UPDATE products SET is_active=$3, updated_at=now() WHERE id=$1 AND tenant_id=$2")
        .bind(id)
        .bind(ctx.tenant_id)
        .bind(active)
        .execute(&mut *conn)
        .await?;
    audit::record(
        conn,
        ctx,
        Entry::new("products", if active { "activate" } else { "deactivate" }, "product", id).approval(approval_id),
    )
    .await
}

/// Executes an approved product workflow request.
pub async fn on_approved(conn: &mut PgConnection, ctx: &Ctx, a: &ApprovalRow) -> AppResult<()> {
    match a.action.as_str() {
        "product.create" | "product.deactivate" => {
            let active = a.payload["is_active"].as_bool().unwrap_or(true);
            apply_status(conn, ctx, a.entity_id, active, Some(a.id)).await
        }
        // Roadmap 176: a branch price change waiting for the *Product edit* approval.
        "product.edit" if a.payload.get("photos_request").is_some() => super::photo_requests::on_approved(conn, ctx, a).await,
        "product.edit" if a.payload.get("branch_prices").is_some() => super::prices::on_approved(conn, ctx, a.entity_id, &a.payload, a.id).await,
        // Roadmap 186: a branch-wide price change (Manage branch prices).
        "product.edit" if a.payload.get("branch_prices_bulk").is_some() => super::prices::on_bulk_approved(conn, ctx, &a.payload, a.id).await,
        "product.edit" => {
            let b: ProductBody = serde_json::from_value(a.payload.clone()).map_err(|_| bad("Stored product change is invalid"))?;
            apply_update(conn, ctx, a.entity_id, &b, Some(a.id)).await
        }
        _ => Ok(()),
    }
}

// ───────────────────────────── Photos ─────────────────────────────

/// What the bytes really are (the browser's declared type is not trusted).
pub(crate) fn sniff_image(data: &[u8]) -> Option<&'static str> {
    if data.starts_with(&[0xFF, 0xD8, 0xFF]) {
        Some("image/jpeg")
    } else if data.starts_with(&[0x89, b'P', b'N', b'G']) {
        Some("image/png")
    } else if data.len() > 12 && &data[0..4] == b"RIFF" && &data[8..12] == b"WEBP" {
        Some("image/webp")
    } else {
        None
    }
}

/// Adds one photo. `upload_ref` (a uuid per pending photo, sent before `file`) makes retries safe: the same
/// pending photo is stored once and a repeat returns the stored photo.
async fn upload_photo(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, mut mp: Multipart) -> AppResult<Json<Value>> {
    ctx.require_any(&["products.create", "products.edit"])?;
    let mut upload_ref: Option<Uuid> = None;
    let mut data: Option<Bytes> = None;
    let mut thumb: Option<Bytes> = None;
    while let Some(field) = mp.next_field().await.map_err(|_| bad("The photo could not be read. Try again."))? {
        match field.name() {
            Some("upload_ref") => upload_ref = field.text().await.ok().and_then(|t| Uuid::parse_str(t.trim()).ok()),
            Some("file") => data = Some(field.bytes().await.map_err(|_| bad("The photo could not be read. Try again."))?),
            // Roadmap 75: a small copy made in the browser for product grids (optional).
            Some("thumb") => thumb = Some(field.bytes().await.map_err(|_| bad("The photo could not be read. Try again."))?),
            _ => {}
        }
    }
    let data = data.ok_or_else(|| bad("No photo uploaded"))?;
    let mime = sniff_image(&data).ok_or_else(|| refused("Not a photo", "Only JPEG, PNG or WebP images can be added as product photos."))?;
    if data.len() > 3 * 1024 * 1024 {
        return Err(refused("Photo too large", "Each photo must be under 3 MB."));
    }
    let thumb = thumb.filter(|t| t.len() <= 400 * 1024).and_then(|t| sniff_image(&t).map(|m| (t.to_vec(), m)));

    let mut tx = state.db.begin().await?;
    let exists: Option<Uuid> = sqlx::query_scalar("SELECT id FROM products WHERE id=$1 AND tenant_id=$2 FOR UPDATE")
        .bind(id)
        .bind(ctx.tenant_id)
        .fetch_optional(&mut *tx)
        .await?;
    exists.ok_or(AppError::NotFound("Product"))?;
    if let Some(r) = upload_ref {
        let already: Option<Uuid> = sqlx::query_scalar("SELECT id FROM product_photos WHERE product_id = $1 AND upload_ref = $2")
            .bind(id)
            .bind(r)
            .fetch_optional(&mut *tx)
            .await?;
        if let Some(photo_id) = already {
            return Ok(Json(json!({ "id": photo_id, "url": format!("/api/photos/{photo_id}"), "duplicate": true })));
        }
    }
    // Roadmap 190: the same image twice on one product is refused (it would show twice everywhere).
    let hash = hex::encode(<sha2::Sha256 as sha2::Digest>::digest(&data));
    let twice: bool = sqlx::query_scalar("SELECT EXISTS (SELECT 1 FROM product_photos WHERE product_id = $1 AND hash = $2)")
        .bind(id)
        .bind(&hash)
        .fetch_one(&mut *tx)
        .await?;
    if twice {
        return Err(refused("Already a photo of this product", "This exact photo is already on the product."));
    }
    let s = settings::load(&mut tx, ctx.tenant_id).await?;
    let count: i64 = sqlx::query_scalar("SELECT COUNT(*) FROM product_photos WHERE product_id = $1")
        .bind(id)
        .fetch_one(&mut *tx)
        .await?;
    if count >= s.product.max_photos as i64 {
        return Err(refused("Photo limit reached", format!("A product can have at most {} photos.", s.product.max_photos)));
    }
    let photo_id: Uuid = sqlx::query_scalar(
        "INSERT INTO product_photos (tenant_id, product_id, data, mime, is_primary, sort_order, upload_ref, thumb, thumb_mime, hash) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) RETURNING id",
    )
    .bind(ctx.tenant_id)
    .bind(id)
    .bind(data.to_vec())
    .bind(mime)
    .bind(count == 0)
    .bind(count as i32)
    .bind(upload_ref)
    .bind(thumb.as_ref().map(|t| t.0.clone()))
    .bind(thumb.as_ref().map(|t| t.1))
    .bind(&hash)
    .fetch_one(&mut *tx)
    .await?;
    sqlx::query("UPDATE products SET updated_at = now() WHERE id = $1 AND tenant_id = $2").bind(id).bind(ctx.tenant_id).execute(&mut *tx).await?;
    audit::record(&mut tx, &ctx, Entry::new("products", "add_photo", "product", id).comments("photo added")).await?;
    tx.commit().await?;
    Ok(Json(json!({ "id": photo_id, "url": format!("/api/photos/{photo_id}") })))
}

async fn delete_photo(State(state): State<AppState>, ctx: Ctx, Path((id, photo_id)): Path<(Uuid, Uuid)>) -> AppResult<Json<Value>> {
    ctx.require_any(&["products.create", "products.edit"])?;
    let mut tx = state.db.begin().await?;
    let was_primary: Option<bool> =
        sqlx::query_scalar("DELETE FROM product_photos WHERE id=$1 AND product_id=$2 AND tenant_id=$3 RETURNING is_primary")
            .bind(photo_id)
            .bind(id)
            .bind(ctx.tenant_id)
            .fetch_optional(&mut *tx)
            .await?;
    if was_primary.ok_or(AppError::NotFound("Photo"))? {
        sqlx::query(
            "UPDATE product_photos SET is_primary = true WHERE id = (SELECT id FROM product_photos WHERE product_id = $1 ORDER BY sort_order LIMIT 1) AND tenant_id = $2",
        )
        .bind(id)
        .bind(ctx.tenant_id)
        .execute(&mut *tx)
        .await?;
    }
    audit::record(&mut tx, &ctx, Entry::new("products", "remove_photo", "product", id)).await?;
    tx.commit().await?;
    Ok(Json(json!({ "ok": true })))
}

async fn set_primary(State(state): State<AppState>, ctx: Ctx, Path((id, photo_id)): Path<(Uuid, Uuid)>) -> AppResult<Json<Value>> {
    ctx.require_any(&["products.create", "products.edit"])?;
    let mut tx = state.db.begin().await?;
    sqlx::query("UPDATE product_photos SET is_primary = false WHERE product_id = $1 AND tenant_id = $2")
        .bind(id)
        .bind(ctx.tenant_id)
        .execute(&mut *tx)
        .await?;
    let n = sqlx::query("UPDATE product_photos SET is_primary = true WHERE id = $1 AND product_id = $2 AND tenant_id = $3")
        .bind(photo_id)
        .bind(id)
        .bind(ctx.tenant_id)
        .execute(&mut *tx)
        .await?
        .rows_affected();
    if n == 0 {
        return Err(AppError::NotFound("Photo"));
    }
    tx.commit().await?;
    Ok(Json(json!({ "ok": true })))
}

/// Public: photo ids are unguessable and photos are shown on the ordering portal.
#[derive(Deserialize)]
struct PhotoQuery {
    size: Option<String>,
}

/// A product photo; `?size=thumb` serves the small copy when there is one (older photos: the optimised original).
async fn photo(State(state): State<AppState>, Path(id): Path<Uuid>, Query(q): Query<PhotoQuery>) -> AppResult<impl IntoResponse> {
    let thumb = q.size.as_deref() == Some("thumb");
    let (data, mime): (Vec<u8>, String) = sqlx::query_as(
        "SELECT CASE WHEN $2 AND thumb IS NOT NULL THEN thumb ELSE data END, CASE WHEN $2 AND thumb IS NOT NULL THEN thumb_mime ELSE mime END
         FROM product_photos WHERE id = $1",
    )
    .bind(id)
    .bind(thumb)
    .fetch_optional(&state.db)
    .await?
    .ok_or(AppError::NotFound("Photo"))?;
    Ok(([(header::CONTENT_TYPE, mime), (header::CACHE_CONTROL, "public, max-age=31536000, immutable".into())], data))
}

// ───────────────────────────── Barcode lookup ─────────────────────────────

#[derive(Deserialize)]
struct LookupQuery {
    code: String,
    branch_id: Option<Uuid>,
    /// Roadmap 186: asked by the till (out-of-stock products follow *View out-of-stock products when recording sales*).
    #[serde(default, deserialize_with = "super::de::opt_bool")]
    for_sale: Option<bool>,
    /// Roadmap 200: identify the product even when it is inactive (returns, and checks that a code is already taken) —
    /// never for a new transaction.
    #[serde(default, deserialize_with = "super::de::opt_bool")]
    include_inactive: Option<bool>,
}

/// Database uniqueness of product barcodes (roadmap 98), created as soon as no business has duplicates left.
pub async fn ensure_barcode_index(db: &sqlx::PgPool) {
    let r = sqlx::query(
        "DO $$ BEGIN
           IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE indexname = 'products_barcode_uq')
              AND NOT EXISTS (SELECT 1 FROM products WHERE barcode IS NOT NULL GROUP BY tenant_id, barcode HAVING count(*) > 1) THEN
             CREATE UNIQUE INDEX products_barcode_uq ON products (tenant_id, barcode) WHERE barcode IS NOT NULL;
           END IF;
         END $$",
    )
    .execute(db)
    .await;
    if let Err(e) = r {
        tracing::warn!(error = %e, "product barcode index");
    }
}

/// Products of this business sharing a barcode (from before uniqueness was enforced) — to be resolved by editing.
async fn barcode_conflicts(State(state): State<AppState>, ctx: Ctx) -> AppResult<Json<Value>> {
    ctx.require("products.view")?;
    let rows: Vec<(String, Vec<Uuid>, Vec<String>)> = sqlx::query_as(
        "SELECT barcode, array_agg(id ORDER BY name), array_agg(name ORDER BY name) FROM products
         WHERE tenant_id = $1 AND barcode IS NOT NULL GROUP BY barcode HAVING count(*) > 1 ORDER BY barcode",
    )
    .bind(ctx.tenant_id)
    .fetch_all(&state.db)
    .await?;
    let items: Vec<Value> = rows
        .into_iter()
        .map(|(barcode, ids, names)| json!({ "barcode": barcode, "products": ids.iter().zip(names).map(|(id, name)| json!({ "id": id, "name": name })).collect::<Vec<_>>() }))
        .collect();
    Ok(Json(json!({ "items": items })))
}

/// A unique in-store barcode for a product without a manufacturer's code (roadmap 98): EAN-13 in the restricted
/// in-store range (prefix 2), with a valid check digit, unused by any product or item of the business.
async fn generate_barcode(State(state): State<AppState>, ctx: Ctx) -> AppResult<Json<Value>> {
    ctx.require_any(&["products.create", "products.edit"])?;
    for _ in 0..20 {
        let body: String = format!("2{:011}", rand::random::<u64>() % 100_000_000_000);
        let code = format!("{body}{}", crate::util::ean13_check(&body));
        let taken: bool = sqlx::query_scalar(
            "SELECT EXISTS (SELECT 1 FROM products WHERE tenant_id = $1 AND barcode = $2)
                 OR EXISTS (SELECT 1 FROM product_barcodes WHERE tenant_id = $1 AND barcode = $2)
                 OR EXISTS (SELECT 1 FROM stock_items WHERE tenant_id = $1 AND barcode = $2)",
        )
        .bind(ctx.tenant_id)
        .bind(&code)
        .fetch_one(&state.db)
        .await?;
        if !taken {
            return Ok(Json(json!({ "barcode": code })));
        }
    }
    Err(rule("Could not find a free barcode — try again"))
}

/// Resolve a scanned code: an individual stock item, a product barcode, or a product code.
async fn lookup(State(state): State<AppState>, ctx: Ctx, Query(q): Query<LookupQuery>) -> AppResult<Json<Value>> {
    ctx.require_any(&["products.view", "stock.view", "sales.create"])?;
    let code = q.code.trim();
    if code.is_empty() {
        return Err(bad("Scan or type a code"));
    }
    let branch = ctx.branch_or_current(q.branch_id)?;

    let item: Option<(Uuid, Uuid, Uuid, String, String)> = sqlx::query_as(
        "SELECT si.id, si.product_id, si.branch_id, b.name, si.status FROM stock_items si JOIN branches b ON b.id = si.branch_id
         WHERE si.tenant_id = $1 AND si.barcode = $2
         ORDER BY (si.status IN ('in_stock','reserved','in_transit')) DESC, si.updated_at DESC LIMIT 1",
    )
    .bind(ctx.tenant_id)
    .bind(code)
    .fetch_optional(&state.db)
    .await?;

    // Roadmap 170: a converted unit's label still identifies its product — counted by quantity now, not as a unit.
    let item = item.filter(|i| i.4 != "converted");
    let converted: Option<Uuid> = if item.is_none() {
        // A product whose own barcode this is comes first (an old label may since have become another product's barcode).
        sqlx::query_scalar(
            "SELECT product_id FROM stock_items WHERE tenant_id = $1 AND barcode = $2 AND status = 'converted'
               AND NOT EXISTS (SELECT 1 FROM products WHERE tenant_id = $1 AND barcode = $2)
             ORDER BY updated_at DESC LIMIT 1",
        )
            .bind(ctx.tenant_id)
            .bind(code)
            .fetch_optional(&state.db)
            .await?
    } else {
        None
    };
    let product_id: Option<Uuid> = match (&item, converted) {
        (Some((_, pid, ..)), _) => Some(*pid),
        (None, Some(pid)) => Some(pid),
        (None, None) => sqlx::query_scalar(
            "SELECT id FROM products WHERE tenant_id = $1 AND (barcode = $2 OR upper(code) = upper($2)
                OR id IN (SELECT product_id FROM product_barcodes WHERE tenant_id = $1 AND barcode = $2)) ORDER BY is_active DESC LIMIT 1",
        )
        .bind(ctx.tenant_id)
        .bind(code)
        .fetch_optional(&state.db)
        .await?,
    };
    let Some(product_id) = product_id else {
        return Err(AppError::NotFound("Product for this barcode"));
    };
    let mut product: ProductRow = sqlx::query_as(&format!("{PRODUCT_SELECT} WHERE p.tenant_id = $1 AND p.id = $3"))
        .bind(ctx.tenant_id)
        .bind(branch)
        .bind(product_id)
        .fetch_one(&state.db)
        .await?;
    // Roadmap 200: a code of an inactive product is known (never "not found", never a new product) but not usable.
    if !product.is_active && !q.include_inactive.unwrap_or(false) {
        return Err(refused("Product inactive", format!("{} — {INACTIVE}", product.name)));
    }
    if costs_hidden(&mut *state.db.acquire().await?, &ctx).await? {
        product.cost_price = None;
    }
    // Roadmap 186: while selling (or for people who only sell), an out-of-stock product stays hidden unless the role may
    // see out-of-stock products when recording sales.
    let selling_only = q.for_sale.unwrap_or(false) || !(ctx.can("products.view") || ctx.can("stock.view"));
    if selling_only && !ctx.can("sales.view_out_of_stock") && item.is_none() {
        let available: i32 = sqlx::query_scalar("SELECT COALESCE((SELECT on_hand - reserved FROM stock_levels WHERE product_id = $1 AND branch_id = $2), 0)")
            .bind(product_id)
            .bind(branch)
            .fetch_one(&state.db)
            .await?;
        if available <= 0 {
            return Err(refused("Out of stock", format!("{} is out of stock at this branch", product.name)));
        }
    }
    // Where else it can be found, so a salesperson can point the customer to another branch or request a transfer.
    let elsewhere: Vec<(Uuid, String, i32)> = sqlx::query_as(
        "SELECT b.id, b.name, sl.on_hand - sl.reserved FROM stock_levels sl JOIN branches b ON b.id = sl.branch_id
         WHERE sl.tenant_id = $1 AND sl.product_id = $2 AND sl.branch_id <> $3 AND b.is_active AND sl.on_hand - sl.reserved > 0
         ORDER BY sl.on_hand - sl.reserved DESC LIMIT 10",
    )
    .bind(ctx.tenant_id)
    .bind(product_id)
    .bind(branch)
    .fetch_all(&state.db)
    .await?;
    // Roadmap 173: the code is one of this product's shared barcodes (main, extra, or an old converted unit label).
    let barcode_match = item.is_none() && is_product_barcode(&mut *state.db.acquire().await?, ctx.tenant_id, product_id, code).await?;
    // Roadmap 206/207: what this barcode itself can supply here — its own units (plus unassigned units only while the
    // product has not been counted by barcode at this branch).
    let barcode_stock = if barcode_match && !product.track_items {
        let b = crate::inventory::barcode_available(&mut *state.db.acquire().await?, branch, product_id, code).await?;
        Some(json!({ "barcode": code, "own": b.own, "unassigned": b.unassigned, "counted": b.counted, "available": b.available() }))
    } else {
        None
    };
    Ok(Json(json!({
        "product": product,
        "barcode_match": barcode_match,
        "barcode_stock": barcode_stock,
        "other_branches": elsewhere.into_iter().map(|(id, name, available)| json!({ "branch_id": id, "branch_name": name, "available": available })).collect::<Vec<_>>(),
        "stock_item": item.map(|(id, _, bid, bname, status)| json!({
            "id": id, "barcode": super::barcodes::mask(&code), "branch_id": bid, "branch_name": bname, "status": status,
            "in_current_branch": bid == branch,
        })),
    })))
}

// ───────────────────────────── Categories & suppliers ─────────────────────────────

#[derive(Serialize, sqlx::FromRow)]
struct Category {
    id: Uuid,
    name: String,
    is_active: bool,
    product_count: i64,
}

async fn list_categories(State(state): State<AppState>, ctx: Ctx) -> AppResult<Json<Vec<Category>>> {
    let rows = sqlx::query_as(
        "SELECT c.id, c.name, c.is_active, (SELECT COUNT(*) FROM products p WHERE p.category_id = c.id) AS product_count
         FROM categories c WHERE c.tenant_id = $1 ORDER BY c.name",
    )
    .bind(ctx.tenant_id)
    .fetch_all(&state.db)
    .await?;
    Ok(Json(rows))
}

#[derive(Deserialize)]
struct NamedBody {
    name: String,
    is_active: Option<bool>,
}

async fn create_category(State(state): State<AppState>, ctx: Ctx, Json(b): Json<NamedBody>) -> AppResult<Json<Value>> {
    ctx.require_any(&["products.create", "settings.products"])?;
    if b.name.trim().is_empty() {
        return Err(bad("Category name is required"));
    }
    let id: Uuid = sqlx::query_scalar("INSERT INTO categories (tenant_id, name) VALUES ($1, $2) RETURNING id")
        .bind(ctx.tenant_id)
        .bind(b.name.trim())
        .fetch_one(&state.db)
        .await?;
    Ok(Json(json!({ "id": id })))
}

async fn update_category(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Json(b): Json<NamedBody>) -> AppResult<Json<Value>> {
    ctx.require_any(&["products.edit", "settings.products"])?;
    sqlx::query("UPDATE categories SET name = $3, is_active = COALESCE($4, is_active) WHERE id = $1 AND tenant_id = $2")
        .bind(id)
        .bind(ctx.tenant_id)
        .bind(b.name.trim())
        .bind(b.is_active)
        .execute(&state.db)
        .await?;
    Ok(Json(json!({ "ok": true })))
}

#[derive(Serialize, sqlx::FromRow)]
struct Supplier {
    id: Uuid,
    name: String,
    phone: String,
    email: String,
    notes: String,
    is_active: bool,
}

async fn list_suppliers(State(state): State<AppState>, ctx: Ctx) -> AppResult<Json<Vec<Supplier>>> {
    let rows = sqlx::query_as("SELECT id, name, phone, email, notes, is_active FROM suppliers WHERE tenant_id = $1 ORDER BY name")
        .bind(ctx.tenant_id)
        .fetch_all(&state.db)
        .await?;
    Ok(Json(rows))
}

#[derive(Deserialize)]
struct SupplierBody {
    name: String,
    phone: Option<String>,
    email: Option<String>,
    notes: Option<String>,
    is_active: Option<bool>,
}

async fn create_supplier(State(state): State<AppState>, ctx: Ctx, Json(b): Json<SupplierBody>) -> AppResult<Json<Value>> {
    ctx.require_any(&["products.create", "stock.add", "settings.products"])?;
    if b.name.trim().is_empty() {
        return Err(bad("Supplier name is required"));
    }
    let id: Uuid = sqlx::query_scalar("INSERT INTO suppliers (tenant_id, name, phone, email, notes) VALUES ($1,$2,$3,$4,$5) RETURNING id")
        .bind(ctx.tenant_id)
        .bind(b.name.trim())
        .bind(b.phone.as_deref().unwrap_or("").trim())
        .bind(b.email.as_deref().unwrap_or("").trim())
        .bind(b.notes.as_deref().unwrap_or("").trim())
        .fetch_one(&state.db)
        .await?;
    Ok(Json(json!({ "id": id })))
}

async fn update_supplier(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Json(b): Json<SupplierBody>) -> AppResult<Json<Value>> {
    ctx.require_any(&["products.edit", "settings.products"])?;
    sqlx::query(
        "UPDATE suppliers SET name=$3, phone=$4, email=$5, notes=$6, is_active=COALESCE($7, is_active) WHERE id=$1 AND tenant_id=$2",
    )
    .bind(id)
    .bind(ctx.tenant_id)
    .bind(b.name.trim())
    .bind(b.phone.as_deref().unwrap_or("").trim())
    .bind(b.email.as_deref().unwrap_or("").trim())
    .bind(b.notes.as_deref().unwrap_or("").trim())
    .bind(b.is_active)
    .execute(&state.db)
    .await?;
    Ok(Json(json!({ "ok": true })))
}
