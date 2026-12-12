"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Link2, Loader2, Scissors, Upload, X } from "lucide-react";
import { api, MAX_CLIP_SECONDS } from "@/lib/api";
import { Brackets } from "@/components/hack/frame";
import { cn } from "@/lib/utils";

const MAX = MAX_CLIP_SECONDS;
const fmt = (s: number) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;

/** Entry point: drop a file or paste a link. Clips are capped at 10 s; longer files get a window picker. */
export function UploadDrop() {
  const [drag, setDrag] = useState(false);
  const [url, setUrl] = useState("");
  const [urlStart, setUrlStart] = useState(0);
  const [busy, setBusy] = useState(false);
  const [pick, setPick] = useState<{ file: File; src: string; duration: number } | null>(null);
  const ref = useRef<HTMLInputElement>(null);
  const router = useRouter();

  const start = async (label: string, call: () => ReturnType<typeof api.createFromUrl>) => {
    setBusy(true);
    const t = toast.loading(`Decompiling ${label}…`);
    try {
      const { project, job } = await call();
      toast.success("Target acquired", { id: t, description: "Building the Promo Map." });
      router.push(`/studio/${project.id}?job=${job.id}`);
    } catch (e) {
      toast.error("Backend unreachable", { id: t, description: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const take = (f?: File) => {
    if (!f || busy) return;
    const src = URL.createObjectURL(f);
    const v = document.createElement("video");
    v.preload = "metadata";
    v.onloadedmetadata = () => {
      const d = v.duration;
      if (!Number.isFinite(d) || d <= MAX + 0.05) {
        URL.revokeObjectURL(src);
        void start(f.name, () => api.createFromFile(f, 0));
      } else {
        setPick({ file: f, src, duration: d });
      }
    };
    v.onerror = () => {
      URL.revokeObjectURL(src);
      void start(f.name, () => api.createFromFile(f, 0));
    };
    v.src = src;
  };

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDrag(true);
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        take(e.dataTransfer.files[0]);
      }}
      className={cn(
        "relative grid gap-6 overflow-hidden rounded-md border border-dashed p-6 transition md:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] md:items-center md:p-8",
        drag ? "border-primary bg-primary/10" : "border-primary/30 bg-panel/60",
      )}
    >
      <Brackets />
      <div className="pointer-events-none absolute inset-0 bg-dots opacity-50 [mask-image:linear-gradient(to_right,black,transparent_70%)]" />
      <div className="relative">
        <div className="label-mono text-primary">{">"} decompile a video</div>
        <h2 className="mt-2 font-mono text-2xl font-semibold tracking-tight">Drop a sponsored video.</h2>
        <p className="mt-2 max-w-md text-[14px] text-muted-foreground">
          MP4 / MOV or a TikTok, Instagram or YouTube link. We work on <span className="text-foreground">{MAX} seconds at a time</span>: pick the
          moment that matters, we map every promo in it and recast it fast.
        </p>
      </div>
      <div className="relative space-y-3">
        {pick ? (
          <WindowPicker
            pick={pick}
            busy={busy}
            onCancel={() => {
              URL.revokeObjectURL(pick.src);
              setPick(null);
            }}
            onUse={(s) => {
              const f = pick.file;
              URL.revokeObjectURL(pick.src);
              setPick(null);
              void start(`${f.name} · ${fmt(s)}–${fmt(s + MAX)}`, () => api.createFromFile(f, s));
            }}
          />
        ) : (
          <>
            <button
              type="button"
              onClick={() => ref.current?.click()}
              className="flex w-full items-center justify-center gap-3 rounded-md border border-border bg-background/60 px-4 py-5 font-mono text-[13px] transition hover:border-primary/60 hover:text-primary"
            >
              {busy ? <Loader2 className="size-4 animate-spin text-primary" /> : <Upload className="size-4 text-primary" />}
              select file <span className="text-muted-foreground">or drag it here</span>
            </button>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const u = url.trim();
                if (!u || busy) return;
                void start(u, () => api.createFromUrl(u, urlStart));
                setUrl("");
              }}
              className="flex items-center gap-2 rounded-md border border-border bg-background/60 pl-3 focus-within:border-primary/60"
            >
              <Link2 className="size-4 shrink-0 text-muted-foreground" />
              <input
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://www.tiktok.com/@creator/video/…"
                className="h-11 min-w-0 flex-1 bg-transparent font-mono text-[12.5px] outline-none placeholder:text-muted-foreground/50"
              />
              <label className="flex shrink-0 items-center gap-1 font-mono text-[10.5px] text-muted-foreground" title={`we keep ${MAX}s from this point`}>
                from
                <input
                  inputMode="decimal"
                  value={urlStart || ""}
                  placeholder="0"
                  onChange={(e) => setUrlStart(Math.max(0, Number(e.target.value.replace(/[^\d.]/g, "")) || 0))}
                  className="h-7 w-12 rounded-sm border border-border bg-transparent px-1.5 text-right text-foreground outline-none focus:border-primary/60"
                />
                s
              </label>
              <button type="submit" className="m-1 h-9 rounded-[5px] bg-primary px-4 font-mono text-[11.5px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110">
                fetch
              </button>
            </form>
          </>
        )}
        <input ref={ref} type="file" accept="video/*" className="hidden" onChange={(e) => take(e.target.files?.[0])} />
      </div>
    </div>
  );
}

