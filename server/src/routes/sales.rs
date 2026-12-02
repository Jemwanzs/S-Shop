//! Sales / POS: product picker, sale completion (one DB transaction), sale
//! history, receipts, returns, cancellations and receipt sharing.

use axum::extract::{Path, Query, State};
use axum::routing::{get, post};
use axum::{Json, Router};
use chrono::{DateTime, Duration, NaiveDate, Utc};
use rust_decimal::Decimal;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::PgConnection;
use uuid::Uuid;

use super::{like, Outcome, Page, Period};
use crate::audit::{self, Entry};
use crate::auth::{verify_pin, Ctx};
use crate::error::{bad, refused, rule, AppError, AppResult};
use crate::inventory::{self, Check, Movement};
use crate::loyalty;
use crate::notify;
use crate::routes::approvals::ApprovalRow;
use crate::settings::{self, QuantityEntry, TenantSettings};
use crate::state::AppState;
use crate::util::{money_str, next_doc_no, round2};
use crate::workflow;

pub fn routes() -> Router<AppState> {
    Router::new()
        .route("/pos/products", get(pos_products))
        .route("/sales", get(list).post(create))
        .route("/sales/{id}", get(detail))
        .route("/sales/check-barcode", post(check_barcode))
        .route("/credit/{id}/recall", post(recall_credit))
        .route("/sales/{id}/return", post(return_items))
        .route("/sales/{id}/exchange", post(exchange))
        .route("/sales/{id}/cancel", post(cancel))
        .route("/sales/{id}/share", post(share))
        .route("/sales/owners", get(owners))
        .route("/sales/{id}/owner-change", post(request_owner_change))
}

// ───────────────────────────── POS product picker ─────────────────────────────

#[derive(Serialize, sqlx::FromRow)]
struct PosProduct {
    id: Uuid,
    code: String,
    name: String,
    nickname: String,
    category_name: Option<String>,
    barcode: Option<String>,
    track_items: bool,
    /// Roadmap 131: None = no selling price set yet (staff type the price).
    marked_price: Option<Decimal>,
    max_discount: Option<Decimal>,
    loyalty_eligible: bool,
    loyalty_threshold: Option<Decimal>,
    loyalty_points_per: Option<i32>,
    on_hand: i32,
    reserved: i32,
    available: i32,
    /// Roadmap 207: counted by barcode at this branch — every unit sold names its barcode.
    barcode_counted: bool,
    primary_photo_id: Option<Uuid>,
    photo_count: i64,
    /// Roadmap 110: sales performance rank at this branch (1 = top) and its score, when ranking is on.
    rank: Option<i64>,
    rank_score: Option<Decimal>,
}

#[derive(Deserialize)]
struct PosQuery {
    q: Option<String>,
    branch_id: Option<Uuid>,
    category_id: Option<Uuid>,
    /// include products that are out of stock (shown greyed out)
    all: Option<bool>,
}

/// First business day of a ranking period: today, this week (from Monday) or this month.
pub fn period_start(today: NaiveDate, period: &str) -> NaiveDate {
    use chrono::Datelike;
    match period {
        "today" => today,
        "month" => today.with_day(1).unwrap_or(today),
        _ => today - Duration::days(today.weekday().num_days_from_monday() as i64),
    }
}

async fn pos_products(State(state): State<AppState>, ctx: Ctx, Query(q): Query<PosQuery>) -> AppResult<Json<Vec<PosProduct>>> {
    ctx.require("sales.create")?;
    let branch = ctx.branch_or_current(q.branch_id)?;
    // Roadmap 110: top sellers first — completed sales at this branch in the chosen period (business time zone,
    // weeks from Monday), net of returns; cancelled sales never count. Searching keeps the search order.
    let s = settings::load(&mut *state.db.acquire().await?, ctx.tenant_id).await?;
    let ts = &s.sales.top_selling;
    let today = ctx.today();
    let from = period_start(today, &ts.period);
    let ranking = ts.enabled && q.q.as_deref().is_none_or(|x| x.trim().is_empty());
    let rows = sqlx::query_as(
        "WITH sold AS (
             SELECT si.product_id, SUM(si.quantity - si.returned_qty) AS qty, SUM((si.quantity - si.returned_qty) * si.unit_price) AS value,
                    COUNT(DISTINCT s.id) FILTER (WHERE si.quantity - si.returned_qty > 0) AS sales
             FROM sale_items si JOIN sales s ON s.id = si.sale_id
             WHERE $6 AND s.tenant_id = $1 AND s.branch_id = $2 AND s.status <> 'cancelled' AND COALESCE(si.sale_date, s.business_date) BETWEEN $7 AND $8
             GROUP BY si.product_id),
         scored AS (
             SELECT product_id, CASE $9 WHEN 'value' THEN value WHEN 'sales' THEN sales::numeric ELSE qty::numeric END AS score FROM sold),
         ranked AS (
             SELECT product_id, score, ROW_NUMBER() OVER (ORDER BY score DESC, product_id) AS rank FROM scored WHERE score > 0)
         SELECT p.id, p.code, p.name, p.nickname, c.name AS category_name, p.barcode, p.track_items,
                effective_price(p.id, $2, p.marked_price) AS marked_price, p.max_discount,
                p.loyalty_eligible, p.loyalty_threshold, p.loyalty_points_per,
                COALESCE(sl.on_hand,0) AS on_hand, COALESCE(sl.reserved,0) AS reserved,
                COALESCE(sl.on_hand,0) - COALESCE(sl.reserved,0) AS available,
                (sl.barcode_counted_at IS NOT NULL AND NOT p.track_items) AS barcode_counted,
                (SELECT ph.id FROM product_photos ph WHERE ph.product_id = p.id ORDER BY ph.is_primary DESC, ph.sort_order LIMIT 1) AS primary_photo_id,
                (SELECT COUNT(*) FROM product_photos ph WHERE ph.product_id = p.id) AS photo_count,
                r.rank, r.score AS rank_score
         FROM products p
         LEFT JOIN categories c ON c.id = p.category_id
         LEFT JOIN stock_levels sl ON sl.product_id = p.id AND sl.branch_id = $2
         LEFT JOIN ranked r ON r.product_id = p.id
         WHERE p.tenant_id = $1 AND p.is_active
           AND (p.all_branches OR EXISTS (SELECT 1 FROM product_branches pb WHERE pb.product_id = p.id AND pb.branch_id = $2))
           AND ($3::text IS NULL OR p.name ILIKE $3 OR p.nickname ILIKE $3 OR p.code ILIKE $3 OR p.barcode ILIKE $3)
           AND ($4::uuid IS NULL OR p.category_id = $4)
           AND ($5 OR COALESCE(sl.on_hand,0) - COALESCE(sl.reserved,0) > 0)
         -- Roadmap 114: top sellers, then sellable, then (when chosen) products with a photo, then by name.
         ORDER BY r.rank NULLS LAST, (COALESCE(sl.on_hand,0) - COALESCE(sl.reserved,0) > 0) DESC,
                  CASE WHEN $10 THEN EXISTS (SELECT 1 FROM product_photos ph WHERE ph.product_id = p.id) END DESC NULLS LAST, p.name
         LIMIT 200",
    )
    .bind(ctx.tenant_id)
    .bind(branch)
    .bind(like(&q.q))
    .bind(q.category_id)
    // Roadmap 186: out-of-stock products only for people allowed to see them while selling (never sold regardless).
    .bind(q.all.unwrap_or(false) && ctx.can("sales.view_out_of_stock"))
    .bind(ranking)
    .bind(from)
    .bind(today)
    .bind(&ts.metric)
    .bind(s.sales.pos.images_first)
    .fetch_all(&state.db)
    .await?;
    Ok(Json(rows))
}

// ───────────────────────────── Sale completion ─────────────────────────────

#[derive(Deserialize, Serialize, Clone)]
pub struct LineInput {
    pub product_id: Uuid,
    pub quantity: i32,
    pub unit_price: Decimal,
    pub barcode: Option<String>,
    /// Roadmap 115: this line's own sale date (None = the sale's date).
    #[serde(default)]
    pub sale_date: Option<NaiveDate>,
    /// Roadmap 137: how the barcode was captured — scanner | camera | manual (typed).
    #[serde(default)]
    pub scan_source: Option<String>,
}

#[derive(Deserialize, Serialize, Clone, Default)]
pub struct PaymentInput {
    pub method: String,
    #[serde(default)]
    pub reference: String,
    pub mpesa_request_id: Option<Uuid>,
    #[serde(default)]
    pub phone: String,
    /// Roadmap 91: validating a sale that will wait for its STK Push — everything is checked except the payment.
    #[serde(skip)]
    pub dry_run: bool,
}

/// Part-payment taken at the moment of a credit sale; the rest stays on credit.
#[derive(Deserialize, Serialize, Clone)]
pub struct DepositInput {
    pub amount: Decimal,
    pub method: String,
    #[serde(default)]
    pub reference: String,
    pub mpesa_request_id: Option<Uuid>,
}

/// Roadmap 107: one part of a split payment (`payment.method = "split"`). Each method at most once per sale.
#[derive(Deserialize, Serialize, Clone)]
pub struct SplitLine {
    pub method: String,
    pub amount: Decimal,
    #[serde(default)]
    pub reference: String,
    pub mpesa_request_id: Option<Uuid>,
}

#[derive(Deserialize, Serialize, Clone)]
pub struct CustomerInput {
    pub mobile: String,
    #[serde(default)]
    pub first_name: String,
    #[serde(default)]
    pub nickname: String,
}

#[derive(Deserialize, Clone)]
pub struct Supervisor {
    pub email: String,
    pub pin: String,
}

#[derive(Deserialize, Serialize, Clone)]
pub struct CreateBody {
    pub branch_id: Option<Uuid>,
    pub customer_id: Option<Uuid>,
    pub customer: Option<CustomerInput>,
    pub items: Vec<LineInput>,
    pub payment: PaymentInput,
    #[serde(default)]
    pub redeem_points: i64,
    pub due_date: Option<NaiveDate>,
    pub deposit: Option<DepositInput>,
    /// Roadmap 107: the parts of a split payment, and whether any remainder stays on credit.
    #[serde(default)]
    pub payments: Vec<SplitLine>,
    #[serde(default)]
    pub on_credit: bool,
    #[serde(default)]
    pub notes: String,
    /// Never stored: a sale waiting for its STK Push keeps only the verified approver (roadmap 91).
    #[serde(skip_serializing)]
    pub supervisor: Option<Supervisor>,
    pub client_ref: Option<Uuid>,
    /// Offline POS: when the sale was made on the device (sent later). Needs `client_ref`; within 72 hours.
    pub offline_at: Option<DateTime<Utc>>,
    /// Sale Owner (roadmap 62): the employee credited with the sale; default the signed-in user.
    pub owner_id: Option<Uuid>,
    /// Roadmap 115: the sale's date (None = today); earlier dates need `sales.backdate`, never in the future.
    #[serde(default)]
    pub sale_date: Option<NaiveDate>,
}

/// Offline sales may be at most this old when they reach the server.
const OFFLINE_MAX_AGE_HOURS: i64 = 72;

/// Everything needed to record a sale; shared by the counter and order completion.
pub struct SaleInput {
    pub branch_id: Uuid,
    pub customer_id: Option<Uuid>,
    pub lines: Vec<LineInput>,
    pub payment: PaymentInput,
    pub redeem_points: i64,
    pub due_date: Option<NaiveDate>,
    pub deposit: Option<DepositInput>,
    pub notes: String,
    pub approved_by: Option<Uuid>,
    pub order_id: Option<Uuid>,
    pub client_ref: Option<Uuid>,
    /// Exchanges: value of goods returned on another sale, applied to this sale before the chosen payment.
    pub exchange: Option<ExchangeCredit>,
    /// Sale Owner credited with the sale (None = the person recording it, who is always Recorded By).
    pub owner_id: Option<Uuid>,
    /// Roadmap 106: a supervisor approved redeeming points (when the business requires it).
    pub redemption_approved: bool,
    /// Roadmap 107: split payment parts (with `payment.method = "split"`) and leaving the remainder on credit.
    pub split: Vec<SplitLine>,
    pub on_credit: bool,
    /// Roadmap 115: the sale's effective date (None = today) — lines may carry their own (`LineInput::sale_date`).
    pub sale_date: Option<NaiveDate>,
}

/// Roadmap 115: the earliest date a sale may be recorded on.
const EARLIEST_SALE_DATE: (i32, u32, u32) = (2000, 1, 1);

/// Checks a requested sale / line date and returns it when it is earlier than today (None = today, as before).
fn backdate(ctx: &Ctx, day: Option<NaiveDate>, what: &str) -> AppResult<Option<NaiveDate>> {
    let Some(day) = day else { return Ok(None) };
    // The business day (late trading counts towards the previous day) or the calendar day — both are "today".
    let today = ctx.today();
    let calendar = Utc::now().with_timezone(&ctx.tz).date_naive();
    if day > today.max(calendar) {
        return Err(rule(format!("{what} cannot be in the future")));
    }
    let earliest = NaiveDate::from_ymd_opt(EARLIEST_SALE_DATE.0, EARLIEST_SALE_DATE.1, EARLIEST_SALE_DATE.2).expect("valid date");
    if day < earliest {
        return Err(rule(format!("{what} is too far in the past")));
    }
    if day >= today {
        return Ok(None);
    }
    if !ctx.can("sales.backdate") {
        return Err(AppError::Forbidden("You cannot record sales with an earlier date".into()));
    }
    Ok(Some(day))
}

/// Roadmap 115: a backdated line must not leave the branch's stock negative on any day from its date to today
/// (stock received counts from the day it was received).
pub(crate) async fn check_stock_history(conn: &mut PgConnection, ctx: &Ctx, branch: Uuid, product: Uuid, from: NaiveDate) -> AppResult<()> {
    let short: Option<(NaiveDate, i64, String)> = sqlx::query_as(
        "WITH m AS (SELECT CASE WHEN quantity > 0 THEN LEAST(business_date, occurred_on) ELSE business_date END AS d, quantity
                    FROM stock_movements WHERE tenant_id = $1 AND branch_id = $2 AND product_id = $3),
              daily AS (SELECT d, SUM(quantity) AS q FROM m GROUP BY d),
              run AS (SELECT d, SUM(q) OVER (ORDER BY d) AS balance FROM daily)
         SELECT r.d, r.balance::bigint, p.name FROM run r, products p
         WHERE p.id = $3 AND r.d >= $4 AND r.balance < 0 ORDER BY r.d LIMIT 1",
    )
    .bind(ctx.tenant_id)
    .bind(branch)
    .bind(product)
    .bind(from)
    .fetch_optional(&mut *conn)
    .await?;
    match short {
        Some((day, _, name)) => Err(refused(
            "Not enough stock on that date",
            format!("{name} did not have enough stock on {} for a sale dated {}.", day.format("%-d %b %Y"), from.format("%-d %b %Y")),
        )),
        None => Ok(()),
    }
}

pub struct ExchangeCredit {
    pub amount: Decimal,
    /// The return number the value comes from.
    pub reference: String,
}

#[derive(sqlx::FromRow)]
struct SaleProduct {
    name: String,
    is_active: bool,
    track_items: bool,
    barcode: Option<String>,
    /// Roadmap 131: None = no selling price set yet (staff type the price).
    marked_price: Option<Decimal>,
    max_discount: Option<Decimal>,
    cost_price: Option<Decimal>,
    loyalty_eligible: bool,
    loyalty_threshold: Option<Decimal>,
    loyalty_points_per: Option<i32>,
}

struct PreparedLine {
    product_id: Uuid,
    stock_item_id: Option<Uuid>,
    barcode: Option<String>,
    scan_source: Option<String>,
    /// Roadmap 206: the shared barcode captured at the till (one of the product's barcodes) — its units are sold.
    stock_barcode: Option<String>,
    quantity: i32,
    marked_price: Decimal,
    unit_price: Decimal,
    line_total: Decimal,
    unit_cost: Option<Decimal>,
    loyalty_eligible: bool,
    loyalty_threshold: Option<Decimal>,
    loyalty_points_per: Option<i32>,
}

async fn verify_supervisor(conn: &mut PgConnection, ctx: &Ctx, sup: &Supervisor) -> AppResult<Uuid> {
    let row: Option<(Uuid, String, bool)> = sqlx::query_as(
        // A person linked from another business of the tenant approves with their own (sign-in) PIN — roadmap 72.
        "SELECT u.id, i.pin_hash, u.is_active AND i.is_active FROM users u JOIN users i ON i.id = COALESCE(u.login_user_id, u.id)
         WHERE u.tenant_id = $1 AND lower(u.email) = lower($2)",
    )
    .bind(ctx.tenant_id)
    .bind(sup.email.trim())
    .fetch_optional(&mut *conn)
    .await?;
    match row {
        Some((id, hash, true)) if verify_pin(&sup.pin, &hash) => {
            if id == ctx.user_id {
                return Err(rule("A different person must approve this discount"));
            }
            Ok(id)
        }
        _ => Err(rule("Supervisor email or PIN is incorrect")),
    }
}

