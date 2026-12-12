import { loadFont } from "@remotion/google-fonts/Montserrat";
import type { CSSProperties } from "react";
import {
  AbsoluteFill,
  Audio,
  Easing,
  Img,
  interpolate,
  OffthreadVideo,
  Sequence,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import type { Caption, Drop, Shot, UgcEditProps, Word } from "./types";

const { fontFamily } = loadFont("normal", { weights: ["700", "800", "900"], subsets: ["latin", "latin-ext"] });

const src = (p: string) => (/^https?:\/\//.test(p) ? p : staticFile(p));

// small deterministic noise so renders are repeatable
const noise = (n: number) => {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
};

export function UgcEdit(props: UgcEditProps) {
  const { fps } = useVideoConfig();
  const frame = useCurrentFrame();
  const drop = props.drop;
  const D = drop ? Math.round(drop.t * fps) : -1;
  const phone = props.look === "phone";

  // the drop shakes the whole frame (picture and captions), like a phone that got bumped
  let shakeX = 0;
  let shakeY = 0;
  if (drop && drop.shake !== false && frame >= D && frame < D + 10) {
    const k = 1 - (frame - D) / 10;
    shakeX = (noise(frame) - 0.5) * 34 * k;
    shakeY = (noise(frame + 99) - 0.5) * 34 * k;
  }

  return (
    <AbsoluteFill style={{ backgroundColor: "black", fontFamily }}>
      <AbsoluteFill style={{ transform: `translate(${shakeX}px, ${shakeY}px)` }}>
        <AbsoluteFill style={phone ? phonePicture(frame, fps) : undefined}>
          {props.shots.map((s, i) => (
            <Sequence key={i} from={Math.round(s.at * fps)} durationInFrames={Math.max(1, Math.round(s.dur * fps))} layout="none">
              <ShotView shot={s} drop={drop} />
            </Sequence>
          ))}
        </AbsoluteFill>
        {(props.grain || phone) && <Grain strength={phone ? 0.09 : 0.12} />}
        {props.captions.map((c, i) => (
          <Sequence key={i} from={Math.round(c.start * fps)} durationInFrames={Math.max(1, Math.round((c.end - c.start) * fps))} layout="none">
            <CaptionView c={c} />
          </Sequence>
        ))}
      </AbsoluteFill>
      {drop && drop.flash !== false && <Flash at={D} />}
      {props.endCard && (
        <Sequence from={Math.round(props.endCard.start * fps)} layout="none">
          <EndCard title={props.endCard.title} artist={props.endCard.artist} />
        </Sequence>
      )}
      {props.audio && <Audio src={src(props.audio.src)} volume={props.audio.volume ?? 1} />}
    </AbsoluteFill>
  );
}

function ShotView({ shot, drop }: { shot: Shot; drop?: Drop }) {
  const frame = useCurrentFrame(); // local to the shot
  const { fps } = useVideoConfig();
  const len = Math.max(1, Math.round(shot.dur * fps));
  const startAbs = Math.round(shot.at * fps);
  let scale = 1;
  let tx = 0;
  let ty = 0;
  if (shot.move === "push") scale = interpolate(frame, [0, len], [1, 1.07], { extrapolateRight: "clamp" });
  if (shot.move === "punch-in") {
    scale = interpolate(frame, [0, len], [1.04, 1.22], { easing: Easing.out(Easing.cubic), extrapolateRight: "clamp" });
  }
  if (shot.move === "handheld") {
    // slow, small drift: a phone held in a hand, not a gimbal
    const t = (frame + startAbs) / fps;
    tx = Math.sin(t * 1.3) * 7 + Math.sin(t * 3.1) * 2.5;
    ty = Math.cos(t * 1.1) * 6 + Math.sin(t * 2.7) * 2;
    scale = 1.045;
  }
  // a zoom punch on the drop, if the drop lands inside this shot
  if (drop) {
    const D = Math.round(drop.t * fps) - startAbs;
    if (D >= 0 && D < len && frame >= D) {
      const p = spring({ frame: frame - D, fps, config: { damping: 14, stiffness: 180 } });
      scale *= interpolate(p, [0, 1], [drop.punch ?? 1.1, 1]);
    }
  }
  const style: CSSProperties = {
    width: "100%",
    height: "100%",
    objectFit: "cover",
    transform: `translate(${tx}px, ${ty}px) scale(${scale})`,
  };
  if (shot.kind === "image") return <AbsoluteFill><Img src={src(shot.src)} style={style} /></AbsoluteFill>;
  return (
    <AbsoluteFill>
      <OffthreadVideo
        src={src(shot.src)}
        startFrom={Math.round((shot.trimStart ?? 0) * fps)}
        playbackRate={shot.rate ?? 1}
        volume={shot.volume ?? 0}
        style={style}
      />
    </AbsoluteFill>
  );
}

function Flash({ at }: { at: number }) {
  const frame = useCurrentFrame();
  if (frame < at || frame > at + 7) return null;
  const o = interpolate(frame, [at, at + 7], [0.9, 0], { easing: Easing.out(Easing.quad) });
  return <AbsoluteFill style={{ backgroundColor: "white", opacity: o }} />;
}

// a phone in a hand: slow few-pixel drift plus micro-jitter, slightly muted colour, a hair of softness.
// The 1.04 scale hides the edges the drift would reveal.
function phonePicture(frame: number, fps: number): CSSProperties {
  const t = frame / fps;
  const x = Math.sin(t * 0.9) * 5 + Math.sin(t * 2.3 + 1) * 2 + (noise(frame) - 0.5) * 1.2;
  const y = Math.cos(t * 0.7) * 4 + Math.sin(t * 1.9 + 2) * 2 + (noise(frame + 7) - 0.5) * 1.2;
  const r = Math.sin(t * 0.5) * 0.25;
  return {
    transform: `translate(${x}px, ${y}px) rotate(${r}deg) scale(1.04)`,
    filter: "contrast(0.94) saturate(0.88) brightness(1.03) blur(0.35px)",
  };
}

function Grain({ strength = 0.12 }: { strength?: number }) {
  const frame = useCurrentFrame();
  return (
    <AbsoluteFill style={{ opacity: strength, mixBlendMode: "overlay", pointerEvents: "none" }}>
      <svg width="100%" height="100%">
        <filter id="g">
          <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed={frame % 50} />
        </filter>
        <rect width="100%" height="100%" filter="url(#g)" />
      </svg>
    </AbsoluteFill>
  );
}

// ---- captions ---------------------------------------------------------------

const STROKE: CSSProperties = {
  color: "white",
  WebkitTextStroke: "10px black",
  paintOrder: "stroke fill",
  textShadow: "0 6px 18px rgba(0,0,0,0.45)",
};

function CaptionView({ c }: { c: Caption }) {
  if (c.style === "lyric") return <LyricCaption c={c} />;
  return <StickerCaption c={c} />;
}

// TikTok text sticker: white box, black bold text, pops in
function StickerCaption({ c }: { c: Caption }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const p = spring({ frame, fps, config: { damping: 12, stiffness: 220 } });
  const top = c.style === "hook" ? "17%" : "34%";
  return (
    <AbsoluteFill style={{ alignItems: "center" }}>
      <div
        style={{
          position: "absolute",
          top,
          maxWidth: "84%",
          transform: `scale(${interpolate(p, [0, 1], [0.6, 1])}) rotate(${c.style === "joke" ? -2 : 0}deg)`,
          opacity: interpolate(frame, [0, 3], [0, 1], { extrapolateRight: "clamp" }),
          textAlign: "center",
        }}
      >
        <span
          style={{
            background: "white",
            color: "#111",
            fontWeight: 800,
            fontSize: c.style === "joke" ? 104 : 62,
            lineHeight: 1.42,
            padding: "6px 22px",
            borderRadius: 14,
            boxDecorationBreak: "clone",
            WebkitBoxDecorationBreak: "clone",
          }}
        >
          {c.text}
        </span>
      </div>
    </AbsoluteFill>
  );
}

function spreadWords(c: Caption): Word[] {
  if (c.words?.length) return c.words;
  const parts = c.text.split(/\s+/).filter(Boolean);
  const total = parts.reduce((s, w) => s + w.length + 2, 0);
  const span = (c.end - c.start) * 0.85; // sung words finish before the line ends
  let t = c.start;
  return parts.map((w) => {
    const d = (span * (w.length + 2)) / total;
    const word = { text: w, start: t, end: t + d };
    t += d;
    return word;
  });
}

// lyric line: words pop in as they're sung, the current word in yellow
function LyricCaption({ c }: { c: Caption }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const now = c.start + frame / fps;
  const words = spreadWords(c);
  return (
    <AbsoluteFill style={{ alignItems: "center" }}>
      <div style={{ position: "absolute", top: "60%", width: "86%", textAlign: "center", lineHeight: 1.12 }}>
        {words.map((w, i) => {
          const shown = now >= w.start - 0.02;
          const active = now >= w.start && now < w.end + 0.08;
          const local = Math.round((now - w.start) * fps);
          const pop = shown ? spring({ frame: Math.max(0, local), fps, config: { damping: 11, stiffness: 260 } }) : 0;
          return (
            <span
              key={i}
              style={{
                ...STROKE,
                display: "inline-block",
                margin: "0 12px",
                fontSize: 84,
                fontWeight: 900,
                textTransform: "uppercase",
                color: active ? "#FFE14D" : "white",
                opacity: shown ? 1 : 0,
                transform: `scale(${interpolate(pop, [0, 1], [0.55, 1])}) translateY(${interpolate(pop, [0, 1], [18, 0])}px)`,
              }}
            >
              {w.text}
            </span>
          );
        })}
      </div>
    </AbsoluteFill>
  );
}

function EndCard({ title, artist }: { title: string; artist: string }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const p = spring({ frame, fps, config: { damping: 14 } });
  return (
    <AbsoluteFill style={{ alignItems: "center" }}>
      <div
        style={{
          position: "absolute",
          bottom: "10%",
          transform: `translateY(${interpolate(p, [0, 1], [60, 0])}px)`,
          opacity: p,
          background: "rgba(0,0,0,0.55)",
          borderRadius: 999,
          padding: "16px 34px",
          color: "white",
          fontSize: 40,
          fontWeight: 700,
        }}
      >
        ♫ {title} · {artist}
      </div>
    </AbsoluteFill>
  );
}
