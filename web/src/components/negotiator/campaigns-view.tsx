"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";
import {
  Calculator,
  Compass,
  EyeOff,
  Loader2,
  Megaphone,
  Pause,
  Play,
  Plus,
  Send,
  Settings2,
  ShieldCheck,
  Sparkles,
  Users,
  Wallet,
} from "lucide-react";
import { Frame, SectionLabel } from "@/components/hack/frame";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { NegotiatorView, TermChips, Thread } from "@/components/negotiator/negotiator-view";
import { api, ApiError } from "@/lib/api";
import {
  compact,
  money,
  SAMPLE_CAMPAIGN,
  SAMPLE_CAMPAIGN_DEALS,
  STAGES,
  type Campaign,
  type CampaignApproach,
  type CampaignInput,
  type Deal,
  type Demographics,
  type InternalNote,
  type Platform,
} from "@/lib/growth";
import { useShortlist } from "@/lib/shortlist";
import { cn } from "@/lib/utils";

type Busy = null | "create" | "save" | "add" | "reply" | "simulate" | "data";

const APPROACHES: Record<CampaignApproach, { title: string; line: string }> = {
  discovery: {
    title: "Discovery first",
    line: "Open with the product, no price. Ask for their audience data, then make a personalised offer inside your range.",
  },
  direct: {
    title: "Straight offer",
    line: "Fee and deliverables in the first message. No audience questions. Faster, less tailored.",
  },
};

const NEW_CAMPAIGN: CampaignInput = {
  name: "AURUM launch · RO food creators",
  brand: "AURUM",
  product: "Premium desserts for sharing: mousse, panna cotta, macarons, cheesecake. Launching in Romanian supermarkets in January.",
  audience: "18–34 in Romania, mostly urban, into food and lifestyle",
  approach: "discovery",
  currency: "EUR",
  budget: 10_000,
  creatorsTarget: 5,
  videosPerCreator: 2,
  feeRange: [800, 3000],
  usage: "organic + 30 days paid usage",
  maxRoyaltyPct: 10,
  allowRecast: true,
  senderName: "Ana",
  status: "running",
};

