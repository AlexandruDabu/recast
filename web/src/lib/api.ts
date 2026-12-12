import type { ChatMessage, PlanItem, Project } from "./types";
import type { Campaign, CampaignInput, Deal, DealLimits, Demographics, DiscoverQuery, DiscoverResult, Platform, ScanReport } from "./growth";

/**
 * Client for the FastAPI backend (docs/CONTRACT.md). Calls go through the
 * Next.js rewrite (/api → :8000). Every call throws ApiError on failure so
 * callers can fall back to local fixtures / simulation.
 */

export class ApiError extends Error {
  constructor(
    message: string,
    public status = 0,
  ) {
    super(message);
  }
}

export type Job = {
  id: string;
  kind: "analyze" | "render" | "asset" | "preview" | "scan" | "discover";
  projectId: string;
  status: "queued" | "running" | "done" | "error";
  progress: number;
  stage: string;
  log: string[];
  result?: Record<string, unknown>;
  error?: string;
};

export type Asset = {
  id: string;
  projectId: string;
  kind: "image" | "video" | "audio" | "logo";
  source: "upload" | "generated";
  url: string;
  label: string;
  forMomentId?: string;
};

export type Render = {
  id: string;
  projectId: string;
  version: number;
  status: Job["status"];
  output?: string;
  plan: PlanItem[];
  createdAt: string;
  title?: string; // optional display name (sample projects); else the first enabled edit
  jobId?: string; // while it renders
  sample?: boolean; // part of a prepared sample (not made live)
  qa?: { flicker?: number; seam?: number; avSync?: number; notes?: string[] };
};

async function req<T>(path: string, init?: RequestInit & { timeoutMs?: number }): Promise<T> {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), init?.timeoutMs ?? 60_000);
  try {
    const res = await fetch(path, { ...init, signal: ctrl.signal });
    const text = await res.text();
    const data = text ? JSON.parse(text) : null;
    if (!res.ok) throw new ApiError(data?.error ?? data?.detail ?? res.statusText, res.status);
    return data as T;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new ApiError(e instanceof Error ? e.message : "network error");
  } finally {
    clearTimeout(t);
  }
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const MAX_CLIP_SECONDS = 10;

