"use client";

import { Suspense } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { ArrowRight } from "lucide-react";
import { SHOWCASE, useLaptop } from "@/lib/showcase";
import { STORY, storyKeyFor, type StoryKey } from "@/lib/story";
import { cn } from "@/lib/utils";
import { Logo } from "./logo";

/** One bar: the five steps of the story, the pitch, and "next" on step pages. */
export function TopNav() {
  return (
    <header className="sticky top-0 z-40 border-b border-border bg-background/85 backdrop-blur-md">
      <Suspense fallback={<Bar current={null} pitch={false} />}>
        <LiveBar />
      </Suspense>
    </header>
  );
}

function LiveBar() {
  const pathname = usePathname();
  const search = useSearchParams();
  return <Bar current={storyKeyFor(pathname, new URLSearchParams(search.toString()))} pitch={pathname === "/pitch"} />;
}

function Bar({ current, pitch }: { current: StoryKey | null; pitch: boolean }) {
  const i = STORY.findIndex((s) => s.key === current);
  // the last step leads to the pitch
  const next = i < 0 ? undefined : (STORY[i + 1] ?? { href: "/pitch", verb: "Pitch" });
  return (
    <div className="mx-auto flex h-12 max-w-[1600px] items-center gap-5 px-4 md:px-6">
      <Link href="/" className="shrink-0">
        <Logo />
      </Link>

      <nav className="hidden min-w-0 items-center gap-0.5 overflow-x-auto md:flex">
        {STORY.map((s, k) => (
          <Link
            key={s.key}
            href={s.href}
            className={cn(
              "label-mono relative flex shrink-0 items-center gap-1.5 rounded-sm px-2.5 py-1 transition-colors",
              s.key === current ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground",
            )}
          >
            <span className={s.key === current ? "text-primary/60" : "text-muted-foreground/50"}>{s.n}</span>
            {s.verb}
            {i > k && <span className="text-primary">✓</span>}
            {s.key === current && <span className="absolute inset-x-2 -bottom-[9px] h-px bg-primary shadow-[0_0_8px_var(--signal)]" />}
          </Link>
        ))}
        <span className="mx-2 h-4 w-px bg-border" />
        <Link
          href="/pitch"
          className={cn(
            "label-mono relative shrink-0 rounded-sm px-2.5 py-1 transition-colors",
            pitch ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground",
          )}
        >
          pitch
        </Link>
      </nav>

      <span className="ml-auto" />
      {SHOWCASE && <LaptopBadge />}
      {next && (
        <Link
          href={next.href}
          className="label-mono flex shrink-0 items-center gap-1.5 rounded-sm bg-primary px-3 py-1.5 text-[10.5px] text-primary-foreground transition hover:brightness-110"
        >
          next: {next.verb} <ArrowRight className="size-3" />
        </Link>
      )}
    </div>
  );
}

/** Showcase only: is the real pipeline (the laptop) behind this site right now? */
function LaptopBadge() {
  const on = useLaptop();
  if (on === null) return null;
  return (
    <span
      title={on ? "The real pipeline runs on the laptop right now" : "Laptop offline: replaying finished versions"}
      className={cn("label-mono flex shrink-0 items-center gap-1.5 text-[10px]", on ? "text-primary" : "text-muted-foreground")}
    >
      <span className={cn("size-1.5 rounded-full", on ? "animate-pulse-dot bg-primary shadow-[0_0_6px_var(--signal)]" : "bg-muted-foreground/50")} />
      {on ? "live · laptop" : "demo"}
    </span>
  );
}
