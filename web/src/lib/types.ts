export type Lane = "speech" | "screen" | "product" | "logo" | "text" | "cta";
export type Difficulty = "easy" | "ok" | "risky";
export type Method = "static" | "planar" | "text" | "voice" | "lipsync" | "ai-video";

/** Normalized (0–1) box in frame coordinates. */
export type Box = { label: string; x: number; y: number; w: number; h: number };

/** One keyframe of a moving object's box (normalized, top-left origin). */
export type TrackKey = { t: number; x: number; y: number; w: number; h: number };

export type Moment = {
  id: string;
  lane: Lane;
  start: number;
  end: number;
  title: string;
  detail: string;
  methods: Method[];
  difficulty: Difficulty;
  confidence: number;
  boxes?: Box[];
  /** per-frame box for moving objects (e.g. a handheld product), sparse; gaps = not visible */
  track?: TrackKey[];
  /** linked moments that must stay consistent (e.g. spoken mention ↔ product) */
  links?: string[];
};

export type TranscriptLine = { start: number; end: number; text: string; translation?: string };

export type Pitch = {
  format: string;
  sponsor: string;
  product: string;
  claim: string;
  cta: string;
  audience: string;
  language: string;
  note?: string;
};

/** How a generated line fits its slot after TTS (and up to 2 Director rewrites). ratio = durationSec / slotSec */
export type LineFit = { ratio: number; durationSec: number; slotSec: number; rewrites: number; ok: boolean };

export type PlanItem = {
  id: string;
  momentId: string;
  change: string;
  original?: string;
  newLine?: string;
  fit?: LineFit;
  asset?: { kind: "attach" | "generate"; label: string; assetId?: string };
  methods: Method[];
  difficulty: Difficulty;
  enabled: boolean;
  /** ai-video items render only with this set (paid video model) */
  confirmCost?: boolean;
};

export type ChatMessage = {
  id: string;
  role: "director" | "user";
  text: string;
  at: string;
  log?: string[];
  simulated?: boolean;
};

export type Project = {
  id: string;
  title: string;
  creator: string;
  source: string;
  video: string;
  poster: string;
  duration: number;
  fps: number;
  width: number;
  height: number;
  status: "analyzed" | "analyzing" | "rendering";
  pitch: Pitch;
  moments: Moment[];
  transcript: TranscriptLine[];
  suggestions: string[];
};
