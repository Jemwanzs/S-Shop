/** Roadmap 206: a shared-barcode product's stock per barcode at each branch the person may see: received, sold,
 * returned, transferred, other movements and available, plus the units not assigned to any barcode (stock from before
 * barcode tracking, or received without a barcode). Each barcode's history opens below. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { History } from "lucide-react";
import { api } from "@/lib/api";
import { count, dateTime, signed, titleCase } from "@/lib/format";
import type { Paged } from "@/lib/types";
import { Section } from "@/components/Page";
import { ResponsiveDialog } from "@/components/ResponsiveDialog";
import { t } from "@/lib/i18n";

interface Row { branch_id: string; branch_name: string; barcode: string; received: number; sold: number; returned: number; transfers: number; other: number; available: number }
interface Branch { branch_id: string; branch_name: string; on_hand: number; reserved: number; held_by_barcodes: number; unassigned: number }
interface Data { tracked_per_item: boolean; barcodes: Row[]; branches: Branch[] }
interface Movement { id: string; created_at: string; branch_name: string; kind: string; quantity: number; notes: string; user_name: string | null }

export function BarcodeStock({ productId }: { productId: string }) {
  const { data } = useQuery({ queryKey: ["stock", "barcodes", productId], queryFn: () => api<Data>(`/stock/barcodes/${productId}`) });
  const [history, setHistory] = useState<Row | null>(null);
  const moves = useQuery({
    queryKey: ["stock", "barcode-history", productId, history?.barcode, history?.branch_id],
    queryFn: () => api<Paged<Movement>>("/stock/movements", { query: { product_id: productId, barcode: history!.barcode, branch_id: history!.branch_id, period: "all", limit: 100 } }),
    enabled: !!history,
  });
  if (!data || data.tracked_per_item || !data.barcodes.length) return null;
  return (
    <Section title="Stock by barcode">
      <div className="min-w-0 space-y-4" data-testid="barcode-stock">
        {data.branches.filter((b) => b.on_hand !== 0 || data.barcodes.some((r) => r.branch_id === b.branch_id)).map((b) => (
          <div key={b.branch_id}>
            <div className="mb-1 flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
              <span className="font-medium">{b.branch_name}</span>
              <span className="num text-xs text-muted-foreground">
                {count(b.on_hand)} {t("on hand")} · {count(b.held_by_barcodes)} {t("under barcodes")} · {count(b.unassigned)} {t("unassigned")}{b.reserved > 0 && ` · ${count(b.reserved)} ${t("reserved")}`}
              </span>
            </div>
            <div className="max-w-full overflow-x-auto rounded-lg border">
              <table className="w-full text-xs">
                <thead className="bg-muted/50 text-muted-foreground">
                  <tr>
                    <th className="px-2 py-1.5 text-start font-medium">{t("Barcode")}</th>
                    <th className="px-2 py-1.5 text-end font-medium">{t("Received")}</th>
                    <th className="px-2 py-1.5 text-end font-medium">{t("Sold")}</th>
                    <th className="hidden px-2 py-1.5 text-end font-medium sm:table-cell">{t("Returned")}</th>
                    <th className="hidden px-2 py-1.5 text-end font-medium sm:table-cell">{t("Transfers")}</th>
                    <th className="hidden px-2 py-1.5 text-end font-medium sm:table-cell">{t("Other")}</th>
                    <th className="px-2 py-1.5 text-end font-medium">{t("Available")}</th>
                    <th className="w-8" />
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {data.barcodes.filter((r) => r.branch_id === b.branch_id).map((r) => (
                    <tr key={r.barcode}>
                      <td className="num px-2 py-1.5">{r.barcode}</td>
                      <td className="num px-2 py-1.5 text-end">{count(r.received)}</td>
                      <td className="num px-2 py-1.5 text-end">{count(r.sold)}</td>
                      <td className="num hidden px-2 py-1.5 text-end sm:table-cell">{count(r.returned)}</td>
                      <td className="num hidden px-2 py-1.5 text-end sm:table-cell">{signed(r.transfers)}</td>
                      <td className="num hidden px-2 py-1.5 text-end sm:table-cell">{signed(r.other)}</td>
                      <td className="num px-2 py-1.5 text-end font-semibold">{count(r.available)}</td>
                      <td className="px-1 text-end">
                        <button type="button" className="rounded p-1 text-muted-foreground hover:bg-muted" aria-label={`${t("History")} ${r.barcode}`} onClick={() => setHistory(r)}><History className="h-3.5 w-3.5" /></button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
        {data.branches.some((b) => b.unassigned > 0) && (
          <p className="text-xs text-muted-foreground">
            {t("Unassigned units were received before barcode tracking or without a barcode. They can be sold under any of the product's barcodes; a stock take by barcode assigns them.")}
          </p>
        )}
      </div>
      <ResponsiveDialog open={!!history} onOpenChange={(o) => !o && setHistory(null)} title={`${t("Barcode history")} · ${history?.barcode ?? ""}`} description={history?.branch_name}>
        <ul className="divide-y text-sm">
          {(moves.data?.items ?? []).map((m) => (
            <li key={m.id} className="flex items-center justify-between gap-3 py-2">
              <span className="min-w-0">
                <span className="block font-medium">{t(titleCase(m.kind))}</span>
                <span className="block truncate text-xs text-muted-foreground">{dateTime(m.created_at)}{m.user_name && ` · ${m.user_name}`}{m.notes && ` · ${m.notes}`}</span>
              </span>
              <span className={`num font-semibold ${m.quantity < 0 ? "text-destructive" : "text-success"}`}>{signed(m.quantity)}</span>
            </li>
          ))}
          {moves.data && !moves.data.items.length && <li className="py-3 text-muted-foreground">{t("No movements yet.")}</li>}
        </ul>
      </ResponsiveDialog>
    </Section>
  );
}
