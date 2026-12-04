//! Credit sales: balances, repayments, write-offs, reminders and aging.

use axum::extract::{Path, Query, State};
use axum::routing::{get, post};
use axum::{Json, Router};
use chrono::{DateTime, NaiveDate, Utc};
use rust_decimal::Decimal;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sqlx::PgConnection;
use uuid::Uuid;

use super::{like, Counted, Outcome, Page, Paged};
use crate::audit::{self, Entry};
use crate::auth::Ctx;
use crate::error::{bad, refused, rule, AppError, AppResult};
use crate::routes::approvals::ApprovalRow;
use crate::state::AppState;
use crate::util::{money_str, normalize_mobile, round2};
use crate::workflow;

pub fn routes() -> Router<AppState> {
    Router::new()
        .route("/credit", get(list))
        .route("/credit/aging", get(aging))
        .route("/customers/{id}/credit-statement", get(statement))
        .route("/credit/{id}", get(detail))
        .route("/credit/{id}/payments", post(repay))
        .route("/credit/{id}/write-off", post(write_off))
        .route("/credit/{id}/remind", post(remind))
}

#[derive(Serialize, sqlx::FromRow)]
pub struct CreditRow {
    pub id: Uuid,
    pub sale_id: Uuid,
    pub receipt_no: String,
    pub customer_id: Uuid,
    pub customer_name: String,
    pub customer_mobile: String,
    /// Roadmap 179: the branch the credit sale belongs to (a swap prices the replacement there).
    pub branch_id: Uuid,
    pub branch_name: String,
    pub salesperson: Option<String>,
    pub original_amount: Decimal,
    pub amount_paid: Decimal,
    pub adjustments: Decimal,
    pub balance: Decimal,
    pub due_date: NaiveDate,
    pub days_outstanding: i32,
    /// outstanding | partially_paid | paid | overdue | written_off | cancelled
    pub status: String,
    pub created_at: DateTime<Utc>,
    /// partially_recalled | recalled (goods brought back to stock), else null.
    pub recall_state: Option<String>,
    /// Roadmap 196: the one item (unit) this credit is for, when the sale has a credit per unpaid item.
    pub sale_item_id: Option<Uuid>,
    pub unit_no: Option<i32>,
    pub item_name: Option<String>,
    /// Paid towards this item when the sale was recorded (from the sale's payments, cheapest items first).
    pub paid_at_sale: Decimal,
    /// Roadmap 209: the credit sale's own date (the sale's business date — backdated sales keep their date), never
    /// the date of a repayment or correction.
    pub recorded_on: NaiveDate,
    /// Roadmap 209: the product code and barcode of this credit's item (one-line sales: the sale's line).
    pub item_code: Option<String>,
    pub item_barcode: Option<String>,
    /// Roadmap 209: units this record covers — 1 for an item credit; a whole-sale credit covers all the sale's units.
    pub units: i64,
}

pub const CREDIT_SELECT: &str = "SELECT cs.id, cs.sale_id, s.receipt_no, cs.customer_id,
        TRIM(c.first_name || ' ' || c.other_names) AS customer_name, c.mobile AS customer_mobile, cs.branch_id, b.name AS branch_name,
        u.name AS salesperson, cs.original_amount, cs.amount_paid, cs.adjustments,
        (cs.original_amount - cs.amount_paid - cs.adjustments) AS balance, cs.due_date,
        ($2::date - (cs.created_at AT TIME ZONE $3)::date) AS days_outstanding,
        CASE WHEN cs.status IN ('outstanding','partially_paid') AND cs.due_date < $2 THEN 'overdue' ELSE cs.status END AS status,
        cs.created_at, cs.recall_state, cs.sale_item_id, cs.unit_no,
        CASE WHEN cs.sale_item_id IS NOT NULL
             THEN (SELECT COALESCE(si.product_name, p2.name) FROM sale_items si JOIN products p2 ON p2.id = si.product_id WHERE si.id = cs.sale_item_id)
             -- Roadmap 209: a credit for the whole sale (a one-item sale, a sale recorded before roadmap 196, an imported
             -- one) names the sale's products from its receipt lines.
             ELSE (SELECT string_agg(COALESCE(si.product_name, p2.name) || CASE WHEN si.quantity > 1 THEN ' × ' || si.quantity ELSE '' END,
                                     ', ' ORDER BY COALESCE(si.product_name, p2.name), si.id)
                   FROM sale_items si JOIN products p2 ON p2.id = si.product_id WHERE si.sale_id = cs.sale_id) END AS item_name,
        cs.paid_at_sale,
        s.business_date AS recorded_on,
        (SELECT COALESCE(si.product_code, p2.code) FROM sale_items si JOIN products p2 ON p2.id = si.product_id
          WHERE si.id = cs.sale_item_id OR (cs.sale_item_id IS NULL AND si.sale_id = cs.sale_id AND (SELECT COUNT(*) FROM sale_items x WHERE x.sale_id = cs.sale_id) = 1)) AS item_code,
        (SELECT CASE WHEN si.stock_item_id IS NOT NULL THEN mask_item(si.barcode) ELSE si.barcode END FROM sale_items si
          WHERE si.id = cs.sale_item_id OR (cs.sale_item_id IS NULL AND si.sale_id = cs.sale_id AND (SELECT COUNT(*) FROM sale_items x WHERE x.sale_id = cs.sale_id) = 1)) AS item_barcode,
        CASE WHEN cs.sale_item_id IS NOT NULL THEN 1::bigint
             ELSE (SELECT COALESCE(SUM(si.quantity), 0)::bigint FROM sale_items si WHERE si.sale_id = cs.sale_id) END AS units
    FROM credit_sales cs JOIN sales s ON s.id = cs.sale_id JOIN customers c ON c.id = cs.customer_id
    JOIN branches b ON b.id = cs.branch_id LEFT JOIN users u ON u.id = s.owner_id";

