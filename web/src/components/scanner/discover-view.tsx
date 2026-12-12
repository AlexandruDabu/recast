"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";
import {
  ArrowRight,
  BadgeCheck,
  ChevronDown,
  Clapperboard,
  Download,
  Handshake,
  Loader2,
  Radar,
  ScanSearch,
  Search,
  ShieldAlert,
  Sparkles,
  Star,
  X,
} from "lucide-react";
import { Frame, SectionLabel } from "@/components/hack/frame";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError, type Job } from "@/lib/api";
import {
  compact,
  CREATOR_STYLES,
  DISCOVER_PRESETS,
  type DiscoverPreset,
  FOLLOWER_TIERS,
  SAMPLE_DISCOVER,
  type CreatorHit,
  type DiscoverQuery,
  type DiscoverResult,
  type Platform,
  type Range,
  viewsBasisText,
} from "@/lib/growth";
import { useShortlist } from "@/lib/shortlist";
import { cn } from "@/lib/utils";

const PLATFORMS: { key: Platform; label: string; tone: string; soon?: boolean }[] = [
  { key: "tiktok", label: "TikTok", tone: "text-cyan border-cyan/50 bg-cyan/10" },
  { key: "instagram", label: "Instagram", tone: "text-magenta border-magenta/50 bg-magenta/10" },
  { key: "youtube", label: "YouTube", tone: "text-ember border-ember/50 bg-ember/10", soon: true },
];
const PLATFORM_TONE = Object.fromEntries(PLATFORMS.map((p) => [p.key, p.tone])) as Record<Platform, string>;
const COUNTRIES = ["RO", "MD", "HU", "BG", "PL", "DE", "IT", "ES", "FR", "GB", "US"];
const LANGS = ["ro", "en", "hu", "de", "it", "es", "fr", "pl", "bg"];
const EXCLUDES = ["alcohol", "gambling", "politics", "profanity", "adult"];
const STAGES = ["plan", "search", "enrich", "filter", "rank"];

type SortKey = "fit" | "followers" | "avgViews" | "avgLikes" | "engagement";

const n = (v: number | null | undefined) => (v == null ? "—" : compact(v));
const fitTone = (s: number) => (s >= 80 ? "text-primary" : s >= 60 ? "text-amber" : "text-muted-foreground");

const EMPTY_QUERY: DiscoverQuery = {
  product: "",
  creatorBrief: "",
  creatorStyles: [],
  audience: "",
  country: "RO",
  languages: ["ro"],
  platforms: ["tiktok", "instagram"],
  followers: [10_000, null],
  activeDays: 60,
  formats: ["long", "short"],
  exclude: ["alcohol", "gambling"],
  seeds: [],
  sponsorFriendly: true,
  limit: 20,
};

export function DiscoverView() {
  const router = useRouter();
  const search = useSearchParams();
  const openId = search.get("d");

  const [q, setQ] = useState<DiscoverQuery>(EMPTY_QUERY);
  const [running, setRunning] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [result, setResult] = useState<DiscoverResult | null>(null);
  const [sample, setSample] = useState(false);
  const [history, setHistory] = useState<DiscoverResult[]>([]);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    api.discovers().then(setHistory, () => setHistory([]));
    return () => {
      alive.current = false;
    };
  }, []);

  /** Poll the job + the streaming result until done. */
  const follow = async (id: string, jobId?: string) => {
    for (;;) {
      const [j, r] = await Promise.all([
        jobId ? api.job(jobId).catch(() => null) : Promise.resolve(null),
        api.discoverResult(id).catch(() => null),
      ]);
      if (!alive.current) return;
      if (j) setJob(j);
      if (r) setResult(r);
      const done = j ? j.status === "done" || j.status === "error" : r ? r.status !== "running" : true;
      if (done) {
        setRunning(false);
        if (j?.status === "error") toast.error(j.error ?? "discovery failed");
        if (r) setHistory((xs) => [r, ...xs.filter((x) => x.id !== r.id)]);
        return;
      }
      await new Promise((res) => setTimeout(res, 2000));
    }
  };

  useEffect(() => {
    if (!openId) return;
    const isSample = openId === "sample";
    (isSample ? Promise.resolve(SAMPLE_DISCOVER) : api.discoverResult(openId)).then(
      (r) => {
        if (!alive.current) return;
        setResult(r);
        setQ({ ...r.query, reuseFrom: undefined });
        setSample(isSample);
        if (r.status === "running") {
          setRunning(true);
          follow(r.id);
        }
      },
      () => {},
    );
  }, [openId]);

  const run = async (reuseFrom?: string) => {
    if (!q.product.trim() || !q.platforms.length) {
      toast.error("Describe the product and pick at least one platform.");
      return;
    }
    if (!q.creatorBrief?.trim() && !q.creatorStyles?.length) {
      toast.error("Tell us which creators you want: write a brief or pick a style.");
      return;
    }
    setRunning(true);
    setResult(null);
    setJob(null);
    setSample(false);
    try {
      const { discoverId, job: j } = await api.discover(reuseFrom ? { ...q, reuseFrom } : { ...q, reuseFrom: undefined });
      setJob(j);
      router.replace(`/scanner?d=${discoverId}`, { scroll: false });
      await follow(discoverId, j.id);
    } catch (e) {
      setRunning(false);
      if (e instanceof ApiError && (!e.status || e.status === 404)) {
        toast("Discovery backend offline: showing sample output");
        setResult(SAMPLE_DISCOVER);
        setSample(true);
      } else toast.error(e instanceof Error ? e.message : "discovery failed");
    }
  };

  return (
    <div className="grid gap-4 xl:grid-cols-[400px_minmax(0,1fr)]">
      <div className="space-y-4">
        <QueryBuilder
          q={q}
          setQ={setQ}
          running={running}
          onRun={() => run()}
          onPreset={(p) => {
            setQ(p.query);
            if (p.cachedId) router.replace(`/scanner?d=${p.cachedId}`, { scroll: false });
          }}
        />
        {history.length > 0 && (
          <Frame index="03" label="past searches" bodyClassName="divide-y divide-border">
            {history.slice(0, 6).map((h) => (
              <button
                key={h.id}
                type="button"
                onClick={() => router.replace(`/scanner?d=${h.id}`, { scroll: false })}
                className={cn("flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-muted/50", result?.id === h.id && "bg-primary/5")}
              >
                <span className="w-8 font-mono text-[13px] text-primary tabular-nums">{h.funnel.matched}</span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[12.5px]">{h.query.product}</span>
                  <span className="block truncate font-mono text-[10.5px] text-muted-foreground">
                    {h.query.country} · {h.query.platforms.join(", ")}
                  </span>
                </span>
              </button>
            ))}
          </Frame>
        )}
      </div>

      <div className="min-w-0 space-y-4">
        <Funnel result={result} job={job} running={running} sample={sample} />
        <Results
          result={result}
          running={running}
          sample={sample}
          onRerank={result && !sample && !running ? () => run(result.reusedFrom ?? result.id) : undefined}
        />
      </div>
    </div>
  );
}

