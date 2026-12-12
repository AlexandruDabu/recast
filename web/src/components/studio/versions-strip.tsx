"use client";

import { Loader2 } from "lucide-react";
import { Frame } from "@/components/hack/frame";
import type { Job, Render } from "@/lib/api";
import { cn } from "@/lib/utils";

/** All recasts of this source, newest first: open one, or pick which version the A/B compares against. */
export function VersionsStrip({
  renders,
  pending,
  activeId,
  leftId,
  onOpen,
  onSource,
  onCompareLeft,
}: {
  renders: Render[];
  /** A version still rendering: shown first, where it will land. */
  pending?: { version: number; job: Job } | null;
  activeId: string | null;
  leftId: string | null;
  onOpen: (r: Render) => void;
  onSource: () => void;
  onCompareLeft: (id: string | null) => void;
}) {
  const ordered = [...renders].sort((a, b) => b.version - a.version);
  // the latest version made live (prepared sample versions never count as new)
  const newId = ordered[0] && !ordered[0].sample && !pending ? ordered[0].id : null;
  return (
    <Frame
      index="v"
      label="versions"
      actions={<span className="label-mono text-[10px] text-muted-foreground">click one to compare</span>}
    >
      <div className="flex gap-2 overflow-x-auto p-3">
        {pending && <PendingCard version={pending.version} job={pending.job} />}
        {ordered.map((r) => {
          const first = r.plan.find((p) => p.enabled);
          return (
            <VersionCard
              key={r.id}
              label={`v${r.version}`}
              title={r.title ?? first?.change ?? "recast"}
              isNew={r.id === newId}
              active={activeId === r.id}
              isLeft={leftId === r.id}
              onOpen={() => onOpen(r)}
              onLeft={() => onCompareLeft(r.id)}
            />
          );
        })}
        <VersionCard
          label="v0"
          title="original"
          active={activeId === null}
          isLeft={leftId === null}
          onOpen={onSource}
          onLeft={() => onCompareLeft(null)}
        />
      </div>
    </Frame>
  );
}

function PendingCard({ version, job }: { version: number; job: Job }) {
  const pct = Math.round(Math.min(1, job.progress > 1 ? job.progress / 100 : job.progress) * 100);
  return (
    <div className="relative w-44 shrink-0 overflow-hidden rounded-md border border-dashed border-primary/60 bg-primary/[0.06] p-2.5">
      <div className="flex items-center gap-2 font-mono text-[12px] font-semibold text-primary">
        <Loader2 className="size-3.5 animate-spin" />v{version}
        <span className="ml-auto tabular-nums">{pct}%</span>
      </div>
      <div className="mt-1 text-[12px] leading-snug text-foreground/70">rendering…</div>
      <div className="absolute inset-x-0 bottom-0 h-[3px] bg-primary/15">
        <div className="h-full bg-primary transition-[width] duration-700" style={{ width: `${Math.max(pct, 3)}%` }} />
      </div>
    </div>
  );
}

function VersionCard({
  label,
  title,
  isNew,
  active,
  isLeft,
  onOpen,
  onLeft,
}: {
  label: string;
  title: string;
  isNew?: boolean;
  active: boolean;
  isLeft: boolean;
  onOpen: () => void;
  onLeft: () => void;
}) {
  return (
    <div
      className={cn(
        "group relative w-44 shrink-0 rounded-md border transition",
        active ? "border-primary/60 bg-primary/[0.07]" : "border-border bg-background/40 hover:border-primary/40",
        isNew && "border-primary shadow-[0_0_18px_-6px_var(--signal)]",
      )}
    >
      {isNew && (
        <span className="label-mono absolute -top-2 right-2 z-10 rounded-[3px] bg-primary px-1.5 py-px text-[9px] font-bold text-primary-foreground shadow-[0_0_10px_var(--signal)]">
          new
        </span>
      )}
      <button type="button" onClick={onOpen} className="flex w-full items-start gap-2 p-2.5 text-left">
        <span className={cn("font-mono text-[12px] font-semibold", active ? "text-primary" : "text-foreground")}>{label}</span>
        <span className="text-[12.5px] leading-snug text-foreground/85">{title}</span>
      </button>
      {/* pick the left side of the A/B: on hover, or while chosen */}
      <button
        type="button"
        onClick={onLeft}
        title="Use as the left side of the A/B"
        className={cn(
          "label-mono absolute right-1.5 bottom-1.5 rounded-[2px] border px-1 text-[8.5px] transition",
          isLeft ? "border-cyan/50 text-cyan" : "border-border text-muted-foreground opacity-0 group-hover:opacity-100 hover:text-foreground",
        )}
      >
        {isLeft ? "a/b left" : "set as left"}
      </button>
    </div>
  );
}
