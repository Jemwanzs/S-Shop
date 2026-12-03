# 08 · Stock transfers

**Scope:** §13 · **Routes:** `/transfers`, `/transfers/new`, `/transfers/:id` · **API:** `/api/transfers…`

## Workflow
`Draft → Pending approval → Approved → Dispatched (In transit) → Received` · also `Cancelled`, `Rejected`.

| Step | Who | Stock effect |
|---|---|---|
| Create (from the Current Branch) | `stock.transfer` | none — availability checked |
| Submit | `stock.transfer` | none; goes to *Pending approval* if the *Stock transfer* workflow is on, else *Approved* |
| Approve / reject | approver | none |
| **Dispatch** | `stock.transfer` at the source | `transfer_out` movements; tracked items → *in transit* (re-checked: must still be in stock) |
| **Receive** | `stock.receive_transfer` at the destination | Confirm what arrived: per line *short* and *damaged* (tracked units: Received / Missing / Damaged), reason required when anything is off. `transfer_in` for everything sent, then `loss` (short) and `damage` (damaged) at the destination — only good units become sellable; short/damaged tracked units are written off |
| Cancel | before dispatch | none |

With **Transfer receipt control** off (Settings → Stock) dispatching also receives immediately.
A dispatched transfer cannot be cancelled — receive it, then transfer it back.

## Creating a transfer
Source branch (*From branch*, the person's branches; default the working branch), destination branch, date,
reason/notes, products with stock at the source (quantity steppers; tracked products are scanned unit by unit).
Products must allow transfers and be sold at the destination. Save as draft or submit.

## The last unit and barcode-level dispatch (roadmap 208)
A transfer may take **every** unit the source holds — leaving it at zero is never an error; only going below zero is
refused (*Nothing to transfer* when nothing is left). Quantities must be above zero, also per barcode.

**Per barcode.** When a product's units are recorded under its shared barcodes at the source (received or counted by
barcode), the form lists each barcode with its transferable units — what it holds, minus units already on other
transfers awaiting dispatch — and a stepper per barcode (several barcodes of one product on one transfer; scanning a
barcode adds one under it). A barcode can never give more than it holds: typing more keeps the maximum and shows
*Only 1 unit is available under this barcode in the source branch.*; a barcode with none shows *No stock is available
for transfer under this barcode.* Units under no barcode can be added under *Without a barcode* unless the product
has been counted by barcode at the source — then every unit must be under a barcode (*Choose the barcodes*).

**No double allocation.** Units on transfers *Pending approval* or *Approved* (not yet dispatched) are held: another
transfer cannot take them (*N more already on transfers awaiting dispatch*). Cancelling or rejecting releases them at
once — nothing had moved. Submitting and approving check again (a sale may have taken units meanwhile; approval is then
refused with the barcode message), and dispatch checks under the stock lock, so two simultaneous transfers of the last
unit cannot both go.

**Dispatch and receipt.** Each barcode is its own transfer line. Dispatch takes exactly those units from that barcode
at the source (`transfer_out` with the barcode); receipt books them under the **same barcode** at the destination
(`transfer_in`), increasing its balance there or creating it under the existing product. Short or damaged units are
written off under that barcode. The transfer, the approval card and the detail show each line's barcode.

## Selling prices at the destination (roadmap 176)
*Selling prices at {destination}* shows each product's price at both branches. Per product: **Keep Destination Price**
(default — a transfer never changes a price by itself), **Use Source Branch Price** or **Set Custom Destination
Price**; any change needs the confirmation tick. A transfer is never blocked because the prices differ.

Stock approval and price authorisation are separate. A change is *authorised* when the person can set prices at the
destination (*Set selling prices* and that branch); otherwise it is *requested* — the people who can are notified and
*Authorise price* or *Decline* on the transfer. An authorised change applies when the stock is **received** (at once if
authorised after receipt), as the destination's own price, audited. If the destination's price changed after the
transfer was made, it is not overwritten: the change returns to *requested* with the reason. Cancelled or rejected
transfers change no price. Statuses: unchanged · requested · authorised · applied · declined · not applied.

## Approval
The request reads *Transfer TRF-… · 3 × Product (+N more) · From → To*; the card lists every product with its quantity,
source and destination price and the proposed price action (*Show all* for long transfers).

## Notifications
Dispatch notifies the destination's receivers (“Transfer TRF-… on its way”); receipt notifies the creator and the
dispatcher — *received with discrepancies* (with the counts and reason) when anything was short or damaged. The
transfer keeps the per-line received/short/damaged figures and the reason; the receipt is audited with them.

## History
Each transfer shows items, route, every actor and time (created, approved, dispatched, received). Stock Transfer Report.
