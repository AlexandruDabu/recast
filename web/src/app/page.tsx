import Link from "next/link";
import Image from "next/image";
import { ArrowRight, Lock, Radar, ScanSearch, Handshake, Clapperboard } from "lucide-react";
import { Brackets, Frame, SectionLabel } from "@/components/hack/frame";
import { GlitchText } from "@/components/hack/glitch-text";
import { TerminalLog, type LogLine } from "@/components/hack/terminal-log";
import { UploadDrop } from "@/components/home/upload-drop";
import { Showcase } from "@/components/home/showcase";
import { PROJECTS } from "@/lib/demo-data";
import { LANES, shortTime } from "@/lib/lanes";
import { cn } from "@/lib/utils";

const BOOT: LogLine[] = [
  { text: "recast decompile ./selly-outro.mp4", tone: "cmd", delay: 500 },
  { text: "› ingest      1920x1080 @25fps · 43.56s · h264", delay: 350 },
  { text: "› transcribe  scribe-v2 · ro · 357 words", delay: 300 },
  { text: "› shots       1 shot · camera LOCKED", delay: 250 },
  { text: "› ocr         “Deluxe” ×5 · “CHEESECAKE” · “CRÈME BRÛLÉE”", delay: 250 },
  { text: "› vision      6 products on desk · static", delay: 300 },
  { text: "✓ promo map   5 moments · sponsor: Lidl Deluxe", tone: "ok", delay: 350 },
  { text: "recast --brief \"make it promote AURUM desserts\"", tone: "cmd", delay: 700 },
  { text: "› director    4 edits · lanes consistent ✓", delay: 400 },
  { text: "› plate       hero still → 1089 frames · grain matched", delay: 400 },
  { text: "› voice       sponsor read rewritten · 4.4s ±10%", delay: 300 },
  { text: "✓ output      v1 ready · nobody will notice", tone: "ok", delay: 400 },
];

const PIPELINE = ["ingest", "understand", "direct", "swap", "composite", "assemble", "qa"];

