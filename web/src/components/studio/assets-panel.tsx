"use client";

import { useRef, useState } from "react";
import { ImagePlus, Paperclip, Sparkles } from "lucide-react";
import type { PlanItem } from "@/lib/types";
import { cn } from "@/lib/utils";

export function AssetsPanel({ plan, onFiles }: { plan: PlanItem[]; onFiles: (files: File[]) => void }) {
  const [drag, setDrag] = useState(false);
  const [uploaded, setUploaded] = useState<File[]>([]);
  const ref = useRef<HTMLInputElement>(null);
  const needed = plan.filter((p) => p.enabled && p.asset);

  const take = (fs: File[]) => {
    if (!fs.length) return;
    setUploaded((u) => [...u, ...fs]);
    onFiles(fs);
  };

  return (
    <div className="h-full space-y-5 overflow-y-auto p-4">
      <button
        type="button"
        onClick={() => ref.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          take(Array.from(e.dataTransfer.files));
        }}
        className={cn(
          "flex w-full flex-col items-center gap-2 rounded-md border border-dashed px-4 py-7 text-center transition",
          drag ? "border-primary bg-primary/10" : "border-border hover:border-primary/50 hover:bg-primary/5",
        )}
      >
        <ImagePlus className="size-5 text-primary" />
        <span className="text-[13px] text-foreground">Drop product shots, logos, screen recordings</span>
        <span className="font-mono text-[10.5px] text-muted-foreground">png · jpg · mp4 · svg</span>
      </button>
      <input
        ref={ref}
        type="file"
        multiple
        className="hidden"
        onChange={(e) => take(Array.from(e.target.files ?? []))}
      />

      {uploaded.length > 0 && (
        <div className="space-y-2">
          <div className="label-mono text-[10px] text-muted-foreground">uploaded</div>
          {uploaded.map((f) => (
            <div key={f.name + f.size} className="flex items-center gap-2 rounded-sm border border-border px-2.5 py-1.5 font-mono text-[11px]">
              <Paperclip className="size-3 text-amber" />
              <span className="truncate">{f.name}</span>
              <span className="ml-auto text-muted-foreground">{(f.size / 1024).toFixed(0)} kb</span>
            </div>
          ))}
        </div>
      )}

      <div className="space-y-2">
        <div className="label-mono text-[10px] text-muted-foreground">required by plan</div>
        {needed.length === 0 && <p className="text-[12px] text-muted-foreground/70">Nothing yet. The plan decides which assets are needed.</p>}
        {needed.map((p) => (
          <div key={p.id} className="flex items-center gap-2 rounded-sm border border-border bg-background/40 px-2.5 py-2">
            {p.asset!.kind === "generate" ? (
              <Sparkles className="size-3.5 shrink-0 text-violet" />
            ) : (
              <Paperclip className="size-3.5 shrink-0 text-amber" />
            )}
            <span className="truncate text-[12.5px]">{p.asset!.label}</span>
            <span className="label-mono ml-auto shrink-0 text-[9px] text-muted-foreground">
              {p.asset!.kind === "generate" ? "ai · pending" : "needs upload"}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
