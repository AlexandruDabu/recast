/** Step 05 · Create: generated short videos for an artist's song. Shapes mirror docs/CONTRACT.md §8. */
import type { Job } from "@/lib/api";

export type Format = "skit" | "chaos-hook" | "caught-dancing" | "pov-lyric" | "reaction" | "singing-ugc" | "mv-teaser" | "recast";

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

export const FORMATS: { key: Format; label: string; line: string; ready: boolean }[] = [
  { key: "skit", label: "funny skit", line: "a mini-story where the song is the punchline", ready: true },
  { key: "chaos-hook", label: "chaos hook → drop", line: "something goes wrong, freeze one frame before impact, the beat drops", ready: true },
  { key: "caught-dancing", label: "caught dancing", line: "someone gets caught vibing to the chorus", ready: true },
  { key: "pov-lyric", label: "POV · lyric aesthetic", line: "AI clips cut on the beat, the lyrics as captions", ready: true },
  { key: "reaction", label: "reaction", line: "a creator reacts on camera, then the drop hits", ready: true },
  { key: "singing-ugc", label: "singing UGC", line: "a creator in a car or bedroom mouths the hook (blocked by the model's filter on commercial songs)", ready: false },
  { key: "mv-teaser", label: "music-video teaser", line: "visuals driven by the song itself", ready: false },
  { key: "recast", label: "recast a real creator", line: "their own video gets the song and the poster", ready: false },
];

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
