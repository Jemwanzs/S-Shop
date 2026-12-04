# HTTP API reference

Base path `/api`. Staff endpoints need `Authorization: Bearer <token>` (from `POST /auth/login`) and accept
`X-Branch-Id: <branch uuid>` to set the Current Branch. Portal endpoints use the portal token from `POST /portal/{slug}/session`.
Errors are `{"error": {"code", "message"}}` with HTTP 400 (bad input), 401, 403, 404, 409 (duplicate), 422 (business rule), 502 (M-Pesa/WhatsApp).
Actions that may need approval return `{ pending_approval, approval_id, result }`.
List endpoints accept `limit` (≤500) and `offset`; period filters accept `period=today|yesterday|week|month|year|last7|last30|all` or `from`/`to` (YYYY-MM-DD).

*Generated from `server/src/routes/*.rs`.*

**Geofencing:** staff requests may carry `X-Location: lat,lng,accuracy_m`; when the business restricts an area to the
branch it is required (422 when missing, imprecise or outside the radius) and it is stored in the audit trail.


Any `/api/…` address without a route answers **404** `{"error":{"code":"not_found",…}}` (roadmap 119) — never the app page.

## Authentication

| Method | Path |
|---|---|
| POST | `/api/auth/login` |
| PUT | `/api/auth/preferences` — `{ language, font, currency }` |
| GET | `/api/fx` — KES→USD/EUR rates (cached 1 h) |
| GET | `/api/auth/me` |
| POST | `/api/auth/change-pin` |

## Platform (platform admins)
| Method | Path |
|---|---|
| GET | `/api/platform/tenants` — directory with status, admin contacts and billing position |
| GET | `/api/platform/tenants/{id}` — users, branches, onboarding, status history, billing |
| POST | `/api/platform/tenants/{id}/open` |
| POST | `/api/platform/tenants/{id}/status` `{ status: active\|deactivated, reason }` |
| POST | `/api/platform/tenants/{id}/users/{user_id}/reset-pin` — one-time PIN |
| GET | `/api/platform/activity?tenant_id&branch_id&user_id&activity&period\|from&to&limit&offset` |
| GET/POST | `/api/platform/demo` — status / build `{ reset }` |

## Billing ([module 21](modules/21-platform-billing.md))
| Method | Path |
|---|---|
| GET | `/api/billing` — the business's own plan, status, documents, payments, vendor (masked) — `settings.billing` |
| GET | `/api/billing/documents/{id}` — document + payments + parties (PDF) |
| POST | `/api/billing/invoices/{id}/pay` — Paystack checkout for one open invoice |
| POST | `/api/billing/paystack/verify` `{ reference }` — server verifies with Paystack |
| POST | `/api/billing/quotations/{id}/accept` |
| GET | `/api/platform/billing` — dashboard |
| GET/PUT | `/api/platform/billing/vendor` |
| PUT | `/api/platform/tenants/{id}/billing-plan` |
| POST | `/api/platform/tenants/{id}/billing-documents` `{ kind, category: next_period\|one_off\|other, amount?, description?, due_date? }` |
| GET | `/api/platform/billing/documents/{id}` |
| POST | `/api/platform/billing/documents/{id}/void` `{ reason }` · `/invoice` (quotation → invoice) · `/payments` `{ method, reference, paid_at?, note? }` |
| POST | `/api/platform/billing/payments/{id}/verify` |

## Access requests
| Method | Path |
|---|---|
| POST | `/api/access-requests` (public) |
| GET | `/api/platform/access-requests` |
| POST | `/api/platform/access-requests/{id}/approve` |
| POST | `/api/platform/access-requests/{id}/reject` |

## Settings, branches, users & roles

