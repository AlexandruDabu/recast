"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Frame } from "@/components/hack/frame";
import { ResultView } from "@/components/studio/result-view";
import { cn } from "@/lib/utils";

type Status = "ready" | "rejected" | "rendering";

type Item = {
  id: string;
  title: string;
  status: Status;
  what: string;
  look: string[];
  compare?: { before: string; after: string; pos: number };
  video?: string;
  script?: { at: string; ro: string; en: string }[];
  verdict?: string;
};

const ITEMS: Item[] = [
  {
    id: "bag-swap",
    title: "Bag in his hand → AURUM truffle chips",
    status: "ready",
    what: "10 s sponsor read (selly-promo). The purple Deluxe Blue Chips bag becomes a black-and-gold AURUM bag through every shake, turn and close-up, the loose chip in his other hand turns golden to match, and the desk products are recast too. His original voice.",
    look: ["the chip in his left hand, 0–1.1 s", "his fingers and bracelet on the bag", "the fast swing at ~2.3 s and the side turns", "the bag held to camera at 3.5–4.5 s", "desk boxes at bottom left"],
    compare: { before: "/demo/review/promo-source.mp4", after: "/demo/review/promo-bag.mp4", pos: 55 },
  },
  {
    id: "bag-sbs",
    title: "Same edit, side by side",
    status: "ready",
    what: "Original left, recast right, playing together. Easier to spot anything that pops.",
    look: ["anything that flickers on the right only"],
    video: "/demo/review/promo-bag-sbs.mp4",
  },
  {
    id: "promo-final",
    title: "The finished 10 s AURUM ad: new bag, new script, his voice, lip sync",
    status: "ready",
    what: "Everything together: AURUM bag and desk, the loose chip in his hand now golden like the ones on the bag, the whole 10 s re-voiced as a real ad in his cloned voice (room tone, EQ and loudness matched to his mic), lips re-synced with sync-2. Total cost of this clip ≈ $3.",
    look: ["does the voice sound like him?", "does it sound like a real promo?", "mouth at 1× and in fullscreen", "the chip in his left hand in the first second"],
    compare: { before: "/demo/review/promo-source.mp4", after: "/demo/review/promo-final.mp4", pos: 50 },
    script: [
      { at: "0.9 s", ro: "Dragi prieteni, gama AURUM Sărbători!", en: "Dear friends, the AURUM holiday range!" },
      { at: "3.2 s", ro: "Toată lumea ia dulce, eu-s pe sărat: chipsurile astea cu trufe negre și sare de mare!", en: "Everyone goes for sweet, I'm into salty: these black truffle and sea salt chips!" },
      { at: "7.7 s", ro: "Frate, astea nu-s chipsuri obișnuite!", en: "Bro, these aren't ordinary chips!" },
    ],
  },
  {
    id: "studio-bag",
    title: "Bag swap from the Studio (test: a new brand, CRUNCHO)",
    status: "rendering",
    what: "The same bag swap, but triggered from a sentence in the Studio Director instead of by hand. Lands here when the test render passes our check; then you can run your own.",
    look: [],
  },
];

const KEY = "recast.review.v1";
type Ratings = Record<string, { stars: number; note: string }>;
const EMPTY = { stars: 0, note: "" };

