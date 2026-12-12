"use client";

import { forwardRef } from "react";
import { Pause, Play, ScanLine, Volume2, VolumeX } from "lucide-react";
import { Frame, Meta } from "@/components/hack/frame";
import { Switch } from "@/components/ui/switch";
import { LANES, timecode } from "@/lib/lanes";
import type { Moment, Project } from "@/lib/types";
import { cn } from "@/lib/utils";

type Props = {
  project: Project;
  time: number;
  playing: boolean;
  muted: boolean;
  overlays: boolean;
  selectedId: string | null;
  onTogglePlay: () => void;
  onToggleMute: () => void;
  onToggleOverlays: (v: boolean) => void;
  onTime: (t: number) => void;
  onPlayState: (p: boolean) => void;
  onSelect: (id: string) => void;
};

export const VideoStage = forwardRef<HTMLVideoElement, Props>(function VideoStage(
  {
    project,
    time,
    playing,
    muted,
    overlays,
    selectedId,
    onTogglePlay,
    onToggleMute,
    onToggleOverlays,
    onTime,
    onPlayState,
    onSelect,
  },
  ref,
) {
  const active = project.moments.filter((m) => time >= m.start && time <= m.end);
  const boxed = active.filter((m) => m.boxes?.length);

  return (
    <Frame
      index="01"
      label="viewport"
      actions={
        <>
          <Meta k="src" v={`${project.width}×${project.height}`} />
          <Meta k="fps" v={project.fps} className="hidden sm:flex" />
          <Meta k="tc" v={<span className="tabular-nums text-primary">{timecode(time, project.fps)}</span>} />
        </>
      }
    >
      <div className="relative aspect-video w-full overflow-hidden bg-black">
        <video
          ref={ref}
          src={project.video}
          poster={project.poster}
          playsInline
          muted={muted}
          preload="metadata"
          onClick={onTogglePlay}
          onTimeUpdate={(e) => onTime(e.currentTarget.currentTime)}
          onPlay={() => onPlayState(true)}
          onPause={() => onPlayState(false)}
          className="absolute inset-0 size-full cursor-pointer object-cover"
        />

        {/* detection overlays */}
        {overlays &&
          boxed.map((m) => (
            <MomentBoxes key={m.id} moment={m} selected={selectedId === m.id} onSelect={onSelect} />
          ))}

        {/* HUD */}
        <div className="pointer-events-none absolute inset-0">
          <div className="absolute top-3 left-3 flex items-center gap-2 rounded-sm bg-black/55 px-2 py-1 font-mono text-[10px] tracking-widest text-white/80 backdrop-blur">
            <span className={cn("size-1.5 rounded-full", playing ? "animate-pulse-dot bg-destructive" : "bg-white/40")} />
            {playing ? "LIVE DECODE" : "PAUSED"}
          </div>
          <div className="absolute top-3 right-3 rounded-sm bg-black/55 px-2 py-1 font-mono text-[10px] tracking-widest text-white/80 backdrop-blur">
            {active.length} ACTIVE MOMENT{active.length === 1 ? "" : "S"}
          </div>
          {/* crosshair corners */}
          {["top-6 left-6 border-t border-l", "top-6 right-6 border-t border-r", "bottom-6 left-6 border-b border-l", "bottom-6 right-6 border-b border-r"].map((c) => (
            <span key={c} className={cn("absolute size-5 border-white/35", c)} />
          ))}
          {/* scan line */}
          {playing && (
            <span className="absolute inset-x-0 top-0 h-24 animate-scan bg-gradient-to-b from-transparent via-primary/[0.06] to-transparent" />
          )}
          {!playing && (
            <button
              type="button"
              onClick={onTogglePlay}
              className="pointer-events-auto absolute top-1/2 left-1/2 flex size-14 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-primary/60 bg-black/50 text-primary backdrop-blur transition hover:scale-105 hover:bg-primary/15 box-glow"
              aria-label="Play"
            >
              <Play className="ml-0.5 size-6" />
            </button>
          )}
        </div>
      </div>

      {/* transport */}
      <div className="flex items-center gap-3 border-t border-border px-3 py-2">
        <button
          type="button"
          onClick={onTogglePlay}
          className="flex size-7 items-center justify-center rounded-sm border border-border text-foreground transition hover:border-primary/60 hover:text-primary"
          aria-label={playing ? "Pause" : "Play"}
        >
          {playing ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
        </button>
        <button
          type="button"
          onClick={onToggleMute}
          className="flex size-7 items-center justify-center rounded-sm border border-border text-muted-foreground transition hover:border-primary/60 hover:text-primary"
          aria-label={muted ? "Unmute" : "Mute"}
        >
          {muted ? <VolumeX className="size-3.5" /> : <Volume2 className="size-3.5" />}
        </button>
        <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
          <span className="text-foreground">{timecode(time, project.fps)}</span>
          <span className="mx-1.5 text-muted-foreground/50">/</span>
          {timecode(project.duration, project.fps)}
        </span>
        <label className="ml-auto flex cursor-pointer items-center gap-2">
          <ScanLine className="size-3.5 text-muted-foreground" />
          <span className="label-mono text-muted-foreground">overlays</span>
          <Switch size="sm" checked={overlays} onCheckedChange={(v) => onToggleOverlays(v)} />
        </label>
      </div>
    </Frame>
  );
});

function MomentBoxes({
  moment,
  selected,
  onSelect,
}: {
  moment: Moment;
  selected: boolean;
  onSelect: (id: string) => void;
}) {
  const lane = LANES[moment.lane];
  return (
    <>
      {moment.boxes!.map((b, i) => (
        <button
          type="button"
          key={b.label}
          onClick={() => onSelect(moment.id)}
          style={{
            left: `${b.x * 100}%`,
            top: `${b.y * 100}%`,
            width: `${b.w * 100}%`,
            height: `${b.h * 100}%`,
            boxShadow: selected ? `0 0 0 1px ${lane.hex}, 0 0 18px -2px ${lane.hex}` : undefined,
          }}
          className={cn(
            "group absolute border transition-all duration-200",
            lane.border,
            selected ? "bg-primary/10" : "bg-transparent hover:bg-primary/5",
          )}
          title={b.label}
        >
          <span
            className={cn(
              "pointer-events-none absolute top-0 left-0 block max-w-full truncate px-1 text-left font-mono text-[9px] leading-[14px] text-primary-foreground transition-opacity",
              lane.fill,
              selected ? "opacity-95" : "opacity-0 group-hover:opacity-100",
            )}
          >
            {lane.short}_{String(i + 1).padStart(2, "0")} {b.label}
          </span>
        </button>
      ))}
    </>
  );
}
