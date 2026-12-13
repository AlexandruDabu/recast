import { NextResponse, type NextRequest } from "next/server";
import { LIVE_COOKIE as COOKIE, tokenFor } from "@/lib/live-access";

// The hosted showcase is open to everyone (real outputs, replayed Director).
// The key unlocks live mode, which drives the laptop: `?key=<password>` on any URL, or the form at /unlock.
// The API routes check the cookie (lib/live-access.ts); pages never need it.

const safePath = (p: string | null) => (p && p.startsWith("/") && !p.startsWith("//") ? p : "/");
const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

function gate(next: string, wrong: boolean) {
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RECAST · showcase</title><style>
*{box-sizing:border-box}body{margin:0;min-height:100dvh;display:grid;place-items:center;background:#070908;color:#cfd8d2;font:14px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace}
form{width:min(360px,90vw);border:1px solid #1f2a23;background:#0b0f0d;padding:28px}
.k{color:#4ade80;letter-spacing:.2em;font-size:11px}.t{font-size:20px;color:#e8f0ea;margin:6px 0 18px}
input{width:100%;padding:11px 12px;background:#050706;border:1px solid #24312a;color:#e8f0ea;font:inherit;outline:none}
input:focus{border-color:#4ade80}button{margin-top:12px;width:100%;padding:11px;background:#4ade80;color:#04100a;border:0;font:inherit;font-weight:700;letter-spacing:.15em;cursor:pointer}
.e{color:#f87171;font-size:12px;margin-top:10px}.s{color:#5b6b61;font-size:11px;margin-top:16px}
</style></head><body><form method="post" action="/unlock">
<div class="k">REVERSEAI // RECAST</div><div class="t">Live mode</div>
<input type="hidden" name="next" value="${esc(next)}">
<input name="password" type="password" placeholder="password" autofocus autocomplete="current-password">
<button type="submit">ENTER</button>${wrong ? '<div class="e">✗ wrong password</div>' : ""}
<div class="s">runs renders on the team laptop · <a href="/" style="color:#4ade80">back to the demo</a></div></form></body></html>`;
  return new NextResponse(html, { status: 401, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
}

export async function proxy(req: NextRequest) {
  const password = process.env.SHOWCASE_PASSWORD;
  if (!password) return NextResponse.next();
  const url = req.nextUrl;
  if (url.searchParams.get("key") === null && url.pathname !== "/unlock") return NextResponse.next();
  const token = await tokenFor(password);

  let given = url.searchParams.get("key");
  let next = url.pathname + url.search.replace(/([?&])key=[^&]*&?/, "$1").replace(/[?&]$/, "");
  if (req.method === "POST" && url.pathname === "/unlock") {
    const form = await req.formData();
    given = String(form.get("password") ?? "");
    next = safePath(String(form.get("next") ?? "/"));
  }
  if (given !== null && given === password) {
    const res = NextResponse.redirect(new URL(safePath(next), req.url), 303);
    res.cookies.set(COOKIE, token, { httpOnly: true, secure: true, sameSite: "lax", path: "/", maxAge: 60 * 60 * 24 * 30 });
    return res;
  }
  if (url.pathname === "/unlock") return gate("/", given !== null);
  // a wrong key on a normal page: drop it and show the page (demo mode)
  return NextResponse.redirect(new URL(safePath(next), req.url), 303);
}
