"""Stage 5 FFmpeg assembler: stitches beats, syncs clip audio, burns bilingual RTL/LTR subtitles.

Converts re-zeroed UTF-8 Hebrew/English `.srt` files into explicit RTL-safe `.ass`
subtitles positioned cleanly in the 9:16 lower safe zone (`prompts/04_subtitle_formatting.md`),
enforces `1080x1920`, mixes original clip audio, and writes versioned H.264/AAC `.mp4`
exports to `assets/exports/<clip_id>_v<N>.mp4`.

Usage:
    python -m tools.assemble_clip assets/storyboards/example_tiny_bed.storyboard.json --dry-run
    python -m tools.assemble_clip assets/storyboards/example_tiny_bed.storyboard.json
    python -m tools.assemble_clip assets/storyboards/example_tiny_bed.storyboard.json --font "DejaVu Sans"
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from tools import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    PAPER_HEX,
    REPO_ROOT,
    find_latest_versioned_path,
    load_storyboard,
    next_versioned_path,
    require_ffmpeg,
)
from tools.slice_media import parse_srt

_HEBREW_RE = re.compile(r"[\u0590-\u05FF]")
_TRAILING_NEUTRAL_PUNCT_RE = re.compile(r'([.!?,:;"\')\]-]+)$')


def format_ass_timestamp(seconds: float) -> str:
    """Format seconds into ASS timestamp `H:MM:SS.cs` (centiseconds)."""
    if seconds < 0:
        seconds = 0.0
    total_cs = int(round(seconds * 100))
    hours, rem = divmod(total_cs, 360_000)
    minutes, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def apply_bidi_line(line: str) -> str:
    """Apply explicit Unicode RTL embedding and trailing-punctuation RLM for Hebrew lines.

    Pure English/Latin lines pass through untouched in natural LTR order.
    Hebrew and mixed Hebrew/English lines are wrapped in RLE (`\\u202B`) ... PDF (`\\u202C`)
    with an RLM (`\\u200F`) protecting trailing punctuation so `?`, `!`, and `.` stay on the
    visual left end in libass / FFmpeg.
    """
    cleaned = line.replace("{", "(").replace("}", ")").strip()
    if not cleaned:
        return ""
    if not _HEBREW_RE.search(cleaned):
        return cleaned
    if _TRAILING_NEUTRAL_PUNCT_RE.search(cleaned):
        cleaned = cleaned + "\u200F"
    return f"\u202B{cleaned}\u202C"


def srt_to_ass(
    srt_path: str | Path,
    ass_path: str | Path,
    *,
    width: int = CANVAS_WIDTH,
    height: int = CANVAS_HEIGHT,
    font_name: str = "Arial",
    font_size: int = 58,
    margin_v: int = 210,
    margin_h: int = 80,
) -> Path:
    """Convert a UTF-8 bilingual `.srt` file into a styled, RTL-safe `.ass` subtitle file.

    Parameters:
        srt_path: Input UTF-8 `.srt` path (re-zeroed for the clip).
        ass_path: Output `.ass` path.
        width: Target video width in pixels (default 1080).
        height: Target video height in pixels (default 1920).
        font_name: Bold sans-serif font with Hebrew + Latin glyphs (e.g. `Arial`, `DejaVu Sans`).
        font_size: Subtitle font size in PlayRes pixels (default 58).
        margin_v: Bottom safe-zone margin in pixels so subtitles never cover characters (default 210).
        margin_h: Left/right margin in pixels (default 80).

    Returns:
        Path to the written `.ass` file.
    """
    src = Path(srt_path)
    if not src.is_file():
        raise FileNotFoundError(f"Clip SRT subtitle file not found: {src}")

    entries = parse_srt(src.read_text(encoding="utf-8"))
    header = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            f"PlayResX: {width}",
            f"PlayResY: {height}",
            "ScaledBorderAndShadow: yes",
            "WrapStyle: 2",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            (
                f"Style: Default,{font_name},{font_size},&H00FFFFFF,&H00FFFFFF,&H001A1A1A,&H00000000,"
                f"-1,0,0,0,100,100,0,0,1,3,0,2,{margin_h},{margin_h},{margin_v},1"
            ),
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )

    dialogue_lines: list[str] = []
    for entry in entries:
        start_ass = format_ass_timestamp(entry["start"])
        end_ass = format_ass_timestamp(entry["end"])
        bidi_lines = [apply_bidi_line(line) for line in entry["lines"]]
        text = r"\N".join(part for part in bidi_lines if part)
        if text:
            dialogue_lines.append(f"Dialogue: 0,{start_ass},{end_ass},Default,,0,0,0,,{text}")

    dest = Path(ass_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(header + "\n" + "\n".join(dialogue_lines) + "\n", encoding="utf-8")
    return dest


def _escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape path characters for FFmpeg filtergraph `ass='...'` arguments."""
    return str(path.resolve()).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def assemble_clip(
    storyboard_path: str | Path,
    *,
    beats_dir: str | Path | None = None,
    audio_path: str | Path | None = None,
    srt_path: str | Path | None = None,
    out_path: str | Path | None = None,
    font_name: str = "Arial",
    overwrite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Concatenate animated beat MP4s, sync clip audio, enforce 1080x1920, and burn ASS subtitles.

    Parameters:
        storyboard_path: Path to `<clip_id>.storyboard.json`.
        beats_dir: Directory containing beat MP4s (defaults to `assets/video_beats/<clip_id>`).
        audio_path: Sliced clip audio path (defaults to `assets/audio/clips/<clip_id>.wav`).
        srt_path: Sliced clip SRT path (defaults to `assets/audio/clips/<clip_id>.srt`).
        out_path: Export MP4 path (defaults to versioned `assets/exports/<clip_id>_v<N>.mp4`).
        font_name: Subtitle font family with Hebrew + Latin support (default `Arial`).
        overwrite: Allow replacing an explicit `out_path` if it already exists.
        dry_run: Build and return the exact FFmpeg command and resolved beat list without rendering.

    Returns:
        Dictionary containing `clip_id`, `output_video`, `beat_videos`, `audio_path`,
        `srt_path`, `ffmpeg_command`, and `dry_run`.
    """
    storyboard = load_storyboard(storyboard_path)
    clip_id = storyboard["clip_id"]
    canvas_cfg = storyboard.get("canvas", {})
    width = int(canvas_cfg.get("width", CANVAS_WIDTH))
    height = int(canvas_cfg.get("height", CANVAS_HEIGHT))

    resolved_beats_dir = (
        Path(beats_dir) if beats_dir else (REPO_ROOT / "assets" / "video_beats" / clip_id)
    )
    resolved_audio = (
        Path(audio_path)
        if audio_path
        else (REPO_ROOT / "assets" / "audio" / "clips" / f"{clip_id}.wav")
    )
    resolved_srt = (
        Path(srt_path)
        if srt_path
        else (REPO_ROOT / "assets" / "audio" / "clips" / f"{clip_id}.srt")
    )

    beat_videos: list[Path] = []
    missing_beats: list[str] = []
    for beat in storyboard.get("beats", []):
        b_id = beat["beat_id"]
        found = find_latest_versioned_path(resolved_beats_dir, b_id, ".mp4")
        if found is None:
            missing_beats.append(b_id)
            beat_videos.append(resolved_beats_dir / f"{b_id}.mp4")
        else:
            beat_videos.append(found)

    if out_path is None:
        export_dir = REPO_ROOT / "assets" / "exports"
        dest = next_versioned_path(export_dir, clip_id, ".mp4")
    else:
        dest = Path(out_path)
        if dest.exists() and not overwrite:
            dest = next_versioned_path(dest.parent, dest.stem, dest.suffix or ".mp4")

    scale_filter = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={PAPER_HEX},setsar=1"
    )

    if dry_run:
        has_srt = resolved_srt.is_file()
        vf_preview = (
            f"{scale_filter},ass='<generated_{clip_id}.ass>'" if has_srt else scale_filter
        )
        cmd_preview = [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            f"<concat_{clip_id}.txt>",
            "-i",
            str(resolved_audio),
            "-vf",
            vf_preview,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(dest),
        ]
        return {
            "dry_run": True,
            "clip_id": clip_id,
            "beat_videos": [str(p) for p in beat_videos],
            "missing_beats": missing_beats,
            "audio_path": str(resolved_audio),
            "audio_exists": resolved_audio.is_file(),
            "srt_path": str(resolved_srt),
            "srt_exists": has_srt,
            "output_video": str(dest),
            "ffmpeg_command": cmd_preview,
        }

    ffmpeg_bin = require_ffmpeg("ffmpeg")
    if missing_beats:
        raise FileNotFoundError(
            f"Missing animated beat MP4(s) in {resolved_beats_dir}: {', '.join(missing_beats)}. "
            "Run Stage 4 (`tools/animate_beat.py`) for each beat first."
        )
    if not resolved_audio.is_file():
        raise FileNotFoundError(
            f"Sliced clip audio not found: {resolved_audio}. Run Stage 2 (`tools/slice_media.py`) first."
        )

    dest.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=f"cutout_assemble_{clip_id}_") as tmp:
        tmp_dir = Path(tmp)
        concat_file = tmp_dir / f"{clip_id}.concat.txt"
        concat_lines = [
            f"file '{str(video.resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'"
            for video in beat_videos
        ]
        concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

        vf = scale_filter
        ass_output: Path | None = None
        if resolved_srt.is_file():
            ass_output = srt_to_ass(
                resolved_srt,
                tmp_dir / f"{clip_id}.ass",
                width=width,
                height=height,
                font_name=font_name,
            )
            vf = f"{scale_filter},ass='{_escape_ffmpeg_filter_path(ass_output)}'"
        else:
            print(
                f"WARN: No SRT file found at {resolved_srt}; assembling export without burned subtitles.",
                file=sys.stderr,
            )

        ffmpeg_cmd = [
            ffmpeg_bin,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-i",
            str(resolved_audio),
            "-vf",
            vf,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(dest),
        ]

        proc = subprocess.run(ffmpeg_cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg final assembly failed:\n{proc.stderr.strip()}")

    return {
        "dry_run": False,
        "clip_id": clip_id,
        "beat_videos": [str(p) for p in beat_videos],
        "audio_path": str(resolved_audio),
        "srt_path": str(resolved_srt) if resolved_srt.is_file() else None,
        "subtitles_burned": resolved_srt.is_file(),
        "output_video": str(dest),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.assemble_clip",
        description="Assemble beat MP4s + clip audio + RTL-safe bilingual ASS subtitles into a 1080x1920 MP4 export.",
    )
    parser.add_argument("storyboard", type=Path, help="Path to <clip_id>.storyboard.json")
    parser.add_argument("--beats-dir", type=Path, default=None, help="Override animated beat MP4 directory")
    parser.add_argument("--audio", type=Path, default=None, help="Override sliced clip audio path")
    parser.add_argument("--srt", type=Path, default=None, help="Override sliced clip SRT path")
    parser.add_argument("-o", "--out", type=Path, default=None, help="Override output export MP4 path")
    parser.add_argument(
        "--font",
        default="Arial",
        help="Bold sans-serif font with Hebrew/Latin support (default: Arial)",
    )
    parser.add_argument("--overwrite", action="store_true", help="Overwrite explicit --out if it exists")
    parser.add_argument("--dry-run", action="store_true", help="Preview assembly command without rendering")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = assemble_clip(
            args.storyboard,
            beats_dir=args.beats_dir,
            audio_path=args.audio,
            srt_path=args.srt,
            out_path=args.out,
            font_name=args.font,
            overwrite=args.overwrite,
            dry_run=args.dry_run,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    status = "[dry-run] Planned export" if args.dry_run else "Assembled export"
    print(f"{status}: {result['output_video']}", file=sys.stderr)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