#[derive(Deserialize)]
struct ListQuery {
    q: Option<String>,
    status: Option<String>,
    branch_id: Option<Uuid>,
    customer_id: Option<Uuid>,
    /// Roadmap 209: the credit sale's date (recorded) and due date, each an inclusive range.
    recorded_from: Option<NaiveDate>,
    recorded_to: Option<NaiveDate>,
    due_from: Option<NaiveDate>,
    due_to: Option<NaiveDate>,
    #[serde(flatten)]
    page: Page,
}

async fn list(State(state): State<AppState>, ctx: Ctx, Query(q): Query<ListQuery>) -> AppResult<Json<Value>> {
    ctx.require("credit.view")?;
    // Credit scope (roadmap 64): credit sales credited to the user, their branches, or every branch.
    let vis = ctx.visibility(&mut *state.db.acquire().await?, "credit", q.branch_id, None).await?;
    let branches = vis.branches;
    let today = ctx.today();
    let select = CREDIT_SELECT.replacen("SELECT", "SELECT COUNT(*) OVER() AS total_count,", 1);
    // status filter: open (default) | overdue | paid | written_off | all | outstanding | partially_paid
    let rows: Vec<Counted<CreditRow>> = sqlx::query_as(&format!(
        "{select} WHERE cs.tenant_id = $1 AND cs.branch_id = ANY($4)
           AND (CASE $5
                  WHEN 'all' THEN true
                  WHEN 'open' THEN cs.status IN ('outstanding','partially_paid')
                  WHEN 'overdue' THEN cs.status IN ('outstanding','partially_paid') AND cs.due_date < $2
                  ELSE cs.status = $5 END)
           AND ($6::uuid IS NULL OR cs.customer_id = $6)
           AND ($7::text IS NULL OR TRIM(c.first_name || ' ' || c.other_names) ILIKE $7 OR c.mobile ILIKE $7 OR s.receipt_no ILIKE $7
                OR ($15::text IS NOT NULL AND c.mobile LIKE '%' || $15 || '%')
                OR EXISTS (SELECT 1 FROM sale_items si JOIN products p3 ON p3.id = si.product_id
                           WHERE si.sale_id = cs.sale_id AND (cs.sale_item_id IS NULL OR si.id = cs.sale_item_id)
                             AND (COALESCE(si.product_name, p3.name) ILIKE $7 OR COALESCE(si.product_code, p3.code) ILIKE $7 OR p3.name ILIKE $7 OR p3.code ILIKE $7)))
           AND ($10::uuid IS NULL OR s.owner_id = $10)
           AND ($11::date IS NULL OR s.business_date >= $11) AND ($12::date IS NULL OR s.business_date <= $12)
           AND ($13::date IS NULL OR cs.due_date >= $13) AND ($14::date IS NULL OR cs.due_date <= $14)
         ORDER BY cs.due_date, cs.created_at LIMIT $8 OFFSET $9"
    ))
    .bind(ctx.tenant_id)
    .bind(today)
    .bind(ctx.tz.name())
    .bind(&branches)
    .bind(q.status.as_deref().unwrap_or("open"))
    .bind(q.customer_id)
    .bind(like(&q.q))
    .bind(q.page.limit())
    .bind(q.page.offset())
    .bind(vis.owner)
    .bind(q.recorded_from)
    .bind(q.recorded_to)
    .bind(q.due_from)
    .bind(q.due_to)
    // Roadmap 209: a mobile typed in local form (07…) finds the number stored internationally (+2547…).
    // Only a term that is a phone number (digits, spaces, +, -) — never digits inside a product name or receipt.
    .bind(
        q.q.as_deref()
            .map(str::trim)
            .filter(|s| s.chars().all(|c| c.is_ascii_digit() || matches!(c, ' ' | '+' | '-')))
            .map(|s| s.chars().filter(char::is_ascii_digit).collect::<String>())
            .filter(|d| d.len() >= 6)
            .map(|d| d[d.len().saturating_sub(9)..].to_string()),
    )
    .fetch_all(&state.db)
    .await?;
    let (outstanding, overdue): (Decimal, Decimal) = sqlx::query_as(
        "SELECT COALESCE(SUM(original_amount - amount_paid - adjustments),0),
                COALESCE(SUM(original_amount - amount_paid - adjustments) FILTER (WHERE due_date < $3),0)
         FROM credit_sales cs WHERE tenant_id = $1 AND branch_id = ANY($2) AND status IN ('outstanding','partially_paid')
           AND ($4::uuid IS NULL OR EXISTS (SELECT 1 FROM sales s WHERE s.id = cs.sale_id AND s.owner_id = $4))",
    )
    .bind(ctx.tenant_id)
    .bind(&branches)
    .bind(today)
    .bind(vis.owner)
    .fetch_one(&state.db)
    .await?;
    // Roadmap 209: open credits recorded as one record for a sale of several units (before per-item credit, imported,
    // or per-item credit switched off). They are listed with all their products and never split automatically — how
    // past repayments would divide between the items is not on record, so they are left for review.
    let several: i64 = sqlx::query_scalar(
        "SELECT COUNT(*) FROM credit_sales cs WHERE cs.tenant_id = $1 AND cs.branch_id = ANY($2) AND cs.status IN ('outstanding','partially_paid')
           AND cs.sale_item_id IS NULL AND (SELECT COALESCE(SUM(si.quantity), 0) FROM sale_items si WHERE si.sale_id = cs.sale_id) > 1
           AND ($3::uuid IS NULL OR EXISTS (SELECT 1 FROM sales s WHERE s.id = cs.sale_id AND s.owner_id = $3))",
    )
    .bind(ctx.tenant_id)
    .bind(&branches)
    .bind(vis.owner)
    .fetch_one(&state.db)
    .await?;
    let page: Paged<CreditRow> = rows.into();
    Ok(Json(json!({ "items": page.items, "total": page.total, "summary": { "outstanding": outstanding, "overdue": overdue, "several_items": several } })))
}

