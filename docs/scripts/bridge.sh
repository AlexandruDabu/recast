#!/bin/bash
# Bridge: while this runs, the hosted site (Vercel) runs the real pipeline on this laptop.
# Stop it (Ctrl-C) and the site falls back to the read-only demo on its own.
#
#   docs/scripts/bridge.sh            start (backend must be running on :8000)
#
# What it does: guard on 127.0.0.1:8787 (checks the shared secret) -> free Cloudflare tunnel (new https URL each start)
# -> tells Vercel the URL (RECAST_BRIDGE_URL) and redeploys (~2 min) -> keeps the Mac awake until you stop it.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
STAGE="$ROOT/.deploy/web"
SECRET_FILE="$ROOT/.deploy/BRIDGE_SECRET.txt"
CF="$HOME/.local/bin/cloudflared"
LOG="$ROOT/.deploy/bridge-tunnel.log"
PIDS=()

cleanup() {
  echo; echo "bridge: stopping (the site falls back to the demo)"
  for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done
}
trap cleanup EXIT INT TERM

[ -x "$CF" ] || { echo "cloudflared missing at $CF"; exit 1; }
[ -s "$SECRET_FILE" ] || { echo "no bridge secret: $SECRET_FILE"; exit 1; }
curl -sf -m 3 http://127.0.0.1:8000/api/health >/dev/null || { echo "backend is not running on :8000. Start it: .venv/bin/python -m uvicorn backend.app.main:app --port 8000"; exit 1; }

# 1. guard
lsof -ti tcp:8787 | xargs kill 2>/dev/null
.venv/bin/python -m uvicorn --app-dir docs/scripts bridge_guard:app --host 127.0.0.1 --port 8787 --log-level warning &
PIDS+=($!)
sleep 2

# 2. tunnel
: > "$LOG"
"$CF" tunnel --no-autoupdate --url http://127.0.0.1:8787 >"$LOG" 2>&1 &
PIDS+=($!)
URL=""
for _ in $(seq 1 60); do
  URL=$(grep -oE "https://[a-z0-9-]+\.trycloudflare\.com" "$LOG" | head -1)
  [ -n "$URL" ] && break
  sleep 1
done
[ -n "$URL" ] || { echo "tunnel did not start; see $LOG"; exit 1; }
SECRET=$(cat "$SECRET_FILE")
# check through Cloudflare's DNS: the Mac caches "no such host" for brand-new tunnel names (and may prefer IPv6 it can't reach)
HOST=${URL#https://}
IP=""
for _ in $(seq 1 30); do
  IP=$(dig +short "$HOST" A @1.1.1.1 | grep -E '^[0-9.]+$' | head -1)
  [ -n "$IP" ] && break
  sleep 2
done
[ -n "$IP" ] || { echo "tunnel name never resolved; see $LOG"; exit 1; }
via() { curl -4 -sf -m 8 --resolve "$HOST:443:$IP" -H "x-recast-bridge: $SECRET" "$URL$1" >/dev/null; }
for _ in $(seq 1 30); do
  via /__bridge && break
  sleep 2
done
via /api/health || { echo "tunnel up but backend not reachable through it"; exit 1; }
echo "bridge: tunnel up -> laptop backend"

# 3. point the hosted site at this tunnel, redeploy
(
  cd "$STAGE"
  vercel env rm RECAST_BRIDGE_URL production --yes >/dev/null 2>&1
  printf "%s" "$URL" | vercel env add RECAST_BRIDGE_URL production >/dev/null 2>&1
  echo "bridge: redeploying the site (~2 min)…"
  vercel deploy --prod --yes >/dev/null 2>&1 && echo "bridge: LIVE · https://recast-seven-theta.vercel.app now runs on this laptop" \
    || echo "bridge: redeploy failed; run 'cd .deploy/web && vercel deploy --prod --yes'"
)

# 4. stay awake while the bridge is up; Ctrl-C to stop
caffeinate -dims -w $$ &
PIDS+=($!)
echo "bridge: keep this running. Ctrl-C to stop."
wait "${PIDS[1]}"
