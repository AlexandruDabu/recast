# RECAST — reverseAI @ hackstage.ai (24h hackathon)

**Product:** Recast. Upload a sponsored creator video → it detects what is promoted and when (Promo Map) → user asks the Director (chat) for changes → we re-render only what changes (product swap, voice, lip sync, captions) so it looks like it was never edited.
**Judge = Selly.** Demo footage is his own video (`clips/`). Quality bar: he must not spot the edit.

Plan docs: `PLAN.md` (timeline, risks), `TASK3-RECAST-STUDIO.md` (product + architecture + toolbox), `docs/CONTRACT.md` (**API + data shapes, source of truth between agents**).

## Repo layout & ownership (parallel agents: stay in your folder)
| Folder | Owner | What |
|---|---|---|
| `web/` | frontend agent (main session) | Next.js 16 + shadcn (Base UI) + Tailwind 4. Hacker/terminal design system |
| `backend/` | backend agent | FastAPI on :8000. API, job runner, storage, Analyzer → Promo Map, Director (Claude), asset generation, voice |
| `engine/` | video-engine agent | Python package. Pixel/audio work: static plate swap, compositor, planar track, AI video edit, lip sync, assembly, QA |
| `projects/<id>/` | shared data (gitignored) | per-project files; layout in CONTRACT.md |
| `clips/` | read-only | source demo clips |
| `docs/` | orchestrator | contract + agent notes |

Never edit another agent's folder. If you need a change there, write it in `docs/REQUESTS.md` and keep going.

## Environment
- Python: `.venv/` (3.12) at repo root. Run with `.venv/bin/python`. Add packages: `~/.local/bin/uv pip install --python .venv/bin/python <pkg>` and list them in your folder's `requirements.txt`.
- Installed: fastapi, uvicorn, opencv-contrib (5.1), numpy, scipy, pillow, scenedetect, fal-client, anthropic, elevenlabs, pyobjc Vision/Quartz (Apple OCR + person segmentation), torch (MPS), demucs, pedalboard, pyloudnorm, soundfile, httpx, python-dotenv.
- ffmpeg/ffprobe 9.1 on PATH. Node 24. Cobalt API on :9000 (`~/Documents/github/cobalt/api`, `corepack pnpm start`). yt-dlp via `~/.local/bin/uvx yt-dlp`.
- Keys: `.env.local` at repo root (`FAL_KEY`, `ANTHROPIC_API_KEY`, `ELEVENLABS_API_KEY`, `COBALT_API_URL`). Load with python-dotenv. **Never print or log keys.**
- ElevenLabs is pay-as-you-go: **instant voice cloning is currently OFF** (needs Starter plan). Code must work once it's enabled; have a fallback.
- Claude models: `claude-opus-5-5` (Director, planning), `claude-sonnet-5-5` (fast vision batches).
- Ports: web :3000 · backend :8000 · cobalt :9000.

## Rules
- Quality over speed for pixels; simplicity over abstraction for code. No auth, no DB, no deploy until the demo works.
- Every pipeline stage writes its output to disk under `projects/<id>/` so it can be re-run alone.
- Test on the real clips (`clips/G_outro_desk_12s.mp4` first). Look at the output frames, don't just trust exit codes.
- Long-running servers: run in background, never block.
- Don't commit; the orchestrator commits milestones.
- Keep a short `NOTES.md` in your folder: what works, how to run it, decisions, open issues.
