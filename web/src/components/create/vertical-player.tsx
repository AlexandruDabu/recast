"use client";

import { Maximize2, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";

/**
 * A 9:16 video that opens like a phone: full screen height, true 9:16, black around it.
 * The browser's own fullscreen is turned off because it letterboxes vertical video oddly.
 */
export function VerticalPlayer({ src, poster, className }: { src: string; poster?: string; className?: string }) {
  const [openAt, setOpenAt] = useState<number | null>(null); // playback position when opened
  const inline = useRef<HTMLVideoElement>(null);
  const close = useCallback(() => setOpenAt(null), []);

  const expand = () => {
    inline.current?.pause();
    setOpenAt(inline.current?.currentTime ?? 0);
  };

  return (
    <>
      <div className={cn("group relative aspect-[9/16] w-full overflow-hidden rounded-sm border border-border bg-black", className)}>
        <video
          ref={inline}
          src={src}
          poster={poster}
          controls
          controlsList="nofullscreen noremoteplayback"
          disablePictureInPicture
          playsInline
          preload="metadata"
          onDoubleClick={(e) => {
            e.preventDefault();
            expand();
          }}
          className="h-full w-full object-cover"
        />
        <button
          type="button"
          onClick={expand}
          title="open full screen (9:16)"
          className="absolute top-2 right-2 grid size-8 place-items-center rounded-full bg-black/55 text-white opacity-80 backdrop-blur transition hover:opacity-100"
        >
          <Maximize2 className="size-4" />
        </button>
      </div>
      {openAt !== null && <Viewer src={src} poster={poster} start={openAt} onClose={close} />}
    </>
  );
}

function Viewer({ src, poster, start, onClose }: { src: string; poster?: string; start: number; onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const vid = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    const el = box.current;
    // real fullscreen on the black container (hides the browser UI); the video inside stays 9:16 at full height
    el?.requestFullscreen?.().catch(() => {});
    const v = vid.current;
    if (v) {
      v.currentTime = start;
      v.play().catch(() => {});
    }
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    const onFs = () => {
      if (!document.fullscreenElement) onClose();
    };
    window.addEventListener("keydown", onKey);
    document.addEventListener("fullscreenchange", onFs);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.removeEventListener("fullscreenchange", onFs);
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    };
  }, [start, onClose]);

  return (
    <div ref={box} className="fixed inset-0 z-[100] flex items-center justify-center bg-black" onClick={onClose}>
      <video
        ref={vid}
        src={src}
        poster={poster}
        controls
        controlsList="nofullscreen noremoteplayback"
        disablePictureInPicture
        playsInline
        loop
        onClick={(e) => e.stopPropagation()}
        className="aspect-[9/16] h-[100dvh] max-h-[100dvh] w-auto max-w-[100vw] bg-black object-contain"
      />
      <button
        type="button"
        onClick={onClose}
        title="close (Esc)"
        className="absolute top-4 right-4 grid size-10 place-items-center rounded-full bg-white/10 text-white transition hover:bg-white/20"
      >
        <X className="size-5" />
      </button>
    </div>
  );
}
