import { useMemo, useRef, useState } from "react";
import { ScrollRow } from "@/components/ScrollRow";
import { useNavigate } from "@/lib/router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Clock, CloudOff, PackageSearch, Printer, ScanLine, ShoppingCart, Trash2 } from "lucide-react";
import { toast } from "@/lib/toast";
import { api, ApiError, errorMessage } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useBrandLogo } from "@/lib/brand";
import { useDebounced, useIsDesktop, usePersistentState } from "@/lib/hooks";
import { count, maskCode, money, toNum } from "@/lib/format";
import type { PosProduct, Product, SaleDetail } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Drawer, DrawerContent, DrawerDescription, DrawerHeader, DrawerTitle } from "@/components/ui/drawer";
import { Chip, SearchInput } from "@/components/Filters";
import { EmptyState, Loading, PageHeader } from "@/components/Page";
import { BarcodeScanner, type ScanOutcome } from "@/components/BarcodeScanner";
import { ResponsiveDialog } from "@/components/ResponsiveDialog";
import { barcodeOnly, totals, type CartLine } from "./pos/cart";
import { hoursLabel, useOpenNow } from "@/components/Hours";
import { loadSnapshot, saveSnapshot, type QueuedSale } from "@/lib/offline";
import { t as translate } from "@/lib/i18n";
import { ItemSheet } from "./pos/ItemSheet";
import { CartLines, Checkout } from "./pos/Checkout";
import { SaleOwnerBar, type Owner } from "./SaleOwner";
import { ReceiptPanel } from "@/components/ReceiptPanel";
import { ProductGrid } from "./pos/ProductGrid";
import { RankStars } from "./pos/RankStars";
import { SaleDateBar, todayIn } from "./pos/SaleDate";
import { DOUBLE_READ_MS, TYPING_OFF, UNIQUE_AGAIN, UNIQUE_HINT, useKeyTiming, useManualBarcodes, type ScanSource } from "@/lib/scan";
import { outcomeSound, scanFeedback } from "@/lib/scanner";
import type { ScanCountLine } from "@/components/ScanCounter";

const DEFAULT_POS = { style: "compact" as const, show_images: false, tablet_columns: 2, desktop_columns: 4, show_prices: true };

const newRef = () => crypto.randomUUID();

interface Lookup {
  /** Roadmap 173: the scanned code is one of the product's barcodes. */
  barcode_match?: boolean;
  /** Roadmap 206: what this shared barcode can supply here (its own units plus unassigned units). */
  barcode_stock?: { barcode: string; own: number; unassigned: number; counted?: boolean; available: number } | null;
  product: Product;
  stock_item: { barcode: string; branch_name: string; status: string; in_current_branch: boolean } | null;
  other_branches: { branch_id: string; branch_name: string; available: number }[];
}

/** Roadmap 186: an explicit price of 0 at this branch (reset, or set to 0) — never added to a sale. */
const zeroPriced = (p: { marked_price?: unknown }) => p.marked_price != null && toNum(p.marked_price as never) === 0;

