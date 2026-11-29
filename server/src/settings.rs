//! Tenant configuration (Settings area). Stored as JSON on `tenants.settings`;
//! every field has a default so older rows keep working when fields are added.

use rust_decimal::Decimal;
use serde::{Deserialize, Serialize};
use sqlx::PgConnection;
use uuid::Uuid;

use crate::error::AppResult;

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
#[serde(default)]
pub struct TenantSettings {
    pub product: ProductSettings,
    pub stock: StockSettings,
    pub sales: SalesSettings,
    pub orders: OrderSettings,
    pub customers: CustomerSettings,
    pub loyalty: LoyaltySettings,
    pub expenses: ExpenseSettings,
    pub reports: ReportSettings,
    pub notifications: NotificationSettings,
    pub workspace: WorkspaceSettings,
    /// Roadmap 108: user experience — the page people land on after signing in (and picking their branch).
    pub experience: ExperienceSettings,
    /// Roadmap 112: partial white labelling — where the business logo replaces S'Shop's.
    pub branding: BrandingSettings,
    /// Roadmap 121: closing the books.
    pub books: BooksSettings,
    /// Roadmap 71: changed only through Settings → Support access (administrators), never through the settings form.
    pub security: SecuritySettings,
}

/// Roadmap 112: tenant partial white labelling. Off: S'Shop branding exactly as before. On: the business logo in the
/// places switched on (the platform owner's administration is always S'Shop).
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct BrandingSettings {
    pub enabled: bool,
    /// The icon above the sign-in form / Quick PIN pad (where the business is known from trusted context).
    pub login: bool,
    /// Also the large marketing logo — only on the business's own sign-in address.
    pub login_marketing: bool,
    pub sidebar: bool,
    pub dashboard: bool,
    pub pos: bool,
    pub documents: bool,
    pub customer: bool,
    pub website: bool,
    /// Advanced: browser tab icon and installed-app icon.
    pub favicon: bool,
}
impl Default for BrandingSettings {
    fn default() -> Self {
        Self {
            enabled: false,
            login: true,
            login_marketing: false,
            sidebar: true,
            dashboard: true,
            pos: true,
            documents: true,
            customer: true,
            website: true,
            favicon: false,
        }
    }
}

/// Roadmap 121: closing the books — nothing dated on or before `closed_until` may be recorded, changed or cancelled
/// (backdated sales and their lines, stock received, expenses). Onboarding history keeps its own cut-over.
#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct BooksSettings {
    pub closed_until: Option<chrono::NaiveDate>,
}
impl BooksSettings {
    /// Refuses a record dated in the closed period.
    pub fn check(&self, day: chrono::NaiveDate, what: &str) -> Result<(), crate::error::AppError> {
        match self.closed_until {
            Some(closed) if day <= closed => Err(crate::error::refused(
                "Books closed",
                format!("The books are closed up to {} — {what} cannot be dated on or before that day.", closed.format("%-d %b %Y")),
            )),
            _ => Ok(()),
        }
    }
}

impl BrandingSettings {
    /// Roadmap 113: places that showed the business logo before roadmap 112 (sidebar, receipts, customer pages,
    /// website) keep it while branding is off; with branding on, their switch decides.
    pub fn keeps(&self, on: bool) -> bool {
        !self.enabled || on
    }
    /// New places (sign-in, dashboard, POS header, favicon, customer emails) show it only with branding on.
    pub fn shows(&self, on: bool) -> bool {
        self.enabled && on
    }
}

/// SQL (boolean) for [`BrandingSettings::keeps`]: tenant `alias` has a logo and keeps it in `place` (a constant).
pub fn logo_kept_sql(alias: &str, place: &'static str) -> String {
    format!(
        "({alias}.logo IS NOT NULL AND (COALESCE(({alias}.settings->'branding'->>'enabled')::boolean, false) = false
          OR COALESCE(({alias}.settings->'branding'->>'{place}')::boolean, true)))"
    )
}

/// The business logo's address, versioned by its fingerprint so a new logo is never shown from an old copy.
pub fn logo_url(slug: &str, etag: Option<&str>) -> String {
    match etag {
        Some(v) if !v.is_empty() => format!("/api/public/{slug}/logo?v={v}"),
        _ => format!("/api/public/{slug}/logo"),
    }
}