/// Validates every line, locks stock and computes prices/points. No writes except row locks.
async fn prepare_lines(
    conn: &mut PgConnection,
    ctx: &Ctx,
    s: &TenantSettings,
    input: &SaleInput,
    trusted_prices: bool,
) -> AppResult<(Vec<PreparedLine>, bool)> {
    if input.lines.is_empty() {
        return Err(bad("Add at least one item"));
    }
    let mut lines = Vec::with_capacity(input.lines.len());
    let mut excessive_discount = false;
    let mut seen_items: Vec<Uuid> = Vec::new();

    for l in &input.lines {
        // Roadmap 176: the marked price is the price at the sale's branch (its own price, else the default).
        let p: SaleProduct = sqlx::query_as(
            "SELECT name, is_active, track_items, barcode, effective_price(id, $3, marked_price) AS marked_price, max_discount, cost_price,
                    loyalty_eligible, loyalty_threshold, loyalty_points_per FROM products WHERE id = $1 AND tenant_id = $2",
        )
        .bind(l.product_id)
        .bind(ctx.tenant_id)
        .bind(input.branch_id)
        .fetch_optional(&mut *conn)
        .await?
        .ok_or(AppError::NotFound("Product"))?;
        if !p.is_active {
            return Err(rule(format!("{} is inactive and cannot be sold", p.name)));
        }
        inventory::ensure_product_in_branch(conn, ctx.tenant_id, l.product_id, input.branch_id).await?;
        if l.quantity <= 0 {
            return Err(bad(format!("Enter a quantity for {}", p.name)));
        }
        if !trusted_prices && s.sales.quantity_entry == QuantityEntry::Locked && l.quantity != 1 {
            return Err(rule("Quantity is locked to 1 — add each item separately"));
        }
        if l.unit_price < Decimal::ZERO {
            return Err(bad("Selling price cannot be negative"));
        }

        // Roadmap 131: a product without a selling price is sold at the price the cashier types — never at 0 by
        // accident; it has no marked price to discount from.
        // Roadmap 186: a price of zero (reset at this branch, or set to zero) is not a price — nothing is sold for nothing.
        if p.marked_price == Some(Decimal::ZERO) {
            return Err(refused(
                "Price needed",
                format!("{} has no selling price at this branch (it is 0) — set its price first (Settings → Products → Manage branch prices).", p.name),
            ));
        }
        let marked_price = match p.marked_price {
            Some(m) => m,
            None if !trusted_prices && l.unit_price <= Decimal::ZERO => {
                return Err(refused("Price needed", format!("{} has no selling price yet — enter the price it is sold for.", p.name)));
            }
            None => l.unit_price,
        };
        // Single pricing model: the selling price is the truth; discount = marked − selling.
        let unit_discount = marked_price - l.unit_price;
        if !trusted_prices && unit_discount > Decimal::ZERO {
            if !ctx.can("sales.discount") {
                return Err(AppError::Forbidden(format!("You cannot sell {} below its marked price", p.name)));
            }
            if p.max_discount.is_some_and(|max| unit_discount > max) {
                excessive_discount = true;
            }
        }

        let barcode = l.barcode.as_deref().map(str::trim).filter(|c| !c.is_empty()).map(String::from);
        // Roadmap 137: barcode-controlled items are cleared by scanning; a typed barcode is refused unless the business
        // allows typing at the till and this person may do it. (The capture source comes from the till and cannot be
        // proven for keyboard-style scanners — it is enforced as far as the till can tell and recorded.)
        let scan_source = match l.scan_source.as_deref() {
            None => None,
            Some(src @ ("scanner" | "camera" | "manual")) => Some(src.to_string()),
            Some(_) => return Err(bad("Unknown barcode capture")),
        };
        let controlled = p.track_items || (s.sales.require_barcode_clearance && !trusted_prices && p.barcode.is_some());
        if controlled && barcode.is_some() && scan_source.as_deref() == Some("manual") && !(s.sales.manual_barcode_entry && ctx.can("barcodes.manual_sale")) {
            return Err(refused("Scan required", format!("Typing barcodes at the till is switched off — scan the label on the {}.", p.name)));
        }
        let mut stock_item_id = None;
        let mut unit_cost = p.cost_price;
        if p.track_items {
            if l.quantity != 1 {
                return Err(rule(format!("{} is tracked per item — add one line per scanned barcode", p.name)));
            }
            let code = barcode.clone().ok_or_else(|| refused("Scan required", format!("Scan the barcode of the {} being sold.", p.name)))?;
            // Locked until the sale commits: a second till selling the same item waits, then finds it sold.
            let (id, cost) = claim_item(conn, ctx.tenant_id, l.product_id, &p.name, input.branch_id, &code, true).await?;
            if seen_items.contains(&id) {
                return Err(refused("Already in this sale", format!("{} has already been added to this sale.", super::barcodes::mask(&code))));
            }
            seen_items.push(id);
            stock_item_id = Some(id);
            unit_cost = cost.or(p.cost_price);
        } else if s.sales.require_barcode_clearance && !trusted_prices {
            if let Some(expected) = &p.barcode {
                match &barcode {
                    Some(code) => check_product_barcode(conn, ctx.tenant_id, l.product_id, &p.name, expected, code).await?,
                    None => return Err(refused("Scan required", format!("Scan {} to clear it before selling.", p.name))),
                }
            }
        }

        // Roadmap 206/207: a line naming one of the product's shared barcodes sells from that barcode's own units — however
        // the barcode was captured (a request cannot widen a barcode's stock by leaving out how it was scanned).
        let stock_barcode = match &barcode {
            Some(code) if !p.track_items && super::catalog::is_product_barcode(&mut *conn, ctx.tenant_id, l.product_id, code).await? => Some(code.clone()),
            _ => None,
        };
        let line_total = round2(l.unit_price * Decimal::from(l.quantity));
        lines.push(PreparedLine {
            product_id: l.product_id,
            stock_item_id,
            barcode,
            stock_barcode,
            scan_source: if controlled { scan_source } else { None },
            quantity: l.quantity,
            marked_price,
            unit_price: l.unit_price,
            line_total,
            unit_cost,
            loyalty_eligible: p.loyalty_eligible,
            loyalty_threshold: p.loyalty_threshold,
            loyalty_points_per: p.loyalty_points_per,
        });
    }
    Ok((lines, excessive_discount))
}

/// Validates an M-Pesa payment of `amount`: a confirmed, unused STK request (then marked used by `consumer`)
/// or, when allowed, a manually entered confirmation code. Returns the reference and the request id.
async fn confirm_mpesa(
    conn: &mut PgConnection,
    ctx: &Ctx,
    s: &TenantSettings,
    request: Option<Uuid>,
    reference: String,
    amount: Decimal,
    consumer: Uuid,
) -> AppResult<(String, Option<Uuid>)> {
    let Some(req_id) = request else {
        // Manual M-Pesa: the confirmation code is optional; when given it must look like one and be unused.
        if !s.sales.mpesa_manual_confirmation {
            return Err(refused("Use Push STK", "This business collects M-Pesa payments with Push STK only."));
        }
        let code = reference.trim().to_uppercase();
        if code.is_empty() {
            return Ok((String::new(), None));
        }
        if !(8..=12).contains(&code.len()) || !code.chars().all(|c| c.is_ascii_alphanumeric()) {
            return Err(refused("Check the M-Pesa code", "An M-Pesa confirmation code has 8 to 12 letters and digits (e.g. QFT1ABC2DE). Leave it empty if you don't have it."));
        }
        let used: Option<String> = sqlx::query_scalar(
            // Roadmap 201: a code recorded on a credit repayment counts too (its sale's receipt is named).
            "SELECT COALESCE(s.receipt_no, cs_s.receipt_no, '') FROM payments p
               LEFT JOIN sales s ON s.id = p.sale_id
               LEFT JOIN credit_sales cs ON cs.id = p.credit_sale_id LEFT JOIN sales cs_s ON cs_s.id = cs.sale_id
             WHERE p.tenant_id = $1 AND p.method = 'mpesa' AND upper(p.reference) = $2 AND p.amount > 0 LIMIT 1",
        )
        .bind(ctx.tenant_id)
        .bind(&code)
        .fetch_optional(&mut *conn)
        .await?;
        if let Some(receipt) = used {
            return Err(refused("M-Pesa code already used", format!("{code} was already recorded on sale {receipt}.")));
        }
        return Ok((code, None));
    };
    let (status, paid, receipt, consumed, usable): (String, Decimal, Option<String>, Option<Uuid>, bool) = sqlx::query_as(&format!(
        "SELECT status, COALESCE(paid_amount, amount), mpesa_receipt, consumed_by, {} FROM mpesa_requests WHERE id = $1 AND tenant_id = $2 FOR UPDATE",
        super::payments::CONSUMABLE
    ))
    .bind(req_id)
    .bind(ctx.tenant_id)
    .fetch_optional(&mut *conn)
    .await?
    .ok_or(AppError::NotFound("M-Pesa request"))?;
    if !usable {
        return Err(rule("This M-Pesa prompt belongs to another sale"));
    }
    if status != "success" {
        return Err(rule("The M-Pesa payment has not been confirmed yet"));
    }
    if consumed.is_some() {
        return Err(rule("This M-Pesa payment was already used"));
    }
    if paid < amount {
        return Err(rule(format!("M-Pesa paid {} but {} is due", money_str(paid), money_str(amount))));
    }
    sqlx::query("UPDATE mpesa_requests SET consumed_by = $2, updated_at = now() WHERE id = $1")
        .bind(req_id)
        .bind(consumer)
        .execute(&mut *conn)
        .await?;
    Ok((receipt.unwrap_or_default(), Some(req_id)))
}

/// One unit of a sale and the money allocated to it (roadmap 196).
#[derive(Debug, PartialEq)]
pub(crate) struct UnitShare {
    /// Index of the sale line.
    pub line: usize,
    /// 1-based unit number within the line.
    pub unit: i32,
    /// What the unit costs the customer: its selling price after discounts and its share of points redeemed.
    pub price: Decimal,
    /// Money received allocated to it.
    pub paid: Decimal,
}

/// Roadmap 196: the money received (`paid`) settles the cheapest units first — by their selling price after discounts
/// (and their share of any points redeemed, so the units add up to `total`); equal prices in line order, then unit order.
/// Every unit with `paid < price` is (partly) owed.
pub(crate) fn allocate_units(lines: &[(usize, Decimal, i32)], net: Decimal, total: Decimal, paid: Decimal) -> Vec<UnitShare> {
    let share = if net > Decimal::ZERO { total / net } else { Decimal::ONE };
    let mut units: Vec<UnitShare> = Vec::new();
    for &(line, unit_price, qty) in lines {
        for u in 1..=qty.max(0) {
            units.push(UnitShare { line, unit: u, price: round2(unit_price * share), paid: Decimal::ZERO });
        }
    }
    units.sort_by(|a, b| a.price.cmp(&b.price).then(a.line.cmp(&b.line)).then(a.unit.cmp(&b.unit)));
    // Rounding: the units add up to the total exactly (the difference goes to the most expensive unit).
    let sum: Decimal = units.iter().map(|u| u.price).sum();
    if let Some(last) = units.last_mut() {
        last.price += total - sum;
    }
    let mut left = paid.max(Decimal::ZERO);
    for u in units.iter_mut() {
        let take = left.min(u.price.max(Decimal::ZERO));
        u.paid = take;
        left -= take;
    }
    units
}

