"""Stage 3 & 4 prompt compiler: merges a clip storyboard with `prompts/` templates.

Reads the single-source-of-truth positive and negative rules from
`prompts/style_contract.md` and compiles parameterized keyframe (`02_keyframe_image.md`)
and I2V (`03_i2v_animation.md`) prompts for each beat in a storyboard JSON.

Usage:
    python -m tools.render_prompt assets/storyboards/example_tiny_bed.storyboard.json
    python -m tools.render_prompt assets/storyboards/example_tiny_bed.storyboard.json --beat beat_01 --kind keyframe
    python -m tools.render_prompt assets/storyboards/example_tiny_bed.storyboard.json --kind all --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from tools import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    DEFAULT_FPS,
    REPO_ROOT,
    get_speaker_map,
    load_storyboard,
    parse_timestamp,
    resolve_character_face,
)

_POSITIVE_RE = re.compile(
    r"<!--\s*BEGIN POSITIVE_CONTRACT\s*-->(.*?)<!--\s*END POSITIVE_CONTRACT\s*-->",
    re.DOTALL,
)
_NEGATIVE_RE = re.compile(
    r"<!--\s*BEGIN NEGATIVE_CONTRACT\s*-->(.*?)<!--\s*END NEGATIVE_CONTRACT\s*-->",
    re.DOTALL,
)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->\s*", re.DOTALL)

_MODE_INSTRUCTIONS = {
    "full-scene": (
        "FULL-SCENE MODE: Composite the attached photographic cutout faces onto the "
        "drawn stick-figure bodies cleanly, preserving each face's natural expression "
        "and thin jagged solid-white (#FFFFFF) paper border at proportional moderate scale "
        "(~1:2 to 1:2.5 head-to-body height — NEVER giant bobbleheads) with ZERO drop shadows."
    ),
    "headless-body": (
        "HEADLESS-BODY MODE: Draw ONLY the blank off-white sketchbook paper, black-ink props, "
        "and the characters' headless flat olive-green t-shirt stick-figure bodies. Leave clean "
        "empty off-white paper above each t-shirt collar where separate photographic face cutouts "
        "will be composited deterministically in Stage 4 local-cutout animation."
    ),
}


def load_style_contract(prompts_dir: Path | None = None) -> dict[str, str]:
    """Load positive and negative visual contract blocks from `prompts/style_contract.md`.

    Raises FileNotFoundError if `style_contract.md` is missing and ValueError if
    the machine-readable BEGIN/END contract markers are absent.
    """
    base_dir = prompts_dir or (REPO_ROOT / "prompts")
    contract_path = base_dir / "style_contract.md"
    if not contract_path.is_file():
        raise FileNotFoundError(f"Style contract not found: {contract_path}")

    raw = contract_path.read_text(encoding="utf-8")
    pos_match = _POSITIVE_RE.search(raw)
    neg_match = _NEGATIVE_RE.search(raw)
    if not pos_match or not neg_match:
        raise ValueError(
            f"Style contract {contract_path} must contain BEGIN/END POSITIVE_CONTRACT "
            "and BEGIN/END NEGATIVE_CONTRACT markers."
        )
    return {
        "positive": pos_match.group(1).strip(),
        "negative": neg_match.group(1).strip(),
        "source_path": str(contract_path),
    }


def _strip_leading_comment(template_text: str) -> str:
    return _HTML_COMMENT_RE.sub("", template_text, count=1).strip()


def _format_characters(storyboard: dict[str, Any], beat: dict[str, Any]) -> tuple[str, list[str]]:
    speaker_map = get_speaker_map(storyboard)
    lines: list[str] = []
    refs: list[str] = []
    keyframe_mode = beat.get("keyframe_mode", "full-scene")

    for char in beat.get("characters", []):
        sid = char["speaker_id"]
        display_name = speaker_map.get(sid, {}).get("display_name", sid)
        expr = char.get("expression", "neutral")
        pose = char.get("pose", "")
        face_ref = resolve_character_face(storyboard, sid, expr)
        body_ref = char.get("body_asset")

        if keyframe_mode == "headless-body":
            lines.append(
                f"- {display_name} ({sid}, headless body only — leave clean empty paper above collar): {pose}"
            )
        else:
            face_note = f"using face cutout ref `{face_ref}` ({expr} expression)" if face_ref else f"({expr} expression)"
            lines.append(f"- {display_name} ({sid}, {face_note}): {pose}")
            if face_ref:
                refs.append(face_ref)

        if body_ref:
            refs.append(body_ref)

    return ("\n".join(lines) if lines else "- (none)"), refs


def _format_props(beat: dict[str, Any]) -> str:
    props = beat.get("props", [])
    if not props:
        return "- No props; blank off-white paper only."
    return "\n".join(f"- {prop}" for prop in props)


def compile_beat_prompt(
    storyboard: dict[str, Any],
    beat: dict[str, Any],
    *,
    kind: str = "keyframe",
    prompts_dir: Path | None = None,
) -> dict[str, Any]:
    """Compile a ready-to-run keyframe or I2V prompt packet for a single storyboard beat.

    Parameters:
        storyboard: Parsed storyboard dictionary from `load_storyboard()`.
        beat: Beat dictionary from `storyboard["beats"]`.
        kind: `"keyframe"` (Stage 3 image generation) or `"i2v"` (Stage 4 AI animation).
        prompts_dir: Optional directory override for `prompts/`.

    Returns:
        Dictionary with `clip_id`, `beat_id`, `kind`, `keyframe_mode`, `animation_mode`,
        `reference_images`, `positive_contract`, `negative_contract`, and `compiled_prompt`.

    When to reach for it:
        Called by `tools/generate_frame.py` (Stage 3), `tools/animate_beat.py --mode i2v`
        (Stage 4), or directly via CLI to inspect prompts before spending API credits.
    """
    if kind not in ("keyframe", "i2v"):
        raise ValueError(f"Unsupported prompt kind '{kind}'; expected 'keyframe' or 'i2v'.")

    base_dir = prompts_dir or (REPO_ROOT / "prompts")
    contract = load_style_contract(base_dir)
    template_name = "02_keyframe_image.md" if kind == "keyframe" else "03_i2v_animation.md"
    template_path = base_dir / template_name
    if not template_path.is_file():
        raise FileNotFoundError(f"Prompt template not found: {template_path}")

    template = _strip_leading_comment(template_path.read_text(encoding="utf-8"))
    canvas = storyboard.get("canvas", {})
    width = canvas.get("width", CANVAS_WIDTH)
    height = canvas.get("height", CANVAS_HEIGHT)
    fps = canvas.get("fps", DEFAULT_FPS)

    b_start = parse_timestamp(beat["start"])
    b_end = parse_timestamp(beat["end"])
    beat_duration = round(max(0.0, b_end - b_start), 2)

    keyframe_mode = beat.get("keyframe_mode", "full-scene")
    animation_mode = beat.get("animation_mode", "local-cutout")
    characters_block, reference_images = _format_characters(storyboard, beat)
    props_block = _format_props(beat)

    paper_ref = canvas.get("paper")
    if isinstance(paper_ref, str) and paper_ref:
        reference_images = [paper_ref, *reference_images]

    references_block = (
        "\n".join(f"- {ref}" for ref in reference_images)
        if reference_images
        else "- None (text-only generation)"
    )

    replacements = {
        "{{CLIP_ID}}": str(storyboard.get("clip_id", "")),
        "{{CLIP_TITLE}}": str(storyboard.get("title", storyboard.get("clip_id", ""))),
        "{{BEAT_ID}}": str(beat.get("beat_id", "")),
        "{{BEAT_START}}": str(beat.get("start", "")),
        "{{BEAT_END}}": str(beat.get("end", "")),
        "{{BEAT_DURATION}}": f"{beat_duration:.2f}",
        "{{ACTIVE_SPEAKER}}": str(beat.get("active_speaker", "none")),
        "{{CANVAS_WIDTH}}": str(width),
        "{{CANVAS_HEIGHT}}": str(height),
        "{{FPS}}": str(fps),
        "{{KEYFRAME_MODE}}": keyframe_mode,
        "{{MODE_INSTRUCTIONS}}": _MODE_INSTRUCTIONS.get(
            keyframe_mode, _MODE_INSTRUCTIONS["full-scene"]
        ),
        "{{SCENE_DESCRIPTION}}": str(beat.get("scene_description", "")),
        "{{DIALOGUE_SUMMARY}}": str(beat.get("dialogue_summary", "")),
        "{{CAMERA_NOTES}}": str(
            beat.get("camera_notes", "Locked-off static flat sketchbook view.")
        ),
        "{{CHARACTERS_BLOCK}}": characters_block,
        "{{PROPS_BLOCK}}": props_block,
        "{{REFERENCES_BLOCK}}": references_block,
        "{{POSITIVE_CONTRACT}}": contract["positive"],
        "{{NEGATIVE_CONTRACT}}": contract["negative"],
    }

    compiled = template
    for token, value in replacements.items():
        compiled = compiled.replace(token, value)

    return {
        "clip_id": storyboard.get("clip_id"),
        "beat_id": beat.get("beat_id"),
        "kind": kind,
        "keyframe_mode": keyframe_mode,
        "animation_mode": animation_mode,
        "duration_sec": beat_duration,
        "canvas": {"width": width, "height": height, "fps": fps},
        "reference_images": reference_images,
        "positive_contract": contract["positive"],
        "negative_contract": contract["negative"],
        "compiled_prompt": compiled,
    }


def compile_storyboard_prompts(
    storyboard_path: str | Path,
    *,
    beat_id: str | None = None,
    kind: str = "keyframe",
    prompts_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Compile prompt packets for all beats (or one `beat_id`) in a storyboard JSON.

    Parameters:
        storyboard_path: Path to `<clip_id>.storyboard.json`.
        beat_id: Optional filter for a single beat (e.g. `"beat_01"`).
        kind: `"keyframe"`, `"i2v"`, or `"all"` (emits both keyframe and i2v packets).
        prompts_dir: Optional directory override for `prompts/`.

    Returns:
        List of compiled prompt packet dictionaries.
    """
    storyboard = load_storyboard(storyboard_path)
    beats = storyboard.get("beats", [])
    if beat_id is not None:
        beats = [b for b in beats if b.get("beat_id") == beat_id]
        if not beats:
            raise ValueError(f"Beat '{beat_id}' not found in storyboard {storyboard_path}.")

    kinds = ["keyframe", "i2v"] if kind == "all" else [kind]
    packets: list[dict[str, Any]] = []
    for beat in beats:
        for current_kind in kinds:
            packets.append(
                compile_beat_prompt(storyboard, beat, kind=current_kind, prompts_dir=prompts_dir)
            )
    return packets


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.render_prompt",
        description="Compile storyboard beats with prompts/style_contract.md into exact image/video prompts.",
    )
    parser.add_argument("storyboard", type=Path, help="Path to <clip_id>.storyboard.json")
    parser.add_argument("--beat", default=None, help="Compile only a single beat_id (e.g. beat_01)")
    parser.add_argument(
        "--kind",
        choices=("keyframe", "i2v", "all"),
        default="keyframe",
        help="Prompt template to compile (default: keyframe)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional directory to write compiled .txt/.json prompt packets",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit packets as JSON")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Compile and print prompts without writing files even if --out is given.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        packets = compile_storyboard_prompts(args.storyboard, beat_id=args.beat, kind=args.kind)
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.out and not args.dry_run:
        args.out.mkdir(parents=True, exist_ok=True)
        for packet in packets:
            stem = f"{packet['beat_id']}_{packet['kind']}"
            (args.out / f"{stem}.prompt.txt").write_text(
                packet["compiled_prompt"] + "\n", encoding="utf-8"
            )
            (args.out / f"{stem}.prompt.json").write_text(
                json.dumps(packet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
        print(f"Wrote {len(packets)} compiled prompt packet(s) to {args.out}", file=sys.stderr)
    elif args.out and args.dry_run:
        print(f"[dry-run] Would write {len(packets)} prompt packet(s) to {args.out}", file=sys.stderr)

    if args.as_json:
        print(json.dumps(packets, indent=2, ensure_ascii=False))
    else:
        for idx, packet in enumerate(packets):
            if idx > 0:
                print("\n" + "=" * 72 + "\n")
            print(packet["compiled_prompt"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