export default function Home() {
  return (
    <div className="relative">
      {/* backdrop */}
      <div className="pointer-events-none absolute inset-0 bg-grid [mask-image:radial-gradient(ellipse_at_top,black_20%,transparent_70%)]" />
      <div className="pointer-events-none absolute top-[-200px] left-1/2 h-[500px] w-[900px] -translate-x-1/2 rounded-full bg-primary/10 blur-[120px]" />

      <div className="relative mx-auto max-w-[1400px] px-4 md:px-6">
        {/* HERO */}
        <section className="grid items-center gap-10 pt-14 pb-12 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] lg:pt-20">
          <div>
            <div className="label-mono flex flex-wrap items-center gap-x-3 gap-y-1 text-muted-foreground">
              <span className="text-primary">hackstage.ai</span>
              <span className="text-muted-foreground/40">{"//"}</span>
              <span>team reverseAI</span>
              <span className="text-muted-foreground/40">{"//"}</span>
              <span>build 0x01</span>
            </div>

            <h1 className="mt-6 font-mono text-[clamp(56px,9vw,128px)] leading-[0.85] font-bold tracking-tighter">
              <GlitchText text="RECAST" className="text-foreground" />
              <span className="ml-2 inline-block h-[0.7em] w-[0.38em] animate-blink bg-primary align-baseline shadow-[0_0_24px_var(--signal)]" />
            </h1>

            <p className="mt-6 max-w-xl text-2xl font-medium tracking-tight text-foreground md:text-3xl">
              Shoot once. <span className="text-primary text-glow">Sell forever.</span>
            </p>
            <p className="mt-4 max-w-xl text-[15px] leading-relaxed text-muted-foreground">
              We reverse-engineer sponsored videos. Recast finds every product, logo and spoken
              brand mention, then re-renders the video for a new brand, product or market.
              Pixels, voice and lips included. It looks like it was never edited.
            </p>

            <div className="mt-8 flex flex-wrap items-center gap-3">
              <Link
                href="/studio/selly-outro"
                className="group relative flex h-11 items-center gap-2 overflow-hidden rounded-md bg-primary px-5 font-mono text-[13px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110 box-glow"
              >
                <Clapperboard className="size-4" />
                open studio
                <ArrowRight className="size-4 transition group-hover:translate-x-0.5" />
                <span className="absolute inset-y-0 -left-1/3 w-1/3 skew-x-12 bg-white/25 transition-all duration-700 group-hover:left-[120%]" />
              </Link>
              <Link
                href="/scanner"
                className="flex h-11 items-center gap-2 rounded-md border border-border bg-panel/60 px-5 font-mono text-[13px] tracking-wider text-foreground uppercase backdrop-blur transition hover:border-primary/50 hover:text-primary"
              >
                <ScanSearch className="size-4" />
                scan a creator
              </Link>
            </div>

            <div className="mt-10 flex flex-wrap items-center gap-x-1.5 gap-y-2 font-mono text-[11px]">
              {PIPELINE.map((s, i) => (
                <span key={s} className="flex items-center gap-1.5">
                  <span className="rounded-[3px] border border-border bg-panel/70 px-2 py-0.5 text-muted-foreground">
                    <span className="text-primary/70">{String(i + 1).padStart(2, "0")}</span> {s}
                  </span>
                  {i < PIPELINE.length - 1 && <span className="text-primary/50">→</span>}
                </span>
              ))}
            </div>
          </div>

          <div className="relative">
            <TerminalLog lines={BOOT} title="zsh: recast@reverseAI: ~/projects" className="relative z-10" />
            <div className="absolute -right-3 -bottom-3 -z-0 h-full w-full rounded-md border border-primary/20 bg-stripes" />
          </div>
        </section>

        {/* SHOWCASE */}
        <section className="pb-16">
          <Showcase />
        </section>

        {/* DROP ZONE */}
        <section className="pb-14">
          <UploadDrop />
        </section>

        {/* MODULES */}
        <section className="pb-14">
          <SectionLabel>modules</SectionLabel>
          <div className="mt-5 grid gap-4 md:grid-cols-3">
            <ModuleCard
              n="01"
              href="/studio/selly-outro"
              icon={<Clapperboard className="size-5" />}
              title="Recast Studio"
              status="online"
              body="Promo Map → Director chat → Edit Plan → seamless re-render. Product swaps, voice, lip sync, captions."
              tags={["static plate", "planar track", "voice clone", "lip sync"]}
            />
            <ModuleCard
              n="02"
              href="/scanner"
              icon={<Radar className="size-5" />}
              title="Creator Scanner"
              status="online"
              body="Paste an Instagram / TikTok / YouTube handle. Get a brand-fit score, audience read and safety flags."
              tags={["cobalt", "video understanding", "fit score"]}
            />
            <ModuleCard
              n="03"
              icon={<Handshake className="size-5" />}
              title="Negotiator"
              status="classified"
              body="AI agent that drafts outreach and negotiates rates and reuse rights. Unlocks after feature freeze."
              tags={["stretch goal"]}
              locked
            />
          </div>
        </section>

        {/* RECENT TARGETS */}
        <section className="pb-20">
          <SectionLabel>recent targets</SectionLabel>
          <div className="mt-5 grid gap-4 md:grid-cols-2">
            {PROJECTS.map((p) => {
              const lanes = Array.from(new Set(p.moments.map((m) => m.lane)));
              return (
                <Link
                  key={p.id}
                  href={`/studio/${p.id}`}
                  className="group relative overflow-hidden rounded-md border border-border bg-panel/80 transition hover:border-primary/40"
                >
                  <Brackets />
                  <div className="relative aspect-[16/8] overflow-hidden">
                    <Image
                      src={p.poster}
                      alt={p.title}
                      fill
                      sizes="(min-width: 768px) 50vw, 100vw"
                      className="object-cover opacity-80 transition duration-500 group-hover:scale-[1.02] group-hover:opacity-100"
                    />
                    <div className="absolute inset-0 bg-gradient-to-t from-panel via-panel/20 to-transparent" />
                    <div className="absolute inset-x-0 top-0 h-px bg-primary/0 shadow-[0_0_12px_var(--signal)] transition-all duration-700 group-hover:translate-y-[300px] group-hover:bg-primary/70" />
                    <span className="label-mono absolute top-3 left-3 flex items-center gap-1.5 rounded-sm bg-black/60 px-2 py-0.5 text-[10px] text-primary backdrop-blur">
                      <span className="size-1.5 rounded-full bg-primary" /> {p.status}
                    </span>
                    <span className="absolute top-3 right-3 rounded-sm bg-black/60 px-2 py-0.5 font-mono text-[10px] text-white/80 backdrop-blur">
                      {shortTime(p.duration)} · {p.width}×{p.height}
                    </span>
                  </div>
                  <div className="relative -mt-10 space-y-2 p-4">
                    <div className="font-mono text-[15px] font-semibold tracking-tight">{p.title}</div>
                    <div className="text-[12.5px] text-muted-foreground">
                      Sponsor: <span className="text-foreground/90">{p.pitch.sponsor}</span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5 pt-1">
                      {lanes.map((l) => (
                        <span key={l} className={cn("label-mono rounded-[3px] border px-1.5 text-[9.5px]", LANES[l].border, LANES[l].text)}>
                          {LANES[l].label}
                        </span>
                      ))}
                      <span className="ml-auto font-mono text-[11px] text-muted-foreground">
                        {p.moments.length} moments <ArrowRight className="inline size-3 transition group-hover:translate-x-0.5" />
                      </span>
                    </div>
                  </div>
                </Link>
              );
            })}
          </div>
        </section>
      </div>
    </div>
  );
}

