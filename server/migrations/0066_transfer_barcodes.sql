-- Roadmap 208: a transfer line may name the shared barcode its units are under (one line per barcode of a product).
-- Dispatch takes exactly those units from the barcode at the source; receipt books them under the same barcode at the
-- destination. NULL: a product line without a barcode (as before) or an individually tracked unit (stock_item_id).
ALTER TABLE transfer_items ADD COLUMN barcode text;
CREATE INDEX transfer_items_barcode_idx ON transfer_items (product_id, barcode) WHERE barcode IS NOT NULL;
