import React from "react";
import {
  AbsoluteFill,
  interpolate,
  OffthreadVideo,
  Sequence,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export interface CaptionItem {
  start: number;
  end: number;
  text: string;
  color: string;
  role: string;
}

export interface BeatCue {
  rel_sec: number;
  flash_color: string;
  color_hex: string;
  sfx: string;
}

export interface SpeedTimelineProps {
  videoSrc: string;
  duration_sec: number;
  payoff_rel_sec: number;
  slowmo_out_dur_sec: number;
  fps: number;
  width: number;
  height: number;
  captions: CaptionItem[];
  beat_cues: BeatCue[];
  payoff_text: string;
}

export const SpeedShort: React.FC<SpeedTimelineProps> = ({
  videoSrc,
  payoff_rel_sec,
  captions,
  beat_cues,
  payoff_text,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const timeSec = frame / fps;
  const payoffFrame = Math.round(payoff_rel_sec * fps);
  const inPayoff = frame >= payoffFrame;

  // Stacked Shake approximation (Speed ~33, Strength ~18px) during slow-mo payoff
  const shakeX = inPayoff ? Math.sin(timeSec * 42) * Math.cos(timeSec * 19) * 16 : 0;
  const shakeY = inPayoff ? Math.cos(timeSec * 37) * 14 : 0;
  const payoffFilter = inPayoff
    ? "saturate(0.38) contrast(1.18) brightness(0.96) blur(2.2px)"
    : "none";

  // Slow continuous scale-up across compound caption track
  const captionCompoundScale = interpolate(frame, [0, durationInFrames], [1.0, 1.09], {
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{ backgroundColor: "#000", overflow: "hidden" }}>
      <AbsoluteFill
        style={{
          transform: `translate(${shakeX}px, ${shakeY}px) scale(${inPayoff ? 1.05 : 1.0})`,
          filter: payoffFilter,
        }}
      >
        {!inPayoff ? (
          <OffthreadVideo src={staticFile(videoSrc)} />
        ) : (
          <Sequence from={payoffFrame}>
            <OffthreadVideo
              src={staticFile(videoSrc)}
              startFrom={payoffFrame}
              playbackRate={0.2}
              muted
            />
          </Sequence>
        )}
      </AbsoluteFill>

      {/* Color-flash overlays synced to beat cues */}
      {beat_cues.map((cue, idx) => {
        const startF = Math.round(cue.rel_sec * fps);
        const durF = Math.round(0.32 * fps);
        if (frame < startF || frame > startF + durF) return null;
        const opacity = interpolate(frame, [startF, startF + 3, startF + durF], [0.05, 0.36, 0.0], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        });
        return (
          <AbsoluteFill
            key={idx}
            style={{ backgroundColor: cue.color_hex, opacity, pointerEvents: "none" }}
          />
        );
      })}

      {/* Dynamic glowing Lemon-Milk-style captions */}
      <AbsoluteFill
        style={{
          justifyContent: "center",
          alignItems: "center",
          transform: `scale(${captionCompoundScale})`,
          pointerEvents: "none",
        }}
      >
        {!inPayoff &&
          captions.map((cap, idx) => {
            const sF = Math.round(cap.start * fps);
            const eF = Math.round(cap.end * fps);
            if (frame < sF || frame > eF) return null;
            const pop = interpolate(frame, [sF, sF + 6], [0.9, 1.06], {
              extrapolateRight: "clamp",
            });
            const alpha = interpolate(frame, [sF, sF + 3, eF - 3, eF], [0, 1, 1, 0], {
              extrapolateLeft: "clamp",
              extrapolateRight: "clamp",
            });
            return (
              <div
                key={idx}
                style={{
                  fontFamily: "Poppins, Montserrat, Liberation Sans, sans-serif",
                  fontWeight: 900,
                  fontStyle: "italic",
                  fontSize: 74,
                  letterSpacing: 2.4,
                  textTransform: "uppercase",
                  textAlign: "center",
                  padding: "0 48px",
                  color: cap.color,
                  opacity: alpha,
                  transform: `scale(${pop})`,
                  textShadow: `0 6px 22px rgba(0,0,0,0.95), 0 0 18px ${cap.color}, 0 0 38px ${cap.color}cc`,
                }}
              >
                {cap.text}
              </div>
            );
          })}

        {inPayoff && (
          <div style={{ textAlign: "center", padding: "0 40px" }}>
            <div style={{ fontSize: 150, lineHeight: 1.0, filter: "drop-shadow(0 8px 18px rgba(0,0,0,0.85))" }}>
              💀
            </div>
            <div
              style={{
                marginTop: 12,
                fontFamily: "LEMON MILK, Liberation Sans, sans-serif",
                fontWeight: 900,
                fontSize: 68,
                color: "#D02B2B",
                textTransform: "uppercase",
                textShadow: "0 6px 16px rgba(0,0,0,0.95), 0 0 28px rgba(255,30,30,0.9)",
              }}
            >
              {payoff_text}
            </div>
          </div>
        )}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
