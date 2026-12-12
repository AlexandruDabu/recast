import Link from "next/link";
import Image from "next/image";
import { ArrowRight, Camera, Check, Lock, Play, Radar, Handshake, Clapperboard } from "lucide-react";
import { Brackets, Frame, SectionLabel } from "@/components/hack/frame";
import { GlitchText } from "@/components/hack/glitch-text";
import { TerminalLog, type LogLine } from "@/components/hack/terminal-log";
import { UploadDrop } from "@/components/home/upload-drop";
import { Showcase } from "@/components/home/showcase";
import { PROJECTS } from "@/lib/demo-data";
import { LANES, shortTime } from "@/lib/lanes";
import { cn } from "@/lib/utils";
import { CREATOR_STEP, STORY, TEAM_JOBS } from "@/lib/story";

const BOOT: LogLine[] = [
  { text: "recast campaign --brand AURUM --budget 8000EUR", tone: "cmd", delay: 500 },
  { text: "› research    205 posts searched · 34 creators fit the brief", delay: 450 },
  { text: "› vet         @selly · fit 68 · festive food deal found", delay: 400 },
  { text: "› negotiate   6 creators · 3 signed · €5,200 · CPM €8.50", delay: 450 },
  { text: "✓ deals       closed inside budget", tone: "ok", delay: 350 },
  { text: "› creator     films the video (their job, not ours)", delay: 500 },
  { text: "recast adapt ./selly-promo.mp4 --product AURUM", tone: "cmd", delay: 700 },
  { text: "› desk        6 products out · AURUM holiday set in · hands live", delay: 400 },
  { text: "› in hand     chips bag → AURUM truffle chips", delay: 350 },
  { text: "› voice       new script · his cloned voice · lips synced", delay: 350 },
  { text: "✓ output      ready · next: another city, country or product", tone: "ok", delay: 400 },
];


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
              Creators make the content. <span className="text-primary text-glow">We run everything else.</span>
            </p>
            <p className="mt-4 max-w-xl text-[15px] leading-relaxed text-muted-foreground">
              Recast is your influencer marketing team. It researches the market, finds and vets the right creators,
              negotiates every deal inside your budget, adapts the finished videos to new products, cities and
              countries, then generates the next wave of UGC itself. No reshoot, and nobody can tell it was edited.
            </p>

            <div className="mt-8 flex flex-wrap items-center gap-3">
              <Link
                href={STORY[0].href}
                className="group relative flex h-11 items-center gap-2 overflow-hidden rounded-md bg-primary px-5 font-mono text-[13px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110 box-glow"
              >
                <Play className="size-4" />
                walk through a launch
                <ArrowRight className="size-4 transition group-hover:translate-x-0.5" />
                <span className="absolute inset-y-0 -left-1/3 w-1/3 skew-x-12 bg-white/25 transition-all duration-700 group-hover:left-[120%]" />
              </Link>
              <a
                href="#story"
                className="flex h-11 items-center gap-2 rounded-md border border-border bg-panel/60 px-5 font-mono text-[13px] tracking-wider text-foreground uppercase backdrop-blur transition hover:border-primary/50 hover:text-primary"
              >
                how it works
              </a>
            </div>

            <div className="mt-10 flex flex-wrap items-center gap-x-1.5 gap-y-2 font-mono text-[11px]">
              {STORY.map((s, i) => (
                <span key={s.key} className="flex items-center gap-1.5">
                  {s.key === "recast" && (
                    <>
                      <span className="flex items-center gap-1 rounded-[3px] border border-dashed border-border px-2 py-0.5 text-muted-foreground/70">
                        <Camera className="size-3" /> creator films
                      </span>
                      <span className="text-primary/50">→</span>
                    </>
                  )}
                  <Link href={s.href} className="rounded-[3px] border border-border bg-panel/70 px-2 py-0.5 text-muted-foreground transition hover:border-primary/50 hover:text-primary">
                    <span className="text-primary/70">{s.n}</span> {s.verb.toLowerCase()}
                  </Link>
                  {i < STORY.length - 1 && <span className="text-primary/50">→</span>}
                </span>
              ))}
            </div>
          </div>

          <div className="relative">
            <TerminalLog lines={BOOT} title="zsh: recast@reverseAI: ~/projects" className="relative z-10" />
            <div className="absolute -right-3 -bottom-3 -z-0 h-full w-full rounded-md border border-primary/20 bg-stripes" />
          </div>
        </section>

        {/* STORY */}
        <section id="story" className="scroll-mt-16 pb-16">
          <SectionLabel>the story · one launch, end to end</SectionLabel>
          <p className="mt-3 max-w-3xl text-[14px] text-muted-foreground">
            Follow AURUM, a dessert brand launching in Romania, through all five steps. Every number below comes from a real
            run, and every card opens that exact run.
          </p>
          <div className="mt-6 grid gap-3 md:grid-cols-3 xl:grid-cols-[1fr_1fr_1fr_130px_1fr_1fr]">
            {STORY.slice(0, 3).map((s) => (
              <StoryCard key={s.key} step={s} />
            ))}
            <div className="flex flex-col items-center justify-center gap-2 rounded-md border border-dashed border-border p-4 text-center">
              <Camera className="size-5 text-muted-foreground" />
              <div className="font-mono text-[12px] font-semibold">{CREATOR_STEP.title}</div>
              <p className="text-[11.5px] leading-snug text-muted-foreground">{CREATOR_STEP.line}</p>
            </div>
            <StoryCard step={STORY[3]} />
            <StoryCard step={STORY[4]} />
          </div>
        </section>

        {/* TEAM */}
        <section className="pb-16">
          <Frame index="∑" label="your marketing team, mapped">
            <div className="grid gap-6 p-6 lg:grid-cols-[minmax(0,320px)_minmax(0,1fr)] lg:items-center">
              <div>
                <div className="font-mono text-5xl font-bold tracking-tighter text-primary text-glow">
                  {TEAM_JOBS.filter((j) => j.us).length}
                  <span className="text-2xl text-muted-foreground"> / {TEAM_JOBS.length}</span>
                </div>
                <p className="mt-2 text-[14px] text-muted-foreground">
                  jobs of an influencer marketing team, handled. The one left is the creator&apos;s hero video, and we keep it
                  that way; everything around it, including the next wave of UGC, we make.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {TEAM_JOBS.map((j) => (
                  <span
                    key={j.job}
                    className={cn(
                      "flex items-center gap-1.5 rounded-sm border px-2.5 py-1.5 font-mono text-[12px]",
                      j.us ? "border-primary/40 bg-primary/10 text-foreground" : "border-dashed border-border text-muted-foreground",
                    )}
                  >
                    {j.us ? <Check className="size-3.5 text-primary" /> : <Camera className="size-3.5" />}
                    {j.job}
                    {!j.us && <span className="text-[10px] text-muted-foreground/70">· the creator</span>}
                  </span>
                ))}
              </div>
            </div>
          </Frame>
        </section>

        {/* SHOWCASE */}
        <section className="pb-16">
          <SectionLabel>step 04 · recast, up close</SectionLabel>
          <div className="mt-5">
            <Showcase />
          </div>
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
              href="/scanner"
              icon={<Radar className="size-5" />}
              title="Creator Scanner"
              status="online"
              body="Research and vet. Search TikTok and Instagram from a brief, rank creators by real fit, then deep-scan one video by video."
              tags={["discover", "deep scan", "paid-promo detection"]}
            />
            <ModuleCard
              n="02"
              href="/negotiator"
              icon={<Handshake className="size-5" />}
              title="Negotiator"
              status="online"
              body="Campaigns with one budget and fee range. The agent prices each creator from their audience and negotiates in their language."
              tags={["campaigns", "budget-coded pricing", "human tone"]}
            />
            <ModuleCard
              n="03"
              href="/studio/selly-promo"
              icon={<Clapperboard className="size-5" />}
              title="Recast Studio"
              status="online"
              body="Promo Map → Director chat → Edit Plan → seamless re-render. Products, the product in hand, script and voice."
              tags={["static plate", "video edit", "voice clone", "lip sync"]}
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

