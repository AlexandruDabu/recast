"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";
import { Loader2, Music2, Play, Plus, Upload, Wand2 } from "lucide-react";
import { Frame, SectionLabel } from "@/components/hack/frame";
import { pollJob, type Job } from "@/lib/api";
import { createApi, FORMATS, isLegacy, formatLabel, mmss, type Concept, type CreateRender, type Format, type Song } from "@/lib/create";
import { cn } from "@/lib/utils";

export function CreateView() {
  const params = useSearchParams();
  const router = useRouter();
  const [songs, setSongs] = useState<Song[] | null>(null);
  const [offline, setOffline] = useState(false);
  const [adding, setAdding] = useState(false);
  const selected = params.get("s") ?? songs?.[0]?.id ?? null;

  const load = useCallback(
    () =>
      createApi
        .songs()
        .then((s) => {
          setSongs(s);
          setOffline(false);
        })
        .catch(() => {
          setSongs([]);
          setOffline(true);
        }),
    [],
  );

  useEffect(() => {
    load();
  }, [load]);

  const pick = (id: string) => router.replace(`/create?s=${id}`, { scroll: false });

  return (
    <div className="mx-auto w-full max-w-[1500px] px-4 py-8 md:px-6">
      <SectionLabel>step 05 · create</SectionLabel>
      <div className="mt-3 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-mono text-3xl font-semibold tracking-tight md:text-4xl">
            One song in. <span className="text-primary text-glow">A week of UGC out.</span>
          </h1>
          <p className="mt-2 max-w-2xl text-[14px] text-muted-foreground">
            We find the hook, read the audience, pick the formats that already work for it, then generate 10–20 s vertical videos with
            fictional creators. Captioned, on the beat, ready for TikTok and Instagram.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setAdding((a) => !a)}
          className="label-mono inline-flex items-center gap-1.5 rounded-sm border border-primary/50 bg-primary/10 px-3 py-2 text-[10.5px] text-primary hover:bg-primary/20"
        >
          <Plus className="size-3.5" /> add a song
        </button>
      </div>

      {offline && (
        <p className="mt-4 rounded-sm border border-amber-500/40 bg-amber-500/10 p-3 font-mono text-[12px] text-amber-200/90">
          backend offline or Create not deployed yet (GET /api/create/songs failed). Start the backend on :8000.
        </p>
      )}

      {adding && (
        <AddSong
          onDone={(s) => {
            setAdding(false);
            void load().then(() => pick(s.id));
          }}
        />
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)]">
        <div className="space-y-2">
          <div className="label-mono text-[10px] text-muted-foreground">songs</div>
          {songs === null && <div className="font-mono text-[12px] text-muted-foreground">loading…</div>}
          {songs?.length === 0 && !offline && <div className="font-mono text-[12px] text-muted-foreground">no songs yet. add one.</div>}
          {songs?.map((s) => (
            <button
              key={s.id}
              type="button"
              onClick={() => pick(s.id)}
              className={cn(
                "flex w-full items-center gap-3 rounded-sm border px-3 py-2.5 text-left transition",
                selected === s.id ? "border-primary/60 bg-primary/10" : "border-border bg-panel/60 hover:border-primary/40",
              )}
            >
              <Music2 className={cn("size-4 shrink-0", selected === s.id ? "text-primary" : "text-muted-foreground")} />
              <span className="min-w-0">
                <span className="block truncate font-mono text-[12.5px] font-semibold">{s.title}</span>
                <span className="block truncate font-mono text-[11px] text-muted-foreground">
                  {s.artist} · {s.status === "ready" ? mmss(s.duration) : s.status}
                </span>
              </span>
            </button>
          ))}
        </div>
        <div className="min-w-0">{selected ? <SongPanel key={selected} id={selected} /> : null}</div>
      </div>
    </div>
  );
}

