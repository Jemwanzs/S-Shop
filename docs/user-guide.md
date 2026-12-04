# S'Shop — Smart Retail & Business Management — Product Features & Capabilities Manual

*Version 2.0 · November 2026. Generated from [manual/manual.json](manual/manual.json) by `scripts/manual/build.mjs` — edit the JSON, not this file. The same content is the PDF at https://s-shop.store/SShop_Product_User_Manual.pdf.*

S'Shop runs a retail business end to end, from the till and stock room to the customer's phone and the business's own website. It works on phones, tablets and computers, across branches, online and offline. Each module below describes features available today.

## Contents

**Part 1 — Features by module:** [1. Dashboard & Analytics](#module-1) · [2. Sales & Point of Sale](#module-2) · [3. Digital Receipts](#module-3) · [4. Credit Sales](#module-4) · [5. Orders & Customer Ordering Link](#module-5) · [6. Products & Catalogue](#module-6) · [7. Stock & Inventory](#module-7) · [8. Stock Transfers](#module-8) · [9. Customers](#module-9) · [10. Loyalty & Rewards](#module-10) · [11. Expenses](#module-11) · [12. Reports](#module-12) · [13. Branches & Workspace](#module-13) · [14. Users, Roles & Approvals](#module-14) · [15. Security & Sign-In](#module-15) · [16. Audit Trail, Notifications & Search](#module-16) · [17. Settings & Preferences](#module-17) · [18. Business Website](#module-18) · [19. Holiday & Promotional Campaigns](#module-19) · [20. Business Onboarding & Data Migration](#module-20) · [21. Billing & Subscription](#module-21) · [22. Platform Administration](#module-22)

**Part 2 — Step-by-step guides:** [Everyone](#guide-everyone) · [Cashier / Salesperson](#guide-cashier-salesperson) · [Branch manager / Supervisor](#guide-branch-manager-supervisor) · [Business administrator](#guide-business-administrator) · [Platform owner](#guide-platform-owner)

## Part 1 — Features by module

<a id="module-1"></a>

### 1. Dashboard & Analytics

A clear, visual view of how the business is performing for any period, branch, product or team member.

- Sales, transactions, average sale, units sold and orders, each compared with the previous period
- Gross profit, expenses, net performance and stock value for people allowed to see financial figures
- Filters for period, branch, category, product and staff member
- Best-selling products and top staff ranked with Gold, Silver and Bronze medals
- Personal dashboard and leaderboards so every salesperson can follow their own results
- A quick-action home for roles that do not need analytics

<a id="module-2"></a>

### 2. Sales & Point of Sale

A fast till for the counter: find or scan products, build the cart and take payment in a few taps.

- Search by name, nickname, code or barcode, or scan with the phone camera or a handheld scanner
- Product display your way: compact cards, image cards or a list; top sellers first with Gold, Silver and Bronze stars; products with photos first; stock counts shown or hidden
- Selling price and discounts within each product's limits; an optional customer on every sale, with loyalty points shown before completing
- Cash with change, credit and custom methods; split one sale across several methods, leaving any remainder on credit
- M-Pesa into the business's own Till or Paybill: STK Push to the customer's phone completes the sale once paid, or a manual confirmation code
- Sale Date: today by default; authorised staff can record an earlier date for the whole sale or for one product, never a future date
- Offline selling: walk-in cash sales are saved on the device and synced when the connection returns
- Sales history with ownership, returns, exchanges and cancellations under approval rules
- Barcode-controlled items are cleared only by scanning their sticker; typing barcodes at the till is off by default
- Find the customer by name or mobile number from the first letter or digit, or add a new customer without leaving the sale
- Out-of-stock products can be hidden from the till per role (View out-of-stock products when recording sales)
- Edit Sale: correct a recorded sale (date, customer, owner, branch, products, prices, payments) — reviewed and approved before anything changes; a corrected receipt is added beside the original

<a id="module-3"></a>

### 3. Digital Receipts

One consistent receipt for every channel, issued once and kept unchanged.

- Receipts on screen, as PDF, printed, as an image, by email, on WhatsApp or as a secure link
- Business logo (transparent logos stay transparent in every format), branch, items, each payment, balance and loyalty points
- Returns, exchanges and cancellations produce a linked adjustment receipt; the original is always kept
- Sales recorded with an earlier date show the sale date and when they were recorded
- Receipts available from the sales history at any time
- Clearly business receipts, never labelled as tax invoices

<a id="module-4"></a>

### 4. Credit Sales

Sell on credit with clear balances, due dates and repayment history for every customer.

- Credit sales require an identified customer and a due date
- Optional deposit at the counter in cash, M-Pesa or another method
- Repayments recorded against each credit, with a full payment history
- Credit statement per customer: opening balance, every charge, payment, return and write-off with a running balance, closing balance and what is still to pay, as an A4 PDF
- Statuses for open, partially paid, paid, overdue and written-off credit
- Overdue reminders to the team, plus credit aging and credit sales reports
- Write-offs controlled through approval workflows
- Each credit sale shows the product sold — photo, name and code as sold, quantity, price, discount and the amount on credit — even after the product is renamed or repriced
- One item per credit sale (switchable): a cart of several items on credit becomes separate credit sales, each settled on its own
- The credit list shows each record's receipt and product, the date it was recorded and the due date; search by customer, mobile, receipt, product name or code, and filter by date recorded or due date
- Settle a credit with a returned item the customer had paid for, or swap an item sold on credit for another product — previewed, approved where required, and linked in the history
- Several items left partly on credit stay one sale and one receipt: the money received pays the cheapest items first and each item still owing gets its own credit, repaid or recalled on its own

<a id="module-5"></a>

### 5. Orders & Customer Ordering Link

Customers order from their phones without an account; the team handles every order from one list.

- A branded, image-rich ordering link for each business, with no customer sign-up
- Optional WhatsApp code to verify customers before they see their details
- Customers see past orders, loyalty points and live order tracking
- Products with hidden prices can be ordered; the prices appear on the order confirmation and tracking
- Order statuses from new to delivered or completed, with live alerts for new orders
- Stock reserved for confirmed orders and deducted only when the order is completed
- Notifications go only to the people responsible for the order's branch

<a id="module-6"></a>

### 6. Products & Catalogue

One master catalogue shared by all branches, with photos, pricing rules and your own fields.

- Automatic or custom product codes, categories and suppliers with quick-add
- Marked price, maximum discount and optional cost price for profit reporting
- The selling price can be left blank (Price on Request) and set later; a product is never sold or ordered at an invented price
- A shared barcode per product, or individual tracking of each item
- Several photos per product and your own fields such as size, colour or brand
- Control over which branches stock a product and whether it appears online
- Low-stock alert levels and loyalty rules per product
- Item barcodes stay concealed (****047) on screens, reports and exports; printing, reprinting, replacing and revealing them are permission-controlled and recorded
- Filters — set, missing, zero, zero-or-missing and above zero prices (a price of 0 and no price stay different), and Missing product image; select products and deactivate them together, with approval when required
- Inactive products stay out of the way: they never appear when receiving stock, counting, transferring, selling, ordering or searching — only under Products → Inactive or All; scanning one says it must be reactivated first, and its history stays
- Stock per barcode: a product with several barcodes keeps each barcode's own quantity at every branch — received, sold, returned and transferred under that barcode, shown on the product page
- Long product names shown in full, wrapping as the screen needs — or limited to one, two or three lines with the full name on hover or tap (Settings → Products → Product Name Appearance)
- Your filters, search, page and scroll position are kept while you open and edit products — fix missing prices one after another without choosing the filters again
- One product in every branch with its own price per branch where needed: a default price, a branch's own price, and a branch filter to see the catalogue of one branch or of all your branches
- Manage branch prices: each branch's prices in one table — set, reset to 0 or restore the default for one product, a category or the whole branch

<a id="module-7"></a>

### 7. Stock & Inventory

Accurate stock built from a complete ledger of movements, never a number someone can overwrite.

- Every change recorded as a movement: received, sold, returned, transferred, damaged, adjusted or counted
- Physical, reserved and available-to-sell quantities for each branch
- Stock position for any period, from opening to closing stock
- Receiving stock, stock counts and adjustments with reasons
- Low-stock and out-of-stock alerts to the right people
- Stock valuation for people allowed to see financial figures
- Seven-digit barcodes generated for each individually tracked item, printed on stickers (business name, barcode, number, product) and confirmed attached before stock is received
- Stock balances in Excel: download a sheet prefilled with every product and branch, count and correct it, upload it, review each difference and apply — quantities are the counted balances, never additions
- A branch filter: your branch by default, another of your branches, or all of them added up — viewing only, receiving and transfers stay at your working branch
- Camera scanning reads gold, bronze, silver, coloured and light-on-dark barcodes too; Scan from photo for shiny or curved labels; tips when a barcode will not read
- Receive a product at any branch with its existing barcode; a new barcode for a known product is added when the stock is received (or approved)

<a id="module-8"></a>

### 8. Stock Transfers

Move stock between branches with a controlled, traceable workflow.

- Workflow: draft, approval, dispatch, in transit and received
- Availability checked when the transfer is created, approved and dispatched; the last unit can be sent (the branch is left at zero), never more
- Per barcode: each barcode shows the units it holds and they are sent and received under that same barcode; units already on transfers awaiting dispatch are not promised twice
- The receiving branch confirms what arrived, including short or damaged items
- Individually tracked items followed unit by unit
- Notifications to receivers and to the person who created the transfer
- Both branches' selling prices shown on each transfer: keep the destination's price (the default), use the source's or set a new one — confirmed, authorised by someone who sets prices there and applied only when the stock arrives

<a id="module-9"></a>

### 9. Customers

A customer book that grows with every sale, with spending, loyalty and credit in one place.

- Customers identified by mobile number, with first name and optional nickname
- Search by name, nickname or any part of the mobile number
- Total spend, purchase count, last purchase, loyalty tier and amount owed
- Your own customer fields: text, number, date, dropdown, yes/no or email
- Purchase history for each customer
- Loyalty and credit figures shown only to people allowed to see them

<a id="module-10"></a>

### 10. Loyalty & Rewards

Reward repeat customers with points, referrals and tiers, all kept in a complete ledger.

- Points earned on the amount actually paid (net of discounts by default), with product-specific rules
- Points redeemed at the till within the business's minimum, redemption window and maximum share of the sale (never more than 50%), with optional supervisor approval
- Referral rewards for customers who bring new customers
- Gold, Silver and Bronze tiers and awards for top customers
- Point balances shown on receipts and on the ordering link
- Manual adjustments controlled and recorded in the audit trail

<a id="module-11"></a>

### 11. Expenses

Record and control spending for each branch, with receipts attached.

- Category, amount, date, payee, payment method and description
- Receipt photos or PDFs attached from the phone camera or files
- Approval workflows for expenses above chosen amounts or in chosen categories
- Totals and a breakdown by category for any period
- Expenses included in net performance and profitability reports

<a id="module-12"></a>

### 12. Reports

Twenty-four standard reports covering sales, payments, stock, customers, loyalty, credit, finance and staff.

- Sales by product, branch and user; order, stock, customer, loyalty and credit reports
- Payments collected by method, including split payments; sales recorded with an earlier date counted on their sale date, with the recorded time alongside
- Stock position, movement, valuation, transfers, adjustments and barcode inventory
- Expenses, profitability and user performance
- Consistent filters for period, branch, category, product and user
- Export to branded A4 PDF or formatted Excel
- Reports shown only to people allowed to see them

<a id="module-13"></a>

### 13. Branches & Workspace

Run several branches as one business, each with its own stock, sales and hours.

- Stock, sales, orders, expenses and credit kept per branch; products and customers shared
- A branch manager for each branch, used in approval workflows
- Business or branch-specific trading hours, with sales outside hours allowed or blocked
- Optional location rules so staff work only from the branch area
- A clear Current Branch switcher for people who work at several branches
- Your business has its own workspace address — s-shop.store/your-business — shown with Copy link in Settings → Business profile; bookmark it or share it with staff (they still sign in, and see only what their role allows)

<a id="module-14"></a>

### 14. Users, Roles & Approvals

Give every person exactly the access they need, with maker-checker approval for sensitive actions.

- Roles with detailed permissions, plus exceptions for individual users
- Access to all branches or selected branches, and to own or all records
- Approval workflows with one to five levels, by administrator, role, user or branch manager
- Requesters never approve their own requests, and nobody approves two levels
- Approval conditions by amount, branch, requester role or expense category
- Sale ownership changes handled through approvals
- New users are invited by email and set their own PIN; an invitation link works once and expires after 10 minutes
- Several approvers per level — the first decision counts and the others are told; Tenant Administrators may approve their own requests (switchable), never refunds, expenses or write-offs
- Transfer approvals list every product, quantity, both branches' prices and the proposed price change, not only the transfer number
- The Tenant Administrator role can be edited too: switch off optional permissions; the essential administration permissions stay locked on
- My requests: follow the requests you raised — pending, approved, rejected or cancelled — with who decides and their comments (View own approval requests)

<a id="module-15"></a>

### 15. Security & Sign-In

Secure sign-in and session controls that protect the business on shared and personal devices.

- Email and PIN sign-in, with temporary lockout after repeated wrong attempts
- Optional Quick Login PIN on trusted devices; sensitive actions still need the full sign-in
- Optional Face ID & biometric login (passkeys) on your own phone or computer; the device checks your face or fingerprint and S'Shop never receives biometric data
- The branch is chosen at every sign-in (only branch, default branch or the picker); on a shared phone nobody sees the previous person's cart
- Automatic logout after inactivity, with a warning first and stricter timeouts for sensitive roles
- Self-service PIN reset by email; new users set their own PIN from their invitation
- Sign out everywhere and trusted-device management
- Control over whether S'Shop support may enter the business, always time-limited and recorded
- S'Shop tells you when a new version is ready and refreshes without losing unsaved work
- A device with Face ID, fingerprint or Windows Hello sign-in set up opens straight on Continue with Face ID / Passkey; Sign in with Email Instead is one tap away
- My profile from your avatar: your name and profile photo (crop, replace or remove), with your PIN, Face ID and preferences one tap away

<a id="module-16"></a>

### 16. Audit Trail, Notifications & Search

Know who did what and when, receive the alerts that matter, and find anything quickly.

- Every critical action recorded with user, branch, time, device and before/after values
- Audit filters by period and module, with a side-by-side comparison of changes
- Notifications for low stock, new orders, approvals, transfers and overdue credit
- Personal notification preferences
- Universal search across products, customers, receipts and orders (Ctrl / ⌘ K)
- Notifications follow your role and branches: only what you may see, filtered by All / Unread / Read, category and branch

<a id="module-17"></a>

### 17. Settings & Preferences

Configure the business your way, with every change recorded.

- Business profile, logo, contact details, currency and time zone
- Branding & white labelling: your logo on sign-in, the app, dashboards, POS, receipts, customer pages and emails, each switchable; “Powered by S'Shop” stays
- Product, customer, sales, loyalty and payment settings
- Workflow engine and workspace hours
- Closing the books: lock finished periods so their sales, stock and expenses can no longer change
- Personal preferences: display currency, language, theme and font
- The page each person lands on after signing in; dialogs never close by accident and ask before discarding changes
- English, Kiswahili, French and Arabic, with right-to-left support
- Every settings change saved with before and after values
- Barcode hardware: label sizes, label printers (system printing, ZPL, TSPL), a test label and a scanner test
- On phones the bottom bar gives Home, Sales, Stock and Products in one tap; Orders and everything else are under More

<a id="module-18"></a>

### 18. Business Website

An optional website for the business, powered directly by its S'Shop products, stock and orders.

- Brand colours, pages, menus and a premium product storefront without writing code
- Products, prices, photos and stock come from S'Shop, so there is nothing to sync
- Show or hide prices for the whole site or per product; customers can still order hidden-price products and see the prices once the order is submitted
- Website orders arrive in the Orders list with alerts
- Draft, preview and publish, with a media library and image-quality checks
- Custom domains with guided DNS checks and secure HTTPS
- Visitor and order analytics
- Show in-stock products only, limit the cart to available stock and show the quantity available — three settings shared with the ordering link
- Request Publication: people who may not publish send their website changes for approval, with an automatic summary; the Tenant Administrator reviews, previews and approves & publishes, returns or rejects
- Product photos from the website editor: add, replace, reorder, remove and choose the primary photo of a product — shared with the catalogue, the till and the ordering link; applied at once by publishers, otherwise after approval
- Product photos are framed uniformly: every photo shown whole and centred on a clean frame

<a id="module-19"></a>

### 19. Holiday & Promotional Campaigns

Seasonal greetings, promotional banners and featured products on the business website.

- Fifteen occasions with ready-written greetings and designed templates
- Featured products from real best sellers or a manual selection
- Hero, compact, top strip or floating card on chosen pages
- Scheduling in the business's time zone, with draft, live and expired states
- Preview on mobile, tablet and desktop before publishing
- Campaign insights: views, clicks, orders and sales

<a id="module-20"></a>

### 20. Business Onboarding & Data Migration

Bring an existing business into S'Shop from Excel, check every figure, then trade in S'Shop.

- Excel templates for products, customers, opening stock, expenses, sales history, credit balances, loyalty points, orders and transfers
- Selling Price is optional in the product import: blank stays not set, never 0
- Column mapping, a colour-coded preview and an error report of only the rows to fix
- Imports run in the background with live progress and a clear result
- A migration cutover date that keeps history and S'Shop's own records apart
- History imported with its original dates and receipt numbers, never moving stock, awarding points or sending messages
- Outstanding orders hold stock and in-transit transfers are received in S'Shop
- Optional approval by a second administrator; every import posts completely or not at all
- Migration reconciliation report (also in Excel); onboarding completes only when every figure matches

<a id="module-21"></a>

### 21. Billing & Subscription

Each business sees its own plan, invoices and payments in one place.

- Plan, amount, billing frequency, status and next due date
- Invoices with online payment, quotations to accept, and receipts
- A4 PDF invoices, quotations and receipts
- Billing history and outstanding amounts
- Modules available according to the business's package

<a id="module-22"></a>

### 22. Platform Administration *(platform owner only)*

For the S'Shop platform owner only: manage tenants and businesses centrally and securely.

- Tenant and business directory with status, activity and billing
- Review access requests and onboard new businesses with welcome emails
- Activate, suspend or reactivate tenants, with reasons recorded
- Billing models, tenant-specific pricing, trials and the platform billing dashboard
- Platform-wide limits for sign-in, sessions, websites and campaigns
- Support access to a business only through audited, time-limited sessions
- Error alerts: server faults, failing outside services, failed background jobs and restarts reach the owner in the app and by email, grouped, with a test alert
- Support access with clear limits and a confidential Security audit of every support session and everything attempted in it

## Part 2 — Step-by-step guides

Step-by-step instructions for the everyday work of each role. What you see depends on your role and branches: if a button or menu named here is missing, your administrator has not given you that permission. Sensitive actions may wait for approval before they take effect (Approvals).

<a id="guide-everyone"></a>

### Guide: Everyone

Signing in, choosing your branch and keeping your account secure.

#### Sign in

1. Open your business's workspace address (for example s-shop.store/your-business) or s-shop.store.
2. Enter your Email and PIN, then tap Sign in.
3. If you work at several branches, choose the branch under "Where are you working today?".
4. You land on your chosen first page. Bookmark the address — it always leads to your business.

#### Set up a Quick PIN on your own device

1. Open your name / avatar menu and choose Preferences.
2. Under Quick Login PIN & Face ID, tap Create Quick PIN.
3. Enter your current full PIN, choose a Quick PIN, repeat it and give the device a name (e.g. My phone), then Save.
4. Next time on this device, sign in with the keypad. Use password instead returns to the full sign-in.
5. Choose 4–6 digits that are not easy to guess (not 1111 or 1234) and not your full PIN; the device name is optional. If something is wrong, the screen tells you what — tap the eye to check what you typed.

> Only on a device you alone use. Your administrator decides whether Quick PIN is available.

#### Turn on Face ID or fingerprint sign-in

1. Open Preferences. The card is named for your device: Face ID / Touch ID & Passkey Login on an iPhone or iPad, Biometric & Passkey Login on Android, Windows Hello & Passkey Login on Windows, Device Authentication & Passkeys elsewhere.
2. Turn the switch on (or tap Set up this device), enter your current PIN and tap Continue.
3. Tap the button that appears, such as Use Face ID / Touch ID, and confirm when your device asks. Your device shows its own prompt.
4. Check that it now says Enabled. Next time, tap Sign in with Passkey on the sign-in page.

#### Sign in with Face ID on a returning device

1. On a device where you set up Face ID, fingerprint or Windows Hello sign-in, the sign-in page opens on Continue with Face ID / Passkey: tap it and let your device check it's you.
2. To use your email and PIN instead (or to let someone else sign in), tap Sign in with Email Instead. Back to Face ID / Passkey returns.
3. If the check fails or is cancelled, tap Try again or Sign in with Email Instead. If the passkey was removed, the page shows the email sign-in.

#### Face ID or fingerprint: iPhone, Android and lost devices

1. iPhone: works in Safari and in S'Shop added to the Home Screen. A passkey set up in one is on the phone for both: tap the sign-in button and choose it.
2. Android: use Chrome or the installed app. Your phone chooses fingerprint, face or screen lock.
3. If the check is cancelled or does not work, the sign-in page says Authentication unsuccessful: tap Try again, or Use another sign-in method (your email and PIN always work).
4. Lost or replaced a device: sign in with your email and PIN on another device, open Preferences and remove it. Your other devices keep working.

#### Your profile, name and photo

1. Tap your avatar (top right, or your name at the bottom of the side menu) and choose Edit profile.
2. Change your full name if needed. Tap Upload photo (or Replace photo), choose a picture, drag it and use the zoom to fit your face in the circle, then Use photo.
3. Tap Save changes. Your photo and name appear everywhere at once. Remove photo brings your initials back.
4. Your email, role and branches are set by your administrator. Change PIN, Face ID & passkeys and User preferences are in the same menu.

#### Change your PIN, forgotten PIN, sign out

1. Open your name / avatar menu.
2. Change PIN: enter your current PIN, the new PIN twice, then Save PIN.
3. Forgot your PIN? On the sign-in page tap Forgot PIN / Password? and follow the email link, or ask your administrator to Reset PIN (Settings → Users).
4. Sign out ends the session on this device. Sessions also end by themselves after a period without activity.

#### Follow your requests and notifications

1. Approvals → My requests: see each request you raised, its status, who decides it and their comments. Filter by Pending, Approved, Rejected or Cancelled.
2. The bell shows only notifications for your role and branches. Use All, Unread or Read and the categories to filter; tick one to mark it read.

<a id="guide-cashier-salesperson"></a>

### Guide: Cashier / Salesperson

Recording sales, payments, receipts, returns, credit and customer orders.

#### Record a sale

1. Open New Sale (phone: the Sales tab or the floating Record sale button).
2. Find a product by name, nickname, code or barcode, or tap Scan to use the camera or a handheld scanner. Scanning a shared barcode again adds another unit (with the camera, the same barcode counts again after 3 seconds; another barcode counts at once) and the counter shows how many; use − or + to correct it. An individually tracked item is one unit: scanned again it says Already scanned.
3. Tap the product, set the Quantity (and the Selling price if you give a discount), then Add to cart. After scanning, the green + adds one, − removes one, and tapping the quantity lets you set it or add to it.
4. Optional: under Customer, type part of the customer's name or mobile number and tap them in the list (they earn loyalty points; their number fills the M-Pesa field). No match? Tap + Add new customer, complete the form and they are added to the sale.
5. Choose the payment: Cash, M-Pesa, Credit Sale or Split payment.
6. Cash: enter Cash received to see the change. Tap Complete sale.

> A discount above the product's maximum needs a supervisor's email and PIN at the counter.

#### Take an M-Pesa payment

1. Choose M-Pesa as the payment.
2. STK Push: enter the customer's M-Pesa number and tap Send STK Push. The customer enters their M-Pesa PIN on their phone; the sale completes by itself when Safaricom confirms.
3. If the prompt fails or times out, tap Retry, or use Manual M-PESA: enter the M-Pesa confirmation code from the customer's message and tap Complete sale.

#### Send or print the receipt

1. After Sale complete, choose how to send the receipt: WhatsApp, Email, Print, or copy the secure Link.
2. WhatsApp opens a short dialog with the customer's own number and the message with the receipt link — check it (type the number if the sale has no customer), then tap Open WhatsApp on a phone, or WhatsApp Web / Desktop app on a computer, and press Send in WhatsApp.
3. Tap New sale to start the next customer.

#### Sell on credit

1. Add the items and the customer (credit needs a customer).
2. Choose Credit Sale, set the Due date and, if the customer pays part now, the deposit (Deposit now).
3. Tap Complete sale. The balance appears under Credit Sales.

#### Find a credit sale

1. Open Credit Sales. Each record shows the customer, the receipt number and the product, the Date recorded (when the credit sale was made) and the Due date.
2. Search by the customer's name, mobile (07… works), the receipt number, or a product's name or code.
3. To narrow by date, tap Date recorded or Due date, choose From and To and tap Apply; Clear removes it. Open, Overdue, Paid and the other tabs still apply.
4. A note above the list counts older credit sales that cover several items in one record: their products are listed together and they are settled as one, as before.

#### Record a credit repayment

1. Open Credit Sales and the customer's credit sale.
2. Tap Record payment, enter the Amount received and the method. For M-Pesa the confirmation code is optional — enter it when you have it (a code already used is refused).
3. Tap Save payment. The outstanding balance updates at once; the history shows Verified by M-Pesa or Recorded manually.
4. To confirm to the customer, tap Send on WhatsApp (after saving, or the WhatsApp icon beside any payment).

#### Settle a credit with a returned item

1. Open the credit sale → Record payment → Returned item.
2. Search the sale the item was paid on (receipt, customer, product or barcode) and tap the item — or pick a return credit already listed.
3. Check the preview: only money actually paid for the item can be used. Enter the amount (or leave the most), the reason, tick to confirm, then Apply return credit.
4. Pay any rest the usual way. If your business requires approval for returns, the balance changes once it is approved.

#### Swap an item sold on credit

1. Open the credit sale → Swap item.
2. Choose the item coming back (scan its barcode if asked), then search and choose what the customer takes instead.
3. Choose On credit or how the difference is paid. The preview shows what is owed now and any money already paid that carries over.
4. Give the reason, tick to confirm, then Record swap. The new sale opens, linked to the old one.

#### Return items or exchange them

1. Open Sales and the sale.
2. Return: tap Return items / refund, choose what is coming back and how many, keep Return to stock on (off for damaged goods), choose Refund via, give the Reason, then Process return.
3. Exchange: tap Exchange items, choose what is coming back, add what the customer takes instead, then Complete exchange — only the difference is paid or refunded.

#### Handle a customer order

1. Open Orders (phone: More → Orders). New orders show a counter.
2. Open the order and, under Next step, tap the next status as you prepare, dispatch and deliver it.
3. For individually tracked items, scan each item handed over when asked.
4. At the configured stage the order becomes a sale automatically. Phone orders: New phone order.

#### Take part payment and leave the rest on credit

1. Choose the customer, then Split payment: enter what is paid by each method (M-Pesa, cash, bank).
2. Turn on Leave the rest on credit and set the due date. The Payment Allocation Summary shows which items are fully paid (cheapest first) and which stay on credit.
3. Complete the sale: one receipt; each item still owing appears in Credit Sales on its own.

<a id="guide-branch-manager-supervisor"></a>

### Guide: Branch manager / Supervisor

Stock, transfers, approvals, expenses, customers and reports for your branches.

#### One product with more than one barcode

1. The same product in other packaging or from another supplier can have its own barcode. Open the product → Barcode → Add a barcode, or add it while receiving.
2. Receive stock: tap Scan Barcode. Each barcode of the product gets its own line and count; the quantity received is their total.
3. A barcode the product does not have yet shows This barcode is not on this product yet: tap Add barcode to this product to add it and count the item. A barcode of another product is refused with that product's name.
4. At the till, any of the product's barcodes finds it. Removing a barcode from the product frees it for another product.
5. To keep one barcode per product, switch off Settings → Products → Allow Multiple Barcodes per Product. Barcodes already given keep working; no new ones can be added.

#### Several items with the same barcode

1. Scan the barcode once: 1 unit is captured.
2. Tap the green + for each further item, or − to take one off. Or tap the quantity, choose Set quantity to or Add to quantity, type the number and tap Confirm.
3. The camera counts the same barcode again only after 3 seconds; + and − work at once.
4. Nothing changes in stock until you tap Receive (or the sale is completed).
5. If + and − are greyed out, the product gives each item its own barcode. For items that share one barcode, switch the product to Shared barcode, or use Generate barcodes when receiving so each item gets its own label.

#### When a barcode will not scan

1. Hold the barcode inside the frame, about a hand's width away; use Zoom if your phone shows it.
2. Gold, silver or shiny packaging: tilt the pack slightly so the light does not shine straight back. In a dark room, turn on the torch.
3. Still not read? Tap Scan from photo and take a picture straight on, close to the barcode.
4. Or type the code (if your business allows it) or use a handheld scanner. S'Shop never guesses a barcode.

#### Receive a delivery

1. Open Stock and tap Receive stock.
2. Several products with shared barcodes: tap Scan delivery and scan every unit; each scan counts one more, and each product keeps its own count. Correct a count with − or +, then tap Receive. Nothing changes in stock until you do; Clear delivery leaves stock as it was.
3. One product at a time: find it, then enter the quantity received or scan its barcode once per unit.
4. Individually tracked products: tap Generate barcodes, Print labels, stick one label on each item, tick I have attached a label to each item, then Verify labels by scanning them.
5. Enter the Cost / purchase price, Marked selling price, Supplier and the delivery note in Reference / notes; change Date received if needed.
6. Tap Receive. The stock and its value update immediately (or after approval when required).
7. If the same stock is already waiting for approval, S'Shop shows Stock Receiving Pending Approval with the request, who sent it and who approves it — tap Notify approver instead of sending it again. A different delivery of the same product can still be received unless your business blocks it.

#### Replace a damaged barcode label

1. Stock → Barcoded items → the item → Replace label. You see the current barcode and the new one. Nothing has changed yet, and the current barcode keeps working.
2. Enter the reason. Print only, PNG, PDF, ZPL and TSPL change nothing, so you can test the label first.
3. Tap Save Barcode, or Save & Print. Only then does the old barcode stop working. It stays in the item's history and is never reused. Quantities do not change.
4. Cancel leaves everything as it was. If your business requires approval, tap Send for approval: the item keeps its barcode until the final approval, then use Reprint label.
5. Reprint label, and Print label on a product with a shared barcode, only print. Tap Done when finished.

#### Switch stock taking on or off

1. Settings → Stock → Stock settings → Enable stock taking. It is on unless you switch it off, and applies to every branch.
2. Off hides the Stock take button. Past counts, balances and the audit trail are kept, and counts waiting for approval stay in Approvals.
3. Receiving, transfers, adjustments and sales are not affected. Tap Save changes.

#### Sell a product that has several barcodes

1. Scan the barcode on the item. S'Shop sells it from that barcode's own stock at your branch.
2. When that barcode has no units left, the scan is refused: Only 3 units are available under this barcode in the selected branch. Additional units may be available under other barcodes — scan the barcode on another unit. The + button and the quantity in the item sheet stop at the same limit.
3. A product counted by barcode at your branch is always scanned — picking it from the list asks you to scan the item before it can be added.
4. Units of one product under different barcodes are grouped in the cart (for example 3 units · 2 barcodes); change or remove each barcode's line on its own.
5. Returns, cancellations and corrected sales put the units back under the barcode they were sold under. See each barcode's stock under Products → (product) → Stock by barcode.

#### Count stock by barcode

1. Open Stock → Stock take and scan every unit of a product with several barcodes — each scan counts under the barcode read.
2. Every unit counted must be scanned: if 3 were scanned and you type 9, S'Shop asks you to scan the other 6, so no unit is left under no barcode.
3. Once approved, each barcode keeps exactly its counted units and the product is counted by barcode at your branch: each barcode sells only its own units, and receipts say which barcode the units come under.
4. Stock → Barcode check lists sales that sold more under a barcode than it held, and counted products with units under no barcode — recount those by scanning. Nothing is changed automatically.

#### Count stock (stock take)

1. Open Stock and tap Stock take. No button? Your business has switched stock taking off (Settings → Stock → Stock settings).
2. Enter the Reason for the count, then scan or type what is on the shelf for each product. Each scan of a shared barcode counts one more; correct it with − or +.
3. Individually tracked items: scan each label once. Check Labels to check (misplaced or unknown labels) and the units shown as Missing before submitting.
4. Check Expected, Counted and Variance, then Submit count. Variances wait for approval where required.

#### Delete stock received by mistake

1. Stock → Movements: tap ⋯ on the receipt line → Request inventory deletion. For one item: Barcoded items → the item → Request inventory deletion.
2. Check the product, branch, barcode and what the stock will be. For a shared barcode, enter how many to delete. Write the reason (a word such as Error is enough), then Request Deletion.
3. Nothing changes until it is approved. After approval the stock is taken off, the original receipt stays in history marked Reversed, and the item's barcode can be used again.
4. Stock already sold, moved or written off is not deleted: use a return or a stock adjustment.

#### Correct stock for damage, loss or returns

1. Open Stock and tap Adjust.
2. Find the product, choose the Type (Damaged, Lost / missing, Write-off, Customer return, Returned to supplier or Recount), the quantity and the Reason.
3. None of these fits? Choose Others (the last type), say whether stock was Added to stock or Removed from stock, and write what happened under Specify Adjustment Reason.
4. Tap Save adjustment. Nothing is overwritten — every adjustment is kept with who, when and why.

#### Update stock balances from Excel

1. Open Stock and tap Stock balances, then Download template — it lists every product and branch with today's balance.
2. Count, and type the counted balance in the sheet (not the difference).
3. Upload stock balances and review Current, Uploaded and Difference for every row.
4. Tap Import to apply. Approval applies when stock adjustments need it.

#### Move stock to another branch

1. Open Transfers and tap New transfer. Add products and quantities (or scan them).
2. Choose the To branch, the Transfer date and a reason, then Submit for approval (or Save draft).
3. After approval the sending branch taps Dispatch; the receiving branch taps Confirm receipt, or Receive with discrepancies to record anything short or damaged.

#### Transfer a product with several barcodes

1. New transfer: add the product. Each of its barcodes is listed with the units available under it at the source (units already on other transfers are left out).
2. Set the units per barcode with − and + (or scan a barcode to add one under it). A barcode cannot give more than it holds: you see Only 1 unit is available under this barcode in the source branch. A barcode with none shows No stock is available for transfer under this barcode.
3. Units under no barcode can be added under Without a barcode, unless the product was counted by barcode at the source. You may send every unit; the source is then at zero.
4. Submit. Dispatch takes exactly those units from each barcode and the destination receives them under the same barcodes. Cancelling or rejecting releases them.

#### See another branch's stock or products

1. Stock or Products: use the Branch filter next to the other filters. It starts on your working branch.
2. Choose another of your branches, or All accessible branches to see the stock added up with the branches holding it (products: each branch's price).
3. This only changes what you see. Receiving, adjusting and transfers still happen at your working branch, as the page reminds you.

#### Confirm the selling price when moving stock

1. Stock → Transfers → New transfer: choose From branch (if you work at several) and To branch, then add the products.
2. Selling prices at the destination shows each product's price at both branches. Keep Destination Price is the default.
3. To change it, choose Use Source Branch Price or Set Custom Destination Price and tick I confirm the new selling price. Submit.
4. If you cannot set prices at the destination, the change waits as a request: someone who can opens the transfer and taps Authorise price or Decline. The new price applies only when the stock is received.

#### Approve or reject requests

1. Open Approvals. Waiting lists what needs a decision; each card shows who it is Assigned to.
2. Tap View for the details (requester, level, history), then Approve or Reject (add a Comment).
3. If you cannot decide it, the card says why — for example you made the request, or it is assigned to another approver.
4. Several at once: tick the requests (or Select every request you can decide), then Approve selected or Reject selected, add one comment and confirm — each request is decided on its own and shows its result.

> If a card says Nobody can approve this request yet, an administrator chooses another approver for that step in Settings → Workflow engine (the request follows the change), or the requester withdraws it.

#### Record an expense

1. Open Expenses and tap Record expense.
2. Choose the Category, enter the Amount and Description, the Supplier / payee, and attach the receipt photo.
3. Tap Save expense. Large or sensitive expenses wait for approval.

#### Look after customers and loyalty

1. Customers: search by name, nickname or mobile; open a customer for purchases, points, credit and Statement.
2. Redeem points: on the customer, tap Redeem points and enter the points and what was given.
3. Award periods: in Loyalty & Rewards → Awards, Open award period, and Close & award at the end to recognise Gold, Silver and Bronze customers.

#### Run a report

1. Open Reports and choose a report.
2. Set the period and filters (branch, category, product, user).
3. Download PDF or Excel.

#### Correct a recorded sale (Edit Sale)

1. Open the sale → Corrections → Edit Sale. Change what was recorded wrongly: date or time, customer, sale owner, branch, products, quantities, prices, payments or notes.
2. Make sure the payments add up to the corrected total (verified M-Pesa payments are locked), then tap Review changes.
3. Check the comparison, enter the reason and tap Submit for Approval. Nothing changes until it is approved; the sale then shows a corrected receipt and the correction history.

#### Receive stock with a new barcode

1. Stock → Receive stock → choose the product and scan. A barcode the product already has simply counts units, at any branch.
2. A new barcode opens Add this barcode?: check the product, barcode, branch and quantity, then Add barcode & continue.
3. The barcode is added when the stock is received (or once approved, if you cannot edit products).

<a id="guide-business-administrator"></a>

### Guide: Business administrator

Setting up the business, people, rules, payments and the website.

#### Business profile and workspace address

1. Settings → Business profile: name, logo, tagline, phone, email, address, currency and time zone; Save changes.
2. S'Shop Workspace URL: tap Copy link to share your team's address. Staff still sign in and see only what their role allows.
3. The business address (in the workspace URL, ordering link and website) is permanent; Change it only when necessary — old links keep working.

#### Choose how your products share barcodes

1. Settings → Products → Barcode & Quantity Tracking → Allow Shared Barcodes Across Multiple Items. On (the default): several items of a product share one barcode and are counted by scanning or with + and −. Off: each item gets its own barcode.
2. Tap Save changes. Only products created from now on follow it; existing products keep their tracking and history.
3. One product needs the other way? Open it → Edit → Barcode → Use a shared barcode (or individual barcodes) for this product. S'Shop says first if something stops the change, such as stock waiting for approval.

#### Change many products to shared barcodes at once

1. Settings → Products → Barcode & Quantity Tracking → Product Barcode Nature shows how many products use Individual Items and Product Barcode (Shared). Tap Review and change products.
2. Search or filter, tick the products (or Select all), then tap Switch to Product Barcode (Shared) — or Switch to Individual Items.
3. Check the list: Ready to convert, Conversion requires review (for example a delivery waiting for approval, or an open transfer), Blocked (a barcode conflict) or Already this way, each with the reason. Products with stock can convert: the stock stays and old labels still scan. Nothing has changed yet.
4. Tap Change. Barcodes, stock and past sales stay as they are; no product barcode has to be added. Where product edits need approval, each change waits for it.
5. In Excel, Update existing products also changes Stock Tracking when the column says so.

#### Find unpriced products and deactivate several

1. Products: Price status → Zero price, Missing price or Zero or missing price (0 and no price are different). Missing product image, the last option, lists products without a photo.
2. Tick the products (or the box for the whole page, then Select all N matching), and tap Deactivate.
3. Check the list (already inactive or already waiting products are skipped and shown), add a reason and confirm.
4. If deactivation needs approval, the products stay active until approved; the result shows each product's outcome.

#### Find or reactivate an inactive product

1. Inactive products are hidden from Receive stock, stock lists, stock taking, transfers, the till, orders, the search and the website, so similar names no longer get mixed up. Active products with no stock still appear when receiving.
2. To see them: Products → Inactive (or All).
3. Scanning an inactive product's barcode shows: This product is inactive and must be reactivated before use. Nothing is recorded and no new product is created.
4. To use it again, open it and tap Activate (or open it → Receive stock → Activate product). Earlier sales of it can still be returned while it is inactive.

#### Give a branch its own selling price

1. Open the product → Edit → Pricing. Marked selling price — your branch is the price there; a change applies only to that branch and other branches keep their prices.
2. Default selling price is used by every branch without its own price. Use the default price returns a branch to it.
3. Other branches you work at are listed: Set own price or Use default. Save changes.
4. Only people with Set selling prices (Settings → Roles) can change prices, and only at their own branches. If someone else changed the price meanwhile, you are asked to reload first.

#### Manage the prices of a whole branch

1. Settings → Products → Manage branch prices, then choose the branch.
2. Find products by name or code, category, stock or price status. Type a new price (the switch gives the branch its own price) and tap Save prices.
3. To reset prices to 0, tick products and tap Reset selected to 0 — or Reset category to 0 (choose the category first) or Reset all branch prices to 0. A reset product is not sold at that branch until you give it a new price.
4. Restore default puts the product's default price back at that branch. Each action shows the branch and how many products first; with approvals on, it waits for approval.

#### Hide out-of-stock products from the till

1. Settings → Roles & permissions → the role → Sales: View out-of-stock products when recording sales.
2. Off (the Salesperson default): the till shows only products in stock at the branch. On: out-of-stock products are shown too (they still cannot be sold).

#### Add a user

1. Settings → Users → Add user.
2. Enter the Full name, Email address, Mobile number, Role and branches (or All branches).
3. Tap Create & invite, then send the invitation by email or Share via WhatsApp, or Copy activation link. The link is valid for 10 minutes; Send email again if it expires.
4. Later: Reset PIN, Reset Quick PIN or Disable user from the user's row.

#### Roles, permissions and branches

1. Settings → Roles & permissions: adjust a role or create a New role; tick what it may see and do.
2. Tenant Administrator: tap its pencil to switch off permissions you do not use (for example Record expenses). Users, roles, settings, branches, approvals and the audit trail stay locked on so you never lose control of your business.
3. Settings → Branches → Add branch: name, code, location, phone and Branch manager; optionally its own trading hours and geofencing (only at the branch).

#### Approval rules

1. Settings → Workflow engine: choose an action (e.g. product deactivation, stock adjustment, expense).
2. Turn on Require approval. In each level, Add approver… for every role or person who may decide it (Administrator, Branch manager, a role, a person) — any one of them decides the level; the first decision counts.
3. Add level for a second or third approval in order; optionally limit when it applies (amount, branches, requester's role, categories), then Save.
4. Allow Tenant Administrator Approval Override (top of the page): on, the Tenant Administrator can approve or reject their own requests of every type (including cancellations, refunds and expenses), decide steps assigned to others and later levels, by pressing Approve with a reason — all recorded in the audit trail. Switch it off for strict separation of duties.

#### Help customers find your website on search engines

1. Settings → Website → SEO & Organic Growth. The first time, answer the short questions, or tap Skip.
2. General SEO: write your Website title and Description in your own words; the preview shows how they may look in search results.
3. Local SEO: if customers can come to you, switch on Customers can visit and enter your address. Switch on the branches to list. Follow the Google Business Profile checklist yourself on Google.
4. Products & Categories: check what is missing. Tap Use suggestion, edit it so it is accurate, and add photos and descriptions where they are missing.
5. Tap Publish. No tool can guarantee a position in search results, and search engines take time to read changes.

#### Write and publish an article on your website

1. Settings → Website → SEO & Organic Growth → Articles & Content Automation → Create article.
2. Write the Title and Article text, and add a Description, a Cover image and the Products mentioned. Say only what you know to be true.
3. Tap Send for review, or, if you may publish, Publish article or Schedule.
4. Once published, use Copy public link, WhatsApp, Facebook or LinkedIn to share it yourself. Nothing is posted for you.

#### Get an AI-assisted draft of an article

1. Settings → Website → SEO & Organic Growth → Articles & Content Automation. If it says it is not switched on, ask S'Shop support.
2. Type a Topic or leave it empty, and tap AI-assisted draft. The draft opens for you to edit; it is not public.
3. Check every fact and change what you like. The draft uses only your own details, but it can still be wrong, and you are responsible for what you publish.
4. To get drafts on a schedule, switch on Enable automated article drafting and choose How often, the Day and the Time. Keep Require approval before publishing on.

#### Check your website's search health and connect Google

1. Settings → Website → SEO & Organic Growth → Analytics & SEO Health. What to look at lists what to fix first; tap Open to go there.
2. Search Engines & Indexing: follow the Google Search Console steps in your own Google account, paste the Google verification code, and tap Publish. Then press Verify on Google and submit your sitemap.
3. Do the same for Bing Webmaster Tools if you wish. For Google Analytics 4, switch on the analytics cookie choice first; it runs only for visitors who accept.
4. S'Shop does not estimate your rankings or traffic. See the real figures in Search Console.

#### Give your website its own favicon

1. Settings → Website → Branding & Appearance → Favicon. Tap Upload favicon and choose a square image, ideally 512 × 512 (PNG, ICO or SVG).
2. Check how it looks in the browser tab and On a phone. Nothing is saved yet.
3. Tap Use this favicon, then Publish. Use the default goes back to your logo, or your first letter.
4. Browsers and phones keep icons for a while, so a change can take time to show. An app already on a phone may need adding again.

#### Connect M-Pesa (STK Push)

1. Settings → M-Pesa & WhatsApp → Add account.
2. Choose the Type (Buy Goods Till or Paybill), enter the numbers, the Environment and the Daraja Consumer key, Consumer secret and Passkey (encrypted when saved), then Save.
3. Tap Test OAuth connection, then Test STK Push with a small amount to your own phone.
4. When it shows Verified, switch STK Push on — cashiers can now send payment prompts.

#### Security and sign-in rules

1. Settings → Security: allow or switch off Quick PIN and Face ID for chosen roles, set the automatic logout time, and decide whether S'Shop support needs your approval before opening your business.
2. Settings → Closing the books: set Books closed up to so finished periods can no longer change.

#### Branding

1. Settings → Branding & White Labelling → Enable business branding.
2. Upload logo (PNG, SVG, WebP or JPEG, up to 2 MB) and choose where it shows: sign-in, sidebar, POS, receipts, customer pages, website, app icon.
3. Preview branding, then Save changes.

#### Import your existing data

1. Settings → Onboarding: follow the Recommended order (branches, products, customers, history, credit, loyalty, stock).
2. For each dataset, download the Template, fill it in Excel and Upload Excel.
3. Fix any invalid rows shown, then Import the rows (approval may apply).
4. Check Migration reconciliation, then Complete onboarding.

#### Website

1. Settings → Website → Request Website Service (S'Shop sets it up and contacts you).
2. Once active: edit Content, Branding & Appearance, Products and the other sections, Save draft and Preview.
3. Tap Publish, say What changed?, then Publish now — visitors see the new version straight away.

#### Review a website publication request

1. Approvals → Waiting → Website publication: open each section to see what changes, read the comments and tap Preview proposed website.
2. Approve & Publish puts exactly that version live. Return for correction sends it back with your comment; Reject closes it. Nothing is published until you approve.
3. To let someone request publication, give their role Request website publication (Website add-on) instead of Publish website changes.

#### Approve a sale correction

1. Approvals → Waiting → Sale edit: read the reason and the table of original and proposed values, then the effects on money, stock, loyalty and credit.
2. Approve applies only the differences and adds a corrected receipt (RCP-…-R1) beside the original. Return for correction sends it back; Reject leaves the sale as it was.
3. To let someone propose corrections, give their role Edit recorded sales (Sales).

#### Review a product photo change

1. Approvals → Waiting → Product edit (Photos of …): compare the current and proposed photos.
2. Approve updates the photos everywhere — catalogue, till, website and ordering link. Return for correction or Reject changes nothing.

#### Choose what customers see about stock

1. Settings → Website → Products → Prices & publishing (or Settings → Orders).
2. Show in-stock products only: on hides products with no stock until stock arrives; off shows them as Out of Stock (they cannot be ordered).
3. Limit cart quantity to available stock: customers cannot add more than you have.
4. Show available stock quantity: shows “3 units available”; off shows In stock only. Each switch applies at once and never changes your products or stock.

#### Billing

1. Settings → Billing shows your plan, what is due and your invoices.
2. Pay now (through Paystack) or Pay by bank using the invoice number as the reference; download receipts there.

#### Choose who gets which notifications

1. Settings → Roles & permissions → Edit a role → Notifications: tick what the role should receive (Toggle all for everything).
2. People still only receive notifications for modules and branches they can access. Changes apply straight away — notifications they may no longer see disappear from their bell.
3. In Administration, View own approval requests lets people follow the requests they raise without approving.

#### Adjust the Tenant Administrator role

1. Settings → Roles & permissions → Tenant Administrator → Edit: every permission is on; switch off what administrators should not do (Toggle all works per group).
2. Switching off a critical administrative permission (users, roles, settings, branches, approvals, audit trail) shows a warning and asks for your PIN.
3. You can always come back to this role and switch permissions on again — even without Manage roles & permissions.

<a id="guide-platform-owner"></a>

### Guide: Platform owner *(platform owner only)*

Approving new businesses, supporting tenants and platform billing.

#### Approve a new business

1. Settings → Access requests → Pending.
2. Open a request and tap Approve & create — the business, its administrator and a one-time PIN are created.
3. The welcome email is sent automatically; Resend Welcome Email or Copy Message (WhatsApp) if needed. Reject sends a courteous email with your reason.

#### Support a tenant

1. Settings → Tenants → open the tenant.
2. Next to the business, tap Open business and choose Platform support access.
3. Give the Reason, choose View only or Full access, enter Your PIN and tap Start support access. If the tenant requires approval, their administrator approves first; then Start approved support session.
4. The Platform support session bar shows the business, access level, time left and you as S'Shop support. Work as needed — full access never changes the business's people, roles, security, approval rules, payment settings or billing. Tap End support session (Exit tenant on a phone) to return to the Platform Owner Console; you return there by yourself if the time runs out or the business ends it.
5. Settings → Platform → Security audit: every support session — who, which business, why, what access, when, how it ended — and everything attempted in it. Confidential and permanent.

#### Billing, status and activity

1. Settings → Platform billing: plans, invoices and payments across tenants.
2. Settings → Tenants → a tenant → Access & status: Deactivate or Reactivate (platform-owned tenants are never deactivated).
3. Settings → Activity and Security & features: platform-wide activity and sign-in rules (businesses can only make them stricter).

#### Errors and alerts

1. When an alert arrives (bell or email), open Settings → Errors & alerts.
2. Each entry shows what failed, where, how often and when; repeats are counted rather than sent again.
3. Fix the cause (e.g. free a Railway domain slot, renew a credential), then tap Resolve. If it happens again you are alerted again.
4. Send test alert checks that the bell and your email both receive alerts.
