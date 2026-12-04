# S'Shop — product scope & implementation status

**Scope by:** James Sammy · **Platform:** mobile-first retail, inventory, sales & customer-loyalty application
**Living document.** The original scope (“Pablo Niche — Full Product Scope & Functional Requirements”) is kept here
section by section, with how S'Shop implements it. When the scope changes, update this file and the matching module doc.

Status: ✅ implemented · ◐ partly implemented (see note) · ⏳ planned

## Status board

*Kept current with every shipped item — last updated 2026-11-26.* History stays below; this table is only what is
open now. Release history: [release-notes.md](release-notes.md).

**Latest live:** 146 documentation workflow, 147 error alerting, 148 approval eligibility, 149 credential-rotation support
and the 2026-10-21/27 security updates — deployed 2026-10-27 12:58 UTC (`b50c77c`): built from the Dockerfile, health
check passed, start-up clean (`stored credentials checked readable=6 rotated=0 unreadable=0`), new routes answering.
Railway's 20–22 October **security incident** had held every push since 2026-10-19 (builds paused, then Railway's
GitHub App installations were reset; the owner deployed). **Also live:** 150 several approvers per level & Tenant Administrator self-approval (2026-10-27 21:44 UTC, `cab1eb7`; full CI suite — 1,060 checks — passed on `f5f6f0f`, deployed automatically 22:07).
**Also live:** 151 zero/missing price filters, bulk product deactivation and bulk approvals (2026-10-29 10:14 UTC, `051df00`; full CI suite — 1,083 checks — passed; deployed automatically).
**Also live:** 152 review fixes for approvals, bulk actions and two-phase key rotation (2026-10-31 13:45 UTC, `780e4e5`; full CI suite passed; deployed automatically; start-up `readable=6 rotated=0 unreadable=0`).
**Also live:** 153 repeated scanning, counters and tracking models, 154 missing product image filter, and the Excel library security updates (2026-11-04 11:52 UTC, `d190691`; full CI suite and dependency audit passed on the branch and on `main`; deployed automatically; start-up `readable=6 rotated=0 unreadable=0`; new routes and screens confirmed on the live site. Scanning with a real camera and hearing the sounds on real devices is the owner's check below).
**Live, real devices still to confirm:** 155 Face ID, fingerprint and Windows Hello across devices (2026-11-04 13:06 UTC, `a3fcd59`; full CI suite and audit passed on the branch and on `main`; production answers relying party `s-shop.store`, user verification required). It stays ◐ until the owner's real-device matrix is done.
**Also live:** 156 technical SEO foundation (2026-11-04 14:14 UTC, `c5f5b8f`; full CI suite and audit passed on the branch and on `main`; checked on the public site: real content, canonical and structured data in the first HTML of `www.pablo-niche.com`, 404 for unknown pages, its own `robots.txt` and sitemap, app pages `noindex`).
**Also live:** 157 SEO settings and Local SEO (2026-11-04, `c721e1c`; full CI suite and audit passed).
**Also live:** 158 articles and sharing (2026-11-04, `f9ab4b6`; full CI suite and audit passed).
**Also live, off until enabled:** 159 AI-assisted drafts (2026-11-04, `74a844b`; full CI suite and audit passed; scheduled job run on a real server against a stand-in; not yet run against the real AI service, which needs the owner's key).
**Also live:** 160 SEO health and search engines (2026-11-04 16:47 UTC, `f53370f`; full CI suite and audit passed; checked on the public site: first byte about 0.1 s above a bare health check with 1,392 pages in the sitemap).
**Also live:** 161 each website's own favicon (2026-11-04, `deaf804`; full CI suite and audit passed; checked on the public sites: `www.pablo-niche.com/favicon.ico` redirects to the business's logo, its pages link their own icons and manifest, `s-shop.store` serves its own icon unchanged. Uploading was tested in Chrome on a scratch server, not yet on production).
**Also live:** 162 barcode saving, replacing and printing as separate steps (2026-11-05, `fef2f15`; full CI suite and audit passed; production answers on the new routes and serves the new dialog and manual. The signed-in flow was tested on a scratch server in Chrome at desktop and phone sizes, not on production, and not with a physical label printer or scanner).
**Also live:** 163 camera 3-second repeat rule, 164 stock-taking switch, 165 quantity controls, 166 PostgreSQL only (2026-11-18 16:32 UTC, `13da5c1`; full CI suite passed; Rust advisories clean with nothing ignored; production image built locally first; start-up `readable=6 unreadable=0`; new routes answering and the new screens in the shipped app. Camera and quantity controls tested in Chrome with a simulated camera, not yet on real phones).
**Live, real devices still to confirm:** 167 device-aware passkey login, states and failure panel (2026-11-18 19:24 UTC, `e33f7c5`; full CI suite and both audits passed; the new screens in the shipped app, production passkeys on `s-shop.store`; tested in Chrome with a virtual authenticator, not on real phones).
**Also live:** 168 the business's barcode tracking default (2026-11-18 21:15 UTC, `1ccf86d`; full CI suite and both audits passed; the new setting and product-form line in the shipped app).
**Also live:** 169 Product Barcode Nature and the Excel Stock Tracking fix (2026-11-19 05:10 UTC, `f385b66`; full CI suite and both audits passed; the new routes answering and the screen in the shipped app).
**Also live:** 170 converting products that have stock, 171 adjustment type Others, 172 inventory deletion with approval and barcode release (2026-11-19 07:08 UTC, `19174ea`; full CI suite and both audits passed for each; migrations 0048–0050 applied at start-up `readable=6 unreadable=0`; the new routes answering and the new screens in the shipped app. Inventory deletion is on approval by default for every business).
**Also live:** 173 several shared barcodes per product and the Scan Barcode button (2026-11-19 08:42 UTC, `c0f19c1`; full CI suite and both audits passed; migration 0051 applied; the new routes answering and the new receive screen in the shipped app).
**Also live:** 174 Allow Multiple Barcodes per Product (2026-11-19 10:02 UTC, `64fa30d`; full CI suite and both audits passed; the setting in the shipped app).
**Also live:** 175 a short reason is enough to request inventory deletion (2026-11-19 16:04 UTC, `d9da9c9`; full CI suite and both audits passed; *Request Deletion* in the shipped app).
**Also live:** 176 branch prices, branch filters, transfer price confirmation and transfer approval cards (2026-11-19 17:34 UTC, `8713f75`; full CI suite — 1,456 checks — and both audits passed; migration 0052 applied at start-up; the new routes answering and the branch pricing in the shipped app).
**Live, real devices still to confirm:** 177 camera scanning of gold, silver, coloured and light-on-dark barcodes, zoom, guidance and Scan from photo (2026-11-19 19:40 UTC, `088210f`; full CI suite and both audits passed; *Scan from photo* in the shipped app; measured on synthetic barcodes and in Chrome made to decode like iPhone Safari — not yet on real phones or real packaging).
**Also live:** 178 the product sold on each credit sale (2026-11-25 10:18 UTC, `d4deef0`; full CI suite passed; migration 0053 applied, the past sale lines' names recovered from the product edit history).
**Also live:** 179 one item per credit sale, settling with a returned item, swapping a credit item; 181 in-stock products only, cart limited to stock, stock quantity (2026-11-25 12:04 UTC, `ff7c214`; full CI suite — 1,501 checks locally — passed; migrations 0054–0055 applied; the new routes answering and the screens in the shipped app). **Note for the owner:** *Show in-stock products only* is now on for every business, as the brief specified — out-of-stock products are hidden from the website and ordering link until stock arrives; switch it off in Website → Products or Settings → Orders to show them marked Out of Stock.
**Live, real devices still to confirm:** 180 passkey-first sign-in (2026-11-25 12:04 UTC, `ff7c214`; tested in Chrome with a virtual authenticator as Windows and iPhone).
**Also live:** 182 support access limits and the confidential Platform Security Audit Trail, 183 the editable Tenant Administrator role, 184 live customer search at the till (2026-11-25 20:43 UTC, `55f0f29`; full CI suite — 1,561 checks locally — and both audits passed; migration 0056 applied; the new routes answering and the screens in the shipped app). **Note for the owner:** support sessions are no longer added to a business's ordinary audit trail — they are in Settings → Platform → **Security audit** (the business still sees each session in Settings → Security and is notified).
**Also live:** 185 My profile — name, profile photo and the account menu on every screen size (2026-11-25 21:55 UTC, `03e2f84`; full CI suite — 1,580 checks locally — and both audits passed; migration 0057 applied; the new routes answering and the screens in the shipped app).
**Also live:** 186 out-of-stock products hidden from the till per role, Manage branch prices, a price of 0 never sold (2026-11-26 11:19 UTC, `c8d0f06`; full CI suite — 1,605 checks locally — and both audits passed; migration 0058 applied; the new route answering and the screens in the shipped app). **Note for the owner:** the Salesperson role now sees only in-stock products at the till; any product priced 0 (at a branch or as its default) can no longer be sold or ordered until it has a price.
**Also live:** 187 Quick PIN setup refusals shown instead of silent (2026-11-26 12:10 UTC, `e6b02d6`; full CI suite — 1,621 checks locally — and both audits passed; the new dialog in the shipped app). Real iPhone / Android Quick PIN check stays with the owner's device checks.
**Also live:** 188 website publication requests with approval, 189 the role editor saves only real changes (2026-11-26 13:29 UTC, `e34c91a`; full CI suite — 1,638 checks locally — and both audits passed; migration 0059 applied; the new routes answering and the screens in the shipped app). **Note for the owner:** turning the website's price and stock display on or off now needs *Publish website changes* (or the Orders settings permission).
**Also live:** 190 product photos managed from Settings → Website → Products (applied at once by publishers, otherwise after approval), 191 Edit Sale with mandatory approval and corrected receipts (2026-11-26 ~16:40 UTC, `27ac787`; full CI suite — 1,697 checks locally — and both audits passed; migration 0060 applied; the new routes answering and the screens in the shipped app). **Note for the owner:** the same image can no longer be added twice to one product (catalogue and website). *Edit recorded sales* is in the Manager and Supervisor templates for new businesses; existing roles get it in Settings → Roles & permissions → Sales.
**Also live:** 192 barcode reinstatement on Edit Sale, 193 *View own approval requests* (My requests), 194 notifications by role, permission and branch, 195 website product photo framing, 196 split payment with a credit record per item owing (cheapest paid first), 197 receiving across branches and new barcodes (2026-11-27, `247c60d`; full CI suite — 1,763 checks locally — passed; migrations 0061–0062 applied; the new routes answering and the screens in the shipped app). **Notes for the owner:** existing roles kept every notification and their own requests (narrow them per role in Roles & permissions → Notifications / Administration); new roles start with *Receive assigned approval notifications*, *updates on own requests* and *View own approval requests* ticked. A credit cart of several items is now **one sale and one receipt** with a credit record per item owing — it is no longer split into separate sales.
**Also live:** 198 audit fixes — transfers into branches not offering a product, per-item credit swaps, one overdue reminder per sale, *Nobody can approve* alerts (2026-11-27, `4e655b3`; full CI suite — 1,767 checks locally — passed; migration 0063 applied).
**Also live:** 199 every Tenant Administrator permission editable — critical ones confirmed with the PIN, a recovery path, enforced in approvals and notifications (2026-11-27 23:21 UTC, `568d52a`; full CI suite — 1,776 checks locally — passed). **Note for the owner:** switching off *Approve requests* for the Tenant Administrator now really stops them deciding requests — make sure another role can approve first.
**Also live:** 200 inactive products left out of every operational search, list and scan — only Products → Inactive / All shows them; scanning one says it must be reactivated first (2026-11-28 12:54 UTC, `c6985a8`; full CI suite — 1,792 checks locally — passed; the new message in the shipped app).
**Also live:** 201 optional M-Pesa code on credit repayments (duplicates refused, *Verified by M-Pesa* / *Recorded manually*), WhatsApp receipts straight to the customer's chat — app on phones, WhatsApp Web or Desktop on computers, the number asked for when missing (2026-11-28 14:20 UTC, `cce9e67`; full CI suite — 1,800 checks locally — passed; the new dialog in the shipped app). Real Android / iPhone / macOS and an installed WhatsApp Desktop stay with the owner's device checks.
**Also live:** 203 stock receipts checked against those waiting for approval (Stock Receiving Controls, notify approver), 204 full product names wrapping everywhere in the back office (Product Name Appearance) (2026-11-28 15:57 UTC, `b4fed8c`; full CI suite — 1,825 checks locally — passed; the new route answering and the screens in the shipped app). **Awaiting the owner:** 202 receipt printing — approve phases in [receipt-printing-assessment.md](receipt-printing-assessment.md).
**Also live:** 205 Tenant Administrator approval override for every approval type — own requests (cancellations, refunds, expenses included), assigned steps and later levels, with a reason, audited (2026-11-29 20:37 UTC, `b4fb3cd`; full CI suite — 1,839 checks locally — passed; the switch and the card note in the shipped app). **Note for the owner:** with the override on, a Tenant Administrator can approve their own refunds, cancellations, expenses and write-offs — switch it off in Settings → Workflow engine for strict separation of duties.
**Also live:** 206 stock per shared barcode — each barcode's own quantity per branch, enforced at the till and on the server, kept through returns, edits, transfers, counts and write-offs; Stock by barcode on the product page (2026-12-02 13:10 UTC, `dc8cfe6` after `fcbf882`; full CI suite passed; migration 0064 applied). **Note for the owner:** stock that existed before this release is *unassigned* — it still sells under any of the product's barcodes; a stock take by barcode (scan each unit) assigns it so the per-barcode limits apply fully.
**Also live:** 207 strict barcode stock — once a product is counted by barcode at a branch, a scanned barcode sells only its own units (the reported 3-counted / 9-sold case); scans, +, item-sheet quantity, list picks, typed codes, Edit Sale and the server all enforce it; stock takes must put every unit under a barcode; Stock → Barcode check lists affected sales and positions, read-only (2026-12-02 15:54 UTC, `f8a71ac`; full CI suite passed; migration 0065 applied). **Note for the owner:** recount by barcode (scanning every unit) Aventus Creed For Her 75Ml and anything Stock → Barcode check lists; check it for past sales that exceeded a barcode.
**Also live:** 208 transfers by barcode — each barcode's units at the source shown and sent exactly, received under the same barcodes; the last unit can go (source at zero, never below); zero/negative refused; units on transfers awaiting dispatch not promised twice; approval re-checks (2026-12-03 11:04 UTC, `b427968`; full CI suite passed; migration 0066 applied).
**Also live:** 209 Credit Sales — every record shows *receipt · product* (one-item and older credit sales named from their receipt lines), Date recorded before Due date, search by name/mobile/receipt/product name or code, date recorded and due date filters; open credits covering several items in one record are counted and not split (2026-12-04 13:30 UTC, `8d6adda`; full CI suite passed; no migration). **Note for the owner:** review the credits that note counts and settle them individually.

**Next (critical, owner):** rotate credentials — runbook in
[deployment-railway.md → Rotating credentials](deployment-railway.md#rotating-credentials).

| # | Open item | Priority | Owner | Depends on | Next action |
|---|---|---|---|---|---|
| 149 | **Rotate credentials** (Railway security incident) | **Critical** | Owner (app support live) | — | Follow the runbook in deployment-railway.md → *Rotating credentials*, in order |
| 28 | Database backups | High | Owner | Railway plan with backups | Turn on scheduled Postgres backups (daily, keep 7+), then restore one into a scratch database to prove it |
| 29 | Email sender (`MAIL_FROM`) | High — invitations and applicant emails | Owner | `s-shop.store` verified in Resend (DNS records at the registrar) | `MAIL_FROM` exists on Railway; confirm the domain shows *Verified* in Resend and send a test invitation to an outside address |
| — | Real production M-Pesa payment | Medium | Owner | The business's own Till / Paybill credentials | Settings → M-Pesa → *Test STK Push* (KSh 1) in Production |
| 155, 167 | **Real-device passkey check** | High | Owner | iPhone (Safari and home-screen app), Android, Windows | Follow the matrix in [module 37](modules/37-face-id-biometric-login.md#real-device-verification) and report any row that fails |
| 156–160 | SEO checks only the owner can do | Medium | Owner | Google and Bing accounts | Run a product page through Google's Rich Results Test (linked in *Analytics & SEO Health*); set up Search Console and submit the sitemap; run PageSpeed Insights on a phone connection |
| 161 | Favicon on real browsers | Low | Owner | A favicon uploaded on a real website | Settings → Website → Branding & Appearance → Favicon, Publish, then look at the tab in Safari, Firefox and Edge and add the website to an iPhone and an Android home screen. Only Chrome was tested |
| 162 | Barcode replacement with real hardware | Medium | Owner | A label printer and scanner | Replace a label on a real item: Save & Print, scan the new label, check the old one is refused. To require approval, turn on *Item barcode replacement* under Settings → Approvals |
| 163, 165 | Scanning on real phones | Medium | Owner | An Android phone, an iPhone, a webcam | Hold one label in front of the camera: it counts again only every 3 seconds; another label counts at once. Scan once and tap + four times when receiving: 5 units |
| 180 | Passkey-first sign-in on real devices | Medium | Owner | iPhone, Android, Mac, Windows Hello | Set up Face ID / fingerprint sign-in, sign out: the page opens on Continue with Face ID / Passkey; check Sign in with Email Instead, Back, a cancelled check, and a removed passkey |
| 177 | **Gold, silver and glossy barcodes on real phones** | Medium | Owner | iPhone (Safari and home-screen app), Android (Chrome and app), the perfume boxes that failed | Scan each: black on white, white on black, gold on light, gold on dark, silver, glossy box, curved bottle, low light, bright light; note which read and how fast; try *Scan from photo* on any that does not. Report the failures with a photo of the box |
| — | `s-shop.click` | Low | Owner | — | The domain is still attached to the service and answers 503 (*website unavailable*) to every visitor, Bing and scanners. Remove it in Railway (frees a custom-domain slot, see item 30) or make it a business's live domain |
| — | WhatsApp country code decision | Medium | Owner | — | The website's WhatsApp links assume Kenya's code for a number starting with 0 (`web/src/site/lib.ts`): decide how a business elsewhere states its country code |
| 159 | AI-assisted drafts: key and first draft | Medium, optional | Owner | An Anthropic API key | Add `ANTHROPIC_API_KEY` on Railway and to `.railway/railway.ts` as `preserve()`; switch on in Settings → Platform → AI content; make a draft on your own business and judge its quality before allowing others |
| — | Real-device checks | Medium | Owner | iPhone, label printer, scanner | iPhone home screen (128), print and scan item labels (133–138), repeated camera and handheld scanning with sound (153) |
| 30 | `www.s-shop.store` | Low | Owner | DNS; **Railway's custom-domain limit** — the service has 3 (`s-shop.store`, `s-shop.click`, `www.pablo-niche.com`) and Railway refused another on 2026-10-16 | Free a slot (e.g. remove `s-shop.click` if unused) or upgrade the plan, then add it with a CNAME — or redirect `www` at the registrar instead |
| — | *Discard changes?* on screens' own Cancel buttons | Low — decision | Owner | — | Decide yes / no |
| 31 | EU region | Low — deferred by owner | Owner | 28 (tested backup and restore) | Choose a maintenance window |
| 147 | Error alerting — confirm email | Low | Owner | Resend sender (29) | Settings → Errors & alerts → *Send test alert*: the bell and your email receive it |
| — | More than one app instance | Low — not needed yet | Platform | Live events on PostgreSQL `LISTEN/NOTIFY`; one runner for background jobs | Only when traffic needs a second replica; keep one replica until then |
| — | Photo storage | Low | Platform | — | Move product photos and logos from the database to a Railway bucket when their volume grows |

| § | Requirement | Status | Where / notes |
|---|---|---|---|
| 1 | Product vision — Pablo Loyalty becomes one module of a full retail platform (15 core modules) | ✅ | Product name is **S'Shop**. All 15 modules exist; see [modules](README.md#modules). |
| 2 | Multi-branch: per-branch stock, sales, orders, expenses, users, analytics; Current Branch; cross-branch stock visibility | ✅ | [13-branches](modules/13-branches.md). Current Branch chosen at sign-in, switchable in the top bar, validated server-side on every request (`X-Branch-Id`). Other branches' stock is view-only during a sale. |
| 3 | Products: master catalogue, codes, categories, suppliers, photos (default 5, configurable, primary photo, auto-optimised), availability flags, branch applicability | ✅ | [06-products](modules/06-products.md). Photos are resized to WebP in the browser before upload. |
| 4 | Add stock with current qty/value/price shown; quantity default 1, lockable | ✅ | [07-stock](modules/07-stock.md) → Receive stock. |
| 5 | Native barcode support (camera, manufacturer barcodes, per-item tracking, clearance on sale, history) | ✅ | Camera scanning (BarcodeDetector / ZXing) + handheld scanners. Unique active barcode enforced by a database index. Barcode trace in Stock → Barcoded items. |
| 6 | Sales/POS: product picker, item entry with live “difference from marked price”, optional discount, barcode clearance, branch | ✅ | [02-sales-pos](modules/02-sales-pos.md). **One pricing model:** selling price is the truth, discount = marked − selling (typing a discount sets the price), so discounts are never double-counted. |
| 7 | Sales cart with per-line and total figures incl. points to earn | ✅ | Desktop: persistent side cart. Phone: floating cart bar → sheet. Cart survives navigation. |
| 8 | Payments: M-Pesa (STK + manual code), Cash, Credit Sale; more methods configurable | ✅ | [integrations/mpesa](integrations/mpesa.md). Custom methods (e.g. Card, Bank) in Settings → Sales. An M-Pesa code can settle only one payment. |
| 9 | Credit sales with partial repayments, statuses, aging | ✅ | [03-credit-sales](modules/03-credit-sales.md). A deposit can be taken at the moment of the credit sale (roadmap 4a). |
| 10 | Sale completion as one safe transaction (stock, barcodes, customer, loyalty, analytics, receipt) | ✅ | Single PostgreSQL transaction with row locks; retries are idempotent (`client_ref`). |
| 11 | Customer book, search, default fields, configurable custom fields | ✅ | [09-customers](modules/09-customers.md). Mobile numbers normalised to 2547…/2541…; unique per business. |
| 12 | Loyalty & rewards: earn, referral, redemption, expiry, tiers, award periods, Gold/Silver/Bronze, histories | ✅ | [10-loyalty](modules/10-loyalty.md). Every point change is a ledger row. **Change from legacy:** opening a new award round no longer wipes balances or deletes sales; standings are computed from activity within the period. |
| 13 | Stock transfers Draft → Pending Approval → Approved → Dispatched (In Transit) → Received | ✅ | [08-transfers](modules/08-transfers.md). Receipt control can be switched off (dispatch = receive). |
| 14 | Stock position (opening, added, transfers, sold, allocations, returns, adjustments, damaged, closing, value) with filters and alerts | ✅ | Stock → Position, Stock Position report, low/out-of-stock notifications. |
| 15 | Stock adjustments & stock taking, never silently overwrite | ✅ | Every adjustment records reason, user, time, before/after, approver. Recounts re-derive the variance at approval time. |
| 16 | Customer ordering portal per business (`/order/business-name`), mobile identification | ✅ | [05-ordering-portal](modules/05-ordering-portal.md). Optional WhatsApp one-time code verification. |
| 17 | Order catalogue: photo cards, product detail, gallery, quantity, floating cart | ✅ | |
| 18 | Checkout, confirmation, Track My Order | ✅ | Public tracking link `/track/<token>` (unguessable, no account needed). |
| 19 | Order management statuses, events, reserved vs sold stock, completion → sale | ✅ | [04-orders](modules/04-orders.md). Configurable stage (Delivered or Completed) at which the order becomes a sale. Status names are configurable and optional steps can be switched off (roadmap 1b). |
| 20 | My Orders: latest 3, total count, visual progress | ✅ | |
| 21 | Loyalty points (and value) on the portal | ✅ | Toggles in Settings → Loyalty. |
| 22 | Expenses with categories, attachments, approvals | ✅ | [11-expenses](modules/11-expenses.md). Approval rules by amount threshold, category, branch and requester role (roadmap 2). |
| 23 | Dashboard: periods, filters, KPIs, product performance, charts | ✅ | [01-dashboard](modules/01-dashboard.md). |
| 24 | Gold/Silver/Bronze recognition without hard-coded thresholds | ✅ | Customer tiers are fully configurable (name + spend). Product and staff medals: by rank (default) or by configurable per-day targets on sales value or units, scaled to the period viewed (roadmap 3). Award-period winners and top customers stay rank-based. Underlying figures are always shown. |
| 25 | User / employee performance | ✅ | Dashboard staff panel + User Performance report. |
| 26 | Reports (23 templates), consistent filters, PDF & Excel | ✅ | [12-reports](modules/12-reports.md). Excel built server-side, PDF in the browser. |
| 27 | Approval / maker-checker engine, two-stage default, audit | ✅ | [15-approvals](modules/15-approvals.md). Excessive discounts are approved at the counter by supervisor email + PIN. Multi-level chains (up to 5 levels) with a decision trail (roadmap 2). |
| 28 | Granular roles & permissions, branch restriction | ✅ | [14-users-roles](modules/14-users-roles.md). 9 default roles, 40 permissions. |
| 29 | Audit trail, no hard deletes of financial/operational records | ✅ | [17-audit-notifications-search](modules/17-audit-notifications-search.md). Reversals, cancellations, voids and deactivation instead of deletes. |
| 30 | Settings architecture (business, product, sales, stock, order, customer, expense, reports, workflow) | ✅ | [16-settings](modules/16-settings.md). Product fields and order statuses added in roadmap 1. |
| 31 | Mobile-first UI/UX, responsive to desktop, light/dark, Outfit font, no horizontal overflow | ✅ | [ui.md](ui.md). Verified at 390, 820, 1440 and 1920 px. |
| 32 | Mobile navigation Home · Sales · Stock · Orders · More, permission-aware | ✅ | Desktop uses a grouped sidebar instead. |
| 33 | Data-integrity rules | ✅ | Enforced in the database (unique/partial indexes, checks) and in the ledger (row locks). Negative stock only when explicitly enabled. |
| 34 | Stock reservation: physical − reserved = available | ✅ | `stock_levels.reserved`; counter sales respect reservations. |
| 35 | Returns, reversals, corrections, refunds, stock restoration | ✅ | Partial returns and full cancellations reverse stock, value, customer totals, loyalty (incl. referral share), credit. Exchange screen: return + new sale in one step, difference only. |
| 36 | Receipts: view, PDF, print, share | ✅ | Superseded by 65–67: 50 mm stored receipts, email, WhatsApp file share, secure link. |
| 37 | Universal search, Current Branch first | ✅ | Ctrl/⌘ K on desktop, search icon on phones. |
| 38 | In-app notifications; WhatsApp | ✅ | Live via SSE + WhatsApp Cloud API or wa.me links. |
| 39 | Migrate existing Pablo Loyalty data | ✅ | [migration-from-pablo-loyalty.md](migration-from-pablo-loyalty.md) — `sshop import-legacy`. |
| 40 | Reuse stable logic, restructure where needed | ✅ | Legacy points rule (threshold/points-per with product overrides), 50% referral bonus, (own\|referral) display, award tiers and WhatsApp messages preserved. Supabase replaced by the Rust API; PIN auth now hashed (Argon2) with lockout. |
| 41 | Inventory ledger: current stock = Σ movements | ✅ | `stock_movements` + locked `stock_levels` projection. The smoke test asserts they agree. |
| 42–43 | One connected ecosystem; sell in seconds | ✅ | |

## Decisions taken during implementation

1. **Stack.** Rust (Axum/SQLx) for the API and React/TypeScript for the UI. A Rust/WASM UI was considered and rejected
   for now: camera barcode scanning, charts and PDF generation are far more mature in the TypeScript ecosystem.
2. **One deployable.** The Rust binary serves the API, webhooks, live events and the web app — one Railway service.
3. **Photos & attachments in PostgreSQL** (≤3 MB photos, ≤5 MB attachments, resized client-side). Moving to Railway
   object storage (buckets) later only touches `routes/catalog.rs` and `routes/expenses.rs`.
4. **Award periods are non-destructive** (legacy reset all balances and deleted transactions).
5. **Settings are one JSON document per business** with typed defaults — new options never need a migration.
6. **Secrets live in environment variables**, never in Settings (M-Pesa, WhatsApp, JWT).

## Backlog (⏳)

- ~~Custom product fields; configurable order statuses.~~ ✅ done (roadmap 1, 2026-10-03).
- ~~Multi-level approval chains; expense approval rules by category/branch/role.~~ ✅ done (roadmap 2, 2026-10-03).
- ~~Threshold-based medals for products and staff.~~ ✅ done (roadmap 3, 2026-10-03).
- Deposits on credit sales ✅ (roadmap 4a, 2026-10-03); combined exchange screen ✅ (roadmap 27, 2026-10-06).

Added 2026-10-05 (owner request), delivered in this order before the remaining items:

- ✅ **5. Password visibility** — show/hide eye on every PIN/password field (sign-in, new, confirm, reset, supervisor).
- ✅ **6. Compact mobile-first sizing** — tighter, consistent font, input, button, card and spacing sizes on phones,
  scaling up on tablet/desktop; compact sign-in card; Outfit stays the default font.
- ✅ **7. Request access** ([module 18](modules/18-access-requests.md)) — no open signup. Sign-in shows *Interested in accessing S'Shop? Request Access*; the form
  stores the request for platform-admin review, emails `jamosammy@gmail.com`, and shows the confirmation with the
  support numbers 0798 993 404 / 0732 968 898. Nothing is activated until a platform admin approves it.
- ✅ **8. User preferences** (per user) — font (Outfit default, Poppins, Inter, Roboto, Nunito) and display currency
  (KES default, USD, EUR) with live exchange rates; the active currency is shown once in the profile and figures are
  shown without repeated currency symbols.
- ✅ **9. Languages** — English, Swahili, French, Arabic (right-to-left), per user: translation system, language
  preference + sign-in picker, full RTL layout, every screen (roadmap 26), and every server message — 244 fixed messages
  and 66 messages with values ("Only {} × {} in stock"), matched as templates so the values are kept and known words
  inside them (statuses, record names) are translated too.
- ✅ **10. Mobile-first UI/UX refinement** (2026-10-05) — one design language across the app: shared tokens for type,
  control heights, radius, card padding, bottom-nav height and overlays; Outfit everywhere (tabular figures for
  numbers); compact primitives (buttons, inputs, selects, textareas, cards, KPI cards, lists, chips, sheets, dialogs,
  bottom nav); tables scroll inside their card; light and dark verified on every main screen at phone and desktop
  widths. Ongoing: screen-by-screen polish as remaining modules are translated. Screen-by-screen pass (2026-10-06): every main screen checked on phone and desktop in light and dark — no overflow,
  no page errors; refinements: comparison hint only with a figure, credit summary side by side on phones, approval
  summaries no longer repeat the amount, transfers received short/damaged marked in the list.
- ✅ **11. Camera & barcode scanning** (2026-10-05) — one shared scanner (camera full screen on phones, handheld,
  manual) for sales, receiving, transfers, counts, returns and order completion; scan-to-cart with qty increments and
  per-unit validation; other-branch availability; *Barcode not found* → Scan again / Search / Assign barcode
  ([module 19](modules/19-barcode-scanning.md)). Fixed on the way: camera scanning never started (video element
  mounted after the camera effect ran); orders with tracked products could not be completed; cost prices were exposed
  to users without financial access in product and stock endpoints.
- ✅ **12. Platform branding** — tenant brand top-left, *Powered by S'Shop* top-right on larger screens (More page on phones).
- ✅ **13. Businesses & demo data** — platform admins open any business (audited, banner, return); repeatable
  Pablo Niche demo business built through the real API ([module 20](modules/20-platform-and-demo.md)). Keep extending
  the demo as modules land.

Added 2026-10-05 after the analytics / access / operations gap review ([gap-review-2026-10.md](gap-review-2026-10.md)):

- ✅ **14. Access & personal analytics** — `staff.view_others` with server-side scoping of sales, dashboards and reports;
  **My Dashboard**; permission-aware **Recent activity**; `sales.print`; settings access per area; role deactivation.
- ✅ **15. Leaderboards** — products (value, units, sales, orders, profit/margin) and staff (value, units, transactions,
  orders processed, average sale, customers served/acquired, discounts, credit) with period/branch filters and medals.
- ✅ **16. Workspace** — working days and operating hours (business-wide, branch overrides), cross-midnight
  **business date** stored with each transaction and used by dashboards, reports and performance.
- ✅ **17. Geofencing** — branch coordinates and radius; *anywhere* (default) or *at the branch* for selected actions,
  enforced on the server, with a bypass permission and the location in the audit trail.
- ✅ **18. Transfer receipt with discrepancies** — short/damaged quantities recorded on receipt with a reason.

Added 2026-10-06 (owner requests and the [production readiness audit](production-readiness-2026-10.md)):

- ✅ **19. Strict barcode clearance at Record Sale** — every scan checked on the server before *Add to cart* (product,
  branch, status, duplicates) with titled errors; exact unit locked and cleared at checkout ([module 19](modules/19-barcode-scanning.md)).
- ✅ **20. Credit sale recall** — goods back to the original branch, re-scan of tracked units, balance revised,
  overpayment refunded or kept as customer credit, audited, approval workflow ([module 03](modules/03-credit-sales.md)).
- ✅ **21. S'Shop dropdowns** — one dropdown component for the whole app (panel / bottom sheet, search, check marks).
- ✅ **22. Reliable product photos** — shared picker with previews and limit, per-photo results, retry-safe uploads;
  *Add photos* on Receive stock ([module 06](modules/06-products.md)).
- ✅ **23. Production safety** — security headers (CSP, HSTS …), CI on every push with Railway *Wait for CI* on.
- ✅ **24. Hardening** — cross-business attack tests (32 kinds of request refused, nothing changed), tenant id on
  id-based writes in route handlers, per-client rate limits (429), database check in `/healthz`, forged
  `X-Forwarded-For` no longer trusted.

Then, in this order:
- ✅ **25. Offline POS** — installable app shell; cash-style sales saved on the device and synced at their real time
  (idempotent `client_ref`), refusals listed for retry/discard ([module 02](modules/02-sales-pos.md)).
- ✅ **26. Languages** — finish roadmap 9: buttons, chips, badges, placeholders, list headers, toasts and error titles
  translate centrally; screen text wrapped; Swahili, French and Arabic for every visible string.
- ✅ **32. M-Pesa at Record Sale** (owner request 2026-10-06) — two separate flows: *manual* (number and confirmation
  code both optional) and *STK Push* (number required → push → confirmed result). Push STK shown always, disabled with
  *STK not configured* when the integration is not active; never blocks a manual M-Pesa sale.
- ✅ **33. Ordering link — Show product prices** (owner request 2026-10-06) — Settings → Orders & ordering link, ON by
  default; when OFF, prices are hidden (and not sent) everywhere on the customer ordering link — cards, details, cart,
  checkout, order history and tracking; staff screens unaffected.
- ✅ **27. Combined exchange screen** — return + new sale in one step, difference paid or refunded; exchange
  payments net to zero ([module 02](modules/02-sales-pos.md)).

Added 2026-10-07 — **Platform Owner, Tenant Monitoring & Billing** (owner request, delivered 2026-10-07; [module 21](modules/21-platform-billing.md)).
Platform Owner functionality stays separate from tenant administration: a Tenant Admin never gains Platform Owner
access or sees another business's billing or activity. Built in this order:
- ✅ **34. Tenant directory** — per business: name, status, admins and contacts, branches and locations, signup /
  onboarding details, activation date, billing model, subscription status, last payment, next due, outstanding.
- ✅ **35. Tenant activity monitoring** — sign-ins, failed sign-ins, sales, stock counts, transfers (existing audit
  trail) filtered by business, branch, user, activity and date range; the platform owner can reset a tenant admin's PIN
  (audited).
- ✅ **36. Activate / deactivate / reactivate** — confirmation + reason; deactivation blocks sign-in, ends sessions,
  disables the ordering link and blocks new transactions while keeping all data; every change in the platform audit.
- ✅ **37. Billing models & documents** — per business *Subscription* (amount, monthly / quarterly / semi-annual /
  annual / custom, start, next due, grace period, auto-renew) or *One-off* (amount, paid, payment date, optional
  maintenance fee with its own frequency and next due); quotation → invoice → payment → receipt (downloadable).
- ✅ **38. Paystack** — credentials only in environment variables; the server initiates, verifies, receives the webhook
  (signature checked) and reconciles; only a verified payment marks an invoice paid and moves the period / next due.
- ✅ **39. Tenant Billing** (Settings → Billing) — model, amount, status, last payment, period covered, next due,
  outstanding, invoice / payment / receipt history; vendor bank details (masked); *Pay now* for one outstanding invoice.
- ✅ **40. Platform billing dashboard** — active, deactivated, paid, due soon, overdue, subscription revenue,
  maintenance due, with drill-down per business.

Added 2026-10-07 — **Tenant-specific & module-based billing** (owner request, delivered 2026-10-07;
[module 21](modules/21-platform-billing.md)). Reuses the billing built in 37–40; one billing implementation for every
screen, the session check and the background job:
- ✅ **41. Module-based packages** — *Full platform* (default) or *Selected modules* (Sales/POS, Orders, Stock &
  Inventory, Customers, Loyalty, Credit Sales, Expenses, Reports & Analytics). Excluded modules are refused by the server
  on every request (and inside a sale: credit payment, points redemption; the ordering link needs Orders) and hidden in
  the web app through the same permission check.
- ✅ **42. Tenant-specific pricing** — per business: model, package, base price (or per-module prices), frequency,
  currency, discount (percentage or fixed), tax (yes/no + %), start date, next billing date, grace period; shown as
  Base → Discount → Tax → Amount payable, and carried on every invoice and PDF.
- ✅ **43. Free, trial & grace** — free access (billing off, business active), trial (start, end, modules; billing
  starts the day after, audited when it ends), grace days plus explicit grace extension, optional automatic suspension
  when overdue (sign-in and Billing still work so the business can pay; lifted on payment).
- ✅ **44. Billing statuses** — Platform owned, Trial, Free, Active subscription, One-off paid, Payment due, Maintenance
  due, Grace period, Overdue, Suspended — used by the dashboard, the business's Billing page, the session and the jobs.
- ✅ **45. Platform owner's protected business** — ownership *Platform owned* (set at start-up for businesses of
  `PLATFORM_ADMIN_EMAILS`): never deactivated or suspended, no plans, invoices or payments, complete platform — enforced
  in the API and by database triggers.
- ✅ **46. One-off & maintenance** — one-off fee (or *paid on* for payments made before), independent maintenance fee
  with its own frequency, tax and discount; a one-off plan never produces subscription invoices. Every pricing, module,
  discount, tax, trial/grace, free-access and status change is audited with previous and new values.

Added 2026-10-07 (owner requests, delivered 2026-10-07; [module 22](modules/22-actions-and-quick-actions.md)):
- ✅ **47. Action button states** — one reusable action-state component for the whole app instead of per-page button
  logic: each action derives visibility, enabled state, label, processing and result from permissions, record/workflow
  state, unsaved changes, validation, configuration and connectivity (Ready → Processing → Success/Error → next state);
  short contextual disabled labels (*Nothing to save*, *Select a file*, *Nothing to receive*, *STK not configured* …);
  no double clicks, no success before the server confirms, work kept on failure; duplicate submissions also refused
  by the server for every endpoint.
- ✅ **48. Floating quick sale** — a small warm-brown *Record Sale* bubble (centre-right) on operational screens for
  users who may record sales (permission, Sales/POS module, branch, trading hours/location, offline rules), opening the
  existing Record Sale screen; *User preferences → Quick actions*: draggable ON/OFF (default OFF), position remembered
  per device and snapped to the nearest edge, tap vs drag never confused; built as a reusable floating quick action.

Added 2026-10-08 (owner request, delivered 2026-10-08; [module 15](modules/15-approvals.md)):
- ✅ **49. Workflow changes reach pending approvals** — audit found the engine read workflows by position (🟡 partial:
  steps inserted before a completed one shifted history, removed steps left requests decidable by any approver, no
  notifications, no sync audit). Steps get stable ids; each pending request keeps its own chain and every decision
  records its step; saving a workflow reconciles pending requests of that action — completed steps kept and never
  repeated, the request moves to the first step not yet approved (never back to the start, never auto-approved),
  new approvers notified and queues refreshed, out-of-order or fully-approved cases flagged for an administrator,
  every change audited (who, previous/new workflow, affected requests, previous/new next approver).

Added 2026-10-08 (owner request):
- ✅ **50. Larger floating sale bubble** — radius 1.5× (66 px phones/tablets, 72 px larger screens), icon scaled and
  centred, edge tuck scaled to 21 px; position, dragging, tap-to-open, permissions and responsiveness unchanged.

Added 2026-10-08 — **Website Add-On** (owner requests: *Complete Tenant Website, Marketing Storefront & Online Ordering*
and *Premium Website UI/UX, Product Pricing, User Access, Themes & Shopping Experience*; [module 23](modules/23-website.md)).
An optional, billable, standalone branded website per business — S'Shop stays the engine behind it (products, orders,
customers, stock, payments). Built in this order, reusing the ordering link, products, orders, billing, roles and audit:
- ✅ **51. Website service** — *Settings → Integrations → Website* locked until activated; *Request Website Service* →
  platform owner (email + in-app) → approve / decline / activate / disable; billed through the existing engine as its own
  service (one-off, subscription, maintenance, trial, grace, tax, % / fixed / 100% discount); disabling keeps everything
  and shows *Temporarily unavailable*; POS and operations unaffected.
- ✅ **52. Website Management Centre** — Overview · Content · Design · Products · Categories · Services · Testimonials ·
  Media · Users & Access · Domain · SEO · Analytics; draft → preview (mobile / tablet / desktop) → publish, discard,
  publication history and rollback; branding (logo, colours with contrast checks), typography (Outfit, Poppins, Inter,
  Roboto, Nunito; compact / balanced / spacious), style (modern / minimal / elegant / bold), light / dark / both;
  navigation (show / hide / reorder / rename), home sections (show / hide / edit / reorder), about, contact, social,
  cookie consent; website permissions granted to existing users without operational access; everything audited.
- ✅ **53. Public website** — mobile-first, fast, accessible, independently branded: home (hero, featured, new arrivals,
  most popular, promotions, categories, services, testimonials carousel, CTA), about, products (search with suggestions,
  categories, grid / carousel), product detail (gallery, availability, quantity), services, contact, cart → existing
  S'Shop ordering (customers, orders, branch, stock, loyalty); SEO metadata, sitemap and canonical URLs from the server.
- ✅ **54. Website products & pricing** — S'Shop products as the source: publish / feature / reorder, marketing name and
  description, badges, categories presentation, own gallery or the product's photos (default 5), website-wide price
  visibility (= the ordering-link setting) with per-product override (inherit / show / hide) and hidden-price action
  (enquire / contact / WhatsApp / order); hidden prices never leave the server.
- ✅ **55. Media library & image quality** — tenant-isolated uploads (logos, banners, products, services, testimonials,
  about, promotions), responsive sizes, quality checks (✓ good / ⚠ warning / ✕ cannot upload).
- ✅ **56. Custom domains** — add, check, DNS instructions (type / name / value, copy), verify ownership and routing,
  states (unconfigured … active / misconfigured); the verified domain alone decides the business.
- ✅ **57. Website analytics** — visitors, product views, most viewed, add-to-carts, order starts, completed orders,
  conversion by period; orders reconcile with S'Shop orders.

  Built 2026-10-08 as specified. Details, permissions, domain states and tests: [module 23](modules/23-website.md).
  Additions found while building: a product's hidden price is hidden on the ordering link, order history and tracking
  too (one rule everywhere); website revenue on the platform billing dashboard; automatic domain attachment needs
  `RAILWAY_API_TOKEN` (otherwise the platform owner records the routing target).

Added 2026-10-08 — **Onboarding & account recovery** (owner requests: *Automated Onboarding Emails & WhatsApp Access
Notifications*, *Approved Access Credentials & Intelligent Login Feedback*, *Self-Service PIN/Password Reset for All
Users*; [module 24](modules/24-onboarding-and-recovery.md)). Audit first: the owner's request email existed (plain text,
best effort, a yes/no flag); applicant acknowledgement, welcome, rejection and reset emails, delivery tracking, resend,
PIN expiry / forced change and self-service reset were missing.
- ✅ **58. Onboarding emails with delivery tracking** — owner email with every detail incl. **estimated users** (new form
  field) and in-app notification; applicant acknowledgement; welcome email with a single-use set-up link (never the PIN);
  courteous rejection email with an optional reason (internal note never sent); responsive branded HTML + text; every
  email logged (queued → sent / failed / skipped, then delivered / delayed / bounced / complained via the signed Resend
  webhook); retry; notification history on requests and businesses; a failed email never undoes an approval.
- ✅ **59. Approved access credentials** — *Business Activated* modal with email status, *Resend Email*, *Copy Message*
  and WhatsApp opening the administrator's chat (254… format) with the message composed and without the PIN; one-time
  PINs expire after 72 h, work until replaced at first sign-in (server-enforced) and end older sessions; approved cards:
  *View Login Details* (receipt-style slip: activation status, last sign-in, email delivery), *Resend Welcome Email*,
  *Issue New One-Time PIN* (confirm, shown once, audited without the PIN), WhatsApp.
- ✅ **60. Self-service PIN / password reset for every user** — *Forgot PIN / Password?* on sign-in → neutral answer →
  single-use 30-minute link (hashed, in the URL fragment) → new PIN → all sessions end → confirmation email; rate-limited,
  no account discovery, audited; changing one's own PIN also ends other sessions; support route when the email is lost.
- ✅ **61. Applicant status at sign-in** — never revealed on a failed sign-in (neutral message + *Check your request
  status*); an emailed status link (proof of ownership) shows pending / approved (with *Resend Setup Instructions*) /
  rejected (no internal notes), each with Call / WhatsApp support contacts.

Added 2026-10-08 — **Sales ownership & data visibility** (owner request: *Sales Ownership, Ownership Transfers &
Role-Based Data Visibility*; [module 25](modules/25-sales-ownership-and-visibility.md)).
- ✅ **62. Sale Owner vs Recorded By** — every sale keeps who recorded it and who is credited; *Sale Owner: Name ✎* at
  New Sale (default the signed-in user; others only with *Assign sale owner* and only eligible salespeople of the branch,
  re-checked by the server); receipts say *Served by* the owner; reports show both.
- ✅ **63. Controlled ownership changes** — *Change Sale Owner* (reason required) through the workflow engine (default:
  one level, Tenant Administrator; configurable); one pending request per sale; requester never approves; conflict-safe;
  amount, branch, date, payments, stock and receipt untouched; full history and audit. Performance, dashboards,
  leaderboards and reports follow the owner immediately in the sale's original period; business totals unchanged.
- ✅ **64. Data-visibility scopes** — per role and area (sales, dashboards & analytics, reports & exports, leaderboards,
  orders, credit): own records / assigned branches / all branches; one server-side resolver for lists, dashboards,
  reports, exports, leaderboards, search and single records; visibility never grants operations; My Dashboard always
  own; per-user exceptions (scopes, allow / restrict) and default branch, never beyond the granter's own access.

Added 2026-10-08 — **Digital receipts & reconciliation** (owner requests: *Premium Compact Digital Sales Receipt &
Sharing*; *Automatic Receipt & Loyalty Points Reconciliation After Returns and Exchanges*;
[module 26](modules/26-receipts-and-reconciliation.md)). Not KRA eTIMS.
- ✅ **65. Premium compact receipt** — 50 mm, height follows the content; logo → business → branch → contact → SALES
  RECEIPT → compact items → totals & payments → *Served by* (Sale Owner) → thank-you → *Digitally signed by [Business]*
  → small S' mark. One template for screen, PDF, print, image, public link and history; issued once as an immutable
  snapshot (logo content-addressed); receipt configuration with live preview (Settings → Sales & payments).
- ✅ **66. Receipt sharing** — PDF, print, image; email with the PDF attached from the business's name (tracked in the
  email log, audited); WhatsApp: Business API when configured, else the phone's share sheet with the PDF file, else
  WhatsApp with a short message + secure link (never claims *sent* without confirmation); secure, rate-limited
  `/r/{token}` page.
