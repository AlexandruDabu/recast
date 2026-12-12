"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Download, Pause, Play } from "lucide-react";
import { Frame, Meta } from "@/components/hack/frame";
import { timecode } from "@/lib/lanes";

/** Synced before/after wipe between the original and the recast render. */
export function ResultView({
  before,
  beforeLabel = "original",
  after,
  fps,
  version,
  qa,
  initialPos = 50,
}: {
  before: string;
  beforeLabel?: string;
  after: string;
  fps: number;
  version: number;
  qa?: { flicker?: number; seam?: number; avSync?: number; notes?: string[] };
  /** divider start position in % (put it through the changed region) */
  initialPos?: number;
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const a = useRef<HTMLVideoElement>(null); // after = master (audio)
  const b = useRef<HTMLVideoElement>(null); // before = follower (muted)
  const [pos, setPos] = useState(initialPos);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [dragging, setDragging] = useState(false);

  const setFromX = useCallback((x: number) => {
    const r = wrap.current?.getBoundingClientRect();
    if (!r) return;
    setPos(Math.min(100, Math.max(0, ((x - r.left) / r.width) * 100)));
  }, []);

  useEffect(() => {
    if (!dragging) return;
    const move = (e: PointerEvent) => setFromX(e.clientX);
    const up = () => setDragging(false);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
  }, [dragging, setFromX]);

  const toggle = () => {
    const m = a.current;
    const f = b.current;
    if (!m || !f) return;
    if (m.paused) {
      f.currentTime = m.currentTime;
      void m.play();
      void f.play();
    } else {
      m.pause();
      f.pause();
    }
  };

  const onTime = () => {
    const m = a.current;
    const f = b.current;
    if (!m || !f) return;
    setTime(m.currentTime);
    if (Math.abs(f.currentTime - m.currentTime) > 0.06) f.currentTime = m.currentTime;
  };

  return (
    <Frame
      index="01"
      label={`a/b compare · v${version}`}
      actions={
        <>
          {qa?.flicker !== undefined && <Meta k="flicker" v={qa.flicker.toFixed(3)} />}
          <Meta k="tc" v={<span className="tabular-nums text-primary">{timecode(time, fps)}</span>} />
          <a
            href={after}
            download
            className="flex items-center gap-1 rounded-sm border border-border px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground transition hover:border-primary/50 hover:text-primary"
          >
            <Download className="size-3" /> mp4
          </a>
        </>
      }
    >
      <div
        ref={wrap}
        className="relative aspect-video w-full cursor-ew-resize touch-none overflow-hidden bg-black select-none"
        onPointerDown={(e) => {
          setDragging(true);
          setFromX(e.clientX);
        }}
      >
        <video
          ref={a}
          src={after}
          playsInline
          preload="auto"
          onTimeUpdate={onTime}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          className="absolute inset-0 size-full object-cover"
        />
        <video
          ref={b}
          src={before}
          playsInline
          muted
          preload="auto"
          className="absolute inset-0 size-full object-cover"
          style={{ clipPath: `inset(0 ${100 - pos}% 0 0)` }}
        />
        {/* divider */}
        <div className="pointer-events-none absolute inset-y-0" style={{ left: `${pos}%` }}>
          <div className="absolute inset-y-0 -left-px w-0.5 bg-primary shadow-[0_0_14px_var(--signal)]" />
          <div className="absolute top-1/2 left-1/2 flex size-9 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-primary bg-black/70 font-mono text-[11px] text-primary backdrop-blur">
            ⟷
          </div>
        </div>
        <span className="label-mono pointer-events-none absolute top-3 left-3 rounded-sm bg-black/60 px-2 py-0.5 text-[10px] text-white/85 backdrop-blur">
          {beforeLabel}
        </span>
        <span className="label-mono pointer-events-none absolute top-3 right-3 rounded-sm bg-primary px-2 py-0.5 text-[10px] text-primary-foreground">
          recast v{version}
        </span>
      </div>
      <div className="flex items-center gap-3 border-t border-border px-3 py-2">
        <button
          type="button"
          onClick={toggle}
          className="flex size-7 items-center justify-center rounded-sm border border-border transition hover:border-primary/60 hover:text-primary"
          aria-label={playing ? "Pause" : "Play"}
        >
          {playing ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
        </button>
        <span className="font-mono text-[11px] text-muted-foreground">drag the divider · audio from recast</span>
        {qa?.notes?.length ? (
          <span className="ml-auto truncate font-mono text-[10.5px] text-amber/90" title={qa.notes.join(" · ")}>
            qa: {qa.notes[0]}
          </span>
        ) : null}
      </div>
    </Frame>
  );
}
