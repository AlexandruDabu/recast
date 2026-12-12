import { Crosshair } from "lucide-react";
import { Brackets } from "@/components/hack/frame";
import { DIFFICULTY } from "@/lib/lanes";
import type { Project } from "@/lib/types";

export function PromoCard({ project }: { project: Project }) {
  const p = project.pitch;
  const by = (d: "easy" | "ok" | "risky") => project.moments.filter((m) => m.difficulty === d).length;

  return (
    <section className="relative flex flex-wrap items-center gap-x-5 gap-y-1 rounded-md border border-primary/25 bg-gradient-to-r from-primary/[0.08] to-panel px-4 py-2.5">
      <Brackets />
      <span className="flex items-center gap-2 text-[15px] font-medium">
        <Crosshair className="size-4 text-primary" />
        This video promotes <span className="text-primary text-glow">{p.sponsor}</span>
      </span>
      <span className="flex flex-wrap gap-x-3 gap-y-1">
        {(["easy", "ok", "risky"] as const).map((d) =>
          by(d) ? (
            <span key={d} className="flex items-center gap-1.5 font-mono text-[11px] text-muted-foreground">
              <span className={`size-1.5 rounded-full ${DIFFICULTY[d].dot}`} />
              {by(d)} {DIFFICULTY[d].label}
            </span>
          ) : null,
        )}
      </span>
    </section>
  );
}
