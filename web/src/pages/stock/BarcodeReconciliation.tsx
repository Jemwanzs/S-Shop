import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@/lib/router";
import { api } from "@/lib/api";
import { count, dateTime } from "@/lib/format";
import { t } from "@/lib/i18n";
import { DataList } from "@/components/DataList";
import { Pill } from "@/components/Badges";
import { EmptyState } from "@/components/Page";
import { Boxes, ScanBarcode } from "lucide-react";
import { ProductName } from "@/components/ProductName";

interface SaleRow {
  sale_id: string; receipt_no: string; at: string; branch_name: string; product_id: string; product_name: string; barcode: string;
  available_before: number; sold: number; excess: number; counted_before: boolean; discrepancy: string; action: string;
}
interface PositionRow {
  branch_id: string; branch_name: string; product_id: string; product_name: string; on_hand: number; held_by_barcodes: number;
  unassigned: number; counted_at: string; action: string;
}

/**
 * Roadmap 207: barcode stock reconciliation — read-only. Sales that sold more under a scanned barcode than the barcode held,
 * and products counted by barcode that still hold units under no barcode. Nothing is cancelled or corrected from here.
 */
export function BarcodeReconciliation() {
  const navigate = useNavigate();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["stock", "barcode-reconciliation"],
    queryFn: () => api<{ since: string | null; sales: SaleRow[]; positions: PositionRow[] }>("/stock/barcode-reconciliation"),
  });
  const exceeded = data?.sales.filter((s) => s.counted_before).length ?? 0;
  return (
    <div className="space-y-6" data-testid="barcode-reconciliation">
      <p className="text-sm text-muted-foreground">
        {t("Read-only check of barcode-level stock. Nothing is cancelled, moved or corrected from here — count the product by barcode, or correct a receipt through Edit Sale or a return.")}
      </p>
      <section>
        <h2 className="mb-1 font-semibold">{t("Sales above a barcode's stock")}</h2>
        <p className="mb-3 text-xs text-muted-foreground">
          {data?.since ? `${t("Since barcode-level stock started")}: ${dateTime(data.since)}. ` : ""}
          {exceeded > 0 ? `${count(exceeded)} ${t("exceeded the barcode's counted stock.")}` : t("No sale exceeded a barcode's counted stock.")}
        </p>
        <DataList
          rows={data?.sales}
          loading={isLoading}
          error={error}
          retry={refetch}
          rowKey={(r) => `${r.sale_id}-${r.product_id}-${r.barcode}`}
          onRowClick={(r) => navigate(`/sales/${r.sale_id}`)}
          empty={<EmptyState icon={ScanBarcode} title="No sale sold more units under a barcode than it held." />}
          columns={[
            { key: "receipt", header: "Receipt", cell: (r) => <span className="num">{r.receipt_no}</span> },
            { key: "product", header: "Product", cell: (r) => <div><ProductName name={r.product_name} /><div className="num text-xs text-muted-foreground">{r.barcode}</div></div> },
            { key: "branch", header: "Branch", cell: (r) => r.branch_name, hideBelow: "lg" },
            { key: "before", header: "Under barcode", align: "right", cell: (r) => <span className="num">{count(r.available_before)}</span> },
            { key: "sold", header: "Sold", align: "right", cell: (r) => <span className="num">{count(r.sold)}</span> },
            { key: "excess", header: "Excess", align: "right", cell: (r) => <span className="num font-semibold text-destructive">{count(r.excess)}</span> },
            { key: "status", header: "Status", cell: (r) => <Pill tone={r.counted_before ? "danger" : "warning"}>{t(r.counted_before ? "Exceeded counted stock" : "Not yet counted")}</Pill>, hideBelow: "lg" },
            { key: "action", header: "Recommended action", cell: (r) => <span className="text-xs">{r.action}</span>, hideBelow: "xl" },
          ]}
          mobile={(r) => (
            <div className="space-y-1">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0 font-medium"><ProductName name={r.product_name} /></div>
                <Pill tone={r.counted_before ? "danger" : "warning"}>{t(r.counted_before ? "Exceeded counted stock" : "Not yet counted")}</Pill>
              </div>
              <div className="num text-xs text-muted-foreground [overflow-wrap:anywhere]">{r.receipt_no} · {r.barcode} · {r.branch_name} · {dateTime(r.at)}</div>
              <div className="num text-xs">{t("Under barcode")} {r.available_before} · {t("Sold")} {r.sold} · <span className="font-semibold text-destructive">{t("Excess")} {r.excess}</span></div>
              <div className="text-xs text-muted-foreground">{r.action}</div>
            </div>
          )}
        />
      </section>
      <section>
        <h2 className="mb-1 font-semibold">{t("Counted products with units under no barcode")}</h2>
        <p className="mb-3 text-xs text-muted-foreground">{t("These units cannot be sold by scanning until the product is counted again by barcode.")}</p>
        <DataList
          rows={data?.positions}
          loading={isLoading}
          rowKey={(r) => `${r.branch_id}-${r.product_id}`}
          onRowClick={(r) => navigate(`/products/${r.product_id}`)}
          empty={<EmptyState icon={Boxes} title="Every counted product's stock is held under its barcodes." />}
          columns={[
            { key: "product", header: "Product", cell: (r) => <ProductName name={r.product_name} /> },
            { key: "branch", header: "Branch", cell: (r) => r.branch_name },
            { key: "on_hand", header: "On hand", align: "right", cell: (r) => <span className="num">{count(r.on_hand)}</span> },
            { key: "held", header: "Under barcodes", align: "right", cell: (r) => <span className="num">{count(r.held_by_barcodes)}</span> },
            { key: "unassigned", header: "No barcode", align: "right", cell: (r) => <span className="num font-semibold text-destructive">{count(r.unassigned)}</span> },
            { key: "action", header: "Recommended action", cell: (r) => <span className="text-xs">{r.action}</span>, hideBelow: "xl" },
          ]}
          mobile={(r) => (
            <div className="space-y-1">
              <div className="font-medium"><ProductName name={r.product_name} /></div>
              <div className="num text-xs text-muted-foreground">{r.branch_name} · {t("On hand")} {r.on_hand} · {t("Under barcodes")} {r.held_by_barcodes} · <span className="font-semibold text-destructive">{t("No barcode")} {r.unassigned}</span></div>
              <div className="text-xs text-muted-foreground">{r.action}</div>
            </div>
          )}
        />
      </section>
    </div>
  );
}