function StoryCard({ step: s }: { step: (typeof STORY)[number] }) {
  return (
    <Link href={s.href} className="group">
      <Frame className="h-full transition group-hover:border-primary/40" brackets>
        <div className="flex h-full flex-col gap-3 p-5">
          <div className="flex items-baseline gap-2">
            <span className="font-mono text-[11px] text-primary/70">{s.n}</span>
            <span className="font-mono text-xl font-bold tracking-tight">{s.verb}</span>
            <span className="label-mono ml-auto text-[9px] text-muted-foreground">{s.module}</span>
          </div>
          <div className="text-[14px] font-medium text-foreground">{s.title}</div>
          <p className="text-[12.5px] leading-relaxed text-muted-foreground">{s.line}</p>
          <ul className="mt-auto space-y-1 border-t border-border pt-3 font-mono text-[11px]">
            {s.proof.map((p) => (
              <li key={p} className="flex gap-1.5 text-foreground/85">
                <span className="text-primary">✓</span>
                {p}
              </li>
            ))}
          </ul>
          <span className="label-mono flex items-center gap-1 text-[10px] text-primary/80 group-hover:text-primary">
            see it live <ArrowRight className="size-3 transition group-hover:translate-x-0.5" />
          </span>
        </div>
      </Frame>
    </Link>
  );
}