/// Records a complete sale inside the caller's transaction. Returns the sale id.
pub async fn record_sale(conn: &mut PgConnection, ctx: &Ctx, s: &TenantSettings, input: SaleInput, trusted_prices: bool) -> AppResult<Uuid> {
    // Roadmap 115: the sale's date and each line's date (validated on the server: never in the future; earlier dates
    // only with `sales.backdate`). `None` = today, exactly as before.
    let sale_day = backdate(ctx, input.sale_date, "The sale date")?;
    let mut line_days = Vec::with_capacity(input.lines.len());
    for l in &input.lines {
        let own = backdate(ctx, l.sale_date, "A product's sale date")?;
        // A line keeps its own date only when it differs from the sale's.
        line_days.push(if l.sale_date.is_some() && own != sale_day { Some(own.unwrap_or_else(|| ctx.today())) } else { None });
    }
    // Roadmap 121: nothing is dated in a closed period.
    for day in sale_day.iter().chain(line_days.iter().flatten()) {
        s.books.check(*day, "a sale")?;
    }
    let (lines, excessive) = prepare_lines(conn, ctx, s, &input, trusted_prices).await?;
    if excessive && input.approved_by.is_none() && !ctx.can("sales.discount_override") {
        return Err(rule("A discount exceeds the allowed maximum — supervisor approval required"));
    }
    let method = input.payment.method.as_str();
    let split = method == "split";
    if split {
        if input.split.is_empty() {
            return Err(rule("Enter how much is paid by each method"));
        }
        if input.deposit.is_some() || input.exchange.is_some() {
            return Err(rule("A split payment cannot also take a deposit or an exchange"));
        }
    } else if !s.payment_enabled(method) {
        return Err(rule("This payment method is not enabled"));
    }
    if method == "credit" {
        ctx.require_module("credit")?;
    }
    if method == "credit" && (!s.sales.credit_enabled || input.customer_id.is_none()) {
        return Err(rule("Credit sales need a customer"));
    }
    if method == "credit" && input.exchange.is_some() {
        return Err(rule("An exchange cannot be put on credit — take payment for the difference"));
    }

    let gross: Decimal = lines.iter().map(|l| l.marked_price * Decimal::from(l.quantity)).sum();
    let net: Decimal = lines.iter().map(|l| l.line_total).sum();
    let sale_id = Uuid::new_v4();

    // Points redemption reduces the amount payable (ledger written once the sale row exists).
    let mut redeemed_value = Decimal::ZERO;
    if input.redeem_points > 0 {
        ctx.require_module("loyalty")?;
        ctx.require("customers.redeem_points")?;
        if input.customer_id.is_none() {
            return Err(rule("Select the customer redeeming points"));
        }
        s.loyalty.redemption_open(Utc::now()).map_err(rule)?;
        redeemed_value = round2(Decimal::from(input.redeem_points) * s.loyalty.point_value);
        // Roadmap 106: never more than the business's share (hard maximum 50 %) of the sale — for every caller.
        let pct = s.loyalty.redemption_percent();
        let cap = round2(net * Decimal::from(pct) / Decimal::from(100));
        if redeemed_value > cap {
            return Err(rule(format!("Points can pay at most {pct}% of this sale ({cap}) — take the rest by another method")));
        }
        if s.loyalty.redemption_needs_approval && !input.redemption_approved && !ctx.can("loyalty.manage") {
            return Err(rule("Redeeming points needs a supervisor's approval"));
        }
    }
    let total = round2(net - redeemed_value);
    // Exchange: the full value of the returned goods moves onto this sale (so "exchange" payments net to zero across
    // the two sales); the chosen method collects any shortfall, and the exchange handler refunds any surplus.
    let exchange_in = input.exchange.as_ref().map_or(Decimal::ZERO, |x| x.amount.max(Decimal::ZERO));
    let due_now = (total - exchange_in).max(Decimal::ZERO);

    // Loyalty points (awarded after the sale rows exist): on the eligible payable amount (roadmap 106) — net of
    // discounts by default, and without the part paid with points unless the business chose otherwise.
    let mut points: i64 = 0;
    let mut line_points = vec![0i64; lines.len()];
    if input.customer_id.is_some() && s.loyalty.enabled && net >= s.loyalty.min_spend {
        let share = if redeemed_value > Decimal::ZERO && !s.loyalty.earn_on_redeemed && net > Decimal::ZERO { total / net } else { Decimal::ONE };
        let earn: Vec<loyalty::EarnLine> = lines
            .iter()
            .map(|l| loyalty::EarnLine {
                eligible: l.loyalty_eligible,
                threshold: l.loyalty_threshold,
                points_per: l.loyalty_points_per,
                amount: if s.loyalty.earn_base == "gross" { l.marked_price * Decimal::from(l.quantity) } else { l.line_total } * share,
            })
            .collect();
        (points, line_points) = loyalty::sale_points(s, &earn);
    }

    // Roadmap 107 — split payment: every part is checked (M-Pesa confirmed as paid, codes unused), the parts never add
    // up to more than is payable, and a remainder stays on credit only when asked for (with a customer).
    let mut split_rows: Vec<(String, Decimal, String, Option<Uuid>)> = Vec::new();
    let mut split_credit = false;
    if split {
        let mut sum = Decimal::ZERO;
        for l in &input.split {
            let m = l.method.trim();
            if matches!(m, "credit" | "split" | "exchange" | "customer_credit") || !s.payment_enabled(m) {
                return Err(rule(format!("“{m}” cannot be part of a split payment")));
            }
            if split_rows.iter().any(|r| r.0 == m) {
                return Err(rule("Use each payment method once per sale"));
            }
            let amount = round2(l.amount);
            if amount <= Decimal::ZERO {
                return Err(rule("Each part of a split payment needs an amount"));
            }
            let (mut r, mut req) = (l.reference.trim().to_uppercase(), None);
            if m == "mpesa" {
                (r, req) = confirm_mpesa(conn, ctx, s, l.mpesa_request_id, r, amount, sale_id).await?;
            }
            sum += amount;
            split_rows.push((m.to_string(), amount, r, req));
        }
        if sum > total {
            return Err(rule(format!("The payments add up to {} — more than the {} payable", money_str(sum), money_str(total))));
        }
        if sum < total {
            if !input.on_credit {
                return Err(rule(format!("{} is still to be paid — allocate it or leave it on credit", money_str(total - sum))));
            }
            ctx.require_module("credit")?;
            if !s.sales.credit_enabled || input.customer_id.is_none() {
                return Err(rule("Leaving a balance on credit needs a customer"));
            }
            split_credit = true;
        }
    }
    let on_credit = method == "credit" || split_credit;
    // What the sale records as its payment: credit while anything is owed (aging, returns, reports), otherwise the
    // single method used or "split".
    let stored_method = match (split, split_credit, split_rows.len()) {
        (true, true, _) => "credit".to_string(),
        (true, false, 1) => split_rows[0].0.clone(),
        (true, false, _) => "split".to_string(),
        _ => method.to_string(),
    };

    // Payment validation. A credit sale may take a deposit now; the rest stays on credit.
    let mut reference = input.payment.reference.trim().to_uppercase();
    let mut mpesa_request = None;
    let mut deposit = None;
    let amount_paid = match method {
        "split" => split_rows.iter().map(|r| r.1).sum(),
        "credit" => match &input.deposit {
            Some(d) if d.amount > Decimal::ZERO => {
                let amount = round2(d.amount);
                if amount >= total {
                    return Err(rule("A deposit must be less than the total — take a normal payment for the full amount"));
                }
                if d.method == "credit" || !s.payment_enabled(&d.method) {
                    return Err(rule("Choose how the deposit was paid"));
                }
                let mut dref = d.reference.trim().to_uppercase();
                let mut dreq = None;
                if d.method == "mpesa" {
                    (dref, dreq) = confirm_mpesa(conn, ctx, s, d.mpesa_request_id, dref, amount, sale_id).await?;
                }
                deposit = Some((d.method.clone(), amount, dref, dreq));
                amount
            }
            _ => Decimal::ZERO,
        },
        // Roadmap 91: a sale being validated before its STK Push — the payment is what it will wait for.
        "mpesa" if due_now > Decimal::ZERO && input.payment.dry_run => total,
        "mpesa" if due_now > Decimal::ZERO => {
            (reference, mpesa_request) = confirm_mpesa(conn, ctx, s, input.payment.mpesa_request_id, reference, due_now, sale_id).await?;
            total
        }
        _ => total,
    };

    let receipt_no = next_doc_no(conn, ctx.tenant_id, "RCP", ctx.tz).await?;
    sqlx::query(
        "INSERT INTO sales (id, tenant_id, branch_id, receipt_no, customer_id, user_id, order_id, gross_total, discount_total, total,
                            redeemed_points, redeemed_value, amount_paid, payment_method, points_earned, approved_by, notes, client_ref, owner_id,
                            effective_date)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20)",
    )
    .bind(sale_id)
    .bind(ctx.tenant_id)
    .bind(input.branch_id)
    .bind(&receipt_no)
    .bind(input.customer_id)
    .bind(ctx.user_id)
    .bind(input.order_id)
    .bind(round2(gross))
    .bind(round2(gross - net))
    .bind(total)
    .bind(input.redeem_points.max(0))
    .bind(redeemed_value)
    .bind(amount_paid)
    .bind(&stored_method)
    .bind(points)
    .bind(input.approved_by)
    .bind(input.notes.trim())
    .bind(input.client_ref)
    .bind(input.owner_id.unwrap_or(ctx.user_id))
    .bind(sale_day)
    .execute(&mut *conn)
    .await?;

    if input.redeem_points > 0 {
        let customer = input.customer_id.expect("checked above");
        loyalty::redeem(conn, s, ctx.tenant_id, customer, input.redeem_points, Some(sale_id), Some(ctx.user_id), &receipt_no).await?;
    }

    let kind = if input.order_id.is_some() { "order_completion" } else { "sale" };
    let mut backdated_products: Vec<(Uuid, NaiveDate)> = Vec::new();
    let mut line_ids: Vec<Uuid> = Vec::with_capacity(lines.len());
    for ((l, line_points), line_day) in lines.iter().zip(line_points).zip(&line_days) {
        // The day this line counts on: its own date, else the sale's (None = today).
        let day = line_day.filter(|d| *d < ctx.today()).or(if line_day.is_some() { None } else { sale_day });
        // Persist the points actually awarded per line so returns reverse exactly.
        let line_id: Uuid = sqlx::query_scalar(
            "INSERT INTO sale_items (tenant_id, sale_id, product_id, stock_item_id, barcode, quantity, marked_price, unit_price,
                                     line_total, unit_cost, points, sale_date, scan_source)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13) RETURNING id",
        )
        .bind(ctx.tenant_id)
        .bind(sale_id)
        .bind(l.product_id)
        .bind(l.stock_item_id)
        .bind(&l.barcode)
        .bind(l.quantity)
        .bind(l.marked_price)
        .bind(l.unit_price)
        .bind(l.line_total)
        .bind(l.unit_cost)
        .bind(line_points)
        .bind(line_day)
        .bind(&l.scan_source)
        .fetch_one(&mut *conn)
        .await?;
        line_ids.push(line_id);
        if let Some(item) = l.stock_item_id {
            sqlx::query("UPDATE stock_items SET status = 'sold', updated_at = now() WHERE id = $1 AND tenant_id = $2")
                .bind(item)
                .bind(ctx.tenant_id)
                .execute(&mut *conn)
                .await?;
        }
        // Roadmap 206: a shared barcode scanned (or typed) at the till sells from that barcode's units at this branch.
        let scanned = l.stock_barcode.as_deref();
        let m = Movement::new(input.branch_id, l.product_id, kind, -l.quantity)
            .item(l.stock_item_id)
            .cost(l.unit_cost)
            .price(Some(l.unit_price))
            .reference("sale", sale_id)
            .notes(&receipt_no)
            .dated(day)
            .barcode(scanned);
        let applied = inventory::apply_full(conn, ctx.tenant_id, Some(ctx.user_id), s.stock.allow_negative, Check::Available, m).await?;
        inventory::record_allocation(conn, ctx.tenant_id, "sale", sale_id, Some(line_id), l.product_id, &applied.parts).await?;
        if let Some(d) = day {
            match backdated_products.iter_mut().find(|(p, _)| *p == l.product_id) {
                Some((_, earliest)) => *earliest = (*earliest).min(d),
                None => backdated_products.push((l.product_id, d)),
            }
        }
    }
    if !s.stock.allow_negative {
        for (product, from) in &backdated_products {
            check_stock_history(conn, ctx, input.branch_id, *product, *from).await?;
        }
    }

    // Roadmap 196: several units left (partly) on credit — the money received pays the cheapest units first and every
    // unit still owing gets its own credit record on this one sale (one item per credit record, as roadmap 179 asks).
    let units_total: i32 = lines.iter().map(|l| l.quantity).sum();
    let per_item = on_credit && s.sales.credit_single_item && units_total > 1;
    if per_item {
        let customer = input.customer_id.expect("checked above");
        let due = input.due_date.unwrap_or_else(|| sale_day.unwrap_or_else(|| ctx.today()) + Duration::days(s.sales.credit_default_days));
        let units: Vec<(usize, Decimal, i32)> = lines.iter().enumerate().map(|(i, l)| (i, l.unit_price, l.quantity)).collect();
        for a in allocate_units(&units, net, total, amount_paid).into_iter().filter(|a| a.paid < a.price) {
            sqlx::query(
                "INSERT INTO credit_sales (tenant_id, branch_id, sale_id, customer_id, user_id, original_amount, due_date, amount_paid, status,
                                           sale_item_id, unit_no, item_price, paid_at_sale)
                 VALUES ($1,$2,$3,$4,$5,$6,$7,$8, CASE WHEN $8 > 0 THEN 'partially_paid' ELSE 'outstanding' END, $9,$10,$6,$8)",
            )
            .bind(ctx.tenant_id)
            .bind(input.branch_id)
            .bind(sale_id)
            .bind(customer)
            .bind(ctx.user_id)
            .bind(a.price)
            .bind(due)
            .bind(a.paid)
            .bind(line_ids[a.line])
            .bind(a.unit)
            .execute(&mut *conn)
            .await?;
        }
        // The money received belongs to the sale (receipt) once; each credit records the share it was given.
        let parts: Vec<(String, Decimal, String, Option<Uuid>)> = deposit.clone().into_iter().chain(split_rows.clone()).collect();
        for (dmethod, amount, dref, dreq) in &parts {
            sqlx::query(
                "INSERT INTO payments (tenant_id, branch_id, sale_id, method, amount, reference, phone, mpesa_request_id, user_id)
                 VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)",
            )
            .bind(ctx.tenant_id)
            .bind(input.branch_id)
            .bind(sale_id)
            .bind(dmethod)
            .bind(amount)
            .bind(dref)
            .bind(input.payment.phone.trim())
            .bind(dreq)
            .bind(ctx.user_id)
            .execute(&mut *conn)
            .await?;
        }
    } else if on_credit {
        let customer = input.customer_id.expect("checked above");
        let due = input.due_date.unwrap_or_else(|| sale_day.unwrap_or_else(|| ctx.today()) + Duration::days(s.sales.credit_default_days));
        let credit_id: Uuid = sqlx::query_scalar(
            "INSERT INTO credit_sales (tenant_id, branch_id, sale_id, customer_id, user_id, original_amount, due_date, amount_paid, status)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8, CASE WHEN $8 > 0 THEN 'partially_paid' ELSE 'outstanding' END) RETURNING id",
        )
        .bind(ctx.tenant_id)
        .bind(input.branch_id)
        .bind(sale_id)
        .bind(customer)
        .bind(ctx.user_id)
        .bind(total)
        .bind(due)
        .bind(amount_paid)
        .fetch_one(&mut *conn)
        .await?;
        // The deposit / split parts belong to both the sale (receipt) and the credit (payment history).
        let parts: Vec<(String, Decimal, String, Option<Uuid>)> = deposit.clone().into_iter().chain(split_rows.clone()).collect();
        for (dmethod, amount, dref, dreq) in &parts {
            sqlx::query(
                "INSERT INTO payments (tenant_id, branch_id, sale_id, credit_sale_id, method, amount, reference, phone, mpesa_request_id, user_id)
                 VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)",
            )
            .bind(ctx.tenant_id)
            .bind(input.branch_id)
            .bind(sale_id)
            .bind(credit_id)
            .bind(dmethod)
            .bind(amount)
            .bind(dref)
            .bind(input.payment.phone.trim())
            .bind(dreq)
            .bind(ctx.user_id)
            .execute(&mut *conn)
            .await?;
        }
    } else if total > Decimal::ZERO {
        if let Some(x) = &input.exchange {
            if exchange_in > Decimal::ZERO {
                sqlx::query(
                    "INSERT INTO payments (tenant_id, branch_id, sale_id, method, amount, reference, user_id) VALUES ($1,$2,$3,'exchange',$4,$5,$6)",
                )
                .bind(ctx.tenant_id)
                .bind(input.branch_id)
                .bind(sale_id)
                .bind(exchange_in)
                .bind(&x.reference)
                .bind(ctx.user_id)
                .execute(&mut *conn)
                .await?;
            }
        }
    }
    // A fully paid split sale: one payment row per part.
    if split && !split_credit {
        for (m, amount, r, req) in &split_rows {
            sqlx::query(
                "INSERT INTO payments (tenant_id, branch_id, sale_id, method, amount, reference, phone, mpesa_request_id, user_id)
                 VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)",
            )
            .bind(ctx.tenant_id)
            .bind(input.branch_id)
            .bind(sale_id)
            .bind(m)
            .bind(amount)
            .bind(r)
            .bind(input.payment.phone.trim())
            .bind(req)
            .bind(ctx.user_id)
            .execute(&mut *conn)
            .await?;
        }
    }
    if method != "credit" && !split && due_now > Decimal::ZERO {
        sqlx::query(
            "INSERT INTO payments (tenant_id, branch_id, sale_id, method, amount, reference, phone, mpesa_request_id, user_id)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)",
        )
        .bind(ctx.tenant_id)
        .bind(input.branch_id)
        .bind(sale_id)
        .bind(method)
        .bind(due_now)
        .bind(&reference)
        .bind(input.payment.phone.trim())
        .bind(mpesa_request)
        .bind(ctx.user_id)
        .execute(&mut *conn)
        .await?;
    }

    // Roadmap 115: the credit and every payment follow the sale's date — except M-Pesa payments confirmed by
    // Safaricom (STK), which keep their real confirmation day.
    if sale_day.is_some() {
        sqlx::query("UPDATE credit_sales SET effective_date = $3 WHERE sale_id = $1 AND tenant_id = $2")
            .bind(sale_id)
            .bind(ctx.tenant_id)
            .bind(sale_day)
            .execute(&mut *conn)
            .await?;
        sqlx::query("UPDATE payments SET effective_date = $3 WHERE sale_id = $1 AND tenant_id = $2 AND mpesa_request_id IS NULL")
            .bind(sale_id)
            .bind(ctx.tenant_id)
            .bind(sale_day)
            .execute(&mut *conn)
            .await?;
    }

    if let Some(customer) = input.customer_id {
        loyalty::record_purchase(conn, s, customer, total, 1).await?;
        loyalty::award_sale(conn, s, ctx.tenant_id, customer, sale_id, points, Some(ctx.user_id), ctx.today()).await?;
    }

    if let Some(approver) = input.approved_by {
        // Counter-side supervisor approval is recorded in the approvals register for the audit trail.
        sqlx::query(
            "INSERT INTO approvals (tenant_id, action, entity_type, entity_id, branch_id, summary, amount, status, requested_by, decided_by, decided_at)
             VALUES ($1,'sale.discount','sale',$2,$3,$4,$5,'approved',$6,$7,now())",
        )
        .bind(ctx.tenant_id)
        .bind(sale_id)
        .bind(input.branch_id)
        .bind(format!("Discount override on {receipt_no}"))
        .bind(round2(gross - net))
        .bind(ctx.user_id)
        .bind(approver)
        .execute(&mut *conn)
        .await?;
    }

    audit::record(
        conn,
        ctx,
        Entry::new("sales", "create", "sale", sale_id).branch(input.branch_id).after(json!({
            "receipt_no": receipt_no, "total": total, "discount": round2(gross - net), "method": method,
            "items": lines.len(), "points": points, "order_id": input.order_id,
            // Roadmap 115: an earlier effective date (the real entry time is the audit entry's own time).
            "sale_date": sale_day, "line_dates": line_days.iter().flatten().collect::<Vec<_>>(),
        })),
    )
    .await?;
    Ok(sale_id)
}

/// One barcode check for the till (at scan time) and the sale (at checkout): the scanned unit must be this product,
/// at this branch, and in stock. `lock` holds the row until the sale commits. Returns the item and its cost.
pub async fn claim_item(
    conn: &mut PgConnection,
    tenant_id: Uuid,
    product_id: Uuid,
    product_name: &str,
    branch_id: Uuid,
    code: &str,
    lock: bool,
) -> AppResult<(Uuid, Option<Decimal>)> {
    let item: Option<(Uuid, Option<Decimal>)> = sqlx::query_as(&format!(
        "SELECT id, cost_price FROM stock_items WHERE tenant_id = $1 AND product_id = $2 AND branch_id = $3
           AND barcode = $4 AND status = 'in_stock'{}",
        if lock { " FOR UPDATE" } else { "" }
    ))
    .bind(tenant_id)
    .bind(product_id)
    .bind(branch_id)
    .bind(code)
    .fetch_optional(&mut *conn)
    .await?;
    if let Some(found) = item {
        return Ok(found);
    }
    // Explain why: the most relevant unit carrying this barcode (active ones first).
    let unit: Option<(Uuid, String, Uuid, String, String)> = sqlx::query_as(
        "SELECT si.product_id, p.name, si.branch_id, b.name, si.status FROM stock_items si
         JOIN products p ON p.id = si.product_id JOIN branches b ON b.id = si.branch_id
         WHERE si.tenant_id = $1 AND si.barcode = $2
         ORDER BY (si.status IN ('in_stock','reserved','in_transit')) DESC, si.updated_at DESC LIMIT 1",
    )
    .bind(tenant_id)
    .bind(code)
    .fetch_optional(&mut *conn)
    .await?;
    Err(match unit {
        None => match product_with_barcode(conn, tenant_id, code).await? {
            Some((pid, name)) if pid != product_id => mismatch(&name),
            _ => refused("Unknown barcode", format!("{code} is not registered to any {product_name} in stock. Scan the barcode on the item.")),
        },
        Some((pid, name, ..)) if pid != product_id => mismatch(&name),
        Some((_, _, bid, bname, status)) => match status.as_str() {
            "in_stock" if bid != branch_id => refused("Wrong branch", format!("This item is currently held at {bname}.")),
            "sold" => refused("Item already sold", "This stock item is no longer available."),
            "in_transit" => refused("Item in transit", "This item is being transferred and cannot be sold until the branch receives it."),
            "reserved" => refused("Item reserved", "This item is reserved for a customer order."),
            "written_off" => refused("Item written off", "This item was written off and is not in stock."),
            "returned_to_supplier" => refused("Returned to supplier", "This item was returned to the supplier."),
            _ => refused("Item unavailable", "This stock item is not available for sale."),
        },
    })
}

