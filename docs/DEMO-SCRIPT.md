# RECAST: 3-minute demo script

Everything below is **pre-rendered**. Nothing on stage waits for a model.

## Before going on stage
- **Run only:**
  - web: `cd web && npm run dev`
  - backend: `.venv/bin/uvicorn backend.app.main:app --port 8000`
- Close Chrome tabs, Remotion, Python jobs and everything else. The laptop has 8 GB of RAM.
- **Pre-open tabs**, in order:
  1. `/` (story)
  2. `/scanner`
  3. `/negotiator`
  4. `/studio/selly-aurum`
  5. `/create?s=motans-jackpot`
  6. `/pitch`
- In the Studio, click each of v1–v4 once so the videos are cached.
- **Backups:**
  - `web/public/demo/` and `projects/selly-aurum/` copied to a USB stick or cloud drive;
  - a 2–3 min screen recording of this whole flow, ready to play if anything breaks.

## The flow

| Time | Page | Say | Click |
|---|---|---|---|
| 0:00–0:15 | `/` | "Brands pay a creator thousands for one video. Two weeks later it's dead. What if one shoot could sell every product you'll ever launch, in every language?" | The 5-step story strip |
| 0:15–0:35 | `/scanner` → `/negotiator` | "First we find the right creator and check they really perform. Typical views, not the viral outlier. Then the deal is negotiated *including reuse rights*. That clause is our whole business." | Fit score, then the deal terms with the Recast clause |
| 0:35–1:55 | `/studio/selly-aurum` | See the Studio steps below | Versions strip + A/B slider |
| 1:55–2:35 | `/create?s=motans-jackpot` | "Same engine, for artists: one song in, a week of UGC out. It finds the hook, picks formats that work for the audience, makes 10 s vertical videos with fictional creators, and cuts on the beat." | Hook on the timeline, formats, play the getting-ready video and one more |
| 2:35–3:00 | `/pitch` | "Creators earn a royalty on every recast and approve every version. Exports are labelled AI-edited. Ethics is the business model." | Business model |

### The Studio, in detail (80 s)
1. **v0: original.**
   - Show it: "Selly's real sponsor read for Lidl Deluxe."
   - Point at the Promo Map lanes: "It found every promo moment: the bag, the logos, the line he says."
2. **v1: AURUM bag.** Open the A/B slider against v0.
   - "New brand. The bag moves, turns and bends in his hand, and you can't find the edit."
   - Scrub to the chip he pulls out: it's golden too.
3. **v2: Romanian line.** "Now he talks about AURUM, in his voice, lips re-synced."
4. **v3: English.** Play it with sound and let the room laugh.
   - Then: "Same shoot. Now it sells in the US."
5. **v4: Chio.** "Another brand, from the same shoot. This one came from a single sentence typed into the Director." Point at the chat.
6. **Numbers:**
   - a new product costs about $1.70 and 16 min of rendering;
   - re-running a version costs $0 and takes about 2 min;
   - a new voice line plus lips costs about $1.33.

## Questions judges will ask
- **"Isn't this a deepfake tool?"**
  - It only works on content the brand licensed, with **reuse rights in the contract** (the negotiator adds the clause).
  - The creator **approves every version** and earns a **royalty** on each one.
  - Exports carry an **"AI-edited" label**.
- **"How do you make it invisible?"**
  - Classical VFX where it works: tracking, compositing, room-matched audio.
  - AI only where it can't: a bag that bends in a hand. Lips use sync-3.
  - Automatic QA fails any frame where the old product flashes back.
- **"Is that really his voice?"** A voice clone trained on his public videos. In production the creator records a consent sample.
- **"Music rights for Create?"** The demo uses the jury's own song (event material). In production the artist uploads their own track.
- **"Cost per video?"** About $2–4 for a Create video, about $1.70 per product swap, about $1.33 per 10 s of new lines.

## If something breaks
- A video won't play: everything is also on `/review` as plain mp4 files.
- Backend down: the Studio falls back to demo mode. Play the backup screen recording.

## Hosted showcase (Vercel, read-only)
- URL: https://recast-seven-theta.vercel.app · password page (cookie, 30 days). One-tap link: `…/?key=<password>`. Password lives in `.deploy/SHOWCASE_PASSWORD.txt` (gitignored), not in the repo.
- What it is: the web app + a snapshot of the backend's GET answers (`web/showcase/snapshot.json`, filled only in the staging copy) + media re-encoded to 720p. Director / render / generate buttons answer "read-only showcase".
- Refresh after new renders (backend must be running on :8000):
  `.venv/bin/python docs/scripts/build_showcase.py && cd .deploy/web && vercel deploy --prod --yes`
- Env on Vercel: `RECAST_SHOWCASE=1` (rewrites /api to the snapshot), `SHOWCASE_PASSWORD` (sensitive). Local dev sets neither, so nothing changes on :3000.

## Bridge: hosted site runs the real pipeline on this laptop
- Start (backend must be up on :8000): `docs/scripts/bridge.sh`. Keep it running; it keeps the Mac awake. Ctrl-C stops it.
- It starts a guard on 127.0.0.1:8787 (requests need the secret in `.deploy/BRIDGE_SECRET.txt`, which Vercel holds as `RECAST_BRIDGE_SECRET`), a free Cloudflare quick tunnel (new URL each start), sets `RECAST_BRIDGE_URL` on Vercel and redeploys (~2 min).
- Nav badge: `live · laptop` = real Director, renders, Scanner and Negotiator run here. `demo` = laptop off: saved data, Director replays finished versions.
- Limits: uploads through the site max ~4.5 MB (use links for videos); new renders stream from the laptop (upload speed); fal must have credit for AI video / lip sync.
