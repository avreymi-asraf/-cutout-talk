<!--
Stage 1 prompt template for selecting punchy 15–45s comedy segments from a raw
bilingual (Hebrew/English) master SRT transcript and emitting a validated
storyboard JSON in `assets/storyboards/<clip_id>.storyboard.json`.
-->

# Stage 1 — Clip Selector & Storyboard Generator

## Goal

Read a raw master bilingual (Hebrew/English) `.srt` transcript from `assets/audio/raw/` and identify 2–4 self-contained, high-comedy moments (15–45 seconds each) that translate cleanly into minimal paper-cutout visual gags.

Before proposing scenes or props, read [`prompts/style_contract.md`](style_contract.md) so every proposed visual gag respects the minimalist black-ink + olive-green t-shirt + cutout-face style.

## Selection Criteria

Pick segments that have:
- **A crisp comedic premise or escalation** that lands within 15–45 seconds without needing outside context.
- **Concrete physical imagery** (objects, rooms, postures, absurd comparisons) that can be drawn with 1–3 simple black fine-liner ink props on blank paper.
- **Clear speaker turns** so the active speaker's cutout head bobbing carries the rhythm.
- **Minimal overlapping cross-talk** during the punchline.

Avoid segments that rely on dense background crowds, visual realism, color-based jokes (remember: NO colors except olive-green t-shirts and real cutout faces), or rapid multi-second montage cuts.

## Beat Design Rules

- Split each clip into **2–5 beats** (typically 4–12 seconds per beat), aligned to natural comedic pivots (setup → escalation → punchline).
- Beat timestamps are **clip-relative** (`00:00:00.000` to clip duration) and must be contiguous with no overlaps.
- Choose `animation_mode` per beat:
  - `local-cutout` (default): for dialogue-heavy beats where comedic timing with spoken audio matters most (stiff 8 fps cutout head bob synced to audio RMS).
  - `i2v`: only for beats where a drawn prop or stick body performs a specific physical gag (e.g., sliding a door under a bed, dropping an object).
- Choose `keyframe_mode` per beat:
  - `headless-body`: recommended when animating via `local-cutout` so `tools/animate_beat.py` composites and animates the crisp cutout face PNGs deterministically over the body.
  - `full-scene`: generates the complete frame with photographic face references in place (recommended for `i2v` beats or visual review mockups).
- Reserve the lower ~20% of the `1080x1920` vertical canvas (`y > 1520`) as clean empty paper for bilingual subtitles.

## Required Output Schema (`assets/storyboards/<clip_id>.storyboard.json`)

Emit valid JSON matching this exact structure (then verify with `python -m tools.validate_pipeline assets/storyboards/<clip_id>.storyboard.json`):

```json
{
  "clip_id": "<snake_case_slug>",
  "title": "<Short human title>",
  "language": "he-en",
  "source_audio": "assets/audio/raw/<master_audio>.wav",
  "source_srt": "assets/audio/raw/<master_transcript>.srt",
  "canvas": {
    "width": 1080,
    "height": 1920,
    "fps": 8,
    "paper": "assets/base/paper/sketchbook_offwhite_1080x1920.png"
  },
  "start": "HH:MM:SS.mmm",
  "end": "HH:MM:SS.mmm",
  "speakers": [
    {
      "speaker_id": "<snake_case_speaker>",
      "display_name": "<Display Name>",
      "default_face": "assets/base/faces/<speaker>_neutral.png",
      "expressions": {
        "neutral": "assets/base/faces/<speaker>_neutral.png",
        "shocked": "assets/base/faces/<speaker>_shocked.png"
      }
    }
  ],
  "beats": [
    {
      "beat_id": "beat_01",
      "start": "00:00:00.000",
      "end": "00:00:08.500",
      "active_speaker": "<speaker_id or none>",
      "animation_mode": "local-cutout",
      "keyframe_mode": "headless-body",
      "scene_description": "<Concise visual layout on blank off-white paper>",
      "dialogue_summary": "<Brief English/Hebrew summary of what is said in this beat>",
      "characters": [
        {
          "speaker_id": "<speaker_id>",
          "expression": "neutral",
          "pose": "<Stick-figure body posture in flat olive-green t-shirt>",
          "body_asset": "assets/base/bodies/<optional_reusable_body>.png",
          "head_anchor": {
            "x": 540,
            "y": 640,
            "scale": 0.24,
            "pivot_y": 0.85
          }
        }
      ],
      "props": [
        "<Simple black fine-liner ink prop with zero fill color>"
      ],
      "camera_notes": "Static locked-off flat paper view; keep lower 20% empty for subtitles."
    }
  ]
}
```
