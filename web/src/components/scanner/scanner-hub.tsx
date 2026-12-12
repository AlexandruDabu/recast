"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ScanSearch, Users } from "lucide-react";
import { DiscoverView } from "./discover-view";
import { ScannerView } from "./scanner-view";
import { cn } from "@/lib/utils";

/** Module 02: Discover (find many creators) + Deep scan (one creator, video by video). */
export function ScannerHub() {
  const search = useSearchParams();
  const mode = search.get("mode") === "scan" || search.get("id") || search.get("job") ? "scan" : "discover";
  const tab = (m: "discover" | "scan", label: string, Icon: typeof Users, hint: string) => (
    <Link
      href={m === "scan" ? "/scanner?mode=scan" : "/scanner"}
      scroll={false}
      className={cn(
        "group flex items-center gap-2.5 rounded-md border px-3.5 py-2 transition",
        mode === m ? "border-primary/50 bg-primary/10" : "border-border hover:border-primary/30 hover:bg-muted/40",
      )}
    >
      <Icon className={cn("size-4", mode === m ? "text-primary" : "text-muted-foreground")} />
      <span>
        <span className={cn("block font-mono text-[12px]", mode === m ? "text-primary" : "text-foreground")}>{label}</span>
        <span className="block text-[11px] text-muted-foreground">{hint}</span>
      </span>
    </Link>
  );
  return (
    <div className="mx-auto w-full max-w-[1600px] px-4 py-8 md:px-6">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="label-mono text-primary">steps 01–02 · research &amp; vet</div>
          <h1 className="mt-1 font-mono text-3xl font-semibold tracking-tight">Creator Scanner</h1>
          <p className="mt-2 max-w-2xl text-[14px] text-muted-foreground">
            Find the creators your audience already watches. Real follower, view and like counts from the platforms; AI judges the fit. Then deep-scan,
            negotiate, and recast their past sponsor reads.
          </p>
        </div>
        <div className="flex gap-2">
          {tab("discover", "discover", Users, "find creators that fit")}
          {tab("scan", "deep scan", ScanSearch, "one creator, video by video")}
        </div>
      </div>
      {mode === "discover" ? <DiscoverView /> : <ScannerView />}
    </div>
  );
}
