-- Roadmap 207: strict barcode-level stock once a product has been counted by barcode at a branch.
--
-- Roadmap 206 let a scanned shared barcode sell its own units *plus* units not assigned to any barcode. A stock take that
-- counted some units per barcode but left the rest of the total unassigned (or stock received without a barcode) therefore
-- let one barcode sell the product's whole stock (reported: 3 units counted under 6161106400836, 9 sold under it).
--
-- `stock_levels.barcode_counted_at` marks a product's stock at a branch as counted by barcode (set by an applied stock take
-- with per-barcode counts). From then on a scanned barcode sells only its own units, a sale must name the barcode of every
-- unit, receipts say which barcode the units come under, and stock takes count every unit under its barcode. Products never
-- counted by barcode keep the roadmap 206 behaviour (their units are unassigned) until they are counted.
--
-- Backfill: stock takes already applied with per-barcode counts. No stock is moved or reallocated by this migration.

ALTER TABLE stock_levels ADD COLUMN barcode_counted_at timestamptz;

UPDATE stock_levels sl
   SET barcode_counted_at = c.at
  FROM (SELECT branch_id, product_id, MAX(COALESCE(decided_at, created_at)) AS at
          FROM stock_adjustments
         WHERE kind = 'count' AND status = 'applied' AND stock_item_id IS NULL AND barcode_counts IS NOT NULL
         GROUP BY branch_id, product_id) c
 WHERE sl.branch_id = c.branch_id AND sl.product_id = c.product_id;
