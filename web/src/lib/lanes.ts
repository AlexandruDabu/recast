import type { Difficulty, Lane, Method } from "./types";

/** Visual identity per lane. Classes are literal so Tailwind picks them up. */
export const LANES: Record<
  Lane,
  { label: string; track: string; short: string; text: string; bg: string; border: string; fill: string; hex: string }
> = {
  speech: {
    label: "speech",
    track: "speech",
    short: "SPK",
    text: "text-cyan",
    bg: "bg-cyan/15",
    border: "border-cyan/60",
    fill: "bg-cyan",
    hex: "var(--cyan)",
  },
  screen: {
    label: "screen",
    track: "screen",
    short: "SCR",
    text: "text-violet",
    bg: "bg-violet/15",
    border: "border-violet/60",
    fill: "bg-violet",
    hex: "var(--violet)",
  },
  product: {
    label: "product",
    track: "product",
    short: "PRD",
    text: "text-primary",
    bg: "bg-primary/15",
    border: "border-primary/60",
    fill: "bg-primary",
    hex: "var(--signal)",
  },
  logo: {
    label: "logo / label",
    track: "logo",
    short: "LGO",
    text: "text-amber",
    bg: "bg-amber/15",
    border: "border-amber/60",
    fill: "bg-amber",
    hex: "var(--amber)",
  },
  text: {
    label: "on-screen text",
    track: "on-screen",
    short: "TXT",
    text: "text-ember",
    bg: "bg-ember/15",
    border: "border-ember/60",
    fill: "bg-ember",
    hex: "var(--ember)",
  },
  cta: {
    label: "call to action",
    track: "cta",
    short: "CTA",
    text: "text-magenta",
    bg: "bg-magenta/15",
    border: "border-magenta/60",
    fill: "bg-magenta",
    hex: "var(--magenta)",
  },
};

export const LANE_ORDER: Lane[] = ["speech", "screen", "product", "logo", "text", "cta"];

export const METHODS: Record<Method, string> = {
  static: "static plate",
  planar: "planar track",
  text: "text re-render",
  voice: "voice clone",
  lipsync: "lip sync",
  "ai-video": "ai video edit",
};

export const DIFFICULTY: Record<Difficulty, { label: string; dot: string; text: string }> = {
  easy: { label: "easy", dot: "bg-primary", text: "text-primary" },
  ok: { label: "ok", dot: "bg-amber", text: "text-amber" },
  risky: { label: "risky", dot: "bg-destructive", text: "text-destructive" },
};

/** mm:ss:ff timecode */
export function timecode(t: number, fps = 25) {
  const safe = Math.max(0, t);
  const m = Math.floor(safe / 60);
  const s = Math.floor(safe % 60);
  const f = Math.floor((safe - Math.floor(safe)) * fps);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}:${String(f).padStart(2, "0")}`;
}

export function shortTime(t: number) {
  const m = Math.floor(t / 60);
  const s = Math.floor(t % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}
