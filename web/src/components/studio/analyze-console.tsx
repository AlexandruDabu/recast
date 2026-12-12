"use client";

import { Frame } from "@/components/hack/frame";
import type { Job } from "@/lib/api";
import { cn } from "@/lib/utils";

const STAGES = ["ingest", "transcribe", "shots", "frames", "ocr", "vision", "merge"];

/** Live analysis log while the Promo Map is being built. */
export function AnalyzeConsole({ job, title }: { job: Job | null; title: string }) {
  const pct = Math.round((job?.progress ?? 0) * 100);
  const stageIdx = job ? STAGES.indexOf(job.stage) : -1;

  return (
    <Frame index="00" label="decompiling" actions={<span className="font-mono text-[11px] tabular-nums text-primary">{pct}%</span>}>
      <div className="grid gap-6 p-5 md:grid-cols-[220px_minmax(0,1fr)]">
        <div className="space-y-3">
          <div className="font-mono text-[15px] font-semibold tracking-tight">{title}</div>
          <div className="h-1 overflow-hidden rounded-full bg-muted">
            <div className="h-full bg-primary shadow-[0_0_10px_var(--signal)] transition-all duration-500" style={{ width: `${pct}%` }} />
          </div>
          <ol className="space-y-1 font-mono text-[11.5px]">
            {STAGES.map((s, i) => {
              const done = job?.status === "done" || (stageIdx >= 0 && i < stageIdx);
              const now = i === stageIdx && job?.status === "running";
              return (
                <li key={s} className={cn("flex items-center gap-2", done ? "text-primary/90" : now ? "text-foreground" : "text-muted-foreground/50")}>
                  <span className="w-3">{done ? "✓" : now ? "›" : "·"}</span>
                  {s}
                  {now && <span className="ml-1 inline-block h-3 w-1.5 animate-blink bg-primary" />}
                </li>
              );
            })}
          </ol>
        </div>
        <div className="h-72 overflow-y-auto rounded-md border border-border bg-[oklch(0.1_0.008_165)] p-3 font-mono text-[11.5px] leading-relaxed">
          {(job?.log ?? ["waiting for job…"]).map((l, i) => (
            <div key={i} className={cn(l.includes("✓") ? "text-primary" : "text-muted-foreground")}>
              <span className="text-primary/60">›</span> {l}
            </div>
          ))}
          {job?.status === "error" && <div className="text-destructive">✗ {job.error}</div>}
        </div>
      </div>
    </Frame>
  );
}
