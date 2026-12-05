<!--
Operating manual for AI agents working in the `cutout-talk` repository.
Defines the system's purpose, shared vocabulary, 5-stage human-in-the-loop
video pipeline, and non-negotiable visual and operational invariants.
-->

# AGENTS.md — Cutout Talk Operating Manual

## Purpose & Aesthetic Picture

This repository turns raw group conversation recordings and bilingual (Hebrew/English) `.srt` transcripts into short, funny `9:16` vertical (`1080x1920`) illustrated videos in a **strict minimalist paper-cutout sketchbook style**.

The visual restraint *is* the comedy: real photographic human faces perched on crudely sketched black fine-liner stick bodies wearing flat olive-green t-shirts over completely blank off-white sketchbook paper, animated in choppy 6–8 fps stop-motion. Anything glossy, shaded, colorful, oversized (bobblehead), or decorated with motion lines/arrows destroys the deadpan sketchbook illusion.

- **Single Source of Truth for Visual Rules:** Always read [`prompts/style_contract.md`](prompts/style_contract.md) before writing, modifying, or reviewing any visual prompt, keyframe, or face cutout. Never duplicate or drift from its rules.
- **Installed Agent Skills:** Project-local skills live in `.agents/skills/` (`audit-agent-context`, `code-as-tools`, `coding-principles`, `grow-autonomy`, `scripts`). Follow `coding-principles` and `code-as-tools` when extending `tools/` (every tool exposes clean, importable Python functions plus a thin CLI, and keeps naming uniform across docs and code).

## Shared Vocabulary (One Concept, One Name)

- **`clip_id`**: Snake-case slug for one 15–45s comedy segment (e.g. `example_tiny_bed`). Used identically across storyboard, sliced audio/SRT, frame folder, video beat folder, and final export.
- **`storyboard`**: `assets/storyboards/<clip_id>.storyboard.json` — the deterministic manifest defining clip start/end, speakers, canvas, and ordered beats.
- **`beat`**: One contiguous visual setup (`beat_01`, `beat_02`, ...) inside a storyboard, with clip-relative timestamps, an `active_speaker`, `keyframe_mode` (`headless-body` or `full-scene`), and `animation_mode` (`local-cutout` or `i2v`).
- **`local-cutout`**: Offline, zero-API 2D puppet animation (`tools/animate_beat.py --mode local-cutout`) that bobs/tilts the active speaker's cutout face PNG at 8 fps driven by the beat's WAV audio RMS envelope. Default for dialogue-heavy beats.
- **`i2v`**: AI Image-to-Video animation (`tools/animate_beat.py --mode i2v`) used selectively for physical prop gags (e.g. sliding a door under a mattress).
- **`versioned output`**: `_v1`, `_v2`, ... suffixes automatically created for frames and exports so approved work is never silently overwritten.

## Non-Negotiable Operational Rules

1. **Always read [`prompts/style_contract.md`](prompts/style_contract.md) first** before authoring or editing any visual prompt or reviewing generated frames.
2. **Never silently overwrite approved frames or exports.** Always write versioned outputs (`_v1`, `_v2`, ...) — every generator and assembler defaults to auto-versioning and only overwrites when `--overwrite` is explicitly requested.
3. **Every tool in `tools/` must support `--help` and `--dry-run`** and expose importable Python functions (no business logic trapped inside CLI entry points).
4. **Never commit secrets or real API keys.** Read optional API keys (`GEMINI_API_KEY`, `OPENAI_API_KEY`, `KLING_API_KEY`, `RUNWAY_API_KEY`) only from environment variables or `.env` (see `.env.example`).
5. **Respect human-in-the-loop checkpoints.** Do not jump past Stage 1 (clip approval) or Stage 3 (visual review of keyframes) when producing a real clip unless the user explicitly asks for an unattended batch run.

---

## The 5-Stage Pipeline

### Stage 1 — Storyboarding
- **Inputs:** Raw conversation audio and bilingual master `.srt` in `assets/audio/raw/`.
- **Action:** Read the master `.srt` using [`prompts/01_clip_selector.md`](prompts/01_clip_selector.md), propose punchy 15–45s comedy segments, and save approved clips as `assets/storyboards/<clip_id>.storyboard.json`.
- **Verify:**
  ```bash
  python -m tools.validate_pipeline assets/storyboards/<clip_id>.storyboard.json
  ```
