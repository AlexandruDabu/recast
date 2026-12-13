import { NextResponse, type NextRequest } from "next/server";
import { viaLaptop } from "@/lib/bridge";
import { liveAllowed } from "@/lib/live-access";

// Media made after the snapshot (new renders, new uploads) lives on the laptop.
// next.config sends /files/* here only when no static copy exists in public/files.
export const maxDuration = 300;

export async function GET(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const path = `/files/${(await ctx.params).path.map(encodeURIComponent).join("/")}`;
  const live = (await liveAllowed(req)) ? await viaLaptop(req, path, 15000) : null;
  return live ?? NextResponse.json({ error: "this file is on the laptop, which is offline" }, { status: 404 });
}
