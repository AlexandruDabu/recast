"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Lock } from "lucide-react";
import { cn } from "@/lib/utils";
import { Logo } from "./logo";

type NavItem = { href: string; label: string; key: string; match?: string; locked?: boolean };

const NAV: NavItem[] = [
  { href: "/", label: "story", key: "00" },
  { href: "/scanner", label: "scanner", key: "01" },
  { href: "/negotiator", label: "negotiator", key: "02" },
  { href: "/studio/selly-promo", match: "/studio", label: "studio", key: "03" },
  { href: "/create", label: "create", key: "04" },
  { href: "/pitch", label: "pitch", key: "05" },
];

export function TopNav() {
  const pathname = usePathname();
  return (
    <header className="sticky top-0 z-40 border-b border-border bg-background/85 backdrop-blur-md">
      <div className="mx-auto flex h-12 max-w-[1600px] items-center gap-6 px-4 md:px-6">
        <Link href="/" className="shrink-0">
          <Logo />
        </Link>

        <nav className="hidden items-center gap-1 md:flex">
          {NAV.map((item) => {
            const active = item.match
              ? pathname.startsWith(item.match)
              : pathname === item.href;
            if (item.locked) {
              return (
                <span
                  key={item.label}
                  title="Stretch goal: unlocks after feature freeze"
                  className="label-mono flex cursor-not-allowed items-center gap-1.5 px-2.5 py-1 text-muted-foreground/50"
                >
                  <span className="text-muted-foreground/40">{item.key}</span>
                  {item.label}
                  <Lock className="size-3" />
                </span>
              );
            }
            return (
              <Link
                key={item.label}
                href={item.href}
                className={cn(
                  "label-mono relative flex items-center gap-1.5 rounded-sm px-2.5 py-1 transition-colors",
                  active
                    ? "bg-primary/10 text-primary"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )}
              >
                <span className={active ? "text-primary/60" : "text-muted-foreground/50"}>
                  {item.key}
                </span>
                {item.label}
                {active && (
                  <span className="absolute inset-x-2 -bottom-[9px] h-px bg-primary shadow-[0_0_8px_var(--signal)]" />
                )}
              </Link>
            );
          })}
        </nav>

        <div className="ml-auto flex items-center gap-4">
          <span className="label-mono hidden items-center gap-2 text-muted-foreground lg:flex">
            <span className="text-muted-foreground/50">event</span>
            <span className="text-foreground">hackstage<span className="text-primary">.ai</span></span>
          </span>
          <span className="hidden h-4 w-px bg-border lg:block" />
          <span className="label-mono flex items-center gap-2 text-muted-foreground">
            <span className="size-1.5 animate-pulse-dot rounded-full bg-primary shadow-[0_0_6px_var(--signal)]" />
            <span className="hidden sm:inline">pipeline</span>
            <span className="text-primary">online</span>
          </span>
        </div>
      </div>
    </header>
  );
}
