"use client";

import { ResultView } from "@/components/studio/result-view";

/** Real engine output on the judge's own footage: drag to compare. */
export function Showcase() {
  return (
    <div className="grid items-center gap-8 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.6fr)]">
      <div>
        <div className="label-mono text-primary">{">"} real output · no mockup</div>
        <h2 className="mt-2 font-mono text-3xl font-semibold tracking-tight">
          Same shoot.
          <br />
          <span className="text-primary text-glow">New sponsor.</span>
        </h2>
        <p className="mt-4 max-w-md text-[14.5px] leading-relaxed text-muted-foreground">
          Every product on the desk recast from Lidl Deluxe to a new premium range, AURUM, for all 1,089 frames. One edited still, then
          occlusion masks, light follow and live grain so nothing flickers or looks pasted on.
        </p>
        <ul className="mt-5 space-y-1.5 font-mono text-[12px] text-muted-foreground">
          <li>
            <span className="text-primary">✓</span> camera lock detected · static plate method
          </li>
          <li>
            <span className="text-primary">✓</span> 6 products · 43.56s · 1920×1080 @25
          </li>
          <li>
            <span className="text-primary">✓</span> original audio untouched
          </li>
        </ul>
        <p className="mt-5 font-mono text-[11px] text-muted-foreground/70">drag the divider · press play</p>
      </div>
      <ResultView before="/demo/selly-outro.mp4" after="/demo/selly-outro-aurum.mp4" fps={25} version={1} initialPos={19} />
    </div>
  );
}
