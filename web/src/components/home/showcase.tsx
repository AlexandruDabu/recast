"use client";

import { useState } from "react";
import { ResultView } from "@/components/studio/result-view";
import { cn } from "@/lib/utils";

const VARIANTS = {
  products: {
    tab: "new products",
    title: "Different products.",
    before: "/demo/showcase/products-before.mp4",
    after: "/demo/showcase/products-after.mp4",
    pos: 22,
    body: "Six boxed desserts become a breakfast spread: a two-tier strawberry cake, a crate of oranges, coffee beans, sourdough and croissants, fresh juice, berries and honey. The layout is planned around his hands: watch both of them wave and his arm pass behind the crate.",
    checks: ["6 boxed products out · 9 real props in", "his hands never pass through a prop", "6.3s · 158 frames · nothing flickers"],
  },
  rebrand: {
    tab: "rebrand",
    title: "New sponsor.",
    before: "/demo/showcase/rebrand-before.mp4",
    after: "/demo/showcase/rebrand-after.mp4",
    pos: 19,
    body: "Every product on the desk recast from Lidl Deluxe to a new premium range, AURUM, while he thanks the sponsor. One edited still, then occlusion masks, light follow and live grain so nothing flickers or looks pasted on.",
    checks: ["camera lock detected · static plate method", "6 products · 6.1s · 1920×1080 @25", "original audio untouched"],
  },
} as const;

type Key = keyof typeof VARIANTS;

/** Real engine output on the judge's own footage: drag to compare. */
export function Showcase() {
  const [k, setK] = useState<Key>("products");
  const v = VARIANTS[k];
  return (
    <div className="grid items-center gap-8 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.6fr)]">
      <div>
        <div className="label-mono text-primary">{">"} real output · no mockup</div>
        <div className="mt-3 flex gap-1">
          {(Object.keys(VARIANTS) as Key[]).map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => setK(key)}
              className={cn(
                "label-mono rounded-sm border px-2.5 py-1 text-[10px]",
                k === key ? "border-primary/60 bg-primary/10 text-primary" : "border-border text-muted-foreground hover:text-foreground",
              )}
            >
              {VARIANTS[key].tab}
            </button>
          ))}
        </div>
        <h2 className="mt-4 font-mono text-3xl font-semibold tracking-tight">
          Same shoot.
          <br />
          <span className="text-primary text-glow">{v.title}</span>
        </h2>
        <p className="mt-4 max-w-md text-[14.5px] leading-relaxed text-muted-foreground">{v.body}</p>
        <ul className="mt-5 space-y-1.5 font-mono text-[12px] text-muted-foreground">
          {v.checks.map((c) => (
            <li key={c}>
              <span className="text-primary">✓</span> {c}
            </li>
          ))}
        </ul>
        <p className="mt-5 font-mono text-[11px] text-muted-foreground/70">drag the divider · press play</p>
      </div>
      <ResultView key={k} before={v.before} after={v.after} fps={25} version={1} initialPos={v.pos} />
    </div>
  );
}
