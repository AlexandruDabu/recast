"use client";

import { useRef } from "react";
import { AudioLines, Boxes, Megaphone, MonitorSmartphone, Tag, Type } from "lucide-react";
import { Frame } from "@/components/hack/frame";
import { DIFFICULTY, LANE_ORDER, LANES, shortTime } from "@/lib/lanes";
import type { Lane, Project } from "@/lib/types";
import { cn } from "@/lib/utils";

const ICONS: Record<Lane, React.ComponentType<{ className?: string }>> = {
  speech: AudioLines,
  screen: MonitorSmartphone,
  product: Boxes,
  logo: Tag,
  text: Type,
  cta: Megaphone,
};

/** Greedy interval packing: overlapping moments in one lane get stacked rows. */
function pack<T extends { start: number; end: number }>(items: T[]) {
  const rows: number[] = [];
  const placed = [...items]
    .sort((a, b) => a.start - b.start)
    .map((m) => {
      let r = rows.findIndex((end) => end <= m.start);
      if (r === -1) {
        r = rows.length;
        rows.push(m.end);
      } else rows[r] = m.end;
      return { m, row: r };
    });
  return { placed, rows: Math.max(1, rows.length) };
}

const ROW = 26;
const laneHeight = (rows: number) => 12 + rows * ROW;

export function Timeline({
  project,
  time,
  selectedId,
  onSeek,
  onSelect,
}: {
  project: Project;
  time: number;
  selectedId: string | null;
  onSeek: (t: number) => void;
  onSelect: (id: string) => void;
}) {
  const trackRef = useRef<HTMLDivElement>(null);
  const D = project.duration;
  const pct = (t: number) => `${(t / D) * 100}%`;

  const seekFromEvent = (clientX: number) => {
    const el = trackRef.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    onSeek(Math.min(D, Math.max(0, ((clientX - r.left) / r.width) * D)));
  };

  const ticks = Array.from({ length: Math.floor(D / 5) + 1 }, (_, i) => i * 5);
  const counts = LANE_ORDER.map((l) => project.moments.filter((m) => m.lane === l).length);
  const total = project.moments.length;

  return (
    <Frame
      index="02"
      label="promo map"
      actions={
        <span className="label-mono text-muted-foreground">
          <span className="text-primary">{total}</span> moments ·{" "}
          <span className="text-foreground">{counts.filter(Boolean).length}</span> lanes
        </span>
      }
    >
      <div className="grid grid-cols-[132px_minmax(0,1fr)]">
        {/* ruler */}
        <div className="h-7 border-b border-r border-border" />
        <div
          className="relative h-7 cursor-pointer border-b border-border"
          onPointerDown={(e) => seekFromEvent(e.clientX)}
        >
          {ticks.map((t) => (
            <span key={t} className="absolute top-0 flex h-full flex-col justify-end" style={{ left: pct(t) }}>
              <span className="mb-0.5 -translate-x-1/2 font-mono text-[9px] text-muted-foreground/70">
                {shortTime(t)}
              </span>
              <span className="h-1.5 w-px bg-border" />
            </span>
          ))}
        </div>

        {/* lanes */}
        {LANE_ORDER.map((lane, li) => {
          const Icon = ICONS[lane];
          const meta = LANES[lane];
          const ms = project.moments.filter((m) => m.lane === lane);
          const { placed, rows } = pack(ms);
          const h = laneHeight(rows);
          return (
            <div key={lane} className="contents">
              <div
                style={{ height: h }}
                className={cn(
                  "flex items-center gap-2 border-r border-border px-3",
                  li < LANE_ORDER.length - 1 && "border-b border-b-hairline",
                )}
              >
                <Icon className={cn("size-3.5", ms.length ? meta.text : "text-muted-foreground/40")} />
                <span className={cn("label-mono truncate", ms.length ? "text-foreground/85" : "text-muted-foreground/40")}>
                  {meta.track}
                </span>
                <span className="ml-auto font-mono text-[10px] text-muted-foreground/60">{ms.length || "–"}</span>
              </div>
              <div
                ref={li === 0 ? trackRef : undefined}
                style={{ height: h }}
                className={cn(
                  "relative cursor-pointer",
                  li < LANE_ORDER.length - 1 && "border-b border-b-hairline",
                  !ms.length && "bg-stripes opacity-60",
                )}
                onPointerDown={(e) => {
                  if (e.target === e.currentTarget) seekFromEvent(e.clientX);
                }}
              >
                {placed.map(({ m, row }) => {
                  const selected = selectedId === m.id;
                  const live = time >= m.start && time <= m.end;
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => onSelect(m.id)}
                      style={{
                        left: pct(m.start),
                        top: 6 + row * ROW,
                        height: ROW - 4,
                        width: `max(${pct(m.end - m.start)}, 6px)`,
                        boxShadow: selected ? `0 0 0 1px ${meta.hex}, 0 0 16px -4px ${meta.hex}` : undefined,
                      }}
                      className={cn(
                        "absolute flex items-center gap-1.5 overflow-hidden rounded-[3px] border px-2 text-left transition-all",
                        meta.border,
                        meta.bg,
                        selected ? "z-10" : "hover:brightness-125",
                        !live && !selected && "opacity-75",
                      )}
                      title={`${m.title} · ${shortTime(m.start)}–${shortTime(m.end)}`}
                    >
                      <span className={cn("size-1.5 shrink-0 rounded-full", DIFFICULTY[m.difficulty].dot)} />
                      <span className="truncate font-mono text-[10.5px] text-foreground/90">{m.title}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>

      {/* playhead spans ruler + lanes (offset by label column) */}
      <div className="pointer-events-none absolute inset-y-0 right-0 left-[132px]">
        <div className="absolute inset-y-0 w-px bg-primary shadow-[0_0_10px_var(--signal)]" style={{ left: pct(time) }}>
          <span className="absolute -top-px left-1/2 size-2 -translate-x-1/2 rotate-45 bg-primary" />
        </div>
      </div>
    </Frame>
  );
}
