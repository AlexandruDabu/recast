"use client";

import { useEffect, useState } from "react";
import { cn } from "@/lib/utils";

export type LogLine = {
  text: string;
  tone?: "dim" | "ok" | "warn" | "cmd" | "accent";
  /** delay before this line appears (ms) */
  delay?: number;
};

const toneClass: Record<NonNullable<LogLine["tone"]>, string> = {
  dim: "text-muted-foreground",
  ok: "text-primary",
  warn: "text-amber",
  cmd: "text-foreground",
  accent: "text-cyan",
};

/** Lines that "boot" one after another, terminal style. */
export function TerminalLog({
  lines,
  className,
  title = "zsh — reverseAI@hackstage",
  loop = false,
}: {
  lines: LogLine[];
  className?: string;
  title?: string;
  loop?: boolean;
}) {
  const [count, setCount] = useState(0);

  useEffect(() => {
    if (count >= lines.length) {
      if (!loop) return;
      const t = setTimeout(() => setCount(0), 4000);
      return () => clearTimeout(t);
    }
    const t = setTimeout(() => setCount((c) => c + 1), lines[count]?.delay ?? 220);
    return () => clearTimeout(t);
  }, [count, lines, loop]);

  return (
    <div
      className={cn(
        "overflow-hidden rounded-md border border-border bg-[oklch(0.1_0.008_165)] shadow-[0_30px_80px_-30px_oklch(0_0_0/80%)]",
        className,
      )}
    >
      <div className="flex h-8 items-center gap-2 border-b border-border px-3">
        <span className="size-2.5 rounded-full bg-[oklch(0.65_0.2_25)]" />
        <span className="size-2.5 rounded-full bg-amber/80" />
        <span className="size-2.5 rounded-full bg-primary/80" />
        <span className="ml-2 truncate font-mono text-[11px] text-muted-foreground">{title}</span>
      </div>
      <div className="space-y-1 p-4 font-mono text-[12px] leading-relaxed">
        {lines.slice(0, count).map((l, i) => (
          <div key={i} className={cn("whitespace-pre-wrap", toneClass[l.tone ?? "dim"])}>
            {l.tone === "cmd" && <span className="mr-2 text-primary">❯</span>}
            {l.text}
          </div>
        ))}
        <div className="flex items-center">
          <span className="mr-2 text-primary">❯</span>
          <span className="inline-block h-3.5 w-2 animate-blink bg-primary" />
        </div>
      </div>
    </div>
  );
}
