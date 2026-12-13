import Link from "next/link";
import { ArrowRight, Camera } from "lucide-react";
import { Frame, SectionLabel } from "@/components/hack/frame";
import { GlitchText } from "@/components/hack/glitch-text";
import { AurumPlayer } from "@/components/home/aurum-player";
import { UploadDrop } from "@/components/home/upload-drop";
import { STORY } from "@/lib/story";

// hosted showcase is read-only: no uploads there
const SHOWCASE = process.env.RECAST_SHOWCASE === "1";

export default function Home() {
  return (
    <div className="relative">
      <div className="pointer-events-none absolute inset-0 bg-grid [mask-image:radial-gradient(ellipse_at_top,black_20%,transparent_70%)]" />
      <div className="pointer-events-none absolute top-[-200px] left-1/2 h-[500px] w-[900px] -translate-x-1/2 rounded-full bg-primary/10 blur-[120px]" />

      <div className="relative mx-auto max-w-[1400px] px-4 md:px-6">
        {/* HERO: the real AURUM renders, front and centre */}
        <section className="grid items-center gap-10 pt-12 pb-14 lg:grid-cols-[minmax(0,0.75fr)_minmax(0,1.25fr)] lg:pt-16">
          <div>
            <h1 className="font-mono text-[clamp(52px,8vw,112px)] leading-[0.85] font-bold tracking-tighter">
              <GlitchText text="RECAST" className="text-foreground" />
              <span className="ml-2 inline-block h-[0.7em] w-[0.38em] animate-blink bg-primary align-baseline shadow-[0_0_24px_var(--signal)]" />
            </h1>
            <p className="mt-6 max-w-md text-2xl font-medium tracking-tight md:text-3xl">
              Creators make the content. <span className="text-primary text-glow">We run everything else.</span>
            </p>
            <p className="mt-4 max-w-md text-[16px] leading-relaxed text-muted-foreground">
              We find the creators, close the deals, then remake their videos for any product or language. No reshoot.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link
                href={STORY[0].href}
                className="group flex h-11 items-center gap-2 rounded-md bg-primary px-5 font-mono text-[13px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110 box-glow"
              >
                see how it works <ArrowRight className="size-4 transition group-hover:translate-x-0.5" />
              </Link>
              <Link
                href="/studio/selly-aurum"
                className="flex h-11 items-center rounded-md border border-border bg-panel/60 px-5 font-mono text-[13px] tracking-wider uppercase transition hover:border-primary/50 hover:text-primary"
              >
                open the studio
              </Link>
            </div>
          </div>

          <AurumPlayer />
        </section>

        {/* HOW IT WORKS: five steps, one line each */}
        <section className="pb-16">
          <SectionLabel>how it works</SectionLabel>
          {/* the campaign: set once, steps 01-03 run inside it */}
          <div className="mt-5 grid gap-3 lg:grid-cols-[1fr_1fr_1fr_auto_1fr]">
            <Link
              href="/negotiator?c=cbe54c1b91f"
              className="rounded-md border border-primary/50 bg-primary/[0.07] px-4 py-3 transition hover:border-primary lg:col-span-3"
            >
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <span className="font-mono text-[12px] font-semibold tracking-[0.15em] text-primary">YOU SET ONE CAMPAIGN</span>
                <span className="font-mono text-[12.5px] text-foreground/85">€8,000 budget · 6 creators · 2 videos each · fee range · target CPM</span>
              </div>
              <div className="mt-1 text-[13.5px] text-muted-foreground">
                The agents research, vet and negotiate automatically, inside that budget.
              </div>
            </Link>
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_1fr_auto_1fr]">
            {STORY.slice(0, 3).map((s) => (
              <Step key={s.key} step={s} />
            ))}
            <div className="flex items-center justify-center gap-2 rounded-md border border-dashed border-border px-4 py-3 font-mono text-[12px] text-muted-foreground lg:flex-col lg:px-3">
              <Camera className="size-4" /> creator films
            </div>
            {STORY.slice(3).map((s) => (
              <Step key={s.key} step={s} />
            ))}
          </div>
        </section>

        {!SHOWCASE && (
          <section className="pb-16">
            <UploadDrop />
          </section>
        )}
      </div>
    </div>
  );
}

function Step({ step: s }: { step: (typeof STORY)[number] }) {
  return (
    <Link href={s.href} className="group">
      <Frame className="h-full transition group-hover:border-primary/50" brackets>
        <div className="flex h-full flex-col gap-2 p-4">
          <div className="flex items-baseline gap-2">
            <span className="font-mono text-[11px] text-primary/70">{s.n}</span>
            <span className="font-mono text-lg font-bold tracking-tight">{s.verb}</span>
            <ArrowRight className="ml-auto size-3.5 text-muted-foreground transition group-hover:translate-x-0.5 group-hover:text-primary" />
          </div>
          <p className="text-[13.5px] leading-snug text-muted-foreground">{s.title}</p>
        </div>
      </Frame>
    </Link>
  );
}
