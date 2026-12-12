"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Check, Loader2, X } from "lucide-react";
import { api, type Job } from "@/lib/api";
import { JOB_EVENT, untrackJob, useTrackedJobs, type Tracked } from "@/lib/job-tracker";
import { cn } from "@/lib/utils";

/** Bright bar under the nav while a render runs: survives refresh and page changes, so nobody thinks it crashed. */
export function JobBar() {
  const jobs = useTrackedJobs();
  if (!jobs.length) return null;
  return (
    <div className="sticky top-12 z-30 border-b border-primary/40 bg-background/95 backdrop-blur-md">
      {jobs.map((t) => (
        <JobRow key={t.id} t={t} />
      ))}
    </div>
  );
}

const pctOf = (j: Job | null) => (j ? Math.round(Math.min(1, j.progress > 1 ? j.progress / 100 : j.progress) * 100) : 0);
const mmss = (ms: number) => `${Math.floor(ms / 60000)}:${String(Math.floor((ms % 60000) / 1000)).padStart(2, "0")}`;

function JobRow({ t }: { t: Tracked }) {
  const pathname = usePathname();
  const [job, setJob] = useState<Job | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [lost, setLost] = useState(false);

  useEffect(() => {
    let alive = true;
    (async () => {
      let misses = 0;
      while (alive) {
        try {
          const j = await api.job(t.id);
          misses = 0;
          if (!alive) return;
          setJob(j);
          setElapsed(Date.now() - t.startedAt);
          if (j.status === "done" || j.status === "error") {
            window.dispatchEvent(new CustomEvent(JOB_EVENT, { detail: { id: t.id, status: j.status } }));
            return;
          }
        } catch {
          // busy laptop or a bridge hiccup: keep asking; give up only after a long silence
          if (++misses >= 40) {
            if (alive) setLost(true);
            return;
          }
        }
        await new Promise((r) => setTimeout(r, misses ? Math.min(2000 * misses, 10_000) : 2000));
      }
    })();
    return () => {
      alive = false;
    };
  }, [t.id, t.startedAt]);

  const done = job?.status === "done";
  const failed = job?.status === "error";
  const pct = done ? 100 : pctOf(job);
  const here = pathname === t.href.split("?")[0];
  const open = !here && (
    <Link href={t.href} className="label-mono shrink-0 rounded-sm border border-current px-2 py-0.5 text-[10px] hover:bg-white/10">
      open
    </Link>
  );

  return (
    <div
      className={cn(
        "relative overflow-hidden",
        done ? "bg-primary/20" : failed || lost ? "bg-red-500/15" : "bg-primary/10",
      )}
    >
      <div className="mx-auto flex min-h-11 max-w-[1600px] items-center gap-3 px-4 py-2 md:px-6">
        {done ? (
          <Check className="size-4 shrink-0 text-primary" />
        ) : failed || lost ? (
          <X className="size-4 shrink-0 text-red-400" />
        ) : (
          <Loader2 className="size-4 shrink-0 animate-spin text-primary" />
        )}
        <span className={cn("shrink-0 font-mono text-[13px] font-semibold", failed || lost ? "text-red-300" : "text-primary")}>
          {done ? `${t.label} is ready` : failed ? `${t.label} failed` : lost ? `lost track of ${t.label}` : `${t.label} · rendering ${pct}%`}
        </span>
        <span className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-muted-foreground">
          {done
            ? "open it in Versions"
            : failed
              ? job?.error ?? "see the laptop for details"
              : lost
                ? "the laptop stopped answering; the render may still finish there"
                : `${job?.log.at(-1) ?? job?.stage ?? "starting…"} · ${mmss(elapsed)} · runs on the laptop, safe to refresh or leave`}
        </span>
        {open}
        {(done || failed || lost) && (
          <button
            type="button"
            onClick={() => untrackJob(t.id)}
            aria-label="Dismiss"
            className="shrink-0 rounded-sm p-1 text-muted-foreground hover:bg-white/10 hover:text-foreground"
          >
            <X className="size-3.5" />
          </button>
        )}
      </div>
      {/* progress line across the whole bar */}
      {!failed && !lost && (
        <div className="absolute inset-x-0 bottom-0 h-[3px] bg-primary/15">
          <div
            className={cn("h-full bg-primary shadow-[0_0_10px_var(--signal)] transition-[width] duration-700", !done && "animate-pulse")}
            style={{ width: `${Math.max(pct, 3)}%` }}
          />
        </div>
      )}
    </div>
  );
}
