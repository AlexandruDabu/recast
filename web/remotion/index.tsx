import { Composition, registerRoot } from "remotion";
import type { UgcEditProps } from "./types";
import { UgcEdit } from "./UgcEdit";

const sample: UgcEditProps = {
  duration: 4,
  shots: [],
  captions: [
    { text: "POV: tata când aude refrenul", start: 0, end: 4, style: "hook" },
    { text: "Să dai petrecere-n sufletul meu", start: 1, end: 4, style: "lyric" },
  ],
  drop: { t: 1 },
};

function Root() {
  return (
    <Composition
      id="UgcEdit"
      component={UgcEdit}
      defaultProps={sample}
      fps={30}
      width={1080}
      height={1920}
      durationInFrames={120}
      calculateMetadata={({ props }) => {
        const fps = props.fps ?? 30;
        return {
          fps,
          width: props.width ?? 1080,
          height: props.height ?? 1920,
          durationInFrames: Math.max(1, Math.round(props.duration * fps)),
        };
      }}
    />
  );
}

registerRoot(Root);
