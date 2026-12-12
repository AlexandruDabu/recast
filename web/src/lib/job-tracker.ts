"use client";

import { useSyncExternalStore } from "react";

/** Long jobs (renders, UGC videos) the job bar follows. Kept in localStorage so a refresh or another page keeps showing them;
 *  pages also re-add jobs the backend says are still running, so a new visitor sees them too. */
export type Tracked = { id: string; label: string; href: string; startedAt: number };

const KEY = "recast.jobs";
const MAX_AGE = 3 * 60 * 60 * 1000; // forget anything older than 3 h
const EMPTY: Tracked[] = [];
let jobs: Tracked[] = EMPTY;
let loaded = false;
const subs = new Set<() => void>();

function load() {
  if (loaded || typeof window === "undefined") return;
  loaded = true;
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? "[]") as Tracked[];
    jobs = saved.filter((j) => Date.now() - j.startedAt < MAX_AGE);
  } catch {
    jobs = EMPTY;
  }
}

function save(next: Tracked[]) {
  jobs = next;
  try {
    localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    // private mode: the bar still works for this page
  }
  subs.forEach((f) => f());
}

export function trackJob(j: Omit<Tracked, "startedAt"> & { startedAt?: number }) {
  load();
  if (jobs.some((x) => x.id === j.id)) return;
  save([...jobs, { ...j, startedAt: j.startedAt && !Number.isNaN(j.startedAt) ? j.startedAt : Date.now() }]);
}

export function untrackJob(id: string) {
  load();
  save(jobs.filter((x) => x.id !== id));
}

export function useTrackedJobs(): Tracked[] {
  return useSyncExternalStore(
    (f) => {
      subs.add(f);
      return () => subs.delete(f);
    },
    () => {
      load();
      return jobs;
    },
    () => EMPTY,
  );
}

/** Fired on window when a tracked job ends, so the page showing it can reload its data. */
export const JOB_EVENT = "recast:job";
export type JobEvent = CustomEvent<{ id: string; status: "done" | "error" }>;
