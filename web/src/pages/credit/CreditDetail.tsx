import { useState } from "react";
import { Link, useParams } from "@/lib/router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, Banknote, MessageCircle, Repeat, RotateCcw } from "lucide-react";
import { RecallDialog, type SoldItem } from "./RecallDialog";
import { ReturnSettle } from "./ReturnSettle";
import { SwapDialog } from "./SwapDialog";
import { toast } from "@/lib/toast";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { date, dateTime, methodLabel, money, moneyDoc, phone, titleCase, toNum } from "@/lib/format";
import { WhatsAppShare } from "@/components/WhatsAppShare";
import { receiptLink } from "@/lib/receipt";
import type { CreditRow, Money, Outcome } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { ActionButton, REASONS } from "@/components/ActionButton";
import { Input } from "@/components/ui/input";
import { ErrorState, KV, Loading, PageHeader, Section } from "@/components/Page";
import { StatusBadge } from "@/components/Badges";
import { ConfirmDialog, Field } from "@/components/Form";
import { Chip } from "@/components/Filters";
import { ResponsiveDialog } from "@/components/ResponsiveDialog";
import { t } from "@/lib/i18n";
import { ProductThumb } from "@/pages/sales/pos/ProductGrid";
import { Pill } from "@/components/Badges";

interface Detail {
  credit: CreditRow;
  payments: { id: string; method: string; amount: Money; reference: string; created_at: string; user_name: string | null; verified?: boolean }[];
  history: { action: string; created_at: string; user_name: string | null; comments: string }[];
  items: SoldItem[];
  can_recall: boolean;
  recalls: {
    return_no: string; reason: string; amount: Money; balance_before: Money | null; balance_after: Money | null; customer_credit: Money;
    refund_method: string; created_at: string; user_name: string | null; items: { product: string; quantity: number; barcode: string | null }[];
  }[];
}

