"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { toast } from "sonner";
import { Bot, FolderOpen, ListChecks } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Brackets } from "@/components/hack/frame";
import { api, pollJob, type Job, type Render } from "@/lib/api";
import { greeting, simulateDirector } from "@/lib/director-sim";
import { laptopOnline, replayDirector, SHOWCASE, useLaptop } from "@/lib/showcase";
import { JOB_EVENT, trackJob, type JobEvent } from "@/lib/job-tracker";
import type { ChatMessage, PlanItem, Project } from "@/lib/types";
import { cn } from "@/lib/utils";
import { VideoStage } from "./video-stage";
import { Timeline } from "./timeline";
import { TranscriptStrip } from "./transcript-strip";
import { PromoCard } from "./promo-card";
import { DirectorChat } from "./director-chat";
import { EditPlan } from "./edit-plan";
import { AssetsPanel } from "./assets-panel";
import { ResultView } from "./result-view";
import { AnalyzeConsole } from "./analyze-console";
import { PreviewDialog, type PreviewFrame } from "./preview-dialog";
import { VersionsStrip } from "./versions-strip";

type Tab = "director" | "plan" | "assets";
type Mode = "connecting" | "live" | "demo";

const now = () => new Date().toLocaleTimeString("en-GB", { hour12: false });

