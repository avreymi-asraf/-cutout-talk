# Cutout Talk — Illustrated Conversation Video Pipeline

A deterministic, modular repository for turning raw group conversation audio recordings and bilingual (Hebrew/English) `.srt` transcripts into short, funny `9:16` (`1080x1920`) vertical illustrated videos in a strict minimalist paper-cutout sketchbook style.

- **Visual rules (single source of truth):** [`prompts/style_contract.md`](prompts/style_contract.md)
- **Agent & workflow manual:** [`AGENTS.md`](AGENTS.md)

---

## Prerequisites

- **Python 3.11+**
- **FFmpeg** on `PATH` (`ffmpeg` with `libx264`, `aac`, and `libass` subtitle filter support)
  - Ubuntu/Debian: `sudo apt-get install ffmpeg`
  - macOS: `brew install ffmpeg`
- **Optional API keys** (only required for remote image generation in Stage 3 or AI I2V in Stage 4 — Stage 4 `local-cutout` mode runs **100% offline** with zero paid APIs):
  ```bash
  cp .env.example .env
  ```

### Install Python Dependencies

```bash
pip install -e .
# or with uv:
uv pip install -e .
```

---

## Repository Layout

```text
.
├── AGENTS.md                        # 5-stage operating manual, checkpoints, and invariants
├── pyproject.toml                   # Python 3.11+ project config and dependencies
├── .env.example                     # Optional API keys (GEMINI, OPENAI, KLING, RUNWAY)
├── .agents/skills/                  # Installed project-local agent skills
├── prompts/
│   ├── style_contract.md            # Single source of truth for positive & negative visual rules
│   ├── 01_clip_selector.md          # Stage 1 clip selection & storyboard JSON prompt
│   ├── 02_keyframe_image.md         # Stage 3 parameterized keyframe prompt template
│   ├── 03_i2v_animation.md          # Stage 4 stop-motion I2V prompt template
│   └── 04_subtitle_formatting.md    # Stage 5 bilingual Hebrew/English RTL-safe subtitle rules
├── tools/
│   ├── validate_pipeline.py         # Validate storyboard schema, timestamps, speakers, and assets
│   ├── slice_media.py               # Slice master audio (FFmpeg) & re-zero bilingual SRT
│   ├── prep_face_cutout.py          # Add thin jagged solid-white paper border (zero shadow)
│   ├── render_prompt.py             # Compile storyboard + style_contract.md into exact prompts
│   ├── generate_frame.py            # Pluggable image gen runner (+ offline --dry-run packets)
│   ├── animate_beat.py              # Offline 8fps local-cutout puppet mode + AI I2V wrapper
│   └── assemble_clip.py             # FFmpeg beat concat + audio sync + RTL-safe ASS subtitles
└── assets/
    ├── base/                        # Static paper canvas, processed faces, headless bodies, props
    ├── audio/                       # raw/ master media + clips/ sliced per-clip WAV & SRT
    ├── storyboards/                 # <clip_id>.storyboard.json manifests
    ├── frames/                      # Versioned static keyframes (<clip_id>/beat_01_v1.png)
    ├── video_beats/                 # Animated beat MP4 segments (<clip_id>/beat_01.mp4)
    └── exports/                     # Final versioned 1080x1920 exports (<clip_id>_v1.mp4)
```

---

## Quickstart (Test Immediately with the Example Storyboard)

1. **Validate the bundled 2-beat example storyboard:**
   ```bash
   python -m tools.validate_pipeline assets/storyboards/example_tiny_bed.storyboard.json
   ```
2. **Compile prompts with `prompts/style_contract.md`:**
   ```bash
   python -m tools.render_prompt assets/storyboards/example_tiny_bed.storyboard.json
   ```
3. **Preview every downstream stage offline with `--dry-run`:**
   ```bash
   python -m tools.slice_media assets/storyboards/example_tiny_bed.storyboard.json --dry-run
   python -m tools.generate_frame assets/storyboards/example_tiny_bed.storyboard.json --dry-run
   python -m tools.animate_beat assets/storyboards/example_tiny_bed.storyboard.json --beat beat_01 --mode local-cutout --dry-run
   python -m tools.animate_beat assets/storyboards/example_tiny_bed.storyboard.json --beat beat_02 --mode i2v --dry-run
   python -m tools.assemble_clip assets/storyboards/example_tiny_bed.storyboard.json --dry-run
   ```

---

## Running Your First Real Clip

1. Drop your raw audio and bilingual `.srt` into `assets/audio/raw/`.
2. Create `assets/storyboards/<clip_id>.storyboard.json` (following `prompts/01_clip_selector.md` and `assets/storyboards/example_tiny_bed.storyboard.json`) and validate:
   ```bash
   python -m tools.validate_pipeline assets/storyboards/<clip_id>.storyboard.json
   ```
3. Prepare speaker face cutouts (transparent PNG -> shadow-free jagged white paper border):
   ```bash
   python -m tools.prep_face_cutout raw_speaker_neutral.png -o assets/base/faces/<speaker>_neutral.png
   ```
4. Slice clip audio + re-zeroed SRT, then verify all referenced assets exist:
   ```bash
   python -m tools.slice_media assets/storyboards/<clip_id>.storyboard.json
   python -m tools.validate_pipeline assets/storyboards/<clip_id>.storyboard.json --strict-assets
   ```
5. Generate keyframes and review them against `prompts/style_contract.md`:
   ```bash
   python -m tools.generate_frame assets/storyboards/<clip_id>.storyboard.json --provider gemini
   ```
6. Animate each beat (offline `local-cutout` for dialogue beats, optional `i2v` for physical gags):
   ```bash
   python -m tools.animate_beat assets/storyboards/<clip_id>.storyboard.json --beat beat_01 --mode local-cutout
   python -m tools.animate_beat assets/storyboards/<clip_id>.storyboard.json --beat beat_02 --mode local-cutout
   ```
7. Assemble the final 9:16 video with burned bilingual RTL/LTR subtitles:
   ```bash
   python -m tools.assemble_clip assets/storyboards/<clip_id>.storyboard.json
   ```
