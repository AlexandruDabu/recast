"use client";

import { useCallback, useRef, useState } from "react";
import { toast } from "sonner";
import { Bot, FolderOpen, ListChecks } from "lucide-react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Brackets } from "@/components/hack/frame";
import { greeting, simulateDirector } from "@/lib/director-sim";
import type { ChatMessage, PlanItem, Project } from "@/lib/types";
import { VideoStage } from "./video-stage";
import { Timeline } from "./timeline";
import { TranscriptStrip } from "./transcript-strip";
import { PromoCard } from "./promo-card";
import { MomentInspector } from "./moment-inspector";
import { DirectorChat } from "./director-chat";
import { EditPlan } from "./edit-plan";
import { AssetsPanel } from "./assets-panel";

type Tab = "director" | "plan" | "assets";

export function StudioShell({ project }: { project: Project }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(false);
  const [overlays, setOverlays] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(project.moments[0]?.id ?? null);

  const [tab, setTab] = useState<Tab>("director");
  const [messages, setMessages] = useState<ChatMessage[]>(() => [greeting(project)]);
  const [thinking, setThinking] = useState(false);
  const [plan, setPlan] = useState<PlanItem[]>([]);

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

  const select = useCallback(
    (id: string) => {
      setSelectedId(id);
      const m = project.moments.find((x) => x.id === id);
      if (m && (time < m.start || time > m.end)) seek(m.start);
    },
    [project.moments, seek, time],
  );

  const send = (text: string, files: File[]) => {
    const at = new Date().toLocaleTimeString("en-GB", { hour12: false });
    const suffix = files.length ? ` [+${files.length} file${files.length > 1 ? "s" : ""}]` : "";
    setMessages((ms) => [...ms, { id: `u-${Date.now()}`, role: "user", text: text + suffix, at }]);
    setThinking(true);
    setTimeout(() => {
      const { reply, plan: next } = simulateDirector(project, text);
      setMessages((ms) => [...ms, reply]);
      setPlan(next);
      setThinking(false);
      toast.success(`Edit plan ready · ${next.length} edits`, {
        action: { label: "open", onClick: () => setTab("plan") },
      });
    }, 1400);
  };

  return (
    <div className="mx-auto w-full max-w-[1600px] px-4 py-5 md:px-6">
      {/* header */}
      <div className="mb-4 flex flex-wrap items-end gap-x-6 gap-y-2">
        <div className="min-w-0">
          <div className="font-mono text-[11px] text-muted-foreground">
            ~/projects/<span className="text-foreground">{project.id}</span>
          </div>
          <h1 className="mt-1 truncate font-mono text-xl font-semibold tracking-tight md:text-2xl">{project.title}</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2 pb-1">
          <span className="label-mono flex items-center gap-1.5 rounded-sm border border-primary/40 bg-primary/10 px-2 py-0.5 text-[10px] text-primary">
            <span className="size-1.5 rounded-full bg-primary" /> {project.status}
          </span>
          <span className="label-mono rounded-sm border border-border px-2 py-0.5 text-[10px] text-muted-foreground">
            {project.creator}
          </span>
          <span className="label-mono hidden rounded-sm border border-border px-2 py-0.5 text-[10px] text-muted-foreground sm:inline">
            v0 · original
          </span>
        </div>
        <div className="ml-auto truncate pb-1 font-mono text-[10.5px] text-muted-foreground/70">src: {project.source}</div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_440px]">
        <div className="min-w-0 space-y-4">
          <PromoCard project={project} />
          <VideoStage
            ref={videoRef}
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
          <Timeline project={project} time={time} selectedId={selectedId} onSeek={seek} onSelect={select} />
          <MomentInspector project={project} selectedId={selectedId} onSelect={select} />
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
                    {plan.length > 0 && (
                      <span className="ml-1 rounded-[2px] bg-primary px-1 text-[9px] text-primary-foreground">{plan.length}</span>
                    )}
                  </TabsTrigger>
                  <TabsTrigger value="assets" className="label-mono flex-none px-2.5 text-[10.5px]">
                    <FolderOpen /> assets
                  </TabsTrigger>
                </TabsList>
              </div>
              <TabsContent value="director" className="min-h-0 flex-1">
                <DirectorChat messages={messages} thinking={thinking} suggestions={project.suggestions} onSend={send} />
              </TabsContent>
              <TabsContent value="plan" className="min-h-0 flex-1">
                <EditPlan
                  project={project}
                  plan={plan}
                  onToggle={(id, v) => setPlan((p) => p.map((x) => (x.id === id ? { ...x, enabled: v } : x)))}
                  onFocus={select}
                  onPreview={() => toast("Key-frame preview needs the render backend", { description: "Wiring in the next block." })}
                  onRecast={() => toast("Recast queued (simulated)", { description: "The render pipeline is not wired yet." })}
                />
              </TabsContent>
              <TabsContent value="assets" className="min-h-0 flex-1">
                <AssetsPanel plan={plan} onFiles={(fs) => toast.success(`${fs.length} asset${fs.length > 1 ? "s" : ""} added`)} />
              </TabsContent>
            </Tabs>
          </div>
        </aside>
      </div>
    </div>
  );
}