export function StudioShell({ id, initial }: { id: string; initial: Project | null }) {
  const search = useSearchParams();
  const videoRef = useRef<HTMLVideoElement>(null);

  const [project, setProject] = useState<Project | null>(initial);
  const [mode, setMode] = useState<Mode>("connecting");
  const [analyzeJob, setAnalyzeJob] = useState<Job | null>(null);

  const startAt = Math.max(0, Number(search.get("t")) || 0);
  const [time, setTime] = useState(startAt);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(false);
  const [overlays, setOverlays] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(initial?.moments[0]?.id ?? null);

  const [tab, setTab] = useState<Tab>("director");
  const [messages, setMessages] = useState<ChatMessage[]>(() => (initial ? [greeting(initial)] : []));
  const [thinking, setThinking] = useState(false);
  const [plan, setPlan] = useState<PlanItem[]>([]);
  const [assetIds, setAssetIds] = useState<string[]>([]);

  const [renderJob, setRenderJob] = useState<Job | null>(null);
  const [render, setRender] = useState<Render | null>(null);
  const [renders, setRenders] = useState<Render[]>([]);
  const [compareLeft, setCompareLeft] = useState<string | null>(null); // null = original
  const [previewFrames, setPreviewFrames] = useState<PreviewFrame[]>([]);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [view, setView] = useState<"source" | "ab">("source");
  const laptop = useLaptop(); // showcase: is the laptop bridge up?

  // ── connect to backend, fall back to fixtures ───────────────────────────
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const live = await api.project(id);
        if (cancelled) return;
        setProject(live);
        setMode("live");
        setMessages((m) => (m.length ? m : [greeting(live)]));
        setSelectedId((s) => s ?? live.moments[0]?.id ?? null);
        // reopen where the last session left off: saved Director chat, plan and versions
        const [rs, history, saved] = await Promise.all([
          api.renders(id).catch(() => [] as Render[]),
          api.chat(id).catch(() => [] as ChatMessage[]),
          api.savedPlan(id).catch(() => [] as PlanItem[]),
        ]);
        if (cancelled) return;
        const done = rs.filter((r) => r.status === "done" && r.output);
        setRenders(done);
        const active = rs.find((r) => (r.status === "running" || r.status === "queued") && r.jobId);
        if (active?.jobId) {
          const jobId = active.jobId;
          trackJob({ id: jobId, label: `Recast v${active.version}`, href: `/studio/${id}`, startedAt: Date.parse(active.createdAt) });
          // follow it here too, alongside the rest of the load: RECAST and the chat stay locked until this version is done
          void (async () => {
            for (let misses = 0; !cancelled; ) {
              try {
                const j = await api.job(jobId);
                misses = 0;
                if (cancelled) return;
                setRenderJob(j);
                if (j.status === "done" || j.status === "error") {
                  setTimeout(() => !cancelled && setRenderJob(null), 800);
                  return;
                }
              } catch {
                if (++misses > 40) return setRenderJob(null);
              }
              await new Promise((r) => setTimeout(r, 2000));
            }
          })();
        }
        if (done.length) {
          const newest = done.at(-1)!;
          setRender(newest);
          // a version made live (not part of the prepared sample) opens straight away
          if (!newest.sample) setView("ab");
        }
        if (history.length > 1) setMessages(history);
        if (saved.length) setPlan((p) => (p.length ? p : saved));
      } catch {
        if (!cancelled) setMode("demo");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [id]);

  // ── a render finished (job bar saw it, maybe after a refresh): show the new version ──
  useEffect(() => {
    const onJob = async (e: Event) => {
      const { id: jobId, status } = (e as JobEvent).detail;
      if (status !== "done") return;
      const rs = await api.renders(id).catch(() => null);
      if (!rs) return;
      const done = rs.filter((r) => r.status === "done" && r.output);
      setRenders(done);
      const r = done.find((x) => x.jobId === jobId) ?? done.at(-1);
      if (r) {
        setRender(r);
        setCompareLeft(null);
        setView("ab");
      }
    };
    window.addEventListener(JOB_EVENT, onJob);
    return () => window.removeEventListener(JOB_EVENT, onJob);
  }, [id]);

  // ── follow an analyze job (?job=…) ──────────────────────────────────────
  useEffect(() => {
    const jobId = search.get("job");
    if (!jobId) return;
    let cancelled = false;
    pollJob(jobId, (j) => !cancelled && setAnalyzeJob(j))
      .then(async (j) => {
        if (cancelled || j.status !== "done") return;
        const live = await api.project(id);
        setProject(live);
        setMode("live");
        setMessages([greeting(live)]);
        setSelectedId(live.moments[0]?.id ?? null);
        toast.success(`Promo Map ready · ${live.moments.length} moments`);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [id, search]);

  const seek = useCallback((t: number) => {
    const v = videoRef.current;
    if (v) v.currentTime = t;
    setTime(t);
  }, []);

  const togglePlay = useCallback(() => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) void v.play();
    else v.pause();
  }, []);

  // ── demo keyboard: space play · ←/→ frame (⇧ = 1s) · 1 source · 2 a/b ──
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t.closest("input, textarea, [contenteditable=true]") || e.metaKey || e.ctrlKey || e.altKey) return;
      const fps = project?.fps ?? 25;
      const v = videoRef.current;
      if (e.code === "Space") {
        e.preventDefault();
        togglePlay();
      } else if ((e.key === "ArrowRight" || e.key === "ArrowLeft") && v) {
        e.preventDefault();
        v.pause();
        const step = (e.shiftKey ? 1 : 1 / fps) * (e.key === "ArrowRight" ? 1 : -1);
        seek(Math.min(project?.duration ?? 0, Math.max(0, v.currentTime + step)));
      } else if (e.key === "1") setView("source");
      else if (e.key === "2" && render?.output) setView("ab");
      else if (e.key === "o") setOverlays((o) => !o);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [project, render, seek, togglePlay]);

  const select = useCallback(
    (mid: string) => {
      setSelectedId(mid);
      setView("source");
      const m = project?.moments.find((x) => x.id === mid);
      if (m && (time < m.start || time > m.end)) seek(m.start);
    },
    [project, seek, time],
  );

  // ── director ────────────────────────────────────────────────────────────
  const send = async (text: string, files: File[]) => {
    if (!project) return;
    const suffix = files.length ? ` [+${files.length} file${files.length > 1 ? "s" : ""}]` : "";
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: "user", text: text + suffix, at: now() };
    setMessages((ms) => [...ms, userMsg]);
    setThinking(true);

    let ids = assetIds;
    if (mode === "live" && files.length) {
      const uploaded = await Promise.all(files.map((f) => api.uploadAsset(id, f).catch(() => null)));
      ids = [...assetIds, ...uploaded.filter(Boolean).map((a) => a!.id)];
      setAssetIds(ids);
    }

    // online demo with the laptop off: no backend to render, so open the closest finished version
    const replay = async () => {
      await new Promise((r) => setTimeout(r, 900));
      const out = replayDirector(text, renders);
      setMessages((ms) => [...ms, { id: `d-${Date.now()}`, role: "director", text: out.text, at: now() }]);
      setThinking(false);
      if (out.render) {
        setRender(out.render);
        setCompareLeft(null);
        setView("ab");
      }
    };
    if (SHOWCASE && !(await laptopOnline())) return replay();

    let reply: ChatMessage;
    let next: PlanItem[];
    try {
      if (mode !== "live") throw new Error("demo");
      const res = await api.director(id, text, [...messages, userMsg], ids);
      reply = res.reply;
      next = res.plan;
    } catch (e) {
      if (SHOWCASE) return replay();
      if (mode === "live") toast.error("Director offline, using local simulation", { description: String((e as Error).message) });
      await new Promise((r) => setTimeout(r, 1200));
      ({ reply, plan: next } = simulateDirector(project, text));
    }
    setMessages((ms) => [...ms, reply]);
    setThinking(false);
    if (next.length) {
      setPlan(next);
      toast.success(`Edit plan ready · ${next.length} edits`, { action: { label: "open", onClick: () => setTab("plan") } });
    }
  };

  // ── render ──────────────────────────────────────────────────────────────
  const recast = async () => {
    if (renderJob) return; // one version at a time
    if (SHOWCASE && !(await laptopOnline())) {
      toast("Online demo", { description: "The laptop that renders is offline. Open a version to see finished renders." });
      return;
    }
    if (mode !== "live") {
      toast("Recast needs the backend", { description: "Start it on :8000. The studio is in demo mode." });
      return;
    }
    try {
      const job = await api.render(id, plan);
      setRenderJob(job);
      trackJob({ id: job.id, label: `Recast v${(renders.at(-1)?.version ?? 0) + 1}`, href: `/studio/${id}` });
      const done = await pollJob(job.id, setRenderJob, 1500);
      if (done.status === "error") {
        toast.error("Render failed", { description: done.error });
        return;
      }
      const rs = (await api.renders(id)).filter((x) => x.status === "done" && x.output);
      setRenders(rs);
      const r = rs.find((x) => x.id === done.result?.renderId) ?? rs.at(-1) ?? null;
      setRender(r);
      setView("ab");
      toast.success(`Recast v${r?.version ?? "?"} ready`);
    } catch (e) {
      toast.error("Render failed", { description: (e as Error).message });
    } finally {
      setTimeout(() => setRenderJob(null), 800);
    }
  };

  const preview = async () => {
    if (SHOWCASE && !(await laptopOnline())) {
      toast("Online demo", { description: "The laptop that renders is offline." });
      return;
    }
    if (mode !== "live") {
      toast("Preview needs the backend", { description: "Start it on :8000." });
      return;
    }
    try {
      const job = await api.preview(id, plan);
      setRenderJob(job);
      const done = await pollJob(job.id, setRenderJob, 1000);
      if (done.status === "error") {
        toast.error("Preview failed", { description: done.error });
        return;
      }
      setPreviewFrames((done.result?.frames as PreviewFrame[] | undefined) ?? []);
      setPreviewOpen(true);
    } catch (e) {
      toast.error("Preview failed", { description: (e as Error).message });
    } finally {
      setTimeout(() => setRenderJob(null), 800);
    }
  };

  // ── states ──────────────────────────────────────────────────────────────
  if (!project) {
    return (
      <div className="mx-auto w-full max-w-[1100px] px-4 py-10 md:px-6">
        {analyzeJob || search.get("job") ? (
          <AnalyzeConsole job={analyzeJob} title={`~/projects/${id}`} />
        ) : (
          <div className="font-mono text-sm text-muted-foreground">
            {mode === "connecting" ? "› connecting to backend…" : `✗ target “${id}” not found`}
          </div>
        )}
      </div>
    );
  }

  const analyzing = analyzeJob && analyzeJob.status !== "done";

  return (
    <div className="mx-auto w-full max-w-[1600px] px-4 py-5 md:px-6">
      {/* header */}
      <div className="mb-4 flex flex-wrap items-end gap-x-6 gap-y-2">
        <h1 className="min-w-0 truncate font-mono text-xl font-semibold tracking-tight md:text-2xl">{project.title}</h1>
        <div className="ml-auto flex items-center gap-1 pb-1">
          <ViewBtn active={view === "source"} onClick={() => setView("source")}>
            source
          </ViewBtn>
          <ViewBtn active={view === "ab"} disabled={!render?.output} onClick={() => setView("ab")}>
            a/b {render ? `v${render.version}` : ""}
          </ViewBtn>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_440px]">
        <div className="min-w-0 space-y-4">
          {analyzing && <AnalyzeConsole job={analyzeJob} title={project.title} />}
          <PromoCard project={project} />
          {view === "ab" && render?.output ? (
            <ResultView
              before={renders.find((r) => r.id === compareLeft)?.output ?? project.video}
              beforeLabel={compareLeft ? `v${renders.find((r) => r.id === compareLeft)?.version}` : "original"}
              after={render.output}
              fps={project.fps}
              version={render.version}
              qa={render.qa}
            />
          ) : (
            <VideoStage
              ref={videoRef}
              startAt={startAt}
              project={project}
              time={time}
              playing={playing}
              muted={muted}
              overlays={overlays}
              selectedId={selectedId}
              onTogglePlay={togglePlay}
              onToggleMute={() => setMuted((m) => !m)}
              onToggleOverlays={setOverlays}
              onTime={setTime}
              onPlayState={setPlaying}
              onSelect={select}
            />
          )}
          {(renders.length > 0 || renderJob?.kind === "render") && (
            <VersionsStrip
              renders={renders}
              pending={
                renderJob?.kind === "render" && renderJob.status !== "done"
                  ? { version: (renders.at(-1)?.version ?? 0) + 1, job: renderJob }
                  : null
              }
              activeId={view === "ab" ? render?.id ?? null : null}
              leftId={compareLeft}
              onOpen={(r) => {
                setRender(r);
                setView("ab");
              }}
              onSource={() => setView("source")}
              onCompareLeft={setCompareLeft}
            />
          )}
          <Timeline project={project} time={time} selectedId={selectedId} onSeek={seek} onSelect={select} />
          <TranscriptStrip project={project} time={time} onSeek={seek} />
        </div>

        <aside className="xl:sticky xl:top-16 xl:h-[calc(100vh-6.5rem)]">
          <div className="relative flex h-[680px] flex-col rounded-md border border-border bg-panel/80 backdrop-blur-sm xl:h-full">
            <Brackets />
            <Tabs value={tab} onValueChange={(v) => setTab(v as Tab)} className="flex min-h-0 flex-1 flex-col gap-0">
              <div className="border-b border-border px-2 pt-1">
                <TabsList variant="line" className="h-9 w-full justify-start gap-1">
                  <TabsTrigger value="director" className="label-mono flex-none px-2.5 text-[10.5px]">
                    <Bot /> director
                  </TabsTrigger>
                  <TabsTrigger value="plan" className="label-mono flex-none px-2.5 text-[10.5px]">
                    <ListChecks /> edit plan
                    {plan.length > 0 && <span className="ml-1 rounded-[2px] bg-primary px-1 text-[9px] text-primary-foreground">{plan.length}</span>}
                  </TabsTrigger>
                  <TabsTrigger value="assets" className="label-mono flex-none px-2.5 text-[10.5px]">
                    <FolderOpen /> assets
                  </TabsTrigger>
                </TabsList>
              </div>
              <TabsContent value="director" className="min-h-0 flex-1">
                <DirectorChat
                  messages={messages}
                  thinking={thinking}
                  busy={renderJob}
                  busyLabel={renderJob?.kind === "preview" ? "Previewing frames" : `Rendering v${(renders.at(-1)?.version ?? 0) + 1}`}
                  suggestions={project.suggestions}
                  note={SHOWCASE && laptop === false ? 'online demo · opens finished versions · try "make it Pocky", "now in English" or "one for Chio"' : undefined}
                  onSend={send}
                />
              </TabsContent>
              <TabsContent value="plan" className="min-h-0 flex-1">
                <EditPlan
                  project={project}
                  plan={plan}
                  job={renderJob}
                  live={mode === "live"}
                  onToggle={(pid, v) => setPlan((p) => p.map((x) => (x.id === pid ? { ...x, enabled: v } : x)))}
                  onEdit={(pid, patch) => setPlan((p) => p.map((x) => (x.id === pid ? { ...x, ...patch } : x)))}
                  onFocus={select}
                  onPreview={preview}
                  onRecast={recast}
                />
              </TabsContent>
              <TabsContent value="assets" className="min-h-0 flex-1">
                <AssetsPanel
                  plan={plan}
                  onFiles={async (fs) => {
                    if (mode !== "live") {
                      toast(`${fs.length} asset${fs.length > 1 ? "s" : ""} staged locally`, { description: "Uploads go live with the backend." });
                      return;
                    }
                    const up = await Promise.all(fs.map((f) => api.uploadAsset(id, f).catch(() => null)));
                    const ok = up.filter(Boolean).map((a) => a!.id);
                    setAssetIds((a) => [...a, ...ok]);
                    toast.success(`${ok.length}/${fs.length} assets uploaded`);
                  }}
                />
              </TabsContent>
            </Tabs>
          </div>
        </aside>
      </div>
      <PreviewDialog open={previewOpen} onOpenChange={setPreviewOpen} frames={previewFrames} project={project} onRecast={recast} />
    </div>
  );
}

function ViewBtn({
  active,
  disabled,
  onClick,
  children,
}: {
  active: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "label-mono rounded-sm border px-2.5 py-1 text-[10px] transition disabled:cursor-not-allowed disabled:opacity-35",
        active ? "border-primary/50 bg-primary/10 text-primary" : "border-border text-muted-foreground hover:text-foreground",
      )}
    >
      {children}
    </button>
  );
}
