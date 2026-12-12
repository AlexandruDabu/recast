import Link from "next/link";
import { ArrowRight, ArrowUpRight } from "lucide-react";
import { Frame, SectionLabel } from "@/components/hack/frame";
import { Showcase } from "@/components/home/showcase";

export const metadata = { title: "Pitch // RECAST" };

const STATS = [
  {
    value: "$33B",
    label: "influencer marketing, 2025",
    detail: "≈ $39B forecast for 2026",
    sources: [
      { name: "Statista", href: "https://www.statista.com/statistics/1092819/global-influencer-market-size/" },
      { name: "Mordor Intelligence", href: "https://www.mordorintelligence.com/industry-reports/influencer-advertising-market" },
    ],
  },
  {
    value: "~$42B",
    label: "product placement, 2026",
    detail: "brand integration in content, +13.7% y/y",
    sources: [
      {
        name: "PQ Media via MediaPost",
        href: "https://www.mediapost.com/publications/article/418605/product-placement-growth-hits-recent-high-microdr.html",
      },
    ],
  },
  {
    value: "$480B",
    label: "creator economy by 2027",
    detail: "Goldman Sachs forecast (2023)",
    sources: [
      {
        name: "Goldman Sachs",
        href: "https://www.goldmansachs.com/insights/articles/the-creator-economy-could-approach-half-a-trillion-dollars-by-2027",
      },
    ],
  },
];

const STEPS = [
  {
    k: "01",
    title: "Detect",
    line: "Promo Map",
    body: "Transcript, OCR, vision and per-frame tracking find every sponsored moment: products on the desk, the bag in his hand, the sponsor read, the CTA.",
    tech: "Scribe v2 · Apple Vision OCR · Claude · SAM 3",
  },
  {
    k: "02",
    title: "Direct",
    line: "Edit Plan",
    body: "Say what you want in plain words. The Director turns it into a plan: which shots, which lines and which products change, and how to do each one.",
    tech: "Claude Opus · syllable-fitted rewrites",
  },
  {
    k: "03",
    title: "Recast",
    line: "Only what changes",
    body: "Static plates for locked-off shots, AI video edits for moving ones, cloned voice and lip sync for the read. Everything else stays original pixels.",
    tech: "Plate compositor · ElevenLabs · lip sync · QA",
  },
];

const WHO = [
  {
    who: "Creators",
    what: "Re-sponsor the back catalogue. A video that already has views can earn again when the original deal ends.",
  },
  {
    who: "Brands",
    what: "One creator shoot becomes many: new product, new market, new language, without booking the studio again.",
  },
  {
    who: "Agencies",
    what: "Refresh tired creative in minutes instead of weeks, and keep the creator's real performance.",
  },
];

const TRUST = [
  "the creator approves every recast before it ships",
  "voice cloning only with the creator's consent",
  "every change is logged in the edit plan and render manifest",
  "original stays untouched; recasts are new versions",
];

export default function PitchPage() {
  return (
    <div className="relative">
      <div className="pointer-events-none absolute inset-0 bg-grid [mask-image:radial-gradient(ellipse_at_top,black_20%,transparent_70%)]" />
      <div className="pointer-events-none absolute top-[-200px] left-1/2 h-[500px] w-[900px] -translate-x-1/2 rounded-full bg-primary/10 blur-[120px]" />

      <div className="relative mx-auto max-w-[1400px] space-y-20 px-4 pt-16 pb-24 md:px-6">
        {/* HERO */}
        <section className="max-w-3xl">
          <div className="label-mono text-primary">{">"} reverseAI · hackstage AI</div>
          <h1 className="mt-3 font-mono text-5xl font-semibold tracking-tight md:text-6xl">
            One shoot.
            <br />
            <span className="text-primary text-glow">Every sponsor.</span>
          </h1>
          <p className="mt-6 max-w-2xl text-[17px] leading-relaxed text-muted-foreground">
            A sponsored video is locked to one brand forever. When the deal ends the content dies, and the next brand pays for a new shoot.
            Recast finds what a video promotes and re-renders only those parts, so the same footage can carry a new sponsor and still look
            like it was never edited.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link
              href="/studio/selly-promo"
              className="label-mono inline-flex items-center gap-2 rounded-sm bg-primary px-4 py-2.5 text-primary-foreground hover:bg-primary/90"
            >
              open the studio <ArrowRight className="size-3.5" />
            </Link>
            <Link
              href="/scanner"
              className="label-mono inline-flex items-center gap-2 rounded-sm border border-border px-4 py-2.5 text-foreground hover:bg-muted"
            >
              creator scanner
            </Link>
          </div>
        </section>

        {/* MARKET */}
        <section className="space-y-6">
          <SectionLabel>the money already moving through creator content</SectionLabel>
          <div className="grid gap-4 md:grid-cols-3">
            {STATS.map((s) => (
              <Frame key={s.label} bodyClassName="p-6">
                <div className="font-mono text-5xl font-semibold tracking-tight text-primary text-glow">{s.value}</div>
                <div className="mt-2 font-mono text-[13px] text-foreground">{s.label}</div>
                <div className="mt-1 text-[13px] text-muted-foreground">{s.detail}</div>
                <div className="mt-5 flex flex-wrap gap-x-3 gap-y-1 font-mono text-[10.5px] text-muted-foreground/70">
                  {s.sources.map((src) => (
                    <a
                      key={src.name}
                      href={src.href}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-0.5 hover:text-primary"
                    >
                      {src.name} <ArrowUpRight className="size-3" />
                    </a>
                  ))}
                </div>
              </Frame>
            ))}
          </div>
          <p className="max-w-3xl text-[14px] leading-relaxed text-muted-foreground">
            Every one of those deals produces footage that is tied to a single brand. Recast turns it into an asset that can be sold again.
          </p>
        </section>

        {/* PROOF */}
        <section className="space-y-6">
          <SectionLabel>proof, on the judge&apos;s own video</SectionLabel>
          <Showcase />
        </section>

        {/* HOW */}
        <section className="space-y-6">
          <SectionLabel>how it works</SectionLabel>
          <div className="grid gap-4 md:grid-cols-3">
            {STEPS.map((s) => (
              <Frame key={s.k} index={s.k} label={s.line} bodyClassName="p-6">
                <h3 className="font-mono text-2xl font-semibold">{s.title}</h3>
                <p className="mt-3 text-[14px] leading-relaxed text-muted-foreground">{s.body}</p>
                <div className="mt-5 border-t border-border pt-3 font-mono text-[11px] text-primary/80">{s.tech}</div>
              </Frame>
            ))}
          </div>
        </section>

        {/* WHO + TRUST */}
        <section className="grid gap-10 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <div className="space-y-6">
            <SectionLabel>who pays</SectionLabel>
            <div className="space-y-3">
              {WHO.map((w) => (
                <div key={w.who} className="flex gap-5 rounded-md border border-border bg-panel/60 p-5">
                  <div className="w-24 shrink-0 font-mono text-[13px] text-primary">{w.who}</div>
                  <p className="text-[14px] leading-relaxed text-muted-foreground">{w.what}</p>
                </div>
              ))}
            </div>
          </div>
          <div className="space-y-6">
            <SectionLabel>built for consent</SectionLabel>
            <Frame bodyClassName="p-5">
              <ul className="space-y-2.5 font-mono text-[12.5px] text-muted-foreground">
                {TRUST.map((t) => (
                  <li key={t} className="flex gap-2">
                    <span className="text-primary">✓</span>
                    {t}
                  </li>
                ))}
              </ul>
            </Frame>
          </div>
        </section>
      </div>
    </div>
  );
}