/// Pages a person may land on after signing in (each is still subject to the person's permissions in the app).
pub const LANDING_PAGES: &[&str] = &["/", "/my", "/pos", "/sales", "/credit", "/orders", "/products", "/stock", "/transfers", "/customers", "/loyalty", "/expenses", "/reports", "/leaderboards"];

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct ExperienceSettings {
    /// Business default landing page ("/" = Dashboard).
    pub landing: String,
}
impl Default for ExperienceSettings {
    fn default() -> Self {
        Self { landing: "/".into() }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct SecuritySettings {
    /// Platform support access: `notify` (support may enter; administrators are told) | `approval` (asked first).
    pub support_access: String,
    /// Roadmap 83: Quick Login PIN for this business (within the platform's rules).
    pub quick_pin: QuickPinPolicy,
    /// Roadmap 87: automatic logout after inactivity. `None` until the business chooses (the platform's default
    /// applies); saving other settings must never write a timeout nobody chose.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub session: Option<crate::sessions::SessionPolicy>,
    /// Roadmap 150: a verified Tenant Administrator may approve their own request when they are among the step's
    /// approvers (roadmap 205: every approval type, and later levels they already decided). On unless the business
    /// switches it off for strict separation of duties.
    pub admin_self_approval: bool,
}
impl Default for SecuritySettings {
    fn default() -> Self {
        Self { support_access: "notify".into(), quick_pin: QuickPinPolicy::default(), session: None, admin_self_approval: true }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct QuickPinPolicy {
    pub enabled: bool,
    /// Roles whose people may use a Quick PIN or biometric sign-in (empty = every role).
    pub role_ids: Vec<uuid::Uuid>,
    /// Roadmap 132: Face ID & biometric sign-in (passkeys), independent of the Quick PIN.
    pub passkeys: bool,
}
impl Default for QuickPinPolicy {
    fn default() -> Self {
        Self { enabled: true, role_ids: Vec::new(), passkeys: true }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct ProductSettings {
    pub max_photos: u8,
    pub auto_code_prefix: String,
    /// Roadmap 109: Inventory → Products shows each product's primary photo as a small thumbnail.
    pub list_show_images: bool,
    /// Prices in the product list (independent of the public website's price settings).
    pub list_show_prices: bool,
    /// Roadmap 168: Allow Shared Barcodes Across Multiple Items — the tracking a new product gets when none is chosen:
    /// on, one barcode for all its units (quantities); off, each unit its own barcode. Existing products keep theirs.
    pub shared_barcodes: bool,
    /// Roadmap 174: Allow Multiple Barcodes per Product — a shared-barcode product may gain more barcodes than its main one.
    /// Off: no new extra barcodes; the ones already given keep working until reviewed (never deleted by this switch).
    pub multiple_barcodes: bool,
    /// Roadmap 204: Product Name Appearance in the back office — `auto` (the full name, wrapping as needed) or a limit of
    /// `1`, `2` or `3` lines (the full name on hover / tap). The public website keeps its own card settings.
    pub name_lines: String,
}
impl Default for ProductSettings {
    fn default() -> Self {
        Self { max_photos: 5, auto_code_prefix: "PRD".into(), list_show_images: false, list_show_prices: true, shared_barcodes: true, multiple_barcodes: true, name_lines: "auto".into() }
    }
}

/// Roadmap 110: top-selling products first in Record Sale, with Gold / Silver / Bronze stars.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct TopSelling {
    pub enabled: bool,
    /// "quantity" (units sold, default) | "value" (net sales value) | "sales" (number of completed sales)
    pub metric: String,
    /// "today" | "week" (Monday start, default) | "month" — in the business's time zone
    pub period: String,
}
impl Default for TopSelling {
    fn default() -> Self {
        Self { enabled: true, metric: "quantity".into(), period: "week".into() }
    }
}

/// Roadmap 109: how Record Sale lists products.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct PosDisplay {
    /// "compact" (the original cards) | "image" (picture cards) | "list" (rows with a small picture)
    pub style: String,
    pub show_images: bool,
    /// Columns on tablets and on desktops — never more than the space beside the cart allows.
    pub tablet_columns: u8,
    pub desktop_columns: u8,
    /// Price labels on the product cards (the cart, totals and payment always show amounts).
    pub show_prices: bool,
    /// Roadmap 114: "100 left" on the cards. Off hides the number only — out of stock still shows and is never sold.
    pub show_stock: bool,
    /// Roadmap 114: products with a primary photo before those without (after top sellers and sellable products).
    pub images_first: bool,
}
impl Default for PosDisplay {
    fn default() -> Self {
        Self { style: "compact".into(), show_images: false, tablet_columns: 2, desktop_columns: 4, show_prices: true, show_stock: true, images_first: true }
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum BarcodeRequirement {
    Required,
    Optional,
    Disabled,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum QuantityEntry {
    Editable,
    Locked,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Valuation {
    Cost,
    Selling,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct StockSettings {
    /// `disabled` = barcode management off; `required` = a barcode is required at stock-in; `optional` otherwise.
    pub barcode_requirement: BarcodeRequirement,
    /// Roadmap 98: barcodes may be typed or pasted (handheld scanners always work); camera scanning offered;
    /// products with a barcode are counted by scanning or entering it during a stock take.
    pub manual_barcode_entry: bool,
    pub camera_scanning: bool,
    pub require_barcode_stocktake: bool,
    /// Roadmap 164: stock takes may be started (all branches of the business). Off keeps every past count and every
    /// count waiting for approval; only new stock takes are refused.
    pub stock_taking: bool,
    pub quantity_entry: QuantityEntry,
    pub capture_cost: bool,
    pub valuation: Valuation,
    pub low_stock_threshold: i32,
    pub allow_negative: bool,
    /// When true, transfers sit "in transit" until the destination confirms receipt.
    pub transfer_receipt_control: bool,
    /// Roadmap 133/135: S'Shop generates the seven-digit barcodes of individually tracked items when receiving.
    pub generate_item_barcodes: bool,
    /// Roadmap 135: every newly attached label is scanned before a receipt of individually tracked items completes.
    pub require_label_verification: bool,
    /// Roadmap 134/138: the barcode sticker and the label printer.
    pub labels: LabelSettings,
    /// Roadmap 203: Stock Receiving Controls (receipts waiting for approval).
    pub receiving: ReceivingControls,
}

/// Roadmap 203: how stock receiving treats receipts still waiting for approval. Whatever the settings, a unique item
/// barcode already in a waiting receipt and a delivery already waiting under the same delivery note are refused.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct ReceivingControls {
    /// Check pending stock receiving requests (show them while receiving).
    pub check_pending: bool,
    /// Block duplicate pending submissions (same branch, product, quantity and barcodes).
    pub block_duplicates: bool,
    /// Block additional receiving for products pending approval in the same branch.
    pub block_pending_product: bool,
    /// Allow users to notify the assigned approvers.
    pub notify_approvers: bool,
}
impl Default for ReceivingControls {
    fn default() -> Self {
        Self { check_pending: true, block_duplicates: true, block_pending_product: false, notify_approvers: true }
    }
}

/// Roadmap 134/138: the standard barcode sticker size and how labels reach the printer.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct LabelSettings {
    /// Sticker size in millimetres (40×25, 50×30, 60×40 or custom, 25–100 × 15–80).
    pub width_mm: u16,
    pub height_mm: u16,
    /// system (browser / system print dialog, PDF, PNG) · zpl (Zebra-language printers) · tspl (TSC-language printers)
    pub printer: String,
}
impl Default for LabelSettings {
    fn default() -> Self {
        Self { width_mm: 50, height_mm: 30, printer: "system".into() }
    }
}
impl Default for StockSettings {
    fn default() -> Self {
        Self {
            barcode_requirement: BarcodeRequirement::Optional,
            manual_barcode_entry: true,
            camera_scanning: true,
            require_barcode_stocktake: false,
            stock_taking: true,
            quantity_entry: QuantityEntry::Editable,
            capture_cost: true,
            valuation: Valuation::Cost,
            low_stock_threshold: 3,
            allow_negative: false,
            transfer_receipt_control: true,
            generate_item_barcodes: true,
            require_label_verification: false,
            labels: LabelSettings::default(),
            receiving: ReceivingControls::default(),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct PaymentMethod {
    pub key: String,
    pub label: String,
    pub enabled: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct SalesSettings {
    pub quantity_entry: QuantityEntry,
    pub require_barcode_clearance: bool,
    /// Roadmap 137: barcodes of barcode-controlled items may be typed at the till (off: they must be scanned).
    pub manual_barcode_entry: bool,
    pub payment_methods: Vec<PaymentMethod>,
    /// Allow cashiers to confirm M-Pesa by typing the transaction code.
    pub mpesa_manual_confirmation: bool,
    pub credit_enabled: bool,
    pub credit_default_days: i64,
    /// Roadmap 179: a new credit sale holds one physical item (its own receipt, balance and settlement).
    pub credit_single_item: bool,
    pub receipt_footer: String,
    /// Receipt configuration (roadmap 66). The structure is fixed; these choose what it shows.
    pub receipt: ReceiptSettings,
    /// Roadmap 109: Record Sale product display.
    pub pos: PosDisplay,
    /// Roadmap 110: product performance ranking on Record Sale.
    pub top_selling: TopSelling,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct ReceiptSettings {
    pub show_logo: bool,
    pub show_branch: bool,
    pub show_contact: bool,
    pub show_customer: bool,
    pub show_salesperson: bool,
    pub show_loyalty: bool,
    pub show_payment_ref: bool,
    /// sans | thermal
    pub font: String,
}

impl Default for ReceiptSettings {
    fn default() -> Self {
        Self {
            show_logo: true,
            show_branch: true,
            show_contact: true,
            show_customer: true,
            show_salesperson: true,
            show_loyalty: true,
            show_payment_ref: true,
            font: "sans".into(),
        }
    }
}
impl Default for PaymentMethod {
    fn default() -> Self {
        Self { key: String::new(), label: String::new(), enabled: true }
    }
}
impl Default for SalesSettings {
    fn default() -> Self {
        Self {
            quantity_entry: QuantityEntry::Editable,
            require_barcode_clearance: false,
            manual_barcode_entry: false,
            payment_methods: vec![
                PaymentMethod { key: "mpesa".into(), label: "M-Pesa".into(), enabled: true },
                PaymentMethod { key: "cash".into(), label: "Cash".into(), enabled: true },
                PaymentMethod { key: "credit".into(), label: "Credit Sale".into(), enabled: true },
            ],
            mpesa_manual_confirmation: true,
            credit_enabled: true,
            credit_default_days: 30,
            credit_single_item: true,
            receipt_footer: "Thank you for shopping with us!".into(),
            receipt: ReceiptSettings::default(),
            pos: PosDisplay::default(),
            top_selling: TopSelling::default(),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct OrderSettings {
    pub portal_enabled: bool,
    pub default_branch_id: Option<Uuid>,
    /// Confirmed orders hold stock so the counter cannot sell the same units.
    pub reserve_stock: bool,
    /// "delivered" or "completed" — the status at which an order becomes a sale.
    pub sale_on_status: String,
    /// Verify customers with a one-time code (sent over WhatsApp) before showing orders.
    pub verify_with_otp: bool,
    /// Roadmap 181: false = *Show in-stock products only* (default) on the website and the ordering link.
    pub show_out_of_stock: bool,
    /// Roadmap 181: customers cannot put more in the cart than is available (checkout always checks stock again).
    pub limit_cart_to_stock: bool,
    /// Roadmap 181: show the number available ("3 units available") instead of only In stock / Out of stock.
    pub show_stock_quantity: bool,
    /// Show product prices on the customer ordering link (staff screens always show them).
    pub show_prices: bool,
    pub notify_customer_whatsapp: bool,
    /// Order status names and which optional steps the business uses.
    pub statuses: Vec<OrderStatus>,
}

/// Every order status with its default label and whether a business may switch it off.
pub const ORDER_STATUSES: &[(&str, &str, bool)] = &[
    ("new", "Order received", false),
    ("confirmed", "Confirmed", false),
    ("preparing", "Being prepared", true),
    ("dispatched", "Ready / dispatched", true),
    ("on_delivery", "On delivery", true),
    ("delivered", "Delivered", false),
    ("completed", "Completed", true),
    ("cancelled", "Cancelled", false),
    ("rejected", "Rejected", false),
    ("returned", "Returned", false),
];

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct OrderStatus {
    pub key: String,
    pub label: String,
    pub enabled: bool,
}
impl Default for OrderStatus {
    fn default() -> Self {
        Self { key: String::new(), label: String::new(), enabled: true }
    }
}

impl Default for OrderSettings {
    fn default() -> Self {
        Self {
            portal_enabled: true,
            default_branch_id: None,
            reserve_stock: true,
            sale_on_status: "delivered".into(),
            verify_with_otp: false,
            show_out_of_stock: false,
            limit_cart_to_stock: true,
            show_stock_quantity: false,
            show_prices: true,
            notify_customer_whatsapp: true,
            statuses: ORDER_STATUSES
                .iter()
                .map(|(k, l, _)| OrderStatus { key: k.to_string(), label: l.to_string(), enabled: true })
                .collect(),
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
#[serde(default)]
pub struct CustomerSettings {
    pub require_email: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct Tier {
    pub name: String,
    pub min_spend: Decimal,
}
impl Default for Tier {
    fn default() -> Self {
        Self { name: String::new(), min_spend: Decimal::ZERO }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct LoyaltySettings {
    pub enabled: bool,
    /// Spend per block of points (legacy "threshold"): every `threshold` spent earns `points_per` points.
    pub threshold: Decimal,
    pub points_per: i64,
    pub min_spend: Decimal,
    /// Monetary value of one point when redeemed.
    pub point_value: Decimal,
    pub redemption_enabled: bool,
    pub min_redemption_points: i64,
    /// Percentage of a referred customer's earned points credited to the referrer (legacy: 50%).
    pub referral_bonus_percent: i64,
    /// 0 = points never expire
    pub expiry_days: i64,
    pub tiers: Vec<Tier>,
    pub award_winners: usize,
    pub show_on_portal: bool,
    pub show_value_on_portal: bool,
    /// Roadmap 106: points are earned on the net payable amount (after discounts, default) or the gross amount.
    pub earn_base: String,
    /// The part of a sale paid with redeemed points earns points too (off by default: never reward a reward).
    pub earn_on_redeemed: bool,
    /// Points rounding: "down" (default) or "nearest".
    pub rounding: String,
    /// Redemption window, opened / closed by hand, optionally within scheduled dates (business time zone, UTC stored).
    pub redemption_window_open: bool,
    pub redemption_opens_at: Option<chrono::DateTime<chrono::Utc>>,
    pub redemption_closes_at: Option<chrono::DateTime<chrono::Utc>>,
    /// At most this % of a sale's net value may be paid with points — never above MAX_REDEMPTION_PERCENT.
    pub max_redemption_percent: i64,
    /// Redeeming points at the counter needs a supervisor (email + PIN).
    pub redemption_needs_approval: bool,
}

/// The hard ceiling on paying a sale with points, whatever the settings say.
pub const MAX_REDEMPTION_PERCENT: i64 = 50;

impl LoyaltySettings {
    /// Can points be redeemed right now? `Err` says why not.
    pub fn redemption_open(&self, now: chrono::DateTime<chrono::Utc>) -> Result<(), String> {
        if !self.enabled || !self.redemption_enabled {
            return Err("Points redemption is turned off".into());
        }
        if !self.redemption_window_open {
            return Err("The points redemption window is closed".into());
        }
        if self.redemption_opens_at.is_some_and(|t| now < t) {
            return Err("The points redemption window has not opened yet".into());
        }
        if self.redemption_closes_at.is_some_and(|t| now >= t) {
            return Err("The points redemption window has closed".into());
        }
        Ok(())
    }

    /// The share of a sale points may pay (0–50 %).
    pub fn redemption_percent(&self) -> i64 {
        self.max_redemption_percent.clamp(0, MAX_REDEMPTION_PERCENT)
    }
}

impl Default for LoyaltySettings {
    fn default() -> Self {
        Self {
            enabled: true,
            threshold: Decimal::new(500, 0),
            points_per: 1,
            min_spend: Decimal::ZERO,
            point_value: Decimal::ONE,
            redemption_enabled: true,
            min_redemption_points: 100,
            referral_bonus_percent: 50,
            expiry_days: 0,
            tiers: vec![
                Tier { name: "Bronze".into(), min_spend: Decimal::new(20_000, 0) },
                Tier { name: "Silver".into(), min_spend: Decimal::new(50_000, 0) },
                Tier { name: "Gold".into(), min_spend: Decimal::new(100_000, 0) },
            ],
            award_winners: 5,
            show_on_portal: true,
            show_value_on_portal: true,
            earn_base: "net".into(),
            earn_on_redeemed: false,
            rounding: "down".into(),
            redemption_window_open: true,
            redemption_opens_at: None,
            redemption_closes_at: None,
            max_redemption_percent: MAX_REDEMPTION_PERCENT,
            redemption_needs_approval: false,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct ExpenseSettings {
    pub require_attachment: bool,
    pub require_description: bool,
}
impl Default for ExpenseSettings {
    fn default() -> Self {
        Self { require_attachment: false, require_description: true }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct ReportSettings {
    /// Hide cost/profit columns from users without `sales.view_financials`.
    pub hide_financials_without_permission: bool,
    pub medals: MedalSettings,
}
impl Default for ReportSettings {
    fn default() -> Self {
        Self { hide_financials_without_permission: true, medals: MedalSettings::default() }
    }
}

/// How dashboard leaderboards (products, staff) award Gold / Silver / Bronze.
#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "snake_case")]
pub enum MedalMode {
    /// Top three by position (1st Gold, 2nd Silver, 3rd Bronze).
    #[default]
    Rank,
    /// Anyone reaching a target earns the medal, regardless of position.
    Targets,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "snake_case")]
pub enum MedalBasis {
    #[default]
    Revenue,
    Units,
}

/// Targets are **per day** and scale with the length of the period viewed. 0 switches a medal off.
#[derive(Clone, Debug, Serialize, Deserialize, Default)]
#[serde(default)]
pub struct MedalTargets {
    pub basis: MedalBasis,
    pub gold: Decimal,
    pub silver: Decimal,
    pub bronze: Decimal,
}

#[derive(Clone, Debug, Serialize, Deserialize, Default)]
#[serde(default)]
pub struct MedalSettings {
    pub mode: MedalMode,
    pub products: MedalTargets,
    pub staff: MedalTargets,
}

pub const MEDALS: [&str; 3] = ["Gold", "Silver", "Bronze"];

impl MedalSettings {
    /// Medal for the entry at `rank` (0-based) with the given revenue and units over `days`.
    pub fn award(&self, t: &MedalTargets, rank: usize, revenue: Decimal, units: i64, days: i64) -> Option<&'static str> {
        match self.mode {
            MedalMode::Rank => MEDALS.get(rank).copied(),
            MedalMode::Targets => {
                let value = match t.basis {
                    MedalBasis::Revenue => revenue,
                    MedalBasis::Units => Decimal::from(units),
                };
                let days = Decimal::from(days.max(1));
                [(t.gold, MEDALS[0]), (t.silver, MEDALS[1]), (t.bronze, MEDALS[2])]
                    .into_iter()
                    .find(|(per_day, _)| *per_day > Decimal::ZERO && value >= *per_day * days)
                    .map(|(_, m)| m)
            }
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct NotificationSettings {
    pub whatsapp_receipts: bool,
    pub whatsapp_credit_reminders: bool,
    pub whatsapp_loyalty: bool,
}
impl Default for NotificationSettings {
    fn default() -> Self {
        Self { whatsapp_receipts: false, whatsapp_credit_reminders: false, whatsapp_loyalty: false }
    }
}

/// Working days and trading hours. Business-wide here; a branch may override `hours` (branches.hours).
#[derive(Clone, Debug, Serialize, Deserialize, Default, PartialEq)]
#[serde(default)]
pub struct WorkspaceSettings {
    pub hours: Hours,
    /// What happens to a sale outside trading hours: `allow` (default) or `block` (unless `sales.outside_hours`).
    pub outside_hours: OutsideHours,
    /// Where selected actions may be done from (geofencing).
    pub location: LocationPolicy,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct LocationPolicy {
    /// `anywhere` (default) or `branch`: the areas below only within the Current Branch's radius.
    pub mode: LocationMode,
    pub areas: Vec<String>,
}

impl Default for LocationPolicy {
    fn default() -> Self {
        Self { mode: LocationMode::Anywhere, areas: crate::geo::AREAS.iter().map(|a| a.to_string()).collect() }
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, Default, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum LocationMode {
    #[default]
    Anywhere,
    Branch,
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize, Default, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
pub enum OutsideHours {
    #[default]
    Allow,
    Block,
}

/// Trading days Monday..Sunday with one opening and closing time ("HH:MM"). A closing time at or before the
/// opening time runs past midnight: 06:00 → 02:00 trades until 2 a.m., and those hours belong to the day that opened.
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct Hours {
    pub days: [bool; 7],
    pub open: String,
    pub close: String,
}

impl Default for Hours {
    fn default() -> Self {
        Self { days: [true; 7], open: "00:00".into(), close: "00:00".into() }
    }
}

fn minutes(hhmm: &str) -> Option<i32> {
    let (h, m) = hhmm.split_once(':')?;
    let (h, m): (i32, i32) = (h.parse().ok()?, m.parse().ok()?);
    ((0..24).contains(&h) && (0..60).contains(&m) && hhmm.len() == 5).then_some(h * 60 + m)
}

impl Hours {
    pub fn validate(&self) -> Result<(), &'static str> {
        if minutes(&self.open).is_none() || minutes(&self.close).is_none() {
            return Err("Trading hours must be times like 08:00");
        }
        if !self.days.iter().any(|d| *d) {
            return Err("Choose at least one working day");
        }
        Ok(())
    }

    /// Minutes after midnight that still belong to the previous business day.
    pub fn day_shift(&self) -> i32 {
        match (minutes(&self.open), minutes(&self.close)) {
            (Some(o), Some(c)) if c <= o => c,
            _ => 0,
        }
    }

    /// Open at local time `now`? Days are judged by the business day, so 01:00 on Saturday after a Friday that
    /// trades until 02:00 is still open even when Saturday is a day off.
    pub fn is_open(&self, now: chrono::NaiveDateTime) -> bool {
        use chrono::{Datelike, Timelike};
        let (Some(o), Some(c)) = (minutes(&self.open), minutes(&self.close)) else { return true };
        let t = (now.hour() * 60 + now.minute()) as i32;
        let business_day = (now - chrono::Duration::minutes(self.day_shift() as i64)).date();
        let in_hours = if c > o { t >= o && t < c } else { t >= o || t < c };
        in_hours && self.days[business_day.weekday().num_days_from_monday() as usize]
    }
}

impl TenantSettings {
    pub fn tier_for(&self, total_spend: Decimal) -> String {
        let mut tiers = self.loyalty.tiers.clone();
        tiers.sort_by(|a, b| b.min_spend.cmp(&a.min_spend));
        tiers
            .into_iter()
            .find(|t| total_spend >= t.min_spend)
            .map(|t| t.name)
            .unwrap_or_default()
    }

    /// The business's name for an order status (falls back to the default label).
    pub fn order_label(&self, key: &str) -> String {
        self.orders
            .statuses
            .iter()
            .find(|s| s.key == key && !s.label.trim().is_empty())
            .map(|s| s.label.trim().to_string())
            .or_else(|| ORDER_STATUSES.iter().find(|(k, ..)| *k == key).map(|(_, l, _)| l.to_string()))
            .unwrap_or_else(|| key.replace('_', " "))
    }

    /// Optional steps can be switched off; core steps and the sale stage are always on.
    pub fn order_status_enabled(&self, key: &str) -> bool {
        let optional = ORDER_STATUSES.iter().any(|(k, _, opt)| *k == key && *opt);
        if !optional || key == self.orders.sale_on_status {
            return true;
        }
        self.orders.statuses.iter().find(|s| s.key == key).map(|s| s.enabled).unwrap_or(true)
    }

    pub fn payment_enabled(&self, key: &str) -> bool {
        self.sales.payment_methods.iter().any(|m| m.key == key && m.enabled)
    }
}

pub async fn load(conn: &mut PgConnection, tenant_id: Uuid) -> AppResult<TenantSettings> {
    let raw: serde_json::Value = sqlx::query_scalar("SELECT settings FROM tenants WHERE id = $1")
        .bind(tenant_id)
        .fetch_one(&mut *conn)
        .await?;
    Ok(serde_json::from_value(raw).unwrap_or_default())
}

/// A branch's trading hours: its own override, else the business hours.
pub fn effective_hours(branch_hours: Option<&serde_json::Value>, s: &TenantSettings) -> Hours {
    branch_hours.and_then(|v| serde_json::from_value(v.clone()).ok()).unwrap_or_else(|| s.workspace.hours.clone())
}

/// Trading hours of one branch (for the open/closed check at the till).
pub async fn branch_hours(conn: &mut PgConnection, tenant_id: Uuid, branch_id: Uuid, s: &TenantSettings) -> AppResult<Hours> {
    let v: Option<serde_json::Value> = sqlx::query_scalar("SELECT hours FROM branches WHERE id = $1 AND tenant_id = $2")
        .bind(branch_id)
        .bind(tenant_id)
        .fetch_optional(&mut *conn)
        .await?
        .flatten();
    Ok(effective_hours(v.as_ref(), s))
}

/// Re-derive the business-day shift of the business and every branch after hours change. Only new records
/// use it: business dates already stored are snapshots and never move.
pub async fn apply_day_shifts(conn: &mut PgConnection, tenant_id: Uuid, s: &TenantSettings) -> AppResult<()> {
    sqlx::query("UPDATE tenants SET day_shift_minutes = $2 WHERE id = $1")
        .bind(tenant_id)
        .bind(s.workspace.hours.day_shift())
        .execute(&mut *conn)
        .await?;
    let branches: Vec<(Uuid, Option<serde_json::Value>)> = sqlx::query_as("SELECT id, hours FROM branches WHERE tenant_id = $1")
        .bind(tenant_id)
        .fetch_all(&mut *conn)
        .await?;
    for (id, hours) in branches {
        sqlx::query("UPDATE branches SET day_shift_minutes = $2 WHERE id = $1 AND day_shift_minutes <> $2")
            .bind(id)
            .bind(effective_hours(hours.as_ref(), s).day_shift())
            .execute(&mut *conn)
            .await?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn saving_settings_never_invents_a_session_timeout() {
        // Roadmap 87: a business that never chose a timeout follows the platform's default, even after other saves.
        let s: TenantSettings = serde_json::from_value(serde_json::json!({"security": {"support_access": "approval"}})).unwrap();
        assert!(s.security.session.is_none());
        let saved = serde_json::to_value(&s).unwrap();
        assert!(saved["security"].get("session").is_none(), "{saved}");
        let chosen: TenantSettings = serde_json::from_value(serde_json::json!({"security": {"session": {"idle_minutes": 15}}})).unwrap();
        assert_eq!(chosen.security.session.map(|p| p.idle_minutes), Some(15));
    }

    #[test]
    fn partial_json_fills_defaults() {
        let s: TenantSettings = serde_json::from_value(serde_json::json!({"stock": {"allow_negative": true}})).unwrap();
        assert!(s.stock.allow_negative);
        assert_eq!(s.product.max_photos, 5);
        assert_eq!(s.loyalty.referral_bonus_percent, 50);
    }

    #[test]
    fn order_status_config() {
        let mut s = TenantSettings::default();
        assert_eq!(s.order_label("preparing"), "Being prepared");
        s.orders.statuses.iter_mut().find(|x| x.key == "preparing").unwrap().label = "In the kitchen".into();
        s.orders.statuses.iter_mut().find(|x| x.key == "on_delivery").unwrap().enabled = false;
        s.orders.statuses.iter_mut().find(|x| x.key == "delivered").unwrap().enabled = false;
        assert_eq!(s.order_label("preparing"), "In the kitchen");
        assert!(!s.order_status_enabled("on_delivery"));
        assert!(s.order_status_enabled("delivered"), "core steps cannot be disabled");
        s.orders.sale_on_status = "completed".into();
        s.orders.statuses.iter_mut().find(|x| x.key == "completed").unwrap().enabled = false;
        assert!(s.order_status_enabled("completed"), "the sale stage cannot be disabled");
    }

    #[test]
    fn medal_targets_scale_with_period() {
        let mut m = MedalSettings::default();
        let t = MedalTargets { basis: MedalBasis::Revenue, gold: Decimal::new(10_000, 0), silver: Decimal::new(5_000, 0), bronze: Decimal::ZERO };
        assert_eq!(m.award(&t, 0, Decimal::ZERO, 0, 1), Some("Gold"), "rank mode ignores figures");
        assert_eq!(m.award(&t, 3, Decimal::ZERO, 0, 1), None);
        m.mode = MedalMode::Targets;
        assert_eq!(m.award(&t, 4, Decimal::new(12_000, 0), 0, 1), Some("Gold"));
        assert_eq!(m.award(&t, 0, Decimal::new(12_000, 0), 0, 7), None, "a week needs 7× the daily target");
        assert_eq!(m.award(&t, 0, Decimal::new(40_000, 0), 0, 7), Some("Silver"));
        assert_eq!(m.award(&t, 0, Decimal::new(4_000, 0), 0, 1), None, "bronze 0 is switched off");
        let units = MedalTargets { basis: MedalBasis::Units, gold: Decimal::new(20, 0), ..Default::default() };
        assert_eq!(m.award(&units, 0, Decimal::new(1_000_000, 0), 19, 1), None);
        assert_eq!(m.award(&units, 0, Decimal::ZERO, 20, 1), Some("Gold"));
    }

    #[test]
    fn trading_hours_and_business_day() {
        let at = |d: u32, hm: (u32, u32)| chrono::NaiveDate::from_ymd_opt(2026, 10, d).unwrap().and_hms_opt(hm.0, hm.1, 0).unwrap();
        // 2026-10-05 is a Monday.
        let mut h = Hours { days: [true, true, true, true, true, false, false], open: "06:00".into(), close: "02:00".into() };
        assert_eq!(h.day_shift(), 120);
        assert!(h.is_open(at(5, (23, 0))));
        assert!(h.is_open(at(6, (1, 30))), "01:30 Tuesday is Monday's late trade");
        assert!(!h.is_open(at(6, (3, 0))), "closed between 02:00 and 06:00");
        assert!(h.is_open(at(10, (1, 0))), "Saturday 01:00 still belongs to Friday");
        assert!(!h.is_open(at(10, (9, 0))), "Saturday is a day off");
        h = Hours { days: [true; 7], open: "08:00".into(), close: "20:00".into() };
        assert_eq!(h.day_shift(), 0);
        assert!(h.is_open(at(5, (8, 0))) && !h.is_open(at(5, (20, 0))) && !h.is_open(at(5, (7, 59))));
        let all_day = Hours::default();
        assert_eq!(all_day.day_shift(), 0);
        assert!(all_day.is_open(at(5, (3, 0))));
        assert!(Hours { open: "6:00".into(), ..Hours::default() }.validate().is_err());
        assert!(Hours { days: [false; 7], ..Hours::default() }.validate().is_err());
    }

    #[test]
    fn tiers_pick_highest_reached() {
        let s = TenantSettings::default();
        assert_eq!(s.tier_for(Decimal::new(150_000, 0)), "Gold");
        assert_eq!(s.tier_for(Decimal::new(60_000, 0)), "Silver");
        assert_eq!(s.tier_for(Decimal::new(100, 0)), "");
    }
}
