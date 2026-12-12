"use client";

import { useState } from "react";
import { Zap } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { LANES, shortTime } from "@/lib/lanes";
import type { Project } from "@/lib/types";
import { cn } from "@/lib/utils";

export type PreviewFrame = { momentId: string; before: string; after: string };

/** Key-frame before/after per changed moment, shown before committing to a full render. */
export function PreviewDialog({
  open,
  onOpenChange,
  frames,
  project,
  onRecast,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  frames: PreviewFrame[];
  project: Project;
  onRecast: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto rounded-md border border-border bg-panel p-0 sm:max-w-5xl">
        <DialogHeader className="border-b border-border px-5 py-4">
          <DialogTitle className="label-mono flex items-center gap-2 text-[11px] text-foreground">
            <span className="text-primary">[</span> key-frame preview <span className="text-primary">]</span>
          </DialogTitle>
          <DialogDescription className="text-[13px]">
            Drag across each frame to compare. Approve, then run the full recast.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-4 px-5 pb-2 md:grid-cols-2">
          {frames.map((f) => {
            const m = project.moments.find((x) => x.id === f.momentId);
            return (
              <div key={f.momentId + f.after} className="space-y-2">
                <div className="flex items-center gap-2">
                  {m && (
                    <span className={cn("label-mono rounded-[3px] border px-1.5 text-[9.5px]", LANES[m.lane].border, LANES[m.lane].text)}>
                      {LANES[m.lane].short} · {shortTime(m.start)}
                    </span>
                  )}
                  <span className="truncate text-[13px]">{m?.title ?? f.momentId}</span>
                </div>
                <ImageCompare before={f.before} after={f.after} />
              </div>
            );
          })}
          {!frames.length && <p className="py-10 text-center text-[13px] text-muted-foreground md:col-span-2">No frames returned.</p>}
        </div>
        <div className="flex justify-end gap-2 border-t border-border px-5 py-3">
          <button
            type="button"
            onClick={() => onOpenChange(false)}
            className="h-9 rounded-md border border-border px-4 font-mono text-[11.5px] text-muted-foreground transition hover:text-foreground"
          >
            keep editing
          </button>
          <button
            type="button"
            onClick={() => {
              onOpenChange(false);
              onRecast();
            }}
            className="flex h-9 items-center gap-2 rounded-md bg-primary px-4 font-mono text-[12px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110 box-glow"
          >
            <Zap className="size-3.5" /> looks good, recast
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function ImageCompare({ before, after, className }: { before: string; after: string; className?: string }) {
  const [pos, setPos] = useState(50);
  return (
    <div
      className={cn("relative aspect-video w-full cursor-ew-resize overflow-hidden rounded-[4px] border border-border bg-black select-none", className)}
      onPointerMove={(e) => {
        if (e.buttons !== 1 && e.pointerType === "mouse") return;
        const r = e.currentTarget.getBoundingClientRect();
        setPos(Math.min(100, Math.max(0, ((e.clientX - r.left) / r.width) * 100)));
      }}
      onPointerDown={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        setPos(Math.min(100, Math.max(0, ((e.clientX - r.left) / r.width) * 100)));
      }}
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={after} alt="after" className="absolute inset-0 size-full object-cover" draggable={false} />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={before}
        alt="before"
        className="absolute inset-0 size-full object-cover"
        style={{ clipPath: `inset(0 ${100 - pos}% 0 0)` }}
        draggable={false}
      />
      <div className="pointer-events-none absolute inset-y-0 w-0.5 bg-primary shadow-[0_0_10px_var(--signal)]" style={{ left: `${pos}%` }} />
      <span className="label-mono absolute bottom-2 left-2 rounded-sm bg-black/60 px-1.5 text-[9px] text-white/80">before</span>
      <span className="label-mono absolute right-2 bottom-2 rounded-sm bg-primary px-1.5 text-[9px] text-primary-foreground">after</span>
    </div>
  );
}
