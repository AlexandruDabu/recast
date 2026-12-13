import { NextResponse, type NextRequest } from "next/server";
import { viaLaptop } from "@/lib/bridge";
import { liveAllowed } from "@/lib/live-access";
import snapshot from "../../../../showcase/snapshot.json";

// Hosted showcase (Vercel). next.config rewrites /api/* here when RECAST_SHOWCASE=1.
// The laptop answers when the bridge is up (real pipeline); otherwise GETs come from the captured snapshot
// (docs/scripts/build_showcase.py) and anything that would generate says the laptop is offline.
export const maxDuration = 300;

const DATA = snapshot as Record<string, unknown>;
const OFFLINE = {
  error: "The laptop running the full studio is offline right now. Everything shown here is real output.",
  offline: true,
};
type Ctx = { params: Promise<{ path: string[] }> };
const keyOf = async (ctx: Ctx) => `/api/${(await ctx.params).path.join("/")}`;

export async function GET(req: NextRequest, ctx: Ctx) {
  const key = await keyOf(ctx);
  // only key holders reach the laptop; everyone else gets the saved showcase
  const live = (await liveAllowed(req)) ? await viaLaptop(req, key, 25_000) : null; // a busy laptop answers slowly
  if (key === "/api/health") {
    const body = live?.ok ? await live.json().catch(() => null) : null;
    return NextResponse.json(body ? { ...body, via: "laptop" } : { ok: true, services: {}, via: "snapshot" });
  }
  if (live) return live;
  if (key in DATA) return NextResponse.json(DATA[key], { headers: { "x-recast-source": "snapshot" } });
  // not saved here (e.g. a live job): say "try again", not "doesn't exist"
  return NextResponse.json(OFFLINE, { status: 503 });
}

async function write(req: NextRequest, ctx: Ctx) {
  if (!(await liveAllowed(req))) return NextResponse.json(OFFLINE, { status: 503 });
  const live = await viaLaptop(req, await keyOf(ctx), 280_000);
  return live ?? NextResponse.json(OFFLINE, { status: 503 });
}
export { write as POST, write as PUT, write as PATCH, write as DELETE };