function WindowPicker({
  pick,
  busy,
  onUse,
  onCancel,
}: {
  pick: { file: File; src: string; duration: number };
  busy: boolean;
  onUse: (start: number) => void;
  onCancel: () => void;
}) {
  const [s, setS] = useState(0);
  const vid = useRef<HTMLVideoElement>(null);
  const maxStart = Math.max(0, pick.duration - MAX);

  // loop the chosen window while previewing
  useEffect(() => {
    const v = vid.current;
    if (!v) return;
    v.currentTime = s;
    const onTime = () => {
      if (v.currentTime >= s + MAX || v.currentTime < s - 0.25) v.currentTime = s;
    };
    v.addEventListener("timeupdate", onTime);
    return () => v.removeEventListener("timeupdate", onTime);
  }, [s]);

  const left = (s / pick.duration) * 100;
  const width = (Math.min(MAX, pick.duration) / pick.duration) * 100;

  return (
    <div className="space-y-2.5 rounded-md border border-primary/40 bg-background/70 p-3">
      <div className="flex items-center gap-2 font-mono text-[11px]">
        <Scissors className="size-3.5 text-primary" />
        <span className="min-w-0 flex-1 truncate">
          {pick.file.name} is {fmt(pick.duration)} long. Pick the {MAX} seconds to recast.
        </span>
        <button type="button" onClick={onCancel} className="text-muted-foreground hover:text-foreground" aria-label="cancel">
          <X className="size-3.5" />
        </button>
      </div>
      <video ref={vid} src={pick.src} muted autoPlay playsInline className="aspect-video w-full rounded-sm bg-black object-contain" />
      <div className="relative h-2 rounded-full bg-muted">
        <span className="absolute inset-y-0 rounded-full bg-primary shadow-[0_0_8px_var(--signal)]" style={{ left: `${left}%`, width: `${width}%` }} />
      </div>
      <input
        type="range"
        min={0}
        max={maxStart}
        step={0.1}
        value={s}
        onChange={(e) => setS(Number(e.target.value))}
        className="w-full accent-[var(--signal)]"
        aria-label="window start"
      />
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-[11px] text-muted-foreground">
          keep <span className="text-primary">{fmt(s)}</span> → <span className="text-primary">{fmt(Math.min(pick.duration, s + MAX))}</span>
        </span>
        <button
          type="button"
          disabled={busy}
          onClick={() => onUse(Math.round(s * 10) / 10)}
          className="label-mono inline-flex items-center gap-1.5 rounded-sm bg-primary px-3 py-1.5 text-[10px] text-primary-foreground hover:brightness-110 disabled:opacity-50"
        >
          {busy && <Loader2 className="size-3 animate-spin" />} use these {MAX}s
        </button>
      </div>
    </div>
  );
}
