# Speed Shorts Engine

Automated Python + FFmpeg + Remotion editing engine modeled on the CapCut workflow in *"How to Edit Viral iShowSpeed Shorts in CapCut"* (`4veS2sXMYrA`).

## Pipeline Architecture

1. **Ingest (`engine/downloader.py`)**: Uses `yt-dlp` with `--cookies`, `--js-runtimes node`, and `--remote-components ejs:github` (or local `.mp4`).
2. **Highlight & Payoff Detection (`engine/highlight_finder.py`)**: Combines YouTube's "Most Replayed" heatmap (when present) with audio RMS energy spikes and onset deltas to isolate top high-retention clips and their climax timestamp.
3. **Subject-Tracked 9:16 Framing (`engine/tracker.py`)**: Tracks the speaker/subject with OpenCV face detection + motion fallback, smooths `(x, y)` coordinates via bidirectional EMA, and builds a continuous FFmpeg crop trajectory.
4. **Word-Level Captions (`engine/captions.py`)**: Transcribes via `faster-whisper` (`word_timestamps=True`), color-codes emotion (`#FFFFFF` normal, `#00D4FF` action, `#D02B2B` hype/scream, `#FFE600` question), and writes glowing, pop-scaled `.ass` subtitles.
5. **FFmpeg Viral Render (`engine/renderer_ffmpeg.py`)**: Outputs `1080x1920 @ 60fps` MP4 with:
   - Beat-synced Yellow/Red/Green opacity-pulsed color flashes
   - `0.2x` slow-motion climax payoff with desaturated Berlin-style grade, motion blur/trail, and camera shake
   - Crisp skull (`skull.png`) + red glowing payoff title
   - Beat-synced SFX (`whoosh`, `boom`, `ding`) + optional BGM mixed at `-9.5 dB` (ducked during buildup, boosted on climax)
6. **Remotion Studio (`remotion/`)**: Mirrors the generated timeline into `remotion/public/timeline.json` and `clip.mp4` for frame-by-frame inspection or React-based rendering.

## Usage

```bash
# Run on any YouTube video (uses cookies.txt in project root)
.venv/bin/python -m engine.pipeline "https://www.youtube.com/watch?v=VIDEO_ID" --top-n 3

# Run on a local video file with custom phonk BGM
.venv/bin/python -m engine.pipeline /path/to/stream.mp4 --bgm assets/bgm/phonk.mp3 --top-n 3

# Inspect/tweak frame-by-frame in Remotion Studio
PATH="/tools/node/bin:$PATH" npx remotion studio
```

## Optional Assets
- `assets/fonts/LEMONMILK-Bold.otf`: Drop in Lemon Milk Bold font (automatically picked up by both FFmpeg `libass` and Remotion).
- `assets/sfx/`: Drop custom `whoosh.*`, `boom.*`, or `ding.*` files (otherwise synthesized WAVs are auto-generated).
- `assets/bgm/`: Drop background phonk/hype MP3/WAV track.
