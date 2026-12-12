"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Link2, Loader2, Upload } from "lucide-react";
import { api } from "@/lib/api";
import { Brackets } from "@/components/hack/frame";
import { cn } from "@/lib/utils";

/** Entry point: drop a file or paste a link to "decompile" a video. Wired to the backend in the next block. */
export function UploadDrop() {
  const [drag, setDrag] = useState(false);
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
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
    void start(f.name, () => api.createFromFile(f));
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
          MP4 / MOV up to 10 min, or a TikTok, Instagram or YouTube link. We map every promo moment in about a minute.
        </p>
      </div>
      <div className="relative space-y-3">
        <button
          type="button"
          onClick={() => ref.current?.click()}
          className="flex w-full items-center justify-center gap-3 rounded-md border border-border bg-background/60 px-4 py-5 font-mono text-[13px] transition hover:border-primary/60 hover:text-primary"
        >
          {busy ? <Loader2 className="size-4 animate-spin text-primary" /> : <Upload className="size-4 text-primary" />}
          select file <span className="text-muted-foreground">or drag it here</span>
        </button>
        <input ref={ref} type="file" accept="video/*" className="hidden" onChange={(e) => take(e.target.files?.[0])} />
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const u = url.trim();
            if (!u || busy) return;
            void start(u, () => api.createFromUrl(u));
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
          <button type="submit" className="m-1 h-9 rounded-[5px] bg-primary px-4 font-mono text-[11.5px] font-semibold tracking-wider text-primary-foreground uppercase transition hover:brightness-110">
            fetch
          </button>
        </form>
      </div>
    </div>
  );
}