fn mismatch(other: &str) -> AppError {
    refused("Barcode mismatch", format!("This barcode belongs to {other}. Scan the selected item's barcode."))
}

async fn product_with_barcode(conn: &mut PgConnection, tenant_id: Uuid, code: &str) -> AppResult<Option<(Uuid, String)>> {
    Ok(sqlx::query_as("SELECT id, name FROM products WHERE tenant_id = $1 AND barcode = $2 ORDER BY is_active DESC LIMIT 1")
        .bind(tenant_id)
        .bind(code)
        .fetch_optional(&mut *conn)
        .await?)
}

/// Products cleared by their product barcode (not tracked per unit).
async fn check_product_barcode(conn: &mut PgConnection, tenant_id: Uuid, product: Uuid, name: &str, expected: &str, code: &str) -> AppResult<()> {
    if code == expected || super::catalog::is_product_barcode(conn, tenant_id, product, code).await? {
        return Ok(());
    }
    let owner = match product_with_barcode(conn, tenant_id, code).await? {
        Some((_, other)) => Some(other),
        None => sqlx::query_scalar(
            "SELECT p.name FROM stock_items si JOIN products p ON p.id = si.product_id WHERE si.tenant_id = $1 AND si.barcode = $2 LIMIT 1",
        )
        .bind(tenant_id)
        .bind(code)
        .fetch_optional(&mut *conn)
        .await?,
    };
    Err(match owner {
        Some(other) => mismatch(&other),
        None => refused("Barcode mismatch", format!("This is not the barcode of {name}. Scan the selected item's barcode.")),
    })
}

#[derive(Deserialize)]
struct CheckBarcodeBody {
    product_id: Uuid,
    barcode: String,
    branch_id: Option<Uuid>,
}

/// Validates a scan before "Add to cart" with the same rules as checkout (nothing is reserved or cleared here).
async fn check_barcode(State(state): State<AppState>, ctx: Ctx, Json(b): Json<CheckBarcodeBody>) -> AppResult<Json<Value>> {
    ctx.require("sales.create")?;
    let branch = ctx.branch_or_current(b.branch_id)?;
    let code = b.barcode.trim();
    if code.is_empty() {
        return Err(bad("Scan or type a barcode"));
    }
    let mut conn = state.db.acquire().await?;
    let (name, track, expected): (String, bool, Option<String>) =
        sqlx::query_as("SELECT name, track_items, barcode FROM products WHERE id = $1 AND tenant_id = $2")
            .bind(b.product_id)
            .bind(ctx.tenant_id)
            .fetch_optional(&mut *conn)
            .await?
            .ok_or(AppError::NotFound("Product"))?;
    if track {
        let (id, _) = claim_item(&mut conn, ctx.tenant_id, b.product_id, &name, branch, code, false).await?;
        return Ok(Json(json!({ "ok": true, "barcode": code, "stock_item_id": id })));
    }
    match expected {
        Some(expected) => check_product_barcode(&mut conn, ctx.tenant_id, b.product_id, &name, &expected, code).await?,
        None => return Err(refused("No barcode registered", format!("{name} has no barcode on record, so it cannot be cleared by scanning."))),
    }
    // Roadmap 207: what this barcode can supply here, so the till caps the line at it.
    let s = crate::inventory::barcode_available(&mut conn, branch, b.product_id, code).await?;
    Ok(Json(json!({ "ok": true, "barcode": code, "barcode_stock": { "barcode": code, "own": s.own, "unassigned": s.unassigned, "counted": s.counted, "available": s.available() } })))
}

async fn create(State(state): State<AppState>, ctx: Ctx, Json(b): Json<CreateBody>) -> AppResult<Json<Value>> {
    ctx.require("sales.create")?;
    crate::geo::require_on_site(&mut *state.db.acquire().await?, &ctx, "sales").await?;
    let branch = ctx.branch_or_current(b.branch_id)?;
    if branch != ctx.branch_id {
        ctx.require("sales.change_branch")?;
    }

    // A retried submit returns the original sale instead of selling twice.
    if let Some(cref) = b.client_ref {
        if let Some(id) = sqlx::query_scalar::<_, Uuid>("SELECT id FROM sales WHERE tenant_id = $1 AND client_ref = $2")
            .bind(ctx.tenant_id)
            .bind(cref)
            .fetch_optional(&state.db)
            .await?
        {
            return Ok(Json(sale_detail(&state, &ctx, id).await?));
        }
    }

    // Offline sales: only what needs no live check, recorded at the time it was made.
    if let Some(at) = b.offline_at {
        let now = Utc::now();
        if b.client_ref.is_none() {
            return Err(bad("Offline sales need a client reference"));
        }
        if at > now + Duration::minutes(5) || at < now - Duration::hours(OFFLINE_MAX_AGE_HOURS) {
            return Err(refused("Offline sale too old", format!("Offline sales must reach the server within {OFFLINE_MAX_AGE_HOURS} hours. Record it again as a new sale.")));
        }
        let live_only = b.payment.method == "credit" || b.payment.method == "mpesa" && b.payment.mpesa_request_id.is_some()
            || b.redeem_points > 0 || b.deposit.is_some() || b.supervisor.is_some() || b.customer.is_some()
            || b.payment.method == "split" || !b.payments.is_empty() || b.on_credit;
        if live_only {
            return Err(refused("Needs a connection", "Credit, split payments, M-Pesa push, points, deposits, new customers and supervisor approvals cannot be recorded offline."));
        }
    }
    let mut tx = state.db.begin().await?;
    let (sale_id, branch, product_ids, s) = create_in_tx(&mut tx, &ctx, b, None).await?;
    // The receipt is issued with the sale and never changes afterwards (roadmap 65).
    crate::receipts::issue_original(&mut tx, ctx.tenant_id, sale_id, Some(ctx.user_id)).await?;
    tx.commit().await?;

    after_sale(&state, &ctx, &s, sale_id, branch, &product_ids).await;
    Ok(Json(sale_detail(&state, &ctx, sale_id).await?))
}

/// Records a counter sale inside the caller's transaction (everything but the receipt and the after-sale effects):
/// customer, trading hours, supervisor approval, lines, payment. Shared by the counter and by sales that waited for
/// their STK Push (roadmap 91), which pass the approver verified when they were submitted.
pub async fn create_in_tx(tx: &mut PgConnection, ctx: &Ctx, b: CreateBody, approved: Option<Uuid>) -> AppResult<(Uuid, Uuid, Vec<Uuid>, TenantSettings)> {
    let sold_at = b.offline_at.unwrap_or_else(Utc::now);
    let branch = ctx.branch_or_current(b.branch_id)?;
    // Sale Owner: someone else only with "Assign sale owner", and only an eligible salesperson of this branch.
    let owner_id = match b.owner_id {
        Some(o) if o != ctx.user_id => {
            ctx.require("sales.assign_owner")?;
            if !eligible_owner(&mut *tx, ctx.tenant_id, branch, o).await? {
                return Err(rule("That person cannot be credited with sales at this branch"));
            }
            Some(o)
        }
        _ => None,
    };
    let s = settings::load(&mut *tx, ctx.tenant_id).await?;
    // Roadmap 179 / 196: with *One item per credit sale* each credit record holds one item — a cart of several items
    // left (partly) on credit is one sale whose unpaid items each get their own credit record (see `record_sale`).
    if s.workspace.outside_hours == settings::OutsideHours::Block && !ctx.can("sales.outside_hours") {
        let hours = settings::branch_hours(&mut *tx, ctx.tenant_id, branch, &s).await?;
        if !hours.is_open(sold_at.with_timezone(&ctx.tz).naive_local()) {
            return Err(rule(format!("The branch is closed (trading hours {}–{}). Sales outside trading hours need permission.", hours.open, hours.close)));
        }
    }

    let customer_id = match (b.customer_id, &b.customer) {
        (Some(id), _) => {
            let ok: bool = sqlx::query_scalar("SELECT EXISTS (SELECT 1 FROM customers WHERE id = $1 AND tenant_id = $2)")
                .bind(id)
                .bind(ctx.tenant_id)
                .fetch_one(&mut *tx)
                .await?;
            if !ok {
                return Err(AppError::NotFound("Customer"));
            }
            Some(id)
        }
        (None, Some(c)) if !c.mobile.trim().is_empty() => {
            Some(super::customers::upsert_by_mobile(&mut *tx, ctx.tenant_id, Some(ctx.user_id), &c.mobile, &c.first_name, &c.nickname).await?.0)
        }
        _ => None,
    };

    let mut approved_by = approved;
    // Roadmap 106: when redeeming points needs a supervisor, one who may manage loyalty (or approve discounts) approves.
    let redeem_approval = b.redeem_points > 0 && s.loyalty.redemption_needs_approval;
    let mut redemption_approved = false;
    let can_approve_redemption = |perms: &[String]| perms.iter().any(|p| p == "*" || p == "loyalty.manage" || p == "sales.discount_override");
    if let Some(approver) = approved {
        // Verified when the sale was submitted (a sale that waited for its STK Push).
        if redeem_approval {
            let perms: Vec<String> = sqlx::query_scalar("SELECT r.permissions FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = $1")
                .bind(approver)
                .fetch_one(&mut *tx)
                .await?;
            redemption_approved = can_approve_redemption(&perms);
        }
    } else if let Some(sup) = &b.supervisor {
        let approver = verify_supervisor(&mut *tx, &ctx, sup).await?;
        let perms: Vec<String> = sqlx::query_scalar("SELECT r.permissions FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = $1")
            .bind(approver)
            .fetch_one(&mut *tx)
            .await?;
        let allowed = if workflow::needs_approval(&mut *tx, &ctx, "sale.discount", workflow::Gate::branch(branch)).await? {
            workflow::can_decide(&mut *tx, ctx.tenant_id, "sale.discount", Some(branch), Some(ctx.user_id), workflow::Decider { approver, level: 1, decided_by: &[] }).await?
        } else {
            perms.iter().any(|p| p == "*" || p == "sales.discount_override")
        };
        redemption_approved = redeem_approval && can_approve_redemption(&perms);
        if !allowed && !redemption_approved {
            return Err(rule(if redeem_approval { "That supervisor cannot approve points redemption" } else { "That supervisor cannot approve discounts" }));
        }
        // Discounts stay approved only by someone allowed to approve discounts.
        if allowed {
            approved_by = Some(approver);
        }
        if redemption_approved && !allowed {
            approved_by = Some(approver);
            let input = SaleInput {
                branch_id: branch,
                customer_id,
                lines: b.items.clone(),
                payment: b.payment.clone(),
                redeem_points: 0,
                due_date: None,
                deposit: None,
                notes: String::new(),
                approved_by: None,
                order_id: None,
                client_ref: None,
                exchange: None,
                owner_id: None,
                redemption_approved: false,
                split: Vec::new(),
                on_credit: false,
                sale_date: None,
            };
            if prepare_lines(&mut *tx, &ctx, &s, &input, false).await?.1 && !ctx.can("sales.discount_override") {
                return Err(rule("That supervisor can approve the points, not the discount — a discount exceeds the allowed maximum"));
            }
        }
    } else if workflow::needs_approval(&mut *tx, &ctx, "sale.discount", workflow::Gate::branch(branch)).await? {
        // With the workflow on, even override holders need a second person for excessive discounts.
        let input = SaleInput {
            branch_id: branch,
            customer_id,
            lines: b.items.clone(),
            payment: b.payment.clone(),
            redeem_points: 0,
            due_date: None,
            deposit: None,
            notes: String::new(),
            approved_by: None,
            order_id: None,
            client_ref: None,
            exchange: None,
            owner_id: None,
            redemption_approved: false,
            split: Vec::new(),
            on_credit: false,
            sale_date: None,
        };
        let (_, excessive) = prepare_lines(&mut *tx, &ctx, &s, &input, false).await?;
        if excessive {
            return Err(rule("A discount exceeds the allowed maximum — supervisor approval required"));
        }
    }

    let product_ids: Vec<Uuid> = b.items.iter().map(|i| i.product_id).collect();
    let sale_id = record_sale(
        &mut *tx,
        ctx,
        &s,
        SaleInput {
            branch_id: branch,
            customer_id,
            lines: b.items,
            payment: b.payment,
            redeem_points: b.redeem_points,
            due_date: b.due_date,
            deposit: b.deposit,
            notes: b.notes,
            approved_by,
            order_id: None,
            client_ref: b.client_ref,
            exchange: None,
            owner_id,
            redemption_approved,
            split: b.payments,
            on_credit: b.on_credit,
            sale_date: b.sale_date,
        },
        false,
    )
    .await?;
    if let Some(at) = b.offline_at {
        // The sale, its stock movements and payments carry the moment of sale (business-date triggers follow).
        sqlx::query("UPDATE sales SET created_at = $3, synced_at = now() WHERE id = $1 AND tenant_id = $2")
            .bind(sale_id)
            .bind(ctx.tenant_id)
            .bind(at)
            .execute(&mut *tx)
            .await?;
        sqlx::query("UPDATE stock_movements SET created_at = $3, occurred_on = COALESCE(effective_date, ($3 AT TIME ZONE $4)::date) WHERE ref_type = 'sale' AND ref_id = $1 AND tenant_id = $2")
            .bind(sale_id)
            .bind(ctx.tenant_id)
            .bind(at)
            .bind(ctx.tz.name())
            .execute(&mut *tx)
            .await?;
        sqlx::query("UPDATE payments SET created_at = $3 WHERE sale_id = $1 AND tenant_id = $2")
            .bind(sale_id)
            .bind(ctx.tenant_id)
            .bind(at)
            .execute(&mut *tx)
            .await?;
        audit::record(
            &mut *tx,
            &ctx,
            Entry::new("sales", "offline_sync", "sale", sale_id)
                .branch(branch)
                .after(json!({ "sold_at": at, "synced_at": Utc::now() }))
                .comments("Recorded offline on the device and synced"),
        )
        .await?;
    }
    Ok((sale_id, branch, product_ids, s))
}

/// Post-commit side effects: live updates, stock alerts, WhatsApp receipt.
pub async fn after_sale(state: &AppState, ctx: &Ctx, s: &TenantSettings, sale_id: Uuid, branch: Uuid, product_ids: &[Uuid]) {
    state.emit(ctx.tenant_id, None, "stock", json!({ "branch_id": branch }));
    state.emit(ctx.tenant_id, None, "sale", json!({ "id": sale_id, "branch_id": branch }));
    super::stock::alert_levels(state, ctx.tenant_id, branch, product_ids).await;
    if s.notifications.whatsapp_receipts {
        if let Ok((Some(phone), text)) = receipt_text(state, sale_id).await {
            notify::whatsapp(state, ctx.tenant_id, phone, text);
        }
    }
}

// ───────────────────────────── History & receipts ─────────────────────────────

#[derive(Serialize, sqlx::FromRow)]
struct SaleRow {
    id: Uuid,
    receipt_no: String,
    created_at: DateTime<Utc>,
    /// Trading day the sale belongs to (differs from the calendar date after midnight on late hours).
    business_date: NaiveDate,
    /// Set when the sale was made offline and synced later.
    synced_at: Option<DateTime<Utc>>,
    branch_name: String,
    customer_id: Option<Uuid>,
    customer_name: Option<String>,
    customer_mobile: Option<String>,
    /// Sale Owner (credited); `recorded_by_name` is who entered it.
    user_name: Option<String>,
    owner_id: Option<Uuid>,
    recorded_by_name: Option<String>,
    status: String,
    total: Decimal,
    discount_total: Decimal,
    payment_method: String,
    /// Roadmap 107: paid · partially_paid · credit_outstanding · refunded · cancelled · …
    payment_status: String,
    points_earned: i64,
    item_count: i64,
    order_no: Option<String>,
    is_legacy: bool,
}

#[derive(Deserialize)]
struct ListQuery {
    q: Option<String>,
    branch_id: Option<Uuid>,
    user_id: Option<Uuid>,
    customer_id: Option<Uuid>,
    status: Option<String>,
    payment_method: Option<String>,
    #[serde(flatten)]
    period: Period,
    #[serde(flatten)]
    page: Page,
}

#[derive(sqlx::FromRow)]
struct SaleListRow {
    #[sqlx(flatten)]
    row: SaleRow,
    total_count: i64,
    sum_total: Decimal,
    sum_discount: Decimal,
}