| Method | Path |
|---|---|
| GET | `/api/settings` |
| PUT | `/api/settings` — `workspace: {hours: {days, open, close}, outside_hours: allow\|block}` among the sections; `branding: {enabled, login, login_marketing, sidebar, dashboard, pos, documents, customer, website, favicon}` (`settings.business`) |
| PUT | `/api/settings/profile` — `slug` is the business address (workspace `/{slug}`, `/order/{slug}`, `/s/{slug}`): a change needs a full sign-in, a valid unreserved slug no other business has or had (400 otherwise); the old slug is kept and still resolves; audited `change_address` |
| POST | `/api/settings/logo` — multipart `file`; PNG, JPEG or WebP by its bytes, ≤ 2 MB; audited `logo_updated` (`settings.business`) |
| DELETE | `/api/settings/logo` — S'Shop branding is used instead; audited `logo_removed` |
| PUT | `/api/settings/workflows/{action}` |
| — | Every `{slug}` in public addresses (`/api/public/{slug}/…`, `/api/portal/{slug}/…`, `/api/site?slug=`) also accepts a business's earlier slug (roadmap 145) |
| GET | `/api/products?price=all\|set\|missing\|zero\|zero_or_missing\|above_zero` — roadmap 151 price filters |
| GET | `/api/products/matching-ids?q&status&category_id&price` — ids of every matching product (≤ 500), `total`, `capped` |
| POST | `/api/products/bulk-preview` — `{ids}` → each product `eligible` / `already_inactive` / `already_waiting`, `needs_approval` (`products.deactivate`) |
| GET / POST | `/api/website/articles` · GET / PUT / DELETE `/api/website/articles/{id}` · POST `/api/website/articles/{id}/status` (`action`: submit, draft, publish, schedule, archive; `scheduled_at`; `confirm_similar`) — roadmap 158; this business's articles (`website.seo`, publishing `website.publish`) |
| GET | `/api/site/articles` · `/api/site/articles/{slug}` · POST `/api/site/articles/{slug}/view` — public: live articles of the website only |
| GET / PUT | `/api/website/seo/automation` · POST `/api/website/articles/ai-draft` (`topic`) — roadmap 159; a business's schedule and one draft (`website.seo`; automatic publishing also `website.publish`) |
| GET / PUT | `/api/platform/seo-ai` · PUT `/api/platform/tenants/{id}/seo-ai` (`ai_enabled`, `monthly_quota`) — platform owner only; totals per business, no content |
| POST | `/api/website/favicon` — roadmap 161: multipart `s16`, `s32`, `s48`, `s180`, `s192`, `s512` (real PNGs of those sizes), `name`; → `id` for the draft's `brand.favicon` (`website.design`) |
| GET | `/api/site/favicon/{id}/{size}.png` — public, cached for good |
| GET | `/api/website/seo/health` — roadmap 160: counts and issues from this business's live website (`website.seo`) |
| GET | `/api/website/seo/suggestions` — roadmap 157: this business's products and categories with what is set and suggestions from what is on record; saves nothing (`website.seo`, `website.products` or `website.categories`) |
| GET | `/api/products/{id}/tracking-check?individual=` — roadmap 153: what changing the barcode tracking model runs into → `blockers`, `notes` |
| POST | `/api/products/bulk-deactivate` — `{ids (≤ 500), reason}` → `bulk_ref`, `summary`, per-product `outcome` (`deactivated` · `pending_approval` · `already_inactive` · `already_waiting` · `failed`) |
| POST | `/api/approvals/bulk` — `{ids (≤ 200), decision: approve\|reject, comment, levels: {id: level}}` → `bulk_ref`, `summary`, per-request `outcome` (`approved` · `advanced` · `rejected` · `already_handled` · `not_allowed` · `failed`) |
| PUT | `/api/settings/approval-policy` — `{admin_self_approval}`: the Tenant Administrator approval override on / off (verified Tenant Administrator, full sign-in; audited) — roadmap 150 / 205 (every approval type) |
| GET | `/api/approvals` — roadmap 205: each item carries `admin_override` (`own_request` / `repeated_level` when deciding it uses the Tenant Administrator override); `decisions[]` carry `self_approved`, `repeated_level`, `assignment_override` |
| — | Workflow levels (`PUT /api/settings/workflows/{action}`) may carry `approvers: [{approver_type, approver_role_id, approver_user_id}]` (1–10, of this business, no duplicates; any one decides the level). `POST /api/approvals/{id}/approve` and `/reject` take `{comments, level}` — a `level` that has already been decided answers 422 *Already handled* |
| — | `GET /api/approvals` items also carry `assigned_to`, `why` (`own_request` · `decided_earlier_level` · `not_designated` · `no_permission` · `not_in_business`), `why_message` and `stuck` (`only_requester` · `no_one`) — roadmap 148; approve / reject answer 403 with the same reason. `GET /api/settings` adds `full_access_people` |
| GET | `/api/platform/errors?status=open\|resolved\|all` — platform error alerts (platform admins only; [module 40](modules/40-error-alerting.md)) |
| POST | `/api/platform/errors/test` · `/api/platform/errors/{id}/resolve` — send a test alert · mark resolved |
| GET | `/api/public/{slug}/branding` — sign-in branding for a business known from trusted context: `{name, logo_url, marketing}` (`logo_url` only with branding and *Login* on; rate-limited; 404 for unknown or inactive businesses) |
| GET | `/api/public/{slug}/manifest.webmanifest` — installed-app manifest with the business logo, only with branding and *favicon* on (404 otherwise) |
| GET | `/api/public/{slug}/logo` — `ETag` + `Cache-Control: public, no-cache` (304 on `If-None-Match`), `nosniff` |
| GET | `/api/branches` |
| POST | `/api/branches` |
| PUT | `/api/branches/{id}` — `hours`: omit = unchanged, `null` = follow the business, `{days[7], open, close}` = own hours (needs `settings.workspace`); `geofence: {latitude, longitude, radius_m, enabled}` (omit = unchanged; needs `settings.workspace`) |
| GET | `/api/users` |
| POST | `/api/users` | name, email, phone, role, branches; no `pin` → invitation email with a single-use set-up link (returns `email_status`) |
| PUT | `/api/users/{id}` |
| POST | `/api/users/{id}/reset-pin` |
| POST | `/api/users/{id}/invite` (`send_email`) | accounts not yet set up: email a new invitation, or return a new single-use activation `link` (earlier links end) |
| GET | `/api/roles` |
| POST | `/api/roles` |
| PUT | `/api/roles/{id}` — for the Tenant Administrator role (roadmap 183): its Tenant Administrators only, `permissions` = those left on; essentials always on; `GET /api/roles` adds `excluded_permissions`, `editable`, `locked` |
| GET | `/api/permissions` |

## Products, categories, suppliers, photos