export default function CreditDetail() {
  const { id } = useParams();
  const { can, profile } = useSession();
  const qc = useQueryClient();
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["credit", id], queryFn: () => api<Detail>(`/credit/${id}`) });
  const [paying, setPaying] = useState(false);
  const [writing, setWriting] = useState(false);
  const [recalling, setRecalling] = useState(false);
  const [swapping, setSwapping] = useState(false);
  const [amountStr, setAmount] = useState("");
  const [method, setMethod] = useState("cash");
  const [reference, setReference] = useState("");
  // Roadmap 201: a repayment confirmation sent on WhatsApp (the message, once built).
  const [waMsg, setWaMsg] = useState<string | null>(null);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["credit"] });
    qc.invalidateQueries({ queryKey: ["dashboard"] });
    qc.invalidateQueries({ queryKey: ["stock"] });
  };
  const pay = useMutation({
    mutationFn: () => api<{ balance: number; status: string }>(`/credit/${id}/payments`, { body: { amount: toNum(amountStr), method, reference } }),
    onSuccess: (r) => {
      const paid = toNum(amountStr), how = method, code = reference.trim();
      toast.success(r.status === "paid" ? "Fully paid 🎉" : `Payment recorded · balance ${money(r.balance)}`, {
        duration: 10_000, action: { label: t("Send on WhatsApp"), onClick: () => void confirmOnWhatsApp(paid, how, code, r.balance) },
      });
      setPaying(false);
      setAmount("");
      setReference("");
      refresh();
    },
    onError: (e) => toast.error(e),
  });
  const writeOff = useMutation({
    mutationFn: (reason: string) => api<Outcome<unknown>>(`/credit/${id}/write-off`, { body: { reason } }),
    onSuccess: (r) => {
      toast.success(r.pending_approval ? "Write-off sent for approval" : "Credit written off");
      setWriting(false);
      refresh();
    },
    onError: (e) => toast.error(e),
  });
  const remind = async () => {
    try {
      const r = await api<{ sent: boolean; link: string }>(`/credit/${id}/remind`, { method: "POST" });
      if (r.sent) toast.success("Reminder sent on WhatsApp");
      else window.open(r.link, "_blank");
    } catch (e) {
      toast.error(e);
    }
  };

  // Roadmap 201: the customer's payment confirmation, with the sale's secure receipt link when the person may share it.
  const confirmOnWhatsApp = async (paid: number, how: string, code: string, balance: Money) => {
    const cr = data!.credit;
    let link = "";
    try {
      const rs = await api<{ items: { id: string }[] }>(`/sales/${cr.sale_id}/receipts`);
      const last = rs.items[rs.items.length - 1];
      if (last) link = await receiptLink(last.id);
    } catch {
      /* no receipt access — the confirmation is sent without the link */
    }
    const cur = profile?.tenant.currency === "KES" ? "KSh" : profile?.tenant.currency;
    const first = cr.customer_name.split(" ")[0];
    setWaMsg(`Hello ${first}! We have received your payment of ${moneyDoc(paid, cur)} (${methodLabel(how)}${code ? ` ${code}` : ""}) towards ${cr.receipt_no}. `
      + (toNum(balance) > 0 ? `Balance remaining: ${moneyDoc(balance, cur)}.` : "Your credit is now fully paid.")
      + (link ? `\nYour receipt: ${link}` : "") + `\nThank you — ${profile?.tenant.name ?? ""}`);
  };

  if (error) return <ErrorState error={error} retry={refetch} />;
  if (isLoading || !data) return <Loading />;
  const c = data.credit;
  const open = ["outstanding", "partially_paid", "overdue"].includes(c.status);
  const methods = profile?.settings.sales.payment_methods.filter((m) => m.enabled && m.key !== "credit") ?? [];
  const paidPct = Math.min(100, (toNum(c.amount_paid) / Math.max(toNum(c.original_amount) - toNum(c.adjustments), 1)) * 100);

  return (
    <>
      <PageHeader
        back="/credit"
        eyebrow="Credit sale"
        title={c.customer_name}
        description={<span className="num">{phone(c.customer_mobile)}</span>}
        actions={
          open && (
            <>
              <Button variant="outline" onClick={remind}><MessageCircle /> {t("Remind")}</Button>
              {can("credit.collect") && <Button onClick={() => setPaying(true)}><Banknote /> {t("Record payment")}</Button>}
            </>
          )
        }
      />
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-5">
          <div className="surface card-body">
            <div className="flex items-end justify-between gap-4">
              <div>
                <p className="label-caps">{t("Outstanding balance")}</p>
                <p className="num mt-1 text-3xl font-bold">{money(c.balance)}</p>
              </div>
              <div className="flex flex-col items-end gap-1">
                <StatusBadge status={c.status} />
                {c.recall_state && <StatusBadge status={c.recall_state} />}
              </div>
            </div>
            <div className="mt-4 h-2.5 overflow-hidden rounded-full bg-muted">
              <div className="h-full rounded-full bg-success transition-all" style={{ width: `${paidPct}%` }} />
            </div>
            <p className="num mt-1.5 text-xs text-muted-foreground">{money(c.amount_paid)} paid of {money(toNum(c.original_amount) - toNum(c.adjustments))}</p>
          </div>
          {/* Roadmap 178: exactly what was sold on credit, as recorded on the sale. */}
          {data.items.length > 0 && (
            <Section title={data.items.length === 1 ? "Product sold" : `${t("Products sold")} · ${data.items.length}`}>
              <ul className="divide-y" data-testid="credit-products">
                {data.items.map((i) => <SoldLine key={i.id} i={i} />)}
              </ul>
            </Section>
          )}
          <Section title="Payment history">
            {data.payments.length === 0 ? (
              <p className="py-4 text-sm text-muted-foreground">{t("No repayments yet.")}</p>
            ) : (
              <ul className="divide-y">
                {data.payments.map((p) => (
                  <li key={p.id} className="flex items-center justify-between gap-3 py-3 text-sm">
                    <div>
                      <div className="flex flex-wrap items-center gap-1.5 font-medium">{methodLabel(p.method)}{p.reference && <span className="num text-muted-foreground">· {p.reference}</span>}
                        {/* Roadmap 201: confirmed by M-Pesa itself, or recorded by hand (with or without a code). */}
                        {p.method === "mpesa" && (p.verified ? <Pill tone="success">{t("Verified by M-Pesa")}</Pill> : <Pill>{t(p.reference ? "Recorded manually" : "Recorded manually · no code")}</Pill>)}
                      </div>
                      <div className="text-xs text-muted-foreground">{dateTime(p.created_at)} · {p.user_name}</div>
                    </div>
                    <div className="flex items-center gap-1">
                      <span className="num font-semibold text-success">{money(p.amount)}</span>
                      <Button variant="ghost" size="icon" aria-label={t("Send on WhatsApp")} title={t("Send on WhatsApp")} onClick={() => void confirmOnWhatsApp(toNum(p.amount), p.method, p.reference, c.balance)}><MessageCircle /></Button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Section>
          {data.recalls.length > 0 && (
            <Section title="Recalls">
              <ul className="divide-y">
                {data.recalls.map((r) => (
                  <li key={r.return_no} className="space-y-1 py-3 text-sm">
                    <div className="flex items-center justify-between gap-3">
                      <span className="num font-medium">{r.return_no}</span>
                      <span className="num font-semibold">{money(r.amount)}</span>
                    </div>
                    <div className="text-xs text-muted-foreground">{dateTime(r.created_at)} · {r.user_name} — {r.reason}</div>
                    <div className="text-xs">
                      {r.items.map((it) => `${it.quantity} × ${it.product}${it.barcode ? ` (${it.barcode})` : ""}`).join(", ")}
                    </div>
                    {r.balance_before !== null && (
                      <div className="num text-xs text-muted-foreground">
                        {t("Balance")} {money(r.balance_before)} → {money(r.balance_after ?? 0)}
                        {toNum(r.customer_credit) > 0 && <span className="font-medium text-warning"> · customer credit {money(r.customer_credit)} (follow up)</span>}
                        {toNum(r.customer_credit) === 0 && r.refund_method && r.refund_method !== "customer_credit" && ` · refunded by ${methodLabel(r.refund_method)}`}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            </Section>
          )}
          <Section title="Audit trail">
            <ul className="space-y-2 text-sm">
              {data.history.map((h, i) => (
                <li key={i} className="flex gap-2"><span className="text-muted-foreground">{dateTime(h.created_at)}</span> {titleCase(h.action)} · {h.user_name}{h.comments && ` — ${h.comments}`}</li>
              ))}
              {data.history.length === 0 && <li className="text-muted-foreground">{t("Created with the sale.")}</li>}
            </ul>
          </Section>
        </div>
        <div className="space-y-5">
          <Section title="Details">
            <KV label="Receipt"><Link to={`/sales/${c.sale_id}`} className="num text-primary">{c.receipt_no}</Link></KV>
            {c.item_name && <KV label={(c.units ?? 1) > 1 ? "Items on credit" : "Item on credit"}><span className="[overflow-wrap:anywhere]">{c.item_name}{c.unit_no && c.unit_no > 1 ? ` · ${t("unit")} ${c.unit_no}` : ""}</span></KV>}
            {c.item_barcode && <KV label="Barcode"><span className="num">{c.item_barcode}</span></KV>}
            <KV label={c.sale_item_id ? "Item price" : "Original amount"}><span className="num">{money(c.original_amount)}</span></KV>
            {c.sale_item_id && toNum(c.paid_at_sale) > 0 && <KV label="Paid at the sale"><span className="num">{money(c.paid_at_sale)}</span></KV>}
            {toNum(c.adjustments) > 0 && <KV label="Returns"><span className="num">−{money(c.adjustments)}</span></KV>}
            <KV label="Date recorded">{date(c.recorded_on)}</KV>
            <KV label="Due date">{date(c.due_date)}</KV>
            <KV label="Days outstanding"><span className="num">{c.days_outstanding}</span></KV>
            <KV label="Branch">{c.branch_name}</KV>
            <KV label="Salesperson">{c.salesperson ?? "—"}</KV>
            <KV label="Customer"><Link to={`/customers/${c.customer_id}`} className="text-primary">{t("View profile")}</Link></KV>
          </Section>
          {data.can_recall && (
            <Button variant="outline" className="w-full" onClick={() => setRecalling(true)}><RotateCcw /> {t("Recall sale")}</Button>
          )}
          {/* Roadmap 179: the item comes back and the customer takes another product. */}
          {data.can_recall && can("sales.create") && (
            <Button variant="outline" className="w-full" onClick={() => setSwapping(true)}><Repeat /> {t("Swap item")}</Button>
          )}
          {open && can("credit.write_off") && (
            <Button variant="outline" className="w-full text-destructive" onClick={() => setWriting(true)}><Ban /> {t("Write off balance")}</Button>
          )}
        </div>
      </div>

      <WhatsAppShare open={waMsg !== null} onOpenChange={(o) => !o && setWaMsg(null)} mobile={c.customer_mobile} message={waMsg ?? ""} title="Send payment confirmation" />
      <RecallDialog open={recalling} onOpenChange={setRecalling} credit={c} items={data.items} onDone={refresh} />
      {swapping && <SwapDialog open={swapping} onOpenChange={setSwapping} credit={c} items={data.items} onDone={refresh} />}
      <ResponsiveDialog
        open={paying}
        onOpenChange={setPaying}
        title="Record repayment"
        description={`Outstanding ${money(c.balance)}`}
        footer={method === "return_item" ? undefined : <ActionButton className="w-full md:w-auto" online busy={pay.isPending} busyLabel="Saving…"
          blockedBy={[toNum(c.balance) <= 0 && REASONS.noBalance, toNum(amountStr) <= 0 && "Enter the amount", method === "mpesa" && !!reference.trim() && !/^[A-Z0-9]{8,12}$/.test(reference.trim()) && "Check the M-Pesa code (8 to 12 letters and digits) or leave it empty"]}
          onAction={() => pay.mutateAsync()}>{t("Save payment")}</ActionButton>}
      >
        <div className="space-y-4">
          {method === "return_item" ? (
            <>
              <div className="flex flex-wrap gap-2">
                {methods.map((m) => <Chip key={m.key} active={false} onClick={() => setMethod(m.key)}>{m.label}</Chip>)}
                <Chip active onClick={() => undefined}>{t("Returned item")}</Chip>
              </div>
              <ReturnSettle creditId={c.id} balance={c.balance} onDone={() => { setPaying(false); setMethod("cash"); refresh(); }} />
            </>
          ) : (<>
          <Field label="Amount received">
            <div className="flex gap-2">
              <Input inputMode="decimal" className="num h-12 text-lg" value={amountStr} onChange={(e) => setAmount(e.target.value.replace(/[^\d.]/g, ""))} autoFocus />
              <Button variant="outline" className="h-12" onClick={() => setAmount(String(toNum(c.balance)))}>{t("Full")}</Button>
            </div>
          </Field>
          <div className="flex flex-wrap gap-2">
            {methods.map((m) => <Chip key={m.key} active={method === m.key} onClick={() => setMethod(m.key)}>{m.label}</Chip>)}
            {/* Roadmap 179: an item of a paid sale coming back settles this credit (or a return credit already held). */}
            {can("sales.return") && <Chip active={false} onClick={() => setMethod("return_item")}>{t("Returned item")}</Chip>}
          </div>
          {method === "mpesa" && (
            <Field label="M-Pesa confirmation code (Optional)" hint="Recorded manually — leave it empty if you don't have the code. A code already used is refused.">
              <Input className="num uppercase" value={reference} onChange={(e) => setReference(e.target.value.toUpperCase().replace(/\s/g, ""))} placeholder="e.g. QFT1ABC2DE" />
            </Field>
          )}
          {method !== "mpesa" && method !== "cash" && (
            <Field label="Reference" optional><Input value={reference} onChange={(e) => setReference(e.target.value)} /></Field>
          )}
          </>)}
        </div>
      </ResponsiveDialog>
      <ConfirmDialog
        open={writing}
        onOpenChange={setWriting}
        title="Write off this balance?"
        description={`${money(c.balance)} will no longer be collected. This is recorded in the audit trail.`}
        confirmLabel="Write off"
        destructive
        requireReason
        busy={writeOff.isPending}
        onConfirm={(reason) => writeOff.mutateAsync(reason)}
      />
    </>
  );
}

/** Roadmap 178: one item sold on credit — photo, name and code as sold, barcode, quantity, prices and the line's amount. */
function SoldLine({ i }: { i: SoldItem }) {
  const name = <span className="font-semibold leading-snug">{i.product_name}</span>;
  const discount = toNum(i.discount ?? 0);
  return (
    <li className="flex gap-3 py-3 first:pt-0 last:pb-0">
      <ProductThumb id={i.photo_id ?? null} className="h-14 w-14" />
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            {i.can_open_product && i.product_id ? <Link to={`/products/${i.product_id}`} className="hover:text-primary hover:underline">{name}</Link> : name}
            <div className="num text-xs text-muted-foreground">
              {i.product_code}{i.barcode && ` · ${i.barcode}`}
            </div>
          </div>
          <div className="shrink-0 text-end">
            <div className="num font-semibold">{money(i.line_total ?? toNum(i.unit_price) * i.quantity)}</div>
            <div className="text-[11px] text-muted-foreground">{t("on credit")}</div>
          </div>
        </div>
        <div className="num flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
          <span>{t("Qty")} <b className="text-foreground">{i.quantity}</b></span>
          {i.marked_price !== undefined && <span>{t("Price")} {money(i.marked_price)}</span>}
          {discount > 0 && <span className="text-warning">{t("Discount")} −{money(discount)}</span>}
          {i.returned_qty > 0 && <Pill tone="neutral">{i.returned_qty} {t("recalled")}</Pill>}
          {i.product_active === false && <Pill tone="danger">{t("Product inactive now")}</Pill>}
        </div>
        {i.current_name && <p className="text-[11px] text-muted-foreground">{t("Now called")} {i.current_name}</p>}
      </div>
    </li>
  );
}