async fn list(State(state): State<AppState>, ctx: Ctx, Query(q): Query<ListQuery>) -> AppResult<Json<Value>> {
    ctx.require("sales.view")?;
    let vis = ctx.visibility(&mut *state.db.acquire().await?, "sales", q.branch_id, q.user_id).await?;
    let branches = vis.branches.clone();
    let (from, to) = q.period.resolve(ctx.today(), "today");
    let rows: Vec<SaleListRow> = sqlx::query_as(&format!(
        "SELECT s.id, s.receipt_no, s.created_at, s.business_date, s.synced_at, b.name AS branch_name, s.customer_id,
                NULLIF(TRIM(c.first_name || ' ' || c.other_names), '') AS customer_name, c.mobile AS customer_mobile,
                ow.name AS user_name, s.owner_id, u.name AS recorded_by_name, s.status, s.total, s.discount_total, s.payment_method,
                {PAYMENT_STATUS} AS payment_status, s.points_earned,
                (SELECT COALESCE(SUM(quantity),0) FROM sale_items si WHERE si.sale_id = s.id)::bigint AS item_count,
                o.order_no, s.is_legacy,
                COUNT(*) OVER() AS total_count,
                COALESCE(SUM(s.total) FILTER (WHERE s.status <> 'cancelled') OVER(), 0) AS sum_total,
                COALESCE(SUM(s.discount_total) FILTER (WHERE s.status <> 'cancelled') OVER(), 0) AS sum_discount
         FROM sales s JOIN branches b ON b.id = s.branch_id
         LEFT JOIN customers c ON c.id = s.customer_id LEFT JOIN users u ON u.id = s.user_id LEFT JOIN users ow ON ow.id = s.owner_id
         LEFT JOIN orders o ON o.id = s.order_id LEFT JOIN LATERAL ({CREDIT_OF_SALE}) cs ON true
         WHERE s.tenant_id = $1 AND s.branch_id = ANY($2) AND s.business_date BETWEEN $3 AND $4
           AND ($5::uuid IS NULL OR s.owner_id = $5) AND ($6::uuid IS NULL OR s.customer_id = $6)
           AND ($7::text IS NULL OR s.status = $7) AND ($8::text IS NULL OR s.payment_method = $8)
           AND ($9::text IS NULL OR s.receipt_no ILIKE $9 OR c.first_name ILIKE $9 OR c.mobile ILIKE $9)
         ORDER BY s.created_at DESC LIMIT $10 OFFSET $11"
    ))
    .bind(ctx.tenant_id)
    .bind(&branches)
    .bind(from)
    .bind(to)
    // The data scope decides: own sales only, assigned branches, or every branch (roadmap 64).
    .bind(vis.owner)
    .bind(q.customer_id)
    .bind(&q.status)
    .bind(&q.payment_method)
    .bind(like(&q.q))
    .bind(q.page.limit())
    .bind(q.page.offset())
    .fetch_all(&state.db)
    .await?;
    let (total, sum_total, sum_discount) = rows.first().map(|r| (r.total_count, r.sum_total, r.sum_discount)).unwrap_or_default();
    // Branches the user may filter by in this scope (all branches for "all", even unassigned ones).
    let branch_options: Vec<(Uuid, String)> = sqlx::query_as("SELECT id, name FROM branches WHERE id = ANY($1) ORDER BY name")
        .bind(&vis.branches)
        .fetch_all(&state.db)
        .await?;
    Ok(Json(json!({
        "from": from, "to": to, "scope": vis.scope,
        "branches": branch_options.into_iter().map(|(id, name)| json!({ "id": id, "name": name })).collect::<Vec<_>>(),
        "items": rows.into_iter().map(|r| r.row).collect::<Vec<_>>(),
        "total": total,
        "summary": { "count": total, "total": sum_total, "discount": sum_discount },
    })))
}

/// Roadmap 107: a sale's payment status from the existing sale and credit statuses (no separate status model):
/// paid · partially_paid · credit_outstanding · refunded · cancelled · written_off · recalled.
/// Roadmap 196: a sale's credit records as one (a sale may now have a credit per unpaid unit) — join with
/// `LEFT JOIN LATERAL (CREDIT_OF_SALE) cs ON true`; `cs.id` is NULL when the sale has no credit.
pub(crate) const CREDIT_OF_SALE: &str = "SELECT MIN(x.id::text)::uuid AS id, SUM(x.original_amount) AS original_amount,
        SUM(x.amount_paid) AS amount_paid, SUM(x.adjustments) AS adjustments, MIN(x.due_date) AS due_date, COUNT(*) AS records,
        CASE WHEN bool_and(x.status = 'paid') THEN 'paid'
             WHEN bool_and(x.status IN ('paid', 'cancelled', 'recalled', 'written_off')) THEN MIN(x.status) FILTER (WHERE x.status <> 'paid')
             WHEN bool_or(x.status = 'partially_paid') THEN 'partially_paid'
             ELSE 'outstanding' END AS status
     FROM credit_sales x WHERE x.sale_id = s.id HAVING COUNT(*) > 0";

const PAYMENT_STATUS: &str = "CASE WHEN s.status = 'cancelled' THEN 'cancelled'
                WHEN s.status = 'returned' THEN 'refunded'
                WHEN cs.id IS NULL OR cs.status = 'paid' THEN 'paid'
                WHEN cs.status IN ('cancelled', 'recalled', 'written_off') THEN cs.status
                WHEN cs.amount_paid > 0 THEN 'partially_paid'
                ELSE 'credit_outstanding' END";

pub async fn sale_detail(state: &AppState, ctx: &Ctx, id: Uuid) -> AppResult<Value> {
    let sale: Value = sqlx::query_scalar(&format!(
        "SELECT jsonb_build_object(
            'id', s.id, 'receipt_no', s.receipt_no, 'created_at', s.created_at, 'status', s.status, 'payment_status', {PAYMENT_STATUS},
            'branch_id', s.branch_id, 'branch_name', b.name, 'branch_location', b.location, 'branch_phone', b.phone,
            'user_name', ow.name, 'owner_id', s.owner_id, 'recorded_by_name', u.name, 'business_date', s.business_date,
            'backdated', s.effective_date IS NOT NULL, 'revision', s.revision,
            'gross_total', s.gross_total, 'discount_total', s.discount_total, 'total', s.total,
            'redeemed_points', s.redeemed_points, 'redeemed_value', s.redeemed_value, 'amount_paid', s.amount_paid,
            'payment_method', s.payment_method, 'points_earned', s.points_earned, 'notes', s.notes, 'is_legacy', s.is_legacy,
            'approved_by_name', au.name, 'cancel_reason', s.cancel_reason, 'cancelled_at', s.cancelled_at,
            'order_id', s.order_id, 'order_no', o.order_no,
            'customer', CASE WHEN c.id IS NULL THEN NULL ELSE jsonb_build_object(
                'id', c.id, 'name', TRIM(c.first_name || ' ' || c.other_names), 'nickname', c.nickname, 'mobile', c.mobile,
                'points_available', c.points_available) END)
         FROM sales s JOIN branches b ON b.id = s.branch_id
         LEFT JOIN users u ON u.id = s.user_id LEFT JOIN users au ON au.id = s.approved_by LEFT JOIN users ow ON ow.id = s.owner_id
         LEFT JOIN customers c ON c.id = s.customer_id LEFT JOIN orders o ON o.id = s.order_id
         LEFT JOIN LATERAL ({CREDIT_OF_SALE}) cs ON true
         WHERE s.id = $1 AND s.tenant_id = $2"
    ))
    .bind(id)
    .bind(ctx.tenant_id)
    .fetch_optional(&state.db)
    .await?
    .ok_or(AppError::NotFound("Sale"))?;

    let show_cost = ctx.can("sales.view_financials");
    let items: Vec<Value> = sqlx::query_scalar(
        "SELECT jsonb_build_object('id', si.id, 'product_id', si.product_id, 'product_name', p.name, 'product_code', p.code,
                'barcode', CASE WHEN si.stock_item_id IS NOT NULL THEN mask_item(si.barcode) ELSE si.barcode END, 'tracked', si.stock_item_id IS NOT NULL, 'quantity', si.quantity, 'returned_qty', si.returned_qty, 'marked_price', si.marked_price,
                'unit_price', si.unit_price, 'discount', (si.marked_price - si.unit_price) * si.quantity,
                'line_total', si.line_total, 'points', si.points, 'unit_cost', CASE WHEN $2 THEN si.unit_cost END, 'sale_date', si.sale_date)
         FROM sale_items si JOIN products p ON p.id = si.product_id WHERE si.sale_id = $1 ORDER BY p.name",
    )
    .bind(id)
    .bind(show_cost)
    .fetch_all(&state.db)
    .await?;
    let payments: Vec<Value> = sqlx::query_scalar(
        "SELECT jsonb_build_object('id', p.id, 'method', p.method, 'amount', p.amount, 'reference', p.reference,
                'created_at', p.created_at, 'user_name', u.name)
         FROM payments p LEFT JOIN users u ON u.id = p.user_id WHERE p.sale_id = $1 ORDER BY p.created_at",
    )
    .bind(id)
    .fetch_all(&state.db)
    .await?;
    let returns: Vec<Value> = sqlx::query_scalar(
        "SELECT jsonb_build_object('id', r.id, 'return_no', r.return_no, 'kind', r.kind, 'reason', r.reason,
                'refund_amount', r.refund_amount, 'refund_method', r.refund_method, 'restock', r.restock,
                'points_reversed', r.points_reversed, 'created_at', r.created_at, 'user_name', u.name)
         FROM sale_returns r LEFT JOIN users u ON u.id = r.user_id WHERE r.sale_id = $1 ORDER BY r.created_at",
    )
    .bind(id)
    .fetch_all(&state.db)
    .await?;
    // Roadmap 196: every credit record of the sale (one per unpaid unit, or one for the whole sale) and their total.
    let credits: Vec<Value> = sqlx::query_scalar(
        "SELECT jsonb_build_object('id', cs.id, 'original_amount', cs.original_amount, 'amount_paid', cs.amount_paid,
                'adjustments', cs.adjustments, 'balance', cs.original_amount - cs.amount_paid - cs.adjustments,
                'due_date', cs.due_date, 'status', cs.status, 'paid_at_sale', cs.paid_at_sale, 'unit_no', cs.unit_no,
                'sale_item_id', cs.sale_item_id, 'product_name', COALESCE(si.product_name, p.name),
                'barcode', CASE WHEN si.stock_item_id IS NOT NULL THEN mask_item(si.barcode) ELSE si.barcode END)
         FROM credit_sales cs LEFT JOIN sale_items si ON si.id = cs.sale_item_id LEFT JOIN products p ON p.id = si.product_id
         WHERE cs.sale_id = $1 ORDER BY cs.item_price NULLS FIRST, cs.unit_no",
    )
    .bind(id)
    .fetch_all(&state.db)
    .await?;
    let credit: Option<Value> = match credits.len() {
        0 => None,
        1 => Some(credits[0].clone()),
        _ => {
            // Amounts come back from jsonb as numbers (or strings): read either way.
            let sum = |k: &str| credits.iter().map(|c| c[k].to_string().trim_matches('"').parse::<Decimal>().unwrap_or_default()).sum::<Decimal>();
            let open = credits.iter().any(|c| matches!(c["status"].as_str(), Some("outstanding" | "partially_paid")));
            Some(json!({
                "id": credits[0]["id"], "original_amount": sum("original_amount"), "amount_paid": sum("amount_paid"),
                "adjustments": sum("adjustments"), "balance": sum("balance"),
                "due_date": credits.iter().filter_map(|c| c["due_date"].as_str()).min(), "status": if open { "outstanding" } else { "paid" },
                "records": credits.len(),
            }))
        }
    };
    let business: Value = sqlx::query_scalar(&format!(
        "SELECT jsonb_build_object('name', name, 'phone', phone, 'address', address, 'currency', currency,
                'logo_url', CASE WHEN {} THEN '/api/public/' || slug || '/logo?v=' || COALESCE(logo_etag, '') END,
                'receipt_footer', COALESCE(settings->'sales'->>'receipt_footer', ''))
         FROM tenants WHERE id = $1",
        crate::settings::logo_kept_sql("tenants", "documents")
    ))
    .bind(ctx.tenant_id)
    .fetch_one(&state.db)
    .await?;
    let pending: Option<(Uuid, String)> = sqlx::query_as(
        "SELECT id, action FROM approvals WHERE entity_type = 'sale' AND entity_id = $1 AND status = 'pending' AND action <> 'sale.owner_change' LIMIT 1",
    )
    .bind(id)
    .fetch_optional(&state.db)
    .await?;
    let owner_changes: Vec<Value> = sqlx::query_scalar(
        "SELECT jsonb_build_object('id', c.id, 'from_owner', fu.name, 'to_owner', tu.name, 'reason', c.reason, 'status', c.status,
                'requested_by', ru.name, 'decided_by', du.name, 'decided_at', c.decided_at, 'created_at', c.created_at, 'approval_id', c.approval_id)
         FROM sale_owner_changes c LEFT JOIN users fu ON fu.id = c.from_owner LEFT JOIN users tu ON tu.id = c.to_owner
         LEFT JOIN users ru ON ru.id = c.requested_by LEFT JOIN users du ON du.id = c.decided_by
         WHERE c.sale_id = $1 AND c.tenant_id = $2 ORDER BY c.created_at DESC",
    )
    .bind(id)
    .bind(ctx.tenant_id)
    .fetch_all(&state.db)
    .await?;
    Ok(json!({
        "sale": sale, "items": items, "payments": payments, "returns": returns, "credit": credit, "credits": credits,
        "business": business, "pending_approval_id": pending.as_ref().map(|p| p.0), "pending_action": pending.map(|p| p.1), "owner_changes": owner_changes,
    }))
}

/// A sale is visible within the user's sales scope (roadmap 64): every branch, their assigned branches, or only sales
/// credited to them. Whoever recorded a sale can always open it again (e.g. to reprint the receipt).
pub(crate) async fn ensure_visible(state: &AppState, ctx: &Ctx, id: Uuid) -> AppResult<()> {
    ensure_sale_visible(state, ctx, id).await
}

async fn ensure_sale_visible(state: &AppState, ctx: &Ctx, id: Uuid) -> AppResult<()> {
    let row: Option<(Uuid, Option<Uuid>, Option<Uuid>)> = sqlx::query_as("SELECT branch_id, owner_id, user_id FROM sales WHERE id = $1 AND tenant_id = $2")
        .bind(id)
        .bind(ctx.tenant_id)
        .fetch_optional(&state.db)
        .await?;
    let (branch, owner, recorder) = row.ok_or(AppError::NotFound("Sale"))?;
    let mine = owner == Some(ctx.user_id) || recorder == Some(ctx.user_id);
    let ok = match ctx.scope("sales") {
        crate::auth::DataScope::All => true,
        crate::auth::DataScope::Branches => mine || ctx.has_branch(branch),
        crate::auth::DataScope::Own => mine,
    };
    if !ok {
        return Err(AppError::Forbidden("This sale is outside the sales you can see".into()));
    }
    Ok(())
}

async fn detail(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>) -> AppResult<Json<Value>> {
    ctx.require_any(&["sales.view", "sales.create"])?;
    ensure_sale_visible(&state, &ctx, id).await?;
    Ok(Json(sale_detail(&state, &ctx, id).await?))
}

/// Short WhatsApp message with the receipt's secure link (the receipt itself is the formatted document, not a long
/// text): returns (customer phone, text). Uses the latest receipt of the sale (the updated one after a return).
async fn receipt_text(state: &AppState, sale_id: Uuid) -> AppResult<(Option<String>, String)> {
    let mut conn = state.db.acquire().await?;
    let tenant: Uuid = sqlx::query_scalar("SELECT tenant_id FROM sales WHERE id = $1").bind(sale_id).fetch_one(&mut *conn).await?;
    crate::receipts::issue_original(&mut conn, tenant, sale_id, None).await?;
    let (business, number, token, phone, name): (String, String, Uuid, Option<String>, Option<String>) = sqlx::query_as(
        "SELECT t.name, r.number, r.share_token, c.mobile, c.first_name
         FROM receipts r JOIN sales s ON s.id = r.sale_id JOIN tenants t ON t.id = s.tenant_id LEFT JOIN customers c ON c.id = s.customer_id
         WHERE r.sale_id = $1 ORDER BY r.created_at DESC LIMIT 1",
    )
    .bind(sale_id)
    .fetch_one(&mut *conn)
    .await?;
    let hello = name.as_deref().map_or("Hello!".to_string(), |n| format!("Hello {n}!"));
    let text = format!(
        "{hello} Thank you for shopping with {business}. Here is your receipt {number}: {}/r/{token}\nWe appreciate your business!",
        state.cfg.public_url
    );
    Ok((phone, text))
}

