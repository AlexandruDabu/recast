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
  /** shown as "rendering" until this file exists */
  probe?: string;
};

const ITEMS: Item[] = [
  {
    id: "chio-final",
    title: "Chio · the Studio swap you asked for: bag + new line + sync-3 lips",
    status: "rendering",
    probe: "/demo/review/chio-bag.mp4",
    what: "Your Studio request, run end to end: the AURUM/Deluxe bag becomes a Chio bag (Kling AI video edit), the line is rewritten for Chio, and the lips are re-synced with sync-3. Appears here when the last step (blending the new mouth into the face) finishes.",
    look: ["is the Chio bag stable in his hand?", "any frame where the old bag flashes back?", "lips and voice"],
    compare: { before: "/demo/review/promo-source.mp4", after: "/demo/review/chio-bag.mp4", pos: 50 },
  },
  {
    id: "chio-preview",
    title: "Chio · preview: the bag swap only (original voice, no lip sync yet)",
    status: "ready",
    what: "The bag part of the Chio swap, ready now. Same 10 s window, his original audio. The final version above adds the Chio voice line and new lips.",
    look: ["is the Chio bag stable in his hand?", "logo readable?", "hands and fingers intact?"],
    compare: { before: "/demo/review/promo-source.mp4", after: "/demo/review/chio-bag-preview.mp4", pos: 50 },
  },
  {
    id: "promo-final-ro",
    title: "R1 · new Romanian script (\u201cDe Sărbători, AURUM mi-a trimis…\u201d) + sync-3 lips",
    status: "rendering",
    probe: "/demo/review/promo-final-ro.mp4",
    what: "The R1 script you picked (his own way of talking, \u201cAltă viață.\u201d at the end), voice #3, sync-3 lips. Compare with v3b, which is in the Studio sample now; say the word and R1 replaces it.",
    look: ["R1 or v3b for the Romanian cut?", "voice and lips together"],
    compare: { before: "/demo/review/promo-final-v3b.mp4", after: "/demo/review/promo-final-ro.mp4", pos: 50 },
  },
  {
    id: "promo-final-v3a",
    title: "v3a · the AURUM ad with your pick: voice #3 + sync-3 lips",
    status: "rendering",
    probe: "/demo/review/promo-final-v3a.mp4",
    what: "The AURUM edit re-voiced with voice #3 (one of the two you picked), mixed into his room sound, lips re-synced with sync-3.",
    look: ["voice and lips together", "fullscreen at 1×"],
    compare: { before: "/demo/review/promo-source.mp4", after: "/demo/review/promo-final-v3a.mp4", pos: 50 },
  },
  {
    id: "promo-final-v3b",
    title: "v3b · the AURUM ad with your pick: voice #2 + sync-3 lips",
    status: "rendering",
    probe: "/demo/review/promo-final-v3b.mp4",
    what: "Same as v3a with voice #2, so you can pick the final one.",
    look: ["voice and lips together", "which of v3a / v3b goes in the demo?"],
    compare: { before: "/demo/review/promo-source.mp4", after: "/demo/review/promo-final-v3b.mp4", pos: 50 },
  },
  {
    id: "promo-final-v2",
    title: "v2 · the finished ad with the new natural voice + sync-3 lips (best model)",
    status: "rendering",
    probe: "/demo/review/promo-final-v2.mp4",
    what: "Same AURUM edit, re-voiced with the most natural take (newest ElevenLabs model, the whole script in one breath, his own way of talking, no pitch shifting), then lips re-synced with sync-3, the best lip-sync model.",
    look: ["does the voice sound like him now?", "lips at 1× and fullscreen", "compare with v1 below"],
    compare: { before: "/demo/review/promo-source.mp4", after: "/demo/review/promo-final-v2.mp4", pos: 50 },
  },
  {
    id: "promo-final-sync3",
    title: "v1 voice + sync-3 lips (to judge the lip model on its own)",
    status: "rendering",
    probe: "/demo/review/promo-final-sync3.mp4",
    what: "The first voice, but lips by sync-3 instead of sync-2. Compare the mouth with v1 below; the voice is the old one.",
    look: ["mouth only: sharper? better timed than v1?"],
    compare: { before: "/demo/review/promo-final.mp4", after: "/demo/review/promo-final-sync3.mp4", pos: 50 },
  },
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
    title: "v1 · the first full ad: first voice + sync-2 lips",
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
  const [live, setLive] = useState<Record<string, boolean>>({});

  // files that land while the page is open show up without a reload
  useEffect(() => {
    const check = () =>
      ITEMS.filter((i) => i.probe).forEach((i) =>
        fetch(i.probe!, { method: "HEAD", cache: "no-store" })
          .then((res) => setLive((l) => (l[i.id] === res.ok ? l : { ...l, [i.id]: res.ok })))
          .catch(() => {}),
      );
    check();
    const t = setInterval(check, 15000);
    return () => clearInterval(t);
  }, []);
  const statusOf = (it: Item): Status => (it.probe ? (live[it.id] ? "ready" : "rendering") : it.status);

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
    const named = [...ITEMS.map((i) => [i.id, i.title] as const), ...Object.keys(r).filter((k) => k.startsWith("voice:")).map((k) => [k, k] as const)];
    const text = named
      .filter(([id]) => r[id]?.stars || r[id]?.note)
      .map(([id, title]) => `${title}: ${r[id]?.stars ? `${r[id].stars}/5` : "no stars"}${r[id]?.note ? ` · ${r[id].note}` : ""}`)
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

      <VoiceBoard ratings={r} onRate={save} />

      {ITEMS.map((it, k) => (
        <Frame key={it.id} index={String(k + 1).padStart(2, "0")} label={it.title} actions={<StatusChip s={statusOf(it)} />}>
          <div className="grid gap-5 p-4 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
            <div>
              {statusOf(it) === "rendering" ? (
                <div className="grid aspect-video place-items-center rounded-sm border border-dashed border-border font-mono text-[12px] text-muted-foreground">
                  rendering… lands here after QA
                </div>
              ) : it.compare ? (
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
              {statusOf(it) !== "rendering" && (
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

type Voice = {
  id?: string;
  file?: string;
  label?: string;
  name?: string;
  model?: string;
  script?: unknown;
  en?: string;
  gloss?: unknown;
  metrics?: Record<string, unknown>;
  [k: string]: unknown;
};

function asLines(x: unknown): string[] {
  if (!x) return [];
  if (typeof x === "string") return [x];
  if (Array.isArray(x)) return x.flatMap((y) => (typeof y === "string" ? [y] : y && typeof y === "object" ? [Object.values(y as object).filter((v) => typeof v === "string").join(" · ")] : []));
  return [];
}

/** voice candidates the backend writes to /demo/review/voices.json: listen and rate before lip sync */
function VoiceBoard({ ratings, onRate }: { ratings: Ratings; onRate: (id: string, patch: Partial<{ stars: number; note: string }>) => void }) {
  const [voices, setVoices] = useState<Voice[] | null>(null);
  useEffect(() => {
    const load = () =>
      fetch("/demo/review/voices.json", { cache: "no-store" })
        .then((res) => (res.ok ? res.json() : null))
        .then((d) => {
          const list = Array.isArray(d) ? d : d && (d.top || d.takes || d.voices || d.candidates);
          if (Array.isArray(list)) setVoices(list as Voice[]);
        })
        .catch(() => {});
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, []);

  return (
    <Frame index="00" label="voice candidates · listen before lip sync" actions={<StatusChip s={voices ? "ready" : "rendering"} />}>
      {!voices ? (
        <p className="p-4 font-mono text-[12px] text-muted-foreground">
          generating: newest ElevenLabs model, whole script in one take, a script in his own slang, a second voice provider. Shows up here
          automatically.
        </p>
      ) : (
        <div className="grid gap-4 p-4 md:grid-cols-3">
          {voices.map((v, i) => {
            const id = `voice:${v.id ?? v.label ?? v.name ?? i + 1}`;
            const file = v.file ? (v.file.startsWith("/") ? v.file : `/demo/review/${v.file}`) : `/demo/review/voice-${i + 1}.mp3`;
            const known: [string, string][] = [["f0Hz", "pitch Hz"], ["gapSt", "pitch gap st"], ["f0StdSt", "melody st"], ["rateVsHis", "pace ×"], ["words", "words ok"]];
            const metrics: [string, unknown][] =
              v.metrics && typeof v.metrics === "object"
                ? Object.entries(v.metrics).slice(0, 6)
                : known.filter(([k]) => v[k] != null).map(([k, label]) => [label, v[k]]);
            const lines = Array.isArray(v.lines) ? (v.lines as { text?: string; gloss?: string }[]) : null;
            return (
              <div key={id} className="space-y-2.5 rounded-sm border border-border bg-background/50 p-3">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="font-mono text-[13px] font-semibold">
                    <span className="text-primary">#{i + 1}</span>{" "}
                    {String(v.label ?? v.name ?? (typeof v.script === "string" && v.voice ? `${v.script === "promo10h" ? "his own words" : "ad script"} · ${String(v.voice).replace("Recast · ", "")}` : v.id ?? "take"))}
                  </span>
                  {v.model ? <span className="font-mono text-[10px] text-muted-foreground">{String(v.model)}</span> : null}
                </div>
                <audio src={file} controls preload="none" className="w-full" />
                {lines
                  ? lines.map((l, j) => (
                      <p key={j} className="font-mono text-[11.5px]">
                        {l.text}
                        {l.gloss ? <span className="block text-[10.5px] text-muted-foreground">{l.gloss}</span> : null}
                      </p>
                    ))
                  : null}
                {!lines && asLines(v.script).map((l) => (
                  <p key={l} className="font-mono text-[11.5px]">
                    {l}
                  </p>
                ))}
                {!lines && asLines(v.en ?? v.gloss).map((l) => (
                  <p key={l} className="font-mono text-[11px] text-muted-foreground">
                    {l}
                  </p>
                ))}
                {metrics.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {metrics.map(([k, val]) => (
                      <span key={k} className="rounded-sm border border-border px-1.5 py-0.5 font-mono text-[9.5px] text-muted-foreground">
                        {k} {typeof val === "number" ? Math.round(val * 100) / 100 : String(val)}
                      </span>
                    ))}
                  </div>
                )}
                <div className="flex items-center gap-1 pt-1">
                  {[1, 2, 3, 4, 5].map((n) => (
                    <button
                      key={n}
                      type="button"
                      onClick={() => onRate(id, { stars: ratings[id]?.stars === n ? 0 : n })}
                      className={cn(
                        "size-7 rounded-sm border font-mono text-[11px] transition",
                        (ratings[id]?.stars ?? 0) >= n ? "border-primary bg-primary/15 text-primary" : "border-border text-muted-foreground hover:border-primary/50",
                      )}
                    >
                      {n}
                    </button>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Frame>
  );
}