| Method | Path |
|---|---|
| GET | `/api/products` (`q`, `category_id`, `status` active/inactive/all, `price` all/set/missing — roadmap 140, `branch_id`, `limit`, `offset`) |
| POST | `/api/products` — `track_items` optional (roadmap 168): left out, the business default (`product.shared_barcodes`); on PUT, left out keeps the product's own |
| POST | `/api/products/{id}/barcodes` `{barcode}` — roadmap 173: another shared barcode for the product (first one becomes its main); refused when another product or an item in stock uses it, or (roadmap 174) when *Allow Multiple Barcodes per Product* is off and the product already has one (`products.edit`) |
| DELETE | `/api/products/{id}/barcodes/{code}` — removes (releases) one of its other barcodes |
| GET | `/api/products/{id}` → `barcodes` (its other barcodes); `/api/products/lookup` → `barcode_match` (the code is one of the product's barcodes) |
| GET / PUT | `/api/products/{id}/branch-prices` — roadmap 176: the price at each of the person's branches (`own_price`, `price`, `uses_default`, `sells_here`) / `{changes: [{branch_id, price (null = default), expected (own price seen)}]}` (`products.price`, own branches; 422 *Price changed meanwhile*; follows *Product edit* approval) |
| GET | `/api/products` — roadmap 176: `available_at` `branch` (with `branch_id`, default the Current Branch) or `all` (rows carry `branches`); every row has `marked_price` (at the branch), `default_price`, `has_branch_price`; `/api/products/{id}` adds `prices` and `branch_count` |
| GET | `/api/products/tracking-summary` — roadmap 168/169: every product per mode → `shared`, `individual` (`products.view`) |
| GET | `/api/products?tracking=` and `/api/products/matching-ids?tracking=` — roadmap 169: `all`, `shared`, `individual` |
| POST | `/api/products/tracking/preview` `{ids, individual}` — roadmap 169/170: per product `status` `eligible` (*Ready to convert*, with `notes`), `review` (work in progress, with `reasons`), `blocked` (conflict, with `reasons`), `already`, `not_found`; `needs_approval` (`products.edit`) |
| POST | `/api/products/tracking/apply` `{ids, individual}` — roadmap 169: each through the product edit path → `changed`, `pending_approval` (`approval_id`), `already`, `review`, `blocked`, `failed`; `summary`, `bulk_ref` (`products.edit`, up to 500). Units in stock become `converted` (roadmap 170) |
| GET | `/api/products/lookup` — roadmap 200: an inactive product → 422 *Product inactive* ("This product is inactive and must be reactivated before use."); `include_inactive=true` identifies it (returns, checks that a code is taken), never for a new transaction |
| GET | `/api/products?status=active\|inactive\|all` — roadmap 200: default `active` (operational searches); `inactive` / `all` need `products.view` (otherwise active). Same for `/api/products/matching-ids` |
| GET | `/api/stock?include_inactive=true` — roadmap 200: stock searches and listings leave inactive products out by default; `/api/search` and `/api/pos/products` never list them |
| GET | `/api/products/{id}` |
| PUT | `/api/products/{id}` |
| POST | `/api/products/{id}/status` |
| POST | `/api/products/{id}/photos` — multipart `upload_ref` (uuid, makes retries safe) then `file` (JPEG/PNG/WebP ≤ 3 MB) |
| DELETE | `/api/products/{id}/photos/{photo_id}` |
| POST | `/api/products/{id}/photos/{photo_id}/primary` |
| GET | `/api/photos/{id}` |
| GET | `/api/categories` |
| POST | `/api/categories` |
| PUT | `/api/categories/{id}` |
| GET | `/api/suppliers` |
| POST | `/api/suppliers` |
| PUT | `/api/suppliers/{id}` |

## Custom fields (customers & products)

| Method | Path |
|---|---|
| GET | `/api/customer-fields` |
| POST | `/api/customer-fields` |
| PUT | `/api/customer-fields/{id}` |
| GET | `/api/product-fields` |
| POST | `/api/product-fields` |
| PUT | `/api/product-fields/{id}` |

## Stock & inventory

| Method | Path |
|---|---|
| GET | `/api/stock` |
| GET | `/api/stock/availability/{product_id}` |
| POST | `/api/stock/receive` — roadmap 203: refused with 422 *Stock Receiving Pending Approval* (with the REQ- reference) when it repeats a receipt waiting for approval (see Stock Receiving Controls); `/api/stock/receive/batch` checks every line |
| GET | `/api/stock/barcodes/{product_id}` — roadmap 206: per branch the person may see, each shared barcode's `received`, `sold`, `returned`, `transfers`, `other`, `available`, and per branch `on_hand`, `reserved`, `held_by_barcodes`, `unassigned` (`stock.view` or `products.view`) |
| GET | `/api/stock/movements?barcode=` — roadmap 206: one shared barcode's history; every row carries its `barcode` |
| GET | `/api/products/lookup` — roadmap 206/207: a scanned shared barcode → `barcode_stock` `{barcode, own, unassigned, counted, available}` at the branch (`available` = `own` once counted by barcode, else `own + unassigned`) |
| POST | `/api/sales/check-barcode` — roadmap 207: a shared barcode also returns `barcode_stock` (as lookup) so the item sheet caps the line |
| GET | `/api/pos/products` — roadmap 207: each product carries `barcode_counted` (counted by barcode at the branch — sold by scanning) |
| GET | `/api/stock/barcode-reconciliation` — roadmap 207, read-only (`stock.view` or `stock.adjust`, the person's branches): `sales` since barcode-level stock (`receipt_no`, `branch_name`, `product_name`, `barcode`, `available_before`, `sold`, `excess`, `counted_before`, `discrepancy`, `action`) and `positions` (counted products with units under no barcode: `on_hand`, `held_by_barcodes`, `unassigned`, `action`) |
| POST | `/api/sales` — roadmap 206/207: a line naming a shared `barcode` (with or without `scan_source`) sells that barcode's units; 422 *Insufficient stock for this barcode* — *Only n units are available under this barcode in the selected branch…* when short; 422 *Scan the barcode* for a line without one of a product counted by barcode at the branch |
| POST | `/api/stock/adjustments` `{…, barcode}` and `/api/stock/count` lines `{…, barcode_counts: {code: units}}` — roadmap 206: shared-barcode write-offs / returns under a barcode; stock takes counted per barcode |
| GET | `/api/stock/receive/pending?product_id&branch_id&barcodes=a,b&quantity&reference&supplier_id` — roadmap 203: waiting receipts that meet this one → `items` [`id`, `reference`, `kind` barcode/duplicate/additional, `blocking`, product, masked `barcodes`, branch, `quantity`, `delivery_note`, `submitted_by`, `submitted_at`, `level`, `levels`, `approvers` (requester / approvers / auditors only), `may_view`], `controls`, `title`, `message` (`stock.add`) |
| POST | `/api/stock/receive/pending/{approval_id}/notify` — roadmap 203: reminds the people who may decide the current step (once every 10 minutes per request and person; audited); refused when the business switched it off |
| POST | `/api/stock/receive/batch` — roadmap 153: `{branch_id, supplier_id, reference, date_received, lines: [{product_id, quantity, barcode, barcode_source}] (≤ 200, each product once)}`: one transaction; → `received`, `pending_approval`, `units_received`, `lines` |
| GET | `/api/stock/movements` |
| GET | `/api/stock/items` |
| GET | `/api/stock/barcode/{code}` |
| GET | `/api/stock/adjustments` |
| GET / POST | `/api/stock/movements/{id}/void` — roadmap 172: what deleting this receipt line would do (`eligible`, `problem`, `max_quantity`, `on_hand`, masked `barcode`) / request it `{reason, quantity?}` (roadmap 175: any reason that is not blank) → pending approval (`stock.void`) or done (`stock.adjust`) |
| GET / POST | `/api/stock/items/{id}/void` — the same for the receipt of one item in stock |
| GET | `/api/stock` — roadmap 176: `branch_id` (one of the person's branches) or `all=true` (added up, rows carry `branches`) |
| POST | `/api/stock/receive` — roadmap 173: a shared-barcode product may list several of its barcodes, with `barcode_counts` `{code: units}` adding up to `quantity` |
| POST | `/api/stock/adjustments` — `kind` … or `other` (roadmap 171) with `direction` `in`/`out` and a `reason` of at least 10 characters |
| POST | `/api/stock/count` — refused (*Stock taking is off*) when `stock.stock_taking` is false (roadmap 164) |
| GET | `/api/stock/count/pending` — roadmap 164: count adjustments waiting for approval, business-wide → `pending` (`stock.view`) |
| POST | `/api/stock/count/compare` — roadmap 153: `{product_id, branch_id, barcodes}` → `expected`, `found`, `missing` (masked), `unexpected` (`kind`: misplaced / unexpected / unknown); changes nothing |
| GET | `/api/stock/position` |

## Transfers

| Method | Path |
|---|---|
| GET | `/api/transfers` |
| POST | `/api/transfers` — `{from_branch_id?, to_branch_id, date?, notes?, submit, items: [{product_id, quantity, barcodes?, barcode_counts?, price_action?}]}`; roadmap 208: `barcode_counts` `{barcode: units}` puts units under shared barcodes (one line per barcode; the rest, if any, without a barcode); each must be above zero and within the barcode's free units at the source; a product counted by barcode needs them for every unit; a product appears once |
| GET | `/api/transfers/stock/{product_id}?from_branch_id=` — roadmap 208: the source's transferable units: `available`, `on_transfers` (held by transfers awaiting dispatch), `unassigned`, `held_by_barcodes`, `counted_by_barcode`, `tracked_per_item`, and per barcode `{barcode, own, on_transfers, available}` (`stock.transfer`) |
| GET | `/api/transfers/{id}` — items carry `barcode` (the shared barcode of a per-barcode line, or the tracked unit's code) |
| POST | `/api/transfers/{id}/submit` |
| POST | `/api/transfers/{id}/dispatch` |
| POST | `/api/transfers/{id}/receive` — optional `{lines: [{id, short, damaged}], reason}` (no body = all arrived) |
| POST | `/api/transfers/{id}/cancel` |

## Customers

| Method | Path |
|---|---|
| GET | `/api/customers` |
| POST | `/api/customers` |
| GET / PUT | `/api/auth/profile` (`name`) | roadmap 185: the signed-in person's own profile — name, email, role, branches, `avatar_url`; PUT changes the name only |
| POST / DELETE | `/api/auth/profile/avatar` (multipart `file`) | roadmap 185: PNG, JPEG or WebP ≤ 1 MB, square-ish, 64–2048 px; DELETE removes it |
| GET | `/api/avatars/{key}` | roadmap 185: a profile photo by its unguessable key (public, cached for good) |
| GET / POST | `/api/branch-prices?branch_id=` · `{branch_id, action: reset\|restore\|set, items: [{product_id, price, expected}]}` | roadmap 186: Manage branch prices (Tenant Administrators) — the branch's products with stock, default, own, effective price, status, pending; POST applies in one transaction or as one *Product edit* approval |
| POST | `/api/sales` (`payment.method = split`, `on_credit`) | roadmap 196: several units left (partly) on credit — one sale; the response lists `credits` (one per unit owing) and `credit` (their total) |
| POST | `/api/stock/receive` `{…, add_barcodes}` | roadmap 197: new shared barcodes confirmed for the product, registered when the receipt is posted (or approved) |
| GET | `/api/approvals/mine/summary` | roadmap 193: one's own requests by status (*View own approval requests*) |
| GET | `/api/notifications?status=all\|unread\|read&category=&branch_id=` | roadmap 194: the visible notifications, unread count, categories with unread counts, branches, decidable approvals |
| POST | `/api/notifications/{id}/read` | roadmap 194: mark read and return its link — 404 when no longer visible |
| GET / PUT | `/api/website/products/{id}/photos` · `{photos:[{id, staged}], base, comments}` | roadmap 190: the product's photos, limit and waiting change · save a change (applied at once, or sent for approval) |
| POST | `/api/website/products/{id}/photos/stage` (multipart `file`, `thumb`, `upload_ref`) | roadmap 190: stage a new photo (shown nowhere until its change is applied) |
| GET | `/api/website/photo-requests/{id}` · `/api/photos/staged/{id}` | roadmap 190: a photo change (before / proposed) · a staged photo |
| GET / POST | `/api/sales/{id}/edit` · `{proposal, reason, revision}` | roadmap 191: the sale as it can be edited · submit a correction for approval |
| POST | `/api/sales/{id}/edit/preview` | roadmap 191: the comparison and effects of a correction (nothing saved) |
| GET | `/api/sales/{id}/revisions` | roadmap 191: the sale's corrections (applied, awaiting, returned, rejected) |
| GET | `/api/website/publication` | roadmap 188: status, the generated summary of unpublished changes, the waiting request, `can_publish` / `can_request` |
| GET / POST | `/api/website/publication/requests` (`?mine=`) · `{comments, draft_updated_at}` | roadmap 188: publication history · submit the draft for approval (*Request website publication*) |
| GET | `/api/website/publication/requests/{id}` | roadmap 188: one request with its full summary and `preview_query` |
| POST | `/api/approvals/{id}/reject` `{comments, returned}` | roadmap 188: `returned: true` = *Return for correction* (website publication requests) |
| GET | `/api/customers/search?q=` | roadmap 184: live search by name or mobile (any format) — `items` (up to 8), `more`; *Record sales* or *View customers* |
| GET | `/api/customers/lookup` |
| GET | `/api/customers/{id}` |
| PUT | `/api/customers/{id}` |

## Loyalty, referrals & awards

| Method | Path |
|---|---|
| GET | `/api/loyalty/overview` |
| GET | `/api/customers/{id}/loyalty` |
| POST | `/api/customers/{id}/redeem` |
| POST | `/api/customers/{id}/points` |
| GET | `/api/referrals` |
| POST | `/api/referrals` |
| POST | `/api/referrals/{id}/deactivate` |
| GET | `/api/awards` |
| POST | `/api/awards` |
| POST | `/api/awards/{id}/close` |
| POST | `/api/awards/message/{customer_id}` |

## Sales / POS

| Method | Path |
|---|---|
| GET | `/api/pos/products` |
| GET | `/api/sales` |
| POST | `/api/sales` — offline sync: `client_ref` + `offline_at` (≤ 72 h, cash-style sales only) |
| GET | `/api/sales/{id}` |
| POST | `/api/sales/check-barcode` — `{product_id, barcode, branch_id?}`: same rules as checkout; refusals are 422 with `error.title` |
| POST | `/api/sales/{id}/return` |
| POST | `/api/sales/{id}/exchange` — `{return_items, items, payment, refund_method, reason, client_ref}` |
| POST | `/api/sales/{id}/cancel` |
| POST | `/api/sales/{id}/share` |

## M-Pesa STK

| Method | Path |
|---|---|
| POST | `/api/mpesa/stk` |
| GET | `/api/mpesa/stk/{id}` |

## Credit sales

| Method | Path |
|---|---|
| GET | `/api/credit` — `status`, `q` (customer name, mobile, receipt, product name or code), `customer_id`, `branch_id`, roadmap 209: `recorded_from`, `recorded_to`, `due_from`, `due_to` (dates, inclusive). Rows (and `GET /api/credit/{id}`'s `credit`) carry `recorded_on` (the sale's business date), `item_name` (the item; whole-sale credits: the sale's products), `item_code`, `item_barcode`, `units`; `summary.several_items` counts open credits covering several units in one record |
| GET | `/api/credit/aging` |
| PUT | `/api/website/stock` `{setting: in_stock_only \| limit_cart_to_stock \| show_stock_quantity, on}` — roadmap 181, saved at once (`website.products`) |
| POST | `/api/site/cart/check` `{items: [{product_id, quantity}]}` — roadmap 181: per line `ok`, `max`, `message` (public) |
| GET | `/api/credit/{id}/return-sources?q=` — roadmap 179: return credits with value left, and (with `q`: receipt, customer, product, barcode) paid sales with returnable lines (`credit.collect`) |
| POST | `/api/credit/{id}/return-credit/preview` `{sale_id, items}` → `return_value`, `paid_value`, `reduces_owed`, `max_apply` (nothing changed) |
| POST | `/api/credit/{id}/return-credit` `{return_credit_id}` or `{source: {sale_id, items, reason}}`, `amount?` → applied as a `return_credit` repayment; with a new return, follows *Sale return / refund* approval |
| POST | `/api/return-credits/{id}/refund` `{method, reference?}` — pays out what is left of a return credit (`sales.return`) |
| POST | `/api/credit/{id}/swap` `{return_items, items, payment, due_date?, reason, client_ref}` → the replacement sale (or pending approval under *Credit sale recall*) |
| GET | `/api/credit/{id}` — `items[]` (roadmap 178): `product_name`/`product_code` as sold, `product_id`, `quantity`, `marked_price`, `unit_price`, `discount`, `line_total`, `barcode`, `photo_id`, `product_active`, `current_name` (when renamed), `can_open_product` |
| POST | `/api/credit/{id}/payments` — roadmap 201: `{amount, method, reference?, mpesa_request_id?}`; a manual M-Pesa `reference` is optional (when given: 8–12 letters/digits, 422 *Check the M-Pesa code*; already used on a sale or repayment → 422 *M-Pesa code already used*). `GET /api/credit/{id}` payments carry `verified` (confirmed by an STK request) |
| POST | `/api/credit/{id}/write-off` |
| POST | `/api/credit/{id}/recall` — `{items: [{sale_item_id, quantity, barcodes}], reason, settle: refund\|credit, refund_method}` |
| POST | `/api/credit/{id}/remind` |

## Orders (staff)

| Method | Path |
|---|---|
| GET | `/api/orders` |
| POST | `/api/orders` |
| GET | `/api/orders/summary` |
| GET | `/api/orders/{id}` |
| POST | `/api/orders/{id}/status` |

## Ordering portal (public)

| Method | Path |
|---|---|
| GET | `/api/portal/{slug}` |
| POST | `/api/portal/{slug}/identify` |
| POST | `/api/portal/{slug}/session` |
| GET | `/api/portal/{slug}/me` |
| GET | `/api/portal/{slug}/catalogue` |
| GET | `/api/portal/{slug}/products/{id}` |
| GET | `/api/portal/{slug}/orders` |
| POST | `/api/portal/{slug}/orders` |
| GET | `/api/portal/track/{token}` |

## Expenses

| Method | Path |
|---|---|
| GET | `/api/expenses` |
| POST | `/api/expenses` |
| GET | `/api/expenses/{id}/attachment` |
| POST | `/api/expenses/{id}/void` |
| GET | `/api/expense-categories` |
| POST | `/api/expense-categories` |
| PUT | `/api/expense-categories/{id}` |

## Approvals

| Method | Path |
|---|---|
| GET | `/api/approvals` |
| POST | `/api/approvals/{id}/approve` |
| POST | `/api/approvals/{id}/reject` |
| POST | `/api/approvals/{id}/withdraw` |

## Dashboard

| Method | Path |
|---|---|
| GET | `/api/dashboard` — `mine=true` for My Dashboard |
| GET | `/api/dashboard/activity` — `branch_id`, `mine` |
| GET | `/api/leaderboards/products` — period, `branch_id`, `category_id`, `metric` (revenue, units, sales, orders, profit, margin), `limit` |
| GET | `/api/leaderboards/staff` — period, `branch_id`, `metric` (revenue, units, transactions, avg_sale, orders, customers, new_customers, discounts, credit), `limit` — needs `staff.view_others` |

## Reports

| Method | Path |
|---|---|
| GET | `/api/reports` |
| GET | `/api/reports/{key}` |

## Notifications & live events

| Method | Path |
|---|---|
| GET | `/api/notifications` |
| POST | `/api/notifications/read-all` |
| POST | `/api/notifications/{id}/read` |
| GET | `/api/events` |

## Audit trail

| Method | Path |
|---|---|
| GET | `/api/audit` |

## Search

| Method | Path |
|---|---|
| GET | `/api/search` |

## Sales ownership & data visibility ([module 25](modules/25-sales-ownership-and-visibility.md))

| Method | Path | Notes |
|---|---|---|
| POST | `/api/sales` (+ `owner_id`) | another owner needs `sales.assign_owner`; eligibility re-checked |
| POST | `/api/sales` (+ `sale_date`, `items[].sale_date`) | roadmap 115: earlier dates need `sales.backdate`; never in the future; 422 *Not enough stock on that date* when a backdated line would make past stock negative |
| GET | `/api/customers/{id}/credit-statement?from&to` | roadmap 124: opening / closing balance, charges, payments, returns, write-offs with a running balance, open credits; `credit.view`, not limited to own sales |
| POST | `/api/sales` (`payment.method = "split"`, `payments[]`, `on_credit`, `due_date`) | roadmap 107: several payment parts, remainder on credit (customer required); `payment_status` on sales |
| GET | `/api/reports/payments_collected` | money received by method: at the sale, credit repayments, refunds, net |
| GET | `/api/sales/owners?branch_id=` | eligible Sale Owners |
| POST | `/api/sales/{id}/owner-change` (`new_owner_id`, `reason`) | `sales.request_owner_change`; returns an approval outcome |
| GET | `/api/sales` | `scope`, `branches`; items carry `owner_id`, `user_name` (owner), `recorded_by_name` |
| GET | `/api/permissions/scopes` | areas and scopes for the role / user editors |
| GET / PUT | `/api/users/{id}/access` (`overrides`, `default_branch_id`) | `users.manage` |

## Website domains & photos (roadmap 74–75)

| Method | Path | Notes |
|---|---|---|
| PUT | `/api/website/domain/primary` (`primary`) | the domain is the main address (S'Shop address forwards) or not; `website.domain` |
| GET | `/api/website/domain` | adds `is_primary`, `awaiting_platform` |
| POST | `/api/products/{id}/photos` (+ optional `thumb` part) | small copy for grids (≤ 400 KB, JPEG / PNG / WebP) |
| GET | `/api/photos/{id}?size=thumb` | the thumbnail, or the original when there is none |
| GET | `/api/site/products` (+ `sort` recommended/newest/name_asc/name_desc/price_asc/price_desc, `stock=in`, `limit`, `offset`) | roadmap 81; `total` = full filtered count; items carry `compare_at` |

## Holiday & promotional campaigns ([module 29](modules/29-holiday-campaigns.md))

| Method | Path | Notes |
|---|---|---|
| GET | `/api/website/campaigns` | switch, platform limits, campaigns with status (draft/scheduled/live/expired/archived), local times, insights, the one showing |
| PUT | `/api/website/campaigns/settings` (`enabled`) | `website.publish` |
| POST / PUT / DELETE | `/api/website/campaigns` · `/{id}` | create / edit (`version`) / delete a never-published draft; `website.content` |
| POST | `/api/website/campaigns/{id}/duplicate` · `/publish` · `/unpublish` · `/archive` | publishing actions need `website.publish` |
| GET | `/api/site` | adds `campaign` (the one showing, featured products resolved); staff preview `?preview=1&campaign={id}` |
| POST | `/api/site/events` (`campaign_view`, `campaign_product`, `campaign_cta` + `campaign_id`) | this business's campaigns only |
| GET / PUT | `/api/platform/campaigns` | feature on/off, campaigns per business, products per campaign |

## Onboarding ([module 33](modules/33-onboarding.md))

| Method | Path | Notes |
|---|---|---|
| GET | `/api/onboarding` | datasets with their columns, cutover, recent imports, totals (`settings.onboarding`) |
| PUT | `/api/onboarding/cutover` (`date`) | migration cutover, full sign-in, audited |
| GET | `/api/onboarding/{dataset}/template` | `.xlsx` template (`products`, `customers`, `opening_stock`, `expenses`, `sales`, `credit`, `loyalty`, `orders`, `transfers`) |
| POST | `/api/onboarding/{dataset}/upload` (multipart `file`, `mode` create/update, optional `mapping` JSON) | reads, validates and stores a batch; returns the preview |
| GET | `/api/onboarding/batches/{id}?status=&offset=` | batch and up to 200 rows |
| POST | `/api/onboarding/batches/{id}/remap` (`mapping`) · `/revalidate` · `/cancel` | before submission |
| GET | `/api/onboarding/batches/{id}/errors` | `.xlsx` of the rows to fix |
| POST | `/api/onboarding/batches/{id}/post` (`skip_invalid`) | starts the import in the background (`status: posting`; atomic, re-validated) or sends it for approval (`data.import` workflow); refused while it runs or once posted; a failed import may be posted again |
| GET | `/api/onboarding/batches/{id}/progress` | status, stage (`preparing` → `validating` → `importing` → `finalizing` → `completed` / `failed`), records done / total, summary, reference, error — polled by the progress screen |
| GET | `/api/onboarding/batches/{id}/report` | import report `.xlsx`: summary (reference, who, when, counts) and every row with what happened to it |
| GET | `/api/onboarding/reconciliation?dataset=&batch_id=&branch_id=&from=&to=` | per posted batch: workbook total, S'Shop total, difference; unfinished imports; `reconciled` |
| GET | `/api/onboarding/reconciliation/export` (same filters) | the Migration Reconciliation Report as `.xlsx` |
| POST | `/api/onboarding/complete` | marks onboarding complete (full sign-in, audited); 422 while differences or unfinished imports remain |

## M-Pesa per business & STK Push sales ([module 32](modules/32-mpesa-stk.md))

| Method | Path | Notes |
|---|---|---|
| GET | `/api/mpesa/accounts` | `settings.integrations` or `settings.sales`; secrets never returned (`consumer_key_hint`, `has_secret`, `has_passkey`); `stk` availability |
| POST / PUT / DELETE | `/api/mpesa/accounts[/{id}]` (`name`, `kind` till/paybill, `shortcode`, `till_number`, `account_reference`, `environment`, `consumer_key`, `consumer_secret`, `passkey`, `is_active`, `all_branches`, `branch_ids`) | `settings.integrations`, full sign-in, no support session; empty secrets keep the saved ones; changes clear verification; DELETE switches off an account with history |
| POST | `/api/mpesa/accounts/{id}/test` · `/test-prompt` (`phone`) | credentials check · KSh 1 prompt (accepted = verified) |
| PUT | `/api/mpesa/accounts/{id}/stk` (`enabled`) | 422 *Verify the account first* until verified |
| GET | `/api/mpesa/activity?status=attention` | requests with outcome (phones masked), sales needing attention |
| POST | `/api/sales/stk` (`phone`, `sale`: the `POST /api/sales` body with `payment.method = mpesa` and `client_ref`) | validates, holds stock, sends the prompt; returns the waiting sale (or the completed sale for that cart) |
| GET | `/api/sales/stk/{id}` | status (`awaiting`, `completed` with `sale`, `failed`, `cancelled`, `timeout`, `attention`); checks Safaricom after 20 s |
| POST | `/api/sales/stk/{id}/cancel` · `/complete` | stop waiting (stock released) · complete a paid sale flagged for attention |
| POST | `/api/webhooks/mpesa/a/{account}/{token}` | Safaricom callback (secret per account) |
| POST | `/api/webhooks/mpesa/{secret}` | Safaricom callback for the platform's Railway configuration (`MPESA_CALLBACK_URL`) |
| GET | `/api/mpesa/platform` | platform owner: environment, shortcode, masked callback URL, problems |
| POST | `/api/mpesa/platform/test` · `/test-prompt` (`phone`) | platform owner, full sign-in: OAuth check · KSh 1 prompt through the Railway configuration |

`GET /auth/me` → `integrations.mpesa_stk`, `integrations.mpesa_stk_branches` (null = every branch).

## Sessions & automatic logout ([module 30](modules/30-session-timeout.md))

| Method | Path | Notes |
|---|---|---|
| POST | `/api/auth/activity` | heartbeat after real input; returns `idle_seconds`, `warning_seconds` |
| POST | `/api/auth/logout` (`reason`: `inactivity` or other) | ends this session (audited `logout` / `session_expired`) |
| GET / PUT | `/api/security/sessions` (`idle_minutes`, `warning_seconds`, `role_minutes[{role_id, minutes}]`) | `users.manage` to read; administrators, full sign-in, no support session to change; GET adds `platform` limits and `mine` |

Every staff request is checked against its session. Idle past the limit (or ended for inactivity) → 401
`session_expired` (*Session expired due to inactivity. Please log in again.*); signed out, replaced, past the longest
session or a token without a session → 401 `unauthorized` (*Please sign in to continue*). Send `X-User-Activity: 1` only on
requests a person made; others never extend a session. `GET /auth/me` returns `session: {idle_seconds,
warning_seconds}`. `/api/platform/security` also carries `idle_default_minutes`, `idle_min_minutes`,
`idle_max_minutes`, `warning_seconds` and `max_session_hours`.

## Quick Login PIN ([module 28](modules/28-quick-login-pin.md))

| Method | Path | Notes |
|---|---|---|
| GET | `/api/auth/quick-pin` | available / reason, set, minimum length, trusted devices, `quick_session` |
| POST | `/api/auth/step-up` (`pin`) | Quick PIN session → full session after the full PIN is confirmed (returns `token`) |
| POST | `/api/auth/quick-pin/offer/dismiss` | the first-login Quick PIN offer is not shown again |
| PUT / DELETE | `/api/auth/quick-pin` (`current_pin`, `quick_pin`, `device_name`) | full sign-in; returns `device_token` once · switch off (devices revoked) |
| POST | `/api/auth/quick-pin/devices` (`current_pin`, `device_name`) · DELETE `/{id}` · POST `/revoke-all` | trust this device · remove one · sign out everywhere |
| POST | `/api/auth/quick-login` (`device_token`, `pin`) | public, rate-limited; 400 wrong PIN, 403 locked, 422 *Full sign-in needed* |
| POST | `/api/users/{id}/quick-pin/reset` | `users.manage`, full sign-in |
| GET / PUT | `/api/security/quick-pin` (`enabled`, `role_ids`, `passkeys`) | business rule (administrators, full sign-in); also `users_with_passkeys` |
| GET / PUT | `/api/platform/security` | platform rules (`passkeys_enabled` too) |

Any endpoint needing a full sign-in answers a Quick session with 422 *Full sign-in needed*.

## Face ID & biometric login ([module 37](modules/37-face-id-biometric-login.md))

| Method | Path | Notes |
|---|---|---|
| GET | `/api/auth/passkeys` | available / reason, enabled, registered devices (`id`, `credential_id`, `name`, `created_at`, `last_used_at`), `quick_session`, `rp_id`, `user_handle` |
| POST | `/api/auth/passkeys/register/start` (`current_pin`) | full sign-in + full PIN; returns `challenge_id` and WebAuthn creation `options` |
| POST | `/api/auth/passkeys/register/finish` (`challenge_id`, `credential`, `device_name`) | verified; returns `id`, `credential_id` |
| DELETE | `/api/auth/passkeys/{id}` · POST `/api/auth/passkeys/disable` | remove one · switch off (all removed); full sign-in needed (roadmap 155) |
| GET | `/api/auth/passkey/support` | public: `enabled`, `rp_id`, so the sign-in page knows whether and where to offer passkeys (roadmap 155) |
| POST | `/api/auth/passkey/login/start` (`credential_id`, optional) | public, rate-limited; empty: the device offers its own passkeys (`discoverable: true`); 422 *Full sign-in needed* / *Face ID & biometrics unavailable* |
| POST | `/api/auth/passkey/login/finish` (`challenge_id`, `credential`) | public; `{token, profile, quick: true, credential_id}`; 400 failed check, 422 *Request expired* / *Passkey not recognised* |

## Stock balances from Excel ([module 07](modules/07-stock.md))

| Method | Path | Notes |
|---|---|---|
| GET | `/api/onboarding/stock_balances/template` (`branch_id`) | *Adjust & count stock*; prefilled workbook (+ Item Barcode Details); audited |
| POST | `/api/onboarding/stock_balances/upload` | the onboarding upload; rows carry `current_qty`, `difference`, `change` |
| GET | `/api/onboarding/stock_balances/batches` | this business's balance uploads with their results |

Posting, progress, error report and approval are the onboarding batch endpoints (`/api/onboarding/batches/{id}/…`).

## Item barcodes & labels ([module 38](modules/38-item-barcodes-labels.md))

| Method | Path | Notes |
|---|---|---|
| POST | `/api/barcodes/generate` (`product_id`, `quantity` 1–500) | *Generate item barcodes*; individually tracked products; `{codes, label: {business, product}}` |
| POST | `/api/barcodes/labels` (`codes` · `stock_item_ids` · `product_id` + `branch_id`) | *Print & reprint labels*; full codes for printing only; audited |
| POST | `/api/barcodes/replace/prepare` (`stock_item_id`) | *Replace item barcodes*; in-stock item; → proposed `code`, `masked`, `current`, `approval_required`. The item does not change |
| POST | `/api/barcodes/replace` (`stock_item_id`, `reason`, optional `code`, `base_masked`) | *Replace item barcodes*; → `status` `saved` (old retired, in history) or `pending` (`approval_id`, item unchanged). Saving the same `code` again changes nothing. Without `code`, one is issued |
| POST | `/api/barcodes/replace/cancel` (`code`) | *Replace item barcodes*; retires your own unused proposed code |
| POST | `/api/barcodes/label-existing` (`product_id`, `branch_id`) | *Generate* + *Receive stock*; one code per unlabelled unit on hand |
| POST | `/api/barcodes/reveal` (`stock_item_id`) | *Reveal full item barcodes*; audited |
| GET | `/api/platform/barcodes/capacity` | platform owner; issued / on items / remaining / percent / warning |
| GET | `/api/stock/items/{id}/history` | an item's barcode history (list rows are masked) |

`POST /api/stock/receive` takes `labels_attached` and `labels_verified` for S'Shop-generated codes. Sale lines (`/api/sales`,
exchanges) take `scan_source` (`scanner` / `camera` / `manual`); order completion takes `barcodes[].sources`. Item barcodes in
every other response are masked (`****047`).

## Tenants & secure access ([module 27](modules/27-tenants-and-secure-access.md))

| Method | Path | Notes |
|---|---|---|
| GET | `/api/platform/accounts` | platform owner: tenants with totals, status, billing status, next due |
| GET / PUT | `/api/platform/accounts/{id}` | tenant detail (businesses, people, sessions, websites, policies); edit name, notes, primary administrator |
| POST | `/api/platform/accounts/{id}/status` (`status`, `reason`) | every business of the tenant; platform-owned refused |
| POST | `/api/platform/accounts/{id}/businesses` (`name`) | another business; the primary administrator is linked as its administrator |
| POST | `/api/platform/tenants/{id}/account` (`account_id`) | group a business under another tenant |
| POST | `/api/platform/tenants/{id}/support` (`pin`, `reason`, `scope` view/full, `minutes` 15–480) | `{status: "active", token, profile}` or `{status: "requested", id}` |
| POST | `/api/platform/support/{id}/start` (`pin`) · `/end` | start an approved session · end / withdraw (returns the home session) |
| GET | `/api/platform/support?account_id=` | the platform owner's sessions |
| GET | `/api/platform/security-audit?tenant_id=&session_id=&kind=all\|sessions\|changes\|refused&period=&from=&to=&limit=&offset=` | roadmap 182: the Platform Security Audit Trail — `items` (events), `total`, `sessions` (with `changes`, `refused`, `reads`); platform administrators from their own business only |
| POST | `/api/platform/tenants/{id}/open` | own business only (others: 422 *Support access needed*) |
| GET | `/api/support-access` · PUT `/policy` (`notify` / `approval`) | business administrators |
| POST | `/api/support-access/{id}/approve` · `/deny` · `/revoke` | `users.manage`; never from a support session |
| POST | `/api/auth/switch-business` (`tenant_id`) | same tenant only; the profile lists `businesses` and `linked_from` |
| GET | `/api/users/linkable` · POST `/api/users/link` (`user_id`, `role_id`, `all_branches`, `branch_ids`) | people of the tenant's other businesses |
| GET | `/api/platform/activity?account_id=` | adds the tenant filter and the `support` activity |

## Order alerts (roadmap 69)

| Method | Path | Notes |
|---|---|---|
| GET | `/api/notifications` | adds `new_orders`: orders still *New* in the user's orders scope (0 without `orders.view`) |
| PUT | `/api/auth/preferences` | adds `notify_new_orders` (default on), `in_app_alerts` (on), `sound_alerts` (off) |

## Receipts ([module 26](modules/26-receipts-and-reconciliation.md))

| Method | Path | Notes |
|---|---|---|
| GET | `/api/sales/{id}/receipts` | `sales.print` + visibility; original + adjustment receipts (snapshots), customer mobile / email |
| POST | `/api/receipts/{id}/link` | secure share URL `…/r/{token}` |
| POST | `/api/receipts/{id}/email` (`to`, `pdf` base64) | PDF ≤ 2 MB; sent from the business's name; 20 per user / 10 min; returns `email_status` |
| POST | `/api/sales/{id}/share` | WhatsApp: short message with the secure link; `sent` only when the Business API confirmed |
| GET | `/api/r/{token}` | public, rate-limited; one receipt's snapshot |
| GET | `/api/receipt-assets/{sha256}` | logos as issued (immutable, cached) |
| POST | `/api/sales/{id}/exchange` | when approval is needed: `{pending_approval, approval_id}`, executed on final approval |

## Onboarding & account recovery ([module 24](modules/24-onboarding-and-recovery.md))

| Method | Path | Who |
|---|---|---|
| POST | `/api/access-requests` (+ `estimated_users`) | public |
| GET | `/api/platform/access-requests?status=` (each item: `emails`, `activation`) | platform owner |
| GET | `/api/platform/access-requests/{id}` (login details, activation, email history) | platform owner |
| POST | `/api/platform/access-requests/{id}/approve` → `temporary_pin` (once), `email_status`, `wa_phone`, `message` | platform owner |
| POST | `/api/platform/access-requests/{id}/reject` (`reason` for the applicant, `note` internal) | platform owner |
| POST | `/api/platform/access-requests/{id}/resend-welcome` · `/issue-pin` | platform owner |
| POST | `/api/platform/emails/{id}/retry` | platform owner |
| POST | `/api/auth/forgot` (`email`) — always the same answer | public |
| POST | `/api/auth/link` (`token`) — purpose of a set-up / reset link | public |
| POST | `/api/auth/set-pin` (`token`, `pin`) | public |
| POST | `/api/auth/request-status` · `/api/auth/request-status/resend-setup` (`token`) | public |
| POST | `/api/auth/change-pin` → `token` (a fresh session; other sessions end) | signed in |
| POST | `/api/webhooks/resend` (Svix-signed) | Resend |

## Website Add-On — management ([module 23](modules/23-website.md))

| Method | Path | Permission |
|---|---|---|
| GET | `/api/website` | `settings.integrations` or any `website.*` |
| POST | `/api/website/request` | `settings.integrations` |
| PUT | `/api/website/draft` (`config`, `base_updated_at`) | per changed part |
| POST | `/api/website/publish` · `/api/website/discard` | `website.publish` |
| GET | `/api/website/versions` | any website access |
| POST | `/api/website/versions/{version}/restore` | `website.publish` |
| PUT | `/api/website/prices` (`show_prices`) | `website.products` |
| GET | `/api/website/catalogue` | `website.products` / `categories` / `content` / `view` |
| GET | `/api/website/access` · PUT `/api/website/access/{user_id}` | `users.manage` (read: also `website.view`) |
| GET/POST | `/api/website/media` (multipart: `kind`, `name`, `blurry`, `upload_ref`, `file`, `thumb`) | `website.media` / `website.photos` |
| PATCH/DELETE | `/api/website/media/{id}` | `website.media` / `website.photos` |
| GET/PUT/DELETE | `/api/website/domain` · POST `/api/website/domain/check` | `website.domain` (read: also `website.view`) |
| GET | `/api/website/analytics?period=today\|7d\|30d\|90d\|custom&from&to` | `website.analytics` |
| POST | `/api/platform/tenants/{id}/website` (`activate` \| `decline` \| `disable`, `reason`) | platform owner |
| PUT | `/api/platform/tenants/{id}/website/domain` (`routing_target`) | platform owner |

Website billing uses the billing endpoints with `"service": "website"` (`PUT /platform/tenants/{id}/billing-plan`,
`POST /platform/tenants/{id}/billing-documents`).

## Website — public

On a custom domain the host identifies the business; on the S'Shop host pass `slug`. `preview=true` with a staff token
of the same business reads the draft.

| Method | Path |
|---|---|
| GET | `/api/site` |
| GET | `/api/site/products?q&category&section=featured\|new_arrivals\|popular&limit&suggest` |
| GET | `/api/site/products/{slug}` |
| GET | `/api/site/media/{id}?size=thumb` |
| POST | `/api/site/identify` · `/api/site/session` |
| POST | `/api/site/orders` (customer session) |
| POST | `/api/site/events` (`visit`, `product_view`, `add_to_cart`, `order_start`) |
| GET | `/api/site/whoami` (domain check) |

Pages: `/s/{slug}/…` or `/…` on a verified domain, incl. `/sitemap.xml` and `/robots.txt`.

## Webhooks (public)

| Method | Path |
|---|---|
| POST | `/api/webhooks/mpesa/{token}` |
| POST | `/api/webhooks/paystack` — `x-paystack-signature` (HMAC-SHA512) required |
| GET | `/api/webhooks/whatsapp` |
| POST | `/api/webhooks/whatsapp` |