async fn share(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>) -> AppResult<Json<Value>> {
    ctx.require("sales.print")?;
    ensure_sale_visible(&state, &ctx, id).await?;
    sale_detail(&state, &ctx, id).await?; // access check
    let (phone, text) = receipt_text(&state, id).await?;
    let mut sent = false;
    if let Some(p) = &phone {
        if crate::integrations::whatsapp::is_configured(&state) {
            sent = crate::integrations::whatsapp::send_notification(&state, Some(ctx.tenant_id), p, &text).await.unwrap_or(false);
        }
    }
    Ok(Json(json!({
        "sent": sent,
        "text": text,
        "link": phone.map(|p| crate::integrations::whatsapp::deep_link(&p, &text)),
    })))
}

// ───────────────────────────── Returns & cancellations ─────────────────────────────

#[derive(Deserialize, Serialize, Clone)]
pub struct ReturnLine {
    pub sale_item_id: Uuid,
    pub quantity: i32,
    /// Units scanned back in (recalls of tracked items): must be the exact units sold on this line.
    #[serde(default)]
    pub barcodes: Vec<String>,
}

#[derive(Deserialize, Serialize, Clone)]
pub struct ReturnBody {
    pub items: Vec<ReturnLine>,
    pub reason: String,
    #[serde(default)]
    pub refund_method: String,
    #[serde(default = "yes")]
    pub restock: bool,
    /// Credit recalls: what happens to payments beyond the revised amount owed — "refund" now or "credit" (follow-up).
    #[serde(default)]
    pub settle: String,
    /// Roadmap 196: the credit record a recall is made from (its unit closes first).
    #[serde(default)]
    pub credit_id: Option<Uuid>,
}

fn yes() -> bool {
    true
}

#[derive(Deserialize, Serialize, Clone)]
pub struct CancelBody {
    pub reason: String,
    #[serde(default)]
    pub refund_method: String,
}

#[derive(sqlx::FromRow)]
pub(crate) struct SaleHead {
    pub(crate) branch_id: Uuid,
    pub(crate) receipt_no: String,
    pub(crate) status: String,
    pub(crate) customer_id: Option<Uuid>,
    pub(crate) total: Decimal,
    pub(crate) redeemed_value: Decimal,
    pub(crate) payment_method: String,
    pub(crate) order_id: Option<Uuid>,
    pub(crate) owner_id: Option<Uuid>,
}

pub(crate) async fn sale_head(conn: &mut PgConnection, ctx: &Ctx, id: Uuid) -> AppResult<SaleHead> {
    let head: SaleHead = sqlx::query_as(
        "SELECT branch_id, receipt_no, status, customer_id, total, redeemed_value, payment_method, order_id, owner_id
         FROM sales WHERE id = $1 AND tenant_id = $2 FOR UPDATE",
    )
    .bind(id)
    .bind(ctx.tenant_id)
    .fetch_optional(&mut *conn)
    .await?
    .ok_or(AppError::NotFound("Sale"))?;
    ctx.ensure_branch(head.branch_id)?;
    Ok(head)
}

async fn return_items(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Json(b): Json<ReturnBody>) -> AppResult<Json<Outcome<Value>>> {
    ctx.require("sales.return")?;
    crate::geo::require_on_site(&mut *state.db.acquire().await?, &ctx, "returns").await?;
    if b.reason.trim().is_empty() {
        return Err(bad("A reason is required"));
    }
    if b.items.is_empty() {
        return Err(bad("Choose the items being returned"));
    }
    let mut tx = state.db.begin().await?;
    let head = sale_head(&mut tx, &ctx, id).await?;
    if matches!(head.status.as_str(), "cancelled" | "returned") {
        return Err(rule("This sale has already been fully reversed"));
    }
    let amount = return_amount(&mut tx, &head, id, &b.items).await?;
    if workflow::needs_approval(&mut tx, &ctx, "sale.return", workflow::Gate::branch(head.branch_id).amount(amount)).await? {
        let approval = workflow::submit(
            &mut tx,
            &ctx,
            workflow::Request {
                action: "sale.return",
                entity_type: "sale",
                entity_id: id,
                branch_id: Some(head.branch_id),
                summary: format!("Return on {} — {}", head.receipt_no, b.reason.trim()),
                amount: Some(amount),
                payload: serde_json::to_value(&b).unwrap_or_default(),
            },
        )
        .await?;
        tx.commit().await?;
        super::approvals::notify_approvers(&state, &ctx, approval).await;
        return Ok(Json(Outcome::pending(approval)));
    }
    let r = execute_return(&mut tx, &ctx, id, &b, "return", None).await?;
    tx.commit().await?;
    state.emit(ctx.tenant_id, None, "stock", json!({ "branch_id": head.branch_id }));
    Ok(Json(Outcome::done(r)))
}

/// Refund value of returned lines, net of any points redemption on the sale.
pub(crate) async fn return_amount(conn: &mut PgConnection, head: &SaleHead, sale_id: Uuid, lines: &[ReturnLine]) -> AppResult<Decimal> {
    let mut gross = Decimal::ZERO;
    for l in lines {
        let (qty, returned, unit_price): (i32, i32, Decimal) =
            sqlx::query_as("SELECT quantity, returned_qty, unit_price FROM sale_items WHERE id = $1 AND sale_id = $2")
                .bind(l.sale_item_id)
                .bind(sale_id)
                .fetch_optional(&mut *conn)
                .await?
                .ok_or(AppError::NotFound("Sale item"))?;
        if l.quantity <= 0 || l.quantity > qty - returned {
            return Err(rule(format!("You can return at most {} of that item", qty - returned)));
        }
        gross += unit_price * Decimal::from(l.quantity);
    }
    let net = head.total + head.redeemed_value;
    Ok(if net > Decimal::ZERO { round2(gross * head.total / net) } else { Decimal::ZERO })
}

pub(crate) async fn execute_return(conn: &mut PgConnection, ctx: &Ctx, sale_id: Uuid, b: &ReturnBody, kind: &str, approval_id: Option<Uuid>) -> AppResult<Value> {
    let head = sale_head(conn, ctx, sale_id).await?;
    if matches!(head.status.as_str(), "cancelled" | "returned") {
        return Err(rule("This sale has already been fully reversed"));
    }
    let s = settings::load(conn, ctx.tenant_id).await?;
    let refund = return_amount(conn, &head, sale_id, &b.items).await?;
    let return_no = next_doc_no(conn, ctx.tenant_id, "RTN", ctx.tz).await?;
    let return_id: Uuid = sqlx::query_scalar(
        "INSERT INTO sale_returns (tenant_id, sale_id, return_no, kind, reason, refund_amount, refund_method, restock, user_id, approved_by)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) RETURNING id",
    )
    .bind(ctx.tenant_id)
    .bind(sale_id)
    .bind(&return_no)
    .bind(kind)
    .bind(b.reason.trim())
    .bind(refund)
    .bind(&b.refund_method)
    .bind(b.restock)
    .bind(ctx.user_id)
    .bind(approval_id.map(|_| ctx.user_id))
    .fetch_one(&mut *conn)
    .await?;

    let mut points_to_reverse = 0;
    for l in &b.items {
        let (product_id, item_id, qty, unit_price, unit_cost, points): (Uuid, Option<Uuid>, i32, Decimal, Option<Decimal>, i64) = sqlx::query_as(
            "UPDATE sale_items SET returned_qty = returned_qty + $3 WHERE id = $1 AND sale_id = $2 AND tenant_id = $4 RETURNING product_id, stock_item_id, quantity, unit_price, unit_cost, points",
        )
        .bind(l.sale_item_id)
        .bind(sale_id)
        .bind(l.quantity)
        .bind(ctx.tenant_id)
        .fetch_one(&mut *conn)
        .await?;
        points_to_reverse += points * i64::from(l.quantity) / i64::from(qty.max(1));
        sqlx::query("INSERT INTO sale_return_items (return_id, sale_item_id, quantity, amount) VALUES ($1,$2,$3,$4)")
            .bind(return_id)
            .bind(l.sale_item_id)
            .bind(l.quantity)
            .bind(round2(unit_price * Decimal::from(l.quantity)))
            .execute(&mut *conn)
            .await?;
        if b.restock {
            if let Some(si) = item_id {
                sqlx::query("UPDATE stock_items SET status='in_stock', branch_id=$2, updated_at=now() WHERE id=$1 AND tenant_id = $3")
                    .bind(si)
                    .bind(head.branch_id)
                    .bind(ctx.tenant_id)
                    .execute(&mut *conn)
                    .await?;
            }
            let mk = if kind == "cancellation" { "sale_reversal" } else { "customer_return" };
            let note = if kind == "recall" { format!("Credit sale recall {return_no} — {}", head.receipt_no) } else { return_no.clone() };
            // Roadmap 206: units come back under the barcodes they were sold under (this line's first).
            let parts = if item_id.is_some() { vec![(None, l.quantity)] } else { inventory::take_back(conn, ctx.tenant_id, "sale", sale_id, Some(l.sale_item_id), product_id, l.quantity).await? };
            for (code, n) in &parts {
                let m = Movement::new(head.branch_id, product_id, mk, *n)
                    .item(item_id)
                    .cost(unit_cost)
                    .price(Some(unit_price))
                    .reference("sale_return", return_id)
                    .notes(&note)
                    .barcode(code.as_deref());
                inventory::apply(conn, ctx.tenant_id, Some(ctx.user_id), true, Check::None, m).await?;
            }
        }
    }

    // Money: reduce credit first, refund the rest.
    let mut refunded = refund;
    let mut balances: Option<(Uuid, Decimal, Decimal)> = None;
    // Roadmap 196: a sale whose unpaid units each have a credit record — the units coming back close their credits
    // (the recalled credit first, then those owing most); only money actually paid for them is refunded.
    let item_credits: bool = sqlx::query_scalar("SELECT EXISTS (SELECT 1 FROM credit_sales WHERE sale_id = $1 AND sale_item_id IS NOT NULL)")
        .bind(sale_id)
        .fetch_one(&mut *conn)
        .await?;
    if item_credits {
        let (mut before, mut reduced, mut first) = (Decimal::ZERO, Decimal::ZERO, None);
        for l in &b.items {
            let open: Vec<(Uuid, Decimal)> = sqlx::query_as(
                "SELECT id, original_amount - amount_paid - adjustments FROM credit_sales
                 WHERE sale_item_id = $1 AND tenant_id = $2 AND status IN ('outstanding', 'partially_paid')
                 ORDER BY (id = $3) DESC, original_amount - amount_paid - adjustments DESC, unit_no DESC LIMIT $4 FOR UPDATE",
            )
            .bind(l.sale_item_id)
            .bind(ctx.tenant_id)
            .bind(b.credit_id.unwrap_or_default())
            .bind(i64::from(l.quantity.max(0)))
            .fetch_all(&mut *conn)
            .await?;
            for (cid, bal) in open {
                let reduce = bal.max(Decimal::ZERO);
                sqlx::query(
                    "UPDATE credit_sales SET adjustments = adjustments + $2,
                         status = CASE $3 WHEN 'cancellation' THEN 'cancelled' WHEN 'recall' THEN 'recalled' ELSE 'paid' END,
                         recall_state = CASE WHEN $3 = 'recall' THEN 'recalled' ELSE recall_state END
                     WHERE id = $1 AND tenant_id = $4",
                )
                .bind(cid)
                .bind(reduce)
                .bind(kind)
                .bind(ctx.tenant_id)
                .execute(&mut *conn)
                .await?;
                if kind == "recall" {
                    audit::record(
                        conn,
                        ctx,
                        Entry::new("credit", "recall", "credit_sale", cid)
                            .branch(head.branch_id)
                            .after(json!({ "sale": head.receipt_no, "balance_before": bal, "balance_after": bal - reduce }))
                            .approval(approval_id)
                            .comments(b.reason.trim()),
                    )
                    .await?;
                }
                before += bal;
                reduced += reduce;
                first.get_or_insert(cid);
            }
        }
        refunded = refund - reduced.min(refund);
        balances = first.map(|f| (f, before, before - reduced));
    } else if head.payment_method == "credit" {
        let (cs_id, balance): (Uuid, Decimal) = sqlx::query_as(
            "SELECT id, original_amount - amount_paid - adjustments FROM credit_sales WHERE sale_id = $1 FOR UPDATE",
        )
        .bind(sale_id)
        .fetch_one(&mut *conn)
        .await?;
        let reduce = refund.min(balance.max(Decimal::ZERO));
        sqlx::query(
            "UPDATE credit_sales SET adjustments = adjustments + $2,
                 status = CASE WHEN original_amount - amount_paid - adjustments - $2 <= 0
                               THEN (CASE WHEN $3 THEN 'cancelled' ELSE 'paid' END) ELSE status END
             WHERE id = $1 AND tenant_id = $4",
        )
        .bind(cs_id)
        .bind(reduce)
        .bind(kind == "cancellation")
        .bind(ctx.tenant_id)
        .execute(&mut *conn)
        .await?;
        refunded = refund - reduce;
        balances = Some((cs_id, balance, balance - reduce));
    }
    // A recall may leave the customer owed money (they had paid more than the revised amount): refund it now, or
    // record it as customer credit for follow-up — never silently dropped.
    let customer_credit = if kind == "recall" && b.settle == "credit" { refunded } else { Decimal::ZERO };
    // Roadmap 179: money actually paid for the returned goods kept as a return credit — to settle a credit sale or a
    // replacement — instead of being paid out now. Unpaid value never becomes credit (it only reduced what was owed).
    let to_credit = if customer_credit > Decimal::ZERO { customer_credit } else if b.refund_method == "return_credit" { refunded } else { Decimal::ZERO };
    if refunded > Decimal::ZERO && to_credit == Decimal::ZERO {
        // No method chosen: the refund goes back the way the sale was paid (cash for credit sales) — recorded as such.
        let method = if !b.refund_method.is_empty() {
            b.refund_method.clone()
        } else if head.payment_method == "split" {
            // Roadmap 107: back the way most of it was paid.
            sqlx::query_scalar::<_, String>(
                "SELECT method FROM payments WHERE sale_id = $1 AND amount > 0 AND method NOT IN ('exchange', 'customer_credit')
                 GROUP BY method ORDER BY SUM(amount) DESC LIMIT 1",
            )
            .bind(sale_id)
            .fetch_optional(&mut *conn)
            .await?
            .unwrap_or_else(|| "cash".into())
        } else {
            head.payment_method.replace("credit", "cash")
        };
        sqlx::query("UPDATE sale_returns SET refund_method = $2 WHERE id = $1").bind(return_id).bind(&method).execute(&mut *conn).await?;
        sqlx::query(
            "INSERT INTO payments (tenant_id, branch_id, sale_id, method, amount, reference, user_id) VALUES ($1,$2,$3,$4,$5,$6,$7)",
        )
        .bind(ctx.tenant_id)
        .bind(head.branch_id)
        .bind(sale_id)
        .bind(&method)
        .bind(-refunded)
        .bind(&return_no)
        .bind(ctx.user_id)
        .execute(&mut *conn)
        .await?;
    }

    let reversed = loyalty::reverse_sale(conn, ctx.tenant_id, sale_id, points_to_reverse, Some(ctx.user_id), &return_no).await?;
    // Points already spent cannot be taken back: the shortfall is recorded (an outstanding liability), never dropped.
    let unrecovered = (points_to_reverse - reversed).max(0);
    sqlx::query(
        "UPDATE sale_returns SET points_reversed = $2, balance_before = $3, balance_after = $4, customer_credit = $5,
             refund_method = CASE WHEN $5 > 0 THEN 'customer_credit' ELSE refund_method END, points_unrecovered = $7
         WHERE id = $1 AND tenant_id = $6",
    )
    .bind(return_id)
    .bind(reversed)
    .bind(balances.map(|b| b.1))
    .bind(balances.map(|b| b.2))
    .bind(customer_credit)
    .bind(ctx.tenant_id)
    .bind(unrecovered)
    .execute(&mut *conn)
    .await?;
    let mut return_credit_id = None;
    if to_credit > Decimal::ZERO {
        if b.refund_method == "return_credit" {
            sqlx::query("UPDATE sale_returns SET refund_method = 'return_credit' WHERE id = $1").bind(return_id).execute(&mut *conn).await?;
        }
        return_credit_id = Some(
            sqlx::query_scalar::<_, Uuid>(
                "INSERT INTO return_credits (tenant_id, branch_id, customer_id, source_sale_id, return_id, amount, created_by)
                 VALUES ($1,$2,$3,$4,$5,$6,$7) RETURNING id",
            )
            .bind(ctx.tenant_id)
            .bind(head.branch_id)
            .bind(head.customer_id)
            .bind(sale_id)
            .bind(return_id)
            .bind(to_credit)
            .bind(ctx.user_id)
            .fetch_one(&mut *conn)
            .await?,
        );
    }
    if let Some(customer) = head.customer_id {
        let fully = kind == "cancellation";
        loyalty::record_purchase(conn, &s, customer, -refund, if fully { -1 } else { 0 }).await?;
    }

    let remaining: i64 = sqlx::query_scalar("SELECT COALESCE(SUM(quantity - returned_qty),0)::bigint FROM sale_items WHERE sale_id = $1")
        .bind(sale_id)
        .fetch_one(&mut *conn)
        .await?;
    let status = match (kind, remaining) {
        ("cancellation", _) => "cancelled",
        (_, 0) => "returned",
        _ => "partially_returned",
    };
    if let (Some((cs_id, _, after)), "recall", false) = (balances, kind, item_credits) {
        // Fully recalled with nothing left owed → the credit sale is closed as Recalled; otherwise collection goes on.
        sqlx::query(
            "UPDATE credit_sales SET recall_state = $2,
                 status = CASE WHEN $2 = 'recalled' AND $3 <= 0 THEN 'recalled' ELSE status END
             WHERE id = $1 AND tenant_id = $4",
        )
        .bind(cs_id)
        .bind(if remaining == 0 { "recalled" } else { "partially_recalled" })
        .bind(after)
        .bind(ctx.tenant_id)
        .execute(&mut *conn)
        .await?;
        audit::record(
            conn,
            ctx,
            Entry::new("credit", "recall", "credit_sale", cs_id)
                .branch(head.branch_id)
                .after(json!({
                    "return_no": return_no, "sale": head.receipt_no, "items": b.items, "branch_id": head.branch_id,
                    "stock_restored": b.restock, "balance_before": balances.map(|x| x.1), "balance_after": after,
                    "customer_credit": customer_credit, "refunded": if customer_credit > Decimal::ZERO { Decimal::ZERO } else { refunded },
                }))
                .approval(approval_id)
                .comments(b.reason.trim()),
        )
        .await?;
    }
    sqlx::query(
        "UPDATE sales SET status = $2,
             cancelled_at = CASE WHEN $2 = 'cancelled' THEN now() ELSE cancelled_at END,
             cancelled_by = CASE WHEN $2 = 'cancelled' THEN $3 ELSE cancelled_by END,
             cancel_reason = CASE WHEN $2 = 'cancelled' THEN $4 ELSE cancel_reason END
         WHERE id = $1 AND tenant_id = $5",
    )
    .bind(sale_id)
    .bind(status)
    .bind(ctx.user_id)
    .bind(b.reason.trim())
    .bind(ctx.tenant_id)
    .execute(&mut *conn)
    .await?;
    if let (Some(order), "cancelled") = (head.order_id, status) {
        sqlx::query("UPDATE orders SET status = 'returned', updated_at = now() WHERE id = $1 AND tenant_id = $2").bind(order).bind(ctx.tenant_id).execute(&mut *conn).await?;
        sqlx::query("INSERT INTO order_events (order_id, status, user_id, notes) VALUES ($1, 'returned', $2, $3)")
            .bind(order)
            .bind(ctx.user_id)
            .bind(format!("Sale {} cancelled", head.receipt_no))
            .execute(&mut *conn)
            .await?;
    }

    audit::record(
        conn,
        ctx,
        Entry::new("sales", kind, "sale", sale_id)
            .branch(head.branch_id)
            .after(json!({ "return_no": return_no, "refund": refund, "restock": b.restock, "points_reversed": reversed,
                           "points_unrecovered": unrecovered, "status": status }))
            .approval(approval_id)
            .comments(b.reason.trim()),
    )
    .await?;
    // Adjustment receipt (an exchange issues its own once the replacement sale exists).
    if b.refund_method != "exchange" {
        crate::receipts::issue_adjustment(conn, ctx.tenant_id, sale_id, return_id, Some(ctx.user_id)).await?;
    }
    Ok(json!({ "return_id": return_id, "return_no": return_no, "refund_amount": refund, "refunded": refunded,
               "points_reversed": reversed, "status": status, "return_credit_id": return_credit_id, "return_credit": to_credit }))
}

