//! Inventory ledger.
//!
//! Every stock change is a row in `stock_movements`; `Current Stock = Σ movements`.
//! `stock_levels` is a locked projection updated in the same transaction so
//! concurrent sales cannot oversell. Nothing ever writes `on_hand` directly.

use chrono::NaiveDate;
use rust_decimal::Decimal;
use sqlx::PgConnection;
use uuid::Uuid;

use crate::error::{refused, rule, AppResult};

/// Roadmap 206: the refusal when a scanned shared barcode has no units left at the branch.
pub const BARCODE_SHORT_TITLE: &str = "Insufficient stock for this barcode";
/// Roadmap 207: a sale of a product counted by barcode at the branch that does not say which barcode the units carry.
pub const BARCODE_NEEDED_TITLE: &str = "Scan the barcode";
pub const BARCODE_NEEDED: &str = "This product's stock is kept per barcode at this branch — scan the barcode of each unit sold.";

/// Roadmap 208: the refusal when a transfer asks more of a barcode than the source branch holds under it.
pub fn transfer_short(available: i32) -> String {
    match available.max(0) {
        0 => "No stock is available for transfer under this barcode.".to_string(),
        1 => "Only 1 unit is available under this barcode in the source branch.".to_string(),
        n => format!("Only {n} units are available under this barcode in the source branch."),
    }
}

/// Roadmap 207: the refusal when a sale asks more of a barcode than it holds at the branch.
pub fn barcode_short(available: i32) -> String {
    let units = if available == 1 { "1 unit is".to_string() } else { format!("{} units are", available.max(0)) };
    format!("Only {units} available under this barcode in the selected branch. Additional units may be available under other barcodes.")
}

/// Roadmap 207: what one shared barcode can supply at a branch. `counted`: the product was counted by barcode there, so
/// the barcode sells only its own units; otherwise (never counted) it may also sell unassigned units.
#[derive(Debug, Clone, Copy)]
pub struct BarcodeStock {
    pub own: i32,
    pub unassigned: i32,
    pub counted: bool,
}

impl BarcodeStock {
    pub fn available(&self) -> i32 {
        if self.counted { self.own } else { self.own + self.unassigned }
    }
}

/// Roadmap 206: how a movement was spread over barcodes — (barcode, signed quantity); `None` = units not assigned to a
/// barcode. The parts add up to the movement.
pub type Parts = Vec<(Option<String>, i32)>;

#[derive(Debug, Clone, Copy)]
pub struct Level {
    pub on_hand: i32,
    pub reserved: i32,
}

impl Level {
    pub fn available(&self) -> i32 {
        self.on_hand - self.reserved
    }
}

/// Lock (creating if needed) the stock level row for a branch/product.
pub async fn lock(conn: &mut PgConnection, tenant_id: Uuid, branch_id: Uuid, product_id: Uuid) -> AppResult<Level> {
    sqlx::query(
        "INSERT INTO stock_levels (tenant_id, branch_id, product_id) VALUES ($1,$2,$3)
         ON CONFLICT (branch_id, product_id) DO NOTHING",
    )
    .bind(tenant_id)
    .bind(branch_id)
    .bind(product_id)
    .execute(&mut *conn)
    .await?;
    let (on_hand, reserved): (i32, i32) = sqlx::query_as(
        "SELECT on_hand, reserved FROM stock_levels WHERE branch_id = $1 AND product_id = $2 FOR UPDATE",
    )
    .bind(branch_id)
    .bind(product_id)
    .fetch_one(&mut *conn)
    .await?;
    Ok(Level { on_hand, reserved })
}

pub struct Movement<'a> {
    pub branch_id: Uuid,
    pub product_id: Uuid,
    pub stock_item_id: Option<Uuid>,
    pub kind: &'a str,
    /// Signed: positive adds stock, negative removes it.
    pub quantity: i32,
    pub unit_cost: Option<Decimal>,
    pub unit_price: Option<Decimal>,
    pub ref_type: Option<&'a str>,
    pub ref_id: Option<Uuid>,
    pub supplier_id: Option<Uuid>,
    pub notes: &'a str,
    pub occurred_on: Option<NaiveDate>,
    /// Roadmap 115: an earlier effective day (a backdated sale line) — the movement's business date.
    pub effective_date: Option<NaiveDate>,
    /// Roadmap 206: the shared barcode this movement happens under (scanned at the till, received under, returned
    /// under). `None` adds unassigned units, or removes unassigned units first (then the barcodes with the most units).
    pub barcode: Option<&'a str>,
}