async fn load(conn: &mut PgConnection, ctx: &Ctx, id: Uuid) -> AppResult<CreditRow> {
    let row: CreditRow = sqlx::query_as(&format!("{CREDIT_SELECT} WHERE cs.id = $1 AND cs.tenant_id = $4"))
        .bind(id)
        .bind(ctx.today())
        .bind(ctx.tz.name())
        .bind(ctx.tenant_id)
        .fetch_optional(&mut *conn)
        .await?
        .ok_or(AppError::NotFound("Credit sale"))?;
    Ok(row)
}

async fn branch_of(conn: &mut PgConnection, ctx: &Ctx, id: Uuid) -> AppResult<Uuid> {
    let b: Uuid = sqlx::query_scalar("SELECT branch_id FROM credit_sales WHERE id = $1 AND tenant_id = $2")
        .bind(id)
        .bind(ctx.tenant_id)
        .fetch_optional(&mut *conn)
        .await?
        .ok_or(AppError::NotFound("Credit sale"))?;
    ctx.ensure_branch(b)?;
    Ok(b)
}

async fn detail(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>) -> AppResult<Json<Value>> {
    ctx.require("credit.view")?;
    let mut conn = state.db.acquire().await?;
    let (branch, owner, recorder): (Uuid, Option<Uuid>, Option<Uuid>) = sqlx::query_as(
        "SELECT cs.branch_id, s.owner_id, cs.user_id FROM credit_sales cs JOIN sales s ON s.id = cs.sale_id WHERE cs.id = $1 AND cs.tenant_id = $2",
    )
    .bind(id)
    .bind(ctx.tenant_id)
    .fetch_optional(&mut *conn)
    .await?
    .ok_or(AppError::NotFound("Credit sale"))?;
    if !ctx.may_view("credit", branch, owner == Some(ctx.user_id) || recorder == Some(ctx.user_id)) {
        return Err(AppError::Forbidden("This credit sale is outside the records you can see".into()));
    }
    let row = load(&mut conn, &ctx, id).await?;
    let payments: Vec<(Uuid, String, Decimal, String, DateTime<Utc>, Option<String>, bool)> = sqlx::query_as(
        "SELECT p.id, p.method, p.amount, p.reference, p.created_at, u.name, p.mpesa_request_id IS NOT NULL FROM payments p LEFT JOIN users u ON u.id = p.user_id
         WHERE p.credit_sale_id = $1 ORDER BY p.created_at",
    )
    .bind(id)
    .fetch_all(&mut *conn)
    .await?;
    let history: Vec<(String, DateTime<Utc>, Option<String>, String)> = sqlx::query_as(
        "SELECT a.action, a.created_at, u.name, a.comments FROM audit_log a LEFT JOIN users u ON u.id = a.user_id
         WHERE a.entity_type = 'credit_sale' AND a.entity_id = $1 ORDER BY a.created_at",
    )
    .bind(id)
    .fetch_all(&mut *conn)
    .await?;
    // What was sold (for recalls) and every recall so far.
    // Roadmap 178: as recorded on the sale — the product's name and code then, the price marked, the price sold at and
    // the line's total; the photo and whether it is still active come from the product now.
    #[allow(clippy::type_complexity)]
    let items: Vec<(Uuid, String, String, i32, i32, Decimal, Option<String>, bool, Uuid, Decimal, Decimal, Option<Uuid>, bool, String)> = sqlx::query_as(
        "SELECT si.id, COALESCE(si.product_name, p.name), COALESCE(si.product_code, p.code), si.quantity, si.returned_qty, si.unit_price,
                CASE WHEN si.stock_item_id IS NOT NULL THEN mask_item(si.barcode) ELSE si.barcode END, si.stock_item_id IS NOT NULL,
                p.id, si.marked_price, si.line_total,
                (SELECT ph.id FROM product_photos ph WHERE ph.product_id = p.id ORDER BY ph.is_primary DESC, ph.sort_order LIMIT 1),
                p.is_active, p.name
         FROM sale_items si JOIN products p ON p.id = si.product_id WHERE si.sale_id = $1 AND ($2::uuid IS NULL OR si.id = $2)
         ORDER BY COALESCE(si.product_name, p.name), si.barcode",
    )
    .bind(row.sale_id)
    .bind(row.sale_item_id)
    .fetch_all(&mut *conn)
    .await?;
    let see_products = ctx.can("products.view") || ctx.can("stock.view");
    let recalls: Vec<(String, String, Decimal, Option<Decimal>, Option<Decimal>, Decimal, String, DateTime<Utc>, Option<String>, Value)> = sqlx::query_as(
        "SELECT r.return_no, r.reason, r.refund_amount, r.balance_before, r.balance_after, r.customer_credit, r.refund_method, r.created_at, u.name,
                COALESCE((SELECT jsonb_agg(jsonb_build_object('product', p.name, 'quantity', ri.quantity, 'barcode', CASE WHEN si.stock_item_id IS NOT NULL THEN mask_item(si.barcode) ELSE si.barcode END))
                          FROM sale_return_items ri JOIN sale_items si ON si.id = ri.sale_item_id JOIN products p ON p.id = si.product_id
                          WHERE ri.return_id = r.id), '[]'::jsonb)
         FROM sale_returns r LEFT JOIN users u ON u.id = r.user_id WHERE r.sale_id = $1 AND r.kind = 'recall' ORDER BY r.created_at",
    )
    .bind(row.sale_id)
    .fetch_all(&mut *conn)
    .await?;
    let open = !matches!(row.status.as_str(), "written_off" | "cancelled" | "recalled") && items.iter().any(|i| i.3 > i.4);
    Ok(Json(json!({
        "can_recall": open && ctx.can("credit.recall"),
        "items": items.into_iter().map(|(id, name, code, qty, returned, price, barcode, tracked, pid, marked, total, photo, active, now_name)| json!({
            "id": id, "product_name": name, "product_code": code, "quantity": qty, "returned_qty": returned,
            "unit_price": price, "barcode": barcode, "tracked": tracked,
            "product_id": pid, "marked_price": marked, "discount": (marked - price).max(Decimal::ZERO) * Decimal::from(qty), "line_total": total,
            "photo_id": photo, "product_active": active, "current_name": if now_name != name { Some(now_name) } else { None },
            "can_open_product": see_products,
        })).collect::<Vec<_>>(),
        "recalls": recalls.into_iter().map(|(no, reason, amount, before, after, credit, method, at, user, items)| json!({
            "return_no": no, "reason": reason, "amount": amount, "balance_before": before, "balance_after": after,
            "customer_credit": credit, "refund_method": method, "created_at": at, "user_name": user, "items": items,
        })).collect::<Vec<_>>(),
        "credit": row,
        "payments": payments.into_iter().map(|(id, method, amount, reference, at, user, verified)| json!({
            "id": id, "method": method, "amount": amount, "reference": reference, "created_at": at, "user_name": user,
            // Roadmap 201: an M-Pesa repayment confirmed by M-Pesa itself, or recorded by hand.
            "verified": verified,
        })).collect::<Vec<_>>(),
        "history": history.into_iter().map(|(action, at, user, comments)| json!({
            "action": action, "created_at": at, "user_name": user, "comments": comments,
        })).collect::<Vec<_>>(),
    })))
}

