"use client";

import { useRef, useState } from "react";
import { Volume2, VolumeX } from "lucide-react";
import { cn } from "@/lib/utils";

/** The AURUM sample, real renders: one shoot, switch the cut. Keeps the playhead when you switch. */
const CUTS = [
  { key: "original", tab: "Original", src: "/demo/review/promo-source.mp4", line: "The real ad: Lidl chips, in Romanian." },
  {
    key: "pocky",
    tab: "Pocky",
    src: "/demo/review/pocky.mp4",
    poster: "/demo/review/pocky-poster.jpg",
    line: "One prompt: Pocky in his hand, Pocky on the table, his line in English. No reshoot.",
  },
  { key: "aurum", tab: "AURUM", src: "/demo/review/promo-final-v3b.mp4", line: "AURUM doesn't exist: it's an invented brand, and Recast designed its chips too. New line, in his own voice." },
  { key: "en", tab: "AURUM · English", src: "/demo/review/promo-final-en.mp4", line: "Same shoot, now in English. His voice, his lips." },
  { key: "chio", tab: "Chio", src: "/demo/review/chio-bag.mp4", line: "Another brand. Still no reshoot." },
] as { key: string; tab: string; src: string; poster?: string; line: string }[];

type Key = string;

export function AurumPlayer({ initial = "pocky", className }: { initial?: Key; className?: string }) {
  const ref = useRef<HTMLVideoElement>(null);
  const resume = useRef<{ t: number; playing: boolean } | null>(null);
  const [k, setK] = useState<Key>(initial);
  const [muted, setMuted] = useState(true);
  const cut = CUTS.find((c) => c.key === k) ?? CUTS[0];

  const pick = (next: Key) => {
    const v = ref.current;
    if (v) resume.current = { t: v.currentTime, playing: !v.paused };
    setK(next);
  };

  const toggleSound = () => {
    const v = ref.current;
    if (!v) return;
    v.muted = !v.muted;
    setMuted(v.muted);
    if (!v.muted && v.paused) v.play().catch(() => undefined);
  };

  return (
    <div className={className}>
      <div className="relative overflow-hidden rounded-md border border-border bg-black shadow-[0_0_60px_-20px_var(--signal)]">
        <video
          // muted autoplay set on the element: React doesn't server-render `muted`, which blocks autoplay
          ref={(el) => {
            ref.current = el;
            if (!el) return;
            el.muted = muted;
            el.play().catch(() => undefined);
          }}
          key={cut.src}
          src={cut.src}
          poster={cut.poster ?? "/demo/review/aurum-poster.jpg"}
          className="aspect-video w-full object-cover"
          loop
          playsInline
          preload="auto"
          onLoadedMetadata={(e) => {
            const r = resume.current;
            if (!r) return;
            e.currentTarget.currentTime = r.t;
            if (r.playing) e.currentTarget.play().catch(() => undefined);
            resume.current = null;
          }}
        />
        <span
          className={cn(
            "label-mono absolute top-3 left-3 rounded-sm px-2 py-0.5 text-[10px] backdrop-blur",
            k === "original" ? "bg-black/60 text-white/80" : "bg-primary text-primary-foreground",
          )}
        >
          {k === "original" ? "original" : "recast"}
        </span>
        <button
          type="button"
          onClick={toggleSound}
          className="absolute right-3 bottom-3 flex items-center gap-1.5 rounded-sm bg-black/65 px-2.5 py-1.5 font-mono text-[11px] text-white/90 backdrop-blur transition hover:bg-black/80"
        >
          {muted ? <VolumeX className="size-3.5" /> : <Volume2 className="size-3.5 text-primary" />}
          {muted ? "sound on" : "sound off"}
        </button>
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {CUTS.map((c) => (
          <button
            key={c.key}
            type="button"
            onClick={() => pick(c.key)}
            className={cn(
              "rounded-sm border px-3 py-1.5 font-mono text-[12px] transition",
              k === c.key
                ? "border-primary/70 bg-primary/15 text-primary"
                : "border-border text-muted-foreground hover:border-primary/40 hover:text-foreground",
            )}
          >
            {c.tab}
          </button>
        ))}
      </div>
      <p className="mt-2 text-[14px] text-muted-foreground">{cut.line}</p>
      <p className="mt-1.5 font-mono text-[11.5px] text-muted-foreground/70">
        No product photos were uploaded for any cut: every new product was generated from a text description. With the brand&apos;s real
        product shots attached, it gets even closer.
      </p>
    </div>
  );
}