- ✅ **67. Reconciliation after returns & exchanges** — nothing changes until final approval (exchanges now go through
  the `sale.return` workflow instead of being refused); adjustment / exchange receipt linked to the original (original
  preserved) with status, items returned & remaining, refunds, net sale value, approver and loyalty (original, reversed,
  not recoverable — recorded as a liability — and net); reconciliation summary on the sale page; every module reads the
  same records.

Added 2026-10-08 — **Domain check fix & order alerts** (owner reports: *DNS check failing* for s-shop.click; *Real-Time
Website Order Notifications & Sidebar Order Badges*).
- ✅ **68. DNS records named the way providers expect** — diagnosis: the TXT record was created as
  `_sshop-verify.s-shop.click.s-shop.click` because the provider's *Name* field is relative to the domain and the full
  name had been typed. Records now show the **host** to type (`_sshop-verify`, `www`, `@`) with the full name as a
  fallback; *Check now* detects a record saved under the doubled name and says exactly how to fix it (*Saved under the
  wrong name*). Same for Railway's `_railway-verify` record.
- ✅ **69. New-order alerts & Orders badge** — every new order (website, ordering link, staff) notifies, once, the users
  who may manage orders at its branch and whose orders scope reaches it: *New customer order ORD-… · Customer · Branch ·
  items · total*, opening the order. Orange **Orders** counter (sidebar and phone bar) = orders still *New* in the user's
  scope, 99+ above 99, hidden at zero, live over SSE; independent of read state (reading alerts never lowers it,
  confirming the order does). User preferences → Notifications: new-order notifications, in-app pop-ups, sound (chime).

Added 2026-10-08 — **Tenant management & secure business access** (owner request: *Centralized Tenant Management, Secure
Business Access & Multi-Business Architecture*; [module 27](modules/27-tenants-and-secure-access.md)):
- ✅ **70. Tenant accounts** — Platform owner → tenants → businesses → branches → users. Every approved access request
  creates one tenant account and its first business; existing businesses become their own tenant's first business.
  Platform → Tenants: cards (administrator, contacts, businesses, branches, users, status, billing status, next due)
  and a tenant page (overview, businesses & branches, users, billing per business, website services, activity &
  security, access & status). Activate / deactivate a whole tenant (reason, sessions ended, data kept; platform-owned
  tenants protected).
- ✅ **71. Secure business access** — *Open business* no longer switches silently. Two routes: *Sign in as the tenant's
  administrator* (their own PIN, entered by them; the platform never sees or stores it) or *Platform support access*
  (fresh PIN re-entry, reason, scope view-only / full, 15 min – 8 h, the tenant's consent when its policy asks for it,
  banner with countdown, ended by either side at any time, audited start to end). Old acting tokens stop working.
- ✅ **72. Several businesses per tenant, one sign-in** — the platform owner adds businesses to a tenant; a tenant's
  administrator gives a person access to another business of the same tenant (own role, branches and scopes there);
  *Switch business* lists only those businesses and needs no new sign-in; other tenants stay out of reach.
- ✅ **73. Tenant activity** — logins, stock taking, transfers, sales recording, support sessions, billing and status
  changes per tenant, with business / branch / user / date filters; no customer or financial details.

Added 2026-10-08 — **Custom domains & premium storefront** (owner requests: *Tenant Custom Domain & Automatic Website
Mapping*; *Premium Website Redesign, Product Experience, Animations & Seamless Custom Domains*;
[module 23](modules/23-website.md), section 74–77). Audit first: domain
verification, host routing, canonical links, the orders engine on custom domains, 2-per-row phone grids, collections
from real data (*Popular* only from actual sales), header search with suggestions, light / dark / both and the
mobile / tablet / desktop preview already existed (✅).
- ✅ **74. Custom domains everywhere** — *Main website address* switch: the S'Shop address forwards to the business's
  own domain (temporary redirect, so it can be switched back or removed safely; previews stay put); `www.` and bare twins
  of a connected domain forward to it; `/orders` works like `/order`; *Awaiting platform configuration* shown honestly
  when ownership is proven but the hosting side is set up by hand; *Test domain connection*. A domain is never *Active*
  before `https://<domain>` answers from S'Shop for that host.
- ✅ **75. Product photos** — thumbnails made in the browser at upload (480 px) and served with `?size=thumb` on the
  website and in grids (older photos fall back to the optimised original); responsive `sizes`, lazy loading, fade-in
  on load; a branded placeholder (product initial on the brand colours) when a product has no photo or a photo fails —
  never a broken-image icon, never a stock photo.
