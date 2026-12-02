-- Roadmap 206: barcode-level stock for shared barcodes. A product may have several shared barcodes (roadmap 173); each
-- now keeps its own balance per branch: Tenant → Branch → Product → Barcode → Quantity.
--
-- * `stock_movements.barcode` — the shared barcode a movement happened under (NULL: no barcode / not known). A movement
--   split across barcodes is written as several rows (they add up to the change).
-- * `barcode_levels` — the locked projection of those movements per branch, product and barcode; never negative. It is
--   updated in the same transaction as `stock_levels`, under the same row lock, so two sales cannot oversell a barcode.
--   Units of a product not (yet) assigned to a barcode — all stock that existed before this migration, and stock received
--   without a barcode — are `stock_levels.on_hand − Σ barcode_levels.on_hand` ("unassigned"). Historical stock is NOT
--   redistributed across barcodes: it becomes barcode-assigned only through new receipts, counts or adjustments.
-- * `stock_barcode_allocations` — which barcodes left the branch for a sale line or a transfer, so a reversal (cancel,
--   return, approved sale edit, transfer receipt) puts the units back under the same barcodes.
-- Individually tracked items (stock_items, one label per unit) are unchanged.

ALTER TABLE stock_movements ADD COLUMN barcode text;
CREATE INDEX stock_movements_barcode_idx ON stock_movements (tenant_id, product_id, barcode) WHERE barcode IS NOT NULL;

CREATE TABLE barcode_levels (
    tenant_id  uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    branch_id  uuid NOT NULL REFERENCES branches(id),
    product_id uuid NOT NULL REFERENCES products(id),
    barcode    text NOT NULL,
    on_hand    int NOT NULL DEFAULT 0 CHECK (on_hand >= 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (branch_id, product_id, barcode)
);
CREATE INDEX barcode_levels_product_idx ON barcode_levels (tenant_id, product_id);

CREATE TABLE stock_barcode_allocations (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id    uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    ref_type     text NOT NULL CHECK (ref_type IN ('sale', 'transfer')),
    ref_id       uuid NOT NULL,
    sale_item_id uuid,
    product_id   uuid NOT NULL REFERENCES products(id),
    barcode      text NOT NULL,
    quantity     int NOT NULL CHECK (quantity > 0),
    returned     int NOT NULL DEFAULT 0 CHECK (returned >= 0 AND returned <= quantity),
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX stock_barcode_allocations_ref_idx ON stock_barcode_allocations (ref_type, ref_id, product_id);

-- Adjustments of shared-barcode products: the barcode written off / returned / added (`shared_barcode`), and a stock
-- take's counted units per barcode (`barcode_counts`, {code: units}; the rest of the counted total is unassigned).
ALTER TABLE stock_adjustments ADD COLUMN shared_barcode text, ADD COLUMN barcode_counts jsonb;
