<!--
Stage 5 subtitle styling and bilingual Hebrew/English RTL-safe formatting rules.
Implemented programmatically in `tools/assemble_clip.py` when converting per-clip
UTF-8 `.srt` files into styled `.ass` subtitles burned onto 1080x1920 exports.
-->

# Stage 5 — Bilingual Hebrew/English Subtitle Formatting

## Goals

Subtitles must stay effortlessly readable on 9:16 mobile screens without clashing with the minimalist sketchbook collage aesthetic or covering the characters.

## Typography & Visual Restraint

- **Font:** Clean, bold sans-serif with complete Hebrew and Latin glyph coverage (default: `Arial`; Linux/CI fallback: `DejaVu Sans` or `Noto Sans Hebrew`).
- **Color & Contrast:** Crisp solid white text (`&H00FFFFFF`) with a thin, solid dark charcoal/black outline (`&H001A1A1A`, `Outline=3`, `BorderStyle=1`) and **zero drop shadow** (`Shadow=0`) to stay consistent with the flat shadow-free visual contract.
- **No colored highlight boxes or karaoke animations** — keep styling quiet and readable.

## Safe-Zone Placement (1080x1920, 9:16)

- **Alignment:** Bottom-center (`Alignment=2`).
- **Margins:** `MarginL=80`, `MarginR=80`, `MarginV=210` (places text cleanly in the lower blank paper band above Reels/Shorts/TikTok bottom UI chrome and below the illustrated characters).
- **Line wrapping:** Target max 2 lines per cue, ~28–36 characters per line.

## Bilingual Hebrew/English RTL & Bidi Rules

libass / FFmpeg renders mixed Hebrew + English lines cleanly when directional metadata is explicit:

1. **Detect Hebrew per line:** Any line containing Hebrew codepoints (`U+0590`–`U+05FF`) is treated as RTL.
2. **Wrap RTL lines explicitly:** Prefix with Right-to-Left Embedding (`\u202B`) and suffix with Pop Directional Formatting (`\u202C`).
3. **Protect trailing punctuation:** When an RTL line ends with neutral punctuation (`.`, `?`, `!`, `,`, `:`, `"`), append a Right-to-Left Mark (`\u200F`) inside the RTL span so punctuation stays on the visual left end of the Hebrew sentence instead of jumping to the right.
4. **Pure English lines:** Leave untouched in natural LTR flow.
5. **Encoding:** Always save `.srt` and `.ass` in UTF-8 (no legacy Windows-1255).
