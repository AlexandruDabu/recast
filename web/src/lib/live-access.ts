import type { NextRequest } from "next/server";

// The hosted showcase is open to everyone, but only someone with the key may drive the laptop
// (live Director, renders: those cost real money). The key sets this cookie; see proxy.ts.
export const LIVE_COOKIE = "recast_showcase";

export async function tokenFor(password: string) {
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`recast:${password}`));
  return Array.from(new Uint8Array(hash), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** True when this visitor may reach the laptop. Without a SHOWCASE_PASSWORD (local dev) everyone may. */
export async function liveAllowed(req: NextRequest) {
  const password = process.env.SHOWCASE_PASSWORD;
  if (!password) return true;
  return req.cookies.get(LIVE_COOKIE)?.value === (await tokenFor(password));
}
