"use client";

import { useRef, useState } from "react";
import { toast } from "sonner";
import { Check, Loader2, Paperclip, Pencil, Sparkles } from "lucide-react";
import { api, pollJob, type Asset } from "@/lib/api";
import type { PlanItem } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Rough spoken-duration estimate: vowel groups ≈ syllables at ~5.5 syll/s. */
function estimateSeconds(text: string) {
  const syll = (text.toLowerCase().match(/[aeiouăâîyáéíóúàèìòùäöü]+/g) ?? []).length;
  return syll / 5.5;
}

export function EditableLine({ value, budget, onChange }: { value: string; budget: number; onChange: (v: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const placeholder = /queued/i.test(value);
  const est = estimateSeconds(value);
  const fits = Math.abs(est - budget) / budget <= 0.12;

  if (editing) {
    return (
      <div className="space-y-1">
        <textarea
          autoFocus
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={() => {
            setEditing(false);
            if (draft.trim() && draft !== value) onChange(draft.trim());
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              (e.target as HTMLTextAreaElement).blur();
            }
            if (e.key === "Escape") {
              setDraft(value);
              setEditing(false);
            }
          }}
          rows={3}
          className="w-full resize-none rounded-[4px] border border-cyan/40 bg-background/70 px-2 py-1.5 font-mono text-[11.5px] text-cyan outline-none focus:border-cyan/70"
        />
        <LineMeter est={estimateSeconds(draft)} budget={budget} />
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={() => {
        setDraft(placeholder ? "" : value);
        setEditing(true);
      }}
      className="group flex w-full items-start gap-1.5 text-left"
      title="Edit the new line"
    >
      <span className={cn("flex-1 font-mono text-[11px]", placeholder ? "text-cyan/60 italic" : "text-cyan/90")}>→ {value}</span>
      <Pencil className="mt-0.5 size-3 shrink-0 text-muted-foreground opacity-0 transition group-hover:opacity-100" />
      {!placeholder && (
        <span className={cn("shrink-0 font-mono text-[9.5px] tabular-nums", fits ? "text-primary/80" : "text-amber")}>
          ~{est.toFixed(1)}s
        </span>
      )}
    </button>
  );
}

function LineMeter({ est, budget }: { est: number; budget: number }) {
  const ratio = budget ? est / budget : 0;
  const ok = Math.abs(ratio - 1) <= 0.12;
  return (
    <div className="flex items-center gap-2 font-mono text-[9.5px] text-muted-foreground">
      <span className="h-1 flex-1 overflow-hidden rounded-full bg-muted">
        <span className={cn("block h-full", ok ? "bg-primary" : "bg-amber")} style={{ width: `${Math.min(100, ratio * 100)}%` }} />
      </span>
      <span className={ok ? "text-primary/80" : "text-amber"}>
        ~{est.toFixed(1)}s / {budget.toFixed(1)}s
      </span>
    </div>
  );
}

/** Per-row asset: generate options with AI, or attach a file. Picks get linked to the plan item. */
export function AssetSlot({
  projectId,
  item,
  live,
  onPicked,
}: {
  projectId: string;
  item: PlanItem;
  live: boolean;
  onPicked: (assetId: string) => void;
}) {
  const [state, setState] = useState<"idle" | "working" | "options">("idle");
  const [stage, setStage] = useState("");
  const [options, setOptions] = useState<Asset[]>([]);
  const fileRef = useRef<HTMLInputElement>(null);
  const asset = item.asset!;
  const gen = asset.kind === "generate";
  const linked = Boolean(asset.assetId);

  const generate = async () => {
    if (!live) {
      toast("Generation needs the backend", { description: "Studio is in demo mode." });
      return;
    }
    setState("working");
    try {
      const job = await api.generateAsset(projectId, item.id, [item]);
      const done = await pollJob(job.id, (j) => setStage(j.log.at(-1) ?? j.stage), 1200);
      if (done.status === "error") throw new Error(done.error ?? "generation failed");
      const ids = ((done.result?.assetIds as string[] | undefined) ?? [done.result?.assetId as string]).filter(Boolean);
      const all = await api.assets(projectId);
      const opts = all.filter((a) => ids.includes(a.id));
      setOptions(opts);
      setState("options");
      if (opts.length === 1) onPicked(opts[0].id);
    } catch (e) {
      toast.error("Asset generation failed", { description: (e as Error).message });
      setState("idle");
    }
  };

  const attach = async (f?: File) => {
    if (!f) return;
    if (!live) {
      toast(`Staged ${f.name}`, { description: "Uploads go live with the backend." });
      return;
    }
    setState("working");
    setStage(`uploading ${f.name}`);
    try {
      const a = await api.uploadAsset(projectId, f, item.momentId);
      setOptions([a]);
      setState("options");
      onPicked(a.id);
    } catch (e) {
      toast.error("Upload failed", { description: (e as Error).message });
      setState("idle");
    }
  };

  return (
    <div className="space-y-2 rounded-[4px] border border-hairline bg-background/40 p-2">
      <div className="flex items-center gap-2">
        {gen ? <Sparkles className="size-3 shrink-0 text-violet" /> : <Paperclip className="size-3 shrink-0 text-amber" />}
        <span className="min-w-0 flex-1 truncate font-mono text-[10.5px] text-foreground/85">{asset.label}</span>
        {linked && (
          <span className="flex items-center gap-1 font-mono text-[9.5px] text-primary">
            <Check className="size-3" /> linked
          </span>
        )}
        {state === "working" ? (
          <Loader2 className="size-3.5 animate-spin text-primary" />
        ) : (
          <>
            {gen && (
              <button
                type="button"
                onClick={generate}
                className="rounded-[3px] border border-violet/40 px-1.5 font-mono text-[10px] text-violet transition hover:bg-violet/10"
              >
                {state === "options" ? "regen" : "generate"}
              </button>
            )}
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="rounded-[3px] border border-amber/40 px-1.5 font-mono text-[10px] text-amber transition hover:bg-amber/10"
            >
              attach
            </button>
            <input ref={fileRef} type="file" className="hidden" onChange={(e) => attach(e.target.files?.[0])} />
          </>
        )}
      </div>
      {state === "working" && stage && <div className="truncate font-mono text-[10px] text-muted-foreground">› {stage}</div>}
      {state === "options" && options.length > 0 && (
        <div className="grid grid-cols-4 gap-1.5">
          {options.map((o) => (
            <button
              type="button"
              key={o.id}
              onClick={() => onPicked(o.id)}
              className={cn(
                "relative aspect-square overflow-hidden rounded-[3px] border bg-black transition",
                asset.assetId === o.id ? "border-primary shadow-[0_0_10px_-2px_var(--signal)]" : "border-border hover:border-primary/50",
              )}
              title={o.label}
            >
              {o.kind === "audio" ? (
                <audio src={o.url} controls className="absolute inset-x-0 bottom-0 w-full scale-75" />
              ) : (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={o.url} alt={o.label} className="size-full object-cover" />
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
