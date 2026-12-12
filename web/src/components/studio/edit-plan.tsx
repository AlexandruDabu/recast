"use client";

import { Eye, TriangleAlert, Zap } from "lucide-react";
import { AssetSlot, EditableLine } from "./plan-row-parts";
import { Switch } from "@/components/ui/switch";
import { DIFFICULTY, LANES, METHODS, shortTime } from "@/lib/lanes";
import type { PlanItem, Project } from "@/lib/types";
import type { Job } from "@/lib/api";
import { cn } from "@/lib/utils";

const AI_VIDEO_USD_PER_SEC = 0.14;

export function EditPlan({
  project,
  plan,
  job,
  live,
  onToggle,
  onEdit,
  onFocus,
  onPreview,
  onRecast,
}: {
  project: Project;
  plan: PlanItem[];
  job: Job | null;
  live: boolean;
  onToggle: (id: string, v: boolean) => void;
  onEdit: (id: string, patch: Partial<PlanItem>) => void;
  onFocus: (momentId: string) => void;
  onPreview: () => void;
  onRecast: () => void;
}) {
  if (!plan.length) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-4 px-8 text-center">
        <pre className="font-mono text-[10px] leading-tight text-primary/50">{`┌─────────────┐
│  NO EDITS   │
│  QUEUED     │
└──────┬──────┘
       ▼`}</pre>
        <p className="max-w-[240px] text-[13px] text-muted-foreground">
          Ask the Director what this video should promote. The plan builds itself here.
        </p>
      </div>
    );
  }

  const enabled = plan.filter((p) => p.enabled);
  const offVideo = plan.filter((p) => !p.enabled && p.methods.includes("ai-video"));
  const offUsd = offVideo.reduce((s, p) => {
    const m = project.moments.find((x) => x.id === p.momentId)!;
    return s + Math.max(0, m.end - m.start) * AI_VIDEO_USD_PER_SEC;
  }, 0);
  const switchOnVideo = () =>
    offVideo.forEach((p) => {
      onEdit(p.id, { confirmCost: true });
      onToggle(p.id, true);
    });
  const seconds = enabled.reduce((s, p) => {
    const m = project.moments.find((x) => x.id === p.momentId)!;
    return s + (m.end - m.start);
  }, 0);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto p-3">
        {plan.map((p, i) => {
          const m = project.moments.find((x) => x.id === p.momentId)!;
          const lane = LANES[m.lane];
          return (
            <div
              key={p.id}
              className={cn(
                "rounded-md border bg-background/40 transition-opacity",
                p.enabled ? "border-border" : "border-dashed border-border opacity-50",
              )}
            >
              <div className="flex items-center gap-2 border-b border-hairline px-3 py-2">
                <span className="font-mono text-[10px] text-muted-foreground/60">{String(i + 1).padStart(2, "0")}</span>
                <button
                  type="button"
                  onClick={() => onFocus(m.id)}
                  className={cn("flex items-center gap-1.5 rounded-[3px] border px-1.5 py-0.5 font-mono text-[10px]", lane.border, lane.bg, lane.text)}
                >
                  {lane.short} · {shortTime(m.start)}–{shortTime(m.end)}
                </button>
                <span className={cn("flex items-center gap-1 font-mono text-[10px]", DIFFICULTY[p.difficulty].text)}>
                  <span className={cn("size-1.5 rounded-full", DIFFICULTY[p.difficulty].dot)} />
                  {DIFFICULTY[p.difficulty].label}
                </span>
                <Switch
                  size="sm"
                  className="ml-auto"
                  checked={p.enabled}
                  onCheckedChange={(v) => {
                    if (p.methods.includes("ai-video")) onEdit(p.id, { confirmCost: v });
                    onToggle(p.id, v);
                  }}
                />
              </div>
              <div className="space-y-2 px-3 py-2.5">
                <p className="text-[13px] font-medium text-foreground">{p.change}</p>
                {p.methods.includes("ai-video") && (
                  <p className="rounded-sm border border-amber/30 bg-amber/5 px-2 py-1.5 font-mono text-[10.5px] leading-snug text-amber">
                    AI video edit of a moving object · ~${(Math.max(0, m.end - m.start) * AI_VIDEO_USD_PER_SEC).toFixed(2)} for{" "}
                    {Math.round(m.end - m.start)}s on screen ({`$${AI_VIDEO_USD_PER_SEC}/s`}).{" "}
                    {p.enabled ? "Cost confirmed: renders with the next version." : "Off by default: it moves, turns and bends in hand. Switch on to confirm the cost."}
                  </p>
                )}
                {p.original && (
                  <p className="line-clamp-2 text-[12px] text-muted-foreground line-through decoration-destructive/50">
                    {p.original}
                  </p>
                )}
                {p.newLine !== undefined && (
                  <EditableLine value={p.newLine} budget={m.end - m.start} onChange={(v) => onEdit(p.id, { newLine: v })} />
                )}
                {p.fit && (
                  <p
                    className={cn("font-mono text-[10.5px]", p.fit.ok ? "text-muted-foreground" : "text-destructive")}
                    title="spoken length ÷ original slot, after TTS speed-up and Director rewrites"
                  >
                    <span className={p.fit.ok ? "text-primary" : ""}>{p.fit.ok ? "✓" : "!"}</span> fits {p.fit.durationSec.toFixed(2)}s in{" "}
                    {p.fit.slotSec.toFixed(2)}s · x{p.fit.ratio.toFixed(2)}
                    {p.fit.rewrites > 0 && ` · ${p.fit.rewrites} rewrite${p.fit.rewrites > 1 ? "s" : ""}`}
                  </p>
                )}
                <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                  {p.methods.map((x) => (
                    <span key={x} className="label-mono rounded-[2px] bg-muted px-1.5 text-[9px] text-muted-foreground">
                      {METHODS[x]}
                    </span>
                  ))}
                </div>
                {p.asset && (
                  <AssetSlot
                    projectId={project.id}
                    item={p}
                    live={live}
                    onPicked={(assetId) => onEdit(p.id, { asset: { ...p.asset!, assetId } })}
                  />
                )}
              </div>
            </div>
          );
        })}
      </div>

      <div className="space-y-2.5 border-t border-border p-3">
        <div className="flex items-center justify-between font-mono text-[10.5px] text-muted-foreground">
          <span>
            <span className="text-foreground">{enabled.length}</span>/{plan.length} edits ·{" "}
            <span className="text-foreground">{seconds.toFixed(1)}s</span> touched
          </span>
          <span>render target: {project.width}p · h264</span>
        </div>
        {!job && offVideo.length > 0 && (
          <div className="space-y-2 rounded-md border border-amber/40 bg-amber/[0.06] p-2.5">
            <p className="flex gap-2 font-mono text-[10.5px] leading-snug text-amber">
              <TriangleAlert className="mt-px size-3.5 shrink-0" />
              <span>
                {offVideo.length === 1 ? "1 product edit is" : `${offVideo.length} product edits are`} switched off, so the old product
                stays on screen: {offVideo.map((p) => p.change.split(/[,.]/)[0]).join(" · ")}
              </span>
            </p>
            <button
              type="button"
              onClick={switchOnVideo}
              className="h-7 w-full rounded-[4px] border border-amber/50 font-mono text-[11px] text-amber transition hover:bg-amber/10"
            >
              switch on · confirm ~${offUsd.toFixed(2)} AI video
            </button>
          </div>
        )}
        {job ? (
          <div className="space-y-2 rounded-md border border-primary/30 bg-primary/[0.05] p-3">
            <div className="flex items-center justify-between font-mono text-[11px]">
              <span className="flex items-center gap-2 text-primary">
                <span className="size-1.5 animate-pulse-dot rounded-full bg-primary" />
                {job.kind} · {job.stage || job.status}
              </span>
              <span className="tabular-nums text-foreground">{Math.round(job.progress * 100)}%</span>
            </div>
            <div className="h-1 overflow-hidden rounded-full bg-muted">
              <div className="h-full bg-primary shadow-[0_0_10px_var(--signal)] transition-all duration-500" style={{ width: `${job.progress * 100}%` }} />
            </div>
            <div className="truncate font-mono text-[10.5px] text-muted-foreground">› {job.log.at(-1) ?? "queued"}</div>
          </div>
        ) : (
        <div className="grid grid-cols-[auto_1fr] gap-2">
          <button
            type="button"
            onClick={onPreview}
            className="flex h-9 items-center gap-2 rounded-md border border-border px-3 font-mono text-[11.5px] text-foreground transition hover:border-primary/50 hover:text-primary"
          >
            <Eye className="size-3.5" /> preview keyframes
          </button>
          <button
            type="button"
            onClick={onRecast}
            disabled={!enabled.length}
            className="group relative flex h-9 items-center justify-center gap-2 overflow-hidden rounded-md bg-primary font-mono text-[12px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110 disabled:opacity-40 box-glow"
          >
            <Zap className="size-3.5" />
            recast
            <span className="absolute inset-y-0 -left-1/3 w-1/3 skew-x-12 bg-white/25 transition-all duration-700 group-hover:left-[120%]" />
          </button>
        </div>
        )}
      </div>
    </div>
  );
}