- ✅ **76. Premium product cards** — image → name → availability (dot) → an action row of its own (price + *Add*):
  nothing floats over names or prices; equal heights per row; three per row on phones switches to a compact card with
  an icon-only *Add* under the price.
- ✅ **77. Animations** — Website → Design → *Animations: Off / Subtle (default) / Standard*: page fade, sections fading
  in on scroll, card hover lift, button press, cart badge bump, *Added to cart · View cart* confirmation; always off
  for visitors whose device asks for reduced motion; CSS only, no animation library.

Added 2026-10-09 — **Automatic Railway domains, premium listings, responsive tabs** (owner requests: *Railway Automatic
Domain Attachment*; *Premium Product Cards, Portrait Photography, Hover Animations & Configurable Pagination* with the
*Default Landing Page* note; *Responsive Settings Navigation & Tab Styling*).
- ✅ **78. Railway automatic domain attachment** — audited against Railway's live GraphQL schema: the integration read
  `RAILWAY_API_TOKEN` server-side only but compared Railway's statuses with values Railway never sends (`VALID` /
  `FAILED` instead of `DNS_RECORD_STATUS_PROPAGATED` / `CERTIFICATE_STATUS_TYPE_ISSUE_FAILED`), took the first DNS record
  as the routing one and looked up `_railway-verify` without the domain — fixed. Now: attach only after S'Shop
  ownership is proven; reuse an existing attachment on the service (`domains` query) instead of duplicating; Railway's
  own records shown by type, host label and purpose (traffic route, certificate challenge); certificate errors explained;
  attach audited; *Active* still only when `https://<domain>` answers for that business. Needs `RAILWAY_API_TOKEN` set
  on the service (not set yet).
- ✅ **79. Responsive tab rows** — one `ScrollRow` for the Website tabs, tenant page, chip filters (period, status
  segments on Orders, Sales, Credit, Customers, Stock, Transfers, Approvals, Leaderboards …), platform billing and
  activity: single row, smooth touch / trackpad / wheel scrolling, ‹ › arrows only when more is hidden that way, faded
  edges, the active tab kept in view, no scrollbar, works in RTL.
- ✅ **80. Premium portrait product cards** — 3:4 frames with the whole product visible by default (contain, neutral
  frame, breathing room; Cover / Square / Landscape still selectable); badges from real data (New / Featured / Offer,
  −X % from a *Was price*, Out of stock); price with the struck-through *was* price; desktop hover: 4 % zoom, card lift and
  brand-tinted border, the next photo, emphasised *Add* (≈250 ms); phones: press feedback; reduced motion respected.
- ✅ **81. Filters, sorting & pagination** — Search · Category · *In stock only* · Sort (Recommended, Newest, Name A–Z / Z–A,
  Price low–high / high–low — price sorts only where prices are shown; hidden prices never reveal their order);
  *Showing 1–10 of 143 products*; server-side pages counted in products (default 10; 6 / 10 / 12 / 16 / 20 / 24 / 30 /
  custom 1–100), Previous · 1 … 5 6 7 … 12 · Next (phones: ‹ Page 2 of 8 ›), page in the URL, filters and sort reset to
  page 1, scroll back to the heading; pagination off = *Load more*. The ordering link gets the same portrait cards,
  sort and pages of 12.
- ✅ **82. Default landing page** — Website → Design: Products (default) · Home · Categories · Services at the root of the
  S'Shop address and custom domains; Home moves to `/home`; every page stays in the menu.

Added 2026-10-09 — **Quick Login PIN** (owner request: *Configurable Quick Login PIN (4–6 Digits)*;
[module 28](modules/28-quick-login-pin.md)).
- ✅ **83. Quick Login PIN on trusted devices** — a 4–6 digit PIN (salted hash) per person, working only on devices they
  trusted after a full sign-in (device secret stored as SHA-256); keypad sign-in with *Use password instead* and
  *Forgot PIN?*; Quick sessions marked — payments, roles & access, PIN and security settings, support decisions and
  platform administration need the full sign-in (also after switching business); locks after repeated wrong PINs,
  device revoked at twice the limit; every trusted device revoked when the full PIN changes or is reset, on *Sign out
  everywhere*, Quick PIN off or reset, or when the business / platform switches it off; platform rules (on/off,
  shortest PIN, session length, attempts, device lifetime) and business rules (on/off, roles); administrators reset but
  never see a Quick PIN; audited without PINs. Gap closed on the way: an administrator's PIN reset now also ends the
  person's older sessions.

Added 2026-10-10 — **Holiday & promotional campaigns** (owner request: *Holiday Greetings, Promotional Banners &
Featured Products*; [module 29](modules/29-holiday-campaigns.md)). Off by default.
- ✅ **84. Campaigns** — 15 occasions with ready-written greetings; templates (Christmas, New Year, hearts, pastel,
  crescent & lanterns, celebration, sale, elegant gold, minimal), colours, background image from the media library,
  CSS decorations, gentle animation (reduced motion respected), height, button; featured products as real best sellers
  (period, category, never invented) or a manual pick, with the website's prices, stock and cart; hero / compact / top
  strip / floating card on chosen pages; dismissible per campaign version.
- ✅ **85. Schedule & lifecycle** — draft · scheduled · live · expired · archived computed from the times in the
  business's timezone (on time, no background job); one campaign at a time by priority; save, preview on mobile /
  tablet / desktop, publish, unpublish, duplicate, archive, delete drafts; version-checked edits; website permissions;
  audited; platform switch and limits.
- ✅ **86. Insights** — views, visitors, product and button clicks, orders and sales attributed (visitor clicked the
  campaign within 7 days before a website order; cancelled orders excluded), side by side per campaign.

Added 2026-10-10 — **Session timeout & automatic logout** (owner request: *Configurable Session Timeout & Automatic
Logout*; [module 30](modules/30-session-timeout.md)).
- ✅ **87. Automatic logout after inactivity** — server-side sessions (every token carries one; ended, expired or idle
  sessions refused with 401 *session expired*, audited); platform limits (default 5 min, range 1–120 min, warning
  30 s, longest session 12 h); business timeout (1/2/3/5/10/15/20/30/60 min or custom) with stricter role timeouts and
  the effective policy shown; only genuine activity counts (heartbeat after real input, `X-User-Activity` on changes;
  background requests, polling, notifications and offline sync never do); warning with *Stay Logged In* / *Log Out
  Now* and an unsaved-changes notice (nothing auto-submitted); one clock for all tabs, wall-clock based for sleeping
  devices; sign-in screen explains the expiry, Quick PIN still offered on trusted devices. Gaps closed on the way: the
  user-menu sign-out now ends the server session, every tab follows a sign-out, and saving other settings never
  writes a timeout the business did not choose.

Added 2026-10-10 — **Product User Manual** (owner request: *Product User Manual & PDF Download*;
[module 31](modules/31-product-user-manual.md)).
- ✅ **88. User Manual PDF** — *Manual ↓* under the sign-in form (no sign-in), `SShop_Product_User_Manual.pdf`: A4,
  Outfit, S'Shop colours, page numbers, cover with title, subtitle and numbered module directory with page numbers,
  then one page per module (one-line description, 5–8 bullets, implemented features only, platform-owner page marked).
  Content in `docs/manual/manual.json`, built by `scripts/manual/build.mjs`, versioned with the release. Gap closed on
  the way: the service worker no longer stores a directly opened file as the offline app page.

Added 2026-10-11 — **Quick PIN dots & testimonial visibility** (owner requests: *Dynamic Quick PIN Dots & Automatic
Centering*; *Testimonials Visibility Toggles & Publishing Controls*).
- ✅ **89. Dynamic Quick PIN dots** — the keypad starts with no dots and shows one centred orange dot per digit entered
  (no empty placeholders, so a 4-, 5- or 6-digit PIN's length is never shown); Backspace, clear, OK and the 6-digit
  maximum unchanged; authentication untouched ([module 28](modules/28-quick-login-pin.md)).
- ✅ **90. Testimonials: two-level visibility** — *Show testimonials* hides the whole section, page and menu link
  without touching each testimonial's setting; *Show this testimonial* works for every testimonial with a status line
  beside it; samples have a *Show in preview* switch (staff preview only, badged, never public) and become genuine only
  after confirmation and with the customer's own words (sample text refused on save); no empty carousel or menu link;
  drafts may be incomplete. Root causes fixed: the sample switch was disabled without explanation, and any switched-on
  sample blocked publishing ([module 23](modules/23-website.md)).

Added 2026-10-11 — **M-Pesa per business & STK Push sales** (owner request: *M-PESA Till Integration & Customer STK
Push*; [module 32](modules/32-mpesa-stk.md)).
- ✅ **91. M-Pesa Till / Paybill per business** — each business's own Buy Goods Till or Paybill accounts (Store / Head
  Office or Paybill number, Till number, account reference, Sandbox / Production) assigned to branches; Daraja
  credentials encrypted at rest (AES-256-GCM) and never shown again; test connection and test prompt (verification);
  STK Push off until verified and again after any change; per-account secret callback URL matched to the request;
  activity log with errors and masked phones. At the till: *Manual M-PESA | STK Push*, customer phone (07 / 01 / 254),
  amount, *Send STK Push* with Pending / Successful / Failed / Cancelled / Timed out, retry, stop waiting, cart locked
  while waiting, no duplicate prompts. The sale is validated in full, its stock held, and completed **exactly once**
  only after Safaricom confirms (callback or status query; late receipts filled in); failures release the stock and
  are kept; paid-but-unrecordable payments are flagged for attention, notified and completed by an authorised person.
  Gaps closed on the way: the platform's `MPESA_*` configuration served every business (customers would have paid into
  one shortcode) — now only the platform owner's own business; the callback overwrote the requested amount — the
  reported amount is kept apart and must cover what is due; test prompts can never pay for a sale; server
  configuration secrets are redacted from debug output.

Added 2026-10-11 — **Daraja Sandbox app in the existing Railway service** (owner request: *Daraja Integration in
Existing Railway Service*; [integrations/mpesa.md](integrations/mpesa.md)).
- ✅ **92. Platform Daraja app from Railway variables** — `MPESA_ENVIRONMENT`, `MPESA_CONSUMER_KEY`,
  `MPESA_CONSUMER_SECRET`, `MPESA_STK_PASSKEY`, `MPESA_SHORTCODE`, `MPESA_CALLBACK_URL` (earlier names still read);
  validated at start-up without ever stopping the server (problem shown and logged); callback URL must be HTTPS with a
  long secret path; OAuth tokens cached and renewed; platform-owner card with masked callback URL, address check, *Test
  OAuth* and *Test STK prompt* (also inside a demo or support session). Serves the platform owner's business and demo
  businesses (so the demo can show STK Push), never customers' businesses. STK Push sales, callbacks, status queries and duplicate protection are those of 91;
  tenants keep their own encrypted production accounts (91).