function AddSong({ onDone }: { onDone: (s: Song) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("");
  const [artist, setArtist] = useState("");
  const [brief, setBrief] = useState("");
  const [busy, setBusy] = useState(false);
  const ref = useRef<HTMLInputElement>(null);

  const submit = async () => {
    if ((!file && !url.trim()) || !title.trim() || !artist.trim()) return toast.error("Song file or link, title and artist are needed");
    setBusy(true);
    try {
      const meta = { title: title.trim(), artist: artist.trim(), brief: brief.trim() || undefined };
      const { song } = file ? await createApi.addFile(file, meta) : await createApi.addUrl(url.trim(), meta);
      toast.success("Song added", { description: "Finding the hook, lyrics and beat." });
      onDone(song);
    } catch (e) {
      toast.error("Could not add the song", { description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const input = "h-9 w-full rounded-sm border border-border bg-background/60 px-2.5 font-mono text-[12.5px] outline-none focus:border-primary/60";
  return (
    <Frame label="add a song" index="+" className="mt-5">
      <div className="grid gap-3 p-4 md:grid-cols-2">
        <div className="space-y-2">
          <button
            type="button"
            onClick={() => ref.current?.click()}
            className="flex h-9 w-full items-center gap-2 rounded-sm border border-dashed border-border px-2.5 font-mono text-[12px] text-muted-foreground hover:border-primary/50"
          >
            <Upload className="size-3.5 text-primary" /> {file ? file.name : "audio file (mp3, wav, m4a)"}
          </button>
          <input ref={ref} type="file" accept="audio/*,video/*" className="hidden" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <input className={input} placeholder="or a YouTube / TikTok link" value={url} onChange={(e) => setUrl(e.target.value)} />
          <div className="grid grid-cols-2 gap-2">
            <input className={input} placeholder="title" value={title} onChange={(e) => setTitle(e.target.value)} />
            <input className={input} placeholder="artist" value={artist} onChange={(e) => setArtist(e.target.value)} />
          </div>
        </div>
        <div className="flex flex-col gap-2">
          <textarea
            className="min-h-[84px] flex-1 resize-none rounded-sm border border-border bg-background/60 p-2.5 font-mono text-[12.5px] outline-none focus:border-primary/60"
            placeholder="brief (optional): who is it for, the vibe, references, where it should travel"
            value={brief}
            onChange={(e) => setBrief(e.target.value)}
          />
          <button
            type="button"
            disabled={busy}
            onClick={submit}
            className="label-mono inline-flex h-9 items-center justify-center gap-1.5 rounded-sm bg-primary px-3 text-[10.5px] text-primary-foreground hover:brightness-110 disabled:opacity-50"
          >
            {busy && <Loader2 className="size-3.5 animate-spin" />} analyse song
          </button>
        </div>
      </div>
    </Frame>
  );
}

function SongPanel({ id }: { id: string }) {
  const [song, setSong] = useState<Song | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [formats, setFormats] = useState<Format[]>(["cut-drop", "moment", "talk-drop", "reveal"]);
  const [thinking, setThinking] = useState(false);
  const [running, setRunning] = useState<Record<string, Job>>({});
  const audio = useRef<HTMLAudioElement>(null);

  const refresh = useCallback(() => createApi.song(id).then(setSong).catch(() => {}), [id]);

  useEffect(() => {
    let stop = false;
    createApi
      .song(id)
      .then((s) => {
        if (stop) return;
        setSong(s);
        if (s.status === "analyzing" && s.jobId)
          pollJob(s.jobId, (j) => !stop && setJob(j), 1500)
            .then(() => {
              if (!stop) void refresh();
            })
            .catch(() => {});
      })
      .catch(() => {});
    return () => {
      stop = true;
    };
  }, [id, refresh]);

  const playFrom = (t: number) => {
    const a = audio.current;
    if (!a) return;
    a.currentTime = t;
    void a.play();
  };

  const ideas = async () => {
    setThinking(true);
    try {
      await createApi.concepts(id, { n: 5, formats });
      await refresh();
    } catch (e) {
      toast.error("No concepts", { description: (e as Error).message });
    } finally {
      setThinking(false);
    }
  };

  const render = async (c: Concept) => {
    try {
      const { job: j } = await createApi.render(id, c.id);
      setRunning((r) => ({ ...r, [c.id]: j }));
      const done = await pollJob(j.id, (u) => setRunning((r) => ({ ...r, [c.id]: u })), 2000);
      await refresh();
      if (done.status === "error") toast.error("Render failed", { description: done.error });
      else toast.success("Video ready", { description: c.title });
    } catch (e) {
      toast.error("Render failed", { description: (e as Error).message });
    } finally {
      setRunning((r) => {
        const n = { ...r };
        delete n[c.id];
        return n;
      });
    }
  };

  if (!song) return <div className="font-mono text-[12px] text-muted-foreground">loading song…</div>;

  const renders = song.renders ?? [];
  const byConcept = (cid: string) => renders.filter((r) => r.conceptId === cid);
  // finished videos first (newest first), rejected v1 formats hidden
  const lastDone = (cid: string) =>
    byConcept(cid)
      .filter((r) => r.status === "done" && r.video)
      .reduce((t, r) => ((r.createdAt ?? "") > t ? (r.createdAt ?? "") : t), "");
  const shown = (song.concepts ?? [])
    .filter((c) => !isLegacy(c.format))
    .sort((a, b) => lastDone(b.id).localeCompare(lastDone(a.id)));

  return (
    <div className="space-y-5">
      <Frame label={`${song.artist} — ${song.title}`} index="♪">
        <div className="space-y-4 p-4">
          <div className="flex flex-wrap items-center gap-3">
            <audio ref={audio} src={song.audio} controls preload="none" className="h-9 min-w-[260px] flex-1" />
            <div className="flex flex-wrap gap-1.5 font-mono text-[10.5px]">
              {song.bpm ? <Chip>{Math.round(song.bpm)} bpm</Chip> : null}
              {song.genre ? <Chip>{song.genre}</Chip> : null}
              {song.language ? <Chip>{song.language}</Chip> : null}
              {song.mood?.slice(0, 3).map((m) => (
                <Chip key={m}>{m}</Chip>
              ))}
            </div>
          </div>

          {song.status === "analyzing" && (
            <div className="flex items-center gap-2 font-mono text-[12px] text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin text-primary" /> {job?.log.at(-1) ?? job?.stage ?? "analysing: lyrics, beat, hook…"}
            </div>
          )}
          {song.status === "failed" && <div className="font-mono text-[12px] text-red-300">analysis failed</div>}

          {song.duration > 0 && <Timeline song={song} onSeek={playFrom} />}

          {song.hook && (
            <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
              <div>
                <div className="label-mono text-[10px] text-primary">
                  hook · {mmss(song.hook.start)}–{mmss(song.hook.end)}
                </div>
                <p className="mt-1 text-[13px] text-muted-foreground">{song.hook.why}</p>
                <button
                  type="button"
                  onClick={() => playFrom(song.hook!.start)}
                  className="label-mono mt-2 inline-flex items-center gap-1.5 rounded-sm border border-primary/50 px-2.5 py-1 text-[10px] text-primary hover:bg-primary/10"
                >
                  <Play className="size-3" /> play the hook
                </button>
              </div>
              <div className="space-y-0.5 font-mono text-[12px]">
                {(song.lyrics ?? [])
                  .filter((l) => l.end > song.hook!.start && l.start < song.hook!.end)
                  .slice(0, 8)
                  .map((l) => (
                    <div key={l.start}>
                      <span className="text-primary/70">{mmss(l.start)}</span> {l.text}
                    </div>
                  ))}
              </div>
            </div>
          )}
        </div>
      </Frame>

      {song.status === "ready" && (
        <Frame label="formats for this audience" index="⚙">
          <div className="space-y-3 p-4">
            <div className="flex flex-wrap gap-2">
              {FORMATS.map((f) => {
                const on = formats.includes(f.key);
                return (
                  <button
                    key={f.key}
                    type="button"
                    disabled={!f.ready}
                    title={f.line}
                    onClick={() => setFormats((x) => (on ? x.filter((k) => k !== f.key) : [...x, f.key]))}
                    className={cn(
                      "rounded-sm border px-2.5 py-1.5 text-left font-mono text-[11.5px] transition disabled:cursor-not-allowed disabled:opacity-40",
                      on ? "border-primary/60 bg-primary/10 text-foreground" : "border-border text-muted-foreground hover:border-primary/40",
                    )}
                  >
                    {f.label}
                    {!f.ready && <span className="ml-1 text-[9.5px]">· soon</span>}
                    <span className="block text-[10px] text-muted-foreground">{f.line}</span>
                  </button>
                );
              })}
            </div>
            {song.brief && <p className="font-mono text-[11.5px] text-muted-foreground">brief › {song.brief}</p>}
            <button
              type="button"
              disabled={thinking || formats.length === 0}
              onClick={ideas}
              className="label-mono inline-flex items-center gap-1.5 rounded-sm bg-primary px-3 py-2 text-[10.5px] text-primary-foreground hover:brightness-110 disabled:opacity-50"
            >
              {thinking ? <Loader2 className="size-3.5 animate-spin" /> : <Wand2 className="size-3.5" />}
              {song.concepts?.length ? "new concepts" : "generate concepts"}
            </button>
          </div>
        </Frame>
      )}

      {shown.length > 0 && (
        <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
          {shown.map((c) => (
            <ConceptCard key={c.id} c={c} renders={byConcept(c.id)} job={running[c.id]} onRender={() => render(c)} />
          ))}
        </div>
      )}
    </div>
  );
}

function Timeline({ song, onSeek }: { song: Song; onSeek: (t: number) => void }) {
  const d = song.duration;
  const pct = (t: number) => `${(t / d) * 100}%`;
  return (
    <div>
      <div
        className="relative h-10 cursor-pointer overflow-hidden rounded-sm border border-border bg-background/60"
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          onSeek(((e.clientX - r.left) / r.width) * d);
        }}
      >
        {(song.beats ?? []).filter((_, i) => i % 4 === 0).map((b) => (
          <span key={b} className="absolute inset-y-0 w-px bg-border/60" style={{ left: pct(b) }} />
        ))}
        {(song.lyrics ?? []).map((l) => (
          <span key={l.start} title={l.text} className="absolute top-1/2 h-2.5 -translate-y-1/2 rounded-[2px] bg-muted-foreground/40" style={{ left: pct(l.start), width: pct(Math.max(0.2, l.end - l.start)) }} />
        ))}
        {song.hook && (
          <span
            className="absolute inset-y-0 border-x border-primary bg-primary/20 shadow-[0_0_12px_var(--signal)]"
            style={{ left: pct(song.hook.start), width: pct(song.hook.end - song.hook.start) }}
          />
        )}
      </div>
      <div className="mt-1 flex justify-between font-mono text-[10px] text-muted-foreground">
        <span>0:00</span>
        <span>lyrics · beat · hook</span>
        <span>{mmss(d)}</span>
      </div>
    </div>
  );
}

function ConceptCard({ c, renders, job, onRender }: { c: Concept; renders: CreateRender[]; job?: Job; onRender: () => void }) {
  const done = renders.filter((r) => r.status === "done" && r.video);
  return (
    <Frame label={formatLabel(c.format)} index="✦">
      <div className="space-y-3 p-4">
        <div className="font-mono text-[14px] font-semibold">{c.title}</div>
        {done.length > 0 ? (
          <div className="flex gap-2 overflow-x-auto">
            {done.map((r) => (
              <div key={r.id} className="w-[180px] shrink-0">
                <video src={r.video} poster={r.poster} controls playsInline preload="metadata" className="aspect-[9/16] w-full rounded-sm border border-border bg-black object-cover" />
                <div className="mt-1 font-mono text-[10px] text-muted-foreground">
                  {r.cost != null ? `$${r.cost.toFixed(2)}` : ""} {r.models?.join(" + ")}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="relative grid aspect-[9/16] max-h-[300px] w-[170px] place-items-center overflow-hidden rounded-sm border border-dashed border-border bg-background/60 p-3 text-center">
            <span className="font-mono text-[13px] font-semibold leading-snug">{c.hookLine}</span>
            <span className="absolute bottom-2 font-mono text-[9.5px] text-muted-foreground">
              {mmss(c.clip.start)}–{mmss(c.clip.end)} · {Math.round(c.clip.end - c.clip.start)}s
            </span>
          </div>
        )}
        {c.persona && (
          <p className="font-mono text-[11px] text-muted-foreground">
            <span className="text-primary">creator (fictional)</span> › {c.persona.look} · {c.persona.setting}
          </p>
        )}
        <p className="text-[12.5px] text-muted-foreground">{c.why}</p>
        {c.captions.length > 0 && (
          <div className="space-y-0.5 font-mono text-[11px]">
            {c.captions.slice(0, 4).map((k) => (
              <div key={k.start}>
                <span className="text-primary/70">{k.start.toFixed(1)}s</span> {k.text}
              </div>
            ))}
          </div>
        )}
        <div className="flex items-center justify-between gap-2 border-t border-border pt-3">
          <span className="font-mono text-[11px] text-muted-foreground">
            {c.shots.length} shots · ~${c.estCost.toFixed(2)}
          </span>
          <button
            type="button"
            disabled={!!job}
            onClick={onRender}
            className="label-mono inline-flex items-center gap-1.5 rounded-sm bg-primary px-3 py-1.5 text-[10px] text-primary-foreground hover:brightness-110 disabled:opacity-60"
          >
            {job ? <Loader2 className="size-3 animate-spin" /> : <Play className="size-3" />}
            {job ? `${Math.round(job.progress > 1 ? job.progress : (job.progress ?? 0) * 100)}%` : done.length ? "render again" : `render · ~$${c.estCost.toFixed(2)}`}
          </button>
        </div>
        {job && <div className="truncate font-mono text-[10.5px] text-muted-foreground">{job.log.at(-1) ?? job.stage}</div>}
      </div>
    </Frame>
  );
}

function Chip({ children }: { children: React.ReactNode }) {
  return <span className="rounded-sm border border-border px-1.5 py-0.5 text-muted-foreground">{children}</span>;
}
