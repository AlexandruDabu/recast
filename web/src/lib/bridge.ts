import type { NextRequest } from "next/server";

// Server-only: reach the laptop's backend through the bridge (docs/scripts/bridge.sh).
// The secret never leaves the server; the laptop's guard rejects anything without it.
const BRIDGE = process.env.RECAST_BRIDGE_URL?.replace(/\/$/, "");
const SECRET = process.env.RECAST_BRIDGE_SECRET ?? "";

const DROP_IN = new Set(["host", "connection", "content-length", "transfer-encoding", "keep-alive", "cookie", "authorization", "x-recast-bridge"]);
const DROP_OUT = new Set(["connection", "transfer-encoding", "keep-alive", "set-cookie"]);
// tunnel / Cloudflare errors mean "laptop not there", not a backend answer
const TUNNEL_DOWN = new Set([502, 504, 520, 521, 522, 523, 524, 525, 526, 527, 530]);

/** Forward this request to the laptop. Returns null when the laptop can't be reached (off, asleep, bridge stopped). */
export async function viaLaptop(req: NextRequest, path: string, headerTimeoutMs: number): Promise<Response | null> {
  if (!BRIDGE || !SECRET) return null;
  const headers = new Headers();
  req.headers.forEach((v, k) => {
    if (!DROP_IN.has(k) && !k.startsWith("x-vercel") && !k.startsWith("x-forwarded") && !k.startsWith("x-real")) headers.set(k, v);
  });
  headers.set("x-recast-bridge", SECRET);
  headers.set("accept-encoding", "identity"); // keep byte ranges and lengths intact

  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), headerTimeoutMs); // only until the answer starts; bodies stream freely
  try {
    const body = req.method === "GET" || req.method === "HEAD" ? undefined : await req.arrayBuffer();
    const res = await fetch(`${BRIDGE}${path}${req.nextUrl.search}`, {
      method: req.method,
      headers,
      body,
      signal: ctrl.signal,
      cache: "no-store",
      redirect: "manual",
    });
    if (TUNNEL_DOWN.has(res.status)) return null;
    const out = new Headers();
    res.headers.forEach((v, k) => {
      if (!DROP_OUT.has(k)) out.set(k, v);
    });
    if (res.headers.has("content-encoding")) {
      out.delete("content-encoding"); // fetch already decoded it
      out.delete("content-length");
    }
    out.set("x-recast-source", "laptop");
    return new Response(res.body, { status: res.status, headers: out });
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}
