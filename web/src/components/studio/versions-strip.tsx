"use client";

import { GitBranch } from "lucide-react";
import { Frame } from "@/components/hack/frame";
import type { Render } from "@/lib/api";
import type { Project } from "@/lib/types";
import { cn } from "@/lib/utils";

/** All recasts of this source: open one, or pick which version the A/B compares against. */
export function VersionsStrip({
  project,
  renders,
  activeId,
  leftId,
  onOpen,
  onSource,
  onCompareLeft,
}: {
  project: Project;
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
      actions={<span className="label-mono text-[10px] text-muted-foreground">same shoot · {renders.length + 1} cuts</span>}
    >
      <div className="flex gap-2 overflow-x-auto p-3">
        <VersionCard
          label="v0"
          title="original"
          sub={project.pitch.sponsor}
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
              sub={`${r.plan.filter((p) => p.enabled).length} edits · ${new Date(r.createdAt).toLocaleTimeString("en-GB", { hour12: false })}`}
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
  sub,
  active,
  isLeft,
  onOpen,
  onLeft,
}: {
  label: string;
  title: string;
  sub: string;
  active: boolean;
  isLeft: boolean;
  onOpen: () => void;
  onLeft: () => void;
}) {
  return (
    <div
      className={cn(
        "flex w-56 shrink-0 flex-col gap-1.5 rounded-md border p-2.5 transition",
        active ? "border-primary/60 bg-primary/[0.07]" : "border-border bg-background/40 hover:border-primary/30",
      )}
    >
      <button type="button" onClick={onOpen} className="flex items-center gap-2 text-left">
        <GitBranch className={cn("size-3.5", active ? "text-primary" : "text-muted-foreground")} />
        <span className="font-mono text-[12px] font-semibold">{label}</span>
        <span className="truncate text-[12px] text-foreground/85">{title}</span>
      </button>
      <div className="truncate font-mono text-[10px] text-muted-foreground">{sub}</div>
      <button
        type="button"
        onClick={onLeft}
        className={cn(
          "label-mono self-start rounded-[2px] border px-1.5 text-[9px] transition",
          isLeft ? "border-cyan/50 text-cyan" : "border-border text-muted-foreground hover:text-foreground",
        )}
      >
        {isLeft ? "a/b left side" : "compare against"}
      </button>
    </div>
  );
}
