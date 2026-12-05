"""Stage 1 & pre-flight validator for clip storyboard JSON files and base assets.

This module checks storyboard schema completeness, clip/beat timestamp integrity,
speaker and expression references, animation/keyframe modes, and referenced asset
availability before running downstream media slicing, prompting, or rendering tools.

Usage:
    python -m tools.validate_pipeline assets/storyboards/example_tiny_bed.storyboard.json
    python -m tools.validate_pipeline assets/storyboards/example_tiny_bed.storyboard.json --strict-assets
    python -m tools.validate_pipeline assets/storyboards/example_tiny_bed.storyboard.json --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from tools import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    REPO_ROOT,
    VALID_ANIMATION_MODES,
    VALID_KEYFRAME_MODES,
    load_storyboard,
    parse_timestamp,
    resolve_repo_path,
)


def validate_storyboard(
    storyboard_path: str | Path,
    *,
    repo_root: Path = REPO_ROOT,
    strict_assets: bool = False,
) -> dict[str, Any]:
    """Validate a storyboard JSON file's schema, timestamps, speaker IDs, and asset paths.

    Parameters:
        storyboard_path: Path to `<clip_id>.storyboard.json`.
        repo_root: Repository root used to resolve relative asset paths.
        strict_assets: When False (Stage 1 default), missing base/raw media files are
            reported as warnings so storyboards can be validated before media prep.
            When True (Stage 2+ gate), missing referenced files become hard errors.

    Returns:
        Dictionary with keys `ok` (bool), `clip_id`, `storyboard_path`, `errors`,
        `warnings`, `missing_assets`, and `summary`.

    When to reach for it:
        Run immediately after drafting or editing a storyboard (Stage 1), and again with
        `strict_assets=True` once face cutouts and raw media are in place (Stage 2).
    """
    path = Path(storyboard_path)
    errors: list[str] = []
    warnings: list[str] = []
    missing_assets: list[str] = []

    try:
        storyboard = load_storyboard(path)
    except (FileNotFoundError, ValueError) as exc:
        return {
            "ok": False,
            "clip_id": None,
            "storyboard_path": str(path),
            "errors": [str(exc)],
            "warnings": [],
            "missing_assets": [],
            "summary": {},
        }

    clip_id = storyboard.get("clip_id")
    if not isinstance(clip_id, str) or not clip_id.strip():
        errors.append("Missing or empty string field 'clip_id'.")

    # Validate clip-level timestamps
    clip_start: float | None = None
    clip_end: float | None = None
    clip_duration: float | None = None
    for field in ("start", "end"):
        if field not in storyboard:
            errors.append(f"Missing required top-level timestamp field '{field}'.")
    if "start" in storyboard:
        try:
            clip_start = parse_timestamp(storyboard["start"])
        except ValueError as exc:
            errors.append(f"Invalid clip 'start': {exc}")
    if "end" in storyboard:
        try:
            clip_end = parse_timestamp(storyboard["end"])
        except ValueError as exc:
            errors.append(f"Invalid clip 'end': {exc}")
    if clip_start is not None and clip_end is not None:
        if clip_end <= clip_start:
            errors.append(
                f"Clip 'end' ({storyboard['end']}) must be after 'start' ({storyboard['start']})."
            )
        else:
            clip_duration = round(clip_end - clip_start, 3)
            if clip_duration < 10.0 or clip_duration > 60.0:
                warnings.append(
                    f"Clip duration is {clip_duration:.1f}s (target comedy window is 15-45s)."
                )

    # Validate canvas settings
    canvas = storyboard.get("canvas", {})
    if canvas and not isinstance(canvas, dict):
        errors.append("'canvas' must be a JSON object when provided.")
    else:
        width = canvas.get("width", CANVAS_WIDTH)
        height = canvas.get("height", CANVAS_HEIGHT)
        fps = canvas.get("fps", 8)
        if (width, height) != (CANVAS_WIDTH, CANVAS_HEIGHT):
            warnings.append(
                f"Canvas is {width}x{height}; standard 9:16 contract is {CANVAS_WIDTH}x{CANVAS_HEIGHT}."
            )
        if not isinstance(fps, (int, float)) or not (4 <= fps <= 12):
            warnings.append(f"Canvas fps={fps} is outside stop-motion cadence (6-8 fps recommended).")
        paper = canvas.get("paper")
        if isinstance(paper, str) and paper:
            _check_asset(paper, "canvas.paper", repo_root, missing_assets, warnings, errors, strict_assets)

    # Check source raw media references
    for source_field in ("source_audio", "source_srt"):
        val = storyboard.get(source_field)
        if isinstance(val, str) and val:
            _check_asset(val, source_field, repo_root, missing_assets, warnings, errors, strict_assets)

    # Validate speakers registry
    speakers = storyboard.get("speakers")
    speaker_expressions: dict[str, set[str]] = {}
    if not isinstance(speakers, list) or not speakers:
        errors.append("Missing or empty 'speakers' list.")
    else:
        for idx, speaker in enumerate(speakers):
            if not isinstance(speaker, dict):
                errors.append(f"speakers[{idx}] must be an object.")
                continue
            sid = speaker.get("speaker_id")
            if not isinstance(sid, str) or not sid.strip():
                errors.append(f"speakers[{idx}] missing non-empty 'speaker_id'.")
                continue
            if sid in speaker_expressions:
                errors.append(f"Duplicate speaker_id '{sid}' in 'speakers'.")
                continue
            expr_names: set[str] = set()
            default_face = speaker.get("default_face")
            if isinstance(default_face, str) and default_face:
                _check_asset(
                    default_face,
                    f"speakers[{sid}].default_face",
                    repo_root,
                    missing_assets,
                    warnings,
                    errors,
                    strict_assets,
                )
            else:
                warnings.append(f"Speaker '{sid}' has no 'default_face' PNG configured.")
            expressions = speaker.get("expressions", {})
            if isinstance(expressions, dict):
                for expr_name, face_path in expressions.items():
                    expr_names.add(expr_name)
                    if isinstance(face_path, str) and face_path:
                        _check_asset(
                            face_path,
                            f"speakers[{sid}].expressions.{expr_name}",
                            repo_root,
                            missing_assets,
                            warnings,
                            errors,
                            strict_assets,
                        )
            speaker_expressions[sid] = expr_names

    # Validate beats
    beats = storyboard.get("beats")
    seen_beat_ids: set[str] = set()
    prev_end: float | None = None
    if not isinstance(beats, list) or not beats:
        errors.append("Missing or empty 'beats' list.")
    else:
        for idx, beat in enumerate(beats):
            if not isinstance(beat, dict):
                errors.append(f"beats[{idx}] must be an object.")
                continue
            beat_id = beat.get("beat_id")
            label = beat_id if isinstance(beat_id, str) and beat_id else f"beats[{idx}]"
            if not isinstance(beat_id, str) or not beat_id.strip():
                errors.append(f"beats[{idx}] missing non-empty 'beat_id'.")
            elif beat_id in seen_beat_ids:
                errors.append(f"Duplicate beat_id '{beat_id}'.")
            else:
                seen_beat_ids.add(beat_id)

            # Beat timestamps (clip-relative)
            b_start: float | None = None
            b_end: float | None = None
            for field in ("start", "end"):
                if field not in beat:
                    errors.append(f"{label} missing required '{field}' timestamp.")
            if "start" in beat:
                try:
                    b_start = parse_timestamp(beat["start"])
                except ValueError as exc:
                    errors.append(f"{label} invalid 'start': {exc}")
            if "end" in beat:
                try:
                    b_end = parse_timestamp(beat["end"])
                except ValueError as exc:
                    errors.append(f"{label} invalid 'end': {exc}")
            if b_start is not None and b_end is not None:
                if b_end <= b_start:
                    errors.append(f"{label} 'end' must be after 'start'.")
                if clip_duration is not None and b_end > clip_duration + 0.05:
                    errors.append(
                        f"{label} ends at {b_end:.3f}s which exceeds clip duration {clip_duration:.3f}s."
                    )
                if prev_end is not None:
                    if b_start < prev_end - 0.001:
                        errors.append(
                            f"{label} starts at {b_start:.3f}s before previous beat ended ({prev_end:.3f}s)."
                        )
                    elif b_start > prev_end + 0.05:
                        warnings.append(
                            f"Gap of {b_start - prev_end:.2f}s before {label}."
                        )
                prev_end = b_end

            # Active speaker
            active_speaker = beat.get("active_speaker")
            if not isinstance(active_speaker, str) or not active_speaker.strip():
                errors.append(f"{label} missing 'active_speaker' (use speaker_id or 'none').")
            elif active_speaker != "none" and active_speaker not in speaker_expressions:
                errors.append(
                    f"{label} active_speaker '{active_speaker}' is not defined in 'speakers'."
                )

            # Modes
            anim_mode = beat.get("animation_mode", "local-cutout")
            if anim_mode not in VALID_ANIMATION_MODES:
                errors.append(
                    f"{label} invalid animation_mode '{anim_mode}'; expected one of {VALID_ANIMATION_MODES}."
                )
            keyframe_mode = beat.get("keyframe_mode", "full-scene")
            if keyframe_mode not in VALID_KEYFRAME_MODES:
                errors.append(
                    f"{label} invalid keyframe_mode '{keyframe_mode}'; expected one of {VALID_KEYFRAME_MODES}."
                )

            # Scene description
            if not isinstance(beat.get("scene_description"), str) or not beat["scene_description"].strip():
                errors.append(f"{label} missing non-empty 'scene_description'.")

            # Characters
            characters = beat.get("characters", [])
            if not isinstance(characters, list) or not characters:
                errors.append(f"{label} must define at least one character in 'characters'.")
            else:
                for c_idx, char in enumerate(characters):
                    if not isinstance(char, dict):
                        errors.append(f"{label}.characters[{c_idx}] must be an object.")
                        continue
                    c_sid = char.get("speaker_id")
                    if c_sid not in speaker_expressions:
                        errors.append(
                            f"{label}.characters[{c_idx}] references unknown speaker_id '{c_sid}'."
                        )
                    else:
                        expr = char.get("expression")
                        if expr and speaker_expressions[c_sid] and expr not in speaker_expressions[c_sid]:
                            warnings.append(
                                f"{label}.characters[{c_idx}] expression '{expr}' not in speaker '{c_sid}' expressions."
                            )
                    if not isinstance(char.get("pose"), str) or not char["pose"].strip():
                        errors.append(f"{label}.characters[{c_idx}] missing non-empty 'pose'.")
                    body_asset = char.get("body_asset")
                    if isinstance(body_asset, str) and body_asset:
                        _check_asset(
                            body_asset,
                            f"{label}.characters[{c_idx}].body_asset",
                            repo_root,
                            missing_assets,
                            warnings,
                            errors,
                            strict_assets,
                        )
                    anchor = char.get("head_anchor")
                    if anim_mode == "local-cutout" and anchor is not None:
                        if not isinstance(anchor, dict) or not {"x", "y"}.issubset(anchor.keys()):
                            errors.append(
                                f"{label}.characters[{c_idx}].head_anchor must contain numeric 'x' and 'y'."
                            )

        if clip_duration is not None and prev_end is not None and abs(prev_end - clip_duration) > 0.1:
            warnings.append(
                f"Last beat ends at {prev_end:.2f}s while clip duration is {clip_duration:.2f}s."
            )

    summary = {
        "clip_id": clip_id,
        "duration_sec": clip_duration,
        "speaker_count": len(speaker_expressions),
        "beat_count": len(beats) if isinstance(beats, list) else 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "missing_asset_count": len(missing_assets),
    }
    return {
        "ok": len(errors) == 0,
        "clip_id": clip_id,
        "storyboard_path": str(path),
        "errors": errors,
        "warnings": warnings,
        "missing_assets": missing_assets,
        "summary": summary,
    }


def _check_asset(
    rel_path: str,
    field_label: str,
    repo_root: Path,
    missing_assets: list[str],
    warnings: list[str],
    errors: list[str],
    strict_assets: bool,
) -> None:
    resolved = resolve_repo_path(rel_path, repo_root)
    if not resolved.is_file():
        missing_assets.append(rel_path)
        message = f"Missing asset for {field_label}: {rel_path}"
        if strict_assets:
            errors.append(message)
        else:
            warnings.append(message)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.validate_pipeline",
        description="Validate a clip storyboard JSON schema, timestamps, speaker IDs, and asset paths.",
    )
    parser.add_argument("storyboard", type=Path, help="Path to <clip_id>.storyboard.json")
    parser.add_argument(
        "--strict-assets",
        action="store_true",
        help="Fail validation if referenced base/raw asset files do not exist on disk.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable validation report JSON to stdout.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Read-only preview flag (validation never mutates files).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.dry_run:
        print(f"[dry-run] Validating storyboard: {args.storyboard}", file=sys.stderr)

    report = validate_storyboard(args.storyboard, strict_assets=args.strict_assets)

    if args.as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        status = "PASS" if report["ok"] else "FAIL"
        s = report["summary"]
        print(
            f"[{status}] clip_id={report['clip_id']} "
            f"duration={s.get('duration_sec')}s speakers={s.get('speaker_count')} "
            f"beats={s.get('beat_count')} errors={s.get('error_count')} "
            f"warnings={s.get('warning_count')}"
        )
        for err in report["errors"]:
            print(f"  ERROR: {err}", file=sys.stderr)
        for warn in report["warnings"]:
            print(f"  WARN:  {warn}", file=sys.stderr)

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