impl<'a> Movement<'a> {
    pub fn new(branch_id: Uuid, product_id: Uuid, kind: &'a str, quantity: i32) -> Self {
        Self {
            branch_id,
            product_id,
            stock_item_id: None,
            kind,
            quantity,
            unit_cost: None,
            unit_price: None,
            ref_type: None,
            ref_id: None,
            supplier_id: None,
            notes: "",
            occurred_on: None,
            effective_date: None,
            barcode: None,
        }
    }
    /// Roadmap 206: the shared barcode the units move under.
    pub fn barcode(mut self, code: Option<&'a str>) -> Self {
        self.barcode = code.map(str::trim).filter(|c| !c.is_empty());
        self
    }
    /// Roadmap 115: dated on an earlier day (both its business date and the day it happened).
    pub fn dated(mut self, day: Option<NaiveDate>) -> Self {
        if day.is_some() {
            self.effective_date = day;
            self.occurred_on = day;
        }
        self
    }
    pub fn item(mut self, id: Option<Uuid>) -> Self {
        self.stock_item_id = id;
        self
    }
    pub fn reference(mut self, ref_type: &'a str, ref_id: Uuid) -> Self {
        self.ref_type = Some(ref_type);
        self.ref_id = Some(ref_id);
        self
    }
    pub fn cost(mut self, c: Option<Decimal>) -> Self {
        self.unit_cost = c;
        self
    }
    pub fn price(mut self, p: Option<Decimal>) -> Self {
        self.unit_price = p;
        self
    }
    pub fn notes(mut self, n: &'a str) -> Self {
        self.notes = n;
        self
    }
}

/// How a removal is checked against the stock level.
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Check {
    /// Must not dip into units reserved for orders (counter sales, transfers, write-offs).
    Available,
    /// Consumes a reservation this caller holds (order completion) — checks on_hand only.
    OnHand,
    /// Correction that may take stock negative (stock counts, explicit config).
    None,
}

/// What [`apply_full`] did: the (first) ledger row, the level after, and how the change was spread over barcodes.
pub struct Applied {
    pub id: Uuid,
    pub level: Level,
    pub parts: Parts,
}

/// Apply a movement: lock the level, enforce the check, write the ledger row, update the projection.
pub async fn apply(
    conn: &mut PgConnection,
    tenant_id: Uuid,
    user_id: Option<Uuid>,
    allow_negative: bool,
    check: Check,
    m: Movement<'_>,
) -> AppResult<(Uuid, Level)> {
    let a = apply_full(conn, tenant_id, user_id, allow_negative, check, m).await?;
    Ok((a.id, a.level))
}

/// Roadmap 206: the units of a product at a branch held under barcodes, and those not assigned to any.
pub async fn barcode_split(conn: &mut PgConnection, branch_id: Uuid, product_id: Uuid, on_hand: i32) -> AppResult<(i64, i32)> {
    let held: i64 = sqlx::query_scalar("SELECT COALESCE(SUM(on_hand), 0)::bigint FROM barcode_levels WHERE branch_id = $1 AND product_id = $2")
        .bind(branch_id)
        .bind(product_id)
        .fetch_one(&mut *conn)
        .await?;
    Ok((held, (i64::from(on_hand) - held).max(0) as i32))
}

/// Roadmap 207: the product's stock at the branch has been counted by barcode (strict barcode stock).
pub async fn barcode_counted(conn: &mut PgConnection, branch_id: Uuid, product_id: Uuid) -> AppResult<bool> {
    Ok(sqlx::query_scalar("SELECT EXISTS (SELECT 1 FROM stock_levels WHERE branch_id = $1 AND product_id = $2 AND barcode_counted_at IS NOT NULL)")
        .bind(branch_id)
        .bind(product_id)
        .fetch_one(&mut *conn)
        .await?)
}

