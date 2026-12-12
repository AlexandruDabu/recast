"use client";

import { useEffect, useRef } from "react";
import { Frame } from "@/components/hack/frame";
import { LANES, shortTime } from "@/lib/lanes";
import type { Project } from "@/lib/types";
import { cn } from "@/lib/utils";

export function TranscriptStrip({
  project,
  time,
  onSeek,
}: {
  project: Project;
  time: number;
  onSeek: (t: number) => void;
}) {
  const boxRef = useRef<HTMLDivElement>(null);
  const activeIdx = project.transcript.findIndex((l) => time >= l.start && time <= l.end + 0.3);

  // keep the active line in view without scrolling the page
  useEffect(() => {
    const box = boxRef.current;
    if (!box || activeIdx < 0) return;
    const el = box.querySelector<HTMLElement>(`[data-idx="${activeIdx}"]`);
    if (!el) return;
    const target = el.offsetTop - box.clientHeight / 2 + el.clientHeight / 2;
    box.scrollTo({ top: target, behavior: "smooth" });
  }, [activeIdx]);

  const voiced = project.moments.filter((m) => m.lane === "speech" || m.lane === "cta");

  return (
    <Frame
      index="03"
      label="transcript"
      actions={<span className="label-mono text-muted-foreground">scribe v2 · {project.pitch.language.toLowerCase()} · word-level</span>}
    >
      <div ref={boxRef} className="relative max-h-56 overflow-y-auto py-1">
        {project.transcript.map((line, i) => {
          const hit = voiced.find((m) => line.start < m.end && line.end > m.start);
          const active = i === activeIdx;
          return (
            <button
              type="button"
              key={i}
              data-idx={i}
              onClick={() => onSeek(line.start)}
              className={cn(
                "group grid w-full grid-cols-[56px_minmax(0,1fr)] items-baseline gap-3 border-l-2 px-3 py-1.5 text-left transition-colors",
                hit ? LANES[hit.lane].border : "border-transparent",
                active ? "bg-primary/[0.07]" : "hover:bg-muted/60",
              )}
            >
              <span className={cn("font-mono text-[10.5px] tabular-nums", active ? "text-primary" : "text-muted-foreground/70")}>
                {shortTime(line.start)}
              </span>
              <span className={cn("text-[13px] leading-relaxed", active ? "text-foreground" : "text-foreground/65")}>
                {line.text}
                {hit && (
                  <span className={cn("label-mono ml-2 align-middle text-[9px]", LANES[hit.lane].text)}>
                    ◆ {hit.title}
                  </span>
                )}
                {line.translation && (
                  <span className="mt-0.5 block text-[12px] italic leading-snug text-muted-foreground">
                    <span className="label-mono mr-1.5 not-italic text-[9px] text-muted-foreground/70">EN</span>
                    {line.translation}
                  </span>
                )}
              </span>
            </button>
          );
        })}
      </div>
    </Frame>
  );
}