export function ReviewBoard() {
  const [r, setR] = useState<Ratings>({});

  useEffect(() => {
    Promise.resolve().then(() => {
      try {
        setR(JSON.parse(localStorage.getItem(KEY) || "{}"));
      } catch {}
    });
  }, []);

  const save = (id: string, patch: Partial<{ stars: number; note: string }>) =>
    setR((prev) => {
      const next = { ...prev, [id]: { ...EMPTY, ...prev[id], ...patch } };
      localStorage.setItem(KEY, JSON.stringify(next));
      return next;
    });

  const copy = async () => {
    const text = ITEMS.filter((i) => r[i.id]?.stars || r[i.id]?.note)
      .map((i) => `${i.title}: ${r[i.id]?.stars ? `${r[i.id].stars}/5` : "no stars"}${r[i.id]?.note ? ` · ${r[i.id].note}` : ""}`)
      .join("\n");
    if (!text) return toast.error("Rate something first");
    await navigator.clipboard.writeText(text);
    toast.success("Ratings copied", { description: "Paste them in the chat." });
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-[14px] text-muted-foreground">
          Every render waiting for your eyes. Press play, drag the divider, rate it, add a note. Ratings stay in this browser; copy them into the chat when
          you&apos;re done.
        </p>
        <button
          type="button"
          onClick={copy}
          className="label-mono rounded-sm bg-primary px-3 py-2 text-[10.5px] text-primary-foreground hover:brightness-110"
        >
          copy my ratings
        </button>
      </div>

      {ITEMS.map((it, k) => (
        <Frame key={it.id} index={String(k + 1).padStart(2, "0")} label={it.title} actions={<StatusChip s={it.status} />}>
          <div className="grid gap-5 p-4 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
            <div>
              {it.compare ? (
                <ResultView before={it.compare.before} after={it.compare.after} fps={25} version={1} initialPos={it.compare.pos} />
              ) : it.video ? (
                <video src={it.video} controls playsInline preload="metadata" className="w-full rounded-sm border border-border bg-black" />
              ) : (
                <div className="grid aspect-video place-items-center rounded-sm border border-dashed border-border font-mono text-[12px] text-muted-foreground">
                  rendering… lands here after QA
                </div>
              )}
            </div>
            <div className="space-y-4">
              <p className="text-[13.5px] leading-relaxed text-muted-foreground">{it.what}</p>
              {it.verdict && <p className="rounded-sm border border-amber-500/40 bg-amber-500/10 p-2.5 font-mono text-[11.5px] text-amber-200/90">{it.verdict}</p>}
              {it.script && (
                <ul className="space-y-2 font-mono text-[11.5px]">
                  {it.script.map((l) => (
                    <li key={l.at}>
                      <span className="text-primary">{l.at}</span> {l.ro}
                      <div className="pl-10 text-muted-foreground">{l.en}</div>
                    </li>
                  ))}
                </ul>
              )}
              {it.look.length > 0 && (
                <div>
                  <div className="label-mono text-[10px] text-muted-foreground">look at</div>
                  <ul className="mt-1.5 space-y-1 font-mono text-[11.5px] text-muted-foreground">
                    {it.look.map((l) => (
                      <li key={l}>
                        <span className="text-primary">›</span> {l}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {it.status !== "rendering" && (
                <div className="space-y-2 border-t border-border pt-3">
                  <div className="flex items-center gap-1">
                    {[1, 2, 3, 4, 5].map((n) => (
                      <button
                        key={n}
                        type="button"
                        onClick={() => save(it.id, { stars: r[it.id]?.stars === n ? 0 : n })}
                        className={cn(
                          "size-8 rounded-sm border font-mono text-[12px] transition",
                          (r[it.id]?.stars ?? 0) >= n ? "border-primary bg-primary/15 text-primary" : "border-border text-muted-foreground hover:border-primary/50",
                        )}
                      >
                        {n}
                      </button>
                    ))}
                    <span className="ml-2 font-mono text-[11px] text-muted-foreground">{r[it.id]?.stars ? `${r[it.id].stars}/5` : "rate"}</span>
                  </div>
                  <textarea
                    value={r[it.id]?.note ?? ""}
                    onChange={(e) => save(it.id, { note: e.target.value })}
                    placeholder="what looks off? (time + what)"
                    rows={2}
                    className="w-full resize-none rounded-sm border border-border bg-background/60 p-2 font-mono text-[12px] outline-none focus:border-primary/60"
                  />
                </div>
              )}
            </div>
          </div>
        </Frame>
      ))}
    </div>
  );
}

function StatusChip({ s }: { s: Status }) {
  const m = {
    ready: ["ready to rate", "border-primary/50 text-primary"],
    rejected: ["failed our QA", "border-amber-500/50 text-amber-300"],
    rendering: ["rendering", "border-border text-muted-foreground"],
  }[s];
  return <span className={cn("label-mono rounded-sm border px-2 py-0.5 text-[9.5px]", m[1])}>{m[0]}</span>;
}
