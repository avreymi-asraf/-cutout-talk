"""Shared constants and low-level helpers for the cutout-talk video pipeline.

This module sits beneath every stage script in `tools/` so timecode parsing,
storyboard loading, versioned output paths (`_v1`, `_v2`), and FFmpeg lookup
have a single implementation with uniform naming across all 5 pipeline stages.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

CANVAS_WIDTH = 1080
CANVAS_HEIGHT = 1920
DEFAULT_FPS = 8
PAPER_RGB = (247, 244, 236)
PAPER_HEX = "#F7F4EC"

VALID_ANIMATION_MODES = ("local-cutout", "i2v")
VALID_KEYFRAME_MODES = ("full-scene", "headless-body")

_TIMESTAMP_RE = re.compile(
    r"^(?:(?P<hours>\d+):)?(?P<minutes>\d{1,2}):(?P<seconds>\d{1,2})(?:[.,](?P<millis>\d{1,3}))?$"
)


def parse_timestamp(value: str | int | float) -> float:
    """Parse a timecode string (`HH:MM:SS.mmm`, `HH:MM:SS,mmm`, `MM:SS.mmm`) or number into seconds.

    Use this whenever reading clip or beat timestamps from a storyboard JSON or SRT file.
    Raises ValueError on negative numbers or malformed timecodes.
    """
    if isinstance(value, (int, float)):
        seconds = float(value)
        if seconds < 0:
            raise ValueError(f"Timestamp must be non-negative, got {value!r}")
        return seconds

    if not isinstance(value, str):
        raise ValueError(f"Unsupported timestamp type {type(value).__name__}: {value!r}")

    text = value.strip()
    match = _TIMESTAMP_RE.match(text)
    if not match:
        raise ValueError(
            f"Invalid timestamp {value!r}; expected HH:MM:SS.mmm, HH:MM:SS,mmm, or MM:SS.mmm"
        )

    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes"))
    seconds = int(match.group("seconds"))
    millis_str = match.group("millis") or "0"
    millis = int(millis_str.ljust(3, "0"))

    if minutes >= 60 or seconds >= 60:
        raise ValueError(f"Minutes and seconds must be < 60 in timestamp {value!r}")

    return hours * 3600.0 + minutes * 60.0 + seconds + millis / 1000.0


def format_timestamp(seconds: float, *, comma: bool = False) -> str:
    """Format non-negative seconds into `HH:MM:SS.mmm` (or `HH:MM:SS,mmm` for SRT).

    Use `comma=True` when writing `.srt` cues and `comma=False` for storyboards or FFmpeg flags.
    """
    if seconds < 0:
        seconds = 0.0
    total_ms = int(round(seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    sep = "," if comma else "."
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{sep}{millis:03d}"


def resolve_repo_path(path_value: str | Path, repo_root: Path = REPO_ROOT) -> Path:
    """Resolve a path relative to the repository root unless it is already absolute."""
    path = Path(path_value)
    return path if path.is_absolute() else (repo_root / path)


def load_storyboard(storyboard_path: str | Path) -> dict[str, Any]:
    """Load and parse a `<clip_id>.storyboard.json` file into a dictionary.

    Raises FileNotFoundError if the file is missing and ValueError if JSON is invalid
    or not a top-level JSON object.
    """
    path = Path(storyboard_path)
    if not path.is_file():
        raise FileNotFoundError(f"Storyboard file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in storyboard {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Storyboard root must be a JSON object, got {type(data).__name__}")
    return data


def next_versioned_path(directory: Path, stem: str, suffix: str) -> Path:
    """Return the next unused `<directory>/<stem>_v<N><suffix>` path without overwriting.

    Use this for keyframes (`beat_01_v1.png`), video beats, and final exports
    (`<clip_id>_v1.mp4`) so previously approved renders are never silently replaced.
    """
    normalized_suffix = suffix if suffix.startswith(".") else f".{suffix}"
    pattern = re.compile(rf"^{re.escape(stem)}_v(\d+){re.escape(normalized_suffix)}$")
    highest = 0
    if directory.exists():
        for entry in directory.iterdir():
            match = pattern.match(entry.name)
            if match:
                highest = max(highest, int(match.group(1)))
    return directory / f"{stem}_v{highest + 1}{normalized_suffix}"


def find_latest_versioned_path(directory: Path, stem: str, suffix: str) -> Path | None:
    """Find the highest `<stem>_v<N><suffix>` (or unversioned `<stem><suffix>`) in `directory`."""
    normalized_suffix = suffix if suffix.startswith(".") else f".{suffix}"
    if not directory.exists():
        return None
    pattern = re.compile(rf"^{re.escape(stem)}_v(\d+){re.escape(normalized_suffix)}$")
    matches: list[tuple[int, Path]] = []
    for entry in directory.iterdir():
        if not entry.is_file():
            continue
        match = pattern.match(entry.name)
        if match:
            matches.append((int(match.group(1)), entry))
    if matches:
        matches.sort(key=lambda item: item[0])
        return matches[-1][1]
    plain = directory / f"{stem}{normalized_suffix}"
    return plain if plain.is_file() else None


def require_ffmpeg(binary: str = "ffmpeg") -> str:
    """Locate `ffmpeg` or `ffprobe` on PATH or raise a clear error with install instructions."""
    resolved = shutil.which(binary)
    if not resolved:
        raise RuntimeError(
            f"Required binary '{binary}' not found on PATH. "
            "Install FFmpeg (e.g. `sudo apt-get install ffmpeg` on Ubuntu/Debian "
            "or `brew install ffmpeg` on macOS) and retry."
        )
    return resolved


def get_speaker_map(storyboard: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index a storyboard's `speakers` list by `speaker_id`."""
    speakers = storyboard.get("speakers", [])
    result: dict[str, dict[str, Any]] = {}
    if isinstance(speakers, list):
        for speaker in speakers:
            if isinstance(speaker, dict) and isinstance(speaker.get("speaker_id"), str):
                result[speaker["speaker_id"]] = speaker
    return result


def resolve_character_face(
    storyboard: dict[str, Any], speaker_id: str, expression: str | None = None
) -> str | None:
    """Return the configured relative face cutout PNG path for a speaker and expression."""
    speaker = get_speaker_map(storyboard).get(speaker_id)
    if not speaker:
        return None
    expressions = speaker.get("expressions")
    if expression and isinstance(expressions, dict) and expression in expressions:
        return expressions[expression]
    default_face = speaker.get("default_face")
    return default_face if isinstance(default_face, str) else None