/// Roadmap 206/207: units one barcode can supply at a branch — its own balance, plus unassigned units only while the
/// product has not been counted by barcode there (never another barcode's units).
pub async fn barcode_available(conn: &mut PgConnection, branch_id: Uuid, product_id: Uuid, barcode: &str) -> AppResult<BarcodeStock> {
    let (on_hand, counted): (i32, bool) = sqlx::query_as(
        "SELECT COALESCE((SELECT on_hand FROM stock_levels WHERE branch_id = $1 AND product_id = $2), 0),
                EXISTS (SELECT 1 FROM stock_levels WHERE branch_id = $1 AND product_id = $2 AND barcode_counted_at IS NOT NULL)",
    )
    .bind(branch_id)
    .bind(product_id)
    .fetch_one(&mut *conn)
    .await?;
    let own: i32 = sqlx::query_scalar("SELECT COALESCE((SELECT on_hand FROM barcode_levels WHERE branch_id = $1 AND product_id = $2 AND barcode = $3), 0)")
        .bind(branch_id)
        .bind(product_id)
        .bind(barcode)
        .fetch_one(&mut *conn)
        .await?;
    let (_, unassigned) = barcode_split(conn, branch_id, product_id, on_hand).await?;
    Ok(BarcodeStock { own, unassigned, counted })
}

async fn bump(conn: &mut PgConnection, tenant_id: Uuid, branch_id: Uuid, product_id: Uuid, barcode: &str, delta: i32) -> AppResult<()> {
    // A removal updates the existing row (an INSERT would check the negative value before ON CONFLICT).
    if delta < 0 {
        sqlx::query("UPDATE barcode_levels SET on_hand = on_hand + $4, updated_at = now() WHERE branch_id = $1 AND product_id = $2 AND barcode = $3")
            .bind(branch_id)
            .bind(product_id)
            .bind(barcode)
            .bind(delta)
            .execute(&mut *conn)
            .await?;
        return Ok(());
    }
    sqlx::query(
        "INSERT INTO barcode_levels (tenant_id, branch_id, product_id, barcode, on_hand) VALUES ($1, $2, $3, $4, $5)
         ON CONFLICT (branch_id, product_id, barcode) DO UPDATE SET on_hand = barcode_levels.on_hand + EXCLUDED.on_hand, updated_at = now()",
    )
    .bind(tenant_id)
    .bind(branch_id)
    .bind(product_id)
    .bind(barcode)
    .bind(delta)
    .execute(&mut *conn)
    .await?;
    Ok(())
}

