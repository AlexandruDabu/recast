# RECAST · by reverseAI

**AI runs the whole influencer campaign for a brand, then remakes the creator's video for any product or language, with no reshoot.**

Built in 24 hours at hackstage.ai (challenge: Brand Partnerships).

**Live demo: https://recast-seven-theta.vercel.app** (open, no login) · **Slides: [docs/RECAST-presentation.pdf](docs/RECAST-presentation.pdf)** · **Demo video (99 s): [watch](https://recast-seven-theta.vercel.app/demo/review/recast-demo.mp4)**

![Before and after: one real sponsored video, recast for another brand with one prompt](docs/img/before-after.jpg)

*Left: a real sponsored video (Lidl Deluxe range). Right: the same shoot after one prompt: "swap the bag in his hand for Pocky, make the table Pocky flavours, and have him talk about them in English." His face, hands, background and movement are the original footage. Only the products, his line and his mouth were changed.*

*No product photos were uploaded for any version. Every new product (Pocky, Chio and AURUM, a brand we invented that doesn't exist) was generated from a text description. Recast can launch products that don't exist yet, and with a brand's real product shots attached it gets even closer.*

## What it does

**You set one campaign:** the budget, how many creators, videos per creator, a fee range and a target CPM. The agents then research, vet and negotiate automatically, inside that budget. When the creator delivers, Recast remakes the video for the next product or market.

| Step | What happens | Where |
|---|---|---|
| **01 Research** | Describe your product and audience. Agents search TikTok and Instagram, pull metrics and rank the creators your buyers actually watch. | `/scanner` |
| **02 Vet** | Claude watches a creator's recent videos and returns a fit score, audience estimate, past sponsors, brand-safety flags and a fair price range. | `/scanner?mode=scan` |
| **03 Negotiate** | The campaign's budget is the hard limit. The agent asks each creator for audience data, prices them in code from real benchmarks and negotiates every deal so the whole wave fits the budget and CPM target. | `/negotiator` |
| *creator films* | The creator shoots the sponsored video as usual. | |
| **04 Recast** | Upload the delivered video. Recast maps every promoted product and line (the Promo Map). You ask the Director in plain words for a change, and it re-renders only what changed. | `/studio` |

One shoot becomes new videos for another product from the same brand, another market or another language.

## How Recast edits a real video (it does not generate a new one)

Each detected item gets the cheapest technique that holds up:

1. **Static plate (products on the table).** The camera and the products don't move, so one frame is edited with an image model and the patch is laid over every frame. A per-frame person mask keeps his hands passing in front of it. Light and film grain are matched so the patch doesn't look pasted on.
2. **AI video edit (the product in his hand).** Only the seconds where the product moves are cut out. An image model makes a packshot (front and back), and Kling O3 Pro video-to-video repaints the product while keeping his real hand motion. SAM 3 tracks the object; optical flow fills any lost frames; the patch is registered back into the original frame.
3. **Voice and lips (what he says).** Claude rewrites the line to fit the same time slot. ElevenLabs speaks it in his voice; demucs separates his voice from the room so the music and ambience stay. Sync-3 lip sync re-animates only the mouth, which is blended back into the original face with landmark masks, colour matching and detail transfer.

**No assets needed.** The new product's look (packshot, front and back, label) is generated from a text description, so it works for products that don't exist yet. Attaching the brand's real product shots is optional and makes the match even closer.

Every stage writes to disk under `projects/<id>/` and runs QA (flicker, seams, A/V offset), so any step can be re-run on its own. Paid model calls are cost-estimated and need explicit confirmation in the edit plan.

## Screens

| Research | Vet |
|---|---|
| ![Research](docs/img/research.jpg) | ![Vet](docs/img/vet.jpg) |

| Negotiate | Home |
|---|---|
| ![Negotiate](docs/img/negotiator.jpg) | ![Home](docs/img/home.jpg) |

## Stack

- **web/**: Next.js 16, React 19, Tailwind 4, shadcn (Base UI). The hosted demo on Vercel serves real saved outputs and replays the Director. A secured bridge (Cloudflare tunnel → token guard) can route it to the laptop for live renders.
- **backend/**: FastAPI. Job runner with detached workers, Analyzer → Promo Map (PySceneDetect, Apple Vision OCR and person segmentation, Claude vision), the Director (Claude Opus plans the edits), asset generation, voice, creator research (Apify scrapers), vetting and the negotiation agent.
- **engine/**: Python pixel and audio work: static plate swap, compositor, planar tracking, AI video edit, lip sync, assembly, QA. OpenCV, NumPy/SciPy, PyTorch (MPS), demucs, pedalboard, pyloudnorm, ffmpeg.
- **Models**: Claude Opus 5.5 (Director, planning, negotiation), Claude Sonnet 5.5 (vision batches), fal.ai (Nano Banana Pro edit, Kling O3 Pro video edit, SAM 3, Sync lipsync v3), ElevenLabs (multilingual v2).

## Run it locally

```bash
# Python 3.12 venv at the repo root
uv venv .venv && uv pip install --python .venv/bin/python -r backend/requirements.txt -r engine/requirements.txt

# keys in .env.local at the repo root: FAL_KEY, ANTHROPIC_API_KEY, ELEVENLABS_API_KEY, APIFY_TOKEN (optional: COBALT_API_URL)
.venv/bin/python -m uvicorn backend.app.main:app --port 8000      # API on :8000

cd web && npm install && npm run dev                               # UI on :3000
```

ffmpeg must be on the PATH. Project data lives in `projects/` (not in git).

## Repo layout

| Folder | What |
|---|---|
| `web/` | Next.js app (UI, hosted showcase, bridge routes) |
| `backend/` | FastAPI API, jobs, Analyzer, Director, research / vet / negotiate agents |
| `engine/` | video and audio engine |
| `docs/` | API contract (`CONTRACT.md`), demo script, build and bridge scripts |
| `PLAN.md`, `TASK3-RECAST-STUDIO.md` | the plan and product spec written before the build |

Built by reverseAI, with Claude Code as the build partner. The demo footage is a real public sponsored video, used here only to show the technique.
