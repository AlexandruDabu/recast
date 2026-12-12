"use client";

import { useState } from "react";
import { AtSign, Radar, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import { Frame, SectionLabel } from "@/components/hack/frame";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

type Report = {
  handle: string;
  platform: string;
  score: number;
  verdict: string;
  audience: { label: string; value: number }[];
  style: string[];
  flags: { ok: boolean; text: string }[];
  reasons: string[];
};

/** Clearly labeled sample until the scan endpoint is live. */
const SAMPLE: Report = {
  handle: "@creator",
  platform: "youtube · tiktok",
  score: 84,
  verdict: "Strong fit for snack & FMCG brands targeting RO Gen Z.",
  audience: [
    { label: "16–24", value: 0.46 },
    { label: "25–34", value: 0.34 },
    { label: "35+", value: 0.2 },
  ],
  style: ["comedy", "reactions", "high energy", "sponsor reads native to format"],
  flags: [
    { ok: true, text: "No alcohol / gambling sponsor history in sampled videos" },
    { ok: true, text: "Sponsor disclosure present in every sampled ad" },
    { ok: false, text: "Occasional strong language: check brand guidelines" },
  ],
  reasons: [
    "Products stay on screen for minutes: ideal for static plate recasts",
    "Spoken sponsor reads are short and isolated: easy to rewrite",
    "Audience overlaps the brief's 16–30 target",
  ],
};

export function ScannerView() {
  const [handles, setHandles] = useState("");
  const [brief, setBrief] = useState("");
  const [state, setState] = useState<"idle" | "scanning" | "done">("idle");
  const [step, setStep] = useState(0);
  const STEPS = ["resolving handles", "fetching last 10 videos via cobalt", "transcribing + watching", "scoring vs brief"];

  const run = () => {
    setState("scanning");
    setStep(0);
    STEPS.forEach((_, i) => setTimeout(() => setStep(i + 1), 600 * (i + 1)));
    setTimeout(() => setState("done"), 600 * (STEPS.length + 1));
  };

  return (
    <div className="mx-auto w-full max-w-[1400px] px-4 py-8 md:px-6">
      <div className="mb-6">
        <div className="label-mono text-primary">module 02</div>
        <h1 className="mt-1 font-mono text-3xl font-semibold tracking-tight">Creator Scanner</h1>
        <p className="mt-2 max-w-2xl text-[14px] text-muted-foreground">
          Will this creator reach your audience? Paste handles, describe the brand, get a fit score with reasons. Good fits go straight to the Studio.
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-[420px_minmax(0,1fr)]">
        <Frame index="01" label="target">
          <form
            className="space-y-4 p-4"
            onSubmit={(e) => {
              e.preventDefault();
              run();
            }}
          >
            <label className="block space-y-1.5">
              <span className="label-mono text-[10px] text-muted-foreground">handles / links</span>
              <div className="relative">
                <AtSign className="absolute top-3 left-3 size-3.5 text-primary" />
                <Textarea
                  value={handles}
                  onChange={(e) => setHandles(e.target.value)}
                  rows={3}
                  placeholder={"selly\nhttps://www.tiktok.com/@creator"}
                  className="resize-none pl-8 font-mono text-[12.5px]"
                />
              </div>
            </label>
            <label className="block space-y-1.5">
              <span className="label-mono text-[10px] text-muted-foreground">brand brief</span>
              <Textarea
                value={brief}
                onChange={(e) => setBrief(e.target.value)}
                rows={5}
                placeholder="Premium snack brand, launching a spicy chips line in Romania. Target 16–30, fun, not edgy."
                className="resize-none text-[13px]"
              />
            </label>
            <button
              type="submit"
              disabled={state === "scanning"}
              className="flex h-10 w-full items-center justify-center gap-2 rounded-md bg-primary font-mono text-[12px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110 disabled:opacity-50 box-glow"
            >
              <Radar className={cn("size-4", state === "scanning" && "animate-spin")} />
              {state === "scanning" ? "scanning" : "run scan"}
            </button>
            {state !== "idle" && (
              <div className="space-y-1 border-l border-primary/30 pl-3 font-mono text-[11px]">
                {STEPS.map((s, i) => (
                  <div key={s} className={i < step ? "text-primary/90" : "text-muted-foreground/50"}>
                    {i < step ? "✓" : "·"} {s}
                  </div>
                ))}
              </div>
            )}
          </form>
        </Frame>

        <Frame
          index="02"
          label="fit report"
          actions={
            <span className="label-mono rounded-[2px] border border-amber/40 px-1.5 text-[9px] text-amber/90" title="Sample data until the scan endpoint is live">
              sample output
            </span>
          }
        >
          {state !== "done" ? (
            <div className="flex min-h-[420px] flex-col items-center justify-center gap-3 p-8 text-center">
              <Radar className={cn("size-10 text-primary/40", state === "scanning" && "animate-pulse")} />
              <p className="max-w-sm text-[13px] text-muted-foreground">
                {state === "scanning" ? "Watching their last videos…" : "Results show up here: fit score, audience read, safety flags, reasons."}
              </p>
            </div>
          ) : (
            <ReportView r={SAMPLE} />
          )}
        </Frame>
      </div>
    </div>
  );
}

function ReportView({ r }: { r: Report }) {
  const C = 2 * Math.PI * 52;
  return (
    <div className="grid gap-6 p-5 md:grid-cols-[200px_minmax(0,1fr)]">
      <div className="flex flex-col items-center gap-3">
        <div className="relative size-40">
          <svg viewBox="0 0 120 120" className="size-full -rotate-90">
            <circle cx="60" cy="60" r="52" fill="none" stroke="var(--muted)" strokeWidth="6" />
            <circle
              cx="60"
              cy="60"
              r="52"
              fill="none"
              stroke="var(--signal)"
              strokeWidth="6"
              strokeLinecap="round"
              strokeDasharray={C}
              strokeDashoffset={C * (1 - r.score / 100)}
              style={{ filter: "drop-shadow(0 0 6px var(--signal))" }}
            />
          </svg>
          <div className="absolute inset-0 flex flex-col items-center justify-center">
            <span className="font-mono text-4xl font-bold text-primary text-glow">{r.score}</span>
            <span className="label-mono text-[9px] text-muted-foreground">fit score</span>
          </div>
        </div>
        <div className="text-center font-mono text-[12px]">
          {r.handle} <span className="text-muted-foreground">· {r.platform}</span>
        </div>
      </div>

      <div className="space-y-5">
        <p className="text-[15px] font-medium leading-snug">{r.verdict}</p>

        <div>
          <SectionLabel>audience (est.)</SectionLabel>
          <div className="mt-3 space-y-2">
            {r.audience.map((a) => (
              <div key={a.label} className="grid grid-cols-[52px_minmax(0,1fr)_40px] items-center gap-3 font-mono text-[11px]">
                <span className="text-muted-foreground">{a.label}</span>
                <span className="h-1.5 overflow-hidden rounded-full bg-muted">
                  <span className="block h-full bg-cyan" style={{ width: `${a.value * 100}%` }} />
                </span>
                <span className="text-right tabular-nums">{Math.round(a.value * 100)}%</span>
              </div>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {r.style.map((s) => (
            <span key={s} className="rounded-[3px] border border-border px-2 py-0.5 font-mono text-[10.5px] text-foreground/80">
              {s}
            </span>
          ))}
        </div>

        <div>
          <SectionLabel>brand safety</SectionLabel>
          <ul className="mt-3 space-y-1.5">
            {r.flags.map((f) => (
              <li key={f.text} className="flex items-start gap-2 text-[13px]">
                {f.ok ? <ShieldCheck className="mt-0.5 size-4 shrink-0 text-primary" /> : <ShieldAlert className="mt-0.5 size-4 shrink-0 text-amber" />}
                <span className={f.ok ? "text-foreground/85" : "text-amber/90"}>{f.text}</span>
              </li>
            ))}
          </ul>
        </div>

        <div>
          <SectionLabel>why</SectionLabel>
          <ul className="mt-3 space-y-1.5">
            {r.reasons.map((x) => (
              <li key={x} className="flex items-start gap-2 text-[13px] text-foreground/85">
                <Sparkles className="mt-0.5 size-3.5 shrink-0 text-violet" />
                {x}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
