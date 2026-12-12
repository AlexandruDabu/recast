import { NextResponse, type NextRequest } from "next/server";
import snapshot from "../../../../showcase/snapshot.json";

// Read-only showcase (Vercel): the backend's GET responses, captured by docs/scripts/build_showcase.py.
// next.config rewrites /api/* here when RECAST_SHOWCASE=1. Anything that would generate returns 503.
const DATA = snapshot as Record<string, unknown>;
const READ_ONLY = {
  error: "Read-only showcase: new renders run in the local studio. Every version shown here was made by the real pipeline.",
};

export async function GET(_req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const key = `/api/${path.join("/")}`;
  if (key in DATA) return NextResponse.json(DATA[key]);
  return NextResponse.json({ error: `not in the showcase: ${key}` }, { status: 404 });
}

const refuse = () => NextResponse.json(READ_ONLY, { status: 503 });
export { refuse as POST, refuse as PUT, refuse as PATCH, refuse as DELETE };
