import { Link2, MousePointerClick } from "lucide-react";
import { Frame } from "@/components/hack/frame";
import { DIFFICULTY, LANES, METHODS, shortTime } from "@/lib/lanes";
import type { Project } from "@/lib/types";
import { cn } from "@/lib/utils";

export function MomentInspector({
  project,
  selectedId,
  onSelect,
}: {
  project: Project;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const m = project.moments.find((x) => x.id === selectedId);

  return (
    <Frame index="04" label="inspector" brackets={false}>
      {!m ? (
        <div className="flex items-center gap-3 px-4 py-4 text-[12.5px] text-muted-foreground">
          <MousePointerClick className="size-4 text-primary/70" />
          Select a moment on the timeline or a box in the viewport.
        </div>
      ) : (
        <div className="grid gap-4 p-4 md:grid-cols-[minmax(0,1fr)_220px]">
          <div className="min-w-0 space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className={cn("label-mono rounded-[3px] border px-1.5 text-[10px]", LANES[m.lane].border, LANES[m.lane].bg, LANES[m.lane].text)}>
                {LANES[m.lane].label}
              </span>
              <span className="font-mono text-[11px] text-muted-foreground">
                {shortTime(m.start)} → {shortTime(m.end)} · {(m.end - m.start).toFixed(1)}s
              </span>
            </div>
            <h3 className="text-[15px] font-medium">{m.title}</h3>
            <p className="text-[13px] leading-relaxed text-muted-foreground">{m.detail}</p>
            {m.links?.length ? (
              <div className="flex flex-wrap items-center gap-1.5 pt-1">
                <Link2 className="size-3 text-muted-foreground" />
                <span className="label-mono text-[9.5px] text-muted-foreground">linked</span>
                {m.links.map((id) => {
                  const l = project.moments.find((x) => x.id === id);
                  if (!l) return null;
                  return (
                    <button
                      key={id}
                      type="button"
                      onClick={() => onSelect(id)}
                      className={cn("rounded-[3px] border px-1.5 font-mono text-[10px] transition hover:brightness-125", LANES[l.lane].border, LANES[l.lane].text)}
                    >
                      {l.title}
                    </button>
                  );
                })}
              </div>
            ) : null}
          </div>
          <dl className="space-y-2.5 border-border md:border-l md:pl-4">
            <div>
              <dt className="label-mono text-[9.5px] text-muted-foreground/70">confidence</dt>
              <dd className="mt-1 flex items-center gap-2">
                <span className="h-1 flex-1 overflow-hidden rounded-full bg-muted">
                  <span className="block h-full bg-primary" style={{ width: `${m.confidence * 100}%` }} />
                </span>
                <span className="font-mono text-[11px] tabular-nums">{(m.confidence * 100).toFixed(0)}%</span>
              </dd>
            </div>
            <div>
              <dt className="label-mono text-[9.5px] text-muted-foreground/70">swap method</dt>
              <dd className="mt-1 flex flex-wrap gap-1">
                {m.methods.map((x) => (
                  <span key={x} className="rounded-[2px] bg-muted px-1.5 font-mono text-[10.5px] text-foreground/85">
                    {METHODS[x]}
                  </span>
                ))}
              </dd>
            </div>
            <div>
              <dt className="label-mono text-[9.5px] text-muted-foreground/70">difficulty</dt>
              <dd className={cn("mt-1 flex items-center gap-1.5 font-mono text-[11px]", DIFFICULTY[m.difficulty].text)}>
                <span className={cn("size-1.5 rounded-full", DIFFICULTY[m.difficulty].dot)} />
                {DIFFICULTY[m.difficulty].label}
              </dd>
            </div>
          </dl>
        </div>
      )}
    </Frame>
  );
}