#[derive(Deserialize)]
struct RepayBody {
    amount: Decimal,
    method: String,
    #[serde(default)]
    reference: String,
    mpesa_request_id: Option<Uuid>,
}

async fn repay(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Json(b): Json<RepayBody>) -> AppResult<Json<Value>> {
    ctx.require("credit.collect")?;
    crate::geo::require_on_site(&mut *state.db.acquire().await?, &ctx, "credit").await?;
    if b.amount <= Decimal::ZERO {
        return Err(bad("Enter the amount received"));
    }
    if b.method == "credit" {
        return Err(bad("Choose how the customer paid"));
    }
    let mut tx = state.db.begin().await?;
    let branch = branch_of(&mut tx, &ctx, id).await?;
    let (status, balance): (String, Decimal) = sqlx::query_as(
        "SELECT status, original_amount - amount_paid - adjustments FROM credit_sales WHERE id = $1 FOR UPDATE",
    )
    .bind(id)
    .fetch_one(&mut *tx)
    .await?;
    if !["outstanding", "partially_paid"].contains(&status.as_str()) {
        return Err(rule(format!("This credit is {}", status.replace('_', " "))));
    }
    if b.amount > balance {
        return Err(rule(format!("The outstanding balance is only {}", money_str(balance))));
    }
    let mut reference = b.reference.trim().to_uppercase();
    if b.method == "mpesa" {
        if let Some(req) = b.mpesa_request_id {
            let (st, amount, receipt, consumed, usable): (String, Decimal, Option<String>, Option<Uuid>, bool) = sqlx::query_as(&format!(
                "SELECT status, COALESCE(paid_amount, amount), mpesa_receipt, consumed_by, {} FROM mpesa_requests WHERE id = $1 AND tenant_id = $2 FOR UPDATE",
                super::payments::CONSUMABLE
            ))
            .bind(req)
            .bind(ctx.tenant_id)
            .fetch_one(&mut *tx)
            .await?;
            if st != "success" || consumed.is_some() || amount < b.amount || !usable {
                return Err(rule("The M-Pesa payment is not confirmed for this amount"));
            }
            sqlx::query("UPDATE mpesa_requests SET consumed_by = $2 WHERE id = $1").bind(req).bind(id).execute(&mut *tx).await?;
            reference = receipt.unwrap_or_default();
        } else if !reference.is_empty() {
            // Roadmap 201: a manual M-Pesa repayment's confirmation code is optional; when given it must look like one
            // and must not have been recorded before (a sale or another repayment).
            if !(8..=12).contains(&reference.len()) || !reference.chars().all(|c| c.is_ascii_alphanumeric()) {
                return Err(refused("Check the M-Pesa code", "An M-Pesa confirmation code has 8 to 12 letters and digits (e.g. QFT1ABC2DE). Leave it empty if you don't have it."));
            }
            let used: Option<String> = sqlx::query_scalar(
                "SELECT COALESCE(s.receipt_no, cs_s.receipt_no, '') FROM payments p
                   LEFT JOIN sales s ON s.id = p.sale_id
                   LEFT JOIN credit_sales cs ON cs.id = p.credit_sale_id LEFT JOIN sales cs_s ON cs_s.id = cs.sale_id
                 WHERE p.tenant_id = $1 AND p.method = 'mpesa' AND upper(p.reference) = $2 AND p.amount > 0 LIMIT 1",
            )
            .bind(ctx.tenant_id)
            .bind(&reference)
            .fetch_optional(&mut *tx)
            .await?;
            if let Some(receipt) = used {
                return Err(refused("M-Pesa code already used", format!("{reference} was already recorded{}.", if receipt.is_empty() { String::new() } else { format!(" on sale {receipt}") })));
            }
        }
    }
    // Roadmap 201: how an M-Pesa repayment was confirmed — by the M-Pesa callback (STK) or recorded by hand.
    let verification = match (b.method.as_str(), b.mpesa_request_id.is_some()) {
        ("mpesa", true) => Some("stk_verified"),
        ("mpesa", false) => Some("manual"),
        _ => None,
    };
    sqlx::query(
        "INSERT INTO payments (tenant_id, branch_id, credit_sale_id, method, amount, reference, mpesa_request_id, user_id)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8)",
    )
    .bind(ctx.tenant_id)
    .bind(branch)
    .bind(id)
    .bind(&b.method)
    .bind(round2(b.amount))
    .bind(&reference)
    .bind(b.mpesa_request_id)
    .bind(ctx.user_id)
    .execute(&mut *tx)
    .await?;
    let new_status: String = sqlx::query_scalar(
        "UPDATE credit_sales SET amount_paid = amount_paid + $2,
             status = CASE WHEN original_amount - amount_paid - adjustments - $2 <= 0 THEN 'paid' ELSE 'partially_paid' END
         WHERE id = $1 AND tenant_id = $3 RETURNING status",
    )
    .bind(id)
    .bind(round2(b.amount))
    .bind(ctx.tenant_id)
    .fetch_one(&mut *tx)
    .await?;
    sqlx::query("UPDATE sales SET amount_paid = amount_paid + $2 WHERE id = (SELECT sale_id FROM credit_sales WHERE id = $1) AND tenant_id = $3")
        .bind(id)
        .bind(round2(b.amount))
        .bind(ctx.tenant_id)
        .execute(&mut *tx)
        .await?;
    audit::record(
        &mut tx,
        &ctx,
        Entry::new("credit", "repayment", "credit_sale", id)
            .branch(branch)
            .before(json!({ "balance": balance }))
            .after(json!({ "paid": b.amount, "method": b.method, "reference": reference, "verification": verification, "balance": balance - b.amount, "status": new_status })),
    )
    .await?;
    tx.commit().await?;
    Ok(Json(json!({ "status": new_status, "balance": balance - b.amount })))
}