/// Roadmap 206: spread a change over barcodes (the stock level row is already locked by the caller). Adding: under the
/// given barcode, else unassigned. Removing under a barcode: its own units, then (only while the product has not been
/// counted by barcode at the branch, roadmap 207) unassigned units — never another barcode's (refused when short, unless
/// negative stock is allowed). Removing without a barcode: unassigned units first, then the barcodes with the most units —
/// except a sale of a product counted by barcode, which must name the barcode (roadmap 207).
async fn spread(conn: &mut PgConnection, tenant_id: Uuid, level: Level, allow_negative: bool, check: Check, m: &Movement<'_>) -> AppResult<Parts> {
    if m.stock_item_id.is_some() {
        return Ok(vec![(None, m.quantity)]);
    }
    if m.quantity > 0 {
        if let Some(code) = m.barcode {
            bump(conn, tenant_id, m.branch_id, m.product_id, code, m.quantity).await?;
        }
        return Ok(vec![(m.barcode.map(str::to_string), m.quantity)]);
    }
    let need = -m.quantity;
    let (_, unassigned) = barcode_split(conn, m.branch_id, m.product_id, level.on_hand).await?;
    let counted = barcode_counted(conn, m.branch_id, m.product_id).await?;
    let enforced = !allow_negative && check != Check::None;
    let mut parts: Parts = Vec::new();
    if let Some(code) = m.barcode {
        let own: i32 = sqlx::query_scalar("SELECT COALESCE((SELECT on_hand FROM barcode_levels WHERE branch_id = $1 AND product_id = $2 AND barcode = $3), 0)")
            .bind(m.branch_id)
            .bind(m.product_id)
            .bind(code)
            .fetch_one(&mut *conn)
            .await?;
        // Roadmap 207: counted by barcode here — a barcode sells only its own units.
        let pool = if counted { own } else { own + unassigned };
        if need > pool && enforced {
            let why = if m.kind == "transfer_out" { transfer_short(pool) } else { barcode_short(pool) };
            return Err(refused(BARCODE_SHORT_TITLE, format!("{why} ({code})")));
        }
        let take = need.min(own);
        if take > 0 {
            bump(conn, tenant_id, m.branch_id, m.product_id, code, -take).await?;
            parts.push((Some(code.to_string()), -take));
        }
        if need > take {
            parts.push((None, -(need - take)));
        }
        return Ok(parts);
    }
    if counted && enforced && m.kind == "sale" && m.stock_item_id.is_none() {
        return Err(refused(BARCODE_NEEDED_TITLE, BARCODE_NEEDED));
    }
    let from_unassigned = need.min(unassigned);
    if from_unassigned > 0 {
        parts.push((None, -from_unassigned));
    }
    let mut rest = need - from_unassigned;
    if rest > 0 {
        let rows: Vec<(String, i32)> = sqlx::query_as(
            "SELECT barcode, on_hand FROM barcode_levels WHERE branch_id = $1 AND product_id = $2 AND on_hand > 0 ORDER BY on_hand DESC, barcode",
        )
        .bind(m.branch_id)
        .bind(m.product_id)
        .fetch_all(&mut *conn)
        .await?;
        for (code, on_hand) in rows {
            if rest == 0 {
                break;
            }
            let take = rest.min(on_hand);
            bump(conn, tenant_id, m.branch_id, m.product_id, &code, -take).await?;
            parts.push((Some(code), -take));
            rest -= take;
        }
        if rest > 0 {
            // Only where negative stock is allowed (checked before): the shortfall is unassigned.
            parts.push((None, -rest));
        }
    }
    Ok(parts)
}

/// [`apply`] with the barcode spread (roadmap 206): one ledger row per barcode part (they add up to the change).
pub async fn apply_full(
    conn: &mut PgConnection,
    tenant_id: Uuid,
    user_id: Option<Uuid>,
    allow_negative: bool,
    check: Check,
    m: Movement<'_>,
) -> AppResult<Applied> {
    let level = lock(conn, tenant_id, m.branch_id, m.product_id).await?;
    if m.quantity < 0 && !allow_negative {
        let need = -m.quantity;
        let have = match check {
            Check::Available => level.available(),
            Check::OnHand => level.on_hand,
            Check::None => i32::MAX,
        };
        if have < need {
            let name: String = sqlx::query_scalar("SELECT name FROM products WHERE id = $1")
                .bind(m.product_id)
                .fetch_one(&mut *conn)
                .await?;
            return Err(rule(format!("Not enough stock for {name}: {} available, {need} needed", have.max(0))));
        }
    }

    let parts = spread(conn, tenant_id, level, allow_negative, check, &m).await?;
    let mut first: Option<Uuid> = None;
    for (code, qty) in &parts {
        let id: Uuid = sqlx::query_scalar(
            "INSERT INTO stock_movements (tenant_id, branch_id, product_id, stock_item_id, kind, quantity, unit_cost,
                                          unit_price, ref_type, ref_id, supplier_id, notes, user_id, occurred_on, effective_date, barcode)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13, COALESCE($14, CURRENT_DATE), $15, $16)
             RETURNING id",
        )
        .bind(tenant_id)
        .bind(m.branch_id)
        .bind(m.product_id)
        .bind(m.stock_item_id)
        .bind(m.kind)
        .bind(qty)
        .bind(m.unit_cost)
        .bind(m.unit_price)
        .bind(m.ref_type)
        .bind(m.ref_id)
        .bind(m.supplier_id)
        .bind(m.notes)
        .bind(user_id)
        .bind(m.occurred_on)
        .bind(m.effective_date)
        .bind(code)
        .fetch_one(&mut *conn)
        .await?;
        first.get_or_insert(id);
    }
    let id = first.expect("a movement has at least one part");

    let after: (i32, i32) = sqlx::query_as(
        "UPDATE stock_levels SET on_hand = on_hand + $3, updated_at = now()
         WHERE branch_id = $1 AND product_id = $2 RETURNING on_hand, reserved",
    )
    .bind(m.branch_id)
    .bind(m.product_id)
    .bind(m.quantity)
    .fetch_one(&mut *conn)
    .await?;

    Ok(Applied { id, level: Level { on_hand: after.0, reserved: after.1 }, parts })
}

