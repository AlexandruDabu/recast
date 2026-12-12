"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";
import { ArrowRight, AtSign, Clapperboard, Eye, Handshake, Loader2, Radar, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import { Frame, SectionLabel } from "@/components/hack/frame";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError, pollJob, type Job } from "@/lib/api";
import { compact, duration, SAMPLE_SCAN, type MoneyRange, viewsBasisText, type ScanReport, type ScanVideo } from "@/lib/growth";
import { cn } from "@/lib/utils";

const STAGES = [
  { key: "resolve", label: "resolving handles → latest videos" },
  { key: "fetch", label: "fetching audio + frames" },
  { key: "transcribe", label: "transcribing (scribe v2)" },
  { key: "watch", label: "watching frames (claude vision)" },
  { key: "score", label: "scoring vs brief" },
];

const DEMO_BRIEF =
  "AURUM: premium dessert brand launching in Romania. Target 18–34, fun and family-friendly creators, food or lifestyle content, no gambling or alcohol.";

const scoreTone = (s: number) => (s >= 75 ? "text-primary" : s >= 50 ? "text-amber" : "text-ember");
const scoreStroke = (s: number) => (s >= 75 ? "var(--signal)" : s >= 50 ? "var(--amber)" : "var(--ember)");

export function ScannerView() {
  const router = useRouter();
  const search = useSearchParams();
  const openId = search.get("id");
  const runScanId = search.get("scan");
  const runJobId = search.get("job");

  const [urls, setUrls] = useState("");
  const [brief, setBrief] = useState("");
  const [maxVideos, setMaxVideos] = useState(6);
  const [state, setState] = useState<"idle" | "scanning" | "done" | "error">(openId || runJobId ? "scanning" : "idle");
  const [job, setJob] = useState<Job | null>(null);
  const [report, setReport] = useState<ScanReport | null>(null);
  const [sample, setSample] = useState(false);
  const [recent, setRecent] = useState<ScanReport[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.scans().then(setRecent, () => setRecent([]));
  }, []);

  useEffect(() => {
    if (!openId) return;
    let off = false;
    const isSample = openId === "sample";
    (isSample ? Promise.resolve(SAMPLE_SCAN) : api.scanReport(openId)).then(
      (r) => {
        if (off) return;
        setReport(r);
        setSample(isSample);
        setState("done");
      },
      () => !off && setState("idle"),
    );
    return () => {
      off = true;
    };
  }, [openId]);

  // a scan started elsewhere (Discover → deep scan): follow its job, then open the report
  useEffect(() => {
    if (!runScanId || !runJobId) return;
    let off = false;
    pollJob(runJobId, (j) => !off && setJob(j), 1500)
      .then(async (done) => {
        if (off) return;
        if (done.status === "error") throw new ApiError(done.error ?? "scan failed", 500);
        const r = await api.scanReport(runScanId);
        if (off) return;
        setReport(r);
        setSample(false);
        setState("done");
        router.replace(`/scanner?mode=scan&id=${runScanId}`, { scroll: false });
      })
      .catch((e) => {
        if (off) return;
        setError(e instanceof Error ? e.message : "scan failed");
        setState("error");
      });
    return () => {
      off = true;
    };
  }, [runScanId, runJobId, router]);

  const run = async () => {
    const list = urls
      .split(/[\n,]+/)
      .map((u) => u.trim())
      .filter(Boolean);
    if (!list.length || !brief.trim()) {
      toast.error("Add at least one handle or link, and a brand brief.");
      return;
    }
    setState("scanning");
    setError(null);
    setReport(null);
    setJob(null);
    try {
      const { scanId, job: j } = await api.scan(list, brief.trim(), maxVideos);
      setJob(j);
      const done = await pollJob(j.id, setJob, 1500);
      if (done.status === "error") throw new ApiError(done.error ?? done.log.at(-1) ?? "scan failed", 500);
      const r = await api.scanReport(scanId);
      setReport(r);
      setSample(false);
      setState("done");
      setRecent((xs) => [r, ...xs.filter((x) => x.id !== r.id)]);
      router.replace(`/scanner?mode=scan&id=${scanId}`, { scroll: false });
    } catch (e) {
      const offline = e instanceof ApiError && (!e.status || e.status === 404);
      if (offline) {
        toast("Scanner backend offline: showing sample output");
        setReport(SAMPLE_SCAN);
        setSample(true);
        setState("done");
      } else {
        setError(e instanceof Error ? e.message : "scan failed");
        setState("error");
      }
    }
  };

  const stageIdx = job ? STAGES.findIndex((s) => job.stage?.toLowerCase().startsWith(s.key)) : -1;

  return (
    <div>
      <div className="grid gap-4 lg:grid-cols-[380px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Frame index="01" label="target">
            <form
              className="space-y-4 p-4"
              onSubmit={(e) => {
                e.preventDefault();
                run();
              }}
            >
              <label className="block space-y-1.5">
                <span className="label-mono text-[10px] text-muted-foreground">channel / profile / video links</span>
                <div className="relative">
                  <AtSign className="absolute top-3 left-3 size-3.5 text-primary" />
                  <Textarea
                    value={urls}
                    onChange={(e) => setUrls(e.target.value)}
                    rows={3}
                    placeholder={"https://www.youtube.com/@channel\nhttps://www.tiktok.com/@creator/video/…"}
                    className="resize-none pl-8 font-mono text-[12px]"
                  />
                </div>
              </label>
              <label className="block space-y-1.5">
                <span className="flex items-center justify-between">
                  <span className="label-mono text-[10px] text-muted-foreground">brand brief</span>
                  <button type="button" onClick={() => setBrief(DEMO_BRIEF)} className="label-mono text-[9.5px] text-primary/70 hover:text-primary">
                    use aurum brief
                  </button>
                </span>
                <Textarea
                  value={brief}
                  onChange={(e) => setBrief(e.target.value)}
                  rows={5}
                  placeholder="Who you are, what you launch, who you want to reach, what's off-limits."
                  className="resize-none text-[13px]"
                />
              </label>
              <div className="flex items-center justify-between font-mono text-[11px] text-muted-foreground">
                <span>videos to watch</span>
                <div className="flex gap-1">
                  {[4, 6, 10].map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => setMaxVideos(n)}
                      className={cn(
                        "rounded-[3px] border px-2 py-0.5",
                        maxVideos === n ? "border-primary/60 bg-primary/10 text-primary" : "border-border hover:text-foreground",
                      )}
                    >
                      {n}
                    </button>
                  ))}
                </div>
              </div>
              <button
                type="submit"
                disabled={state === "scanning"}
                className="flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary font-mono text-[12px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110 disabled:opacity-50 box-glow"
              >
                <Radar className={cn("size-4", state === "scanning" && "animate-spin")} />
                {state === "scanning" ? "scanning" : "run scan"}
              </button>

              {state === "scanning" && job && (
                <div className="space-y-2">
                  <div className="h-1 overflow-hidden rounded-full bg-muted">
                    <div className="h-full bg-primary transition-[width] duration-500" style={{ width: `${Math.round(job.progress * 100)}%` }} />
                  </div>
                  <div className="space-y-1 border-l border-primary/30 pl-3 font-mono text-[11px]">
                    {STAGES.map((s, i) => (
                      <div
                        key={s.key}
                        className={cn(
                          i < stageIdx ? "text-primary/90" : i === stageIdx ? "text-foreground" : "text-muted-foreground/50",
                          "flex items-center gap-1.5",
                        )}
                      >
                        {i < stageIdx ? "✓" : i === stageIdx ? <Loader2 className="size-3 animate-spin text-primary" /> : "·"} {s.label}
                      </div>
                    ))}
                  </div>
                  {job.log.length > 0 && (
                    <div className="truncate font-mono text-[10.5px] text-muted-foreground/70">› {job.log.at(-1)}</div>
                  )}
                </div>
              )}
              {state === "error" && error && (
                <div className="rounded-[4px] border border-ember/40 bg-ember/10 p-2.5 font-mono text-[11px] text-ember">{error}</div>
              )}
            </form>
          </Frame>

          {recent.length > 0 && (
            <Frame index="03" label="recent scans" bodyClassName="divide-y divide-border">
              {recent.slice(0, 6).map((r) => (
                <Link
                  key={r.id}
                  href={`/scanner?mode=scan&id=${r.id}`}
                  scroll={false}
                  className={cn("flex items-center gap-3 px-4 py-2.5 hover:bg-muted/50", report?.id === r.id && "bg-primary/5")}
                >
                  <span className={cn("w-8 font-mono text-[15px] font-semibold tabular-nums", scoreTone(r.score))}>{r.score}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-mono text-[12px]">{r.name || r.handle}</span>
                    <span className="block truncate text-[11px] text-muted-foreground">{r.brief}</span>
                  </span>
                </Link>
              ))}
            </Frame>
          )}
        </div>

        <Frame
          index="02"
          label="fit report"
          actions={
            sample ? (
              <span className="label-mono rounded-[2px] border border-amber/40 px-1.5 text-[9px] text-amber/90" title="Backend offline: sample data">
                sample output
              </span>
            ) : report ? (
              <span className="label-mono text-[9.5px] text-muted-foreground">
                {report.videos.length} videos watched · {new Date(report.createdAt).toLocaleString()}
              </span>
            ) : null
          }
        >
          {state !== "done" || !report ? (
            <div className="flex min-h-[460px] flex-col items-center justify-center gap-3 p-8 text-center">
              <Radar className={cn("size-10 text-primary/40", state === "scanning" && "animate-pulse")} />
              <p className="max-w-sm text-[13px] text-muted-foreground">
                {state === "scanning"
                  ? "Watching their latest videos. This takes a few minutes."
                  : "Results show up here: fit score, audience read, brand safety with evidence, past sponsors, and videos worth re-sponsoring."}
              </p>
            </div>
          ) : (
            <ReportView r={report} sample={sample} />
          )}
        </Frame>
      </div>
    </div>
  );
}

