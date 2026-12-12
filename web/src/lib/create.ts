/** Step 05 · Create: generated short videos for an artist's song. Shapes mirror docs/CONTRACT.md §8. */
import type { Job } from "@/lib/api";

export type Format =
  | "cut-drop"
  | "reveal"
  | "moment"
  | "talk-drop"
  | "skit" | "chaos-hook" | "caught-dancing" | "pov-lyric" | "reaction" | "singing-ugc" | "mv-teaser" | "recast";

export type Concept = {
  id: string;
  format: Format;
  title: string;
  hookLine: string;
  captions: { start: number; end: number; text: string }[];
  clip: { start: number; end: number };
  persona?: { look: string; setting: string; voice?: string };
  shots: { start: number; end: number; prompt: string; model?: string }[];
  why: string;
  estCost: number;
};

export type CreateRender = {
  id: string;
  conceptId: string;
  status: "queued" | "running" | "done" | "failed";
  jobId: string;
  video?: string;
  poster?: string;
  cost?: number;
  models?: string[];
  error?: string;
  createdAt?: string;
  length?: number;
};

export type Song = {
  id: string;
  title: string;
  artist: string;
  createdAt: string;
  audio: string;
  duration: number;
  status: "analyzing" | "ready" | "failed";
  jobId?: string;
  bpm?: number;
  beats?: number[];
  hook?: { start: number; end: number; why: string };
  lyrics?: { start: number; end: number; text: string }[];
  mood?: string[];
  genre?: string;
  language?: string;
  brief?: string;
  audience?: { scanIds?: string[]; discoverId?: string; summary?: string };
  concepts?: Concept[];
  renders?: CreateRender[];
};

export const FORMATS: { key: Format; label: string; line: string; ready: boolean; legacy?: boolean }[] = [
  { key: "cut-drop", label: "transition on the drop", line: "before → hard cut on the beat → after (getting ready, outfit switch, aux cord)", ready: true },
  { key: "moment", label: "caught moment", line: "one real moment, the drop lands on it (caught vibing)", ready: true },
  { key: "talk-drop", label: "creator recommends", line: "a creator talks to camera, turns it up, the song drops", ready: true },
  { key: "reveal", label: "reveal on the drop", line: "dark → light on the beat (tunnel exit, curtain, sunrise)", ready: true },
  { key: "pov-lyric", label: "POV · lyric aesthetic", line: "AI clips cut on the beat, the lyrics as captions", ready: true },
  { key: "reaction", label: "reaction", line: "a creator reacts on camera, then the drop hits", ready: true },
  { key: "skit", label: "funny skit (v1)", line: "replaced by the US formats above", ready: false, legacy: true },
  { key: "chaos-hook", label: "chaos hook (v1)", line: "replaced by the US formats above", ready: false, legacy: true },
  { key: "caught-dancing", label: "caught dancing (v1)", line: "replaced by caught moment", ready: false, legacy: true },
  { key: "singing-ugc", label: "singing UGC", line: "a creator mouths the hook (blocked by the model's filter on commercial songs)", ready: false },
  { key: "mv-teaser", label: "music-video teaser", line: "visuals driven by the song itself", ready: false },
  { key: "recast", label: "recast a real creator", line: "their own video gets the song and the poster", ready: false },
];

/** formats whose old proofs we don't show (the user rejected them) */
export const isLegacy = (f: Format) => FORMATS.find((x) => x.key === f)?.legacy === true;

export const formatLabel = (f: Format) => FORMATS.find((x) => x.key === f)?.label ?? f;

class CreateError extends Error {}

async function call<T>(path: string, init?: RequestInit & { timeoutMs?: number }): Promise<T> {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), init?.timeoutMs ?? 60_000);
  try {
    const res = await fetch(path, { ...init, signal: ctrl.signal, cache: "no-store" });
    const text = await res.text();
    const data = text ? JSON.parse(text) : null;
    if (!res.ok) throw new CreateError(data?.error ?? data?.detail ?? res.statusText);
    return data as T;
  } catch (e) {
    throw e instanceof CreateError ? e : new CreateError(e instanceof Error ? e.message : "network error");
  } finally {
    clearTimeout(t);
  }
}

const post = (body: unknown, timeoutMs = 120_000): RequestInit & { timeoutMs: number } => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
  timeoutMs,
});

export const createApi = {
  songs: () => call<Song[]>("/api/create/songs", { timeoutMs: 8000 }),
  song: (id: string) => call<Song>(`/api/create/songs/${id}`, { timeoutMs: 8000 }),
  addFile: (file: File, meta: { title: string; artist: string; brief?: string }) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("title", meta.title);
    fd.append("artist", meta.artist);
    if (meta.brief) fd.append("brief", meta.brief);
    return call<{ song: Song; job: Job }>("/api/create/songs", { method: "POST", body: fd, timeoutMs: 300_000 });
  },
  addUrl: (url: string, meta: { title: string; artist: string; brief?: string }) =>
    call<{ song: Song; job: Job }>("/api/create/songs", post({ url, ...meta }, 300_000)),
  concepts: (id: string, body: { n?: number; formats?: Format[]; brief?: string; scanIds?: string[]; discoverId?: string }) =>
    call<{ concepts: Concept[] }>(`/api/create/songs/${id}/concepts`, post(body, 240_000)),
  render: (id: string, conceptId: string) => call<{ render: CreateRender; job: Job }>(`/api/create/songs/${id}/render`, post({ conceptId })),
};

export const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