async fn all_lines(conn: &mut PgConnection, sale_id: Uuid) -> AppResult<Vec<ReturnLine>> {
    let rows: Vec<(Uuid, i32)> = sqlx::query_as("SELECT id, quantity - returned_qty FROM sale_items WHERE sale_id = $1 AND quantity > returned_qty")
        .bind(sale_id)
        .fetch_all(&mut *conn)
        .await?;
    Ok(rows.into_iter().map(|(sale_item_id, quantity)| ReturnLine { sale_item_id, quantity, barcodes: vec![] }).collect())
}

async fn cancel(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Json(b): Json<CancelBody>) -> AppResult<Json<Outcome<Value>>> {
    ctx.require("sales.cancel")?;
    crate::geo::require_on_site(&mut *state.db.acquire().await?, &ctx, "returns").await?;
    if b.reason.trim().is_empty() {
        return Err(bad("A reason is required"));
    }
    let mut tx = state.db.begin().await?;
    let head = sale_head(&mut tx, &ctx, id).await?;
    if head.status != "completed" {
        return Err(rule("Only sales without returns can be cancelled — use a return instead"));
    }
    // Roadmap 121: a sale in a closed period stays as it is (a return dated today is still possible).
    let day: NaiveDate = sqlx::query_scalar("SELECT business_date FROM sales WHERE id = $1").bind(id).fetch_one(&mut *tx).await?;
    crate::settings::load(&mut tx, ctx.tenant_id).await?.books.check(day, "a cancellation of this sale")?;
    if workflow::needs_approval(&mut tx, &ctx, "sale.cancel", workflow::Gate::branch(head.branch_id).amount(head.total)).await? {
        let approval = workflow::submit(
            &mut tx,
            &ctx,
            workflow::Request {
                action: "sale.cancel",
                entity_type: "sale",
                entity_id: id,
                branch_id: Some(head.branch_id),
                summary: format!("Cancel sale {} — {}", head.receipt_no, b.reason.trim()),
                amount: Some(head.total),
                payload: serde_json::to_value(&b).unwrap_or_default(),
            },
        )
        .await?;
        tx.commit().await?;
        super::approvals::notify_approvers(&state, &ctx, approval).await;
        return Ok(Json(Outcome::pending(approval)));
    }
    let lines = all_lines(&mut tx, id).await?;
    let body = ReturnBody { credit_id: None, items: lines, reason: b.reason.clone(), refund_method: b.refund_method.clone(), restock: true, settle: String::new() };
    let r = execute_return(&mut tx, &ctx, id, &body, "cancellation", None).await?;
    tx.commit().await?;
    state.emit(ctx.tenant_id, None, "stock", json!({ "branch_id": head.branch_id }));
    Ok(Json(Outcome::done(r)))
}

/// Credit Sales → Recall: goods on a credit sale come back to the branch they were sold from. Tracked units must be
/// scanned again and be the exact units sold on this sale. Same engine as returns (stock, ledger, loyalty, balance),
/// recorded as a recall; maker-checker through the "credit.recall" workflow.
async fn recall_credit(State(state): State<AppState>, ctx: Ctx, Path(credit_id): Path<Uuid>, Json(mut b): Json<ReturnBody>) -> AppResult<Json<Outcome<Value>>> {
    ctx.require("credit.recall")?;
    crate::geo::require_on_site(&mut *state.db.acquire().await?, &ctx, "returns").await?;
    if b.reason.trim().chars().count() < 3 {
        return Err(bad("A recall reason is required"));
    }
    if b.items.is_empty() {
        return Err(bad("Choose the items being recalled"));
    }
    b.restock = true; // a recall always brings the goods back into stock
    let mut tx = state.db.begin().await?;
    let (sale_id, cs_status): (Uuid, String) = sqlx::query_as("SELECT sale_id, status FROM credit_sales WHERE id = $1 AND tenant_id = $2 FOR UPDATE")
        .bind(credit_id)
        .bind(ctx.tenant_id)
        .fetch_optional(&mut *tx)
        .await?
        .ok_or(AppError::NotFound("Credit sale"))?;
    if matches!(cs_status.as_str(), "written_off" | "cancelled" | "recalled") {
        return Err(refused("Cannot recall", format!("This credit sale is {}.", cs_status.replace('_', " "))));
    }
    let head = sale_head(&mut tx, &ctx, sale_id).await?;
    // Roadmap 196: a credit record of one unit recalls that unit only.
    let unit_of: Option<Uuid> = sqlx::query_scalar("SELECT sale_item_id FROM credit_sales WHERE id = $1").bind(credit_id).fetch_one(&mut *tx).await?;
    if let Some(si) = unit_of {
        if b.items.iter().any(|l| l.sale_item_id != si) || b.items.iter().map(|l| l.quantity).sum::<i32>() != 1 {
            return Err(refused("One item", "This credit is for one item of the sale — recall that item only."));
        }
        b.credit_id = Some(credit_id);
    }
    let mut seen: Vec<String> = vec![];
    for l in &b.items {
        let (stock_item_id, sold_code, qty, returned, name): (Option<Uuid>, Option<String>, i32, i32, String) = sqlx::query_as(
            "SELECT si.stock_item_id, si.barcode, si.quantity, si.returned_qty, p.name FROM sale_items si JOIN products p ON p.id = si.product_id
             WHERE si.id = $1 AND si.sale_id = $2",
        )
        .bind(l.sale_item_id)
        .bind(sale_id)
        .fetch_optional(&mut *tx)
        .await?
        .ok_or_else(|| refused("Not on this sale", "An item being recalled is not part of this credit sale."))?;
        if returned >= qty {
            return Err(refused("Already recalled", format!("{name} has already been returned or recalled.")));
        }
        if l.quantity <= 0 || l.quantity > qty - returned {
            return Err(refused("Too many", format!("At most {} of {name} can be recalled.", qty - returned)));
        }
        if stock_item_id.is_some() {
            let code = l.barcodes.first().map(|c| c.trim().to_string()).filter(|c| !c.is_empty())
                .ok_or_else(|| refused("Scan required", format!("Scan the barcode on the {name} being returned.")))?;
            if Some(&code) != sold_code.as_ref() {
                return Err(refused("Barcode mismatch", format!("{code} is not the {name} sold on this credit sale. Scan the returned item's own barcode.")));
            }
            if seen.contains(&code) {
                return Err(refused("Already scanned", format!("{code} is already in this recall.")));
            }
            seen.push(code);
        }
    }
    // Settlement of any payments beyond the revised amount owed must be chosen up front.
    let amount = return_amount(&mut tx, &head, sale_id, &b.items).await?;
    let balance: Decimal = sqlx::query_scalar("SELECT original_amount - amount_paid - adjustments FROM credit_sales WHERE id = $1")
        .bind(credit_id)
        .fetch_one(&mut *tx)
        .await?;
    let over = amount - amount.min(balance.max(Decimal::ZERO));
    if over > Decimal::ZERO && !matches!(b.settle.as_str(), "refund" | "credit") {
        return Err(refused("Customer has overpaid", format!("After this recall the customer has paid {} more than they owe. Choose to refund it now or keep it as customer credit.", money_str(over))));
    }
    if b.settle == "refund" && over > Decimal::ZERO && b.refund_method.trim().is_empty() {
        return Err(bad("Choose how the refund is paid"));
    }
    if workflow::needs_approval(&mut tx, &ctx, "credit.recall", workflow::Gate::branch(head.branch_id).amount(amount)).await? {
        let approval = workflow::submit(
            &mut tx,
            &ctx,
            workflow::Request {
                action: "credit.recall",
                entity_type: "sale",
                entity_id: sale_id,
                branch_id: Some(head.branch_id),
                summary: format!("Recall credit sale {} — {}", head.receipt_no, b.reason.trim()),
                amount: Some(amount),
                payload: serde_json::to_value(&b).unwrap_or_default(),
            },
        )
        .await?;
        tx.commit().await?;
        super::approvals::notify_approvers(&state, &ctx, approval).await;
        return Ok(Json(Outcome::pending(approval)));
    }
    let r = execute_return(&mut tx, &ctx, sale_id, &b, "recall", None).await?;
    tx.commit().await?;
    state.emit(ctx.tenant_id, None, "stock", json!({ "branch_id": head.branch_id }));
    Ok(Json(Outcome::done(r)))
}

#[derive(Deserialize, Serialize, Clone)]
struct ExchangeBody {
    /// Lines of the original sale coming back.
    return_items: Vec<ReturnLine>,
    /// What the customer takes instead.
    items: Vec<LineInput>,
    /// How any difference the customer owes is paid.
    payment: PaymentInput,
    reason: String,
    /// How any value left over (returned goods worth more than the new items) is refunded.
    #[serde(default)]
    refund_method: String,
    client_ref: Option<Uuid>,
}

/// Exchange: return items from a sale and sell others in one step. The return value pays for the new items first
/// (an "exchange" payment moved from the old sale to the new one); the customer pays any difference, or is refunded
/// what is left. One transaction, built from the existing return and sale engines.
async fn exchange(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Json(b): Json<ExchangeBody>) -> AppResult<Json<Value>> {
    ctx.require("sales.return")?;
    ctx.require("sales.create")?;
    crate::geo::require_on_site(&mut *state.db.acquire().await?, &ctx, "returns").await?;
    if b.reason.trim().chars().count() < 3 {
        return Err(bad("A reason is required"));
    }
    if b.return_items.is_empty() {
        return Err(bad("Choose the items being returned"));
    }
    if b.items.is_empty() {
        return Err(bad("Add the items the customer is taking"));
    }
    // A retried submit returns the exchange already recorded.
    if let Some(cref) = b.client_ref {
        if let Some(sale) = sqlx::query_scalar::<_, Uuid>("SELECT id FROM sales WHERE tenant_id = $1 AND client_ref = $2")
            .bind(ctx.tenant_id)
            .bind(cref)
            .fetch_optional(&state.db)
            .await?
        {
            return Ok(Json(sale_detail(&state, &ctx, sale).await?));
        }
    }
    let mut tx = state.db.begin().await?;
    let head = sale_head(&mut tx, &ctx, id).await?;
    if matches!(head.status.as_str(), "cancelled" | "returned") {
        return Err(rule("This sale has already been fully reversed"));
    }
    if head.payment_method == "credit" {
        return Err(refused("Credit sale", "Items on a credit sale come back through Credit Sales → Recall; then record the new sale."));
    }
    if head.branch_id != ctx.branch_id {
        ctx.require("sales.change_branch")?;
    }
    let s = settings::load(&mut tx, ctx.tenant_id).await?;
    if s.workspace.outside_hours == settings::OutsideHours::Block && !ctx.can("sales.outside_hours") {
        let hours = settings::branch_hours(&mut tx, ctx.tenant_id, head.branch_id, &s).await?;
        if !hours.is_open(Utc::now().with_timezone(&ctx.tz).naive_local()) {
            return Err(rule(format!("The branch is closed (trading hours {}–{}). Sales outside trading hours need permission.", hours.open, hours.close)));
        }
    }
    let value = return_amount(&mut tx, &head, id, &b.return_items).await?;
    // The exchange follows the return workflow: nothing changes (stock, loyalty, receipts) until final approval.
    if workflow::needs_approval(&mut tx, &ctx, "sale.return", workflow::Gate::branch(head.branch_id).amount(value)).await? {
        let approval = workflow::submit(
            &mut tx,
            &ctx,
            workflow::Request {
                action: "sale.return",
                entity_type: "sale",
                entity_id: id,
                branch_id: Some(head.branch_id),
                summary: format!("Exchange on {} — {}", head.receipt_no, b.reason.trim()),
                amount: Some(value),
                payload: json!({ "exchange": &b }),
            },
        )
        .await?;
        tx.commit().await?;
        super::approvals::notify_approvers(&state, &ctx, approval).await;
        return Ok(Json(json!({ "pending_approval": true, "approval_id": approval })));
    }
    let (sale_id, product_ids) = execute_exchange(&mut tx, &ctx, &s, id, &head, b, value).await?;
    tx.commit().await?;
    after_sale(&state, &ctx, &s, sale_id, head.branch_id, &product_ids).await;
    Ok(Json(sale_detail(&state, &ctx, sale_id).await?))
}