/// Roadmap 206: remember which barcodes left for a sale line or a transfer (the removal's barcode parts).
pub async fn record_allocation(conn: &mut PgConnection, tenant_id: Uuid, ref_type: &str, ref_id: Uuid, sale_item_id: Option<Uuid>, product_id: Uuid, parts: &Parts) -> AppResult<()> {
    for (code, qty) in parts {
        if let (Some(code), true) = (code, *qty < 0) {
            sqlx::query(
                "INSERT INTO stock_barcode_allocations (tenant_id, ref_type, ref_id, sale_item_id, product_id, barcode, quantity) VALUES ($1, $2, $3, $4, $5, $6, $7)",
            )
            .bind(tenant_id)
            .bind(ref_type)
            .bind(ref_id)
            .bind(sale_item_id)
            .bind(product_id)
            .bind(code)
            .bind(-qty)
            .execute(&mut *conn)
            .await?;
        }
    }
    Ok(())
}

/// Roadmap 206: the barcodes `qty` units coming back from a sale or a transfer return under — those that left for it
/// (the line's own first when `sale_item_id` is given), each once; anything beyond is unassigned.
pub async fn take_back(conn: &mut PgConnection, tenant_id: Uuid, ref_type: &str, ref_id: Uuid, sale_item_id: Option<Uuid>, product_id: Uuid, qty: i32) -> AppResult<Parts> {
    let rows: Vec<(Uuid, String, i32)> = sqlx::query_as(
        "SELECT id, barcode, quantity - returned FROM stock_barcode_allocations
          WHERE tenant_id = $1 AND ref_type = $2 AND ref_id = $3 AND product_id = $4 AND returned < quantity
          ORDER BY (sale_item_id IS NOT DISTINCT FROM $5) DESC, created_at DESC
          FOR UPDATE",
    )
    .bind(tenant_id)
    .bind(ref_type)
    .bind(ref_id)
    .bind(product_id)
    .bind(sale_item_id)
    .fetch_all(&mut *conn)
    .await?;
    let mut rest = qty;
    let mut parts: Parts = Vec::new();
    for (id, code, left) in rows {
        if rest == 0 {
            break;
        }
        let n = rest.min(left);
        sqlx::query("UPDATE stock_barcode_allocations SET returned = returned + $2 WHERE id = $1").bind(id).bind(n).execute(&mut *conn).await?;
        match parts.iter_mut().find(|(c, _)| c.as_deref() == Some(code.as_str())) {
            Some((_, q)) => *q += n,
            None => parts.push((Some(code), n)),
        }
        rest -= n;
    }
    if rest > 0 {
        parts.push((None, rest));
    }
    Ok(parts)
}

/// Hold units for a confirmed order (Physical − Reserved = Available-to-Sell).
pub async fn reserve(conn: &mut PgConnection, tenant_id: Uuid, branch_id: Uuid, product_id: Uuid, qty: i32, allow_negative: bool) -> AppResult<()> {
    let level = lock(conn, tenant_id, branch_id, product_id).await?;
    if !allow_negative && level.available() < qty {
        let name: String = sqlx::query_scalar("SELECT name FROM products WHERE id = $1")
            .bind(product_id)
            .fetch_one(&mut *conn)
            .await?;
        return Err(rule(format!("Cannot reserve {qty} × {name}: only {} available", level.available().max(0))));
    }
    sqlx::query("UPDATE stock_levels SET reserved = reserved + $3, updated_at = now() WHERE branch_id = $1 AND product_id = $2")
        .bind(branch_id)
        .bind(product_id)
        .bind(qty)
        .execute(&mut *conn)
        .await?;
    Ok(())
}

