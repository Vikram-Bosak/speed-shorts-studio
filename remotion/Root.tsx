import React from "react";
import { Composition, staticFile } from "remotion";
import { SpeedShort, SpeedTimelineProps } from "./SpeedShort";

const defaultTimeline: SpeedTimelineProps = {
  videoSrc: "clip.mp4",
  duration_sec: 15,
  payoff_rel_sec: 11,
  slowmo_out_dur_sec: 4,
  fps: 60,
  width: 1080,
  height: 1920,
  captions: [
    { start: 0.4, end: 2.0, text: "HEY SPEED!", color: "#D02B2B", role: "hype" },
    { start: 2.2, end: 4.5, text: "*KID DOES BACKFLIP*", color: "#00D4FF", role: "action" },
  ],
  beat_cues: [
    { rel_sec: 0.5, flash_color: "yellow", color_hex: "#FFE600", sfx: "whoosh" },
    { rel_sec: 5.0, flash_color: "red", color_hex: "#D02B2B", sfx: "boom" },
    { rel_sec: 9.0, flash_color: "green", color_hex: "#39FF14", sfx: "ding" },
  ],
  payoff_text: "*BRO GOT HUMBLED*",
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="SpeedShort"
      component={SpeedShort}
      durationInFrames={900}
      fps={60}
      width={1080}
      height={1920}
      defaultProps={defaultTimeline}
      calculateMetadata={async ({ props }) => {
        try {
          const res = await fetch(staticFile("timeline.json"));
          if (res.ok) {
            const loaded = (await res.json()) as SpeedTimelineProps;
            return {
              durationInFrames: Math.max(60, Math.round(loaded.duration_sec * loaded.fps)),
              fps: loaded.fps || 60,
              width: loaded.width || 1080,
              height: loaded.height || 1920,
              props: loaded,
            };
          }
        } catch {
          // Fallback to defaultTimeline when timeline.json is not yet generated
        }
        return {
          durationInFrames: Math.round(props.duration_sec * props.fps),
          fps: props.fps,
          width: props.width,
          height: props.height,
        };
      }}
    />
  );
};
