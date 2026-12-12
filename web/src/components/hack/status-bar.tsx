"use client";

import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";

/** tmux-style status line pinned to the bottom of the viewport. */
export function StatusBar() {
  const pathname = usePathname();
  const [now, setNow] = useState<string>("--:--:--");

  useEffect(() => {
    const tick = () =>
      setNow(new Date().toLocaleTimeString("en-GB", { hour12: false }));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, []);

  const path = pathname === "/" ? "~" : `~${pathname}`;

  return (
    <footer className="fixed inset-x-0 bottom-0 z-40 flex h-7 items-stretch border-t border-border bg-panel/95 font-mono text-[11px] backdrop-blur">
      <span className="flex items-center bg-primary px-3 font-semibold text-primary-foreground">
        RECAST
      </span>
      <span className="flex items-center bg-primary/15 px-3 text-primary">
        reverseAI@hackstage
      </span>
      <span className="flex min-w-0 items-center truncate px-3 text-muted-foreground">
        <span className="text-foreground/80">{path}</span>
        <span className="ml-1 inline-block h-3 w-1.5 animate-blink bg-primary/80" />
      </span>
      <span className="ml-auto hidden items-center gap-4 px-3 text-muted-foreground md:flex">
        <span>
          gpu <span className="text-primary">mps</span>
        </span>
        <span>
          fal <span className="text-primary">●</span>
        </span>
        <span>
          claude <span className="text-primary">●</span>
        </span>
        <span>
          11labs <span className="text-primary">●</span>
        </span>
        <span>
          cobalt <span className="text-primary">●</span>
        </span>
      </span>
      <span className="flex items-center border-l border-border px-3 tabular-nums text-foreground/90">
        {now}
      </span>
    </footer>
  );
}