- **Checkpoint:** Confirm the proposed clip boundaries, beat splits, poses, and props with the user before spending media/API time.

### Stage 2 — Media & Base Asset Prep
- **Action:** Slice clip audio (mono 44.1 kHz PCM `.wav`) and re-zeroed UTF-8 bilingual `.srt` into `assets/audio/clips/`:
  ```bash
  python -m tools.slice_media assets/storyboards/<clip_id>.storyboard.json --dry-run
  python -m tools.slice_media assets/storyboards/<clip_id>.storyboard.json
  ```
- **Face Cutouts:** Verify every referenced speaker face exists in `assets/base/faces/`. If raw transparent face PNGs are provided, add the thin slightly jagged solid-white `#FFFFFF` paper border (zero shadow) via:
  ```bash
  python -m tools.prep_face_cutout <raw_face.png> -o assets/base/faces/<speaker_id>_<expression>.png
  ```
- **Gate:** Re-validate with `--strict-assets` to confirm all referenced files exist on disk:
  ```bash
  python -m tools.validate_pipeline assets/storyboards/<clip_id>.storyboard.json --strict-assets
  ```

### Stage 3 — Keyframe Generation (Visual Review Checkpoint)
- **Action:** Compile exact prompts from [`prompts/style_contract.md`](prompts/style_contract.md) + [`prompts/02_keyframe_image.md`](prompts/02_keyframe_image.md):
  ```bash
  python -m tools.render_prompt assets/storyboards/<clip_id>.storyboard.json
  ```
  Generate versioned keyframes into `assets/frames/<clip_id>/<beat_id>_v1.png` (preview packets first with `--dry-run`):
  ```bash
  python -m tools.generate_frame assets/storyboards/<clip_id>.storyboard.json --dry-run
  python -m tools.generate_frame assets/storyboards/<clip_id>.storyboard.json --provider gemini
  ```
- **STOP — Mandatory Visual Review:** Inspect every generated frame against [`prompts/style_contract.md`](prompts/style_contract.md) before proceeding:
  - Proportional, moderate cutout head size (~1:2 to 1:2.5 head-to-body ratio — NOT giant bobbleheads)
  - ZERO drop shadows, soft shadows, or gray halos around cutout faces or white paper borders
  - NO motion lines, arrows, squiggles, or highlighter marks
  - NO extra colors anywhere beyond flat olive-green t-shirts and natural photographic faces
  - Clean blank off-white bottom 20% safe zone for bilingual subtitles

### Stage 4 — Beat Animation
- **Dialogue-heavy beats (default, 100% offline):** Sync stiff 8 fps cardboard-puppet head bob/tilt directly to the sliced clip WAV audio RMS envelope:
  ```bash
  python -m tools.animate_beat assets/storyboards/<clip_id>.storyboard.json --beat beat_01 --mode local-cutout
  ```
- **Physical gag beats (optional):** Use AI Image-to-Video with [`prompts/03_i2v_animation.md`](prompts/03_i2v_animation.md) enforcing 8 fps stop-motion and rigid cutout faces:
  ```bash
  python -m tools.animate_beat assets/storyboards/<clip_id>.storyboard.json --beat beat_02 --mode i2v --provider kling --dry-run
  python -m tools.animate_beat assets/storyboards/<clip_id>.storyboard.json --beat beat_02 --mode i2v --provider kling
  ```
- **Outputs:** Saved to `assets/video_beats/<clip_id>/<beat_id>.mp4` (auto-versioned if re-run without `--overwrite`).

### Stage 5 — Final Assembly
- **Action:** Concatenate animated beats in storyboard order, sync original sliced clip audio, enforce `1080x1920`, convert bilingual Hebrew/English `.srt` to RTL-safe `.ass` (`prompts/04_subtitle_formatting.md`), and render H.264/AAC export to `assets/exports/<clip_id>_v1.mp4`:
  ```bash
  python -m tools.assemble_clip assets/storyboards/<clip_id>.storyboard.json --dry-run
  python -m tools.assemble_clip assets/storyboards/<clip_id>.storyboard.json
  ```
- **Verify:** Watch the exported `.mp4` to confirm beat sync, choppy 8 fps cadence, crisp Hebrew/English RTL punctuation, and lower safe-zone subtitle placement.
