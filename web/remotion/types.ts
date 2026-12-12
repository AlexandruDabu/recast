// Props for the UgcEdit composition: the edit layer of Create (CONTRACT §8.1).
// Every `src` is a path relative to the render's --public-dir (the backend passes its render folder).

export type Shot = {
  src: string;
  at: number; // seconds on the output timeline
  dur: number; // seconds
  kind?: "video" | "image"; // default video
  trimStart?: number; // seconds into the source
  rate?: number; // playback rate, default 1 (never slow motion for UGC)
  move?: "none" | "push" | "punch-in" | "handheld"; // camera move applied in post
  volume?: number; // shot's own sound, default 0 (the mix is in `audio`)
};

export type Word = { text: string; start: number; end: number };

export type Caption = {
  text: string;
  start: number;
  end: number;
  style: "hook" | "lyric" | "joke";
  words?: Word[]; // lyric timing per word; spread by length when missing
};

export type Drop = {
  t: number; // the beat the edit hits, seconds
  flash?: boolean; // white flash, default true
  shake?: boolean; // camera shake, default true
  punch?: number; // zoom punch on the drop, e.g. 1.12; default 1.1
};

export type UgcEditProps = {
  width?: number; // default 1080
  height?: number; // default 1920
  fps?: number; // default 30
  duration: number; // seconds
  audio?: { src: string; volume?: number };
  shots: Shot[];
  captions: Caption[];
  drop?: Drop;
  grain?: boolean; // light film grain over everything, default false
  // "phone": makes AI footage read as a phone clip: muted colour/contrast, sensor grain,
  // a slight handheld wobble on every shot and a touch of softness. Default "clean".
  look?: "clean" | "phone";
  endCard?: { title: string; artist: string; start: number };
};
