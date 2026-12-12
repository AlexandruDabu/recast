"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowUp, Paperclip, X } from "lucide-react";
import { LogoMark } from "@/components/hack/logo";
import { Textarea } from "@/components/ui/textarea";
import type { ChatMessage } from "@/lib/types";
import { cn } from "@/lib/utils";

export function DirectorChat({
  messages,
  thinking,
  suggestions,
  note,
  onSend,
}: {
  messages: ChatMessage[];
  thinking: boolean;
  suggestions: string[];
  /** One line above the composer (e.g. the online demo's limits). */
  note?: string;
  onSend: (text: string, files: File[]) => void;
}) {
  const [draft, setDraft] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const fileRef = useRef<HTMLInputElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, thinking]);

  const send = (text = draft) => {
    const t = text.trim();
    if (!t || thinking) return;
    onSend(t, files);
    setDraft("");
    setFiles([]);
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div ref={scrollRef} className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4">
        {messages.map((m) => (
          <Message key={m.id} m={m} />
        ))}
        {thinking && (
          <div className="flex gap-3">
            <LogoMark className="size-6 text-[12px]" />
            <div className="space-y-1 font-mono text-[11px] text-muted-foreground">
              <div className="flex items-center gap-2 text-primary">
                director is thinking
                <span className="flex gap-0.5">
                  {[0, 1, 2].map((i) => (
                    <span
                      key={i}
                      className="size-1 animate-pulse-dot rounded-full bg-primary"
                      style={{ animationDelay: `${i * 0.2}s` }}
                    />
                  ))}
                </span>
              </div>
              <div>› mapping request onto promo map</div>
            </div>
          </div>
        )}
      </div>

      {/* composer */}
      <div className="border-t border-border p-3">
        {messages.length <= 1 && !thinking && (
          <div className="mb-3 flex flex-wrap gap-1.5">
            {suggestions.map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => send(s)}
                className="rounded-sm border border-border bg-muted/40 px-2 py-1 text-left text-[11.5px] text-foreground/80 transition hover:border-primary/50 hover:bg-primary/10 hover:text-primary"
              >
                {s}
              </button>
            ))}
          </div>
        )}
        {note && <div className="mb-2 font-mono text-[10.5px] text-amber/90">{note}</div>}
        {files.length > 0 && (
          <div className="mb-2 flex flex-wrap gap-1.5">
            {files.map((f) => (
              <span
                key={f.name}
                className="flex items-center gap-1.5 rounded-sm border border-primary/30 bg-primary/10 px-2 py-0.5 font-mono text-[10.5px] text-primary"
              >
                {f.name}
                <button type="button" onClick={() => setFiles((fs) => fs.filter((x) => x !== f))} aria-label="Remove">
                  <X className="size-3" />
                </button>
              </span>
            ))}
          </div>
        )}
        <div className="relative rounded-md border border-input bg-background/60 focus-within:border-primary/60 focus-within:shadow-[0_0_0_3px_oklch(0.87_0.2_148/12%)]">
          <span className="pointer-events-none absolute top-[11px] left-3 font-mono text-[12px] text-primary">❯</span>
          <Textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
            placeholder="make it promote …"
            rows={2}
            className="min-h-0 resize-none border-0 bg-transparent py-2.5 pr-3 pl-7 font-mono text-[12.5px] shadow-none focus-visible:ring-0 dark:bg-transparent"
          />
          <div className="flex items-center gap-2 px-2 pb-2">
            <input
              ref={fileRef}
              type="file"
              multiple
              accept="image/*,video/*"
              className="hidden"
              onChange={(e) => setFiles((fs) => [...fs, ...Array.from(e.target.files ?? [])])}
            />
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="flex items-center gap-1.5 rounded-sm px-1.5 py-1 font-mono text-[10.5px] text-muted-foreground transition hover:bg-muted hover:text-foreground"
            >
              <Paperclip className="size-3.5" /> attach
            </button>
            <span className="ml-auto font-mono text-[10px] text-muted-foreground/60">↵ send · ⇧↵ newline</span>
            <button
              type="button"
              onClick={() => send()}
              disabled={!draft.trim() || thinking}
              className="flex size-7 items-center justify-center rounded-sm bg-primary text-primary-foreground transition hover:brightness-110 disabled:opacity-30"
              aria-label="Send"
            >
              <ArrowUp className="size-4" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function Message({ m }: { m: ChatMessage }) {
  if (m.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] space-y-1">
          <div className="label-mono text-right text-[9.5px] text-muted-foreground/60">you · {m.at}</div>
          <div className="rounded-md rounded-tr-none border border-border bg-muted/60 px-3 py-2 text-[13px] text-foreground">
            {m.text}
          </div>
        </div>
      </div>
    );
  }
  return (
    <div className="flex gap-3">
      <LogoMark className="size-6 shrink-0 text-[12px]" />
      <div className="min-w-0 flex-1 space-y-2">
        <div className="label-mono flex items-center gap-2 text-[9.5px] text-muted-foreground/60">
          <span className="text-primary/80">director</span> · {m.at}
          {m.simulated && (
            <span
              className="rounded-[2px] border border-amber/40 px-1 text-[8.5px] text-amber/90"
              title="Local simulation: backend not wired yet"
            >
              sim
            </span>
          )}
        </div>
        {m.log && m.log.length > 0 && (
          // the agent's steps stay one click away: the answer is what people read
          <details className="group font-mono text-[10.5px] text-muted-foreground">
            <summary className="cursor-pointer list-none text-muted-foreground/70 hover:text-primary">
              <span className="inline-block transition group-open:rotate-90">›</span> {m.log.length} step{m.log.length > 1 ? "s" : ""}
            </summary>
            <div className="mt-1 space-y-0.5 border-l border-primary/30 pl-2.5">
              {m.log.map((l, i) => (
                <div key={i} className={cn(l.includes("✓") && "text-primary/80")}>
                  › {l}
                </div>
              ))}
            </div>
          </details>
        )}
        <p className="text-[13px] leading-relaxed text-foreground/90">{m.text}</p>
      </div>
    </div>
  );
}