Health check 2026-10-11 (owner request: *health check of the S'Shop app; detect and fix gaps or bugs*).
- ✅ **93. Health check** — production healthy (health check, sign-in, manual, API and site answer in under 1 s; strict
  CSP, HSTS, framing denied; no errors in the service logs); M-Pesa release live (new routes answer, forged callbacks
  refused); full smoke suite 653/653 and 54 unit tests. Fixed: **jsPDF 3.0.4 → 4.2.1** (critical/high advisories incl.
  HTML injection in new-window output and image-decoding denial of service; receipt and report PDFs verified).
- ✅ **94. Railway config migration (before 2026-12-01)** — `railway.json` (Config as Code) is deprecated and stops on
  2026-12-01. Railway's automatic migration drops the Dockerfile builder and restart policy and renames the service,
  so it is done by hand with the owner: write `.railway/railway.ts` (Dockerfile build, `/healthz` with 120 s,
  restart on failure × 5), `railway config plan`, then apply.
  **Prepared 2026-10-15** (dry run only, nothing changed on Railway): `railway config migrate --service sshop` keeps
  `healthcheck: "/healthz"` + `healthcheckTimeout: 120`, leaves the Dockerfile builder as a comment (fine — Railway
  detects the root `Dockerfile`) and drops the restart policy (Railway's default is also *on failure*, 10 retries
  instead of 5; set 5 in the service settings if wanted). Steps with the owner: `railway link` (project S'Shop,
  production, service sshop) → `railway config migrate --service sshop --apply` (writes `.railway/railway.ts`,
  clears the service's Config File setting) → `railway config plan` (expect only healthcheck settings) → `railway
  config apply` → delete `railway.json`, commit, and confirm the next deploy uses the Dockerfile and passes `/healthz`.
  **Evidence (checked 2026-10-19):** docs.railway.com/config-as-code — "Existing `railway.json` / `railway.toml` files
  continue to work for services that already use them until **2026-12-01** (hard cutoff)"; docs.railway.com/
  infrastructure-as-code — "Existing Config as Code files stop being read on 2026-12-01 (hard cutoff)". The live
  service settings (Railway API, read-only) hold none of what `railway.json` sets: builder **RAILPACK**, no health check,
  no restart policy. So after the cutoff, deploys would go live **without the `/healthz` gate** (a broken build could
  replace the working one). The root `Dockerfile` is still used (Railway uses a root `Dockerfile` automatically:
  docs.railway.com/builds/dockerfiles). Railway CLI 5.57.2 has `railway config migrate` (dry run by default).
  **Migrated 2026-10-19 (owner applied):** the generated file would have **deleted all 25 service variables and
  disconnected the GitHub source** (IaC removes what the file leaves out) — caught in `railway config plan`, never
  applied. `.railway/railway.ts` now declares the GitHub source (main, waits for CI), every variable as `preserve()`
  (names only) and the health check; the applied plan was *0 add, 1 change (healthcheck → `/healthz`, 120 s), 0
  destroy*; a fresh plan reports *already up to date*. `railway.json` removed. How to change settings from now on:
  [deployment-railway.md](deployment-railway.md#railway-settings-as-code-railwayrailwayts).
  **Verified live** (deployment of c75e839, first without `railway.json`): built from the repository `Dockerfile`
  (stages `server` rust:1-bookworm, `web` node:22-alpine, final debian:bookworm-slim), *Healthcheck succeeded*, CI green.
- ✅ **95. Front-end dependency majors** — React Router 6.30 → **7.18** (advisory cleared; every link is absolute, so v7's
  relative-path change does not apply) and Tailwind 3 → **4.3** (configuration in CSS `@theme`). The upgrade tool's
  renames inside non-styling text were reverted (translation keys, the `outline` button variant, the website's
  button-style option, the public site which uses its own `site.css`); Tailwind 3's fixed line heights and the
  buttons' pointer cursor are kept. Regression: 41 screens (desktop, phone, dark) pixel-compared with the Tailwind 3
  build — identical within run-to-run noise — plus the interaction suites (dialogs, sign-in landing, invitations &
  step-up, onboarding import).

Added 2026-10-11 — **Daraja InvalidTransactionType** (owner request: *Fix Daraja InvalidTransactionType Error*).
- ✅ **96. Sandbox and Production kept apart** — Sandbox requests always use Safaricom's test shortcode 174379 as a
  Paybill (the business's real Till and Store numbers are kept for Production, where a Buy Goods Till sends Store →
  `BusinessShortCode` and Till → `PartyB`); each account shows OAuth, *STK request accepted* and *Test payment
  confirmed* separately (OAuth no longer reads as proof of STK); Daraja refusals explained (transaction type, passkey,
  credentials, shortcode, phone, callback); refusals logged with environment, transaction type and shortcodes, never
  secrets. Root cause: a Sandbox account carried the business's real Buy Goods numbers, which Daraja's Sandbox refuses.

Added 2026-10-11 — **Daraja production activation** (owner request: *Daraja Production Activation & Live STK Push*).
- ✅ **97. Production testing actions** — per account and for the platform configuration: *Test OAuth connection*,
  *Test STK Push* (a controlled real payment of KSh 1–100, default 1), *Check payment status* (asks Safaricom at once
  about the latest test) and the STK switch; production Buy Goods requests send Store → `BusinessShortCode`, Till →
  `PartyB`, `CustomerBuyGoodsOnline`; go-live steps documented. Production credentials stay encrypted per business,
  STK never switches on when saved, and S'Shop's own configuration never serves customers' businesses.

Added 2026-10-11 — **Barcodes: manual entry, scanning and inventory validation** (owner request: *Manual Barcode
Entry, Scanning & Inventory Validation Enhancement*; [module 19](modules/19-barcode-scanning.md)).
- ✅ **98. Barcode settings, inline entry, stock takes by barcode** — Barcode settings card (management, manual entry,
  camera, required at stock-in / stocktaking / sales) on the existing settings; one inline *Enter or scan barcode*
  field (stock take, stock-in, Record Sale via Enter in the search box) next to the shared camera scanner; product
  barcodes validated as text (leading zeros kept), unique per business with the clashing product named, enforced by a
  database index created safely once no duplicates remain, conflicts listed in settings; *Generate* a unique in-store
  EAN-13; stock takes count by barcode, unit by unit for tracked products (duplicates, foreign units and unknown codes
  flagged; missing units become loss adjustments through approvals), barcode-only counting when required
  (server-enforced), the session kept on the device until submitted. Gaps closed: tracked products could not be
  counted at all; a refresh lost the count; Enter in the till's search did nothing with a scanned code; product
  barcodes were unique only in application code.

Added 2026-10-11 — **Business onboarding & data migration** (owner request: *Business Onboarding, Excel Bulk Uploads &
Historical Data Migration*; [module 33](modules/33-onboarding.md)). Delivered in phases.
- ✅ **99. Onboarding centre, phase 1** — Settings → Business → Onboarding: migration cutover; Excel templates from the
  real fields (Instructions sheet, required marks, sample row, text codes, dropdowns incl. branch codes and payment
  methods); upload → column mapping (common alternative names, re-mapping) → colour-coded preview with per-row reasons →
  error report → import or send for approval (*Data import* workflow, never the uploader) → history and totals; posting
  re-validated and atomic; the same workbook once; records point to their batch. Datasets: **Products** (numbering,
  barcode rules, update mode, catalogue branches without stock), **Customers** (matched by mobile, never duplicated),
  **Opening stock** (stock-ledger opening receipts at the as-of date, item barcodes, never on top of recorded stock),
  **Expenses** (original dates, references once). Invalid stock or money rows never skipped.
- ✅ **100. Onboarding phase 2** — **Sales history** (one historical sale per receipt reference: original receipt number
  and date, lines, discounts, payment and salesperson; no stock movements, no loyalty points; in reports for their
  dates; refused after the cutover, for credit, or when lines disagree), **Credit sales & opening balances** (original
  due dates for aging, amounts paid before S'Shop, opening balances without invented items; imported overdue debts never
  trigger automatic reminders), **Loyalty opening points** (ledger opening entries, earned − redeemed = balance, once per
  customer). Customers' spend, visits and tier update with the original dates. Gap avoided: the purchase helper would
  have stamped *last purchase* as today.
- ✅ **101. Onboarding phase 3** — **Orders** (closed ones as frozen history: no sale, no stock; outstanding ones into
  Orders with their original date, confirmed stages holding stock, refused line by line when stock is short) and
  **Stock transfers** (received / cancelled as history without moving stock again, *in transit* as dispatched to receive
  in S'Shop, *pending* as drafts). **Migration reconciliation** (filters: dataset, batch, branch, dates; Excel export) and
  **Complete onboarding**, refused while any difference or unfinished import remains. Gaps closed: an imported delivered
  order could have been moved to *Completed* and created a duplicate sale; history orders no longer sit in *Active*.
- ✅ **102. Branded loader** — every generic spinner in the app replaced by one `SShopLoader` (official mark inside a
  rotating brand ring; sm / md / lg; light and dark; reduced motion; delayed fade-in against flicker), plus a boot
  splash in `index.html`. Buttons, pages, dialogs, scanner, receipts, reports, onboarding, website management, sign-in.
- ✅ **103. Import progress & result** — imports run in the background (still one all-or-nothing transaction) with real
  progress (stage, records processed, %) on a shared S'Shop-branded progress screen, a success / partially completed /
  failed summary with an import reference, the Excel import report, reopening after a refresh, no double submission,
  and interrupted imports marked failed instead of hanging. Gap closed: the rows-to-fix report was empty after a
  partial import (left-out rows are now included).
- ✅ **104. Dialogs close only on purpose** — outside clicks / taps never close any dialog or sheet; every one has a ×;
  typed but unsaved input is protected (× / Escape / swipe-down ask *Discard changes?*), Escape closes freely when
  nothing would be lost; saves and existing flows unchanged. Applied centrally in the shared dialog, sheet and
  responsive dialog components. Gap closed: phone sheets had no × and a swipe could silently discard a form.
- ✅ **105. Users are invited** — no administrator-chosen PIN: a single-use 72-hour set-up link by email, the person
  sets their own PIN, statuses (invitation pending / sent / activation pending / expired / active / disabled),
  resend, copy a new activation link, WhatsApp sign-in guidance (no secrets), a once-only Quick PIN offer, and
  **step-up sign-in** so "Full sign-in needed" asks for the full PIN and continues the same request.

**Loyalty rewards, split payments, credit & configurable POS** ([module 34](modules/34-loyalty-payments-pos.md)):
- ✅ **106. Loyalty earning & redemption controls** — earning base (net payable default / gross), points never earned
  on value paid with points (explicit), rounding, redemption window (manual + scheduled), minimum points, rate, hard
  50 % maximum per sale enforced by the server, optional supervisor approval, audited settings.
- ✅ **107. Split payments & partial payment → credit** — several payment lines (cash, M-PESA/STK, others, points) on
  one sale, remainder on credit linked to the sale, stock deducted once, receipts / history / statuses / reports.
- ✅ **108. Landing page after sign-in** — business default and personal choice, after picking the branch.
- ✅ **109. POS display** — compact / image cards / list rows, images, tablet & desktop columns, price visibility;
  product-list thumbnails and prices.
- ✅ **110. Top-selling products** — quantity / value / number of sales, today / week (Monday) / month, Gold ★★★★★,
  Silver ★★★, Bronze ★★, predictable ordering with search and categories (S'Shop has no favourites / manual order to preserve).
- ✅ **111. Invitation links valid for 10 minutes** — user invitations get their own single-use link kind (`invite`,
  10 minutes, enforced by the server); every new invitation ends older invitation / set-up links; the email and the
  set-up page (with a live countdown) say *This invitation link expires in 10 minutes*; expired or replaced links say
  **Invitation expired** — ask the administrator, who can send a fresh one (Users → ✉); used links say so.

**Tenant partial white labelling** ([module 35](modules/35-white-labelling.md)):
- ✅ **112. Branding & White Labelling settings** — enable switch (off), the existing business logo (upload / replace /
  remove, light & dark preview), where the logo appears (login, sidebar & header, dashboards, POS, receipts & documents,
  customer pages & emails, website, favicon / PWA), preview, audited, *Business Branding Updated* with one Log Out.
  Logos are checked by their bytes (PNG / JPEG / WebP; SVG converted to WebP in the browser) and carry a fingerprint
  (ETag, 304) so a new logo shows at once. The placements take effect in 113.
- ✅ **113. Business logo applied** — login form icon from trusted tenant context only (large S'Shop marketing logo
  kept unless the business's own login address opts in), sidebar / header, dashboards, POS header, receipts and
  documents, customer pages and emails, website sync, favicon / PWA; *Powered by S'Shop* kept; platform admin always
  S'Shop; versioned logo URLs, no cross-tenant caching. Branding off keeps today's behaviour exactly (the logo stays
  where it already showed: sidebar, receipts, customer pages, website).

**POS refinements, sale dates & receipt logo** ([module 36](modules/36-pos-dates-receipts.md)):
- ✅ **114. POS stock visibility & images first** — POS Display switches *Show available stock count* (on) and *Show
  products with images first* (on); ordering: top sellers → sellable → with images → name, server-side.
- ✅ **115. Editable sale date** — Sale Date on New Sale (today by default, earlier dates with `sales.backdate`, never
  future) and per-product dates in the cart; real entry time kept; stock movements on the line date with no negative
  history; product reports by line date, payments / receipts by sale date; M-Pesa confirmations never backdated.
- ✅ **116. Receipt logo transparency** — no black box behind transparent logos in the PDF; one logo preparation for
  preview, PDF, image, print and shared links.
- ✅ **117. New Sale category strip** — warm-cream strip, one scrollable row, overflow arrows, selected category kept
  in view.

**Mobile session & app updates** ([module 30](modules/30-session-timeout.md#roadmap-118--branch-selection-per-person-device-data--app-updates-mobile)):
- ✅ **118. Branch selection, per-person device data & app updates** — the Current Branch is forgotten at sign-out and
  chosen afresh at every sign-in (full or Quick PIN: one branch, the default branch, or the picker), validated by the
  server; carts and stock-count drafts kept per person; a new release noticed while the app is open (Refresh, or
  applied on the next screen change when nothing is unsaved); old build files dropped by the service worker.

**Product health clinic follow-ups** (2026-10-15 report):
- ✅ **119. Unknown API addresses answer 404** — `/api/*` paths with no route returned the app page (200, HTML),
  so an older app version calling a removed endpoint got a confusing error; now a JSON 404 (`not_found`).
- ✅ **120. Clearer report dates** — Sales report: *Sale date* (the effective date, first) and *Recorded at* (the real
  entry time); Stock Movement: *Date* and *Recorded at* — backdated records read correctly.
- ✅ **121. Closing the books** — Settings → Business → *Closing the books*: a *Books closed up to* date (yesterday at
  the latest, `settings.business`, audited). Nothing dated on or before it can be recorded, changed or cancelled:
  backdated sales and their lines, cancelling such a sale (a return dated today still works), stock received with
  an earlier date, expenses recorded or voided. Today's trading is never blocked. Onboarding history keeps its own
  cut-over.
- ✅ **122. Dependency security scanning** — CI runs `cargo audit` (RustSec) and `npm audit --audit-level=high` on every
  push and weekly (Monday 06:00 UTC); reported as its own job; scheduled runs never cancel a push's run.
  The audit job is `continue-on-error`: it never gates deploys. On 2026-10-21 it reported two new Rust advisories
  (RUSTSEC-2026-0381 `webpki-roots`, RUSTSEC-2026-0382 `rustls-webpki`: TLS certificate checks for outgoing calls →
  updated to 1.0.10 / 0.103.16) and one npm advisory (`vite` / `launch-editor` → 7.3.7); all fixed the same day. On 2026-10-27: RUSTSEC-2026-0386 (`tokio` `AsyncFd` I/O safety → 1.54.1) and a critical
  `dompurify` advisory (via jsPDF → 3.4.17); fixed the same day.
- ✅ **123. Smaller first download** — the translation dictionary (464 KB source, the largest part of the main script)
  is downloaded only for Kiswahili, French or Arabic; English needs none of it. Text shows in English until it
  arrives; the service worker keeps it for offline use.
- ✅ **124. Customer credit statements** — Customer → *Statement* (with `credit.view` and `customers.view_credit`):
  all time, this year or the last 90 days; opening balance, every charge (sale on credit), payment, return / recall
  and write-off with a running balance, closing balance (always equal to what the customer owes) and what is still
  to pay with due dates. A4 PDF to download or print, business logo per Branding (*Receipts & business documents*),
  transparency kept as on receipts. `GET /api/customers/{id}/credit-statement?from&to`.
- ✅ **125. Dependency advisories fixed** — the first audit run (122) found 7 Rust advisories: `quick-xml` 0.31 (2 high:
  memory / CPU exhaustion from a crafted spreadsheet — onboarding imports read customer files) → `calamine` 0.26 →
  0.36 (quick-xml 0.41); `rustls` 0.23.45 (4 low / medium) → 0.23.46; `rsa` (Marvin timing, no fix exists) is only in
  the lockfile through sqlx's MySQL driver, which is not built — recorded as ignored in `.cargo/audit.toml` with the
  reason (removed from the lockfile altogether by roadmap 166).
- ✅ **126. Statement lines in the reader's language** — each statement line also carries its parts (payment method
  and reference, return kind and the sale it was for), so the screen words it in Kiswahili, French or Arabic; the PDF
  keeps English wording (its built-in font cannot draw Arabic script).
- ✅ **127. Test suite independent of outside services** — the exchange-rate address is configurable (`FX_URL`,
  default the provider); CI and the local runner point it at the suite's own stand-in (as for Paystack, Resend and
  Daraja), so an internet blip at open.er-api.com can no longer stop a full run (it did three times); test sessions get the longest idle time and session so a slow machine cannot expire them.
- ✅ **128. iPhone home screen (Progressive Web App)** — staff install S'Shop from Safari (Share → *Add to Home
  Screen*) and it opens full screen; the sign-in page and each ordering link show that tip on iPhones (dismissible,
  hidden once installed). A business's ordering link installs as the business: its name, its logo (PNG / JPEG,
  where it shows on customer pages) and its ordering page (`/api/public/{slug}/order.webmanifest`,
  `/api/public/{slug}/touch-icon`, falling back to S'Shop's icon). Apple's full-screen tags added for older iPhones.
  The installed app keeps its own storage, so people sign in once more inside it (how iOS works).

**Website prices, hidden-price ordering & imports** (brief *Website Product Price Visibility, Hidden-Price Ordering &
Product Import Enhancements*):
- ✅ **129. Per-product price visibility** — Settings → Website → Products → each product: *Use global setting*
  (default) / *Show price* / *Hide price*, with the effective status shown. One server rule for the website and the
  ordering link (cards, details, search, categories, catalogue): a product's own setting wins, else *Show product
  prices*; a hidden price never leaves the server before an order.
- ✅ **130. Hidden-price products in the cart** — a hidden-price product that can be ordered shows *Add to Cart* and
  *Price revealed after order submission*; the business's *Ask on WhatsApp* / call / enquire stays as a second
  action. Carts show a total only when every price is public, otherwise the public subtotal and how many items are
  priced after the order. After a successful submission the confirmation, tracking page and the customer's own order
  history show the prices recorded with the order (snapshot), line totals and total — never for a failed submission or
  another customer's order; *Submitting is not a payment*. Product page: no empty space under the purchase actions.
- ✅ **131. Selling price optional on import** — *Selling Price* not mandatory in the product templates; blank = not
  set (NULL, distinct from a real 0); *Price on Request* on the website / ordering link; no checkout total, payment or
  free sale for a product without a price; prices set later in Products.

**Face ID & biometric sign-in** (brief *Face ID & Biometric Quick Login Enhancement*):
- ✅ **132. Passkey / biometric sign-in (WebAuthn)** — Settings → Preferences, below Quick Login PIN: *Face ID &
  Biometric Login* (off by default): set up (full PIN re-entered first, then the device's own Face ID / fingerprint /
  screen-lock prompt), registered devices (registered / last used), remove. Server-side verification with the
  audited **webauthn-rs** (single-use, short-lived challenges; origin, RP ID, credential ownership, user verification);
  only the public-key credential is stored, per user and business; audited. Sign-in offers *Sign in with Face ID /
  Biometrics* (or *Passkey*) only where this device has registered one; then the same branch selection, permissions,
  session limits and audit as any sign-in; a passkey session needs the full PIN for sensitive actions like a Quick PIN
  session. Quick PIN and biometrics are independent. Cancelled or failed prompts never sign in. No camera, no face
  images, no biometric data ever reach S'Shop.
  Built: `routes/passkeys.rs`, migration 0038, `lib/passkey.ts`, Preferences card, login button; business and platform
  switches; ends on PIN change / reset and *Sign out everywhere*; real-ceremony tests with a software authenticator
  ([module 37](modules/37-face-id-biometric-login.md)).

**Item barcodes, labels & scan-to-clear** (brief *Advanced Item Barcode Generation, Physical Labelling, Hardware
Integration & Scan-to-Clear*, 2026-10-18). Builds on the existing individual-item tracking (`stock_items`, roadmap 98):
units already carry their own barcode through receiving, sales, transfers, stock takes, returns and write-offs, and the
server already refuses a unit sold twice, from another branch or another product.
- ✅ **133. Seven-digit item barcodes & platform registry** — S'Shop-generated item barcodes: 7 digits `1000000–9999999`
  from a cryptographically secure generator (never sequential), allocated through a platform-wide registry (unique
  across every business, branch and status; never recycled — sold, returned, written-off or replaced codes stay
  retired). Manually entered item codes can never take a code that S'Shop issued to another business, and an item code
  this business used before is never given to a new unit. Capacity on Platform → Security & features (used / left,
  warning at 70 %, documented move to longer codes). Permissions *Generate item barcodes*, *Print & reprint labels*,
  *Reveal full item barcodes*, *Replace item barcodes*, *Enter barcodes manually at the till*; audit for each.
  Product-level (shared / manufacturer) barcodes unchanged.
- ✅ **134. Barcode stickers (Code 128)** — the standard S'Shop sticker: business name (never the branch) · Code 128 bars
  with quiet zones · the 7-digit number · the product name small (truncated to fit); white background, black bars, no
  price, no internal ids. Sizes 40×25, 50×30, 60×40 mm or custom; default size in Settings → Stock. Preview, Print
  (browser / system printer, one label per page or A4 sheets), Download PDF, Download PNG; single labels and batches.
  Label printers that speak ZPL or TSPL get a file to send. Scanner-readable output verified in tests.
- ✅ **135. Receiving with generated barcodes** — Stock → Receive, individually tracked product: *Generate barcodes* (one
  per unit) or *Scan / enter existing* (per the stock settings) → labels ready → print → *I have attached the labels*
  → optional verification scan of every label (*Require barcode verification before completing a receipt*) → the
  existing receive / approval flow. Product details → Barcode Management: print or reprint labels of units in stock,
  replace a damaged label (new code, old one retired), *Label existing stock* when a product switches to individual
  items with stock already on hand. Opening-stock import can generate the item barcodes.
- ✅ **136. Concealed item barcodes** — after receiving, an item barcode shows as `****047` in products, stock, stock takes,
  transfers, sales, Record Sale, search, reports and exports — masked by the server, not only on screen. Full values
  only through audited actions: printing / reprinting labels and *Reveal* (permission). The printed sticker keeps the
  full code. Scanning still works everywhere (the server compares the scanned code).
- ✅ **137. Scan-to-clear at the till** — Settings → Sales & Payments → Barcode controls: *Allow manual barcode entry during
  sales* (default **off**): barcode-controlled items are cleared only by scanning (handheld / camera); typing is refused
  by the server on every route that clears stock (sales, credit sales, exchanges, order completion). Each cleared line
  records how its barcode was captured (scanner / camera / typed). Settings → Stock → Barcode controls: *Allow manual
  barcode entry during stock receiving* (default on), *Generate unique barcodes automatically*, *Require barcode
  verification before completing a receipt*. Keyboard-style scanners cannot be told apart from fast typing with
  certainty — the capture source is recorded as information, not proof; camera scanning is the stronger option.
- ✅ **138. Barcode hardware** — Settings → Stock → Barcode hardware: label printer type (system / browser printing,
  ZPL, TSPL), default label size, *Print a test label*, *Test your scanner* (shows what arrived and how), connection
  guidance for USB / Bluetooth / Wi-Fi printers and scanners and phone cameras; honest limits (no direct printer access
  from iPhone or most browsers — printing goes through the system print dialog or the printer's own app).

**Website light / dark mode** (customer question, 2026-10-18):
- ✅ **139. Theme follows the visitor's device** — with Theme = *Both (visitors choose)*, a first visit opens in the
  visitor's own light / dark setting; the sun / moon toggle then remembers their choice. The Theme setting explains where
  the toggle appears and that it needs Publish.

**Product price filter & phone navigation** (brief *Product Price Filter & Mobile Bottom Navigation Enhancement*):
- ✅ **140. Price status filter** — Products → after *All categories*: *All prices* · *Price set* (a genuine 0 included) ·
  *Missing price* (NULL); server-side, combined with status, category and search; counts and pages follow; the price
  column shows *Not set* while filtering for missing prices.
- ✅ **141. Products on the phone bar** — bottom bar **Home · Sales · Stock · Products · More**; Orders moves to More
  (module, permissions, links and notifications unchanged; the new-order count shows on *More* and on the Orders tile);
  Products is highlighted on the catalogue and product pages; desktop sidebar unchanged.

**Stock balances from Excel** (brief *Prefilled Stock Balances Template, Bulk Upload & Inventory Reconciliation*):
- ✅ **142. Prefilled stock balance sheet, upload & reconciliation** — Stock → Stock balances (and Onboarding):
  *Download template* (products × the person's branches, today's balance, recorded cost, today's date, product barcode
  or masked item barcodes, notes; hidden ids and the balance at download; Item Barcode Details sheet, masked unless the
  person may reveal), *Upload stock balances* (preview Current · Uploaded · Difference · Unit cost · Status; quantities
  are target balances, never additions), *Download current balances*. Refuses duplicates, unknown or changed rows,
  other branches, future / closed dates, sheets older than the latest movements, past dates before later movements and
  tracked products that do not match their labelled items; applies as audited count adjustments with the effective
  date, linked to the upload; approval when adjustments need it; never applied twice.

**Product browsing context** (brief *Preserve Product Filters & Browsing Position After Editing*):
- ✅ **143. Catalogue remembers its filters and position** — status, category, price status, search and page in the
  URL (refresh-safe, shareable); product page and edit screen return to it (app Back, browser Back, save, cancel) with
  the scroll position; the list refreshes after edits (an edited product leaves filters it no longer matches) and an
  emptied page moves to the nearest page with results; remembered per business, for the browser tab only.

- ✅ **144. Stock balances card in Onboarding** — Settings → Onboarding shows the Stock balances panel (identical to
  Stock → Stock balances: Download template · Upload stock balances · Download current balances · recent uploads, same
  preview and progress) in the place of *Opening stock balances*, which stays available at the end of the list (owner
  choice 2026-10-19: it still creates barcode-tracked opening items and feeds the migration reconciliation).

**Business workspace addresses** (brief *Tenant-Specific URL Paths & Persistent Workspace Navigation*):
- ✅ **145. `s-shop.store/{business-slug}/…`** — every signed-in screen under the business's slug; sign-in (all methods)
  opens it, a bookmark opened before sign-in is honoured; links, refresh, direct links and Back/Forward keep it; old
  unprefixed addresses redirect. The slug is generated at creation, unique (also against former slugs), never a reserved
  word, and permanent (renaming keeps it); an administrator may change it with a full sign-in and confirmation; old
  slugs are kept and keep resolving (workspace, ordering link, sign-in page, logo, website). The address is never
  access: another business's slug sends the person back to their own workspace, a business of the same tenant asks to
  switch. Business profile: *S'Shop Workspace URL* with Copy link. [modules/39](modules/39-workspace-addresses.md).

**Documentation as part of the workflow** (brief *Continuous documentation, roadmap, scoping and user manuals*):
- ✅ **146. Documentation kept current with every change** — purpose: the roadmap, technical docs and manuals always
  describe the working system. Scope:
  - **Status board** at the top of this file (live, in progress, open items with priority, owner, dependency, next
    action); stale marks corrected (127 ✅).
  - **Release notes** ([release-notes.md](release-notes.md)), newest first, only verified-live changes, from the
    commit history since 2026-10-03.
  - **Step-by-step guides by role** in the Product User Manual (Everyone, Cashier / Salesperson, Branch manager /
    Supervisor, Business administrator, Platform owner — 33 tasks using the screens' own labels), PDF 1.8 and a
    generated Markdown copy ([user-guide.md](user-guide.md)) from the same `manual.json`.
  - **Accuracy pass:** architecture (all 37 route modules, all 66 tables, sessions, sign-in methods, encryption,
    webhooks, integrations), deployment (undocumented variables, Railway settings as code), development
    (conventions); dated reports marked as snapshots with what is still open.
  - **Permanent workflow:** *Definition of done* in [development.md](development.md#definition-of-done-every-feature-fix-or-removal),
    `CLAUDE.md` for every session, and `scripts/docs_check.py` in CI (fails on an unindexed module doc, a broken
    link, a user guide older than its source, or architecture not checked against the latest migration).

  Acceptance criteria: CI fails when a module doc is not indexed or a docs link is broken (checked by adding a test
  file); the PDF opens with a directory whose page numbers match, and no guide task is cut at a page edge (the build
  refuses); every guide step names a screen or button that exists in the code; the Status board lists every open ⏳ /
  ◐ item.

**Website favicons** (brief *Tenant-Specific Website Favicon Management*):
- ✅ **161. Each website's own favicon** — purpose: a business's website shows its own icon, never S'Shop's. Assessment: websites used the business logo, whatever its shape; a website with no logo showed nothing of its own; on a custom domain `/favicon.ico` and `/apple-touch-icon.png` answered with S'Shop's icon; websites had no installable-app file. Scope: Settings → Website → **Branding & Appearance** (the former Design tab) → Favicon: upload PNG, ICO or SVG (JPEG, WebP also), a preview as a browser tab in light and dark and as a phone icon before anything is saved, replace, *Use the default*; part of the website draft with Save and Publish, so version history restores it. The browser draws the sizes (16, 32, 48, 180, 192, 512) and only those PNGs reach the server, which checks each is a real PNG of its size, so an SVG is never stored or served. Each set never changes and has its own address: cached for good, and a new favicon is a new address. Default with none set: the logo, else the business's first letter on its colour. Tags on every page; conventional addresses on a business's own domain give its icon or nothing; the website is installable with its name and icons (`/site.webmanifest`, same address). The S'Shop app keeps its own icons. Also fixed: visiting a website while the admin app's service worker was active could replace the app's offline page with the website.

  Acceptance criteria (smoke 161, browser, custom domain): a non-PNG or wrong size refused; only `website.design`, only with a website; another set refused in a draft; not live until published; on product, category, other and not-found pages; PNG, immutable cache, nosniff; manifest with the business's name and icons; the conventional address is the business's; replacing gives a new address; removing returns to the default; a script in an SVG does not run; the served picture is the uploaded one; the S'Shop app's icons unchanged. **Needs real devices (owner):** Safari, Firefox, Edge, Android and iPhone tabs and home-screen icons; only Chrome was tested. Browsers and Google decide when, and whether, to refresh or show an icon.

**Barcode labels: saving and replacing** (brief *Barcode Label Generation, Replacement & Saving Logic Review*):
- ✅ **162. Save, replace and print are separate** — purpose: a barcode changes only when someone says so, with no risk of unintended inventory changes. Assessment: the *New label* dialog had no Save because *Replace* had already saved before it opened, so no data was lost, but the old barcode stopped working before the new label existed, and the existing barcode was not shown. Printing and exports never touched the database. Scope: *Replace label* now issues a proposed code without changing the item (`/barcodes/replace/prepare`) and opens one dialog with the current and new barcodes, a reason and the label; **Save Barcode** or **Save & Print** make the change in one transaction and the dialog closes only after it succeeded; **Cancel** retires the proposed code. Print only, PNG, PDF, ZPL and TSPL change nothing. Reprints, shared-barcode labels, *Label existing stock* and receiving are print-only, with **Done** and a note saying where the barcode is saved. New optional workflow *Item barcode replacement* (off by default): the item and its barcode stay as they are until the final approval, with no printing before it; rejecting or withdrawing retires the proposed code. Product form: shows the current shared barcode and that Generate or typing replaces it on Save, with *Keep current*. Product details: *Print label* for a shared barcode. Shared and individual tracking are unchanged.

  Acceptance criteria (smoke 162, browser on desktop and phone): prepare leaves the item unchanged and the proposed code sells nothing; a reason is required; a changed base, another item's code, an unissued code and a cancelled code are refused; saving twice changes nothing more; quantity unchanged; the old code traces but does not sell; the new code scans to the item; cancelling changes nothing; printing and downloading change nothing; a failed save (server error, database failure) leaves the item as it was and the dialog open; approval: masked request, one per item, both outcomes; saved after refresh; footer on screen on a phone.

**Scanning and stock taking** (briefs *Barcode Scanner Accuracy & 3-Second Repeat Scan Control* and *Enable/Disable Stock Taking Feature*):
- ✅ **163. Camera: the same barcode counts again only after 3 seconds** — purpose: the camera counted one label two or three times in a second. Assessment: the camera remembered only the last code, refreshed its 1.5-second window on every sighting, and paused all scanning 0.7 s after each scan, so a different barcode could be held back. Scope: each barcode has its own 3,000 ms clock on a monotonic clock, started only when a scan is accepted (`web/src/lib/scanRepeat.ts`); the check and the record are one synchronous step, so simultaneous camera callbacks count once; a different barcode counts at once; a refused scan does not start the clock; every clock is forgotten when the scanner closes. Ignored reads give no count and no sound; the scanner shows *Please wait… 2.1s*, then *Ready to scan again*, and *Scan accepted* after a count. Applies to every camera scan (sale, receiving, stock take, transfers, returns, orders). Handheld scanners and typing keep their rule (the same code within 120 ms is one trigger press). The brief's example table shows B accepted again at 3.5 s, 2 s after its own acceptance at 1.5 s; that contradicts the stated per-barcode rule, which was followed: B waits until 4.5 s.

  Acceptance criteria (unit test with exact times, browser with a simulated camera on desktop and phone): the brief's sequence; 2.999 s ignored and 3.000 s accepted after the last acceptance; 20 simultaneous reads count once; 28 reads of one label in 3.4 s count twice; B at once while A waits; A again only after its own 3 s; − and + unchanged. **Needs real devices (owner):** iPhone, Android and a desktop webcam.
- ✅ **164. Enable stock taking** — purpose: a business that does not count stock can hide it. Scope: Settings → Stock → **Stock settings** → *Enable stock taking*, on by default for every business, for all its branches (`stock.stock_taking`, permission *settings.stock*). Off: the *Stock take* button is hidden, `/stock/count` says it is switched off, and the server refuses `POST /stock/count` and `/stock/count/compare` (*Stock taking is off*). Nothing else changes: past counts, balances and audit trail stay; counts waiting for approval stay in Approvals and can be decided; receiving, transfers, adjustments (including a single recount in *Adjust*) and sales are unchanged. Switching off shows how many count adjustments are waiting (`GET /stock/count/pending`). Other signed-in people see the change when they next open the stock take or the app refreshes, without signing out; the server refuses at once.

  Acceptance criteria (smoke 164, browser on desktop and phone): on by default; only *settings.stock* may change it; persisted; refused by the server when off; a waiting count kept and approvable; receiving and adjustments work; history kept; another business unaffected; on again works; header buttons stay aligned.

- ✅ **165. Quantity controls on scanned barcodes** (brief *Smart Barcode Quantity Controls, Repeated Scanning & Stock/Sales Integration*) — purpose: several items carrying one barcode are captured with one scan and +. Assessment: the screenshots show a product set to **Individual barcode** (each physical item has its own unique code), where a code is one item and only Delete is offered; shared-barcode lines already had − / field / +. Several bottles carrying one manufacturer barcode are the **shared barcode** model. Safest approach, as built: no tracking mode is changed automatically and no unit identity is invented. (A) Shared barcode: one scan, then green **+**, **−**, or tap the quantity to **Set quantity to** or **Add to quantity**; stock changes only when the receipt is posted (or finally approved) and the sale completes; the existing stock limits at the till apply. (B) Individual barcode: + and − are shown switched off with the reason, and *Use Shared barcode for this product* opens the product (*products.edit*, with the existing tracking-change checks); reading the same unit again says *Already captured: this item's own barcode counts once*. (C) Hybrid, already available: an individually tracked product carrying one manufacturer barcode is received with *Generate barcodes* for N items, giving each its own S'Shop label. Layout as requested: large quantity, **+** (green) first, **−** in the middle, Delete last, 48 px targets, on receiving, the till and stock takes. The 3-second camera rule is unchanged and + / − never touch it. Also fixed: each tap re-rendered the scanner's handler and restarted the camera (flicker, missed reads).

  Acceptance criteria (smoke 165, browser with a simulated camera on desktop and phone): scan once and + ×4 → 5, received → 5 in stock on the one product; + does not restart the 3-second clock (label held in view counts again at 3 s); − ; Set 12, Add 3; below the minimum cannot be confirmed; the till: scan once, + twice → 3, total 900, nothing sold until completed; sold 3 → stock −3; overselling refused; an individual barcode never counts twice; taps never restart the camera. **Needs real devices (owner):** Android, iPhone, desktop webcam.

- ✅ **166. PostgreSQL only: SQLite and MySQL removed from the stack** (owner's decision, 2026-11-18) — purpose: S'Shop stores everything in PostgreSQL; no other database code may be in the build or its lockfile. Assessment: no S'Shop code used SQLite or MySQL, but sqlx 0.8 declares optional SQLite and MySQL drivers and Cargo records every optional dependency in `Cargo.lock`, so the bundled SQLite C library (`libsqlite3-sys`, RUSTSEC-2026-0459) and `rsa` (RUSTSEC-2023-0071) were listed and reported. sqlx 0.9 was tried and rejected: it would change 91 queries and still listed SQLite. Scope: empty stand-ins for both drivers (`vendor/sqlx-sqlite`, `vendor/sqlx-mysql`, `[patch.crates-io]` in `Cargo.toml`, `vendor/README.md`), so neither driver nor its dependencies is in `Cargo.lock` (13 packages removed) or the image; each stand-in is a `compile_error!`, so enabling sqlx's `sqlite` or `mysql` feature fails the build. `.cargo/audit.toml` ignores nothing any more (the `rsa` and old `zip` exceptions are gone; `zip` 9.7.0, RUSTSEC-2026-0548 fixed). CI runs `scripts/postgres_only_check.py`. The Dockerfile copies `vendor/`. Same day, npm: `minimatch` and `typescript-eslint` updated (`npm audit fix`); `picomatch` ≤ 4.0.7 (GHSA-fc5q-39xc-vjpf, ReDoS from crafted glob patterns, build and lint tools only) was reported with no fixed release; by 19:00 UTC the same day `npm audit` reported 0 vulnerabilities and CI's npm check passed.

  Acceptance criteria: `cargo audit` reports no vulnerabilities with no ignored advisory; `Cargo.lock` holds no `libsqlite3-sys`, `rsa` or MySQL code; the check fails when SQLite is put back; enabling sqlx's `sqlite` feature fails the build with the reason; full CI suite; the production image builds; production healthy after deploy.

- ◐ **167. Device-aware passkey login, clear states and failure** (brief *Native Face ID, Fingerprint & Secure Biometric Login Enhancement*) — purpose: the device's own Face ID, fingerprint or screen lock signs a person in through a passkey, named honestly and with a clear way out when it fails. Assessment: roadmap 132/155 already did the brief's core (WebAuthn registration and sign-in verified by the server with `webauthn-rs`; random one-time challenges expiring in 5 minutes; origin and RP ID checked; user verification required; rate limits; audit of additions, removals and failed sign-ins; revocation on PIN change and *sign out everywhere*; tenant and account status checked at each sign-in; several passkeys per person, each removable; no image, face or fingerprint ever reaches S'Shop; the device prompt started straight from the tap for iPhones; Enabled only after server verification) — not rebuilt. Gaps closed: the card's title names the device's check only where the family settles it (iPhone/iPad *Face ID / Touch ID & Passkey Login*, Android *Biometric & Passkey Login*, Windows *Windows Hello & Passkey Login*, else *Device Authentication & Passkeys*; a Mac may have no Touch ID; Android is never called Face ID-capable); states Ready to set up, Setting up, Enabled, Enabled on another device, Credential removed, Setup failed, Authentication unavailable; sign-in failures show **Authentication unsuccessful** with **Try again** and **Use another sign-in method**, distinguishing cancelled, unsupported, credential removed, refused and rate-limited. No server change, no migration.

  Acceptance criteria (browser with Chrome's virtual authenticator): the title per device family (iPhone, Android, Windows, Linux); Ready to set up; Setting up while the dialog is open, Enabled only after the server's verification; the private key stays on the authenticator; a failed device check signs nobody in and offers Try again and another method; Try again succeeds; a passkey removed elsewhere shows Credential removed, and signing in with it is refused with the way to the full sign-in; no page errors. Server checks of 155 unchanged. **Needs real devices (owner):** iPhone (Safari and the home-screen app, Face ID and Touch ID models), Android (Chrome and the installed app), Windows Hello — module 37's matrix.

- ✅ **168. The business's barcode tracking default** (brief *Centralized Barcode Sharing & Quantity Tracking Configuration*) — purpose: the business chooses once how its products are tracked; the product form gets simpler. Scope: Settings → Products → **Barcode & Quantity Tracking** → *Allow Shared Barcodes Across Multiple Items* (`product.shared_barcodes`, default on, every branch, *settings.products*), with the active behaviour shown below it. A new product without a chosen mode gets the default **on the server** (form, API, and Excel import with a blank *Stock Tracking* cell); barcode management off still means quantity for all. The two cards in Products → Edit are replaced by one line (this product's tracking, and whether it is the business default) and the controlled exception *Use … for this product*, which runs the existing safeguards (refused while stock requests await approval, transfers are open, units are reserved, or units carry their own barcode; *Label existing stock* note) and saves through the usual approval. **Existing products never change**: the setting moves no product, an edit that does not mention tracking keeps the product's own (also in the final save of an approved edit), and changing the setting warns how many products use the other mode (`GET /api/products/tracking-summary`). Shared and individual behaviour, the 3-second camera rule and + / − are unchanged (163, 165).

  Acceptance criteria (smoke 168, browser on desktop and phone): on by default; a new product inherits it, and an explicit choice is kept as an exception; off → new products individual; only *settings.products* can change it; existing products keep their mode when the default changes and when edited; per-mode counts; another business unaffected; barcode management off → quantity; the cards are gone, the line and exception work, save bar unchanged.

- ✅ **169. Product Barcode Nature: see and change products in bulk** (brief *Product Barcode Nature: Visibility & Bulk Configuration*) — purpose: a business sees how all its products are tracked and switches eligible ones together instead of one by one. Assessment: a business that imported its catalogue with *Individual items* (the attached Excel) had no way to change many products at once, and **Update existing products ignored the Stock Tracking column** — the import reported success while every product stayed individual (fixed). Also fixed (from 168): on an update row a blank Stock Tracking cell used the business default instead of the product's own, so with the default off a shared product's barcode could be refused. Scope: Settings → Products → Barcode & Quantity Tracking → **Product Barcode Nature**: counts of *Individual Items* and *Product Barcode (Shared)* over every product; *Review and change products*: search, filter by mode (`tracking=` on `/products` and `/products/matching-ids`), select products or all matching (up to 500), *Switch to Product Barcode (Shared)* or *Switch to Individual Items*, a preview per product (*Will change*, *Already this way*, *Cannot change yet* with the reason), then *Change N products*. Each product goes through the ordinary product edit with only its tracking changed (`POST /api/products/tracking/preview`, `/apply`): the 153 safeguards checked again, approval when *Product edit* needs it (product unchanged until approved; approvers told once per batch), audit per product plus one batch record; a product needing a migration (units in stock with their own barcodes, reserved units, waiting stock requests, open transfers) is flagged and left as it is. Switching to shared never requires a product barcode. Barcodes already given, stock and history are untouched. Import *Update existing products*: a different Stock Tracking value is previewed as a change or refused with the reason, and applied on posting (checked again). The 168 toggle still decides only new products.

  Acceptance criteria (smoke 169, browser on desktop and phone): counts per mode; list and select-all follow the mode filter; preview shows eligible, flagged (with the reason) and already-shared, and changes nothing; only *products.edit*; another business's products not found; apply changes the eligible one without a product barcode, leaves the flagged one and its unit's barcode and stock as they were, reports the already-shared one; repeat changes nothing; back to individual works; under *Product edit* approval the change waits and applies on approval; Excel update applies a changed Stock Tracking, refuses a blocked one with the reason, keeps a blank cell's product as it is; receiving a converted product no longer asks for a barcode per item.

- ✅ **170. Converting products that have stock** (brief *Allow Shared Barcode Conversion for Products With Existing Stock*) — purpose: a product with individually barcoded stock can move to one shared barcode without selling, transferring or writing anything off. Assessment: 169's preview refused every product with units in stock (*Cannot change yet*), although nothing about those units needs undoing: `stock_levels` already counts them. Scope: units **in stock** no longer stop the change. On conversion (in the product edit's transaction) each such unit becomes **converted** (migration 0048 adds the status to `stock_items`): its record, label and history stay; it is no longer an active unit; the product's stock carries on by quantity — no stock movement, nothing counted twice; audit `units_converted`. An old label **still scans to the product** (lookup, the till's barcode check, receiving), unless another product has since taken it as its barcode. Preview outcomes: **Ready to convert**; **Conversion requires review** (work in progress: units reserved for orders or in transit, stock requests waiting for approval, open transfers) — left as it is; **Blocked** (the product's barcode also used by another product or an active unit) — left as it is; counts of each, and the reason per product. The same rules apply to Products → Edit and to the Excel *Update existing products*. Going back to individual items does not bring converted labels back as units (the 135 *Label existing stock* note applies).

  Acceptance criteria (smoke 170, browser on desktop and phone): 3 units in stock → ready to convert; converted with 3 still in stock and no movement; each unit's history shows *converted*; an old label scans to the product; receive 5 with one shared barcode → 8; another old label accepted as the product; selling 2 by an old label → stock −2; another product's old label refused; a waiting stock request → *Conversion requires review*, left alone in a bulk change and counted; back to individual leaves converted labels as history. Earlier 135/153 checks updated: switching to shared with units in stock is now allowed.

- ✅ **171. Stock adjustment type Others** (brief *Stock Adjustment: Add "Others" With Mandatory Explanation*) — purpose: an adjustment that fits none of the listed types is still recorded with a written reason. Scope: Stock → Adjust → Type → **Others**, last; choose **Added to stock** or **Removed from stock** (`direction` `in` / `out`, required) and **Specify Adjustment Reason** (required, at least 10 characters, spaces not counted; refused by the server too). Kept as `kind = other` (migration 0049) with the explanation in `reason`, user, branch, product, quantity and time; history, approval requests (*Others −1 × … — explanation*), audit and the adjustments report show it. The same quantity checks (no negative stock unless allowed) and the *Stock adjustment* approval rule apply. Products with their own barcodes: one unit at a time — removed is written off, added brings a sold unit back. The other types are unchanged.

  Acceptance criteria (smoke 171, browser on desktop and phone): direction required; spaces-only and too-short explanations refused; removed 2 (10 → 8) and added 3 (8 → 11); more than in stock refused; history with type and explanation, user, branch, quantity, time; approvers see *Others* and the explanation, stock unchanged until approved; a unit with its own barcode removed; another business refused; *Others* is last; the save button says what is missing.

- ✅ **172. Deleting inventory captured in error, with approval and barcode release** (brief *Inventory Deletion, Barcode Release & Approval Workflow*) — purpose: stock received by mistake can be taken out through the approval chain, and its barcode used again. Scope: Stock → Movements → a row's **⋯** (*View details*, *View history*, *Request inventory deletion* on a receipt line), and Stock → Barcoded items → an item in stock → *Request inventory deletion*. The dialog shows product, branch, barcode (masked), quantity (shared barcodes: up to what the line still holds and is available) and the stock before and after; a reason is required (at least 10 characters). Requests (`stock_voids`, migration 0050) go through the new workflow **Inventory deletion** (`stock.void`, on by default with the Tenant Administrator; switched on for every existing business); one may wait per receipt line; nothing changes while it waits; rejection leaves inventory unchanged. On final approval everything is checked again, then in one transaction a `receipt_reversal` movement takes the quantity off the branch's stock (never below zero, never into reserved stock) — the original movement is never deleted and shows **Reversed** (or *N reversed*); a unit becomes `voided` and its barcode is **released** (a code the business entered is forgotten; an S'Shop code returns to unused for the product) unless an active unit carries it, a waiting request names it or it is a product's shared barcode — the 133 rule now lets a released code be received again. Stock already sold, transferred, written off or reserved is refused with the right correction named (return, adjustment). Audit: request and deletion (requester, approver, times, reason, quantities, released or not). Permission *stock.adjust*.

  Acceptance criteria (smoke 172, browser on desktop and phone): the check shows product, branch, quantity and stock; reason required; waits for approval by default, stock unchanged; one request per line; approvers see product, quantity, branch and reason; reject leaves stock unchanged; approve removes 2 (5 → 3) with a reversal movement and the original marked reversed; more than the line holds refused; an item deleted and its S'Shop barcode received again; a manufacturer's barcode reused after release; a sold item refused (server too); a shared product barcode never released; other roles refused and other businesses cannot see the line; with the approval off it applies at once; the menu, dialog, pending and *Reversed* labels in the browser.

- ✅ **173. Several shared barcodes per product, and a clearer Scan Barcode button** (brief *Multiple Shared Barcodes per Product & Improved Stock Scanning*) — purpose: the same product in other packaging, or from another supplier, carries another barcode; each must identify it. Assessment: the screenshot's *Scanned barcode does not match* came from the one-barcode-per-product rule (`products.barcode`) — receiving refused any other code, the till cleared only that one. Scope: `product_barcodes` (migration 0051) holds a product's other shared barcodes; `products.barcode` stays the main one. One barcode identifies one product per business: a code another product (main or extra), an item in stock, or another product's converted unit label uses is refused naming it. Every one of a product's barcodes finds it (lookup `barcode_match`), clears it at the till, and is accepted when receiving. Receive stock: a large **Scan Barcode** button (48 px), the typing / handheld field below, the product's barcodes listed; each barcode counted on its own line (+, −, delete, typed quantity, the 3-second rule per barcode), the quantity is their total (`barcode_counts`, which must add up), one movement and one stock balance (never counted twice) noting the breakdown. A scanned code that is no-one's offers **Add barcode to this product** (*products.edit*, confirmed, never automatic); another product's code is refused with its name. Product details → Barcode: the other barcodes, add and remove (removing releases the code). Not changed: stock is kept per product, not per barcode; the till keeps one cart line per product; stock takes count per product (any of its barcodes is accepted). Products with their own barcode per item do not take shared barcodes.

  Acceptance criteria (smoke 173, browser on desktop and phone with a simulated camera): a second barcode added (again changes nothing); another product's barcode refused naming it, and not takeable as a main barcode; either barcode finds the product; 3 + 3 received under two barcodes = 6, noted on the movement; counts that do not add up refused; a code not on the product refused with the way to add it; another product's code refused with its name; the till accepts the second barcode and takes 2 off, refuses another product's; removing releases the code for another product; item-tracked products refused; another business neither finds nor changes them; the Scan Barcode button at least 48 px; two barcodes on separate lines; an unknown code added on confirmation and counted; received 5; product details list the barcodes. 133/153/169/170 sections re-run.

- ✅ **174. Allow Multiple Barcodes per Product (setting)** (brief *Configurable Multiple Barcodes per Product*) — purpose: each business decides whether a product may carry more than one barcode. Scope: Settings → Products → Barcode & Quantity Tracking → **Allow Multiple Barcodes per Product** (`product.multiple_barcodes`, default on, every branch, *settings.products*), with the active behaviour shown below it. **On:** as 173 — a shared-barcode product may have several barcodes, each for many units. **Off:** no new extra barcode (refused by the server, *One barcode per product*); a product's first barcode is still allowed; *Add barcode to this product* is not offered when receiving and the add field is hidden on Product details. Existing extra barcodes are **never deleted** by the switch: they still scan, receive and sell, and can be removed (not added back while off); switching off shows how many products have more than one (`multiple` in `/products/tracking-summary`). Works with *Allow Shared Barcodes Across Multiple Items* (that one decides the tracking of new products; this one, how many barcodes a shared product may have). Products with their own barcode per item are not affected.

  Acceptance criteria (smoke 174, browser on desktop and phone): on by default; only *settings.products*; persisted; off refuses an extra barcode, allows a first one; existing extra barcodes kept, found, received under (2 + 2 = 4) and sold; counted on the settings page; removable but not re-added while off; another business unaffected; on again allows adding; the warning, the hidden add field and the missing *Add barcode* offer in the browser.

- ✅ **175. Fix: a short reason is enough to request inventory deletion** (brief *Fix Inventory Deletion Reason Validation*) — purpose: *Request inventory deletion* stayed disabled, labelled *Give the reason*, for a short reason such as "Error" (the screen and the server asked for 10 characters). Scope: any reason with at least one non-space character is accepted, the same rule on the screen and in the server; blank or spaces only is refused. The button reads **Request Deletion** and is enabled as soon as the reason and the quantity are valid. Unchanged: the request still goes through the *Inventory deletion* approval; nothing is deleted and no barcode released before the final approval; the reason is kept with the request, shown to approvers and in history.

  Acceptance criteria (smoke 175, browser on desktop and phone): empty and spaces-only refused; "Error" accepted, sent for approval, stock unchanged until approved, then changed; the reason in the approval request; *Request Deletion* enabled at once after typing "Error".

- ✅ **176. One product across branches: branch prices, branch filters and transfer price confirmation** (brief *Multi-Branch Product Visibility, Branch-Specific Pricing & Stock Transfers*) — purpose: the same product (one record, one code, its barcodes) sells at different prices in different branches, staff see stock and products of the branches they may see, and transfers say what happens to the destination's price. Assessment: products had one price (`products.marked_price`) used everywhere; stock lists showed the Current Branch only; the catalogue showed every product with the Current Branch's stock; a transfer's approval said only *Stock transfer TRF-…*. Scope:
  - **Branch prices** (`product_branch_prices`, migration 0052): the product's price is its **default price**; a branch may have its **own price**. SQL `effective_price(product, branch, default)` gives the price at a branch and is used by the till product list, barcode lookup, sale validation (the server prices each line at the sale's branch — never trusting the screen — so a lower price is a discount checked against permissions), orders (the order's branch), the ordering link and website (the branch that fulfils their orders), search, stock value at selling price (each branch's own price) and the Stock Valuation report. Completed sales keep their recorded prices.
  - **Editing**: Product → Edit → Pricing (several branches): *Marked selling price — {Current Branch}* (changes apply only there; *Other branches retain their existing prices*), *Use the default price*, the **Default selling price**, and the other branches the person works at (own price or default). `PUT /api/products/{id}/branch-prices` with the own price the person saw (`expected`): a price changed meanwhile is refused (*Price changed meanwhile*), changes to one product are serialised (row lock), the *Product edit* approval applies when on, and each change is audited (price before and after, own and default price, branch, person, time). New permission **Set selling prices** (`products.price`), given by migration to every role that could change a price before (edit products or receive stock) and to Manager, Branch Manager and Storekeeper; a branch's price only at the person's own branches; the default price only by someone who has every branch that uses it. Receiving with a different price changes the receiving branch's own price (several branches) or the default (one branch), and needs the permission. One branch: nothing changes on screen.
  - **Branch filter** (only for people with several branches): Stock (Levels, Position, Movements, Adjustments, Barcoded items) and Products → Catalogue: the Current Branch by default, another of the person's branches, or **All accessible branches** (stock added up with the branches holding it; one row per product with each branch's price and a range). Viewing only — receiving, adjusting and transfers keep the working branch, which the page says while another branch is shown. The catalogue filter follows *All branches / selected branches*; search, category, price and image filters, bulk selection (*Select all matching*) and paging keep working; the price filter uses the price at the branch. Restricted people never see or open other branches (403).
  - **Transfers**: a *From branch* choice (the person's branches); *Selling prices at {destination}*: each product's price at both branches and **Keep Destination Price** (default), **Use Source Branch Price** or **Set Custom Destination Price**, with an explicit confirmation. Stock approval and price authorisation are separate (`transfer_prices`): a change is *authorised* when the person may set prices at the destination, otherwise *requested* (people who can are notified; they *Authorise price* or *Decline* on the transfer). An authorised change applies only when the stock is received (at once if authorised later); a destination price changed meanwhile is not overwritten (back to *requested* with the reason); cancelled or rejected transfers change no price; a transfer is never blocked because prices differ.
  - **Approval cards** for transfers: *Transfer TRF-… · 3 × AMOUAGE GUIDANCE 100ML (+1 more) · Branch A → Branch B*, and every product with quantity, source and destination price and the proposed price action (expandable). Maker-checker, levels, notifications and history unchanged.

  Not changed: stock stays per branch; the product status, *Available on ordering link* and *Maximum discount* stay one per product (the ordering link and website are priced at their fulfilling branch); Excel imports set the default price.

  Acceptance criteria (smoke 176 — 52 checks; browser on desktop and phone): default price at every branch; Branch B 120,000 and Branch A 100,000 on one product; a stale change refused; audited; not at another person's branch; back to default; the default price guarded; no change without the permission; the till and the same barcode priced per branch; sales at each branch's price, a lower one counted as a discount; recorded sales keep their price; receiving changes only that branch; stock and movements per branch, added up across branches, restricted people limited to theirs; catalogue per branch, across branches with each branch's price, restricted people never see other branches' products, *Select all matching* follows the filter; transfer price check; approval names products, quantities, route and price action; keep by default; source price needs confirmation and applies on receipt; a request applies only when authorised; declined; a changed destination price is not overwritten; cancelled changes nothing; product-edit approval; another business sees nothing. Earlier sections re-run in the full suite.

- ✅ **177. Camera scanning of gold, silver, coloured and reflective barcodes** (brief *Advanced Barcode Scanner Optimization for All Colours, Devices & Lighting Conditions*) — purpose: barcodes printed in gold or other colours, light on dark, or on shiny packaging are read by the camera on iPhones and Android. Assessment: every scanning screen uses one engine (`web/src/lib/scanner.ts`); Android Chrome and macOS decode with the browser's own `BarcodeDetector`, **iPhones (Safari and the installed app) with ZXing**, which reads dark bars on a light background only. Gold bars on a dark box are *light on dark*: measured on synthetic EAN-13 samples, the plain picture read **0 of 6** white-on-black, gold-on-dark and gold-on-navy barcodes — the most likely cause of the iPhone failures (not tested on the owner's own boxes or phones). Scope (central, so every scanning screen benefits — sale, receiving, stock take, product form, transfers, adjustments, barcode assignment, tracing):
  - **Enhanced pictures** (`web/src/lib/scanPreprocess.ts`): every other frame is read as an enhanced picture — inverted (light on dark), blue channel (gold and bronze: yellow absorbs blue), contrast stretch (silver, faint print, glare) — on both decoders; the plain picture stays every other frame, so ordinary barcodes read exactly as fast. A read from an enhanced picture of a format **without a check digit** (Code 39, ITF) counts only when seen twice within 1.5 s; EAN/UPC/Code 128/Code 93/QR carry their own check. Never a guessed or partial code.
  - **Camera**: continuous focus and exposure where offered, **zoom** button (1× ↔ 2×) where the camera has zoom, torch and camera switch as before; the camera stops in the background and restarts on return (unchanged).
  - **Guidance**, only after about 6 seconds without a read (never during normal scanning), from what the camera sees: *Too dark to read — turn on the torch…*, *Strong reflection — tilt the pack slightly…* (gold and silver labels read best at a small angle), *Barcode not detected. Try adjusting the angle, moving closer or reducing reflections.*, then *move closer… or zoom in*.
  - **Scan from photo**: the phone's camera app takes the picture (sharper focus and exposure on shiny or curved labels); every enhancement is tried; no read says *No barcode could be read from this photo* — never *barcode not found* or a mismatch. Typing (where the business allows it) and handheld scanners are unchanged.
  - Unchanged: the 3-second repeat rule per barcode, +/−/typed quantities and grouping, multiple barcodes per product, barcode validation (an unknown but correctly read barcode follows the existing assignment rules), sounds.

  Measured (synthetic EAN-13, 6 barcodes per sample; `scratchpad` bench using the app's own `scanPreprocess.ts` and ZXing; before = the plain picture, as the scanner read before; after = the frame cycle):

  | Sample | Before (plain) | After (variants) | Wrong reads before / after | Frames to read (after) |
  |---|---|---|---|---|
  | 1 Black on white | 6/6 | 6/6 | 0 / 0 | 1.0 |
  | 2 White on black | 0/6 | 6/6 | 0 / 0 | 2.0 |
  | 3 Gold on light packaging | 6/6 | 6/6 | 0 / 0 | 1.0 |
  | 4 Gold on dark packaging | 0/6 | 6/6 | 0 / 0 | 2.0 |
  | 5 Silver metallic on white | 6/6 | 6/6 | 0 / 0 | 1.0 |
  | 6 Glossy box: black, glare spot | 6/6 | 6/6 | 0 / 0 | 1.0 |
  | 7 Gold on cream, glare | 6/6 | 6/6 | 0 / 0 | 1.0 |
  | 8 Low light (25%), noise | 6/6 | 6/6 | 0 / 0 | 1.0 |
  | 9 Bright, washed out | 6/6 | 6/6 | 0 / 0 | 1.0 |
  | 10 Low contrast grey | 6/6 | 6/6 | 0 / 0 | 1.0 |
  | 11 Small bars, blurred | 0/6 | 0/6 | 0 / 0 | — |
  | 12 Rotated 90° | 6/6 | 6/6 | 0 / 0 | 1.0 |
  | 13 Bronze on cream | 6/6 | 6/6 | 0 / 0 | 1.0 |
  | 14 Gold on navy (curved bottle sheen) | 0/6 | 6/6 | 0 / 0 | 2.0 |
  | 15 Silver on light grey, noise | 6/6 | 6/6 | 0 / 0 | 1.0 |
  | **All** | 66/90 | 84/90 | 0 / 0 | |

  Wrong reads: none before or after. Light-on-dark samples read on the 2nd frame (about 0.2 s). In a real browser (Chrome made to decode like iPhone Safari, a fake camera playing a gold EAN-13 on a dark box), the scanner before this change did not read it in 20 seconds; now it reads in about 1.2 s. *Small bars, blurred* (2-pixel bars, out of focus) is not read either way — move closer or zoom. These are synthetic pictures, not photographs of real packaging: real gold foil also reflects light, which the glare advice and *Scan from photo* address.

  Acceptance criteria (browser, desktop and phone, with a fake camera playing a gold-on-dark EAN-13 and Chrome made to decode like iPhone Safari — no BarcodeDetector): the camera reads it; *Scan from photo* reads it from a picture; a picture without a barcode says so; after ~6 s on a dark picture the light advice appears; no errors. **Not tested: real iPhones and Android phones, real gold, silver and glossy perfume boxes, curved bottles** — the owner's check (Status board).

- ✅ **178. Credit sale: the product sold** (brief *Credit Sales: Display Sold Product Details*) — purpose: opening a credit sale shows exactly what was sold. Assessment: the page showed the customer, balance, payments and details but not the product; the API had the items, with the product's *current* name; sale lines did not keep the name they were sold under. Scope: **Product sold** (*Products sold · N* for older multi-item sales) below the outstanding balance and above Payment history — photo, name and code as sold, barcode (item barcodes masked), quantity, marked price, discount and the amount on credit; the name opens the product for people who may view products; *Now called …* when renamed, *Product inactive now* when deactivated, recalled units marked. Sale lines keep `product_name` and `product_code` (migration 0053: filled by a trigger on every new line, whichever path records it; earlier lines recovered from the product's edit history at the time of the sale, else the product as it is now). Record payment, Remind, Recall, Write off, Payment history and Audit trail unchanged.

  Acceptance criteria (smoke 178; browser on desktop and phone): name, code, quantity, marked price, discount (100) and amount (900); still the name and code as sold after renaming and repricing, with *Now called*; after deactivating; the backfill recovers the name at sale time from the edit history (checked on a local database); the section's position; the link to the product; a multi-item credit sale lists each item.

- ✅ **179. Credit sales: one item each, settling with a returned item, swapping an item** (brief *Credit Sales: Complete Outstanding Settlement & Returned-Item Exchange*) — purpose: each item on credit is tracked and settled on its own; a paid item coming back can pay off a credit; a credit item can be exchanged for another product. Assessment: Record payment, Full, Remind, Recall and Write off worked and are kept as they are; credit sales could hold several items; a return on a credit sale already reduced the amount owed first and refunded only money actually paid (kept); a recall that left the customer overpaid could be kept as *customer credit*, which nothing could use; the exchange flow refused credit sales. Scope:
  - **One item per credit sale** — Settings → Sales → Credit sales → *One item per credit sale* (`sales.credit_single_item`, default on). The server refuses a new credit sale of more than one unit (*One item per credit sale*); the till turns a credit cart of several items into that many credit sales (same customer and due date, one receipt and balance each; retries never record twice; a deposit or points need one item). Earlier multi-item credit sales are unchanged and listed item by item (178). Each line keeps its barcode, so the item stays traceable without its packaging.
  - **Return credit** (`return_credits`, migration 0054): money a customer **actually paid** for goods that came back, held instead of refunded — from a return of a paid sale made to settle a credit, or a recall that left the customer overpaid (existing *customer credit* converted). A return on an unpaid credit sale only cancels what is owed there, so it never creates credit (*Nothing was paid for this item*).
  - **Record payment → Returned item**: search the paid sale by receipt, customer, product or barcode, or pick a return credit already held; the preview — computed by the return engine itself and rolled back — shows the item's value, the part that only cancels what was still owed, the paid value (eligible credit), the most that can be applied and the new balance; partial amounts; confirmation. Applied as a repayment (method `return_credit`, linked to the return credit and the original sale): balance, status, payment history, customer statement and audit trail update. Never more than is owed or left; the credit row and the credit sale are locked (no double use); the return follows *Sale return / refund* approval (nothing changes before final approval); what is left of a return credit stays available or is paid out (`POST /api/return-credits/{id}/refund`). Return-credit settlements are not counted as money collected (Payments Collected report).
  - **Swap item** on a credit sale (*credit.recall* + *sales.create*): the item comes back (tracked units scanned), the amount owed on it is cancelled and any money paid beyond that carries over; the replacement is a new sale linked to the old one (`sales.replaces_sale_id`, *Replacement for …*), at the credit sale's branch and its price, for the same customer and salesperson — on credit (one item; the carried money is applied to it) or paid now (the carried money counts first, *exchange*). Preview before confirming; follows *Credit sale recall* approval; one transaction; stock back and out once.
  Not changed: cash, M-Pesa and bank repayments, Full, Remind, Recall, Write off; branch prices (176); tenant isolation.

  Acceptance criteria (smoke 179 — 24 checks; browser on desktop and phone): 2 units or 2 products on credit refused; one item recorded; the paid sale found by receipt; preview 25,000 with nothing changed; returned B settles 25,000 (35,000 left, B back in stock); not returned twice; cash for part of the rest; an item from an unpaid credit sale refused with nothing changed; not more than owed; a partial use leaves 65,000 available, listed, then settles the rest; nothing more on a paid credit; the rest paid out; not in Payments Collected; swap with nothing paid → old credit recalled, new linked credit of 75,000, stock in and out; swap after paying 20,000 → new credit 55,000; swap paid now → 10,000 carried, 15,000 cash; swap with approval waits, rejected changes nothing, approved completes; another business sees nothing. Browser: the till records 2 credit sales from a 2-item cart; Returned item preview and apply; Swap preview and record. Full suite re-run.

- ◐ **180. Passkey-first sign-in for returning devices** (brief *Smart Login: Face ID, Passkey & Email Authentication*) — purpose: someone who set up Face ID / fingerprint / Windows Hello sign-in on this device signs in with one tap. Assessment: the sign-in page already offered the passkey button above the email form (155/167), with Quick PIN, rate limits, revocation and recovery. Scope (screen only — the server's checks are unchanged): when this device **remembers a passkey for S'Shop** (stored only after setting it up or signing in with it here, and forgotten when the server says it was removed or revoked) the page opens on **Continue with Face ID / Passkey** (*Fingerprint / Passkey* on Android, *Windows Hello / Passkey* on Windows, *Touch ID / Passkey* elsewhere), the business and *Welcome back*; email and PIN are hidden. **Sign in with Email Instead** shows the usual email (filled in), PIN with its visibility toggle, *Forgot PIN / Password?* and *Sign In* without reloading; **Back to Face ID / Passkey** returns. A failed or cancelled device check shows *Authentication unsuccessful* with **Try again** and **Sign in with Email Instead**. A device's screen lock alone never triggers this view; new users, other devices, passkeys switched off for the platform, a different address, or a revoked passkey get the standard sign-in. Quick PIN stays first where the device chose it. Facial or fingerprint data never reaches S'Shop.

  Acceptance criteria (browser with a virtual authenticator, Windows desktop and iPhone): a new device gets the email sign-in; after setting a passkey up, the passkey-first view with email hidden; email instead (email filled in, Forgot PIN, Back) and back without a reload; a failed check offers Try again and email, still signed out; Try again signs in; a revoked passkey brings the email sign-in back. **Not tested on real iPhones, Android phones, Macs or Windows Hello hardware** — the owner's check with 155/167.

- ✅ **181. Website and ordering link: in-stock products only, cart limited to stock, stock quantity** (brief *Website Stock Visibility & Cart Quantity Controls*) — purpose: customers see only what can be bought, cannot order more than there is, and see quantities only when the business wants. Assessment: one setting, *Show out-of-stock products* (default on), served the website and the ordering link; with it on, the website let out-of-stock products into the cart (the order was then refused at checkout); the ordering link sent every product's exact stock to the public and capped its cart at it; the website's cart allowed 99 of anything. Scope: three independent business-level settings in Website → Products → Prices & publishing (saved at once by `PUT /api/website/stock`, *website.products*) and in Settings → Orders — **Show in-stock products only** (default **on**; the existing setting, switched on for every business by migration 0055 as specified — a business can switch it back), **Limit cart quantity to available stock** (default on), **Show available stock quantity** (default off). In stock = on hand − reserved at the branch that fulfils online orders. On: out-of-stock products leave the listings, categories, search and recommendations and return with stock — the product, its publication and its stock never change. Off: they are shown as **Out of Stock** with details and photos, never orderable (there are no back-orders). The cart's **+** stops at what is available; the website's order page checks the cart against stock (`POST /api/site/cart/check`) and blocks checkout with *Out of stock — remove it* or *Only N can be ordered now* and a one-tap fix; checkout always checks stock again on the server (two customers can never buy the last unit). With the quantity off, the ordering link no longer sends numbers (*In stock*); on, *3 units available*. Other tenants and branches are never shown.

  Acceptance criteria (smoke 181 — 21 checks; browser, ordering link on desktop and phone; Settings → Orders): defaults; one shared setting; in-stock only hides and shows; In stock without a number, cart max 3; the number when on; off shows Out of Stock with max 0; checkout still refuses 4 of 3 and any out-of-stock product with the cart limit off; a product returns when stock arrives; unknown settings refused; another business keeps its own; the website hides out-of-stock products from listings and search, no number by default, max 2; off shows Out of Stock, not orderable, quantity when on; the cart check; products untouched. **The public website's pages were checked through its API, not in a browser** (the test business has no active website add-on in the browser run).

- ✅ **182. Platform support access: seamless, bounded, and a confidential Platform Security Audit Trail** (brief *Super Admin Tenant Access & Confidential Platform Auditing*) — purpose: the platform owner investigates and supports any business through the existing *Open business → Platform support access* (View only / Full access, 15 min – 8 h, reason, PIN), without the tenant's password and without an unaccountable backdoor. Assessment: roadmap 71 already gave the dialog, consent policy, PIN re-entry, server-side view-only, revocation and the banner. Gaps found: (1) a full-access session could create users, change roles, reset PINs, change security, approval rules and payment settings — a way to give itself permanent access; (2) an approval rule limited to some roles skipped support (it holds none of the business's roles); (3) signing out (or idling out) inside a support session left the support session open until its time limit; (4) when the time limit passed or the business revoked it, the platform owner was dropped to the sign-in page; (5) support sessions and the platform owner's sign-out were written into the business's ordinary audit feed (the owner's screenshot), and changes made by support looked like any user's. Scope: **full access never changes** people, roles, sign-in and security rules, approval rules, payment credentials, billing, the website's access and domain, and never decides approvals (refused *Not from a support session*); everything else follows the business's own approval workflow (a role-limited rule applies to support too); view only is refused at the server and its buttons are disabled. **Platform Security Audit Trail** (`platform_audit_log`, append-only — the database refuses update, delete and truncate; no foreign keys): request, approval / decline, start (reason, mode, *PIN re-entered*), end, revocation, expiry, sign-out, inactivity, and every change attempted (method, address, outcome) with the real platform administrator; per session counts of changes, refused attempts and pages read. Platform administrators only, from their own business (Settings → Platform → **Security audit**); businesses never see it. The business's audit feed keeps its own people's history unchanged; support sessions themselves are no longer added to it (the business still sees every session, with reason, in Settings → Security and is notified), and a change made by support shows as **S'Shop Support · name**. **Session**: the indicator reads *Platform support session · business · access · time left · You: name (S'Shop support)* with **End support session** (*Exit tenant* on phones); ending, the time limit or a revocation returns to the Platform Owner Console without a new sign-in (the old token can do nothing else). Existing consent (notify / approval), the 24-hour approval window and tenant revocation are unchanged.

  Acceptance criteria (smoke 182 and the updated 71 checks; browser, desktop and phone): opens the tenant workspace directly at its own address; modules, settings, people and audit can be read; an ordinary change works and is marked *S'Shop Support* in the business's trail; users, roles, security, approval rules, billing and passkeys refused and recorded; no account created; a role-limited write-off rule sends support's write-off for approval and support cannot approve it; the trail holds start (reason, mode, authentication), changes and refusals; not readable inside a support session or by a tenant administrator; sign-out ends the support session; view only refused; revocation stops access at once and the console opens; the time limit stops access, recorded once; the database refuses deleting or editing the trail.

- ✅ **183. The Tenant Administrator role: optional permissions, locked essentials** (brief *Tenant Administrator Role & Permission Management*) — purpose: the business's administrators edit their own role like any other. Assessment: the role was full access (`*`) with no Edit button; the server refused any change. Scope: the same **Edit** button and editor (grouping, saving, *Toggle all*) open with every permission checked; the role's name and description stay fixed, it always sees every branch and record. **Locked on** (checked, disabled, *Required for Tenant Administrator — cannot be disabled*): Manage users, Manage roles & permissions, Manage all settings (and every settings area), Manage branches, Approve requests, View audit trail. Everything else can be switched off; it is stored as the role's switched-off list (`roles.excluded_permissions`) — the role keeps full access for everything else, its maker-checker exception, the platform owner's console and its approval rights. Only a Tenant Administrator of the same business, fully signed in and not through support, can save it (others see no Edit button and are refused by the server); an essential permission sent switched off is refused (*Required permission*); every save is in the audit trail with before and after. Switched-off permissions take effect at once on the server, in the app and in notifications; other businesses and roles are untouched.

  Acceptance criteria (smoke 183, browser desktop and phone): the Edit button; all checked on opening; essentials locked and explained; an optional permission switched off, saved, enforced, shown (*all but 1 permissions*) and switched back; essential and settings permissions refused through the API; audit before/after; another business unaffected; a role holding *Manage roles* sees no Edit button and is refused; S'Shop support refused.

- ✅ **184. Live customer search at the till, quick customer creation** (brief *Live Customer Search & Quick Customer Creation During Sales*) — purpose: find the customer from the first letter or digit and add a new one without leaving the sale. Assessment: the field found a customer only from a complete mobile number, then attached them automatically. Scope: one field, *Search customer by name or mobile number*; from the first character (debounced, only the latest answer shown) a list of up to 8 matches — initials, name, mobile — by first, middle, last or full name (any order, case-insensitive) or any part of the number in `07…`, `01…`, `254…` or `+254…` form; names starting with the search first, then the most recent customers; keyboard (↑ ↓ Enter Esc). **Only a picked customer is attached** (typed text never is); the picked customer's card has *Remove customer* to change it. No match: *No matching customer found.* and **+ Add new customer**, which opens the usual customer form on the sale with the name or number filled in; a number already registered is refused naming who has it (in any format); the new customer is attached. Cart, quantities, prices, discounts and payment choice are kept throughout. Picking fills the customer's number into the M-Pesa field unless the cashier typed another. Loyalty, history, receipts and credit follow the picked customer as before. People who cannot create customers keep the earlier way (full number + first name, created with the sale). Same permissions as before (*Record sales* or *View customers*), never another business's customers.

  Acceptance criteria (smoke 184, browser desktop and phone with a slow network): first letters list every match, narrowing as you type; full name and surname; partial, 254 and +254 numbers; a complete number finds exactly that customer; nothing typed or no match → empty list and *Add new customer*; long lists limited; wildcards literal; cashier allowed, others refused; another business's customers never shown; duplicate refused naming the customer; the new customer attached and the sale linked; cart kept; M-Pesa number filled and an edited one kept; a slower older answer never replaces a newer one. 50,000 customers: under 80 ms per search on the scratch database.

- ✅ **185. My profile: name, profile photo and the account menu** (brief *User Profile, Avatar & Personal Account Management*) — purpose: every person, whatever their role, personalises their own account from the avatar. Assessment: the top-right and sidebar avatars already opened a menu with Preferences, Change PIN and Sign out (initials only); the top-right one was hidden on phones; nobody could change their own name or add a photo; audit entries showed a person's current name, so a rename would have rewritten history. Scope: the avatar (top-right on every screen size, the sidebar profile, the phone's More page) opens **My profile · Edit profile · Change PIN · Face ID & passkeys · User preferences · Sign out** — the PIN dialog, passkey / Quick PIN cards and preferences are the existing ones. **My profile** (Settings → Personal): photo, name, email, role, branches and links to sign-in & security. **Edit profile**: full name (2–80 characters, tidied) and photo — upload, crop and reposition (drag, zoom; square 512 × 512 made in the browser), preview, replace, remove (back to initials); email, role and branches shown read-only (never changed here, whatever is sent); *Save changes* only for a valid change. The server accepts PNG, JPEG or WebP up to 1 MB whose own header shows a real square-ish image of 64–2048 px; stored on the person's sign-in identity (shared by their linked access to the tenant's other businesses) and served at an unguessable address that changes with each photo (`nosniff`-style sandbox policy). The photo shows round and never stretched in the menu, sidebar, More, Settings → Users and Leaderboards; the name everywhere the person appears. The audit trail now keeps the name a person had when they acted (`audit_log.actor_name`), and the change itself is audited (name before/after; photo added / replaced / removed — never the photo or any credential). Only the person changes their own profile; S'Shop support never does. Name lists in other records (sales, receipts) show the current name, as before.

  Acceptance criteria (smoke 185; browser, desktop light and phone dark): the menu from both avatars with its six entries; Save off until a valid change; email, role and branches read-only and unchanged even when sent; name saved and shown in Users; audit before/after; earlier entries keep the old name; fake, text, non-square, too small and over-1 MB files refused; photo saved, cropped, shown round 512 × 512 without stretching, served as an image only; replaced (old address gone) and removed (initials); any role edits only their own; leaderboards carry the photo; support refused; Face ID & passkeys opens the existing settings.

- ✅ **186. Out-of-stock products while selling; Manage branch prices** (brief *Branch-Based Product Visibility & Branch Price Management*) — purpose: the business decides per role whether out-of-stock products appear while selling, and its Tenant Administrators manage each branch's prices in one place. Assessment: the till showed every product of the branch with out-of-stock ones greyed (with no way to hide them); branch prices (176) were set one product at a time; a price of 0 — at a branch or as the default — was **sold at 0**, and the website and ordering link offered such products **for 0**. Scope: **View out-of-stock products when recording sales** (`sales.view_out_of_stock`, Sales group of the role editor) — off: the till's product list, its categories and search, the barcode lookup at the till (`for_sale`) and, for people who only sell, the global search show only products with sellable stock at the branch (hidden, not greyed); they appear as soon as stock arrives; on: as before. Never allows selling stock that is not there. On for every role that records sales except **Salesperson** (migration 0058 and the default roles); Tenant Administrators change it per role. **Manage branch prices** (Settings → Products → *Manage branch prices*, and Settings → Branch prices; Tenant Administrators only, fully signed in, never S'Shop support): pick a branch; every product sold there with photo, code, category, stock at the branch, default price, the branch's own price (switch + amount), effective price and status (*Default price*, *Branch price*, *Reset to 0*, *No price*, *Waiting for approval*); filters for name/code, category, stock and status; phones get one card per product. Actions: edit prices in the table and *Save prices*; *Reset selected to 0*, *Reset category to 0*, *Reset all branch prices to 0*, *Restore default* (selected / all) — each confirmed with the branch and the number of products. A reset keeps the branch's own price at **0**: shown as 0, never the default, never sold (the till shows *Price not set* and refuses it; the server refuses the sale *Price needed*; online it is *Price on request*) until a new price is set — which applies as soon as it is saved, or approved when *Product edit* needs approval (one request for the whole change). *Restore default* inherits the current default price. Changes are explicit lists with the price each was seen at, applied in one transaction (refused whole if any changed meanwhile; duplicate submissions refused), never touch stock, products or other branches, and are audited per product (before/after, branch, person, approval) plus one summary. Historical sales, credit sales, receipts and reports keep their prices. The product page's *Price by branch*, the product form's branch pricing and the catalogue's branch filter are unchanged and show the same prices.

  Acceptance criteria (smoke 186; browser, desktop light and phone dark): Salesperson off by default, others on; off hides out-of-stock products at the till and in the till's barcode lookup; switching the permission on shows them at once without allowing their sale; a product appears when stock arrives; branch prices for Tenant Administrators only (Manager and support refused, also through the API); list with stock, default, own, effective and status; a stale price refuses the whole change; prices must match the action, each product once; reset two products to 0 — other branches (default and own) untouched, stock and product unchanged; a reset price is never sold (not at 15,000, not at 0) and shows 0 at the till; historical sale unchanged; a new price applies at once and sells; restore inherits the default; audited per product and as a whole; with *Product edit* approval on, sent for approval, marked waiting, applied once approved; in the browser the confirmation names branch and count, the till shows *Price not set* and refuses it, a Manager has no access.

- ✅ **187. Quick PIN setup for new users: refusals were silent** (brief *Troubleshoot Quick PIN Setup for Newly Created Users*) — **root cause:** the server and its rules were working (reproduced: a new Salesperson, Manager, custom-role user and the Tenant Administrator all create a Quick PIN, blank device name included). But the setup dialog's *Save* button (`ActionButton`) deliberately leaves error messages to the screen that uses it, and the Quick PIN dialog never showed them. Every refusal therefore looked like nothing happening: a wrong current PIN, a guessable Quick PIN (1111, 1234, 2468-style runs are refused by the server) or a Quick PIN equal to the full PIN — likely for new users given a numeric PIN such as 7413 who reuse it. The browser also did not check the guessable rule, so *Save* was active for PINs the server would refuse. Fix: the dialog shows every refusal (in the dialog and as an alert); the guessable rule is checked as you type (*Save* stays off and says why); show/hide eyes on New Quick PIN and Repeat (as on the full PIN); and, for the whole app, an action button now shows any error its screen did not report (`wasReported`), so no refused action fails silently. Unchanged: full-PIN verification, the 4–6 digit rule and the platform minimum, rate limits and lockouts, hashing, trusted devices (a changed Quick PIN still revokes other devices), tenant and role policy, passkeys, sensitive-action re-authentication; no administrative permission is needed. Linked access (roadmap 72) follows the person's own business's Quick PIN policy, as before.

  Acceptance criteria (smoke 187; browser, Salesperson on desktop and Manager on phone): every role may create it; wrong current PIN and full-PIN-as-Quick-PIN refused with messages; saved with a blank device name, the device trusted and named after the browser; the Quick PIN signs in at once on that device (a Quick PIN session); the Tenant Administrator the same; in the browser the eyes, *Save* off for 1234 with the reason, the server's refusals shown, success shown, sign-out then Quick PIN sign-in on the keypad. Real iPhone and Android devices still to be checked by the owner with 155/167/180.

- ✅ **188. Website publication requests and approval** (brief *Website Publication Requests & Approval Workflow*) — purpose: people who edit the website but may not publish submit their changes for review instead. Assessment: the website already had a draft, *Publish* (`website.publish`), preview, version history and rollback, and per-part edit permissions; without *Publish* there was no way forward. Also, two settings that change the live website at once (*show prices*, the stock display) needed only *website.products* — a way around any publication control. Scope: permission **Request website publication** (`website.request_publish`, Website add-on group, above *Publish website changes*). Website → bottom bar: publishers keep **Publish**; requesters without it see **Request Publication** (active when there are unpublished changes; *Awaiting approval* while one waits); others neither. **Request website publication** dialog: a summary generated from the real differences between the published website and the saved draft, section by section (*Products — 3 added · 2 hidden · 12 photos updated*, *About — settings updated*…), each expandable to its records with previous → proposed values (product and category names filled in); requested by, date and time, total changes, optional comments, *Preview proposed changes*; Cancel | Submit request. The **exact draft is kept** with the version it was based on (`website_publication_requests`, migration 0059); one request waits at a time; the draft seen must still be the draft saved. Workflow engine action **Website publication** (`website.publish`): the configured chain, else the **Tenant Administrator** by default; approvers are notified; Approvals → Waiting shows the summary, the comments and **Preview proposed website** (the snapshot itself: `/s/{slug}?preview=1&publication={id}`), with **Approve & Publish** (final step), **Return for correction** and **Reject**. The final approval must come from someone who may publish; it publishes exactly the snapshot (a new version, *Publication request by …*) unless something was published since (*Outdated request* — return it); changes made after submitting stay unpublished in the draft. Returned and rejected requests publish nothing; the draft stays for correction and resubmission; the requester is notified. Statuses *Unpublished changes · Awaiting approval · Returned for correction · Rejected · Published* in the bar; **Publication history** on the website overview (all requests for publishers and approvers, *My requests* for everyone). The two live settings now need *Publish* (or *Orders* settings, which they share). Inventory sync and automatic product updates are unchanged. Audited: requested, returned, rejected, withdrawn, published (with the request).

  Acceptance criteria (smoke 188; browser, desktop light and phone dark): a requester cannot publish; the summary shows the real change (About — Intro before → after); without the permission nobody submits; the live settings refused; one request at a time; the live website unchanged after submitting; waiting for the Tenant Administrator with a summary; detail and snapshot preview; Return for correction publishes nothing (comment kept, status Returned); resubmitted and approved: exactly the snapshot live, later changes still unpublished; history shows Published, approver and version; an outdated request refused; a configured chain used but the final approver must be able to publish; Reject publishes nothing; all audited.

- ✅ **189. Role editor: Save only when something changed** (brief *Roles & Permissions: Smart Save Button*) — Settings → Roles & permissions → Edit: the button reads **Nothing to save** (off) until a permission, *Toggle all*, the name, description, *Active* or a visibility scope differs from the role as opened; then **Save changes**; undoing every change switches it off again; *Saving…* prevents a second click; on success *Role saved* and the editor closes; a failure keeps the changes for a retry. A new role keeps *Save role*. The Tenant Administrator's locked permissions and every server check are unchanged.

  Acceptance criteria (browser): Nothing to save on opening; a permission ticked → Save changes; ticked back → off; Toggle all and the description count; saved with *Role saved*; reopened → Nothing to save.

- ✅ **190. Product photos managed from Website settings** (brief *Product Photo Synchronization*, part 1) — Settings → Website → Products → (product) → *Use the product's own photos*: the product's **own photos** (one source of truth, `product_photos`, shared by the catalogue, product pages, the till, stock, the website and the ordering link) are managed in place: **Add photos** (up to the business's photo limit; JPEG, PNG or WebP, at most 3 MB, at least 200 px a side; the same image twice on one product refused — also in the catalogue now), **replace**, **preview**, **remove** (confirmed: it leaves the product everywhere), **reorder** (drag, or the arrows on touch screens) and **primary photo** (the first; the star moves a photo first); *n/max photos*; the eye still hides a photo on the website only (website draft). Changes are saved together and only when something changed: new photos are **staged** (shown nowhere) and the change is applied **at once** for people who may publish (when *Product edit* needs no approval for them), otherwise it is **sent for approval** (*Product edit*'s chain, else the Tenant Administrator) — the catalogue and the live website keep the current photos until then. One change per product waits at a time; a change made on photos that changed meanwhile is refused (*Changed meanwhile*, at approval *Outdated request*). Approvals show the current and proposed photos with *Approve*, *Return for correction* and *Reject*; returned / rejected changes discard their staged photos. *Manage website product photos* alone is enough (no catalogue product editing granted). Website-specific gallery photos (toggle off) are unchanged. Migration 0060 (`product_photos.hash`, `product_photo_staging`, `product_photo_requests`).

  Acceptance criteria (smoke 190; browser, desktop light and phone dark): the photos with n/max; too small, not an image, already on the product refused; nothing-to-save refused; the limit; changed meanwhile; submitted → nothing changes anywhere; one waiting per product; Approvals with before / proposed; returned → staged photo gone; approved → new primary everywhere (catalogue, till, website catalogue, served photo); a publisher's reorder applied at once; audited.

- ✅ **191. Edit Sale with mandatory approval** (brief *Sales Editing with Approval*, parts 2–6) — Sales → (sale) → Corrections → **Edit Sale** (new, above Return items / Exchange items / Cancel sale; permission **Edit recorded sales** `sales.edit`, Sales group; Manager and Supervisor templates) opens the sale as it stands in Record Sale's building blocks: sale **date and time**, **branch**, **Sale Owner** (eligible staff of that branch), **customer** (search / add / replace / remove), **products** (search, scan tracked items, remove), **quantities**, **selling prices** (so discounts), **payments** (methods, amounts, references; verified payments — STK-confirmed M-Pesa, M-Pesa codes, exchange and return credits — shown locked), credit **due date**, **notes**. *Review changes* is off until something differs and the payments add up; the server returns the comparison (*Parameter · Original · Proposed*) and the effects on money (linked payment adjustments), stock (per branch), loyalty and customer, credit and performance; **Submit for Approval** needs a reason (no minimum length). Workflow action **Sale edit** (`sale.edit`): always approved — the configured chain, else the Tenant Administrator; maker-checker and the self-approval exception as everywhere; *Approve*, *Return for correction*, *Reject*. The sale is unchanged while it waits (one correction per sale; none while a return, exchange, cancellation or ownership change waits). On final approval, only if the sale is still exactly as reviewed (*Outdated request* otherwise), only the **differences** are applied in one transaction: stock quantities (a branch or date change moves the whole sale — reversed at the old branch and date, deducted at the new — with availability and stock history checked), tracked items, revenue and discount, payments (never edited: linked adjustment rows `payments.sale_edit_id`; allocations follow the branch and date), credit (amount owed follows the total, never below what was paid; due date; customer only before payments), loyalty points and customer totals (the difference, or moved to the corrected customer; points already spent recorded as unrecovered), sale owner (leaderboards, performance and branch figures follow). The sale keeps its id, receipt number, recording time and recorder; it becomes revision *n* with a **corrected receipt** `RCP-…-Rn` (*Corrected*, beside the original and earlier receipts; names the original receipt, reason and approver; corrected date and time). **Correction history** on the sale (every request: applied with its number, awaiting, returned, rejected; each with its comparison). Audited: requested, applied (before, after, every changed field, approval), returned, rejected, withdrawn. Not editable: returns / exchanges / cancellations, imported sales, recalled or written-off credit, credit ↔ paid conversion (cancel and record again), customer change when points were redeemed, a lower total than verified payments cover (use a return). S'Shop has no sales tax, so there are no taxes to correct. Migration 0060 (`sale_edit_requests`, `sales.revision`, `sales.effective_time`, receipts kind *revision*).

  Acceptance criteria (smoke 191; browser, desktop light and phone dark): loads the sale; nothing-to-save refused; permission needed; reason required; the comparison and implications; submitted → sale, stock and payments unchanged; one waiting; requester cannot approve; approved → same receipt number / recorder / time, customer and price corrected, cash difference a linked adjustment, customer totals and points moved, R1 receipt with the original kept, history; quantities and an added product move only the difference; cash → card by adjustments, R2 lists the corrected payment; rejected → unchanged; branch change refused without stock, then both branches reconciled; earlier date checked against stock history (returned); verified M-Pesa locked, lower total refused, higher total allowed; credit amount and due date, never below paid; outdated request refused; cancelled sale not editable; audited.

- ✅ **192. Edit Sale: barcode restoration and stock reinstatement** (brief *Barcode Restoration & Stock Reinstatement on Sale Edit*) — completes 191. On final approval only: a **removed** tracked item returns to the selling branch with its **original barcode** (same item, Sold → In stock, no new barcode) and can be sold again; a **replaced** item comes back and the replacement is marked sold; a **reduced** quantity restores only the difference, an **increased** one deducts only the extra (availability checked); unchanged items keep their movements and statuses; products sold by a shared product barcode change quantity only (the barcode is never deleted or duplicated). New **Return removed items to stock** choice on Edit Sale (on by default; off for goods that cannot be resold — then nothing is reinstated and the barcodes stay sold; a branch or date change always returns them). Before reinstating, each item must still be *sold* and its barcode not carried by another active item (*Item already back* / *Barcode in use*: the correction is refused, to be returned). Movements reference the sale (`sale_revision`, with the correction number), so the barcode history links the original sale, the correction and any resale, and the stock ledger opens the sale. Approval refreshes stock, the till, products and the website at once. Pending or rejected corrections never touch stock.

  Acceptance criteria (smoke 192; browser): three tracked items, B removed → B in stock with the same item and barcode, A and C sold, +1 stock, quantity 2, history links sale + correction, B sold again; a replaced unit back and the replacement sold; an item already reinstated refused; reduced / increased quantities move only the difference with the product barcode unchanged; *not returned to stock* shown and honoured.

- ✅ **193. View own approval requests** (brief *View Own Approval Requests*) — permission **View own approval requests** (`approvals.view_own`, Administration, below *Approve requests*; in every role template; granted to existing roles so nobody loses their view). Approvals → **My requests (n pending)** with **All · Pending · Approved · Rejected · Cancelled** and counts; each request shows its reference (REQ-…), type, description, record link, submission time, status and level, assigned approver(s), decision time, approver and comments, and opens to its full progress and history. Without the permission (and without *Approve requests* or *View audit trail*) the person's own requests are not listed and `GET /api/approvals?mine=true` is refused. Viewing never grants approving: no Approve or Reject without approval rights (maker-checker unchanged). People with both see their own and those assigned to them; it opens on *My requests* for people who only follow their requests. Statuses refresh live; the requester is notified of decisions (*Receive updates on own approval requests*).

  Acceptance criteria (smoke 193; browser, desktop light and phone dark): refused without the permission; counts by status; own pending request with level and assigned approver, cannot approve; rejected with approver and comment; the initiator notified; only own requests; without the permission not listed; My requests (1) first with filters and reference, no Approve / Reject.

- ✅ **194. Role-based and branch-specific notifications** (brief *Role-Based & Branch-Specific Notifications*) — every notification now records its **category**, the **module permission** its record needs and its **branch** (`notifications.category / perm / branch_id / mandatory`, migration 0061, earlier ones classified and their branch recovered where possible). New permission group **Notifications** (Toggle all): *Receive sales · credit sales and repayment · stock and transfer · customer and loyalty · expense · order · assigned approval · updates on own approval requests · website management · administrative and security notifications*; existing roles keep everything they received, templates get what fits the role. A person receives, sees, counts and opens a notification only with its *Notifications* permission **and** its module permission **and** access to its branch (assigned approvals and own requests reach them wherever they are; account and business security alerts — support access — always). The rule is applied when sending and again on every read, count and open, so a change of role, permissions or branches takes effect at once without deleting history; opening one no longer available says so. Notification centre: **All · Unread · Read**, category chips with unread counts (only categories with notifications), branch filter, *Mark as read* per item and *Mark all read* (visible ones only). The Approvals badge counts only requests the person may decide now. In-app is the only staff channel (email and WhatsApp go to customers and the platform owner), so it is the one filtered.

  Acceptance criteria (smoke 194; browser): out-of-stock alert to the responsible people at its branch (category and branch shown); not to another branch's user nor to a role without the permission; hidden at once when the module permission is removed (unread count follows, cannot be opened) and back when restored; category and status filters; mark read / all read; approval badge only for decidable requests; the Notifications group in the catalogue.

- ✅ **195. Website product photo framing** (brief *Live Website Product Photo Framing*) — with *whole product* photos (fit: contain) every product frame has the same shape; the photo is centred and scaled to the largest size that shows all of it (never stretched or cropped), with less padding (4 %), on a clean light neutral frame in both modes, and its own white background blends into the frame (`mix-blend-mode: multiply`) so studio shots no longer look like a white box in a grey frame; the hover zoom stays inside the frame. Cards (catalogue, featured, categories), the product page gallery and website previews; *crop to fill* (cover) unchanged. Original photos, prices, stock, cart and publishing untouched.

  Acceptance criteria (browser, desktop light and phone dark): portrait, landscape and square photos in frames of one size, contained, on the neutral frame with the blend.

- ✅ **196. Split payment with the rest on credit — cheapest items first, a credit record per item owing** (brief *Split Payment & Intelligent Credit Sale Allocation*) — root cause: *One item per credit sale* (179) was enforced on the whole cart (`create_in_tx` refused any credit cart of more than one unit; the till split full-credit carts into separate sales, but a split payment with *Leave the rest on credit* had no such path) while a sale could hold only one credit record (`credit_sales.sale_id` unique). Now: a sale of several units left (partly) on credit — split payment with the rest on credit, or *Credit sale* with or without a deposit — is **one sale and one receipt**; the money received (confirmed payments only: STK and manual M-Pesa checks unchanged) pays the **cheapest units first** by their selling price after discounts and their share of points redeemed (equal prices in cart order, then unit order), and **every unit still owing gets its own credit record** (`credit_sales.sale_item_id`, `unit_no`, `item_price`, `paid_at_sale`, migration 0062) — same sale, receipt, customer, branch, salesperson and due date; fully paid units get none. Each record is repaid, recalled (that unit only; tracked items by their own barcode) or written off on its own in Credit Sales; the receipt shows the total balance; the credit list and page name the item and what was paid at the sale. Returns and cancellations close the returned units' credits and refund only money actually received; Edit Sale refuses such sales (corrected through Credit Sales). Payments are recorded once on the sale. A sale of one unit keeps its single credit record exactly as before; *One item per credit sale* off keeps one credit for the whole sale; earlier credits are unchanged. Till: **Payment Allocation Summary** (collapsible) per unit — price, allocated, credit, *Fully paid / Partially paid / Unpaid* — recalculated with every change; the separate-sales split of 179 is replaced by the one sale. Sales list, reports and the returned-item search read a sale's credits as one.

  Acceptance criteria (smoke 196; unit test; browser): the example (139,500; M-Pesa 50,000 + cash 40,000 → Amber paid, Pearl credit 49,500 after 62,500, one receipt, payments once, stock once); credit page with item and paid-at-sale; receipt balance; repayment on its own; several items owing with quantities, a shared barcode, tracked rings (own barcode each), bank + cash; full credit with a deposit; fully paid split → no credit; recall of an unpaid tracked item restores its barcode and closes only its credit; a unit's credit cannot recall another item; cancellation closes all credits and refunds only the deposit; returning the paid item refunds it and leaves the credit; Edit Sale refuses; credit list names each item.

- ✅ **197. Cross-branch barcode recognition and stock receiving** (brief *Cross-Branch Barcode Recognition & Stock Receiving*) — investigated: a shared barcode was already recognised in every branch and received independently per branch for products available everywhere, but a product **limited to some branches could not be received anywhere else** (*This product is not available in the selected branch*), and a new barcode was added to the product at once (only with *Edit products*), before any stock was received. Now: receiving makes the product available at the receiving branch when the receipt is posted (audited); other branches' quantities never change; the same shared barcode keeps one record and independent quantities per branch. A **new barcode** for a known product opens a compact confirmation (*This barcode is not yet registered against this product. Would you like to add it as an additional barcode and continue receiving stock?* — product and code, the new barcode, receiving branch, quantity; **Add barcode & continue** / **Cancel**); it is sent with the receipt (`add_barcodes`) and **registered only when the receipt is posted or finally approved** (refused or rejected receipts register nothing); without *Edit products* the receipt goes for approval (the *Stock addition* chain, else the Tenant Administrator); *Allow Multiple Barcodes per Product* respected; a barcode of another product is blocked with its name; individual-item barcodes stay unique (moved between branches by transfers). Recognition is shared by the till, receiving, stock taking, transfers and search (one lookup).

  Acceptance criteria (smoke 197; browser): the shared barcode recognised at another branch; received into a second and a third branch (product limited to the first), each branch's quantity independent; same branch again adds; unconfirmed new barcode refused; *Add barcode & continue* receives into that branch only and registers the barcode, recognised everywhere; another product's barcode blocked; without *Edit products* sent for approval — rejected registers nothing, approved registers and receives; one barcode per product respected; a unique item barcode not received twice.

- ✅ **198. Audit of 192–197: gaps fixed** — (1) a **stock transfer** into a branch that did not offer the product was still refused; now it is received there and the product made available (one rule for receiving and transfers, `inventory::make_available`). (2) A **per-item credit could swap any item** of its sale (including a fully paid one); now, like recall, it swaps its own item only. (3) **Overdue reminders**: a sale with several per-item credits would have sent the customer one WhatsApp per item; now one per sale with the total. (4) *Nobody can approve* alerts were unclassified (Administration) and could miss requesters without that permission; now they are *updates on own requests* (migration 0063). A unit test checks every notification kind the code sends is classified.

  Acceptance criteria (smoke 198; unit test): transfer into a branch not offering the product received and the product made available; a per-item credit cannot swap another item and its own swap leaves the other credit untouched; the credit statement opens; every notification kind classified.

- ✅ **199. Tenant Administrator permission flexibility** (brief *Tenant Administrator Permission Flexibility*) — supersedes the locks of 183: every Tenant Administrator permission (administration, audit trail, every settings area) is editable like any other role, all on by default; *Toggle all* covers whole groups; *Save changes* only when something changed (also refused by the server). Switching off a **critical** administrative permission (*Approve requests, Manage branches, users, roles & permissions, all settings, View audit trail*) shows a warning listing them and needs the person's **PIN** (verified on the server; a wrong PIN changes nothing). **Recovery:** Tenant Administrators can always open Settings → Roles & permissions and edit the Tenant Administrator role — whatever they switched off (including *Manage roles & permissions*) — so the business can never lock itself out; other roles stay read-only to them until the permission is back; the last active Tenant Administrator still cannot be removed or deactivated, support sessions never change the role, and other businesses' roles are untouched. Enforced everywhere: the session (`-perm`), navigation and screens, the API, **approvals** (a switched-off *Approve requests* now overrides full access — no decisions, no badge) and **notifications** (a switched-off notification or module permission now overrides full access in delivery). The list shows *n of N permissions* and drops *Full access* when anything is off. Audit: before / after, turned off, turned on, PIN confirmed, who and when.

  Acceptance criteria (smoke 183 / 199; browser): critical permission refused without PIN and with a wrong PIN; nothing-to-save refused; a settings area off without PIN and enforced; audit trail refused when off; no approval decisions or badge when *Approve requests* is off; recovery — without *Manage roles & permissions* only the Tenant Administrator role is editable, other roles refused, everything restored; audit entries; other roles cannot edit it.

- ✅ **200. Inactive product visibility & search restrictions** (brief *Inactive Product Visibility & Search Restrictions*) — root cause: the product search (`/products` without a status) returned every product and Stock Receiving even asked for `status=all`; the barcode lookup, stock listings and the global search did not look at the status either (sales, Edit Sale, transfers, orders, the till's list, the website and the ordering link already refused or hid inactive products). Now inactive products are left out of every operational search and list — Stock Receiving, stock searches and listings, stock taking, adjustments, transfers, the till, Edit Sale, orders, the global search, the website and the ordering link — on the server (`/products` defaults to `active`; `inactive` / `all` only for people with `products.view`; `/stock` and `/search` skip them) and in the screens. Active products with zero stock stay searchable for replenishment. Only *Products → Inactive / All* shows them. **Barcodes:** scanning an inactive product's code is refused with *This product is inactive and must be reactivated before use.* — never "not found", never *New product*, and its barcode still cannot go to another product; returns and duplicate checks still identify it (`include_inactive`). **Receiving** into an inactive product is refused unless it is reactivated with the receipt (*Activate product*, `products.deactivate`). Activation and deactivation (direct, bulk or approved) push a live refresh to every open search, till and stock screen. History (sales, returns, receipts, credit sales, stock movements, audit) is untouched; earlier sales of an inactive product can still be returned. Tenant isolation, branch access, permissions and approvals unchanged.

  Acceptance criteria (smoke 200; browser 200 desktop light / phone dark): product search lists the active zero-stock product but not the inactive one, the catalogue's Inactive / All filters still do, a seller cannot ask for inactive products; stock listing, till list and global search leave it out; scanning its barcode (back office and till) is refused with the message; identified with `include_inactive`; its barcode cannot start a duplicate product; no receipt or sale for it; an earlier sale of it is returned with history kept; reactivated it is back everywhere and receives stock; *Activate product* on a receipt reactivates it.

- ✅ **201. Credit repayment & WhatsApp receipt sharing** (brief *Credit Repayment & WhatsApp Receipt Sharing Enhancements*) — (1) **Optional M-Pesa code on repayments:** Credit Sales → Record payment → M-Pesa labels the field *M-Pesa confirmation code (Optional)*; partial or full repayments save without it. A code given must look like one (8–12 letters and digits) and is refused when already recorded on any sale or repayment (the sale-side check now also sees repayments, so a code first used on a repayment is no longer a database error at the till); the unique index on M-Pesa references stays. Payment history marks *Verified by M-Pesa* (STK) or *Recorded manually* (± code); the audit records `verification`. STK-push repayments keep every check. Balances, settlement, approvals and audit unchanged. (2) **WhatsApp receipt sharing:** the receipt's WhatsApp button opens a review dialog with the **sale customer's own** number (never the branch's, salesperson's or business's) in international form and the editable message with the secure link; without a number it is typed there (local numbers get the business's country code from its time zone). Phones/tablets open the WhatsApp app (wa.me, web fallback); computers open WhatsApp Web in one reused tab (signed-in sessions go straight to the chat) or the Desktop app (*Use WhatsApp Web* offered when it does not open), remembered per device. *Share PDF…* (the earlier share sheet) and *Send automatically* (WhatsApp Business API) stay in the dialog. Credit repayments get the same dialog: *Send on WhatsApp* after saving or beside any payment sends a payment confirmation (amount, method/code, balance, receipt link). PDF, Print, Image, Email and Link unchanged. There is no separate repayment receipt document (the confirmation message links the sale's receipt).

  Acceptance criteria (smoke 201; browser 201 desktop light / phone dark with an iPhone user agent): M-Pesa repayment without a code recorded (partial and full); malformed code refused; the same code refused twice, and on a sale after a repayment; history `verified` false with the code kept; audit `manual`; receipt WhatsApp number is the sale customer's. Browser: dialog shows +254… and the secure link; desktop opens `web.whatsapp.com/send?phone=…&text=…`, the Desktop app falls back to WhatsApp Web when nothing opens; phone opens `wa.me/…`; a walk-in sale asks for the number and formats 0712 345 678 as +254712345678; repayment modal shows *(Optional)* and saves *Recorded manually · no code*. Real Android / iPhone / macOS devices and an installed WhatsApp Desktop stay with the owner's device checks.

- ⏳ **202. Receipt printing infrastructure & receipt customisation** (brief *Receipt Printing Infrastructure & Receipt Customization*) — assessment delivered, **awaiting the owner's approval** before any build: [receipt-printing-assessment.md](receipt-printing-assessment.md). Today: one frozen receipt template for every channel; printing goes through the browser's print dialog (a 50 mm PDF), no ESC/POS, no printer registry, auto-print, print history or remote printing; receipt toggles for logo, branch, contact, customer, salesperson, loyalty and payment reference. Proposed: 202-A browser printing with 58 / 80 mm / A4, preview, test print, auto-print (off by default), print log, receipt appearance incl. **Product Name Appearance** concealed on the server, per-receipt override, Sales & Receipts permissions (no new dependency, no cost); 202-B in-browser ESC/POS (WebUSB / Web Serial / Web Bluetooth BLE) with cutting; 202-C a S'Shop print agent in Rust for network printers, shared branch printers and remote printing (no subscription; optional code signing). QZ Tray and PrintNode assessed and not recommended.

- ✅ **203. Stock receiving: pending approval & duplicate submission control** (brief *Stock Receiving: Pending Approval & Duplicate Submission Control*) — review found **no** check against receipts waiting for approval: the same delivery could be submitted again by anyone, and a unique item label could sit in two waiting receipts until the second approval failed. Now, when a product is chosen, a label scanned and (on the server, atomically) when the receipt is submitted: a unique item barcode already waiting anywhere and the same delivery under the same delivery note are always refused; the same branch + product + quantity + barcodes is refused with *Block duplicate pending stock receiving submissions* (on); another delivery of a product waiting at the branch is a notice, refused only with *Block additional receiving…* (off); shared barcodes waiting at another branch never block; several barcodes per product are compared as a set. The notice **Stock Receiving Pending Approval** shows product and code, barcode (masked per permission), branch, pending quantity, REQ- reference, delivery note, submitter and time, status and level, approvers (requester / approvers / auditors), with *View pending request*, *Notify approver* (rate-limited, audited) and *Close*. Settings → Stock → **Stock Receiving Controls** (four switches). Approval posts once through the normal checks; rejection or cancellation releases at once (live refresh). Advisory locks per product and per unique label make simultaneous submissions safe. Also fixed: an approved receipt that reactivates an inactive product was refused as inactive (roadmap 200 follow-up).

  Acceptance criteria (smoke 203; browser 203): waiting receipt listed with its details; duplicate refused (also from another user, who does not see the approver); additional delivery allowed as a notice, refused when blocking is on; same delivery note always refused; another branch never blocked; a waiting unique label refused at any branch and shown on scan; rejection releases it; approval posts once (one unit, one movement) and normal validation follows; two simultaneous identical submissions → one waiting; notify approver once per 10 minutes, audited, refused when switched off; check off shows only refusals; everything released after rejection. Browser: notice with reference, submitter, approver and actions; *Receive* blocked; desktop light and phone dark.

- ✅ **204. Responsive product name display** (brief *Responsive Product Name Display Enhancement*) — long names were cut with "…" in the till (2 lines), cart, sale, credit, order, transfer, stock and stock-take lines and in mobile list rows. One shared `ProductName` component now shows the **full name, wrapping** as the screen needs (default *Automatic / Full name*), or limits it to one, two or three lines with the full name on hover and on tap (where the name is not itself a button). Settings → Products → Display preferences → **Product Name Appearance** (validated on the server); independent of the website's card settings. Applied to the till (cards, lists, cart, checkout), Edit Sale, exchanges, sale and credit details, recall / swap / settle dialogs, orders, transfers, stock lists and mobile rows, stock taking, scanned deliveries, bulk deactivation, dashboard products and global search results.

  Acceptance criteria (smoke 204; browser 204): automatic is the default; a limit is saved and reaches the profile; invalid values refused. Browser: a long name shows in full at the till and in stock (no clipping) on desktop and phone; *Single line* clamps it with the full name on hover.

- ✅ **205. Tenant Administrator approval override & maker-checker exception** (brief *Tenant Administrator Approval Override & Maker-Checker Exception*) — **root cause:** roadmap 150 kept six money actions (sale returns/refunds, sale cancellations, credit write-offs and recalls, expenses, counter discounts) from Tenant Administrator self-approval whatever the setting, so the Tenant Administrator's own sale cancellations (e.g. RCP-2026-000103 / 000104) showed *Nobody can approve this request yet* with no Approve button. Not a frontend issue — the engine (`workflow::eligibility_for`) refused them, and the Approvals screen showed the server's answer. Fixed centrally in the workflow engine: with **Allow Tenant Administrator Approval Override** (the existing Settings → Workflow engine switch, on by default — no duplicate setting) the Tenant Administrator (only that system role; not other administrators, managers or approvers) may approve or reject their own requests of **every** approval type, decide steps assigned to others, and decide a later level of a request they already decided (levels still in order), individually or in bulk. Applies at once to waiting requests (nothing resubmitted, nothing auto-approved). Effective permissions respected (*Approve requests* off → no decisions). The Approvals card notes the override and the decision asks for a reason; decisions record `self_approved`, `repeated_level`, `assignment_override`; the audit adds `administrator_override`, `override_reason`, `status_before`. All business validations, first-decision-wins and tenant isolation unchanged.

  Acceptance criteria (smoke 150 updated, 205; browser 205): policy off → own cancellation refused, *only requester*; switched on → the same waiting request is actionable at once with no warning; approval cancels the sale and returns stock once, never twice; audit carries self-approval, override, reason and status before; bulk approval of two own cancellations; own rejection; an ordinary approver never approves their own request nor two levels; the Tenant Administrator approves another person's request, overrides a level-1 assignment, then decides level 2, both flagged; an expense self-approved. Browser: Approve / Reject and the override note on the card, the reason asked for, the sale cancelled; desktop light and phone dark.

- ✅ **207. Critical: barcode-level stock validation still failing** (brief *CRITICAL BUG — Barcode-Level Stock Validation Still Failing*) — reported: *Aventus Creed For Her 75Ml*, barcode 6161106400836, 3 units recorded in the stock take, 9 allowed for sale. **Why 206 did not stop it:** 206 let a scanned barcode sell its own units **plus unassigned units** (units under no barcode), and the stock take sent per-barcode counts "only while they fit the total" — scanning 3 units under the barcode and typing a total of 9 recorded 3 under it and left 6 unassigned, which that barcode could then sell (9 in all). A stock take done before 206 went live (all units unassigned) behaves the same. Also found: a barcode typed where typing is off was added to the cart with no barcode (product cap only); the item sheet capped the quantity at the product's stock, not the barcode's; adding a product from the item sheet merged it into a line of another barcode; a sale request without `scan_source` was not checked per barcode; units added by an approved Edit Sale were taken from other barcodes. **Fix:** `stock_levels.barcode_counted_at` (migration 0065, back-filled from stock takes already applied per barcode; nothing reallocated). Once counted by barcode at a branch, a barcode sells only its own units (server, under the stock lock; message *Only 3 units are available under this barcode in the selected branch. Additional units may be available under other barcodes.*); a sale line without a barcode is refused; a stock take must put every unit under a barcode (one barcode: automatic) and cannot be retyped as a total; receipts name the barcode. Till: the limit is enforced for scans, the + button, the item sheet quantity (shows the limit), two lines of one barcode, products picked from the list (must be scanned) and typed codes where typing is off; Edit Sale scans counted products. Products never counted keep the 206 behaviour until counted. **Stock → Barcode check** (read-only): sales since 206 that sold more under a barcode than it held (tenant's own branches: branch, product, barcode, units under the barcode before the sale, sold, excess, counted before or not, discrepancy, recommended action) and counted products holding units under no barcode — nothing is cancelled or corrected automatically.

  Acceptance criteria (smoke 207; browser 207 desktop light / phone dark): the reported case — 9 units, never counted: still sell (206 behaviour); a count of 3 under A with a typed 9 is refused (root cause); count A 3 · B 4 · C 2 → lookup and check-barcode give 3; a request for 9 under A rejected with the exact message; leaving out `scan_source` does not widen it; 2 + 2 on two lines refused; a line without a barcode refused; 3 under A sell, B and C untouched; the 4th refused (Only 0); cancellation restores A's 3; two simultaneous 2-unit sales under A → one succeeds; an approved Edit Sale adding a unit takes it from the line's barcode (B); a typed recount and a receipt without a barcode refused; receipt under C; another branch has none of these units; reconciliation shows no excess for the product and lists earlier unassigned sales with actions; 206 checks updated (partial count refused; counted product with a removed barcode listed for recount). Browser: picked without scanning must be scanned; the 4th scan shows the exact message; + stops at 3; typing 9 in the item sheet stays 3 with the limit shown; Stock → Barcode check renders; no horizontal scroll; no page errors.

- ✅ **208. Stock transfers: the last unit and barcode-level dispatch** (brief *ENHANCEMENT — Stock Transfers & Barcode-Level Dispatch Validation*) — **found:** the server already accepted the last unit (it refused only more than available) — now covered by tests at create, approval and dispatch; transfers had no notion of barcodes, so dispatch took units under no barcode first and then from the largest barcode (not the ones being sent), and receipt put everything under no barcode at the destination; units on transfers awaiting dispatch could be promised again; approval did not re-check stock. **Change:** `transfer_items.barcode` (migration 0066): one line per barcode of a product. Create checks per barcode under the stock lock — own units (plus unassigned while the product is not counted) minus units on other open transfers — with *Only X units are available under this barcode in the source branch.* / *No stock is available for transfer under this barcode.*; zero or negative quantities refused; a counted product must put every unit under a barcode; submit and approval re-check; dispatch takes exactly those barcode units; receipt books them under the same barcode at the destination (existing balance grows, or the barcode's balance starts there); short/damaged written off under the barcode; cancel and reject release held units. Leaving the source at zero is never an error. New form: each barcode with its transferable units and a stepper (`GET /transfers/stock/{product}`), *Without a barcode* row for unassigned units, the warnings inline; detail and approval show barcodes. Existing transfers and ledgers are unchanged.

  Acceptance criteria (smoke 208; browser 208 desktop light / phone dark): the last unit transfers and the source is left at zero; then *Nothing to transfer*; 0 and −2 refused; A1 1 · A2 2 · A3 4 shown as such; 7 under A1 refused with *Only 1 unit…*; A1's unit accepted once, a second transfer of it gets *No stock is available…*; A2 held by an open transfer leaves 1; cancelling releases it; A2 2 + A3 4 on one transfer; a zero under a barcode refused; detail lists each barcode; dispatch empties each barcode exactly (all to zero); received with one A3 short → destination A1 1 · A2 2 · A3 3; transferring back increases the source's existing barcode balances; per-branch availability (isolation); with approval on, units pending approval are not double-allocated, a sale meanwhile makes approval refuse, rejection moves nothing; two simultaneous transfers of A3's last unit → one accepted; a counted product without barcodes refused, with them transferred fully. Browser: per-barcode availability 1 / 2 / 4; a barcode with none shows the zero message and cannot be chosen; typing 7 under A1 stays 1 with the exact message; 7 chosen and submitted; dispatched to zero; no horizontal scroll; no page errors.

- ✅ **209. Credit Sales listing: date recorded, product on every record, search and date filters** (brief *ENHANCEMENT — Credit Sales Listing & Product-Level Visibility*) — **root cause of the missing product names:** the list named a product only for item credits (`credit_sales.sale_item_id`, roadmap 196). Credits kept for the whole sale had no name: by design a **one-item** credit sale keeps a single record (so new single-item credit sales — e.g. RCP-…144, 145, 158 — showed only the receipt), as do sales recorded before 196, imported credits and tenants with *One item per credit sale* off. **Change:** whole-sale credits name the sale's products from its receipt lines (as sold, *× quantity*; code and barcode when one line, tracked units masked) — derived at read time, so no stored record changes and Edit Sale corrections are reflected; *Date recorded* (the sale's business date, never a repayment's) before *Due date* in the list, phone cards and detail; search adds full customer name, product name and code, and mobile as typed locally (07…; only for a phone-number-like term, so digits in a product name never match); date ranges for date recorded and due date. **Historical reconciliation:** open credits covering several units in one record are counted in a note and listed with all their products; they are **not split automatically** — the brief asks to flag rather than guess when payment allocation cannot be established, and how past repayments on one record divide between its items is not on record. Item credits already reconcile: their balances add up to the sale's outstanding balance (tested). No sales, payments, stock, notifications or loyalty are created or changed. Detail: *Item price* / *Paid at the sale* now keyed on item credits, not on a name being present.

  Acceptance criteria (smoke 209; browser 209 desktop light / phone dark): a one-item credit sale with a deposit names its product, code and barcode; date recorded = sale date; split payment with the rest on credit → each unit owing named, balances add up to the sale's balance, cheapest unit paid first; a backdated credit sale shows its own date and a repayment does not change it; per-item credit off → one record names every product with quantities (*× 2*), `units` 3, counted in `several_items`, balance unchanged; search by full customer name, mobile as typed, receipt, product name (item and whole-sale records), product code; digits in a product name do not match a mobile; a product search on a multi-item sale lists only that product's records; date recorded and due date filters; open tab keeps its statuses; detail carries date recorded and product. Browser: *Date recorded* column immediately before *Due date*; a one-item credit sale shows *receipt · product*; a long product name shown in full and wrapping; phone card shows *Recorded … · due …*; the several-items note; a future date-recorded range shows none, Clear restores; no horizontal scroll; no page errors.

- ✅ **206. Barcode-level stock quantity tracking & validation** (brief *Barcode-Level Stock Quantity Tracking & Validation*) — **root cause:** roadmap 173 let a product have several shared barcodes, but quantities per barcode were only written into receipt notes; the till merged every scan of the product into one cart line and the server checked the product's total, so Barcode 002 could sell units that were physically under other barcodes. Now each shared barcode has its **own balance per branch** (`barcode_levels`, never negative, updated in the ledger under the product's stock lock; movements carry their `barcode`; migration 0064). Receiving (counts per barcode), scanned sales (incl. credit and split payment, orders), cancellations, returns, credit item returns, exchanges, approved Edit Sale, transfers (same barcodes at the destination), stock takes per barcode, adjustments / write-offs under a barcode and receipt-line deletion all move the right barcode. A scanned barcode sells only its own units plus **unassigned** units (stock from before this release, or received without a barcode — never redistributed), never another barcode's: *Insufficient stock for this barcode. Other units of this product may be available under different barcodes.* (till and server; + button capped). The cart keeps one line per barcode grouped under the product. Product page → **Stock by barcode** per branch (received, sold, returned, transfers, other, available, unassigned, reserved; each barcode's history); movements show and filter by barcode. Individually tracked items unchanged. Also fixed: long receipt notes widened the product page on phones. Follow-ups before release: a barcode removed from a product, a replaced main barcode or a product switched to individually tracked items releases its units to unassigned (nothing stuck under a code the product no longer has); npm advisories for cross-spawn and react-router fixed (lock file).

  Acceptance criteria (smoke 206; browser 206 desktop light / phone dark): Product A received 1 / 2 / 4 under three barcodes = 7; Barcode 002 sells two, a third refused; the other five stay available; several barcodes in one sale; Barcode 001 never uses 003's units; cancellation and a line return restore the right barcodes; ledger rows per barcode reconcile with balances and the product; one barcode's history; a transfer moves units with their barcodes; another branch's barcode units are never sold; two simultaneous sales of one barcode → one succeeds; unassigned units sell under a barcode with none of its own; a stock take per barcode re-assigns without changing the total; a write-off under a barcode; an approved Edit Sale returns the unit under its barcode. Browser: the third scan refused with the message, the cart grouping, Stock by barcode on the product page.

**SEO & Organic Growth Engine: what it does not do.** No guarantee of rankings; no estimated rankings or traffic; no location pages generated in bulk; no fake locations or claimed listings; nothing posted to social networks for anyone; no product feed to Merchant Center yet; `sku`, `brand`, ratings and reviews are left out of structured data because S'Shop holds no verified values for them. Open decision for the owner: the website's WhatsApp links assume Kenya's country code for a number starting with 0 (`web/src/site/lib.ts`), which is wrong for a business elsewhere.

**SEO & Organic Growth Engine** (briefs *Universal Multi-Tenant & Industry-Independent SEO Engine* and *Enterprise SEO, Local Search Visibility & Automated Content Growth Engine*). One engine for every business: nothing about a business, industry, location or keyword is hardcoded; every setting, article and job belongs to one business. Built in stages:
- ✅ **156. Technical SEO foundation** — purpose: search engines and link previews read the real page without running JavaScript. Assessment: the website is a React app whose first HTML had correct tags but an empty body, unknown pages answered 200, there was no structured data, categories were missing from the sitemap, `robots.txt` applied to the app's host was static, and private app pages could be indexed. Least disruptive solution, no new framework: the server places the page's real content in the first HTML (`routes/site_seo.rs`, from the same published data), and React replaces it when it starts. Scope: content and crawlable links for home, products with pages, categories, product, about, services, contact and testimonials; 404 for unknown products, pages and categories and past the last page; redirects to one address (trailing slash, renamed product, earlier business address); canonical per page, the landing page's own path pointing at the root; `rel=prev/next`; `Product`, `Offer` (only a shown price in a nameable currency; availability only when shown), `BreadcrumbList`, `Organization`, `WebSite`; sitemap with categories, product `lastmod` and no duplicates; the S'Shop host's `robots.txt` and sitemap index of the websites on it; `X-Robots-Tag` on every app page and on any other address reaching the app; per-website *Allow search engines* and language; *Load more* websites honour `?page=N`.

  Acceptance criteria (smoke 156, browser, custom domain): the catalogue and links read without JavaScript; each page its own title, canonical and description; a hidden price in neither page nor structured data; nothing invented (no rating, review, identifier or brand); 404s not indexable; redirects; another business's content never appears; sitemaps and robots correct on both kinds of host; a website on its own domain uses only that address and leaves the S'Shop index; the app stays out of search; the indexing switch empties the sitemap; the app replaces the content with no script or security-policy errors, desktop and phone.
- ✅ **157. SEO settings and Local SEO** — purpose: each business manages its own search presence, in its own words. Scope: Settings → Website → **SEO & Organic Growth**, tabs General SEO, Local SEO, Products & Categories, Search Engines & Indexing (Articles and Health arrive with 158–160), all in the website's draft with Preview and Publish; business category, service area, search phrases and topics in free text (no list of industries, never published as a keywords tag, kept out of what the public receives); length guidance and a search preview; a first-visit wizard with suggestions from the business's own categories (existing websites keep every setting); address, service areas, maps and Business Profile links; `LocalBusiness` only when the business says customers can visit and gives an address; only its own active branches can be listed, on the Contact page with no separate page for each, using the branch's real hours when set; Google Business Profile checklist that claims nothing; product and category suggestions built only from what is on record, applied by the person; category search title and description.

  Acceptance criteria (smoke 157, browser): suggestions only from this business; validation of address, links and topics; `LocalBusiness` with the stated address and no rating; a shown branch on the Contact page and in structured data, another business's branch never; topics and unshown details never reach the public; a category's own title; no address, no `LocalBusiness`; screens on desktop and phone.
- ✅ **158. Articles** — purpose: a business can publish its own useful articles. Scope: SEO & Organic Growth → Articles & Content Automation: Create Article, Drafts, Pending Review, Scheduled, Published, Archived, views per article; a safe text format (headings, paragraphs, lists, bold, links; never raw HTML); search title, description, address, cover image and its description, author, category, products mentioned; `website.seo` writes and sends for review, `website.publish` publishes, schedules and archives; a live article is changed only by someone who may publish; a colleague's newer save is never overwritten; a thin article cannot be published, and a near-copy of another is stopped until the person confirms; publishing on time even between job runs; public `/articles` (paged) and `/articles/{slug}` in the first HTML, `Article` and `BreadcrumbList`, `og:type article`, sitemap; an earlier address forwards; an Articles link appears once there is something to read; related articles; Copy link, native share, WhatsApp, Facebook and LinkedIn on articles and products, which only open each network's own share page: nothing is posted for anyone.

  Acceptance criteria (smoke 158, browser): drafts, pending, scheduled and archived are not public; another business cannot read, change or publish, or attach its products; a script in the text stays text; internal links stay inside the website; writers cannot publish; thin and near-copy articles are stopped; scheduled articles go live on time; a stale editor is refused; old addresses forward; articles need the website service; editor and public pages on desktop and phone.
- ◐ **159. AI-assisted drafts** — purpose: help a business get a useful first draft, in any industry, with cost under control. Off until the platform owner enables it (Settings → Platform → AI content) and adds `ANTHROPIC_API_KEY`, and each business must opt in. Scope: *AI-assisted draft* on demand, with an optional topic; *Scheduled drafts* per business (weekly, every two weeks or monthly, day, time in its time zone, industry, content categories, readers, area, language, tone, length, product links, *Require approval before publishing*, on by default; automatic publishing needs someone who may publish, and a confirmation); the prompt holds only this business's own published details and catalogue and a list of its existing titles, with no costs, stock or customers, and treats them as data; rules against invented facts, reviews, statistics and copied text; links kept only to the business's own pages; drafts too close to an existing article are not saved; marked AI-assisted, and the public page says so; monthly quota per business, a platform budget, per-business limits and off switch, totals and cost per business for the platform owner with no titles, topics or text; a scheduled run is claimed in one statement and keyed so it happens once, retried three times an hour apart when the service is busy, reported to the owner's error alerts when it fails for good; the people who may publish are told.

  Acceptance criteria (smoke 159 with a stand-in service; scheduled job run for real): off by default and nothing sent; only the platform owner controls it; the key is never shown; a draft is not public; the prompt holds this business's catalogue and never another's, costs or stock; only own links survive; usage and cost per business; platform view has totals only; quota and the off switch stop drafts; a declined request saves nothing; a slot runs once across restarts and when replayed; a busy service is retried; platform off makes no call. **Needs the owner:** an API key on Railway, then a first real draft to judge quality: not yet run against the real service.
- ✅ **160. SEO health and search engines** — purpose: show each business what to fix and how to connect the search engines' own tools, without pretending to know what only they know. Scope: *Analytics & SEO Health*: pages for search engines, products, recent articles and the website's own visit count; issues counted from the live website, each with a link to where to fix it (indexing off, domain not the main address, no title or description, products without photos or descriptions, duplicate titles, dead links in articles, missing picture descriptions, a currency search engines cannot be told, a visitable place with no phone); no scores, rankings or traffic estimates. Links to Search Console, PageSpeed Insights and the Rich Results Test for this website. *Search Engines & Indexing*: guided Search Console and Bing set-up with verification codes published as meta tags on the home page, Google Analytics 4 that loads only after a visitor accepts analytics cookies (the website's security policy opens only for websites using it), and Merchant Center guidance that says plainly no feed is sent. Nothing claims to be connected. Core Web Vitals are not measured by S'Shop: PageSpeed Insights does it, on real data.

  Acceptance criteria (smoke 160, browser): health counts this business only; dead links found, good ones not; nothing invented; verification codes cannot carry markup and stay out of the app's data; Analytics refused without the cookie choice; nothing from Google loads before or after declining, and it starts only on accepting; security policy unchanged for other websites; all six tabs on desktop and phone.

**Passkeys across devices** (brief *Troubleshoot & Complete Face ID, Fingerprint and Biometric Login Across iOS, Android & Desktop*):
- ◐ **155. Face ID, fingerprint and Windows Hello: reliable on every device** — purpose: the 132 sign-in, made reliable on
  iPhones (browser and home-screen app), Android and desktop. Causes found in the code: (1) the device's prompt was
  requested only after the server had checked the PIN or issued a challenge, while iPhones show it only straight after a
  tap, and the refusal was reported as *cancelled*; (2) the sign-in button depended on browser storage, which Safari and the
  home-screen app do not share and which can be cleared, so a passkey on the phone was not offered; (3) any set-up error other
  than a cancel, a wrong PIN included, showed nothing at all; (4) limited sessions could remove passkeys. Scope: the server
  part of each ceremony now runs before the tap and the device part directly from it (set-up in two steps, the sign-in
  challenge fetched when the page opens and renewed); sign-in also works with a passkey the device offers itself
  (`discover` challenges; the person comes from the signed answer and must own that passkey on record; webauthn-rs
  `conditional-ui`, migration 0044); new passkeys are requested as discoverable (*preferred*); `GET
  /auth/passkey/support`; wording by device family (iPhone, iPad, Android, Windows, Mac, other) and states that follow the
  server's list (*Ready to set up*, *Enabled on this device*, *Enabled on another device*, *Passkey unavailable*, *Not
  configured*, *Unsupported browser or device*, *Not available*; set-up in progress and failed in the dialog); clear
  messages per device error; removing or switching off needs a full sign-in; removed passkeys also leave the device's
  list where the browser supports it (Signal API). No weakening: origin, RP ID, challenge, user verification and
  counter checks unchanged; Quick PIN and email + PIN unchanged.

  Acceptance criteria (smoke 132/155, browser with Chrome's virtual authenticator, device families emulated): the device is
  asked in the same tap with no network wait, set-up and sign-in, on a slow connection; a wrong PIN says so and never reaches
  the device; cancel changes nothing and retry works; sign-in with nothing remembered in the browser; the same device is not
  set up twice and says so; a passkey removed from S'Shop is refused and explained, email and PIN still work; several
  passkeys, one removed, others keep working; replay, another website, another key, no user verification, a passkey claiming
  another person, an unknown one and one naming nobody are refused; business and platform switches apply; a limited session
  cannot remove or switch off; wording on each device family, unsupported browser. **Needs real devices (owner):** the matrix in
  [module 37](modules/37-face-id-biometric-login.md#real-device-verification); iPhone and Android are not yet verified.

**Catalogue filters** (brief *Filter Products With Missing Images*):
- ✅ **154. Missing product image filter** — purpose: find every catalogue product without a photo. Scope: *Missing
  product image*, the last option of the existing Products filter (*All prices* …), on the whole catalogue with
  Active / Inactive / All, category, search and paging; no stored photo with image data qualifies, a photo failing to
  load in a browser does not; kept in the address while opening and editing a product; *Select all matching* follows it.

  Acceptance criteria (smoke 154): only products without a photo; combined with active and inactive; select all
  matching; paged across the whole catalogue; a product leaves the list once a photo is saved. Browser: last option,
  label shown, kept after opening a product and coming back.

**Repeated scanning** (brief *Repeated Barcode Scanning, Quantity Counters & Flexible Item Tracking*):
- ✅ **153. Repeated scanning, quantity counters and the two barcode tracking models** — purpose: scanning a shared
  barcode again counts another unit everywhere, with a live counter and corrections, while an individual barcode stays
  exactly one physical unit. Scope: one live counter (`ScanCounter`) in the scanner and under the inline field —
  product, barcode, tracking model, quantity, − / field / +, remove, other products and the session total; **Stock →
  Receive**: *Scan delivery* builds a provisional list of several products, kept on the device, received in **one
  transaction** (`POST /stock/receive/batch`; one refused line receives nothing; each line needing approval waits on its
  own), one open product counts its shared barcode too; **Record Sale**: quantity controls on the cart lines, never above
  what is available; **Stock take**: corrections, zero as a real count, labels to check (misplaced, unexpected, unknown)
  and units missing (`POST /stock/count/compare`), never a negative count; individual barcodes: *Already scanned — 1 unit
  captured*, quantity stays 1, remove and scan another; rapid scans handled strictly in order and none dropped (the inline
  field used to drop them); one sound per scan (beep / warning / error — an error used to sound twice), unlocked on
  phones by the first touch; Products → Barcode shows both models side by side (still `track_items`); changing a saved
  product's model is checked both ways (`GET /products/{id}/tracking-check`, enforced on save and on approval) against
  waiting stock requests, open transfers, reservations and units carrying their own barcode; barcodes being switched off
  no longer changes a product's model.

  Acceptance criteria (smoke 153 + browser): a shared barcode scanned 8 times is 8, corrected to 7; two shared barcodes
  keep separate counts and a session total; an individual barcode scanned repeatedly stays one unit with the warning
  sound; clearing a delivery leaves stock unchanged; approval posts the exact quantity and rejection adds nothing;
  individual barcodes are registered only when posted; the till cannot oversell; rapid input neither loses nor doubles a
  scan; one sound per scan; existing tracked products unchanged; another business's products and units unreachable.
  Not testable here: the camera on a real phone, and how loud the beep is on real devices (owner check).

**Review of 148–151** (code review after 151, no new brief):
- ✅ **152. Approvals, bulk actions and key rotation hardened** — purpose: close the faults a code review of 148–151
  found, without changing what users can do. Scope: the self-approval policy is read from its one setting and fails
  closed on a bad value (never on unrelated settings); switching it changes only that setting; bulk results never show
  raw database errors (logged and alerted instead) and one failing lookup never stops a bulk; *no action needed*
  notices name the real next level, use the business's time zone and never go to the requester; a decision carries the
  step the approver saw, so a workflow edit meanwhile answers *Request changed* instead of *Already handled* or a
  decision on a step they did not see; the approver search checks only plausible people (full access, the step's roles
  and people, branch manager, *Approve requests* holders) — same answers, far fewer queries while rows are locked;
  bulk next-level notices once per person; `DATA_ENCRYPTION_KEY_NEXT` for two-phase key rotation so the instance still
  serving during a deploy can read what the new one writes.

  Acceptance criteria: unit tests (policy SQL, two-phase rotation); smoke 148/150/151 sections pass unchanged; a
  decision sent with a stale step is refused *Request changed*; a bulk item that fails shows the generic message;
  the requester gets no *no action needed* notice; the runbook describes phases A–C.

**Price filters & bulk operations** (brief *Zero/Missing Price Filters, Bulk Product Deactivation & Bulk Workflow Approvals*):
- ✅ **151. Zero / missing price filters, bulk product deactivation, bulk approvals** — purpose: find unpriced and
  free products quickly, deactivate many at once, and decide many approval requests with one comment. Scope: price
  filters (zero, zero or missing, above zero, besides set / missing — 0 and empty stay different); row selection in
  the product list (kept across pages and filters; *Select all N matching* up to 500); bulk deactivation through the
  single-product path (approval respected — products stay active; one waiting request per product; shared bulk
  reference; reason kept; per-product outcomes; safe retries); bulk approve / reject in Approvals → Waiting (every
  request decided on its own — level, approvers, maker-checker, self-approval policy, first decision wins, row lock;
  one comment saved on each decision; levels never skipped; per-request outcomes); one notification per person;
  audit entries for the bulk operation and every item. Reusable selection in the shared list component.

  Acceptance criteria (smoke 151): zero is not missing; zero-or-missing, above-zero and set filters; select all
  matching returns every match; bulk deactivation without approval deactivates and a retry reports *already
  inactive*; with approval products stay active, one request each with one bulk reference and the reason, an already
  waiting product is reported, submitting again creates no duplicates, approvers are told once; bulk approve decides
  what is still open and reports the one already handled; the shared comment and bulk reference are on the request's
  own decision; products deactivated once; at two levels bulk approval only moves requests to level 2, a level-1
  approver cannot decide level 2, the administrator completes it; bulk reject keeps products active with the comment on
  each; a salesperson's bulk decides nothing; empty, invalid and unauthorised bulk requests are refused.

**Several approvers per level & Tenant Administrator self-approval** (brief 2026-10-27):
- ✅ **150. Any one of several approvers decides a level; Tenant Administrators may approve their own requests** —
  purpose: a level can name several roles / people (Administrator, Manager, Supervisor, a person…); the first decision
  finalises it and the others are told; a business's Tenant Administrator may explicitly approve their own request
  (policy on by default, can be switched off), so a business with one administrator is never stuck. Scope:
  approvers list per level (stored in the level, older levels unchanged — no migration); first-decision-wins enforced
  on the server (the level the person saw; refused as *Already handled* with who and when; never applied to the next
  level; row lock); the other approvers notified (who, when, what happens next — intermediate level vs completed vs
  rejected); self-approval only for the verified system Tenant Administrator role, only by an explicit Approve,
  recorded on the decision and in the audit trail, never for refunds, cancellations, credit write-offs / recalls,
  expenses or counter discounts; policy changed only by a Tenant Administrator (full sign-in, audited); approvers
  must belong to the business (another business's role or person refused); audit of each decision with requester,
  approver and role, level, other approvers, self-approval, session and request branch, outcome. Existing waiting
  requests keep their chain and history and follow a workflow change through the audited reconciliation (roadmap 49);
  under the policy their Tenant Administrator requester may now approve them explicitly.

  Acceptance criteria (smoke 150, 23 checks; unit tests): two approvers in one level saved; both may act; the first
  approval deactivates once, a second approval or a late rejection is *Already handled* naming who decided; the other
  approver is notified; a stale level-1 click never decides level 2; the Tenant Administrator approves their own
  request (recorded *self-approved*), cannot when the policy is off, and never for an expense; an ordinary maker never
  approves their own request even when their role is an approver; another business's role and duplicate approvers
  are refused; a workflow manager who is not a Tenant Administrator cannot change the policy; full access cannot be
  given to another role; the audit entry carries the decision context.

**Credential rotation after Railway's security incident** (Railway report 2026-10-22, updated 2026-10-26):
- ✅ **149. Rotating every stored credential safely** (support live 2026-10-27; the rotation itself is the owner's — Status board) — purpose: Railway recommends that every customer rotate the
  sensitive variables stored before 21 October (attackers decrypted a subset of customers' environment variables).
  `DATA_ENCRYPTION_KEY` protects the businesses' M-Pesa credentials in S'Shop's database, and changing it used to make
  them unreadable. Scope: `DATA_ENCRYPTION_KEY_PREVIOUS` — at start-up every stored credential that only the previous
  key reads is re-encrypted with the new key (row by row, counts logged, never values); unreadable values alert the
  owner; empty fields are skipped. Runbook for every variable, in order, with checks:
  [deployment-railway.md → Rotating credentials](deployment-railway.md#rotating-credentials).
  Acceptance criteria: unit test (only previous-key values are re-encrypted, current-key values untouched, neither key
  → reported); end to end on a scratch database: a credential stored under key A is *unreadable* with key B alone,
  *rotated* with B + previous A, *readable* with B alone afterwards, and no key or secret appears in the logs.

**Error alerting** (owner question 2026-10-21; owner chose in-app + email):
- ✅ **147. Error alerting for the platform owner** — live 2026-10-27 ([module 40](modules/40-error-alerting.md)); the owner's *Send test alert* confirms email delivery from production. — purpose: failures that need action reach the owner instead of
  sitting in the logs (evidence: on 2026-10-16 Railway refused a website domain — *custom domain limit for the plan*
  — and only the person on screen saw an error). Scope: server faults (database / internal errors, crashes inside a
  request), integrations refusing (Railway, Paystack, Daraja… — the 502 *upstream* errors), failed background jobs,
  the service restarting without a new deploy, the database not answering. Not alerted: normal business answers
  (4xx: wrong PIN, validation, permissions) and a website shown as *temporarily unavailable* (a deliberate 503).
  Grouped by fingerprint (same error, same place): the first occurrence alerts, repeats only count, a repeat alerts
  again after 6 h or after it was marked resolved. Delivery: in-app notification to the platform admins and an email
  to `PLATFORM_ADMIN_EMAILS` (email log). Settings → Platform → *Errors & alerts*: open / resolved list with count,
  first / last seen, where; *Resolve*; *Send test alert*. Messages are shortened and long tokens removed; request
  bodies and headers are never stored.

  Acceptance criteria: *Send test alert* creates an event, a bell notification for the platform admin and an email
  log row (sent through Resend); a 4xx answer creates no event; the same error twice is one event with count 2 and
  one notification; a resolved event that happens again reopens and alerts; a panic inside a request answers 500
  (not a dropped connection) and creates an event; a business administrator gets 403 on the errors API; a restart
  with the same deployment id creates *Service restarted*.

**Approval eligibility** (brief *Fix Inconsistent Workflow Approvals & Administrator Authorization*, 2026-10-21):
- ✅ **148. Approvals explain who can decide; requests nobody can approve are caught** (live 2026-10-27) — reported: Pablo Niche, *Deactivate
  product: AMOUAGE SUNSHINE EDP 100ML* waiting with only *View*, Product deactivation → Administrator.
  **Root cause** (from the code and the screen; reading production data was not permitted from this machine): the card
  showed no *Next approver*, which appears whenever at least one person may decide the step — so **nobody** could:
  the step is *Administrator* (full access), the request was made by its only full-access person (*Pablo*), and makers
  never approve their own requests. The earlier deactivation was approved because someone else had requested it.
  The screen hid the buttons without saying why, and nothing told anyone the request could never move.
  Consistency hardening (no behaviour change today): the engine judged approvers by their role's permissions while
  every other check uses **effective** permissions (role + personal exceptions); personal exceptions cannot include
  approval rights today, so both gave the same answer — the engine now uses the same source, so a future exception
  cannot make the Approvals screen and the decision disagree.
  Scope: one eligibility function with reasons (requester, earlier level, assigned to another approver, no
  permission, not of this business) used by the list, the details and approve / reject; *Assigned to* and the
  reason on every card; **View** details (type, requester, date, level, assigned to, status, history); requests nobody
  can approve flagged with why and the controlled ways forward (change the step's approver — waiting requests follow,
  audited — or withdraw), and the requester and workflow managers notified at once; Workflow engine warns while only
  one person has full access; one waiting deactivation request per product. Maker-checker unchanged: requesters never
  approve their own requests, nobody decides two levels, nothing is approved or reassigned automatically.

  Acceptance criteria (smoke 148): the sole administrator's own request shows *own request* and *nobody can approve*,
  approving it is refused with the reason, and they are notified; a second request for the same product is refused;
  after assigning the step to a role the waiting request is decidable by its members; a salesperson is refused with
  the reason; approval deactivates the product once and a second approval is refused; rejection leaves it active; a
  level-1 approver sees why they cannot decide level 2 and another person can; approval rights cannot be given as a
  personal exception.

Towards the end (owner decision 2026-10-06 — deferred, not dropped):
- ⏳ **28. Database backups** — Railway scheduled backups (daily, keep 7+) and a tested restore.
- ◐ **29. Email sender & public URL** — `PUBLIC_URL=https://s-shop.store` ✅ (2026-10-07). Pending: verify `s-shop.store` as
  a sending domain in Resend (DNS records) and set `MAIL_FROM` (e.g. `S'Shop <noreply@s-shop.store>`). **Now needed for
  58–61**: until then Resend's test sender only reaches the Resend account owner, so applicants and new administrators
  receive nothing (the email log shows Resend's refusal). Optionally `RESEND_WEBHOOK_SECRET` for delivered / bounced.
- ◐ **30. Custom domain** — replaced by **s-shop.store** ✅ (2026-10-07: live with HTTPS, Paystack webhook
  `https://s-shop.store/api/webhooks/paystack`). Pending: `www.s-shop.store` (add it on Railway + CNAME, or redirect at the
  registrar).
- ⏳ **31. Region** — move app + database together to an EU region (with a backup/restore window).
