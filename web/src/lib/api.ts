import type { ChatMessage, PlanItem, Project } from "./types";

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
  kind: "analyze" | "render" | "asset" | "preview";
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

export const api = {
  health: () => req<{ ok: boolean; services: Record<string, boolean> }>("/api/health", { timeoutMs: 2500 }),
  projects: () => req<Project[]>("/api/projects", { timeoutMs: 4000 }),
  project: (id: string) => req<Project>(`/api/projects/${id}`, { timeoutMs: 4000 }),

  createFromFile: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<{ project: Project; job: Job }>("/api/projects", { method: "POST", body: fd, timeoutMs: 300_000 });
  },
  createFromUrl: (url: string) =>
    req<{ project: Project; job: Job }>("/api/projects", { ...json({ url }), timeoutMs: 300_000 }),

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
};

/** Poll a job until done/error. Calls onUpdate on every tick. */
export async function pollJob(jobId: string, onUpdate: (j: Job) => void, intervalMs = 1000): Promise<Job> {
  for (;;) {
    const j = await api.job(jobId);
    onUpdate(j);
    if (j.status === "done" || j.status === "error") return j;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}