// ───────────────────────── query builder

function QueryBuilder({
  q,
  setQ,
  running,
  onRun,
  onPreset,
}: {
  q: DiscoverQuery;
  setQ: React.Dispatch<React.SetStateAction<DiscoverQuery>>;
  running: boolean;
  onRun: () => void;
  onPreset: (p: DiscoverPreset) => void;
}) {
  const [excludeDraft, setExcludeDraft] = useState("");
  const set = <K extends keyof DiscoverQuery>(k: K, v: DiscoverQuery[K]) => setQ((x) => ({ ...x, [k]: v }));
  const toggle = <T,>(arr: T[] | undefined, v: T) => (arr ?? []).includes(v) ? (arr ?? []).filter((x) => x !== v) : [...(arr ?? []), v];

  // follower tiers: selected tiers → one contiguous range
  const tierOn = (r: [number, number | null]) => {
    const [lo, hi] = q.followers ?? [null, null];
    return (lo ?? 0) <= r[0] && (hi == null || (r[1] != null && r[1] <= hi));
  };
  const clickTier = (r: [number, number | null]) => {
    const on = FOLLOWER_TIERS.filter((t) => tierOn(t.range));
    const next = tierOn(r) ? on.filter((t) => t.range !== r).map((t) => t.range) : [...on.map((t) => t.range), r];
    if (!next.length) return set("followers", [null, null]);
    const lo = Math.min(...next.map((x) => x[0]));
    const hi = next.some((x) => x[1] == null) ? null : Math.max(...next.map((x) => x[1] as number));
    set("followers", [lo, hi]);
  };

  return (
    <Frame
      index="01"
      label="who are you looking for"
    >
      <form
        className="space-y-4 p-4"
        onSubmit={(e) => {
          e.preventDefault();
          onRun();
        }}
      >
        <div>
          <div className="label-mono mb-1.5 text-[9.5px] text-muted-foreground">samples</div>
          <div className="flex flex-wrap gap-1.5">
            {DISCOVER_PRESETS.map((p) => {
              const on = q.product === p.query.product;
              return (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => onPreset(p)}
                  className={cn(
                    "rounded-sm border px-2 py-1 text-left transition-colors",
                    on ? "border-primary/60 bg-primary/10" : "border-border hover:border-primary/40",
                  )}
                >
                  <span className="label-mono block text-[8.5px] text-muted-foreground">{p.kind}</span>
                  <span className={cn("block text-[12px]", on ? "text-primary" : "text-foreground")}>{p.label}</span>
                </button>
              );
            })}
          </div>
        </div>
        <Field label="your product">
          <Textarea
            value={q.product}
            onChange={(e) => set("product", e.target.value)}
            rows={3}
            placeholder="e.g. BibleChat: AI Bible study app. Ask questions about scripture, daily verses, guided prayer. Goal: installs."
            className="resize-none text-[12.5px]"
          />
        </Field>
        <Field label="creators you want">
          <Textarea
            value={q.creatorBrief ?? ""}
            onChange={(e) => set("creatorBrief", e.target.value)}
            rows={3}
            placeholder="e.g. stand-up comedians and sketch creators who joke about money; comfortable doing an ad inside a sketch; no finance gurus."
            className="resize-none text-[12.5px]"
          />
          <div className="mt-2 flex flex-wrap gap-1">
            {CREATOR_STYLES.map((st) => {
              const on = (q.creatorStyles ?? []).includes(st);
              return (
                <button
                  key={st}
                  type="button"
                  onClick={() => set("creatorStyles", toggle(q.creatorStyles, st))}
                  className={cn(
                    "rounded-sm border px-1.5 py-0.5 font-mono text-[10.5px] transition-colors",
                    on ? "border-primary/60 bg-primary/10 text-primary" : "border-border text-muted-foreground hover:text-foreground",
                  )}
                >
                  {on ? "✓ " : "+ "}
                  {st}
                </button>
              );
            })}
          </div>
        </Field>
        <Field label="target audience">
          <Textarea
            value={q.audience}
            onChange={(e) => set("audience", e.target.value)}
            rows={2}
            placeholder="e.g. students and young parents, into cooking and comedy"
            className="resize-none text-[12.5px]"
          />
        </Field>
        {/* everything past the brief: one click away */}
        <details className="group rounded-[4px] border border-border">
          <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 font-mono text-[11.5px] text-muted-foreground hover:text-foreground">
            <span className="transition group-open:rotate-90">›</span> more filters
          </summary>
          <div className="space-y-4 border-t border-border p-3">
            <div className="grid grid-cols-[1fr_auto] items-end gap-3">
              <Field label="age">
                <div className="flex items-center gap-1.5">
                  <Num value={q.ageRange?.[0] ?? null} placeholder="min" onChange={(v) => set("ageRange", [v ?? 13, q.ageRange?.[1] ?? 65])} />
                  <span className="text-muted-foreground">–</span>
                  <Num value={q.ageRange?.[1] ?? null} placeholder="max" onChange={(v) => set("ageRange", [q.ageRange?.[0] ?? 13, v ?? 65])} />
                </div>
              </Field>
              <Field label="country">
                <select
                  value={q.country}
                  onChange={(e) => set("country", e.target.value)}
                  className="h-8 rounded-lg border border-input bg-input/30 px-2 font-mono text-[12.5px]"
                >
                  {COUNTRIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <Field label="languages">
              <Chips items={LANGS} on={(l) => q.languages.includes(l)} onClick={(l) => set("languages", toggle(q.languages, l))} />
            </Field>
            <Field label="platforms">
              <div className="flex flex-wrap gap-1.5">
                {PLATFORMS.map((p) => (
                  <button
                    key={p.key}
                    type="button"
                    disabled={p.soon}
                    title={p.soon ? "coming soon" : undefined}
                    onClick={() => set("platforms", toggle(q.platforms, p.key))}
                    className={cn(
                      "rounded-[3px] border px-2.5 py-1 font-mono text-[11px] disabled:cursor-not-allowed disabled:opacity-40",
                      q.platforms.includes(p.key) ? p.tone : "border-border text-muted-foreground hover:text-foreground",
                    )}
                  >
                    {p.label}
                    {p.soon && <span className="ml-1 text-[9px]">soon</span>}
                  </button>
                ))}
              </div>
            </Field>

            <div className="space-y-3 rounded-md border border-border bg-background/40 p-3">
              <div className="label-mono text-[9.5px] text-primary/80">metrics · fetched from the platform, never guessed</div>
              <Field label={`followers ${rangeText(q.followers)}`}>
                <div className="flex flex-wrap gap-1">
                  {FOLLOWER_TIERS.map((t) => (
                    <button
                      key={t.key}
                      type="button"
                      onClick={() => clickTier(t.range)}
                      className={cn(
                        "rounded-[3px] border px-1.5 py-0.5 font-mono text-[10px]",
                        tierOn(t.range) ? "border-primary/60 bg-primary/10 text-primary" : "border-border text-muted-foreground hover:text-foreground",
                      )}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
              </Field>
              <RangeField label="typical views / post" value={q.avgViews} onChange={(v) => set("avgViews", v)} />
              <RangeField label="avg likes / post" value={q.avgLikes} onChange={(v) => set("avgLikes", v)} />
              <div className="grid grid-cols-2 gap-3">
                <Field label="min engagement %">
                  <Num value={q.minEngagement ?? null} placeholder="e.g. 3" step={0.1} onChange={(v) => set("minEngagement", v ?? undefined)} />
                </Field>
                <Field label="posted within">
                  <div className="flex gap-1">
                    {[14, 30, 60, 90].map((d) => (
                      <button
                        key={d}
                        type="button"
                        onClick={() => set("activeDays", q.activeDays === d ? undefined : d)}
                        className={cn(
                          "rounded-[3px] border px-1.5 py-1 font-mono text-[10px]",
                          q.activeDays === d ? "border-primary/60 bg-primary/10 text-primary" : "border-border text-muted-foreground",
                        )}
                      >
                        {d}d
                      </button>
                    ))}
                  </div>
                </Field>
              </div>
              <Field label="format">
                <Chips
                  items={["long", "short"]}
                  label={(f) => (f === "long" ? "long videos" : "shorts / reels")}
                  on={(f) => (q.formats ?? []).includes(f as "long" | "short")}
                  onClick={(f) => set("formats", toggle(q.formats, f as "long" | "short"))}
                />
              </Field>
            </div>

            <Field label="avoid (topics, competitor brands)">
              <div className="flex flex-wrap gap-1">
                {[...new Set([...EXCLUDES, ...(q.exclude ?? [])])].map((x) => {
                  const on = (q.exclude ?? []).includes(x);
                  return (
                    <button
                      key={x}
                      type="button"
                      onClick={() => set("exclude", toggle(q.exclude, x))}
                      className={cn(
                        "inline-flex items-center gap-1 rounded-[3px] border px-1.5 py-0.5 font-mono text-[10.5px]",
                        on ? "border-ember/50 bg-ember/10 text-ember" : "border-border text-muted-foreground hover:text-foreground",
                      )}
                    >
                      {on && <X className="size-2.5" />}
                      {x}
                    </button>
                  );
                })}
              </div>
              <Input
                value={excludeDraft}
                onChange={(e) => setExcludeDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && excludeDraft.trim()) {
                    e.preventDefault();
                    set("exclude", [...new Set([...(q.exclude ?? []), excludeDraft.trim()])]);
                    setExcludeDraft("");
                  }
                }}
                placeholder="+ competitor brand, press enter"
                className="mt-1.5 h-7 font-mono text-[11.5px]"
              />
            </Field>
            <Field label="lookalike of (optional)">
              <Input
                value={(q.seeds ?? []).join(", ")}
                onChange={(e) =>
                  set(
                    "seeds",
                    e.target.value
                      .split(",")
                      .map((s) => s.trim())
                      .filter(Boolean),
                  )
                }
                placeholder="youtube.com/@creator, @tiktokhandle"
                className="h-8 font-mono text-[11.5px]"
              />
            </Field>
            <label className="flex items-center justify-between gap-3 rounded-[4px] border border-border px-3 py-2">
              <span>
                <span className="block font-mono text-[11.5px]">Sponsor-friendly</span>
                <span className="block text-[11px] text-muted-foreground">already does sponsor reads, so their videos are Recast-ready</span>
              </span>
              <Switch checked={!!q.sponsorFriendly} onCheckedChange={(v) => set("sponsorFriendly", v)} />
            </label>
            <div className="flex items-center justify-between font-mono text-[11px] text-muted-foreground">
              <span>results</span>
              <div className="flex gap-1">
                {[10, 20, 40].map((k) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => set("limit", k)}
                    className={cn(
                      "rounded-[3px] border px-2 py-0.5",
                      q.limit === k ? "border-primary/60 bg-primary/10 text-primary" : "border-border hover:text-foreground",
                    )}
                  >
                    {k}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </details>
        <button
          type="submit"
          disabled={running}
          className="flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary font-mono text-[12px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110 disabled:opacity-50 box-glow"
        >
          {running ? <Radar className="size-4 animate-spin" /> : <Search className="size-4" />}
          {running ? "hunting" : "find creators"}
        </button>
      </form>
    </Frame>
  );
}

function rangeText(r?: Range) {
  if (!r || (r[0] == null && r[1] == null)) return "· any";
  return `· ${r[0] != null ? compact(r[0]) : "0"}–${r[1] != null ? compact(r[1]) : "∞"}`;
}

function RangeField({ label, value, onChange }: { label: string; value?: Range; onChange: (v: Range) => void }) {
  const [lo, hi] = value ?? [null, null];
  return (
    <Field label={label}>
      <div className="flex items-center gap-1.5">
        <Num value={lo} placeholder="min" onChange={(v) => onChange([v, hi])} />
        <span className="text-muted-foreground">–</span>
        <Num value={hi} placeholder="max" onChange={(v) => onChange([lo, v])} />
      </div>
    </Field>
  );
}

function Num({ value, onChange, placeholder, step }: { value: number | null; onChange: (v: number | null) => void; placeholder?: string; step?: number }) {
  return (
    <Input
      type="number"
      min={0}
      step={step}
      value={value ?? ""}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}
      className="h-8 font-mono text-[12px] tabular-nums"
    />
  );
}

function Chips({ items, on, onClick, label }: { items: string[]; on: (s: string) => boolean; onClick: (s: string) => void; label?: (s: string) => string }) {
  return (
    <div className="flex flex-wrap gap-1">
      {items.map((s) => (
        <button
          key={s}
          type="button"
          onClick={() => onClick(s)}
          className={cn(
            "rounded-[3px] border px-1.5 py-0.5 font-mono text-[10.5px]",
            on(s) ? "border-primary/60 bg-primary/10 text-primary" : "border-border text-muted-foreground hover:text-foreground",
          )}
        >
          {label ? label(s) : s}
        </button>
      ))}
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1">
      <span className="label-mono block text-[9.5px] text-muted-foreground">{label}</span>
      {children}
    </div>
  );
}

// ───────────────────────── funnel

function Funnel({ result, job, running, sample }: { result: DiscoverResult | null; job: Job | null; running: boolean; sample: boolean }) {
  const f = result?.funnel ?? { searched: 0, candidates: 0, enriched: 0, matched: 0 };
  const stage = job?.stage?.toLowerCase() ?? (running ? "plan" : "");
  const si = STAGES.findIndex((s) => stage.startsWith(s));
  const steps = [
    { k: "searched", v: f.searched, label: "results searched" },
    { k: "candidates", v: f.candidates, label: "unique accounts" },
    { k: "enriched", v: f.enriched, label: "metrics fetched" },
    { k: "matched", v: f.matched, label: "fit your brief" },
  ];
  return (
    <Frame
      index="02"
      label="hunt"
      actions={
        <div className="flex items-center gap-2">
          {sample && <span className="label-mono rounded-[2px] border border-amber/40 px-1.5 text-[9px] text-amber/90">sample output</span>}
          {running && (
            <span className="label-mono flex items-center gap-1.5 text-[10px] text-primary">
              <Loader2 className="size-3 animate-spin" /> {STAGES[Math.max(si, 0)]}
            </span>
          )}
        </div>
      }
    >
      <div className="grid grid-cols-2 gap-px bg-border md:grid-cols-4">
        {steps.map((s, i) => (
          <div key={s.k} className="relative bg-panel px-4 py-3">
            <div className={cn("font-mono text-3xl font-semibold tabular-nums", i === 3 ? "text-primary text-glow" : "text-foreground")}>{s.v}</div>
            <div className="label-mono mt-0.5 text-[9.5px] text-muted-foreground">{s.label}</div>
            {i < 3 && <ArrowRight className="absolute top-1/2 right-2 hidden size-3.5 -translate-y-1/2 text-muted-foreground/40 md:block" />}
          </div>
        ))}
      </div>
      {(running || (result && result.searchQueries.length > 0)) && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border px-4 py-2.5 font-mono text-[11px]">
          <span className="flex gap-1">
            {STAGES.map((s, i) => (
              <span
                key={s}
                className={cn(
                  "rounded-[2px] px-1.5 py-0.5 text-[9.5px] uppercase",
                  i < si || (!running && result) ? "bg-primary/15 text-primary" : i === si ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground/60",
                )}
              >
                {s}
              </span>
            ))}
          </span>
          {result?.searchQueries.map((sq) => (
            <span key={sq} className="text-muted-foreground">
              <span className="text-primary/70">›</span> {sq}
            </span>
          ))}
          {running && job?.log.length ? <span className="w-full truncate text-[10.5px] text-muted-foreground/60">{job.log.at(-1)}</span> : null}
        </div>
      )}
    </Frame>
  );
}