/// Executes an exchange — at the counter, or on final approval (roadmap 67): the return (stock, loyalty reversal), the
/// replacement sale paid first by the returned value (credited to the original owner, earning points under the usual
/// rules, so loyalty nets out), any value left over refunded, the audit entry and both receipts (updated original,
/// replacement). Returns (replacement sale, its products).
#[allow(clippy::too_many_arguments)]
async fn execute_exchange(conn: &mut PgConnection, ctx: &Ctx, s: &TenantSettings, id: Uuid, head: &SaleHead, b: ExchangeBody, value: Decimal) -> AppResult<(Uuid, Vec<Uuid>)> {
    // 1. The return: stock back, ledger, loyalty; its value leaves the old sale as an "exchange" payment.
    let rb = ReturnBody { credit_id: None, items: b.return_items, reason: b.reason.trim().to_string(), refund_method: "exchange".into(), restock: true, settle: String::new() };
    let r = execute_return(conn, ctx, id, &rb, "return", None).await?;
    let return_no = r["return_no"].as_str().unwrap_or_default().to_string();
    let credit: Decimal = r["refunded"].as_str().and_then(|v| v.parse().ok()).or_else(|| r["refunded"].as_f64().and_then(|f| Decimal::try_from(f).ok())).unwrap_or(value);
    // 2. The new sale, paid first by that value.
    let product_ids: Vec<Uuid> = b.items.iter().map(|i| i.product_id).collect();
    let sale_id = record_sale(
        conn,
        ctx,
        s,
        SaleInput {
            branch_id: head.branch_id,
            customer_id: head.customer_id,
            lines: b.items,
            payment: b.payment,
            redeem_points: 0,
            due_date: None,
            deposit: None,
            notes: format!("Exchange for {} ({return_no})", head.receipt_no),
            approved_by: None,
            order_id: None,
            client_ref: b.client_ref,
            exchange: Some(ExchangeCredit { amount: credit, reference: return_no.clone() }),
            // The replacement goods are credited to whoever owned the original sale (no new attribution).
            owner_id: head.owner_id,
            redemption_approved: false,
            split: Vec::new(),
            on_credit: false,
            sale_date: None,
        },
        false,
    )
    .await?;
    // 3. Value left over (returned goods worth more than the new items) goes back to the customer.
    let new_total: Decimal = sqlx::query_scalar("SELECT total FROM sales WHERE id = $1 AND tenant_id = $2")
        .bind(sale_id)
        .bind(ctx.tenant_id)
        .fetch_one(&mut *conn)
        .await?;
    let left_over = credit - new_total;
    if left_over > Decimal::ZERO {
        let method = b.refund_method.trim();
        if method.is_empty() || matches!(method, "credit" | "exchange") || !s.payment_enabled(method) {
            return Err(refused("Choose the refund method", format!("The returned items are worth {} more than the new ones — choose how that is refunded.", money_str(left_over))));
        }
        sqlx::query("INSERT INTO payments (tenant_id, branch_id, sale_id, method, amount, reference, user_id) VALUES ($1,$2,$3,$4,$5,$6,$7)")
            .bind(ctx.tenant_id)
            .bind(head.branch_id)
            .bind(sale_id)
            .bind(method)
            .bind(-left_over)
            .bind(&return_no)
            .bind(ctx.user_id)
            .execute(&mut *conn)
            .await?;
    }
    audit::record(
        conn,
        ctx,
        Entry::new("sales", "exchange", "sale", sale_id)
            .branch(head.branch_id)
            .after(json!({ "original_sale": id, "original_receipt": head.receipt_no, "return_no": return_no,
                           "returned_value": credit, "new_total": new_total, "customer_paid": (new_total - credit).max(Decimal::ZERO),
                           "refunded": left_over.max(Decimal::ZERO) }))
            .comments(b.reason.trim()),
    )
    .await?;
    crate::receipts::issue_original(conn, ctx.tenant_id, sale_id, Some(ctx.user_id)).await?;
    if let Some(rid) = r["return_id"].as_str().and_then(|v| v.parse::<Uuid>().ok()) {
        crate::receipts::issue_adjustment(conn, ctx.tenant_id, id, rid, Some(ctx.user_id)).await?;
    }
    Ok((sale_id, product_ids))
}

pub async fn on_approved(conn: &mut PgConnection, ctx: &Ctx, a: &ApprovalRow) -> AppResult<()> {
    match a.action.as_str() {
        "sale.return" if a.payload.get("settle_credit").is_some() => super::return_credit::on_settle_approved(conn, ctx, a).await?,
        "credit.recall" if a.payload.get("credit_swap").is_some() => super::return_credit::on_swap_approved(conn, ctx, a).await?,
        "sale.return" if a.payload.get("exchange").is_some() => {
            let b: ExchangeBody = serde_json::from_value(a.payload["exchange"].clone()).map_err(|_| bad("Stored exchange is invalid"))?;
            let head = sale_head(conn, ctx, a.entity_id).await?;
            if matches!(head.status.as_str(), "cancelled" | "returned") {
                return Err(rule("This sale has already been fully reversed"));
            }
            let st = settings::load(conn, ctx.tenant_id).await?;
            let value = return_amount(conn, &head, a.entity_id, &b.return_items).await?;
            // The replacement is sold at the original sale's branch.
            let mut at_branch = ctx.clone();
            at_branch.branch_id = head.branch_id;
            execute_exchange(conn, &at_branch, &st, a.entity_id, &head, b, value).await?;
        }
        "sale.return" => {
            let b: ReturnBody = serde_json::from_value(a.payload.clone()).map_err(|_| bad("Stored return is invalid"))?;
            execute_return(conn, ctx, a.entity_id, &b, "return", Some(a.id)).await?;
        }
        "credit.recall" => {
            let b: ReturnBody = serde_json::from_value(a.payload.clone()).map_err(|_| bad("Stored recall is invalid"))?;
            execute_return(conn, ctx, a.entity_id, &b, "recall", Some(a.id)).await?;
        }
        "sale.owner_change" => {
            let change: Uuid = a.payload["change_id"].as_str().and_then(|s| s.parse().ok()).ok_or_else(|| bad("Stored ownership change is invalid"))?;
            apply_owner_change(conn, ctx, change).await?;
        }
        "sale.cancel" => {
            let c: CancelBody = serde_json::from_value(a.payload.clone()).map_err(|_| bad("Stored cancellation is invalid"))?;
            let lines = all_lines(conn, a.entity_id).await?;
            let body = ReturnBody { credit_id: None, items: lines, reason: c.reason, refund_method: c.refund_method, restock: true, settle: String::new() };
            execute_return(conn, ctx, a.entity_id, &body, "cancellation", Some(a.id)).await?;
        }
        _ => {}
    }
    Ok(())
}

// ───────────────────────────── Sale ownership (roadmap 62–63) ─────────────────────────────

/// Who may be credited with a sale at a branch: active staff of the business who may record sales and work there.
pub async fn eligible_owner(conn: &mut PgConnection, tenant_id: Uuid, branch_id: Uuid, user_id: Uuid) -> AppResult<bool> {
    Ok(sqlx::query_scalar(&format!("SELECT EXISTS (SELECT 1 FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = $1 AND {ELIGIBLE})"))
        .bind(user_id)
        .bind(tenant_id)
        .bind(branch_id)
        .fetch_one(&mut *conn)
        .await?)
}

/// $2 tenant, $3 branch.
const ELIGIBLE: &str = "u.tenant_id = $2 AND u.is_active
    AND ('*' = ANY(r.permissions) OR 'sales.create' = ANY(effective_permissions(r.permissions, u.extra_permissions)))
    AND NOT ('sales.create' = ANY(r.excluded_permissions))
    AND ('*' = ANY(r.permissions) OR u.all_branches OR EXISTS (SELECT 1 FROM user_branches ub WHERE ub.user_id = u.id AND ub.branch_id = $3))";

#[derive(Deserialize)]
struct OwnersQuery {
    branch_id: Option<Uuid>,
}

/// Eligible Sale Owners for a branch (searchable list in New Sale and Change Sale Owner).
async fn owners(State(state): State<AppState>, ctx: Ctx, Query(q): Query<OwnersQuery>) -> AppResult<Json<Value>> {
    ctx.require_any(&["sales.assign_owner", "sales.request_owner_change"])?;
    let branch = q.branch_id.unwrap_or(ctx.branch_id);
    let mut conn = state.db.acquire().await?;
    let known: bool = sqlx::query_scalar("SELECT EXISTS (SELECT 1 FROM branches WHERE id = $1 AND tenant_id = $2)").bind(branch).bind(ctx.tenant_id).fetch_one(&mut *conn).await?;
    if !known {
        return Err(AppError::NotFound("Branch"));
    }
    let rows: Vec<(Uuid, String, String)> = sqlx::query_as(&format!(
        "SELECT u.id, u.name, r.name FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id IS NOT NULL AND {} ORDER BY u.name",
        ELIGIBLE.replace("$2", "$1").replace("$3", "$2")
    ))
    .bind(ctx.tenant_id)
    .bind(branch)
    .fetch_all(&mut *conn)
    .await?;
    Ok(Json(json!({
        "branch_id": branch,
        "items": rows.into_iter().map(|(id, name, role)| json!({ "id": id, "name": name, "role": role, "me": id == ctx.user_id })).collect::<Vec<_>>(),
    })))
}

#[derive(Deserialize)]
struct OwnerChangeBody {
    new_owner_id: Uuid,
    reason: String,
}

/// Change Sale Owner: a request through the workflow engine (default: one approval by the Tenant Administrator). The
/// owner changes only after final approval; the sale, payments, stock and receipt are untouched.
async fn request_owner_change(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Json(b): Json<OwnerChangeBody>) -> AppResult<Json<Outcome<Value>>> {
    ctx.require("sales.request_owner_change")?;
    let reason = b.reason.trim().chars().take(500).collect::<String>();
    if reason.chars().count() < 3 {
        return Err(bad("Give the reason for the change"));
    }
    ensure_sale_visible(&state, &ctx, id).await?;
    let mut tx = state.db.begin().await?;
    let (branch, owner, receipt_no, total, status): (Uuid, Option<Uuid>, String, Decimal, String) =
        sqlx::query_as("SELECT branch_id, owner_id, receipt_no, total, status FROM sales WHERE id = $1 AND tenant_id = $2 FOR UPDATE")
            .bind(id)
            .bind(ctx.tenant_id)
            .fetch_optional(&mut *tx)
            .await?
            .ok_or(AppError::NotFound("Sale"))?;
    if status == "cancelled" {
        return Err(rule("A cancelled sale cannot change owner"));
    }
    if owner == Some(b.new_owner_id) {
        return Err(rule("That person is already the sale owner"));
    }
    if !eligible_owner(&mut tx, ctx.tenant_id, branch, b.new_owner_id).await? {
        return Err(rule("That person cannot be credited with sales at this sale's branch"));
    }
    let pending: bool = sqlx::query_scalar("SELECT EXISTS (SELECT 1 FROM sale_owner_changes WHERE sale_id = $1 AND status = 'pending')")
        .bind(id)
        .fetch_one(&mut *tx)
        .await?;
    if pending {
        return Err(rule("An ownership change for this sale is already awaiting approval"));
    }
    let change: Uuid = sqlx::query_scalar(
        "INSERT INTO sale_owner_changes (tenant_id, sale_id, from_owner, to_owner, reason, requested_by) VALUES ($1,$2,$3,$4,$5,$6) RETURNING id",
    )
    .bind(ctx.tenant_id)
    .bind(id)
    .bind(owner)
    .bind(b.new_owner_id)
    .bind(&reason)
    .bind(ctx.user_id)
    .fetch_one(&mut *tx)
    .await?;
    if workflow::needs_approval(&mut tx, &ctx, "sale.owner_change", workflow::Gate::branch(branch).amount(total)).await? {
        let names: Vec<(Uuid, String)> = sqlx::query_as("SELECT id, name FROM users WHERE id = ANY($1)")
            .bind(vec![owner.unwrap_or_default(), b.new_owner_id])
            .fetch_all(&mut *tx)
            .await?;
        let name = |u: Option<Uuid>| names.iter().find(|n| Some(n.0) == u).map_or("—".to_string(), |n| n.1.clone());
        let approval = workflow::submit(
            &mut tx,
            &ctx,
            workflow::Request {
                action: "sale.owner_change",
                entity_type: "sale",
                entity_id: id,
                branch_id: Some(branch),
                summary: format!("Sale owner {receipt_no}: {} → {} — {reason}", name(owner), name(Some(b.new_owner_id))),
                amount: Some(total),
                payload: json!({ "change_id": change, "from_owner": owner, "to_owner": b.new_owner_id, "reason": reason }),
            },
        )
        .await?;
        sqlx::query("UPDATE sale_owner_changes SET approval_id = $2 WHERE id = $1").bind(change).bind(approval).execute(&mut *tx).await?;
        audit::record(
            &mut tx,
            &ctx,
            Entry::new("sales", "owner_change_requested", "sale", id)
                .branch(branch)
                .approval(Some(approval))
                .before(json!({ "owner": owner }))
                .after(json!({ "owner": b.new_owner_id }))
                .comments(&reason),
        )
        .await?;
        tx.commit().await?;
        super::approvals::notify_approvers(&state, &ctx, approval).await;
        return Ok(Json(Outcome::pending(approval)));
    }
    // The business switched the rule off: the change applies at once (still recorded and audited).
    apply_owner_change(&mut tx, &ctx, change).await?;
    tx.commit().await?;
    Ok(Json(Outcome::done(json!({ "ok": true, "owner_id": b.new_owner_id }))))
}

/// Applies an ownership change (final approval, or no approval required). Refuses if the sale's owner changed in the
/// meantime or the new owner is no longer eligible. Only `sales.owner_id` changes — performance figures follow it.
pub async fn apply_owner_change(conn: &mut PgConnection, ctx: &Ctx, change: Uuid) -> AppResult<()> {
    let (sale_id, from, to, reason, requested_by, status): (Uuid, Option<Uuid>, Option<Uuid>, String, Option<Uuid>, String) = sqlx::query_as(
        "SELECT sale_id, from_owner, to_owner, reason, requested_by, status FROM sale_owner_changes WHERE id = $1 AND tenant_id = $2 FOR UPDATE",
    )
    .bind(change)
    .bind(ctx.tenant_id)
    .fetch_optional(&mut *conn)
    .await?
    .ok_or(AppError::NotFound("Ownership change"))?;
    if status != "pending" {
        return Err(rule(format!("This ownership change was already {status}")));
    }
    let to = to.ok_or_else(|| rule("The proposed owner no longer exists"))?;
    let (branch, current): (Uuid, Option<Uuid>) = sqlx::query_as("SELECT branch_id, owner_id FROM sales WHERE id = $1 AND tenant_id = $2 FOR UPDATE")
        .bind(sale_id)
        .bind(ctx.tenant_id)
        .fetch_one(&mut *conn)
        .await?;
    if current != from {
        return Err(rule("The sale's owner changed after this request was made — reject it and request again"));
    }
    if !eligible_owner(conn, ctx.tenant_id, branch, to).await? {
        return Err(rule("The proposed owner can no longer be credited with sales at this branch"));
    }
    sqlx::query("UPDATE sales SET owner_id = $3 WHERE id = $1 AND tenant_id = $2").bind(sale_id).bind(ctx.tenant_id).bind(to).execute(&mut *conn).await?;
    sqlx::query("UPDATE sale_owner_changes SET status = 'approved', decided_by = $2, decided_at = now() WHERE id = $1")
        .bind(change)
        .bind(ctx.user_id)
        .execute(&mut *conn)
        .await?;
    audit::record(
        conn,
        ctx,
        Entry::new("sales", "owner_change", "sale", sale_id)
            .branch(branch)
            .before(json!({ "owner": from }))
            .after(json!({ "owner": to, "requested_by": requested_by, "change_id": change }))
            .comments(&reason),
    )
    .await?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn credit_allocation_pays_the_cheapest_items_first() {
        let d = |n: i64| Decimal::from(n);
        // Roadmap 196 example: Amber Prestige 27,500 and Classic Pearl Necklace 112,000; 90,000 received.
        let a = allocate_units(&[(0, d(112_000), 1), (1, d(27_500), 1)], d(139_500), d(139_500), d(90_000));
        assert_eq!(a[0], UnitShare { line: 1, unit: 1, price: d(27_500), paid: d(27_500) });
        assert_eq!(a[1], UnitShare { line: 0, unit: 1, price: d(112_000), paid: d(62_500) });
        // Several units, nothing paid: every unit owes its own price; equal prices keep line and unit order.
        let b = allocate_units(&[(0, d(500), 2), (1, d(500), 1)], d(1_500), d(1_500), Decimal::ZERO);
        assert_eq!(b.iter().map(|u| (u.line, u.unit, u.paid)).collect::<Vec<_>>(), vec![(0, 1, d(0)), (0, 2, d(0)), (1, 1, d(0))]);
        // Points redeemed reduce each unit's price; the units still add up to the total.
        let c = allocate_units(&[(0, d(1_000), 1), (1, d(2_000), 1)], d(3_000), d(2_700), d(1_000));
        assert_eq!(c.iter().map(|u| u.price).sum::<Decimal>(), d(2_700));
        assert_eq!((c[0].price, c[0].paid, c[1].paid), (d(900), d(900), d(100)));
    }

    #[test]
    fn ranking_periods_start_on_monday_and_the_first() {
        let wed = NaiveDate::from_ymd_opt(2026, 10, 14).unwrap(); // a Wednesday
        assert_eq!(period_start(wed, "today"), wed);
        assert_eq!(period_start(wed, "week"), NaiveDate::from_ymd_opt(2026, 10, 12).unwrap());
        assert_eq!(period_start(wed, "month"), NaiveDate::from_ymd_opt(2026, 10, 1).unwrap());
        let mon = NaiveDate::from_ymd_opt(2026, 10, 12).unwrap();
        assert_eq!(period_start(mon, "week"), mon);
        let sun = NaiveDate::from_ymd_opt(2026, 10, 18).unwrap();
        assert_eq!(period_start(sun, "week"), mon);
    }
}