#[derive(Deserialize, Serialize)]
struct WriteOffBody {
    reason: String,
}

async fn write_off(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>, Json(b): Json<WriteOffBody>) -> AppResult<Json<Outcome<Value>>> {
    ctx.require("credit.write_off")?;
    if b.reason.trim().is_empty() {
        return Err(bad("A reason is required"));
    }
    let mut tx = state.db.begin().await?;
    let branch = branch_of(&mut tx, &ctx, id).await?;
    let row = load(&mut tx, &ctx, id).await?;
    if !["outstanding", "partially_paid", "overdue"].contains(&row.status.as_str()) {
        return Err(rule("Only open credit can be written off"));
    }
    if workflow::needs_approval(&mut tx, &ctx, "credit.write_off", workflow::Gate::branch(branch).amount(row.balance)).await? {
        let approval = workflow::submit(
            &mut tx,
            &ctx,
            workflow::Request {
                action: "credit.write_off",
                entity_type: "credit_sale",
                entity_id: id,
                branch_id: Some(branch),
                summary: format!("Write off balance owed by {} ({})", row.customer_name, row.receipt_no),
                amount: Some(row.balance),
                payload: json!({ "reason": b.reason.trim() }),
            },
        )
        .await?;
        tx.commit().await?;
        super::approvals::notify_approvers(&state, &ctx, approval).await;
        return Ok(Json(Outcome::pending(approval)));
    }
    apply_write_off(&mut tx, &ctx, id, b.reason.trim(), None).await?;
    tx.commit().await?;
    Ok(Json(Outcome::done(json!({ "status": "written_off" }))))
}

