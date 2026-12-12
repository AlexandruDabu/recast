"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";
import { Bot, BrainCircuit, Clapperboard, Copy, FileSignature, Handshake, Loader2, Send, Sparkles, User, XCircle } from "lucide-react";
import { Frame, SectionLabel } from "@/components/hack/frame";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import { money, SAMPLE_DEAL, type Deal, type DealLimits, type DealMessage, type ScanReport, type Terms } from "@/lib/growth";
import { cn } from "@/lib/utils";

const CURRENCIES = ["EUR", "RON", "USD"];

const brandFromBrief = (brief: string) => {
  const head = brief.split(/[:,.–-]/)[0].trim();
  return head && head.length <= 24 ? head : "";
};

export function NegotiatorView() {
  const router = useRouter();
  const search = useSearchParams();
  const scanId = search.get("scan");
  const dealId = search.get("deal");

  const [scan, setScan] = useState<ScanReport | null>(null);
  const [creator, setCreator] = useState(() => search.get("creator") ?? "");
  const [brief, setBrief] = useState(() => search.get("brief") ?? "");
  const [brand, setBrand] = useState(() => search.get("brand") ?? brandFromBrief(search.get("brief") ?? ""));
  const [limits, setLimits] = useState<DealLimits>({
    currency: "EUR",
    targetFee: 3000,
    maxFee: 4500,
    deliverables: ["1 YouTube integration (60–90s)", "1 TikTok / Reel cut-down"],
    usageMonths: 6,
    recastReuse: true,
    maxRoyaltyPct: 15,
  });

  const [deal, setDeal] = useState<Deal | null>(null);
  const [sample, setSample] = useState(false);
  const [busy, setBusy] = useState<null | "start" | "reply" | "simulate">(null);
  const [reply, setReply] = useState("");
  const [recent, setRecent] = useState<Deal[]>([]);

  useEffect(() => {
    api.deals().then(setRecent, () => setRecent([]));
  }, []);

  // prefill from a scan
  useEffect(() => {
    if (!scanId) return;
    let off = false;
    api.scanReport(scanId).then(
      (r) => {
        if (off) return;
        setScan(r);
        setCreator(r.name || r.handle);
        setBrief(r.brief);
        setBrand((b) => b || brandFromBrief(r.brief));
        if (r.rate) {
          const rate = r.rate;
          setLimits((l) => ({ ...l, currency: rate.currency, targetFee: Math.round(rate.low), maxFee: Math.round(rate.high) }));
        }
      },
      () => {},
    );
    return () => {
      off = true;
    };
  }, [scanId]);

  // open an existing deal
  useEffect(() => {
    if (!dealId) return;
    let off = false;
    const isSample = dealId === "sample";
    (isSample ? Promise.resolve(SAMPLE_DEAL) : api.deal(dealId)).then(
      (d) => {
        if (off) return;
        setDeal(d);
        setSample(isSample);
        setCreator(d.creator);
        setBrand(d.brand);
        setBrief(d.brief);
        setLimits(d.limits);
      },
      () => {},
    );
    return () => {
      off = true;
    };
  }, [dealId]);

  const offline = (e: unknown) => e instanceof ApiError && (!e.status || e.status === 404);

  const start = async () => {
    if (!creator.trim() || !brand.trim()) {
      toast.error("Who's the creator, and who's the brand?");
      return;
    }
    if (limits.targetFee > limits.maxFee) {
      toast.error("Target fee is above your hard cap.");
      return;
    }
    setBusy("start");
    try {
      const d = await api.createDeal({ scanId: scan?.id ?? null, creator: creator.trim(), brand: brand.trim(), brief: brief.trim(), limits });
      setDeal(d);
      setSample(false);
      setRecent((xs) => [d, ...xs.filter((x) => x.id !== d.id)]);
      router.replace(`/negotiator?deal=${d.id}`, { scroll: false });
    } catch (e) {
      if (offline(e)) {
        toast("Negotiator backend offline: showing a sample deal");
        setDeal(SAMPLE_DEAL);
        setSample(true);
      } else toast.error(e instanceof Error ? e.message : "could not start");
    } finally {
      setBusy(null);
    }
  };

  const act = async (kind: "reply" | "simulate") => {
    if (!deal || sample) return;
    if (kind === "reply" && !reply.trim()) return;
    setBusy(kind);
    try {
      const d = kind === "reply" ? await api.dealReply(deal.id, reply.trim()) : await api.dealSimulate(deal.id);
      setDeal(d);
      if (kind === "reply") setReply("");
      if (d.status === "agreed") toast.success("Deal agreed: license drafted");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "agent failed");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="mx-auto w-full max-w-[1600px] px-4 py-8 md:px-6">
      <div className="mb-6">
        <div className="label-mono text-primary">step 03 · negotiate</div>
        <h1 className="mt-1 font-mono text-3xl font-semibold tracking-tight">Negotiator</h1>
        <p className="mt-2 max-w-2xl text-[14px] text-muted-foreground">
          An agent that negotiates for the brand, inside limits you set. It writes the outreach, answers counter-offers and trades fee for Recast
          royalties. Drafts only: nothing is ever sent.
        </p>
      </div>

      <div className="grid gap-4 xl:grid-cols-[340px_minmax(0,1fr)_330px]">
        {/* SETUP */}
        <div className="space-y-4">
          <Frame index="01" label="mandate">
            <form
              className="space-y-3.5 p-4"
              onSubmit={(e) => {
                e.preventDefault();
                start();
              }}
            >
              {scan && (
                <div className="flex items-center justify-between rounded-[4px] border border-primary/30 bg-primary/5 px-2.5 py-1.5 font-mono text-[11px]">
                  <span className="text-muted-foreground">from scan</span>
                  <Link href={`/scanner?mode=scan&id=${scan.id}`} className="text-primary hover:underline">
                    {scan.name || scan.handle} · fit {scan.score}
                  </Link>
                </div>
              )}
              <div className="grid grid-cols-2 gap-2">
                <Field label="creator">
                  <Input value={creator} onChange={(e) => setCreator(e.target.value)} placeholder="@creator" className="font-mono text-[12.5px]" />
                </Field>
                <Field label="brand">
                  <Input value={brand} onChange={(e) => setBrand(e.target.value)} placeholder="AURUM" className="font-mono text-[12.5px]" />
                </Field>
              </div>
              <Field label="brief">
                <Textarea value={brief} onChange={(e) => setBrief(e.target.value)} rows={3} className="resize-none text-[12.5px]" />
              </Field>
              <div className="flex gap-1">
                {CURRENCIES.map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => setLimits((l) => ({ ...l, currency: c }))}
                    className={cn(
                      "rounded-[3px] border px-2 py-0.5 font-mono text-[10.5px]",
                      limits.currency === c ? "border-primary/60 bg-primary/10 text-primary" : "border-border text-muted-foreground",
                    )}
                  >
                    {c}
                  </button>
                ))}
              </div>
              <div className="grid grid-cols-2 gap-2">
                <Field label="target fee">
                  <NumberInput value={limits.targetFee} onChange={(v) => setLimits((l) => ({ ...l, targetFee: v }))} />
                </Field>
                <Field label="hard cap" tone="text-ember">
                  <NumberInput value={limits.maxFee} onChange={(v) => setLimits((l) => ({ ...l, maxFee: v }))} />
                </Field>
              </div>
              <Field label="deliverables (one per line)">
                <Textarea
                  value={limits.deliverables.join("\n")}
                  onChange={(e) => setLimits((l) => ({ ...l, deliverables: e.target.value.split("\n") }))}
                  rows={2}
                  className="resize-none font-mono text-[11.5px]"
                />
              </Field>
              <div className="grid grid-cols-2 gap-2">
                <Field label="usage (months)">
                  <NumberInput value={limits.usageMonths} onChange={(v) => setLimits((l) => ({ ...l, usageMonths: v }))} />
                </Field>
                <Field label="max royalty %">
                  <NumberInput
                    value={limits.maxRoyaltyPct}
                    disabled={!limits.recastReuse}
                    onChange={(v) => setLimits((l) => ({ ...l, maxRoyaltyPct: v }))}
                  />
                </Field>
              </div>
              <label className="flex items-center justify-between gap-3 rounded-[4px] border border-border px-3 py-2">
                <span>
                  <span className="block font-mono text-[11.5px]">Recast reuse rights</span>
                  <span className="block text-[11px] text-muted-foreground">creator earns a royalty per re-sponsor</span>
                </span>
                <Switch checked={limits.recastReuse} onCheckedChange={(v) => setLimits((l) => ({ ...l, recastReuse: v }))} />
              </label>
              <button
                type="submit"
                disabled={busy === "start"}
                className="flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary font-mono text-[12px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110 disabled:opacity-50 box-glow"
              >
                {busy === "start" ? <Loader2 className="size-4 animate-spin" /> : <Handshake className="size-4" />}
                {busy === "start" ? "drafting outreach" : deal ? "new negotiation" : "start negotiation"}
              </button>
            </form>
          </Frame>

          {recent.length > 0 && (
            <Frame index="04" label="deals" bodyClassName="divide-y divide-border">
              {recent.slice(0, 6).map((d) => (
                <Link
                  key={d.id}
                  href={`/negotiator?deal=${d.id}`}
                  scroll={false}
                  className={cn("flex items-center gap-3 px-4 py-2.5 hover:bg-muted/50", deal?.id === d.id && "bg-primary/5")}
                >
                  <StatusDot status={d.status} />
                  <span className="min-w-0 flex-1 truncate font-mono text-[12px]">
                    {d.brand} × {d.creator}
                  </span>
                  <span className="font-mono text-[11px] text-muted-foreground tabular-nums">{money(d.terms.fee, d.terms.currency)}</span>
                </Link>
              ))}
            </Frame>
          )}
        </div>

        {/* THREAD */}
        <Frame
          index="02"
          label="deal room"
          bodyClassName="flex min-h-[640px] flex-col"
          actions={
            deal ? (
              <div className="flex items-center gap-2">
                {sample && (
                  <span className="label-mono rounded-[2px] border border-amber/40 px-1.5 text-[9px] text-amber/90">sample</span>
                )}
                <span className="label-mono flex items-center gap-1.5 text-[10px]">
                  <StatusDot status={deal.status} /> {deal.status}
                </span>
              </div>
            ) : null
          }
        >
          {!deal ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-center">
              <Handshake className="size-10 text-primary/40" />
              <p className="max-w-sm text-[13px] text-muted-foreground">
                Set the mandate and start. The agent drafts the outreach email; you play the creator, or let the simulator answer as their manager.
              </p>
            </div>
          ) : (
            <Thread deal={deal} busy={busy} />
          )}
          {deal && deal.status === "open" && !sample && (
            <div className="border-t border-border p-3">
              <Textarea
                value={reply}
                onChange={(e) => setReply(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) act("reply");
                }}
                rows={2}
                placeholder={`Reply as ${deal.creator}: paste their email or type a counter-offer…`}
                className="resize-none text-[13px]"
              />
              <div className="mt-2 flex items-center justify-between gap-2">
                <button
                  type="button"
                  disabled={!!busy}
                  onClick={() => act("simulate")}
                  className="label-mono inline-flex items-center gap-1.5 rounded-sm border border-violet/50 px-3 py-1.5 text-[10px] text-violet hover:bg-violet/10 disabled:opacity-50"
                >
                  {busy === "simulate" ? <Loader2 className="size-3 animate-spin" /> : <Sparkles className="size-3" />}
                  simulate creator reply
                </button>
                <button
                  type="button"
                  disabled={!!busy || !reply.trim()}
                  onClick={() => act("reply")}
                  className="label-mono inline-flex items-center gap-1.5 rounded-sm bg-primary px-3 py-1.5 text-[10px] text-primary-foreground hover:brightness-110 disabled:opacity-50"
                >
                  {busy === "reply" ? <Loader2 className="size-3 animate-spin" /> : <Send className="size-3" />}
                  send as creator <span className="opacity-60">⌘↵</span>
                </button>
              </div>
            </div>
          )}
        </Frame>

        {/* TERMS */}
        <div className="space-y-4">
          <Frame index="03" label="on the table">
            <TermsPanel deal={deal} limits={deal?.limits ?? limits} />
          </Frame>
          {deal?.license && <LicenseCard deal={deal} />}
          {deal?.status === "walked" && (
            <div className="flex items-start gap-2 rounded-md border border-ember/40 bg-ember/10 p-3 text-[12.5px] text-ember">
              <XCircle className="mt-0.5 size-4 shrink-0" />
              The agent walked away: the creator&apos;s ask stayed above your hard cap.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function Thread({ deal, busy, sender }: { deal: Deal; busy: string | null; sender?: string }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [deal.messages.length, busy]);
  return (
    <div className="max-h-[720px] flex-1 space-y-4 overflow-y-auto p-4">
      {deal.messages.map((m, i) => (
        <MessageCard key={m.id} m={m} deal={deal} sender={sender} prev={deal.messages.slice(0, i).findLast((x) => x.from === "agent" && x.terms)?.terms} />
      ))}
      {busy && busy !== "start" && (
        <div className="flex items-center gap-2 font-mono text-[11.5px] text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin text-primary" />
          {busy === "simulate" ? "creator is typing… then we answer" : busy === "data" ? "reading their audience data, pricing the offer…" : "drafting the answer…"}
        </div>
      )}
      <div ref={end} />
    </div>
  );
}

export function MessageCard({ m, deal, prev, sender }: { m: DealMessage; deal: Deal; prev?: Terms; sender?: string }) {
  const [why, setWhy] = useState(false);
  const agent = m.from === "agent";
  return (
    <div className={cn("max-w-[88%] rounded-md border", agent ? "border-border bg-panel/80" : "ml-auto border-violet/40 bg-violet/[0.06]")}>
      <div className="flex items-center gap-2 border-b border-border/70 px-3.5 py-2 font-mono text-[10.5px] text-muted-foreground">
        {agent ? <Bot className="size-3.5 text-primary" /> : <User className="size-3.5 text-violet" />}
        <span className={agent ? "text-primary" : "text-violet"}>{agent ? (sender ?? `${deal.brand} agent`) : deal.creator}</span>
        <span className="text-muted-foreground/50">→</span>
        <span>{agent ? deal.creator : `${deal.brand}`}</span>
        {m.simulated && <span className="rounded-[2px] border border-violet/40 px-1 text-[9px] text-violet/90 uppercase">simulated</span>}
        <span className="ml-auto">{new Date(m.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
      </div>
      <div className="px-3.5 py-3">
        {m.subject && <div className="mb-2 font-mono text-[12.5px] font-semibold">{m.subject}</div>}
        <p className="text-[13.5px] leading-relaxed whitespace-pre-wrap text-foreground/90">{m.text}</p>
        {m.terms && <TermChips t={m.terms} prev={prev} />}
        {agent && m.note && (
          <div className="mt-3">
            <button
              type="button"
              onClick={() => setWhy((w) => !w)}
              className="label-mono inline-flex items-center gap-1.5 text-[9.5px] text-muted-foreground hover:text-primary"
            >
              <BrainCircuit className="size-3" /> {why ? "hide" : "why"} · agent&apos;s private reasoning
            </button>
            {why && (
              <p className="mt-2 border-l-2 border-primary/40 pl-3 font-mono text-[11.5px] leading-relaxed text-muted-foreground">{m.note}</p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export function TermChips({ t, prev }: { t: Terms; prev?: Terms }) {
  const delta = prev ? t.fee - prev.fee : 0;
  const chip = "rounded-[3px] border border-border bg-background/50 px-2 py-0.5 font-mono text-[10.5px]";
  return (
    <div className="mt-3 flex flex-wrap gap-1.5">
      <span className={cn(chip, "border-primary/40 text-primary")}>
        {money(t.fee, t.currency)}
        {delta !== 0 && (
          <span className="ml-1 text-muted-foreground">
            ({delta > 0 ? "+" : ""}
            {money(delta, t.currency)})
          </span>
        )}
      </span>
      <span className={chip}>{t.usageMonths} mo usage</span>
      {t.recastReuse && <span className={cn(chip, "border-cyan/40 text-cyan")}>recast reuse · {t.royaltyPct}% royalty</span>}
      {t.exclusivityDays > 0 && <span className={chip}>{t.exclusivityDays}d exclusivity</span>}
    </div>
  );
}

function TermsPanel({ deal, limits }: { deal: Deal | null; limits: DealLimits }) {
  const t = deal?.terms;
  const lastAsk = deal?.messages.findLast((m) => m.from === "creator" && m.terms)?.terms;
  const scale = Math.max(limits.maxFee, lastAsk?.fee ?? 0) * 1.2 || 1;
  const pos = (v: number) => `${Math.min(100, (v / scale) * 100)}%`;
  const offers = deal?.messages.filter((m) => m.from === "agent" && m.terms).map((m) => m.terms!.fee) ?? [];
  return (
    <div className="space-y-5 p-4">
      <div>
        <div className="flex items-baseline justify-between">
          <span className="label-mono text-[10px] text-muted-foreground">current offer</span>
          <span className="font-mono text-2xl font-semibold text-primary text-glow">{t ? money(t.fee, t.currency) : "—"}</span>
        </div>
        <div className="relative mt-4 mb-6 h-2 rounded-full bg-muted">
          <div className="absolute inset-y-0 left-0 rounded-full bg-primary/40" style={{ width: pos(t?.fee ?? 0) }} />
          <Marker at={pos(limits.targetFee)} label="target" className="bg-cyan text-cyan" />
          <Marker at={pos(limits.maxFee)} label="hard cap" className="bg-ember text-ember" />
          {lastAsk && <Marker at={pos(lastAsk.fee)} label="ask" className="bg-violet text-violet" top />}
          {t && <span className="absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary shadow-[0_0_10px_var(--signal)]" style={{ left: pos(t.fee) }} />}
        </div>
      </div>
      <dl className="space-y-2 font-mono text-[11.5px]">
        <Row k="deliverables" v={(t?.deliverables ?? limits.deliverables).filter(Boolean).join(" · ")} />
        <Row k="usage" v={`${t?.usageMonths ?? limits.usageMonths} months`} />
        <Row
          k="recast reuse"
          v={
            (t?.recastReuse ?? limits.recastReuse)
              ? `yes · ${t ? `${t.royaltyPct}%` : "≤" + limits.maxRoyaltyPct + "%"} royalty`
              : "no"
          }
          tone={(t?.recastReuse ?? limits.recastReuse) ? "text-cyan" : undefined}
        />
        {t && <Row k="exclusivity" v={t.exclusivityDays ? `${t.exclusivityDays} days` : "none"} />}
      </dl>
      {offers.length > 1 && (
        <div>
          <SectionLabel>offer history</SectionLabel>
          <div className="mt-2 flex flex-wrap gap-1.5 font-mono text-[10.5px] text-muted-foreground">
            {offers.map((f, i) => (
              <span key={i}>
                {i > 0 && <span className="mr-1.5 text-muted-foreground/40">→</span>}
                <span className={i === offers.length - 1 ? "text-primary" : ""}>{money(f, limits.currency)}</span>
              </span>
            ))}
          </div>
        </div>
      )}
      <p className="text-[11px] leading-relaxed text-muted-foreground/80">
        The hard cap is enforced in code, not just in the prompt: the agent cannot offer above {money(limits.maxFee, limits.currency)}
        {limits.recastReuse ? ` or a royalty above ${limits.maxRoyaltyPct}%` : ""}.
      </p>
    </div>
  );
}

function LicenseCard({ deal }: { deal: Deal }) {
  const l = deal.license!;
  const text = [
    `LICENSE: ${l.brand} × ${l.creator}`,
    `fee: ${money(l.terms.fee, l.terms.currency)}`,
    `deliverables: ${l.terms.deliverables.join("; ")}`,
    `usage: ${l.terms.usageMonths} months`,
    `recast reuse: ${l.terms.recastReuse ? `yes, ${l.terms.royaltyPct}% royalty per reuse` : "no"}`,
    `exclusivity: ${l.terms.exclusivityDays} days`,
    ...l.approvals.map((a) => `· ${a}`),
    `agreed: ${new Date(l.signedAt).toLocaleString()}`,
  ].join("\n");
  return (
    <div className="rounded-md border border-primary/50 bg-primary/[0.06] p-4 box-glow">
      <div className="label-mono flex items-center gap-2 text-primary">
        <FileSignature className="size-3.5" /> license drafted
      </div>
      <div className="mt-2 font-mono text-[22px] font-semibold">{money(l.terms.fee, l.terms.currency)}</div>
      <div className="font-mono text-[11px] text-muted-foreground">
        {l.terms.usageMonths} mo usage{l.terms.recastReuse ? ` · ${l.terms.royaltyPct}% royalty per recast` : ""}
      </div>
      <ul className="mt-3 space-y-1 text-[12px] text-foreground/85">
        {l.approvals.map((a) => (
          <li key={a} className="flex gap-2">
            <span className="text-primary">✓</span>
            {a}
          </li>
        ))}
      </ul>
      <div className="mt-4 flex gap-2">
        {l.terms.recastReuse && (
          <Link
            href="/studio/selly-outro"
            className="label-mono inline-flex items-center gap-1.5 rounded-sm bg-primary px-3 py-1.5 text-[10px] text-primary-foreground hover:brightness-110"
          >
            <Clapperboard className="size-3" /> recast their video
          </Link>
        )}
        <button
          type="button"
          onClick={() => navigator.clipboard.writeText(text).then(() => toast.success("License copied"))}
          className="label-mono inline-flex items-center gap-1.5 rounded-sm border border-border px-3 py-1.5 text-[10px] hover:bg-muted"
        >
          <Copy className="size-3" /> copy
        </button>
      </div>
      <p className="mt-3 text-[10.5px] text-muted-foreground/70">Draft for review, not a signed contract.</p>
    </div>
  );
}

function Field({ label, tone, children }: { label: string; tone?: string; children: React.ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className={cn("label-mono text-[9.5px] text-muted-foreground", tone)}>{label}</span>
      {children}
    </label>
  );
}

function NumberInput({ value, onChange, disabled }: { value: number; onChange: (v: number) => void; disabled?: boolean }) {
  return (
    <Input
      type="number"
      min={0}
      value={Number.isFinite(value) ? value : 0}
      disabled={disabled}
      onChange={(e) => onChange(Number(e.target.value) || 0)}
      className="font-mono text-[12.5px] tabular-nums"
    />
  );
}

function Row({ k, v, tone }: { k: string; v: string; tone?: string }) {
  return (
    <div className="grid grid-cols-[96px_minmax(0,1fr)] gap-2">
      <dt className="text-muted-foreground">{k}</dt>
      <dd className={cn("text-foreground/90", tone)}>{v}</dd>
    </div>
  );
}

function Marker({ at, label, className, top }: { at: string; label: string; className: string; top?: boolean }) {
  return (
    <span className="absolute inset-y-[-4px] w-px" style={{ left: at }}>
      <span className={cn("absolute inset-0 w-px", className.split(" ")[0])} />
      <span
        className={cn(
          "absolute left-1/2 -translate-x-1/2 font-mono text-[9px] whitespace-nowrap uppercase",
          top ? "-top-4" : "top-4",
          className.split(" ")[1],
        )}
      >
        {label}
      </span>
    </span>
  );
}

export function StatusDot({ status }: { status: Deal["status"] }) {
  return (
    <span
      className={cn(
        "size-2 shrink-0 rounded-full",
        status === "agreed" ? "bg-primary shadow-[0_0_6px_var(--signal)]" : status === "walked" ? "bg-ember" : "animate-pulse-dot bg-amber",
      )}
    />
  );
}