export default function Pos() {
  const brand = useBrandLogo("pos");
  const { profile, branch, can } = useSession();
  const openNow = useOpenNow(branch?.hours, profile?.tenant.timezone);
  const blocked = profile?.settings.workspace.outside_hours === "block" && !can("sales.outside_hours");
  const s = profile!.settings;
  const desktop = useIsDesktop();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const term = useDebounced(q);
  const [category, setCategory] = useState<string | null>(null);
  const [cart, setCartRaw] = usePersistentState<{ lines: CartLine[]; ref: string; owner?: Owner | null; saleDate?: string }>(
    // Roadmap 118: each person's own cart per business and branch (an older device-wide cart moves over once).
    `sshop.cart.${profile?.tenant.id}.${profile?.user.id}.${branch?.id}`, { lines: [], ref: newRef() }, `sshop.cart.${branch?.id}`);
  // Roadmap 91: while a sale waits for its M-Pesa STK Push, the server completes it exactly as sent — the cart is locked.
  const [waiting, setWaiting] = useState(false);
  const waitingRef = useRef(false);
  waitingRef.current = waiting;
  const setCart: typeof setCartRaw = (v) => {
    if (waitingRef.current) {
      toast.error("Waiting for the M-Pesa payment — the cart is locked until it is paid or you stop waiting");
      return;
    }
    setCartRaw(v);
  };
  const [selected, setSelected] = useState<PosProduct | null>(null);
  const [editing, setEditing] = useState<CartLine | null>(null);
  const [prefillBarcode, setPrefillBarcode] = useState<{ code: string; source?: ScanSource } | undefined>();
  // Roadmap 137: typing barcodes at the till follows the sales rule (off by default) and the person's permission.
  const typingAllowed = useManualBarcodes("sale");
  const searchTiming = useKeyTiming();
  const searchChain = useRef<Promise<void>>(Promise.resolve());
  const lastSearchScan = useRef({ code: "", at: 0 });
  const [scan, setScan] = useState(false);
  const [cartOpen, setCartOpen] = useState(false);
  const [done, setDone] = useState<SaleDetail | null>(null);
  const [queued, setQueued] = useState<QueuedSale | null>(null);
  // Roadmap 115: the sale's date — today unless someone allowed to backdate picked an earlier day.
  const today = todayIn(profile?.tenant.timezone);
  const saleDate = cart.saleDate && cart.saleDate < today ? cart.saleDate : today;

  // The full list is kept on this device per branch, so the till keeps working without a connection.
  const snapshotKey = `pos:${profile?.tenant.id}:${branch?.id}`;
  const [snapshotAt, setSnapshotAt] = useState<number | null>(null);
  const products = useQuery({
    queryKey: ["pos-products", branch?.id, term],
    queryFn: async () => {
      try {
        const rows = await api<PosProduct[]>("/pos/products", { query: { q: term, all: true } });
        if (!term) saveSnapshot(snapshotKey, rows);
        setSnapshotAt(null);
        return rows;
      } catch (e) {
        const snap = e instanceof ApiError && e.code === "network" ? await loadSnapshot<PosProduct[]>(snapshotKey) : undefined;
        if (!snap) throw e;
        setSnapshotAt(snap.at);
        const k = term.trim().toLowerCase();
        return snap.value.filter((p) => !k || [p.name, p.code, p.nickname, p.barcode].some((x) => x?.toLowerCase().includes(k)));
      }
    },
    placeholderData: (p) => p,
  });

  const categories = useMemo(() => [...new Set((products.data ?? []).map((p) => p.category_name).filter(Boolean))] as string[], [products.data]);
  const visible = (products.data ?? []).filter((p) => !category || p.category_name === category);
  const t = totals(cart.lines, s);
  const inCart = (id: string) => cart.lines.filter((l) => l.product.id === id).reduce((a, l) => a + l.quantity, 0);
  const takenBarcodes = cart.lines.map((l) => l.barcode).filter(Boolean) as string[];

  const open = (p: PosProduct, barcode?: { code: string; source?: ScanSource }) => {
    // Roadmap 186: a price of 0 here (reset at this branch) is not a price — it is set first, never sold at 0.
    if (zeroPriced(p)) {
      toast.error(`${p.name} ${translate("has no selling price at")} ${branch?.name} — ${translate("set its price first")}`);
      return;
    }
    if (p.available - inCart(p.id) <= 0 && !p.track_items) {
      toast.error(`${p.name} is out of stock at ${branch?.name}`);
      return;
    }
    setPrefillBarcode(barcode);
    setEditing(null);
    setSelected(p);
  };

  // Scans add straight to the cart (the scanner stays open); tap a line to change price or quantity.
  const cartRef = useRef(cart);
  cartRef.current = cart;
  // Roadmap 153: the next scan must see this scan's cart even before the screen updates.
  const changeLines = (change: (lines: CartLine[]) => CartLine[]) => {
    const next = { ...cartRef.current, lines: change(cartRef.current.lines) };
    cartRef.current = next;
    setCart(next);
  };
  const [lastScanned, setLastScanned] = useState<string | null>(null);
  const qtyLockedAtTill = s.sales.quantity_entry === "locked";
  // The most a line may hold: what is available here less the same product's other lines (negative stock allowed: no limit).
  const lineMax = (l: CartLine) => {
    if (qtyLockedAtTill) return 1;
    if (s.stock.allow_negative) return null;
    const available = products.data?.find((x) => x.id === l.product.id)?.available ?? l.product.available;
    const byProduct = available - cart.lines.filter((o) => o.product.id === l.product.id && o.key !== l.key).reduce((a, o) => a + o.quantity, 0);
    // Roadmap 206: a line scanned under a shared barcode holds at most what that barcode can supply.
    const byBarcode = l.barcodeAvailable == null ? Infinity
      : l.barcodeAvailable - cart.lines.filter((o) => o.product.id === l.product.id && o.barcode === l.barcode && o.key !== l.key).reduce((a, o) => a + o.quantity, 0);
    return Math.max(l.quantity, Math.min(byProduct, byBarcode));
  };
  const setLineQuantity = (key: string, quantity: number) => {
    const l = cartRef.current.lines.find((x) => x.key === key);
    if (!l || l.product.track_items) return;
    const max = lineMax(l);
    const q = Math.max(1, max == null ? quantity : Math.min(max, quantity));
    changeLines((lines) => lines.map((x) => (x.key === key ? { ...x, quantity: q } : x)));
  };
  const removeLine = (key: string) => changeLines((lines) => lines.filter((x) => x.key !== key));
  const scanLines: ScanCountLine[] = cart.lines.map((l) => ({
    key: l.key,
    name: l.product.name,
    barcode: l.barcode ? (l.product.track_items ? maskCode(l.barcode) : l.barcode) : l.product.track_items ? null : l.product.barcode,
    kind: l.product.track_items ? "unique" : "shared",
    quantity: l.quantity,
    max: l.product.track_items ? 1 : lineMax(l),
    productId: l.product.id,
  }));
  const onScan = async (code: string, source?: ScanSource): Promise<ScanOutcome> => {
    if (waitingRef.current) return { tone: "error", title: "Waiting for the M-Pesa payment — the cart is locked until it is paid or you stop waiting" };
    let r: Lookup;
    try {
      r = await api<Lookup>("/products/lookup", { query: { code, for_sale: true } });
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        return {
          tone: "error",
          title: "Barcode not found",
          detail: "No product or item in this business uses this code.",
          actions: [
            { label: "Search product", onClick: () => { setScan(false); setQ(""); } },
            ...(can("products.edit") ? [{ label: "Assign barcode", onClick: () => navigate(`/products?assign=${encodeURIComponent(code)}`) }] : []),
          ],
        };
      }
      return { tone: "error", title: errorMessage(e) };
    }
    const p = { ...(r.product as unknown as PosProduct), ...products.data?.find((x) => x.id === r.product.id) };
    // Roadmap 173: the code is one of this product's barcodes (main, extra or an old unit label) — it clears the item.
    const ownBarcode = r.barcode_match ?? p.barcode === code;
    const where = r.other_branches.length ? (
      <span>{translate("Available at")} {r.other_branches.map((b) => `${b.branch_name} (${b.available})`).join(" · ")} — change branch or request a transfer.</span>
    ) : "Not available at any other branch either.";
    if (!r.product.is_active) return { tone: "error", title: `${p.name} is not active for sale` };
    if (zeroPriced(p)) return { tone: "error", title: `${p.name} ${translate("has no selling price at")} ${branch?.name}`, detail: translate("Its price here is 0 — set its price first.") };
    const lines = cartRef.current.lines;

    if (p.track_items) {
      const item = r.stock_item;
      if (!item) return { tone: "error", title: `${p.name} is tracked per item`, detail: "Scan the barcode label of the individual item, not the product barcode." };
      if (item.status === "sold") return { tone: "error", title: "This item has already been sold" };
      if (!item.in_current_branch) return { tone: "error", title: `This item is at ${item.branch_name}`, detail: "It cannot be sold from this branch — change branch or transfer it first." };
      if (item.status !== "in_stock") return { tone: "error", title: `This item is ${item.status.replace("_", " ")}` };
      // Roadmap 153: this exact unit is in the cart — scanning it again is never a second unit.
      const scanned = lines.find((l) => l.barcode === code);
      if (scanned) {
        setLastScanned(scanned.key);
        return { tone: "warning", title: UNIQUE_AGAIN, detail: `${p.name}. ${translate(UNIQUE_HINT)}` };
      }
      if (source === "manual" && !typingAllowed) return { tone: "error", title: translate(TYPING_OFF) };
      const unitKey = newRef();
      changeLines((all) => [...all, { key: unitKey, product: p, quantity: 1, unitPrice: toNum(p.marked_price), barcode: code, barcodeSource: source }]);
      setLastScanned(unitKey);
      return { tone: "success", title: `${p.name} added` };
    }

    // Roadmap 131: no selling price yet — open it so the price is typed (never added at 0).
    if (p.marked_price == null) {
      setScan(false);
      open(p, ownBarcode ? { code, source } : undefined);
      return { tone: "info", title: `${p.name} has no price yet — enter the selling price` };
    }
    const already = lines.filter((l) => l.product.id === p.id).reduce((a, l) => a + l.quantity, 0);
    if (p.available - already <= 0 && !s.stock.allow_negative) {
      return { tone: "error", title: `${p.name} — out of stock at ${branch?.name}`, detail: where };
    }
    // The product barcode clears it at the counter (Require barcode clearance).
    // A typed product barcode still finds the product, but clears it only where typing is allowed.
    const cleared = ownBarcode && !(source === "manual" && !typingAllowed && s.sales.require_barcode_clearance) ? code : undefined;
    // Roadmap 207: counted by barcode here — every unit is sold under the barcode it carries, so a code that cannot be
    // used (typed where typing is off) adds nothing rather than a line under no barcode.
    if ((r.barcode_stock?.counted || p.barcode_counted) && !cleared) {
      return ownBarcode
        ? { tone: "error", title: translate(TYPING_OFF) }
        : { tone: "error", title: translate("Scan the barcode"), detail: translate("This product's stock is kept per barcode at this branch — scan the barcode of each unit sold.") };
    }
    // Roadmap 206: a shared barcode sells only its own units here (plus units not assigned to any barcode), never
    // another barcode's units, even when the product has stock under other barcodes.
    const barcodeAvailable = cleared ? r.barcode_stock?.available : undefined;
    if (barcodeAvailable != null && !s.stock.allow_negative) {
      const forCode = lines.filter((l) => l.product.id === p.id && l.barcode === code).reduce((a, l) => a + l.quantity, 0);
      if (forCode + 1 > barcodeAvailable) {
        // Roadmap 207: the limit itself is the title, so it shows on every screen size.
        return { tone: "error", title: barcodeOnly(barcodeAvailable), detail: `${translate("Insufficient stock for this barcode")} · ${code}` };
      }
    }
    // Quantity entry locked at the till: the server takes one unit per line, so each scan is its own line. Roadmap 206:
    // one line per barcode (the cart groups them under the product).
    const same = qtyLockedAtTill ? undefined : lines.find((l) => l.product.id === p.id && !l.product.track_items && l.unitPrice === toNum(p.marked_price) && !l.saleDate && (l.barcode ?? undefined) === cleared);
    const lineKey = same?.key ?? newRef();
    changeLines((all) =>
      same
        ? all.map((l) => (l.key === same.key ? { ...l, quantity: l.quantity + 1, barcode: l.barcode ?? cleared, barcodeSource: l.barcode ? l.barcodeSource : cleared ? source : undefined, barcodeAvailable: cleared ? barcodeAvailable : l.barcodeAvailable } : l))
        : [...all, { key: lineKey, product: p, quantity: 1, unitPrice: toNum(p.marked_price), barcode: cleared, barcodeSource: cleared ? source : undefined, barcodeAvailable }],
    );
    setLastScanned(lineKey);
    return { tone: "success", title: `${p.name} added · Qty ${already + 1}` };
  };

  const save = (line: Omit<CartLine, "key"> & { key?: string }) => {
    setCart((c) => {
      const rest = c.lines.filter((l) => l.key !== line.key);
      // Merge identical untracked lines at the same price — and the same barcode (roadmap 207: each barcode is its own
      // line, capped at that barcode's units).
      const same = !line.product.track_items && !line.key
        ? rest.find((l) => l.product.id === line.product.id && l.unitPrice === line.unitPrice && (l.saleDate ?? "") === (line.saleDate ?? "") && (l.barcode ?? "") === (line.barcode ?? ""))
        : undefined;
      if (same) return { ...c, lines: rest.map((l) => (l === same ? { ...l, quantity: l.quantity + line.quantity, barcodeAvailable: line.barcodeAvailable ?? l.barcodeAvailable } : l)) };
      return { ...c, lines: [...rest, { ...line, key: line.key || newRef() }] };
    });
    setSelected(null);
    setEditing(null);
    toast.success(`${line.product.name} added`, { duration: 1200 });
  };

  const savedOffline = (q: QueuedSale) => {
    setCartRaw({ lines: [], ref: newRef() });
    setCartOpen(false);
    setQueued(q);
  };
  const finished = (sale: SaleDetail) => {
    setWaiting(false);
    setCartRaw({ lines: [], ref: newRef() });
    setCartOpen(false);
    setDone(sale);
    qc.invalidateQueries({ queryKey: ["pos-products"] });
    qc.invalidateQueries({ queryKey: ["dashboard"] });
  };


  const cartPanel = (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">{translate("Cart")} <span className="num text-muted-foreground">· {count(t.units)}</span></h2>
        {cart.lines.length > 0 && (
          <Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => setCart({ lines: [], ref: newRef() })}>
            <Trash2 /> {translate("Clear")}
          </Button>
        )}
      </div>
      {cart.lines.length === 0 ? (
        <EmptyState icon={ShoppingCart} title="Cart is empty" hint="Search or scan products to add them." />
      ) : (
        <>
          <CartLines lines={cart.lines} saleDate={saleDate} qtyLocked={qtyLockedAtTill} lineMax={lineMax} onQuantity={setLineQuantity} onEdit={(l) => { setEditing(l); setSelected(l.product); }} onRemove={(key) => setCart((c) => ({ ...c, lines: c.lines.filter((l) => l.key !== key) }))} />
          <Checkout lines={cart.lines} onDone={finished} onQueued={savedOffline} clientRef={cart.ref} ownerId={cart.owner?.id} onWaiting={setWaiting}
            saleDate={saleDate < today ? saleDate : undefined} />
        </>
      )}
    </div>
  );

  return (
    <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_400px] lg:gap-6 2xl:grid-cols-[minmax(0,1fr)_460px]">
      <div className="min-w-0">
        <PageHeader
          mark={brand}
          eyebrow={branch?.name}
          title="Record Sale"
          actions={<Button variant="ink" onClick={() => setScan(true)}><ScanLine /> {translate("Scan")}</Button>}
        />
        {snapshotAt && (
          <div className="mb-3 flex items-start gap-2 rounded-xl bg-warning/10 p-3 text-sm text-warning">
            <CloudOff className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{translate("Offline — stock as of")} {new Date(snapshotAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}. {translate("Cash sales are saved on this device.")}</span>
          </div>
        )}
        {!openNow && branch?.hours && (
          <div className={cn("mb-3 flex items-start gap-2 rounded-xl p-3 text-sm", blocked ? "bg-destructive/10 text-destructive" : "bg-warning/10 text-warning")}>
            <Clock className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              {blocked ? translate("Closed — sales are blocked outside trading hours.") : translate("Outside trading hours.")} {hoursLabel(branch.hours)}
            </span>
          </div>
        )}
        {/* The Sale Owner stays with the cart until the sale completes (roadmap 62). */}
        <div className="mb-2 flex gap-2">
          <SaleOwnerBar className="mb-0 min-w-0 flex-1" owner={cart.owner ?? null} onChange={(o) => setCart((c) => ({ ...c, owner: o }))} />
          <SaleDateBar value={saleDate} today={today} editable={can("sales.backdate")}
            onChange={(d) => setCart((c) => ({ ...c, saleDate: d < today ? d : undefined }))} />
        </div>
        <div className="sticky top-14 z-20 -mx-3.5 space-y-2 bg-background/90 px-3.5 pb-3 pt-1 backdrop-blur-sm md:-mx-6 md:px-6 lg:static lg:mx-0 lg:bg-transparent lg:px-0 lg:backdrop-blur-none">
          <div onKeyDownCapture={searchTiming.onKeyDown} onPasteCapture={searchTiming.onPaste}>
          <SearchInput value={q} onChange={setQ} placeholder="Search name, nickname, code or barcode" autoFocus={desktop}
            onEnter={s.stock.barcode_requirement === "disabled" ? undefined : (code) => {
              // Roadmap 98: Enter with a barcode (handheld scanner or typed) adds it like a camera scan; anything else
              // simply stays as the search. Roadmap 137: the key timing tells a handheld scanner from typing.
              // Roadmap 153: a handheld scan clears the box at once and scans run in order, so quick repeats all count.
              const source = searchTiming.source(code);
              const scanner = source === "scanner";
              const now = Date.now();
              if (scanner && code === lastSearchScan.current.code && now - lastSearchScan.current.at < DOUBLE_READ_MS) { setQ(""); return; }
              if (scanner) { lastSearchScan.current = { code, at: now }; setQ(""); }
              searchChain.current = searchChain.current.then(async () => {
                const r = await onScan(code, source);
                const notFound = r.tone === "error" && /not found/i.test(r.title);
                // A typed word that is no barcode is simply a search: no error sound for it.
                if (scanner || !notFound) scanFeedback(outcomeSound(r.tone));
                if (r.tone === "success") { toast.success(r.title, { duration: 1200 }); setQ(""); }
                else if (r.tone === "warning") toast.warning(translate(r.title));
                else if (notFound) { if (scanner) { setQ(code); toast.error(r.title); } }
                else if (r.tone === "error") toast.error(r.title);
              });
            }} />
          </div>
          {categories.length > 1 && (
            // Roadmap 117: a warm-cream strip, one scrollable row, arrows where categories are hidden, the chosen one in view.
            <div className="rounded-xl bg-strip px-1.5 py-1.5">
              <ScrollRow active={category} bleed={false} arrowsOnPhones label={translate("Categories")}>
                <Chip active={!category} onClick={() => setCategory(null)}>{translate("All")}</Chip>
                {categories.map((c) => <Chip key={c} active={category === c} onClick={() => setCategory(c)}>{c}</Chip>)}
              </ScrollRow>
            </div>
          )}
        </div>

        {products.isLoading ? (
          <Loading />
        ) : visible.length === 0 ? (
          <div className="surface"><EmptyState icon={PackageSearch} title={term ? "No matching products" : "No products with stock here"} hint="Receive stock or check another branch." /></div>
        ) : (
          <ProductGrid products={visible} display={s.sales.pos ?? DEFAULT_POS} inCart={inCart} onOpen={open} lowThreshold={s.stock.low_stock_threshold}
            badge={s.sales.top_selling?.enabled ? (p) => <RankStars product={p} settings={s.sales.top_selling} /> : undefined} />
        )}
      </div>

      {/* Desktop: always-visible cart */}
      <aside className="hidden lg:block">
        <div className="surface card-body sticky top-24 max-h-[calc(100vh-7rem)] overflow-y-auto">{cartPanel}</div>
      </aside>

      {/* Phones & tablets: floating cart bar */}
      {cart.lines.length > 0 && !desktop && (
        <button onClick={() => setCartOpen(true)} className="fixed inset-x-4 bottom-above-nav mb-3 z-30 flex items-center gap-3 rounded-2xl bg-foreground px-4 py-3.5 text-background shadow-lift animate-fade-up md:inset-x-6 lg:hidden">
          <span className="relative">
            <ShoppingCart className="h-5 w-5" />
            <span className="num absolute -inset-e-2.5 -top-2.5 rounded-full bg-primary px-1.5 text-[10px] font-bold text-primary-foreground">{t.units}</span>
          </span>
          <span className="flex-1 text-start font-medium">{translate("View cart & checkout")}</span>
          <span className="num font-semibold">{money(t.net)}</span>
        </button>
      )}
      {desktop && cart.lines.length > 0 && (
        <button onClick={() => setCartOpen(true)} className="fixed bottom-6 inset-e-6 z-30 flex items-center gap-2 rounded-full bg-foreground px-5 py-3 text-background shadow-lift lg:hidden">
          <ShoppingCart className="h-5 w-5" /> <span className="num">{t.units} · {money(t.net)}</span>
        </button>
      )}
      <Drawer open={cartOpen} onOpenChange={setCartOpen}>
        <DrawerContent className="max-h-[94vh]">
          <DrawerHeader className="sr-only"><DrawerTitle>{translate("Cart")}</DrawerTitle><DrawerDescription>{translate("Review items and take payment")}</DrawerDescription></DrawerHeader>
          <div className="overflow-y-auto px-4 pb-8 pt-2">{cartPanel}</div>
        </DrawerContent>
      </Drawer>

      <ItemSheet
        product={selected}
        editing={editing}
        initialBarcode={prefillBarcode}
        saleDate={saleDate}
        today={today}
        onClose={() => { setSelected(null); setEditing(null); setPrefillBarcode(undefined); }}
        onSave={save}
        takenBarcodes={takenBarcodes}
        inCart={(barcode) => {
          const others = cart.lines.filter((l) => l.product.id === selected?.id && l.key !== editing?.key);
          return { product: others.reduce((a, l) => a + l.quantity, 0), barcode: barcode ? others.filter((l) => l.barcode === barcode).reduce((a, l) => a + l.quantity, 0) : 0 };
        }}
      />
      <BarcodeScanner open={scan} onOpenChange={setScan} onDetected={onScan} title="Scan to sell" continuous context="sale"
        session={{ lines: scanLines, activeKey: lastScanned, onSet: qtyLockedAtTill ? undefined : setLineQuantity, onRemove: removeLine }} />

      <ResponsiveDialog
        open={!!queued}
        onOpenChange={(o) => !o && setQueued(null)}
        title="Saved offline"
        footer={<Button className="w-full md:w-auto" onClick={() => setQueued(null)}>{translate("New sale")}</Button>}
      >
        {queued && (
          <div className="space-y-3 py-2 text-center">
            <CloudOff className="mx-auto h-14 w-14 text-warning" />
            <p className="num text-3xl font-bold">{money(queued.total)}</p>
            <p className="text-sm text-muted-foreground">
              {translate("Kept on this device and sent automatically when the connection is back. The receipt number is given then.")}
            </p>
            <p className="num text-xs text-muted-foreground">{translate("Ref")} {queued.client_ref.slice(0, 8).toUpperCase()}</p>
          </div>
        )}
      </ResponsiveDialog>
      <ResponsiveDialog
        open={!!done}
        onOpenChange={(o) => !o && setDone(null)}
        title="Sale complete"
        footer={
          <div className="grid w-full grid-cols-2 gap-2 md:flex md:w-auto">
            <Button variant="outline" onClick={() => navigate(`/sales/${done?.sale.id}`)}><Printer /> {translate("Open sale")}</Button>
            <Button onClick={() => setDone(null)}>{translate("New sale")}</Button>
          </div>
        }
      >
        {done && (
          <div className="space-y-3 py-1">
            <div className="flex items-center justify-center gap-2">
              <CheckCircle2 className="h-7 w-7 text-success animate-pop" />
              <p className="num text-2xl font-bold">{money(done.sale.total)}</p>
            </div>
            {done.sale.points_earned > 0 && <p className="mx-auto w-fit rounded-full bg-points/15 px-3 py-1 text-sm font-semibold text-points">🌼 +{done.sale.points_earned} {translate("Loyalty Points")}</p>}
            {/* The issued receipt, ready to print or share (roadmap 65). */}
            <ReceiptPanel saleId={done.sale.id} zoom={1.3} compact />
          </div>
        )}
      </ResponsiveDialog>
    </div>
  );
}