export function CampaignsView() {
  const router = useRouter();
  const search = useSearchParams();
  const cId = search.get("c");
  const dealParam = search.get("deal");
  const prefillCreator = search.get("creator") ?? "";

  const [list, setList] = useState<Campaign[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [active, setActive] = useState<{ campaign: Campaign; deals: Deal[] } | null>(null);
  const [sample, setSample] = useState(false);
  const [legacy, setLegacy] = useState(false);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState<Busy>(null);

  const go = (c: string | null, deal?: string | null) => {
    const p = new URLSearchParams();
    if (c) p.set("c", c);
    if (deal) p.set("deal", deal);
    router.replace(`/negotiator${p.size ? `?${p}` : ""}`, { scroll: false });
  };

  // campaign list
  useEffect(() => {
    api.campaigns().then(
      (xs) => {
        setList(xs);
        setLoaded(true);
        if (!xs.length) setCreating(true);
      },
      () => {
        setList([SAMPLE_CAMPAIGN]);
        setSample(true);
        setLoaded(true);
      },
    );
  }, []);

  // a bare ?deal= link: route to its campaign, or show the classic deal room for older deals
  useEffect(() => {
    if (!dealParam || cId) return;
    if (dealParam === "sample") {
      Promise.resolve().then(() => setLegacy(true));
      return;
    }
    api.deal(dealParam).then(
      (d) => {
        if (d.campaignId) go(d.campaignId, d.id);
        else setLegacy(true);
      },
      () => setLegacy(true),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dealParam, cId]);

  // open a campaign (default: the newest)
  const openId = cId ?? (!dealParam ? (list[0]?.id ?? null) : null);
  useEffect(() => {
    if (!openId) return;
    const load = openId === "sample" ? Promise.resolve({ campaign: SAMPLE_CAMPAIGN, deals: SAMPLE_CAMPAIGN_DEALS }) : api.campaign(openId);
    load.then(
      (r) => {
        setActive(r);
        setCreating(false);
      },
      () => {
        toast.error("Could not load that campaign");
        setCreating(true);
      },
    );
  }, [openId]);

  const refresh = async () => {
    if (!active || sample) return;
    setActive(await api.campaign(active.campaign.id));
    api.campaigns().then(setList, () => {});
  };

  const create = async (input: CampaignInput) => {
    setBusy("create");
    try {
      const c = await api.createCampaign(input);
      setList((xs) => [c, ...xs]);
      setCreating(false);
      go(c.id);
    } catch (e) {
      toast.error(e instanceof ApiError && !e.status ? "Negotiator backend offline" : e instanceof Error ? e.message : "could not create");
    } finally {
      setBusy(null);
    }
  };

  const patch = async (body: Partial<CampaignInput>) => {
    if (!active) return;
    if (sample) return toast("Sample campaign: start the backend to edit");
    setBusy("save");
    try {
      await api.patchCampaign(active.campaign.id, body);
      await refresh();
      toast.success("Campaign updated: open deals use the new limits on their next turn");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "update failed");
    } finally {
      setBusy(null);
    }
  };

  const dealAction = async (kind: Busy, fn: () => Promise<Deal>) => {
    if (sample) {
      toast("Sample campaign: start the backend to negotiate");
      return null;
    }
    setBusy(kind);
    try {
      const d = await fn();
      setActive((a) => (a ? { ...a, deals: [...a.deals.filter((x) => x.id !== d.id), d] } : a));
      await refresh();
      return d;
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "request failed");
      return null;
    } finally {
      setBusy(null);
    }
  };

  if (legacy) return <NegotiatorView />;

  const deal = active?.deals.find((d) => d.id === dealParam) ?? null;

  return (
    <div className="mx-auto max-w-[1600px] px-6 py-8">
      <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="label-mono text-primary">step 03 · negotiate</div>
          <h1 className="mt-1 font-mono text-3xl font-semibold tracking-tight">Negotiator</h1>
          <p className="mt-2 max-w-2xl text-[14px] text-muted-foreground">
            One budget, many creators. Each campaign sets the range and the approach; the agent prices every creator from their real audience
            and negotiates like your partnerships lead would.
          </p>
        </div>
        {sample && <span className="label-mono rounded-[2px] border border-amber/40 px-2 py-1 text-[10px] text-amber">sample data · backend offline</span>}
      </header>

      <div className="grid gap-4 xl:grid-cols-[300px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Frame
            index="01"
            label="campaigns"
            bodyClassName="divide-y divide-border"
            actions={
              <button
                type="button"
                onClick={() => setCreating(true)}
                className="label-mono inline-flex items-center gap-1 text-[9.5px] text-primary/80 hover:text-primary"
              >
                <Plus className="size-3" /> new
              </button>
            }
          >
            {loaded && list.length === 0 && <p className="p-4 text-[12.5px] text-muted-foreground">No campaigns yet.</p>}
            {list.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => go(c.id)}
                className={cn("block w-full px-4 py-3 text-left hover:bg-muted/50", active?.campaign.id === c.id && !creating && "bg-primary/5")}
              >
                <div className="flex items-center gap-2">
                  <span className={cn("size-1.5 rounded-full", c.status === "running" ? "bg-primary" : "bg-muted-foreground")} />
                  <span className="min-w-0 flex-1 truncate text-[13px]">{c.name}</span>
                </div>
                <div className="mt-1.5 flex items-center gap-2 font-mono text-[10.5px] text-muted-foreground">
                  <span>{c.approach}</span>
                  <span>·</span>
                  <span>
                    {c.spend.agreedCreators}/{c.creatorsTarget} signed
                  </span>
                  <span className="ml-auto tabular-nums">{money(c.budget, c.currency)}</span>
                </div>
                <MiniBudget c={c} />
              </button>
            ))}
          </Frame>
        </div>

        <div className="min-w-0 space-y-4">
          {!loaded || (openId && !active && !creating) ? (
            <div className="rounded-md border border-border px-5 py-10 font-mono text-[12px] text-muted-foreground">
              <Loader2 className="mr-2 inline size-3.5 animate-spin" /> loading campaigns…
            </div>
          ) : creating || !active ? (
            <NewCampaign busy={busy === "create"} onCreate={create} onCancel={list.length ? () => setCreating(false) : undefined} />
          ) : (
            <>
              <CampaignBoard
                key={active.campaign.id}
                campaign={active.campaign}
                deals={active.deals}
                busy={busy}
                selected={deal?.id ?? null}
                onSelect={(id) => go(active.campaign.id, id)}
                onPatch={patch}
                prefillCreator={prefillCreator}
                onAdd={async (body) => {
                  const d = await dealAction("add", () => api.addCampaignDeal(active.campaign.id, body));
                  if (d) go(active.campaign.id, d.id);
                }}
              />
              {deal && (
                <DealRoom
                  key={deal.id}
                  deal={deal}
                  campaign={active.campaign}
                  busy={busy}
                  onReply={(text) => dealAction("reply", () => api.dealReply(deal.id, text))}
                  onSimulate={() => dealAction("simulate", () => api.dealSimulate(deal.id))}
                  onData={(d) => dealAction("data", () => api.dealDemographics(deal.id, d))}
                />
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

// ───────────────────────── campaign list bits

function MiniBudget({ c }: { c: Campaign }) {
  const pct = (v: number) => `${Math.max(0, Math.min(100, (v / Math.max(1, c.budget)) * 100))}%`;
  return (
    <div className="mt-2 flex h-1 overflow-hidden rounded-full bg-muted">
      <span className="bg-primary" style={{ width: pct(c.spend.agreed) }} />
      <span className="bg-amber/70" style={{ width: pct(c.spend.inNegotiation) }} />
    </div>
  );
}

// ───────────────────────── new campaign

function NewCampaign({ busy, onCreate, onCancel }: { busy: boolean; onCreate: (c: CampaignInput) => void; onCancel?: () => void }) {
  const [c, setC] = useState<CampaignInput>(NEW_CAMPAIGN);
  const set = <K extends keyof CampaignInput>(k: K, v: CampaignInput[K]) => setC((x) => ({ ...x, [k]: v }));
  const perCreator = c.budget / Math.max(1, c.creatorsTarget);
  const perVideo = perCreator / Math.max(1, c.videosPerCreator);
  const minNeeded = c.feeRange[0] * c.creatorsTarget;
  const problem =
    c.feeRange[0] > c.feeRange[1]
      ? "The fee floor is above the ceiling."
      : minNeeded > c.budget
        ? `${c.creatorsTarget} creators at the ${money(c.feeRange[0], c.currency)} floor already cost ${money(minNeeded, c.currency)}, more than the budget.`
        : null;

  return (
    <Frame
      index="02"
      label="new campaign"
      actions={
        onCancel && (
          <button type="button" onClick={onCancel} className="label-mono text-[9.5px] text-muted-foreground hover:text-foreground">
            cancel
          </button>
        )
      }
    >
      <form
        className="grid gap-5 p-5 lg:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (problem) return toast.error(problem);
          onCreate(c);
        }}
      >
        <div className="space-y-4">
          <L label="campaign name">
            <Input value={c.name} onChange={(e) => set("name", e.target.value)} />
          </L>
          <div className="grid grid-cols-2 gap-3">
            <L label="brand">
              <Input value={c.brand} onChange={(e) => set("brand", e.target.value)} />
            </L>
            <L label="emails signed by">
              <Input value={c.senderName} onChange={(e) => set("senderName", e.target.value)} placeholder="Ana" />
            </L>
          </div>
          <L label="product · what it is and what it does">
            <Textarea value={c.product} onChange={(e) => set("product", e.target.value)} rows={3} className="resize-none text-[12.5px]" />
          </L>
          <L label="audience we want to reach · used to judge their demographics">
            <Textarea value={c.audience} onChange={(e) => set("audience", e.target.value)} rows={2} className="resize-none text-[12.5px]" />
          </L>
          <div>
            <SectionLabel>approach</SectionLabel>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {(Object.keys(APPROACHES) as CampaignApproach[]).map((a) => (
                <button
                  key={a}
                  type="button"
                  onClick={() => set("approach", a)}
                  className={cn(
                    "rounded-md border p-3 text-left transition-colors",
                    c.approach === a ? "border-primary/60 bg-primary/10" : "border-border hover:border-primary/40",
                  )}
                >
                  <div className={cn("font-mono text-[12px] font-semibold", c.approach === a && "text-primary")}>{APPROACHES[a].title}</div>
                  <p className="mt-1 text-[11.5px] leading-snug text-muted-foreground">{APPROACHES[a].line}</p>
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="space-y-4">
          <div className="grid grid-cols-[1fr_96px] gap-3">
            <L label="total influencer budget">
              <Num value={c.budget} onChange={(v) => set("budget", v)} />
            </L>
            <L label="currency">
              <select
                value={c.currency}
                onChange={(e) => set("currency", e.target.value as CampaignInput["currency"])}
                className="h-8 w-full rounded-lg border border-input bg-input/30 px-2 font-mono text-[12.5px]"
              >
                {["EUR", "RON", "USD"].map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
            </L>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <L label="creators">
              <Num value={c.creatorsTarget} onChange={(v) => set("creatorsTarget", Math.max(1, v))} />
            </L>
            <L label="videos per creator">
              <Num value={c.videosPerCreator} onChange={(v) => set("videosPerCreator", Math.max(1, v))} />
            </L>
          </div>
          <L label="fee range per creator · same for everyone">
            <div className="flex items-center gap-2">
              <Num value={c.feeRange[0]} onChange={(v) => set("feeRange", [v, c.feeRange[1]])} />
              <span className="text-muted-foreground">–</span>
              <Num value={c.feeRange[1]} onChange={(v) => set("feeRange", [c.feeRange[0], v])} />
            </div>
          </L>
          <L label="usage rights">
            <Input value={c.usage} onChange={(e) => set("usage", e.target.value)} />
          </L>
          <label className="flex items-center justify-between gap-3 rounded-md border border-border px-3 py-2.5">
            <span>
              <span className="block text-[12.5px]">Ask for Recast reuse rights</span>
              <span className="block text-[11px] text-muted-foreground">creator earns up to {c.maxRoyaltyPct ?? 0}% per re-sponsor</span>
            </span>
            <Switch checked={!!c.allowRecast} onCheckedChange={(v) => set("allowRecast", v)} />
          </label>

          <div className="rounded-md border border-border bg-background/40 p-3 font-mono text-[11.5px] text-muted-foreground">
            <div>
              › {money(perCreator, c.currency)} per creator on average · {money(perVideo, c.currency)} per video
            </div>
            <div>
              › {c.creatorsTarget * c.videosPerCreator} videos in total · the agent keeps a reserve so every slot can still be filled
            </div>
            {problem && <div className="mt-1 text-ember">! {problem}</div>}
          </div>

          <button
            type="submit"
            disabled={busy}
            className="flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary font-mono text-[12px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110 disabled:opacity-50 box-glow"
          >
            {busy ? <Loader2 className="size-4 animate-spin" /> : <Megaphone className="size-4" />}
            {busy ? "creating" : "launch campaign"}
          </button>
        </div>
      </form>
    </Frame>
  );
}

// ───────────────────────── campaign board

function CampaignBoard({
  campaign: c,
  deals,
  busy,
  selected,
  onSelect,
  onPatch,
  onAdd,
  prefillCreator,
}: {
  campaign: Campaign;
  deals: Deal[];
  busy: Busy;
  selected: string | null;
  onSelect: (id: string) => void;
  onPatch: (b: Partial<CampaignInput>) => void;
  onAdd: (b: { creator: string; handle?: string; platform?: Platform; discoverId?: string; followers?: number | null; avgViews?: number | null }) => void;
  prefillCreator: string;
}) {
  const [settings, setSettings] = useState(false);
  const s = c.spend;
  const pct = (v: number) => `${Math.max(0, Math.min(100, (v / Math.max(1, c.budget)) * 100))}%`;
  const ordered = [...deals].sort((a, b) => b.createdAt.localeCompare(a.createdAt));

  return (
    <Frame
      index="02"
      label={c.name}
      actions={
        <div className="flex items-center gap-3">
          <span className="label-mono rounded-[2px] border border-cyan/40 px-1.5 text-[9px] text-cyan">{APPROACHES[c.approach].title}</span>
          <button
            type="button"
            onClick={() => onPatch({ status: c.status === "running" ? "paused" : "running" })}
            className="label-mono inline-flex items-center gap-1 text-[9.5px] text-muted-foreground hover:text-foreground"
          >
            {c.status === "running" ? <Pause className="size-3" /> : <Play className="size-3" />}
            {c.status === "running" ? "pause" : "resume"}
          </button>
          <button
            type="button"
            onClick={() => setSettings((v) => !v)}
            className={cn("label-mono inline-flex items-center gap-1 text-[9.5px]", settings ? "text-primary" : "text-muted-foreground hover:text-foreground")}
          >
            <Settings2 className="size-3" /> settings
          </button>
        </div>
      }
    >
      {/* KPIs */}
      <div className="grid grid-cols-2 border-b border-border sm:grid-cols-4 lg:grid-cols-7">
        <Kpi k="budget" v={money(c.budget, c.currency)} />
        <Kpi k="agreed" v={money(s.agreed, c.currency)} tone="text-primary" />
        <Kpi k="in negotiation" v={money(s.inNegotiation, c.currency)} tone="text-amber" />
        <Kpi k="remaining" v={money(s.remaining, c.currency)} />
        <Kpi k="creators signed" v={`${s.agreedCreators} / ${c.creatorsTarget}`} />
        <Kpi k="cost per video" v={s.costPerVideo != null ? money(s.costPerVideo, c.currency) : "—"} />
        <Kpi k="CPM (projected)" v={s.cpm != null ? money2(s.cpm, c.currency) : "—"} sub={s.projectedViews != null ? `${compact(s.projectedViews)} views` : undefined} />
      </div>
      <div className="px-4 pt-3 pb-4">
        <div className="flex h-2 overflow-hidden rounded-full bg-muted">
          <span className="bg-primary shadow-[0_0_8px_var(--signal)]" style={{ width: pct(s.agreed) }} />
          <span className="bg-amber/70" style={{ width: pct(s.inNegotiation) }} />
        </div>
        <div className="mt-1.5 flex justify-between font-mono text-[10px] text-muted-foreground">
          <span>
            {c.creatorsTarget} creators × {c.videosPerCreator} videos · {money(c.feeRange[0], c.currency)}–{money(c.feeRange[1], c.currency)} per creator
          </span>
          <span>{c.usage}</span>
        </div>
      </div>

      {settings && <Settings c={c} busy={busy === "save"} onSave={onPatch} />}

      {/* deals */}
      <div className="border-t border-border">
        <div className="grid grid-cols-[minmax(180px,1fr)_170px_70px_96px_96px_70px] gap-3 border-b border-border px-4 py-2">
          {["creator", "stage", "match", "on the table", "walk-away", "msgs"].map((h, i) => (
            <span key={h} className={cn("label-mono text-[9.5px] text-muted-foreground", i >= 2 && "text-right")}>
              {h}
            </span>
          ))}
        </div>
        {ordered.length === 0 && <p className="px-4 py-6 text-[12.5px] text-muted-foreground">No creators yet: add one below.</p>}
        {ordered.map((d) => {
          const st = STAGES[d.stage ?? (d.status === "agreed" ? "agreed" : d.status === "walked" ? "declined" : "negotiating")];
          const showFee = d.terms.fee > 0 && d.stage !== "awaiting_data" && d.stage !== "outreach";
          return (
            <button
              key={d.id}
              type="button"
              onClick={() => onSelect(d.id)}
              className={cn(
                "grid w-full grid-cols-[minmax(180px,1fr)_170px_70px_96px_96px_70px] items-center gap-3 border-b border-border/60 px-4 py-2.5 text-left hover:bg-muted/40",
                selected === d.id && "bg-primary/5",
              )}
            >
              <span className="min-w-0">
                <span className="block truncate text-[13px]">{d.creator}</span>
                {d.handle && (
                  <span className="block truncate font-mono text-[10.5px] text-muted-foreground">
                    {d.platform} · @{d.handle.replace(/^@/, "")}
                  </span>
                )}
              </span>
              <span>
                <span className={cn("label-mono rounded-[2px] border px-1.5 py-0.5 text-[9px]", st.tone)}>{st.label}</span>
              </span>
              <span className="text-right font-mono text-[12px] tabular-nums">{d.valuation ? `${d.valuation.audienceMatch}%` : "—"}</span>
              <span className="text-right font-mono text-[12px] text-primary tabular-nums">{showFee ? money(d.terms.fee, d.terms.currency) : "—"}</span>
              <span className="text-right font-mono text-[12px] text-muted-foreground tabular-nums" title="internal: never shown to the creator">
                {d.valuation ? money(d.valuation.walkAway, c.currency) : "—"}
              </span>
              <span className="text-right font-mono text-[11px] text-muted-foreground tabular-nums">{d.messages.length}</span>
            </button>
          );
        })}
        <AddCreator busy={busy === "add"} onAdd={onAdd} prefill={prefillCreator} />
      </div>
    </Frame>
  );
}

function Settings({ c, busy, onSave }: { c: Campaign; busy: boolean; onSave: (b: Partial<CampaignInput>) => void }) {
  const [d, setD] = useState({
    budget: c.budget,
    creatorsTarget: c.creatorsTarget,
    videosPerCreator: c.videosPerCreator,
    feeRange: c.feeRange as [number, number],
    approach: c.approach,
    usage: c.usage,
  });
  return (
    <div className="grid gap-4 border-t border-border bg-background/30 p-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div className="space-y-3">
        <div className="grid grid-cols-3 gap-3">
          <L label="budget">
            <Num value={d.budget} onChange={(v) => setD((x) => ({ ...x, budget: v }))} />
          </L>
          <L label="creators">
            <Num value={d.creatorsTarget} onChange={(v) => setD((x) => ({ ...x, creatorsTarget: Math.max(1, v) }))} />
          </L>
          <L label="videos each">
            <Num value={d.videosPerCreator} onChange={(v) => setD((x) => ({ ...x, videosPerCreator: Math.max(1, v) }))} />
          </L>
        </div>
        <div className="grid grid-cols-[1fr_1fr] gap-3">
          <L label="fee range per creator">
            <div className="flex items-center gap-1.5">
              <Num value={d.feeRange[0]} onChange={(v) => setD((x) => ({ ...x, feeRange: [v, x.feeRange[1]] }))} />
              <span className="text-muted-foreground">–</span>
              <Num value={d.feeRange[1]} onChange={(v) => setD((x) => ({ ...x, feeRange: [x.feeRange[0], v] }))} />
            </div>
          </L>
          <L label="approach for new creators">
            <select
              value={d.approach}
              onChange={(e) => setD((x) => ({ ...x, approach: e.target.value as CampaignApproach }))}
              className="h-8 w-full rounded-lg border border-input bg-input/30 px-2 font-mono text-[12.5px]"
            >
              <option value="discovery">discovery first</option>
              <option value="direct">straight offer</option>
            </select>
          </L>
        </div>
        <L label="usage rights">
          <Input value={d.usage} onChange={(e) => setD((x) => ({ ...x, usage: e.target.value }))} />
        </L>
        <button
          type="button"
          disabled={busy}
          onClick={() => onSave(d)}
          className="label-mono inline-flex items-center gap-1.5 rounded-sm bg-primary px-3 py-1.5 text-[10px] text-primary-foreground hover:brightness-110 disabled:opacity-50"
        >
          {busy && <Loader2 className="size-3 animate-spin" />} save · open deals re-capped
        </button>
      </div>
      <div>
        <SectionLabel>change log</SectionLabel>
        <ul className="mt-2 max-h-48 space-y-1 overflow-y-auto font-mono text-[11px] text-muted-foreground">
          {[...c.log].reverse().map((l, i) => (
            <li key={i}>
              <span className="text-muted-foreground/60">{new Date(l.at).toLocaleString([], { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "short" })}</span>{" "}
              {l.change}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function AddCreator({
  busy,
  onAdd,
  prefill,
}: {
  busy: boolean;
  onAdd: (b: { creator: string; handle?: string; platform?: Platform; discoverId?: string; followers?: number | null; avgViews?: number | null }) => void;
  prefill: string;
}) {
  const shortlist = useShortlist();
  const [name, setName] = useState(prefill);
  const [platform, setPlatform] = useState<Platform>("tiktok");
  return (
    <div className="space-y-3 p-4">
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (!name.trim()) return;
          const handle = name.trim().replace(/^@/, "");
          onAdd({ creator: name.trim(), handle: name.includes(" ") ? undefined : handle, platform });
          setName("");
        }}
      >
        <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="@handle or creator name" className="h-8 max-w-64 font-mono text-[12px]" />
        <select
          value={platform}
          onChange={(e) => setPlatform(e.target.value as Platform)}
          className="h-8 rounded-lg border border-input bg-input/30 px-2 font-mono text-[12px]"
        >
          <option value="tiktok">TikTok</option>
          <option value="instagram">Instagram</option>
          <option value="youtube">YouTube</option>
        </select>
        <button
          type="submit"
          disabled={busy || !name.trim()}
          className="label-mono inline-flex h-8 items-center gap-1.5 rounded-sm bg-primary px-3 text-[10px] text-primary-foreground hover:brightness-110 disabled:opacity-50"
        >
          {busy ? <Loader2 className="size-3 animate-spin" /> : <Send className="size-3" />} reach out
        </button>
      </form>
      {shortlist.list.length > 0 && (
        <div>
          <div className="label-mono mb-1.5 text-[9.5px] text-muted-foreground">from your scanner shortlist</div>
          <div className="flex flex-wrap gap-1.5">
            {shortlist.list.map((h) => (
              <button
                key={h.id}
                type="button"
                disabled={busy}
                onClick={() => onAdd({ creator: h.name || h.handle, handle: h.handle, platform: h.platform, followers: h.followers, avgViews: h.avgViews })}
                className="rounded-sm border border-border px-2 py-1 text-left hover:border-primary/50 disabled:opacity-50"
              >
                <span className="block text-[12px]">{h.name || h.handle}</span>
                <span className="block font-mono text-[10px] text-muted-foreground">
                  {h.platform} · {h.followers != null ? compact(h.followers) : "—"} · fit {h.fit}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ───────────────────────── deal room

function DealRoom({
  deal,
  campaign: c,
  busy,
  onReply,
  onSimulate,
  onData,
}: {
  deal: Deal;
  campaign: Campaign;
  busy: Busy;
  onReply: (text: string) => Promise<unknown>;
  onSimulate: () => void;
  onData: (d: Demographics) => void;
}) {
  const [reply, setReply] = useState("");
  const [dataForm, setDataForm] = useState(false);
  const open = deal.status === "open";
  const st = STAGES[deal.stage ?? "negotiating"];
  const send = async () => {
    if (!reply.trim()) return;
    await onReply(reply.trim());
    setReply("");
  };
  return (
    <div className="grid gap-4 2xl:grid-cols-[minmax(0,1fr)_400px]">
      <Frame
        index="03"
        label={`${c.brand} × ${deal.creator}`}
        bodyClassName="flex min-h-[560px] flex-col"
        actions={<span className={cn("label-mono rounded-[2px] border px-1.5 py-0.5 text-[9px]", st.tone)}>{st.label}</span>}
      >
        <Thread deal={deal} busy={busy === "reply" || busy === "simulate" || busy === "data" ? busy : null} sender={`${c.senderName} · ${c.brand}`} />
        {open && (
          <div className="border-t border-border p-3">
            {dataForm && <DataForm busy={busy === "data"} onSubmit={(d) => (onData(d), setDataForm(false))} />}
            <Textarea
              value={reply}
              onChange={(e) => setReply(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) send();
              }}
              rows={2}
              placeholder={`Paste ${deal.creator}'s reply: their numbers, a counter-offer, a question…`}
              className="resize-none text-[13px]"
            />
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={!!busy}
                  onClick={onSimulate}
                  className="label-mono inline-flex items-center gap-1.5 rounded-sm border border-violet/50 px-3 py-1.5 text-[10px] text-violet hover:bg-violet/10 disabled:opacity-50"
                >
                  {busy === "simulate" ? <Loader2 className="size-3 animate-spin" /> : <Sparkles className="size-3" />}
                  simulate their reply
                </button>
                {c.approach === "discovery" && (
                  <button
                    type="button"
                    disabled={!!busy}
                    onClick={() => setDataForm((v) => !v)}
                    className="label-mono inline-flex items-center gap-1.5 rounded-sm border border-cyan/50 px-3 py-1.5 text-[10px] text-cyan hover:bg-cyan/10 disabled:opacity-50"
                  >
                    <Users className="size-3" /> enter audience data
                  </button>
                )}
              </div>
              <button
                type="button"
                disabled={!!busy || !reply.trim()}
                onClick={send}
                className="label-mono inline-flex items-center gap-1.5 rounded-sm bg-primary px-3 py-1.5 text-[10px] text-primary-foreground hover:brightness-110 disabled:opacity-50"
              >
                {busy === "reply" ? <Loader2 className="size-3 animate-spin" /> : <Send className="size-3" />}
                add their reply <span className="opacity-60">⌘↵</span>
              </button>
            </div>
          </div>
        )}
      </Frame>

      <div className="space-y-4">
        <ValuationCard deal={deal} c={c} />
        {deal.demographics && <AudienceCard d={deal.demographics} />}
        <BehindTheScenes notes={deal.internal ?? []} />
      </div>
    </div>
  );
}

function ValuationCard({ deal, c }: { deal: Deal; c: Campaign }) {
  const v = deal.valuation;
  const ask = deal.messages.findLast((m) => m.from === "creator" && m.terms)?.terms?.fee;
  const onTable = deal.terms.fee > 0 && deal.stage !== "awaiting_data" && deal.stage !== "outreach" ? deal.terms.fee : null;
  const top = Math.max(c.feeRange[1], ask ?? 0) * 1.1;
  const pos = (x: number) => `${Math.max(0, Math.min(100, (x / top) * 100))}%`;
  return (
    <Frame index="04" label="pricing">
      <div className="space-y-4 p-4">
        <div className="flex items-baseline justify-between">
          <span className="label-mono text-[10px] text-muted-foreground">on the table</span>
          <span className="font-mono text-2xl font-semibold text-primary text-glow">{onTable != null ? money(onTable, c.currency) : "—"}</span>
        </div>
        {v ? (
          <>
            <div className="relative mt-3 h-2 rounded-full bg-muted">
              <span className="absolute inset-y-0 rounded-full bg-muted-foreground/25" style={{ left: pos(c.feeRange[0]), width: `calc(${pos(c.feeRange[1])} - ${pos(c.feeRange[0])})` }} />
              <Tick at={pos(v.openingOffer)} className="bg-cyan" />
              <Tick at={pos(v.fairFee)} className="bg-primary" />
              <Tick at={pos(v.walkAway)} className="bg-ember" />
              {ask != null && <Tick at={pos(ask)} className="bg-violet" />}
              {onTable != null && (
                <span className="absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary shadow-[0_0_10px_var(--signal)]" style={{ left: pos(onTable) }} />
              )}
            </div>
            <div className="flex flex-wrap gap-x-3 gap-y-1 font-mono text-[10px] text-muted-foreground">
              <Legend dot="bg-cyan" k="open" v={money(v.openingOffer, c.currency)} />
              <Legend dot="bg-primary" k="fair" v={money(v.fairFee, c.currency)} />
              <Legend dot="bg-ember" k="walk-away" v={money(v.walkAway, c.currency)} />
              {ask != null && <Legend dot="bg-violet" k="their ask" v={money(ask, c.currency)} />}
              <span className="text-muted-foreground/60">grey = campaign range</span>
            </div>
            <dl className="space-y-1.5 font-mono text-[11.5px]">
              <Row k="audience match" v={`${v.audienceMatch}%`} />
              <Row k="expected views / video" v={v.expectedViews != null ? compact(v.expectedViews) : "—"} />
              <Row k="fair value" v={money(v.fairFee, c.currency)} />
              <Row k="walk-away" v={money(v.walkAway, c.currency)} tone="text-ember" />
            </dl>
            <ul className="space-y-1 border-t border-border pt-3 text-[12px] text-muted-foreground">
              {v.rationale.map((r) => (
                <li key={r}>› {r}</li>
              ))}
            </ul>
          </>
        ) : (
          <p className="text-[12.5px] text-muted-foreground">
            {c.approach === "discovery"
              ? "No price yet. The first email only pitches the product and asks for their audience data; the offer is priced from it."
              : "Priced from public stats in the first message."}
          </p>
        )}
        {onTable != null && <TermChips t={deal.terms} />}
      </div>
    </Frame>
  );
}

function AudienceCard({ d }: { d: Demographics }) {
  return (
    <Frame index="05" label={`audience · ${d.source === "creator" ? "from the creator" : "estimated"}`}>
      <div className="space-y-3 p-4">
        {d.ageRanges?.length ? (
          <div>
            <SectionLabel>age</SectionLabel>
            <div className="mt-2 space-y-1">
              {d.ageRanges.map((a) => (
                <Bar key={a.range} k={a.range} pct={a.pct} />
              ))}
            </div>
          </div>
        ) : null}
        {d.gender && (
          <div>
            <SectionLabel>gender</SectionLabel>
            <div className="mt-2 flex h-2 overflow-hidden rounded-full bg-muted">
              <span className="bg-violet/80" style={{ width: `${d.gender.female}%` }} />
              <span className="bg-cyan/80" style={{ width: `${d.gender.male}%` }} />
            </div>
            <div className="mt-1 flex justify-between font-mono text-[10.5px] text-muted-foreground">
              <span className="text-violet">{d.gender.female}% women</span>
              <span className="text-cyan">{d.gender.male}% men</span>
            </div>
          </div>
        )}
        {(d.topCountries?.length || d.topCities?.length) && (
          <div className="font-mono text-[11px] text-muted-foreground">
            {d.topCountries?.length ? <div>countries › {d.topCountries.map((x) => `${x.code} ${x.pct}%`).join(" · ")}</div> : null}
            {d.topCities?.length ? <div>cities › {d.topCities.map((x) => `${x.name} ${x.pct}%`).join(" · ")}</div> : null}
            {d.avgViews ? <div>avg views › {compact(d.avgViews)}</div> : null}
          </div>
        )}
      </div>
    </Frame>
  );
}

const NOTE_ICON: Record<InternalNote["kind"], typeof Calculator> = {
  valuation: Calculator,
  approval: ShieldCheck,
  budget: Wallet,
  strategy: Compass,
};

function BehindTheScenes({ notes }: { notes: InternalNote[] }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [notes.length]);
  return (
    <Frame
      index="06"
      label="behind the scenes"
      actions={
        <span className="label-mono inline-flex items-center gap-1 text-[9px] text-muted-foreground">
          <EyeOff className="size-3" /> only you see this
        </span>
      }
    >
      <div className="max-h-80 space-y-2.5 overflow-y-auto p-4">
        {notes.length === 0 && <p className="text-[12px] text-muted-foreground">Pricing decisions and approvals appear here. None of it is ever sent to the creator.</p>}
        {notes.map((n, i) => {
          const Icon = NOTE_ICON[n.kind] ?? Compass;
          return (
            <div key={i} className="flex gap-2.5">
              <Icon className={cn("mt-0.5 size-3.5 shrink-0", n.kind === "approval" ? "text-amber" : n.kind === "valuation" ? "text-primary" : "text-muted-foreground")} />
              <div>
                <div className="label-mono text-[8.5px] text-muted-foreground/70">
                  {n.kind} · {new Date(n.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                </div>
                <p className="text-[12.5px] leading-snug text-foreground/85">{n.text}</p>
              </div>
            </div>
          );
        })}
        <div ref={end} />
      </div>
    </Frame>
  );
}

function DataForm({ busy, onSubmit }: { busy: boolean; onSubmit: (d: Demographics) => void }) {
  const AGES = ["13-17", "18-24", "25-34", "35-44", "45+"];
  const [ages, setAges] = useState<Record<string, number>>({});
  const [female, setFemale] = useState(50);
  const [countries, setCountries] = useState("RO 85");
  const [cities, setCities] = useState("");
  const [views, setViews] = useState(0);
  const pairs = (s: string) =>
    s
      .split(/[,;\n]/)
      .map((x) => x.trim().match(/^(.+?)\s+(\d+(?:\.\d+)?)%?$/))
      .filter((m): m is RegExpMatchArray => !!m)
      .map((m) => [m[1].trim(), Number(m[2])] as const);
  return (
    <div className="mb-3 space-y-3 rounded-md border border-cyan/30 bg-cyan/[0.04] p-3">
      <div className="label-mono text-[9.5px] text-cyan">audience data from their insights</div>
      <div className="grid grid-cols-5 gap-2">
        {AGES.map((a) => (
          <L key={a} label={`${a} %`}>
            <Num value={ages[a] ?? 0} onChange={(v) => setAges((x) => ({ ...x, [a]: v }))} />
          </L>
        ))}
      </div>
      <div className="grid grid-cols-[100px_1fr_1fr_110px] gap-2">
        <L label="women %">
          <Num value={female} onChange={(v) => setFemale(Math.min(100, v))} />
        </L>
        <L label="countries · RO 85, MD 5">
          <Input value={countries} onChange={(e) => setCountries(e.target.value)} className="h-8 font-mono text-[12px]" />
        </L>
        <L label="cities · București 30">
          <Input value={cities} onChange={(e) => setCities(e.target.value)} className="h-8 font-mono text-[12px]" />
        </L>
        <L label="avg views">
          <Num value={views} onChange={setViews} />
        </L>
      </div>
      <button
        type="button"
        disabled={busy}
        onClick={() =>
          onSubmit({
            source: "creator",
            ageRanges: AGES.filter((a) => ages[a]).map((a) => ({ range: a, pct: ages[a] })),
            gender: { female, male: Math.max(0, 100 - female) },
            topCountries: pairs(countries).map(([code, pct]) => ({ code: code.toUpperCase(), pct })),
            topCities: pairs(cities).map(([name, pct]) => ({ name, pct })),
            avgViews: views || null,
          })
        }
        className="label-mono inline-flex items-center gap-1.5 rounded-sm bg-cyan px-3 py-1.5 text-[10px] text-background hover:brightness-110 disabled:opacity-50"
      >
        {busy ? <Loader2 className="size-3 animate-spin" /> : <Calculator className="size-3" />} price the offer
      </button>
    </div>
  );
}

// ───────────────────────── small bits

const money2 = (n: number, currency: string) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency, minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n);

function L({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="label-mono mb-1 block text-[9.5px] text-muted-foreground">{label}</span>
      {children}
    </label>
  );
}

function Num({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  return (
    <Input
      inputMode="numeric"
      value={value ? String(value) : ""}
      placeholder="0"
      onChange={(e) => onChange(Number(e.target.value.replace(/[^\d.]/g, "")) || 0)}
      className="h-8 font-mono text-[12.5px] tabular-nums"
    />
  );
}

function Kpi({ k, v, tone, sub }: { k: string; v: string; tone?: string; sub?: string }) {
  return (
    <div className="border-r border-border px-4 py-3 last:border-r-0">
      <div className={cn("font-mono text-[17px] font-semibold tabular-nums", tone)}>{v}</div>
      <div className="label-mono mt-0.5 text-[9px] text-muted-foreground">{k}</div>
      {sub && <div className="font-mono text-[10px] text-muted-foreground/70">{sub}</div>}
    </div>
  );
}

function Row({ k, v, tone }: { k: string; v: string; tone?: string }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-muted-foreground">{k}</dt>
      <dd className={cn("text-right", tone)}>{v}</dd>
    </div>
  );
}

function Bar({ k, pct }: { k: string; pct: number }) {
  return (
    <div className="grid grid-cols-[48px_1fr_36px] items-center gap-2 font-mono text-[10.5px]">
      <span className="text-muted-foreground">{k}</span>
      <span className="h-1.5 overflow-hidden rounded-full bg-muted">
        <span className="block h-full bg-primary/80" style={{ width: `${Math.min(100, pct)}%` }} />
      </span>
      <span className="text-right tabular-nums">{pct}%</span>
    </div>
  );
}

function Tick({ at, className }: { at: string; className: string }) {
  return <span className={cn("absolute top-1/2 h-3.5 w-0.5 -translate-x-1/2 -translate-y-1/2 rounded-full", className)} style={{ left: at }} />;
}

function Legend({ dot, k, v }: { dot: string; k: string; v: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      <span className={cn("size-1.5 rounded-full", dot)} />
      {k} <span className="text-foreground/80">{v}</span>
    </span>
  );
}
