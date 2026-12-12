"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { ArrowLeft, ArrowRight, Camera } from "lucide-react";
import { STORY, STORY_BRAND, storyKeyFor } from "@/lib/story";
import { cn } from "@/lib/utils";

/** Thin stepper under the top nav on module pages: where you are in the story, and the next step. */
export function StoryBar() {
  const pathname = usePathname();
  const search = useSearchParams();
  const key = storyKeyFor(pathname, new URLSearchParams(search.toString()));
  if (!key) return null;
  const i = STORY.findIndex((s) => s.key === key);
  const prev = STORY[i - 1];
  const next = STORY[i + 1];

  return (
    <div className="border-b border-border bg-panel/60">
      <div className="mx-auto flex h-10 max-w-[1600px] items-center gap-4 px-4 md:px-6">
        <Link href="/#story" className="label-mono hidden shrink-0 text-[9.5px] text-muted-foreground hover:text-primary lg:block">
          the story <span className="text-muted-foreground/50">{"//"}</span> <span className="text-foreground/80">{STORY_BRAND}</span>
        </Link>

        <ol className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
          {STORY.map((s, k) => (
            <li key={s.key} className="flex shrink-0 items-center gap-1">
              {s.key === "recast" && (
                <>
                  <span
                    title="The one job we leave to the creator"
                    className="label-mono flex items-center gap-1 rounded-sm border border-dashed border-border px-1.5 py-0.5 text-[9px] text-muted-foreground/70"
                  >
                    <Camera className="size-3" /> creator films
                  </span>
                  <span className="text-muted-foreground/40">→</span>
                </>
              )}
              <Link
                href={s.href}
                className={cn(
                  "label-mono flex items-center gap-1.5 rounded-sm px-2 py-0.5 text-[10px] transition-colors",
                  s.key === key
                    ? "bg-primary/15 text-primary shadow-[inset_0_0_0_1px_var(--signal)]"
                    : k < i
                      ? "text-foreground/70 hover:text-primary"
                      : "text-muted-foreground hover:text-foreground",
                )}
              >
                <span className={s.key === key ? "text-primary/70" : "text-muted-foreground/50"}>{s.n}</span>
                {s.verb}
                {k < i && <span className="text-primary">✓</span>}
              </Link>
              {k < STORY.length - 1 && <span className="text-muted-foreground/40">→</span>}
            </li>
          ))}
        </ol>

        <div className="flex shrink-0 items-center gap-2">
          {prev && (
            <Link href={prev.href} className="label-mono hidden items-center gap-1 text-[9.5px] text-muted-foreground hover:text-foreground sm:flex">
              <ArrowLeft className="size-3" /> {prev.verb}
            </Link>
          )}
          {next ? (
            <Link
              href={next.href}
              className="label-mono flex items-center gap-1.5 rounded-sm bg-primary px-2.5 py-1 text-[10px] text-primary-foreground transition hover:brightness-110"
            >
              next: {next.verb} <ArrowRight className="size-3" />
            </Link>
          ) : (
            <Link
              href="/#story"
              className="label-mono flex items-center gap-1.5 rounded-sm border border-primary/50 px-2.5 py-1 text-[10px] text-primary transition hover:bg-primary/10"
            >
              story complete ✓
            </Link>
          )}
        </div>
      </div>
    </div>
  );
}