pub async fn release(conn: &mut PgConnection, tenant_id: Uuid, branch_id: Uuid, product_id: Uuid, qty: i32) -> AppResult<()> {
    lock(conn, tenant_id, branch_id, product_id).await?;
    sqlx::query(
        "UPDATE stock_levels SET reserved = GREATEST(reserved - $3, 0), updated_at = now()
         WHERE branch_id = $1 AND product_id = $2",
    )
    .bind(branch_id)
    .bind(product_id)
    .bind(qty)
    .execute(&mut *conn)
    .await?;
    Ok(())
}

/// Product must be active and sellable in this branch.
/// Roadmap 197: stock arriving at a branch (received or transferred in) makes the product available there, if it was
/// limited to other branches. Returns whether the branch was added.
pub async fn make_available(conn: &mut PgConnection, tenant_id: Uuid, product_id: Uuid, branch_id: Uuid) -> AppResult<bool> {
    Ok(sqlx::query(
        "INSERT INTO product_branches (product_id, branch_id)
         SELECT p.id, $2 FROM products p WHERE p.id = $1 AND p.tenant_id = $3 AND NOT p.all_branches
         ON CONFLICT DO NOTHING",
    )
    .bind(product_id)
    .bind(branch_id)
    .bind(tenant_id)
    .execute(&mut *conn)
    .await?
    .rows_affected()
        > 0)
}

pub async fn ensure_product_in_branch(conn: &mut PgConnection, tenant_id: Uuid, product_id: Uuid, branch_id: Uuid) -> AppResult<()> {
    let ok: Option<bool> = sqlx::query_scalar(
        "SELECT p.all_branches OR EXISTS (SELECT 1 FROM product_branches pb WHERE pb.product_id = p.id AND pb.branch_id = $3)
         FROM products p WHERE p.id = $1 AND p.tenant_id = $2",
    )
    .bind(product_id)
    .bind(tenant_id)
    .bind(branch_id)
    .fetch_optional(&mut *conn)
    .await?;
    match ok {
        None => Err(crate::error::AppError::NotFound("Product")),
        Some(false) => Err(rule("This product is not available in the selected branch")),
        Some(true) => Ok(()),
    }
}

/// Roadmap 206: a stock take that counted units per barcode — the product's level becomes `total` and each barcode at
/// the branch becomes its counted units (barcodes not counted become 0); the rest of `total` is unassigned. One ledger
/// row per barcode (and for unassigned units) whose balance changes; the rows add up to the product's change.
#[allow(clippy::too_many_arguments)]
pub async fn set_counts(
    conn: &mut PgConnection,
    tenant_id: Uuid,
    user_id: Option<Uuid>,
    branch_id: Uuid,
    product_id: Uuid,
    kind: &str,
    ref_type: &str,
    ref_id: Uuid,
    notes: &str,
    total: i32,
    counts: &std::collections::BTreeMap<String, i32>,
) -> AppResult<Level> {
    let level = lock(conn, tenant_id, branch_id, product_id).await?;
    let counted: i32 = counts.values().sum();
    if counts.values().any(|n| *n < 0) || counted > total {
        return Err(rule("The units counted per barcode cannot exceed the total counted"));
    }
    // Roadmap 207: from now on this product's stock here is kept strictly per barcode.
    sqlx::query("UPDATE stock_levels SET barcode_counted_at = now() WHERE branch_id = $1 AND product_id = $2")
        .bind(branch_id)
        .bind(product_id)
        .execute(&mut *conn)
        .await?;
    let current: Vec<(String, i32)> = sqlx::query_as("SELECT barcode, on_hand FROM barcode_levels WHERE branch_id = $1 AND product_id = $2")
        .bind(branch_id)
        .bind(product_id)
        .fetch_all(&mut *conn)
        .await?;
    let held: i32 = current.iter().map(|(_, n)| *n).sum();
    let mut changes: Parts = Vec::new();
    let mut codes: Vec<&String> = current.iter().map(|(c, _)| c).chain(counts.keys()).collect();
    codes.sort();
    codes.dedup();
    for code in codes {
        let now = current.iter().find(|(c, _)| c == code).map_or(0, |(_, n)| *n);
        let target = counts.get(code).copied().unwrap_or(0);
        if target != now {
            bump(conn, tenant_id, branch_id, product_id, code, target - now).await?;
            changes.push((Some(code.clone()), target - now));
        }
    }
    let unassigned_change = (total - counted) - (level.on_hand - held);
    if unassigned_change != 0 {
        changes.push((None, unassigned_change));
    }
    for (code, qty) in &changes {
        sqlx::query(
            "INSERT INTO stock_movements (tenant_id, branch_id, product_id, kind, quantity, ref_type, ref_id, notes, user_id, barcode)
             VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)",
        )
        .bind(tenant_id)
        .bind(branch_id)
        .bind(product_id)
        .bind(kind)
        .bind(qty)
        .bind(ref_type)
        .bind(ref_id)
        .bind(notes)
        .bind(user_id)
        .bind(code)
        .execute(&mut *conn)
        .await?;
    }
    let after: (i32, i32) = sqlx::query_as("UPDATE stock_levels SET on_hand = $3, updated_at = now() WHERE branch_id = $1 AND product_id = $2 RETURNING on_hand, reserved")
        .bind(branch_id)
        .bind(product_id)
        .bind(total)
        .fetch_one(&mut *conn)
        .await?;
    Ok(Level { on_hand: after.0, reserved: after.1 })
}

