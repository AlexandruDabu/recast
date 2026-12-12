"use client";

import { Frame } from "@/components/hack/frame";
import type { Render } from "@/lib/api";
import { cn } from "@/lib/utils";

/** All recasts of this source: open one, or pick which version the A/B compares against. */
export function VersionsStrip({
  renders,
  activeId,
  leftId,
  onOpen,
  onSource,
  onCompareLeft,
}: {
  renders: Render[];
  activeId: string | null;
  leftId: string | null;
  onOpen: (r: Render) => void;
  onSource: () => void;
  onCompareLeft: (id: string | null) => void;
}) {
  return (
    <Frame
      index="v"
      label="versions"
      actions={<span className="label-mono text-[10px] text-muted-foreground">click one to compare</span>}
    >
      <div className="flex gap-2 overflow-x-auto p-3">
        <VersionCard
          label="v0"
          title="original"
          active={activeId === null}
          isLeft={leftId === null}
          onOpen={onSource}
          onLeft={() => onCompareLeft(null)}
        />
        {renders.map((r) => {
          const first = r.plan.find((p) => p.enabled);
          return (
            <VersionCard
              key={r.id}
              label={`v${r.version}`}
              title={r.title ?? first?.change ?? "recast"}
              active={activeId === r.id}
              isLeft={leftId === r.id}
              onOpen={() => onOpen(r)}
              onLeft={() => onCompareLeft(r.id)}
            />
          );
        })}
      </div>
    </Frame>
  );
}

function VersionCard({
  label,
  title,
  active,
  isLeft,
  onOpen,
  onLeft,
}: {
  label: string;
  title: string;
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
      )}
    >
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