// ───────────────────────── results

function Results({
  result,
  running,
  sample,
  onRerank,
}: {
  result: DiscoverResult | null;
  running: boolean;
  sample: boolean;
  onRerank?: () => void;
}) {
  const shortlist = useShortlist();
  const [sort, setSort] = useState<SortKey>("fit");
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  const [onlyShortlist, setOnlyShortlist] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [showRejected, setShowRejected] = useState(false);

  if (!result && !onlyShortlist) {
    return (
      <Frame index="04" label="creators">
        <div className="flex min-h-[420px] flex-col items-center justify-center gap-3 p-8 text-center">
          <ScanSearch className={cn("size-10 text-primary/40", running && "animate-pulse")} />
          <p className="max-w-md text-[13px] text-muted-foreground">
            {running
              ? "Planning searches in the audience's language, then pulling real follower, view and like counts…"
              : "Describe who you want to reach. We search the platforms, fetch real metrics, drop what doesn't match, and rank the rest by fit."}
          </p>
          {shortlist.list.length > 0 && (
            <button type="button" onClick={() => setOnlyShortlist(true)} className="label-mono text-[10px] text-primary hover:underline">
              show shortlist ({shortlist.list.length})
            </button>
          )}
        </div>
      </Frame>
    );
  }

  const base = onlyShortlist ? shortlist.list : (result?.creators ?? []);
  const rows = base
    .filter((h) => !verifiedOnly || h.verified)
    .toSorted((a, b) => ((b[sort] as number | null) ?? -1) - ((a[sort] as number | null) ?? -1));

  const exportCsv = () => {
    const cols: (keyof CreatorHit)[] = [
      "platform", "handle", "name", "url", "country", "language", "followers", "avgViews", "avgLikes", "engagement",
      "postsPer30d", "lastPostAt", "fit", "why", "recastable", "verified",
    ];
    const esc = (v: unknown) => `"${String(v ?? "").replaceAll('"', '""')}"`;
    const csv = [cols.join(","), ...rows.map((r) => cols.map((c) => esc(r[c])).join(","))].join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    a.download = `creators-${result?.query.country ?? "shortlist"}.csv`;
    a.click();
  };

  const head = "label-mono text-[9.5px] text-muted-foreground";
  const sortBtn = (k: SortKey, label: string) => (
    <button type="button" onClick={() => setSort(k)} className={cn(head, "text-right hover:text-foreground", sort === k && "text-primary")}>
      {label}
      {sort === k && " ↓"}
    </button>
  );

  return (
    <Frame
      index="04"
      label={onlyShortlist ? `shortlist · ${rows.length}` : `creators · ${rows.length}${running ? "…" : ""}`}
      actions={
        <div className="flex items-center gap-3">
          {onRerank && !onlyShortlist && (
            <button
              type="button"
              onClick={onRerank}
              title="Re-rank these same accounts against the brief on the left. No new scraping: about 45 s."
              className="label-mono inline-flex items-center gap-1 text-[9.5px] text-primary/80 hover:text-primary"
            >
              ↻ re-rank with my brief
            </button>
          )}
          <label className="label-mono flex items-center gap-1.5 text-[9.5px] text-muted-foreground">
            verified only <Switch size="sm" checked={verifiedOnly} onCheckedChange={setVerifiedOnly} />
          </label>
          <button
            type="button"
            onClick={() => setOnlyShortlist((v) => !v)}
            className={cn("label-mono inline-flex items-center gap-1 text-[9.5px]", onlyShortlist ? "text-amber" : "text-muted-foreground hover:text-foreground")}
          >
            <Star className={cn("size-3", onlyShortlist && "fill-amber")} /> {shortlist.list.length}
          </button>
          <button type="button" onClick={exportCsv} className="label-mono inline-flex items-center gap-1 text-[9.5px] text-muted-foreground hover:text-foreground">
            <Download className="size-3" /> csv
          </button>
        </div>
      }
    >
      {!onlyShortlist && (result?.warnings?.length || result?.reusedFrom) ? (
        <div className="space-y-1 border-b border-border px-4 py-2 font-mono text-[10.5px]">
          {result?.reusedFrom && <div className="text-muted-foreground">↻ re-ranked the accounts from search {result.reusedFrom} with this brief</div>}
          {result?.warnings?.map((w) => (
            <div key={w} className="text-amber">
              ! {w}
            </div>
          ))}
        </div>
      ) : null}
      <div className="overflow-x-auto">
        <div className="min-w-[920px]">
          <div className="grid grid-cols-[34px_minmax(230px,1fr)_64px_76px_76px_70px_58px_70px_132px_92px] items-center gap-3 border-b border-border px-4 py-2">
            <span className={head}>#</span>
            <span className={head}>creator</span>
            <span className={head}>where</span>
            {sortBtn("followers", "followers")}
            {sortBtn("avgViews", "typical views")}
            {sortBtn("avgLikes", "avg likes")}
            {sortBtn("engagement", "er %")}
            <span className={cn(head, "text-right")}>last post</span>
            {sortBtn("fit", "fit")}
            <span />
          </div>
          {rows.map((h, i) => (
            <Fragment key={h.id}>
              <HitRow
                h={h}
                rank={i + 1}
                open={open === h.id}
                onToggle={() => setOpen((o) => (o === h.id ? null : h.id))}
                starred={shortlist.has(h.id)}
                onStar={() => shortlist.toggle(h)}
                brief={result?.query.product ?? ""}
                asOf={onlyShortlist ? undefined : result?.createdAt}
                sample={sample}
              />
            </Fragment>
          ))}
          {running && (
            <div className="flex items-center gap-2 px-4 py-3 font-mono text-[11px] text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin text-primary" /> more creators coming in…
            </div>
          )}
        </div>
      </div>
      {!onlyShortlist && result && result.rejected.length > 0 && (
        <div className="border-t border-border px-4 py-2.5">
          <button
            type="button"
            onClick={() => setShowRejected((v) => !v)}
            className="label-mono inline-flex items-center gap-1.5 text-[9.5px] text-muted-foreground hover:text-foreground"
          >
            <ChevronDown className={cn("size-3 transition", showRejected && "rotate-180")} /> {result.rejected.length} filtered out · why
          </button>
          {showRejected && (
            <div className="mt-2 grid max-h-56 gap-x-6 gap-y-1 overflow-y-auto font-mono text-[11px] md:grid-cols-2">
              {result.rejected.map((r) => (
                <div key={`${r.platform}:${r.handle}`} className="flex gap-2 truncate">
                  <span className="truncate text-foreground/80">{r.handle}</span>
                  <span className="truncate text-muted-foreground">{r.reason}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </Frame>
  );
}

function HitRow({
  h,
  rank,
  open,
  onToggle,
  starred,
  onStar,
  brief,
  asOf,
  sample,
}: {
  h: CreatorHit;
  rank: number;
  open: boolean;
  onToggle: () => void;
  starred: boolean;
  onStar: () => void;
  brief: string;
  /** ISO time of the search: "days ago" is relative to it (keeps render pure) */
  asOf?: string;
  sample: boolean;
}) {
  const router = useRouter();
  const [scanning, setScanning] = useState(false);
  const deepScan = async () => {
    if (sample) return toast("Sample row: run a real search first");
    setScanning(true);
    try {
      const { scanId, job } = await api.scan([h.url], brief, 6);
      router.push(`/scanner?mode=scan&scan=${scanId}&job=${job.id}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "scan failed");
      setScanning(false);
    }
  };
  const negotiate = () =>
    router.push(`/negotiator?creator=${encodeURIComponent(h.name || h.handle)}&brief=${encodeURIComponent(brief)}`);
  const days = h.lastPostAt && asOf ? Math.round((new Date(asOf).getTime() - new Date(h.lastPostAt).getTime()) / 86_400_000) : null;

  return (
    <div className={cn("border-b border-border/70 animate-in fade-in slide-in-from-bottom-1 duration-500", open && "bg-primary/[0.03]")}>
      <div
        role="button"
        tabIndex={0}
        onClick={onToggle}
        onKeyDown={(e) => e.key === "Enter" && onToggle()}
        className="grid cursor-pointer grid-cols-[34px_minmax(230px,1fr)_64px_76px_76px_70px_58px_70px_132px_92px] items-center gap-3 px-4 py-2.5 hover:bg-muted/40"
      >
        <span className="font-mono text-[11px] text-muted-foreground tabular-nums">{String(rank).padStart(2, "0")}</span>
        <span className="flex min-w-0 items-center gap-2.5">
          <Avatar h={h} />
          <span className="min-w-0">
            <span className="flex items-center gap-1.5">
              <span className="truncate text-[13px] font-medium">{h.name}</span>
              {h.verified && <BadgeCheck className="size-3.5 shrink-0 text-primary" aria-label="metrics fetched from the platform" />}
              {h.recastable && (
                <span className="shrink-0 rounded-[2px] border border-violet/50 px-1 font-mono text-[8.5px] text-violet uppercase" title="Has sponsor reads: Recast-ready">
                  recast
                </span>
              )}
            </span>
            <span className="flex items-center gap-1.5 font-mono text-[10.5px] text-muted-foreground">
              <span className={cn("rounded-[2px] border px-1 text-[8.5px] uppercase", PLATFORM_TONE[h.platform])}>{h.platform}</span>
              <span className="truncate">{h.handle}</span>
            </span>
          </span>
        </span>
        <span
          className="font-mono text-[11px] uppercase text-muted-foreground"
          title={h.country ? `country ${h.country}` : "country not public · matched by content language"}
        >
          {[h.country, h.language && `${h.language} lang`].filter(Boolean).join(" · ") || "—"}
        </span>
        <Metric v={h.followers} />
        <Metric v={h.avgViews} hint={h.platform === "instagram" && h.avgViews == null ? "Instagram hides views" : h.viewsBasis ? `typical views: ${viewsBasisText(h.viewsBasis)}` : undefined} />
        <Metric v={h.avgLikes} />
        <span
          className="text-right font-mono text-[12px] tabular-nums"
          title={h.engagementBasis === "followers" ? "likes ÷ followers (Instagram hides views)" : "likes ÷ views"}
        >
          {h.engagement == null ? "—" : h.engagement.toFixed(1)}
          {h.engagement != null && h.engagementBasis === "followers" && <sup className="ml-0.5 text-[8px] text-muted-foreground">f</sup>}
        </span>
        <span className={cn("text-right font-mono text-[11px] tabular-nums", days != null && days > 30 ? "text-amber" : "text-muted-foreground")}>
          {days != null ? (days <= 0 ? "today" : `${days}d ago`) : h.lastPostAt ? h.lastPostAt.slice(5, 10) : "—"}
        </span>
        <span
          className="flex items-center justify-end gap-2"
          title={
            h.fitParts
              ? `style ${h.fitParts.style} · product ${h.fitParts.product}${h.fitParts.promoBonus ? ` · promos ${h.fitParts.promoBonus > 0 ? "+" : ""}${h.fitParts.promoBonus}` : ""}`
              : undefined
          }
        >
          <span className="h-1.5 w-16 overflow-hidden rounded-full bg-muted">
            <span className={cn("block h-full", h.fit >= 80 ? "bg-primary" : h.fit >= 60 ? "bg-amber" : "bg-muted-foreground")} style={{ width: `${h.fit}%` }} />
          </span>
          <span className={cn("w-7 text-right font-mono text-[14px] font-semibold tabular-nums", fitTone(h.fit))}>{h.fit}</span>
        </span>
        <span className="flex items-center justify-end gap-1" onClick={(e) => e.stopPropagation()}>
          <IconBtn title={starred ? "remove from shortlist" : "shortlist"} onClick={onStar}>
            <Star className={cn("size-3.5", starred && "fill-amber text-amber")} />
          </IconBtn>
          <IconBtn title="deep scan this creator" onClick={deepScan}>
            {scanning ? <Loader2 className="size-3.5 animate-spin" /> : <ScanSearch className="size-3.5" />}
          </IconBtn>
          <IconBtn title="negotiate" onClick={negotiate}>
            <Handshake className="size-3.5" />
          </IconBtn>
        </span>
      </div>
      {!open && h.why && <div className="-mt-1 truncate px-4 pb-2 pl-[58px] text-[12px] text-muted-foreground">{h.why}</div>}
      {open && <HitDetail h={h} />}
    </div>
  );
}

function HitDetail({ h }: { h: CreatorHit }) {
  return (
    <div className="grid gap-5 px-4 pt-1 pb-4 pl-[58px] lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <div className="space-y-3">
        <p className="text-[13.5px] leading-snug">{h.why}</p>
        {h.reasons.length > 0 && (
          <ul className="space-y-1">
            {h.reasons.map((r) => (
              <li key={r} className="flex gap-2 text-[12.5px] text-foreground/85">
                <Sparkles className="mt-0.5 size-3 shrink-0 text-violet" /> {r}
              </li>
            ))}
          </ul>
        )}
        {h.risks.length > 0 && (
          <ul className="space-y-1">
            {h.risks.map((r) => (
              <li key={r} className="flex gap-2 text-[12.5px] text-amber/90">
                <ShieldAlert className="mt-0.5 size-3 shrink-0" /> {r}
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap gap-1">
          {h.tags.map((t) => (
            <span key={t} className="rounded-[3px] border border-border px-1.5 py-0.5 font-mono text-[10px] text-foreground/75">
              {t}
            </span>
          ))}
          {[...new Set([...h.pastSponsors, ...(h.pastBrands ?? [])])].map((s) => (
            <span key={s} className="rounded-[3px] border border-amber/40 bg-amber/10 px-1.5 py-0.5 font-mono text-[10px] text-amber">
              ad · {s}
            </span>
          ))}
        </div>
        <div className="space-y-0.5 font-mono text-[10.5px] text-muted-foreground">
          {h.styleFit != null && <div>style fit › {h.styleFit}/100 against your creator brief</div>}
          {h.promoPosts != null && (
            <div>
              paid promos › {h.promoPosts} of last {h.sampled || h.recent.length} posts
            </div>
          )}
          {h.audienceEst && <div>audience (est.) › {h.audienceEst}</div>}
          <div>
            metrics › {h.verified ? `${h.metricsSource} · last ${h.sampled} posts` : "not available for this account"}
            {h.postsPer30d != null && ` · ${h.postsPer30d} posts / 30d`}
            {h.engagementBasis === "followers" && " · ER = likes ÷ followers (Instagram hides views)"}
          </div>
          <a href={h.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-primary/80 hover:text-primary">
            open profile <ArrowRight className="size-3" />
          </a>
        </div>
      </div>
      {h.recent.length > 0 && (
        <div>
          <SectionLabel>recent</SectionLabel>
          <div className="mt-2 grid grid-cols-3 gap-2">
            {h.recent.slice(0, 3).map((r) => (
              <a key={r.url} href={r.url} target="_blank" rel="noreferrer" className="group block">
                <div className="aspect-video overflow-hidden rounded-[3px] bg-muted">
                  {r.thumb && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={r.thumb} alt="" referrerPolicy="no-referrer" loading="lazy" className="size-full object-cover opacity-90 group-hover:opacity-100" />
                  )}
                </div>
                <div className="mt-1 line-clamp-2 text-[11px] leading-tight">{r.title}</div>
                <div className="font-mono text-[9.5px] text-muted-foreground">
                  {r.views != null && `${compact(r.views)} views`}
                  {r.likes != null && ` · ${compact(r.likes)} likes`}
                </div>
              </a>
            ))}
          </div>
          {h.recastable && (
            <div className="mt-3 flex items-center gap-2 rounded-[4px] border border-violet/40 bg-violet/[0.06] px-3 py-2 text-[12px] text-violet">
              <Clapperboard className="size-3.5 shrink-0" /> Already does sponsor reads: their past ads can be re-sponsored with Recast.
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Avatar({ h }: { h: CreatorHit }) {
  return h.avatar ? (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={h.avatar} alt="" referrerPolicy="no-referrer" className="size-8 shrink-0 rounded-full border border-border object-cover" />
  ) : (
    <span className="flex size-8 shrink-0 items-center justify-center rounded-full border border-border bg-muted font-mono text-[11px] text-muted-foreground uppercase">
      {(h.name || h.handle).replace("@", "").slice(0, 2)}
    </span>
  );
}

function Metric({ v, hint }: { v: number | null; hint?: string }) {
  return (
    <span title={hint} className={cn("text-right font-mono text-[12px] tabular-nums", v == null && "text-muted-foreground/50")}>
      {v == null && hint ? "n/a" : n(v)}
    </span>
  );
}

function IconBtn({ title, onClick, children }: { title: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      title={title}
      onClick={onClick}
      className="flex size-7 items-center justify-center rounded-[3px] text-muted-foreground hover:bg-muted hover:text-foreground"
    >
      {children}
    </button>
  );
}
