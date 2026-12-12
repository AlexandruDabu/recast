import { Crosshair, TriangleAlert } from "lucide-react";
import { Brackets } from "@/components/hack/frame";
import { DIFFICULTY } from "@/lib/lanes";
import type { Project } from "@/lib/types";

export function PromoCard({ project }: { project: Project }) {
  const p = project.pitch;
  const by = (d: "easy" | "ok" | "risky") => project.moments.filter((m) => m.difficulty === d).length;

  const fields: [string, string][] = [
    ["sponsor", p.sponsor],
    ["product", p.product],
    ["claim", p.claim],
    ["cta", p.cta],
    ["audience", p.audience],
    ["format", p.format],
  ];

  return (
    <section className="relative overflow-hidden rounded-md border border-primary/25 bg-gradient-to-br from-primary/[0.07] via-panel to-panel">
      <Brackets />
      <div className="absolute inset-y-0 right-0 w-1/3 bg-stripes opacity-40 [mask-image:linear-gradient(to_left,black,transparent)]" />
      <div className="relative flex flex-col gap-4 p-4 lg:flex-row lg:items-start">
        <div className="flex shrink-0 flex-col gap-2 lg:w-56">
          <span className="label-mono flex items-center gap-2 text-primary">
            <Crosshair className="size-3.5" />
            target acquired
          </span>
          <p className="text-[15px] font-medium leading-snug text-foreground">
            This video promotes <span className="text-primary text-glow">{p.sponsor}</span>.
          </p>
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1">
            {(["easy", "ok", "risky"] as const).map((d) =>
              by(d) ? (
                <span key={d} className="flex items-center gap-1.5 font-mono text-[10.5px] text-muted-foreground">
                  <span className={`size-1.5 rounded-full ${DIFFICULTY[d].dot}`} />
                  {by(d)} {DIFFICULTY[d].label}
                </span>
              ) : null,
            )}
          </div>
        </div>
        <dl className="grid flex-1 grid-cols-1 gap-x-6 gap-y-2.5 sm:grid-cols-2 xl:grid-cols-3">
          {fields.map(([k, v]) => (
            <div key={k} className="min-w-0">
              <dt className="label-mono text-[10px] text-muted-foreground/70">{k}</dt>
              <dd className="mt-0.5 truncate text-[13px] text-foreground/90" title={v}>
                {v}
              </dd>
            </div>
          ))}
        </dl>
      </div>
      {p.note && (
        <div className="relative flex items-start gap-2 border-t border-amber/20 bg-amber/[0.06] px-4 py-2 text-[12px] text-amber/90">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
          {p.note}
        </div>
      )}
    </section>
  );
}