async fn apply_write_off(conn: &mut PgConnection, ctx: &Ctx, id: Uuid, reason: &str, approval_id: Option<Uuid>) -> AppResult<()> {
    let balance: Decimal = sqlx::query_scalar(
        "UPDATE credit_sales SET status='written_off', written_off_at=now(), written_off_by=$2
         WHERE id=$1 AND status IN ('outstanding','partially_paid') AND tenant_id = $3 RETURNING original_amount - amount_paid - adjustments",
    )
    .bind(id)
    .bind(ctx.user_id)
    .bind(ctx.tenant_id)
    .fetch_optional(&mut *conn)
    .await?
    .ok_or_else(|| rule("This credit is no longer open"))?;
    audit::record(
        conn,
        ctx,
        Entry::new("credit", "write_off", "credit_sale", id).after(json!({ "written_off": balance })).approval(approval_id).comments(reason),
    )
    .await
}

pub async fn on_approved(conn: &mut PgConnection, ctx: &Ctx, a: &ApprovalRow) -> AppResult<()> {
    let reason = a.payload["reason"].as_str().unwrap_or("Approved write-off").to_string();
    apply_write_off(conn, ctx, a.entity_id, &reason, Some(a.id)).await
}

async fn remind(State(state): State<AppState>, ctx: Ctx, Path(id): Path<Uuid>) -> AppResult<Json<Value>> {
    ctx.require("credit.view")?;
    let mut conn = state.db.acquire().await?;
    branch_of(&mut conn, &ctx, id).await?;
    let row = load(&mut conn, &ctx, id).await?;
    let business: String = sqlx::query_scalar("SELECT name FROM tenants WHERE id = $1").bind(ctx.tenant_id).fetch_one(&mut *conn).await?;
    let text = format!(
        "Hi {}, this is a friendly reminder from {business}: a balance of KSh {} on receipt {} was due on {}. Thank you! 🙏",
        row.customer_name.split(' ').next().unwrap_or_default(),
        money_str(row.balance),
        row.receipt_no,
        row.due_date.format("%d/%m/%Y")
    );
    let phone = normalize_mobile(&row.customer_mobile)?;
    let sent = if crate::integrations::whatsapp::is_configured(&state) {
        crate::integrations::whatsapp::send_notification(&state, Some(ctx.tenant_id), &phone, &text).await.unwrap_or(false)
    } else {
        false
    };
    Ok(Json(json!({ "sent": sent, "link": crate::integrations::whatsapp::deep_link(&phone, &text), "text": text })))
}

