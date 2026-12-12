"use client";

import { useSyncExternalStore } from "react";
import type { CreatorHit } from "./growth";

/** Creator shortlist kept in localStorage, shared across pages. */
const KEY = "recast.shortlist";
const EMPTY: CreatorHit[] = [];
const listeners = new Set<() => void>();
let cache: CreatorHit[] | null = null;

function read(): CreatorHit[] {
  if (cache) return cache;
  try {
    cache = JSON.parse(localStorage.getItem(KEY) || "[]") as CreatorHit[];
  } catch {
    cache = [];
  }
  return cache;
}

function write(v: CreatorHit[]) {
  cache = v;
  localStorage.setItem(KEY, JSON.stringify(v));
  listeners.forEach((l) => l());
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
}

export function useShortlist() {
  const list = useSyncExternalStore(subscribe, read, () => EMPTY);
  return {
    list,
    has: (id: string) => list.some((x) => x.id === id),
    toggle: (h: CreatorHit) => write(list.some((x) => x.id === h.id) ? list.filter((x) => x.id !== h.id) : [...list, h]),
    clear: () => write([]),
  };
}