/// Roadmap 206: a barcode no longer identifies this product's units (removed from the product, replaced as its main
/// barcode, or the product switched to individually tracked items) — the units held under it at every branch become
/// unassigned. Two ledger rows per branch (out of the barcode, into unassigned) keep the product's stock unchanged and
/// the barcode history complete. `code = None`: every barcode of the product.
pub async fn release_barcodes(conn: &mut PgConnection, tenant_id: Uuid, user_id: Option<Uuid>, product_id: Uuid, code: Option<&str>, notes: &str) -> AppResult<i32> {
    let rows: Vec<(Uuid, String, i32)> = sqlx::query_as(
        "SELECT branch_id, barcode, on_hand FROM barcode_levels WHERE tenant_id = $1 AND product_id = $2 AND ($3::text IS NULL OR barcode = $3) AND on_hand > 0",
    )
    .bind(tenant_id)
    .bind(product_id)
    .bind(code)
    .fetch_all(&mut *conn)
    .await?;
    let mut moved = 0;
    for (branch_id, barcode, n) in rows {
        lock(conn, tenant_id, branch_id, product_id).await?;
        bump(conn, tenant_id, branch_id, product_id, &barcode, -n).await?;
        for (c, q) in [(Some(barcode.as_str()), -n), (None, n)] {
            sqlx::query(
                "INSERT INTO stock_movements (tenant_id, branch_id, product_id, kind, quantity, ref_type, ref_id, notes, user_id, barcode)
                 VALUES ($1,$2,$3,'adjustment',$4,'product',$3,$5,$6,$7)",
            )
            .bind(tenant_id)
            .bind(branch_id)
            .bind(product_id)
            .bind(q)
            .bind(notes)
            .bind(user_id)
            .bind(c)
            .execute(&mut *conn)
            .await?;
        }
        moved += n;
    }
    Ok(moved)
}

/// Roadmap 207: the product's shared barcodes (its main barcode, then its extra ones).
pub async fn product_codes(conn: &mut PgConnection, tenant_id: Uuid, product_id: Uuid) -> AppResult<Vec<String>> {
    Ok(sqlx::query_scalar(
        "SELECT barcode FROM (SELECT barcode, 0 AS o FROM products WHERE id = $2 AND tenant_id = $1 AND barcode IS NOT NULL
                              UNION ALL SELECT barcode, 1 FROM product_barcodes WHERE tenant_id = $1 AND product_id = $2) c
          GROUP BY barcode ORDER BY MIN(o), barcode",
    )
    .bind(tenant_id)
    .bind(product_id)
    .fetch_all(&mut *conn)
    .await?)
}