function ModuleCard({
  n,
  href,
  icon,
  title,
  status,
  body,
  tags,
  locked,
}: {
  n: string;
  href?: string;
  icon: React.ReactNode;
  title: string;
  status: string;
  body: string;
  tags: string[];
  locked?: boolean;
}) {
  const inner = (
    <Frame className={cn("h-full transition", locked ? "opacity-60" : "group-hover:border-primary/40")} brackets={!locked}>
      <div className="flex h-full flex-col gap-4 p-5">
        <div className="flex items-center gap-3">
          <span
            className={cn(
              "flex size-10 items-center justify-center rounded-md border",
              locked ? "border-border text-muted-foreground" : "border-primary/40 bg-primary/10 text-primary",
            )}
          >
            {icon}
          </span>
          <div>
            <div className="font-mono text-[10px] text-muted-foreground">module {n}</div>
            <div className="font-mono text-[15px] font-semibold tracking-tight">{title}</div>
          </div>
          <span
            className={cn(
              "label-mono ml-auto flex items-center gap-1.5 text-[9.5px]",
              locked ? "text-muted-foreground" : "text-primary",
            )}
          >
            {locked ? <Lock className="size-3" /> : <span className="size-1.5 animate-pulse-dot rounded-full bg-primary" />}
            {status}
          </span>
        </div>
        <p className={cn("text-[13.5px] leading-relaxed text-muted-foreground", locked && "blur-[0.3px]")}>{body}</p>
        <div className="mt-auto flex flex-wrap gap-1.5">
          {tags.map((t) => (
            <span key={t} className="rounded-[3px] bg-muted px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
              {t}
            </span>
          ))}
        </div>
      </div>
    </Frame>
  );
  if (locked || !href) return <div className="cursor-not-allowed">{inner}</div>;
  return (
    <Link href={href} className="group">
      {inner}
    </Link>
  );
}