function ReportView({ r, sample }: { r: ScanReport; sample: boolean }) {
  const C = 2 * Math.PI * 52;
  const byId = new Map(r.videos.map((v) => [v.id, v]));
  return (
    <div className="space-y-6 p-5">
      <div className="grid gap-6 md:grid-cols-[180px_minmax(0,1fr)]">
        <div className="flex flex-col items-center gap-2">
          <div className="relative size-36">
            <svg viewBox="0 0 120 120" className="size-full -rotate-90">
              <circle cx="60" cy="60" r="52" fill="none" stroke="var(--muted)" strokeWidth="6" />
              <circle
                cx="60"
                cy="60"
                r="52"
                fill="none"
                stroke={scoreStroke(r.score)}
                strokeWidth="6"
                strokeLinecap="round"
                strokeDasharray={C}
                strokeDashoffset={C * (1 - r.score / 100)}
                style={{ filter: `drop-shadow(0 0 6px ${scoreStroke(r.score)})` }}
              />
            </svg>
            <div className="absolute inset-0 flex flex-col items-center justify-center">
              <span className={cn("font-mono text-4xl font-bold text-glow", scoreTone(r.score))}>{r.score}</span>
              <span className="label-mono text-[9px] text-muted-foreground">fit score</span>
            </div>
          </div>
        </div>

        <div className="min-w-0 space-y-3">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 font-mono">
            <span className="text-[18px] font-semibold">{r.name || r.handle}</span>
            {r.name && <span className="text-[12px] text-muted-foreground">{r.handle}</span>}
            <span className="text-[11px] text-muted-foreground">
              {r.platform}
              {r.followers ? ` · ${compact(r.followers)} followers` : ""} · {r.language}
            </span>
          </div>
          <p className="text-[15.5px] leading-snug font-medium">{r.verdict}</p>
          <p className="text-[12px] text-muted-foreground">
            <span className="text-muted-foreground/60">brief › </span>
            {r.brief}
          </p>
          <div className="flex flex-wrap gap-2 pt-1">
            <Link
              href={sample ? "/negotiator" : `/negotiator?creator=${encodeURIComponent(r.handle ?? r.name ?? "")}`}
              className="label-mono inline-flex items-center gap-2 rounded-sm bg-primary px-3 py-2 text-[10.5px] text-primary-foreground hover:brightness-110"
            >
              <Handshake className="size-3.5" /> negotiate a deal <ArrowRight className="size-3" />
            </Link>
            {r.rate && <RangeChip label={r.value ? "likely ask" : "est. rate"} m={r.rate} />}
            {r.value && <RangeChip label="worth to you" m={r.value} tone="text-primary" />}
          </div>
          {r.rate && r.value && r.value.high < r.rate.low && (
            <p className="font-mono text-[11px] text-muted-foreground">
              › their ask is above what the views alone are worth: you&apos;d pay ~{fmtMoney(r.rate.low - r.value.high, r.rate.currency)}+ for reach and
              name. The negotiator starts from the value and works up.
            </p>
          )}
          {r.rateInputs && (
            <p className="font-mono text-[10.5px] text-muted-foreground/70">
              {r.rateInputs.followers != null ? `${compact(r.rateInputs.followers)} followers` : "followers n/a"} · typical{" "}
              <span className="text-foreground/80">{compact(r.rateInputs.typicalViews ?? r.rateInputs.medianViews ?? 0)} views</span>{" "}
              · {viewsBasisText(r.rateInputs.viewsBasis)} · tier {r.rateInputs.tier}
              {r.rateInputs.sponsoredPosts ? ` · ${r.rateInputs.sponsoredPosts} brand deals seen` : ""}
            </p>
          )}
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <div className="space-y-5">
          <div>
            <SectionLabel>audience (est.)</SectionLabel>
            <div className="mt-3 space-y-2">
              {r.audience.map((a) => (
                <div key={a.label} className="grid grid-cols-[88px_minmax(0,1fr)_40px] items-center gap-3 font-mono text-[11px]">
                  <span className="truncate text-muted-foreground" title={a.label}>
                    {a.label}
                  </span>
                  <span className="h-1.5 overflow-hidden rounded-full bg-muted">
                    <span className="block h-full bg-cyan" style={{ width: `${a.value * 100}%` }} />
                  </span>
                  <span className="text-right tabular-nums">{Math.round(a.value * 100)}%</span>
                </div>
              ))}
            </div>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {r.style.map((s) => (
              <span key={s} className="rounded-[3px] border border-border px-2 py-0.5 font-mono text-[10.5px] text-foreground/80">
                {s}
              </span>
            ))}
          </div>
          {r.pastSponsors.length > 0 && (
            <div>
              <SectionLabel>past sponsors</SectionLabel>
              <div className="mt-3 flex flex-wrap gap-1.5">
                {r.pastSponsors.map((s) => (
                  <span key={s} className="rounded-[3px] border border-amber/40 bg-amber/10 px-2 py-0.5 font-mono text-[10.5px] text-amber">
                    {s}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>

        <div className="space-y-5">
          <div>
            <SectionLabel>brand safety</SectionLabel>
            <ul className="mt-3 space-y-2">
              {r.flags.map((f) => (
                <li key={f.text} className="flex items-start gap-2 text-[13px]">
                  {f.ok ? <ShieldCheck className="mt-0.5 size-4 shrink-0 text-primary" /> : <ShieldAlert className="mt-0.5 size-4 shrink-0 text-amber" />}
                  <span className={f.ok ? "text-foreground/85" : "text-amber/90"}>
                    {f.text} <Evidence v={f.videoId ? byId.get(f.videoId) : undefined} t={f.t} />
                  </span>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <SectionLabel>why</SectionLabel>
            <ul className="mt-3 space-y-2">
              {r.reasons.map((x) => (
                <li key={x.text} className="flex items-start gap-2 text-[13px] text-foreground/85">
                  <Sparkles className="mt-0.5 size-3.5 shrink-0 text-violet" />
                  <span>
                    {x.text} <Evidence v={x.videoId ? byId.get(x.videoId) : undefined} t={x.t} />
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>

      {r.recast.length > 0 && <RecastCandidates r={r} byId={byId} />}

      {r.videos.length > 0 && (
        <div>
          <SectionLabel>videos watched</SectionLabel>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {r.videos.map((v) => (
              <VideoCard key={v.id} v={v} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function atTime(url: string, t?: number) {
  if (t == null) return url;
  return `${url}${url.includes("?") ? "&" : "?"}t=${Math.floor(t)}`;
}

function Evidence({ v, t }: { v?: ScanVideo; t?: number }) {
  if (!v) return null;
  return (
    <a
      href={atTime(v.url, t)}
      target="_blank"
      rel="noreferrer"
      className="ml-1 inline-flex max-w-[220px] items-center gap-1 align-middle font-mono text-[10px] text-muted-foreground hover:text-primary"
      title={v.title}
    >
      <Eye className="size-3 shrink-0" />
      <span className="truncate">{v.title}</span>
      {t != null && <span className="text-primary/70">@{duration(t)}</span>}
    </a>
  );
}

function VideoCard({ v }: { v: ScanVideo }) {
  return (
    <a href={v.url} target="_blank" rel="noreferrer" className="group overflow-hidden rounded-md border border-border bg-panel/60 hover:border-primary/40">
      <div className="relative aspect-video bg-muted">
        {v.poster && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={v.poster} alt="" className="size-full object-cover opacity-90 transition group-hover:opacity-100" loading="lazy" />
        )}
        <span className="absolute right-1.5 bottom-1.5 rounded-[2px] bg-black/75 px-1 font-mono text-[10px]">{duration(v.duration)}</span>
        {v.sponsor && (
          <span className="absolute top-1.5 left-1.5 rounded-[2px] bg-amber px-1.5 font-mono text-[9.5px] font-semibold text-black uppercase">
            sponsored · {v.sponsor}
          </span>
        )}
        <span
          className={cn("absolute top-1.5 right-1.5 rounded-[2px] bg-black/75 px-1.5 font-mono text-[10px] font-semibold", scoreTone(v.fit))}
        >
          fit {v.fit}
        </span>
      </div>
      <div className="space-y-1 p-3">
        <div className="line-clamp-2 text-[13px] leading-snug font-medium">{v.title}</div>
        <div className="font-mono text-[10.5px] text-muted-foreground">
          {v.views != null ? `${compact(v.views)} views` : "views n/a"}
          {v.postedAt ? ` · ${v.postedAt.slice(0, 10)}` : ""}
        </div>
        <p className="line-clamp-2 text-[12px] text-muted-foreground">{v.summary}</p>
      </div>
    </a>
  );
}

function RecastCandidates({ r, byId }: { r: ScanReport; byId: Map<string, ScanVideo> }) {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const send = async (videoId: string) => {
    setBusy(videoId);
    try {
      const { project, job } = await api.scanRecast(r.id, videoId);
      toast.success("Sponsor segment cut: opening the Studio");
      router.push(`/studio/${project.id}?job=${job.id}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "could not create project");
      setBusy(null);
    }
  };
  return (
    <div className="rounded-md border border-primary/30 bg-primary/[0.04] p-4">
      <div className="label-mono flex items-center gap-2 text-primary">
        <Clapperboard className="size-3.5" /> re-sponsor their back catalogue
      </div>
      <p className="mt-1 text-[12.5px] text-muted-foreground">These videos already carry a sponsor. Recast them for your brand instead of shooting new ones.</p>
      <div className="mt-3 space-y-2">
        {r.recast.map((c) => {
          const v = byId.get(c.videoId);
          return (
            <div key={c.videoId} className="flex items-center gap-3 rounded-[4px] border border-border bg-panel/70 p-2.5">
              {v?.poster && (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={v.poster} alt="" className="aspect-video w-24 shrink-0 rounded-[2px] object-cover" />
              )}
              <div className="min-w-0 flex-1">
                <div className="truncate text-[13px] font-medium">{v?.title ?? c.videoId}</div>
                <div className="line-clamp-2 text-[12px] text-muted-foreground">{c.why}</div>
              </div>
              <button
                type="button"
                disabled={!!busy}
                onClick={() => send(c.videoId)}
                className="label-mono inline-flex shrink-0 items-center gap-1.5 rounded-sm border border-primary/50 px-3 py-1.5 text-[10px] text-primary hover:bg-primary/10 disabled:opacity-50"
              >
                {busy === c.videoId ? <Loader2 className="size-3 animate-spin" /> : <Clapperboard className="size-3" />}
                {busy === c.videoId ? "cutting segment" : "send to recast"}
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}

const fmtMoney = (n: number, currency: string) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency, maximumFractionDigits: 0 }).format(n);

function RangeChip({ label, m, tone }: { label: string; m: MoneyRange; tone?: string }) {
  return (
    <span title={m.basis} className="inline-flex cursor-help items-center gap-1.5 rounded-sm border border-border px-3 py-2 font-mono text-[11px] text-muted-foreground">
      {label}{" "}
      <span className={tone ?? "text-foreground"}>
        {fmtMoney(m.low, m.currency)}–{fmtMoney(m.high, m.currency)}
      </span>
    </span>
  );
}
