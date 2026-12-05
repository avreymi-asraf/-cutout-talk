"""Stage 2 media slicer: cuts raw conversation audio and re-zeroes bilingual SRT clips.

Reads clip start/end timestamps from `<clip_id>.storyboard.json`, slices the master
audio into a deterministic mono 44.1 kHz PCM `.wav` using FFmpeg, and extracts all
overlapping Hebrew/English `.srt` cues re-timed to start at `00:00:00,000`.

Usage:
    python -m tools.slice_media assets/storyboards/example_tiny_bed.storyboard.json --dry-run
    python -m tools.slice_media assets/storyboards/example_tiny_bed.storyboard.json
    python -m tools.slice_media assets/storyboards/example_tiny_bed.storyboard.json --audio raw.mp3 --srt raw.srt
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from tools import (
    REPO_ROOT,
    format_timestamp,
    load_storyboard,
    parse_timestamp,
    require_ffmpeg,
    resolve_repo_path,
)

_SRT_TIMING_RE = re.compile(
    r"^\s*(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})"
)


def parse_srt(srt_text: str) -> list[dict[str, Any]]:
    """Parse UTF-8 SRT text into a list of `{index, start, end, lines}` cue dictionaries.

    Timestamps are returned in float seconds. Malformed blocks are skipped cleanly.
    Preserves Hebrew, English, and mixed RTL/LTR Unicode text unchanged.
    """
    normalized = srt_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", normalized.strip())
    entries: list[dict[str, Any]] = []

    for block in blocks:
        lines = [line for line in block.split("\n") if line.strip() != ""]
        if len(lines) < 2:
            continue
        timing_idx = 1 if _SRT_TIMING_RE.match(lines[1]) else 0
        match = _SRT_TIMING_RE.match(lines[timing_idx])
        if not match:
            continue
        start_sec = parse_timestamp(match.group(1))
        end_sec = parse_timestamp(match.group(2))
        text_lines = lines[timing_idx + 1 :]
        if not text_lines:
            continue
        entries.append(
            {
                "index": len(entries) + 1,
                "start": start_sec,
                "end": end_sec,
                "lines": text_lines,
            }
        )
    return entries


def slice_srt_entries(
    entries: list[dict[str, Any]], start_sec: float, end_sec: float
) -> list[dict[str, Any]]:
    """Extract cues overlapping `[start_sec, end_sec]` and re-zero them to `0.0s`.

    Cues crossing clip boundaries are clamped to `[0.0, end_sec - start_sec]`.
    Does not alter subtitle text or line breaks.
    """
    clip_duration = max(0.0, end_sec - start_sec)
    sliced: list[dict[str, Any]] = []
    for entry in entries:
        if entry["end"] <= start_sec or entry["start"] >= end_sec:
            continue
        new_start = max(0.0, entry["start"] - start_sec)
        new_end = min(clip_duration, entry["end"] - start_sec)
        if new_end - new_start < 0.02:
            continue
        sliced.append(
            {
                "index": len(sliced) + 1,
                "start": new_start,
                "end": new_end,
                "lines": list(entry["lines"]),
            }
        )
    return sliced


def format_srt(entries: list[dict[str, Any]]) -> str:
    """Serialize cue dictionaries back into standard UTF-8 `.srt` format."""
    blocks: list[str] = []
    for idx, entry in enumerate(entries, start=1):
        start_str = format_timestamp(entry["start"], comma=True)
        end_str = format_timestamp(entry["end"], comma=True)
        body = "\n".join(entry["lines"])
        blocks.append(f"{idx}\n{start_str} --> {end_str}\n{body}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def slice_clip_media(
    storyboard_path: str | Path,
    *,
    audio_path: str | Path | None = None,
    srt_path: str | Path | None = None,
    out_dir: str | Path | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Slice raw audio (via FFmpeg) and master SRT into `assets/audio/clips/<clip_id>.*`.

    Parameters:
        storyboard_path: Path to `<clip_id>.storyboard.json`.
        audio_path: Optional override for master audio path (defaults to `storyboard["source_audio"]`).
        srt_path: Optional override for master SRT path (defaults to `storyboard["source_srt"]`).
        out_dir: Output directory (defaults to `assets/audio/clips`).
        overwrite: Allow replacing existing `<clip_id>.wav` / `<clip_id>.srt`.
        dry_run: Return the exact FFmpeg command and SRT slice plan without touching disk.

    Returns:
        Structured dictionary with output paths, timing window, FFmpeg command, and cue count.

    When to reach for it:
        Run in Stage 2 after validating the storyboard so Stage 4 (`animate_beat.py`)
        and Stage 5 (`assemble_clip.py`) operate on clean, re-zeroed clip media.
    """
    storyboard = load_storyboard(storyboard_path)
    clip_id = storyboard["clip_id"]
    start_sec = parse_timestamp(storyboard["start"])
    end_sec = parse_timestamp(storyboard["end"])
    duration_sec = round(end_sec - start_sec, 3)
    if duration_sec <= 0:
        raise ValueError(f"Clip '{clip_id}' has non-positive duration ({duration_sec}s).")

    resolved_audio = (
        Path(audio_path)
        if audio_path
        else resolve_repo_path(storyboard.get("source_audio", ""), REPO_ROOT)
    )
    resolved_srt = (
        Path(srt_path)
        if srt_path
        else resolve_repo_path(storyboard.get("source_srt", ""), REPO_ROOT)
    )
    target_dir = Path(out_dir) if out_dir else (REPO_ROOT / "assets" / "audio" / "clips")
    out_wav = target_dir / f"{clip_id}.wav"
    out_srt = target_dir / f"{clip_id}.srt"

    ffmpeg_bin = "ffmpeg" if dry_run else require_ffmpeg("ffmpeg")
    ffmpeg_cmd = [
        ffmpeg_bin,
        "-y" if overwrite else "-n",
        "-ss",
        f"{start_sec:.3f}",
        "-t",
        f"{duration_sec:.3f}",
        "-i",
        str(resolved_audio),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "44100",
        "-c:a",
        "pcm_s16le",
        str(out_wav),
    ]

    sliced_cues: list[dict[str, Any]] = []
    if resolved_srt.is_file():
        raw_cues = parse_srt(resolved_srt.read_text(encoding="utf-8"))
        sliced_cues = slice_srt_entries(raw_cues, start_sec, end_sec)
    elif not dry_run:
        raise FileNotFoundError(f"Master SRT file not found: {resolved_srt}")

    if dry_run:
        return {
            "dry_run": True,
            "clip_id": clip_id,
            "start_sec": start_sec,
            "end_sec": end_sec,
            "duration_sec": duration_sec,
            "source_audio": str(resolved_audio),
            "source_srt": str(resolved_srt),
            "output_wav": str(out_wav),
            "output_srt": str(out_srt),
            "srt_cue_count": len(sliced_cues),
            "ffmpeg_command": ffmpeg_cmd,
        }

    if not resolved_audio.is_file():
        raise FileNotFoundError(f"Master audio file not found: {resolved_audio}")
    if not overwrite and (out_wav.exists() or out_srt.exists()):
        raise FileExistsError(
            f"Clip media already exists ({out_wav} or {out_srt}). Pass --overwrite to replace."
        )

    target_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(ffmpeg_cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg audio slice failed:\n{proc.stderr.strip()}")

    out_srt.write_text(format_srt(sliced_cues), encoding="utf-8")

    return {
        "dry_run": False,
        "clip_id": clip_id,
        "start_sec": start_sec,
        "end_sec": end_sec,
        "duration_sec": duration_sec,
        "output_wav": str(out_wav),
        "output_srt": str(out_srt),
        "srt_cue_count": len(sliced_cues),
        "ffmpeg_command": ffmpeg_cmd,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.slice_media",
        description="Slice master audio and re-zero bilingual SRT subtitles for a storyboard clip.",
    )
    parser.add_argument("storyboard", type=Path, help="Path to <clip_id>.storyboard.json")
    parser.add_argument("--audio", type=Path, default=None, help="Override master audio path")
    parser.add_argument("--srt", type=Path, default=None, help="Override master SRT path")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory (default: assets/audio/clips)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing sliced clip WAV/SRT files.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview FFmpeg command and SRT cue count without writing files.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = slice_clip_media(
            args.storyboard,
            audio_path=args.audio,
            srt_path=args.srt,
            out_dir=args.out_dir,
            overwrite=args.overwrite,
            dry_run=args.dry_run,
        )
    except (FileNotFoundError, FileExistsError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.dry_run:
        print("[dry-run] Planned media slice:", file=sys.stderr)
    else:
        print(
            f"Sliced clip '{result['clip_id']}' ({result['duration_sec']}s, "
            f"{result['srt_cue_count']} SRT cues).",
            file=sys.stderr,
        )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