export const api = {
  health: () => req<{ ok: boolean; services: Record<string, boolean> }>("/api/health", { timeoutMs: 2500 }),
  projects: () => req<Project[]>("/api/projects", { timeoutMs: 4000 }),
  project: (id: string) => req<Project>(`/api/projects/${id}`, { timeoutMs: 4000 }),

  /** clips are capped at MAX_CLIP_SECONDS: the backend keeps [start, start + 10] */
  createFromFile: (file: File, start = 0) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("start", String(start));
    return req<{ project: Project; job: Job }>("/api/projects", { method: "POST", body: fd, timeoutMs: 300_000 });
  },
  createFromUrl: (url: string, start = 0) =>
    req<{ project: Project; job: Job }>("/api/projects", { ...json({ url, start }), timeoutMs: 300_000 }),

  job: (jobId: string) => req<Job>(`/api/jobs/${jobId}`, { timeoutMs: 4000 }),

  director: (id: string, message: string, history: ChatMessage[], assetIds: string[] = []) =>
    req<{ reply: ChatMessage; plan: PlanItem[] }>(`/api/projects/${id}/director`, {
      ...json({ message, history, assetIds }),
      timeoutMs: 180_000,
    }),

  uploadAsset: (id: string, file: File, forMomentId?: string) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("label", file.name);
    if (forMomentId) fd.append("forMomentId", forMomentId);
    return req<Asset>(`/api/projects/${id}/assets`, { method: "POST", body: fd, timeoutMs: 120_000 });
  },
  assets: (id: string) => req<Asset[]>(`/api/projects/${id}/assets`),
  generateAsset: (id: string, planItemId: string, plan?: PlanItem[], prompt?: string) =>
    req<Job>(`/api/projects/${id}/assets/generate`, json({ planItemId, prompt, plan })),

  preview: (id: string, plan: PlanItem[]) => req<Job>(`/api/projects/${id}/preview`, json({ plan })),
  render: (id: string, plan: PlanItem[]) => req<Job>(`/api/projects/${id}/render`, json({ plan })),
  renders: (id: string) => req<Render[]>(`/api/projects/${id}/renders`),
  chat: (id: string) => req<ChatMessage[]>(`/api/projects/${id}/chat`),
  savedPlan: (id: string) => req<PlanItem[]>(`/api/projects/${id}/plan`),

  // growth: creator scanner + negotiator (CONTRACT §5)
  scan: (urls: string[], brief: string, maxVideos = 6) =>
    req<{ scanId: string; job: Job }>("/api/scan", { ...json({ urls, brief, maxVideos }), timeoutMs: 30_000 }),
  scans: () => req<ScanReport[]>("/api/scan", { timeoutMs: 4000 }),
  scanReport: (id: string) => req<ScanReport>(`/api/scan/${id}`, { timeoutMs: 8000 }),
  scanRecast: (id: string, videoId: string) =>
    req<{ project: Project; job: Job }>(`/api/scan/${id}/recast`, { ...json({ videoId }), timeoutMs: 300_000 }),
  discover: (query: DiscoverQuery) =>
    req<{ discoverId: string; job: Job }>("/api/discover", { ...json(query), timeoutMs: 30_000 }),
  discovers: () => req<DiscoverResult[]>("/api/discover", { timeoutMs: 4000 }),
  discoverResult: (id: string) => req<DiscoverResult>(`/api/discover/${id}`, { timeoutMs: 8000 }),
  deals: () => req<Deal[]>("/api/deals", { timeoutMs: 4000 }),
  deal: (id: string) => req<Deal>(`/api/deals/${id}`, { timeoutMs: 8000 }),
  createDeal: (body: { scanId?: string | null; creator: string; brand: string; brief: string; limits: DealLimits }) =>
    req<Deal>("/api/deals", { ...json(body), timeoutMs: 180_000 }),
  dealReply: (id: string, text: string) => req<Deal>(`/api/deals/${id}/reply`, { ...json({ text }), timeoutMs: 180_000 }),
  campaigns: () => req<Campaign[]>("/api/campaigns", { timeoutMs: 5000 }),
  campaign: (id: string) => req<{ campaign: Campaign; deals: Deal[] }>(`/api/campaigns/${id}`, { timeoutMs: 8000 }),
  createCampaign: (body: CampaignInput) => req<Campaign>("/api/campaigns", { ...json(body), timeoutMs: 30_000 }),
  patchCampaign: (id: string, body: Partial<CampaignInput>) =>
    req<Campaign>(`/api/campaigns/${id}`, { ...json(body), method: "PATCH", timeoutMs: 30_000 }),
  addCampaignDeal: (
    id: string,
    body: { creator: string; handle?: string; platform?: Platform; discoverId?: string; scanId?: string; followers?: number | null; avgViews?: number | null; note?: string },
  ) => req<Deal>(`/api/campaigns/${id}/deals`, { ...json(body), timeoutMs: 180_000 }),
  dealDemographics: (id: string, body: Demographics) =>
    req<Deal>(`/api/deals/${id}/demographics`, { ...json(body), timeoutMs: 180_000 }),
  dealSimulate: (id: string, persona?: string) =>
    req<Deal>(`/api/deals/${id}/simulate`, { ...json({ persona }), timeoutMs: 240_000 }),
};

/** Poll a job until done/error. Calls onUpdate on every tick. */
export async function pollJob(jobId: string, onUpdate: (j: Job) => void, intervalMs = 1000): Promise<Job> {
  // a busy laptop (or the bridge) can miss a beat mid-render: keep asking instead of calling the job failed
  let misses = 0;
  for (;;) {
    try {
      const j = await api.job(jobId);
      misses = 0;
      onUpdate(j);
      if (j.status === "done" || j.status === "error") return j;
    } catch (e) {
      if (++misses >= 30) throw e;
    }
    await new Promise((r) => setTimeout(r, misses ? Math.min(intervalMs * 2 ** misses, 10_000) : intervalMs));
  }
}
