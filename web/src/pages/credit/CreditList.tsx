import { useState } from "react";
import { useNavigate } from "@/lib/router";
import { useQuery } from "@tanstack/react-query";
import { HandCoins } from "lucide-react";
import { api } from "@/lib/api";
import { useDebounced } from "@/lib/hooks";
import { count, date, money, toNum } from "@/lib/format";
import type { CreditRow, Money } from "@/lib/types";
import { cn } from "@/lib/utils";
import { PageHeader, EmptyState, Section } from "@/components/Page";
import { DataList, Pager, CardRow } from "@/components/DataList";
import { DateRangeChip, SearchInput, Segments } from "@/components/Filters";
import { ScrollRow } from "@/components/ScrollRow";
import { t } from "@/lib/i18n";
import { StatusBadge } from "@/components/Badges";
import { StatCard } from "@/components/Stat";

const LIMIT = 50;
type Status = "open" | "overdue" | "paid" | "written_off" | "all";

export default function CreditList() {
  
  const navigate = useNavigate();
  const [status, setStatus] = useState<Status>("open");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  // Roadmap 209: date ranges for the credit sale's date (recorded) and its due date.
  const [recorded, setRecorded] = useState<{ from?: string; to?: string }>({});
  const [due, setDue] = useState<{ from?: string; to?: string }>({});
  const term = useDebounced(q);
  const query = { status, q: term, limit: LIMIT, offset, recorded_from: recorded.from, recorded_to: recorded.to, due_from: due.from, due_to: due.to };
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["credit", query],
    queryFn: () => api<{ items: CreditRow[]; total: number; summary: { outstanding: Money; overdue: Money; several_items?: number } }>("/credit", { query }),
    placeholderData: (p) => p,
  });
  const aging = useQuery({ queryKey: ["credit", "aging"], queryFn: () => api<{ buckets: { bucket: string; count: number; amount: Money }[] }>("/credit/aging") });
  const maxBucket = Math.max(...(aging.data?.buckets.map((b) => toNum(b.amount)) ?? [1]), 1);

  return (
    <>
      <PageHeader eyebrow="Sales" title="Credit Sales" description="Track what customers owe, collect repayments and follow up overdue balances." />
      <div className="mb-5 grid grid-cols-2 gap-3 xl:grid-cols-[1fr_1fr_2fr]">
        <StatCard label="Outstanding" value={money(data?.summary.outstanding)} icon={HandCoins} tone="warning" />
        <StatCard label="Overdue" value={money(data?.summary.overdue)} icon={HandCoins} tone="danger" />
        <Section title="Aging" className="col-span-2 xl:col-span-1">
          <div className="grid grid-cols-5 gap-2">
            {aging.data?.buckets.map((b) => (
              <div key={b.bucket} className="flex flex-col items-center gap-1">
                <div className="flex h-16 w-full items-end overflow-hidden rounded-md bg-muted">
                  <div className={cn("w-full rounded-md", b.bucket === "current" ? "bg-success" : b.bucket === "90+" ? "bg-destructive" : "bg-warning")} style={{ height: `${(toNum(b.amount) / maxBucket) * 100}%` }} />
                </div>
                <span className="text-[11px] text-muted-foreground">{b.bucket === "current" ? "Not due" : `${b.bucket}d`}</span>
                <span className="num text-xs font-medium">{count(b.count)}</span>
              </div>
            ))}
          </div>
        </Section>
      </div>
      <div className="mb-4 space-y-3">
        <Segments
          value={status}
          onChange={(v) => { setStatus(v); setOffset(0); }}
          options={[
            { value: "open", label: "Open" },
            { value: "overdue", label: "Overdue" },
            { value: "paid", label: "Paid" },
            { value: "written_off", label: "Written off" },
            { value: "all", label: "All" },
          ]}
        />
        <div className="flex flex-col gap-3 md:flex-row md:items-center">
          <SearchInput value={q} onChange={(v) => { setQ(v); setOffset(0); }} placeholder="Customer, mobile, receipt or product" className="md:max-w-sm" />
          <ScrollRow>
            <DateRangeChip label="Date recorded" from={recorded.from} to={recorded.to} onChange={(from, to) => { setRecorded({ from, to }); setOffset(0); }} />
            <DateRangeChip label="Due date" from={due.from} to={due.to} onChange={(from, to) => { setDue({ from, to }); setOffset(0); }} />
          </ScrollRow>
        </div>
        {!!data?.summary.several_items && (
          <p className="rounded-lg border border-warning/40 bg-warning/10 px-3 py-2 text-xs" data-testid="credit-several-items">
            {count(data.summary.several_items)} {t(data.summary.several_items === 1
              ? "open credit sale covers several items in one record (recorded before item-level credit, imported, or with it switched off). Its products are listed together; it is not split automatically because how its repayments divide between the items is not on record. Review and settle it individually."
              : "open credit sales cover several items in one record (recorded before item-level credit, imported, or with it switched off). Their products are listed together; they are not split automatically because how their repayments divide between the items is not on record. Review and settle them individually.")}
          </p>
        )}
      </div>
      <DataList
        rows={data?.items}
        loading={isLoading}
        error={error}
        retry={refetch}
        rowKey={(r) => r.id}
        onRowClick={(r) => navigate(`/credit/${r.id}`)}
        empty={<EmptyState icon={HandCoins} title="No credit here" />}
        columns={[
          { key: "customer", header: "Customer", cell: (r) => (
            <div className="min-w-48 max-w-md whitespace-normal">
              <div className="font-medium">{r.customer_name}</div>
              <div className="text-xs text-muted-foreground [overflow-wrap:anywhere]" data-testid="credit-item"><span className="num">{r.receipt_no}</span>{r.item_name && ` · ${r.item_name}`}</div>
            </div>
          ) },
          { key: "branch", header: "Branch", cell: (r) => r.branch_name, hideBelow: "xl" },
          { key: "salesperson", header: "Salesperson", cell: (r) => r.salesperson ?? "—", hideBelow: "xl" },
          { key: "amount", header: "Amount", align: "right", cell: (r) => <span className="num">{money(toNum(r.original_amount) - toNum(r.adjustments))}</span>, hideBelow: "lg" },
          { key: "paid", header: "Paid", align: "right", cell: (r) => <span className="num">{money(r.amount_paid)}</span>, hideBelow: "lg" },
          { key: "balance", header: "Balance", align: "right", cell: (r) => <span className="num font-semibold">{money(r.balance)}</span> },
          { key: "recorded", header: "Date recorded", cell: (r) => <span className="whitespace-nowrap">{date(r.recorded_on)}</span> },
          { key: "due", header: "Due date", cell: (r) => <span className="whitespace-nowrap">{date(r.due_date)}</span> },
          { key: "days", header: "Days", align: "right", cell: (r) => <span className="num">{r.days_outstanding}</span>, hideBelow: "lg" },
          { key: "status", header: "Status", cell: (r) => <StatusBadge status={r.status} /> },
        ]}
        mobile={(r) => (
          <CardRow
            title={r.customer_name}
            subtitle={<span className="block whitespace-normal [overflow-wrap:anywhere]" data-testid="credit-item"><span className="num">{r.receipt_no}</span>{r.item_name && ` · ${r.item_name}`}<span className="block">{t("Recorded")} {date(r.recorded_on)} · {t("due")} {date(r.due_date)}</span></span>}
            value={money(r.balance)}
            meta={<StatusBadge status={r.status} />}
          />
        )}
        footer={data && <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
      />
    </>
  );
}