/// Aging buckets of open credit (by days past due).
async fn aging(State(state): State<AppState>, ctx: Ctx, Query(q): Query<ListQuery>) -> AppResult<Json<Value>> {
    ctx.require("credit.view")?;
    let vis = ctx.visibility(&mut *state.db.acquire().await?, "credit", q.branch_id, None).await?;
    let branches = vis.branches;
    let rows: Vec<(String, i64, Decimal)> = sqlx::query_as(
        "SELECT bucket, COUNT(*), COALESCE(SUM(balance),0) FROM (
            SELECT original_amount - amount_paid - adjustments AS balance,
                   CASE WHEN due_date >= $3 THEN 'current'
                        WHEN $3 - due_date <= 30 THEN '1-30'
                        WHEN $3 - due_date <= 60 THEN '31-60'
                        WHEN $3 - due_date <= 90 THEN '61-90'
                        ELSE '90+' END AS bucket
            FROM credit_sales cs WHERE tenant_id = $1 AND branch_id = ANY($2) AND status IN ('outstanding','partially_paid')
              AND ($4::uuid IS NULL OR EXISTS (SELECT 1 FROM sales s WHERE s.id = cs.sale_id AND s.owner_id = $4))) t
         GROUP BY bucket",
    )
    .bind(ctx.tenant_id)
    .bind(&branches)
    .bind(ctx.today())
    .bind(vis.owner)
    .fetch_all(&state.db)
    .await?;
    let order = ["current", "1-30", "31-60", "61-90", "90+"];
    let buckets: Vec<Value> = order
        .iter()
        .map(|b| {
            let (count, amount) = rows.iter().find(|r| r.0 == *b).map(|r| (r.1, r.2)).unwrap_or((0, Decimal::ZERO));
            json!({ "bucket": b, "count": count, "amount": amount })
        })
        .collect();
    Ok(Json(json!({ "buckets": buckets })))
}

#[derive(Deserialize)]
struct StatementQuery {
    from: Option<NaiveDate>,
    to: Option<NaiveDate>,
}

