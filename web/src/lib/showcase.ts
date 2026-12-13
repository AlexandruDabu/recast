import { useEffect, useState } from "react";
import type { Render } from "./api";

/** True on the hosted, read-only showcase (Vercel): no backend, so nothing renders there. Inlined at build by next.config. */
export const SHOWCASE = process.env.NEXT_PUBLIC_RECAST_SHOWCASE === "1";

let probe: Promise<boolean> | null = null;

/** Is the real pipeline reachable? Locally always; on the showcase only while the laptop bridge is up. Asked once per page load. */
export function laptopOnline(): Promise<boolean> {
  if (!SHOWCASE) return Promise.resolve(true);
  probe ??= fetch("/api/health", { cache: "no-store" })
    .then((r) => r.json())
    .then((d) => d?.via === "laptop")
    .catch(() => false);
  return probe;
}

/** null while checking. */
export function useLaptop(): boolean | null {
  const [on, setOn] = useState<boolean | null>(SHOWCASE ? null : true);
  useEffect(() => {
    let alive = true;
    laptopOnline().then((v) => alive && setOn(v));
    return () => {
      alive = false;
    };
  }, []);
  return on;
}

// what people ask for → a word in the version's title
const MATCH: [RegExp, RegExp][] = [
  [/pocky|stick|table|desk|dessert|everything/i, /pocky/i],
  [/chio/i, /chio/i],
  [/english|\bus\b|usa|america|translat|\ben\b/i, /english/i],
  [/romanian|line|script|voice|say|speak|rewrite|aurum|holiday|\bad\b/i, /new line/i],
  [/truffle|chip|bag|swap|product|replace|brand/i, /new chips$/i],
];

/** Showcase Director: no render here, so answer with the closest version that was already rendered. */
export function replayDirector(text: string, renders: Render[]): { text: string; render: Render | null } {
  for (const [ask, title] of MATCH) {
    if (!ask.test(text)) continue;
    const r = renders.find((x) => title.test(x.title ?? ""));
    if (r) {
      return {
        text: `This online demo can't render, so here is the closest finished version: v${r.version} · ${r.title}. Opened next to the original.`,
        render: r,
      };
    }
  }
  const tries = renders.length ? ' Try "make it Pocky", "now in English" or "one for Chio".' : "";
  return { text: `This online demo replays finished versions; new renders run in the full studio.${tries}`, render: null };
}