/// Roadmap 124: a customer's credit statement — opening balance, every charge (sale on credit), payment, return /
/// recall and write-off in the period with a running balance, the closing balance and what is still open (due dates).
/// Built from the records themselves, so it always agrees with the customer's balance.
async fn statement(State(state): State<AppState>, ctx: Ctx, Path(customer): Path<Uuid>, Query(q): Query<StatementQuery>) -> AppResult<Json<Value>> {
    ctx.require("credit.view")?;
    let mut conn = state.db.acquire().await?;
    let vis = ctx.visibility(&mut conn, "credit", None, None).await?;
    if vis.owner.is_some() {
        return Err(AppError::Forbidden("A statement shows all of a customer's credit — it needs access beyond your own sales".into()));
    }
    let branches = vis.branches;
    let today = ctx.today();
    let to = q.to.unwrap_or(today).min(today);
    let from = q.from.unwrap_or_else(|| NaiveDate::from_ymd_opt(2000, 1, 1).expect("valid date"));
    if from > to {
        return Err(bad("The period starts after it ends"));
    }
    let who: (String, String) = sqlx::query_as(
        "SELECT TRIM(first_name || ' ' || COALESCE(other_names, '')), mobile FROM customers WHERE id = $1 AND tenant_id = $2",
    )
    .bind(customer)
    .bind(ctx.tenant_id)
    .fetch_optional(&mut *conn)
    .await?
    .ok_or(AppError::NotFound("Customer"))?;
    // Every event on the customer's credit, signed: + owed (a sale on credit), − paid / reduced / written off.
    // (day, recorded, kind, reference, English description, amount, detail: method / return kind, payment reference /
    // the sale a return was for) — the app words each line in the reader's language (roadmap 126).
    let events: Vec<(NaiveDate, DateTime<Utc>, String, String, String, Decimal, String, String)> = sqlx::query_as(
        "WITH cs AS (SELECT c.*, s.receipt_no FROM credit_sales c JOIN sales s ON s.id = c.sale_id
                     WHERE c.tenant_id = $1 AND c.customer_id = $2 AND c.branch_id = ANY($3))
         SELECT business_date, created_at, 'charge', receipt_no, 'Sale on credit', original_amount, '', '' FROM cs
         UNION ALL
         SELECT p.business_date, p.created_at, 'payment', cs.receipt_no,
                'Payment · ' || p.method || CASE WHEN p.reference <> '' THEN ' ' || p.reference ELSE '' END, -p.amount,
                p.method, p.reference
         FROM payments p JOIN cs ON cs.id = p.credit_sale_id WHERE p.amount > 0
         UNION ALL
         SELECT r.business_date, r.created_at, 'return', r.return_no,
                CASE r.kind WHEN 'recall' THEN 'Goods recalled' WHEN 'cancellation' THEN 'Sale cancelled' ELSE 'Goods returned' END
                  || ' · ' || cs.receipt_no, -(r.balance_before - r.balance_after), r.kind, cs.receipt_no
         FROM sale_returns r JOIN cs ON cs.sale_id = r.sale_id
         WHERE r.balance_before IS NOT NULL AND r.balance_after IS NOT NULL AND r.balance_before > r.balance_after
         UNION ALL
         SELECT business_date_of(written_off_at, tenant_id, branch_id), written_off_at, 'write_off', receipt_no, 'Written off',
                -(original_amount - amount_paid - adjustments), '', ''
         FROM cs WHERE status = 'written_off' AND written_off_at IS NOT NULL
         ORDER BY 1, 2",
    )
    .bind(ctx.tenant_id)
    .bind(customer)
    .bind(&branches)
    .fetch_all(&mut *conn)
    .await?;
    let opening: Decimal = events.iter().filter(|e| e.0 < from).map(|e| e.5).sum();
    let mut balance = opening;
    let lines: Vec<Value> = events
        .iter()
        .filter(|e| e.0 >= from && e.0 <= to)
        .map(|(day, _, kind, reference, description, amount, detail, detail_ref)| {
            balance += *amount;
            json!({
                "date": day, "kind": kind, "reference": reference, "description": description,
                "detail": detail, "detail_reference": detail_ref,
                "charge": if *amount > Decimal::ZERO { Some(*amount) } else { None },
                "credit": if *amount < Decimal::ZERO { Some(-*amount) } else { None },
                "balance": round2(balance),
            })
        })
        .collect();
    let open: Vec<Value> = sqlx::query_scalar(
        "SELECT jsonb_build_object('receipt_no', s.receipt_no, 'date', c.business_date, 'due_date', c.due_date,
                'balance', c.original_amount - c.amount_paid - c.adjustments, 'overdue', c.due_date < $4)
         FROM credit_sales c JOIN sales s ON s.id = c.sale_id
         WHERE c.tenant_id = $1 AND c.customer_id = $2 AND c.branch_id = ANY($3)
           AND c.status IN ('outstanding', 'partially_paid') AND c.original_amount - c.amount_paid - c.adjustments > 0
         ORDER BY c.due_date, s.receipt_no",
    )
    .bind(ctx.tenant_id)
    .bind(customer)
    .bind(&branches)
    .bind(today)
    .fetch_all(&mut *conn)
    .await?;
    let (name, phone, currency, timezone, raw): (String, String, String, String, Value) =
        sqlx::query_as("SELECT name, phone, currency, timezone, settings FROM tenants WHERE id = $1").bind(ctx.tenant_id).fetch_one(&mut *conn).await?;
    let s: crate::settings::TenantSettings = serde_json::from_value(raw).unwrap_or_default();
    // The business logo on documents follows Branding (roadmap 113), stored once like a receipt's.
    let logo = if s.branding.keeps(s.branding.documents) { crate::receipts::logo_asset(&mut conn, ctx.tenant_id).await? } else { None };
    Ok(Json(json!({
        "business": { "name": name, "phone": phone, "logo": logo },
        "customer": { "id": customer, "name": who.0, "mobile": who.1 },
        "from": if q.from.is_some() { Some(from) } else { None }, "to": to,
        "currency": currency, "timezone": timezone,
        "opening_balance": round2(opening), "closing_balance": round2(balance),
        "lines": lines, "open": open,
        "generated_at": Utc::now(), "generated_by": ctx.name,
    })))
}

