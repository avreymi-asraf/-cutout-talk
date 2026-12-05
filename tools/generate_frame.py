"""Stage 3 keyframe image generator with pluggable provider adapters and `--dry-run` mode.

Compiles prompts through `tools.render_prompt` (always enforcing `prompts/style_contract.md`),
writes versioned keyframes to `assets/frames/<clip_id>/<beat_id>_v<N>.png` so approved
frames are never silently overwritten, and emits companion `.prompt.json` packets.

Usage:
    python -m tools.generate_frame assets/storyboards/example_tiny_bed.storyboard.json --dry-run
    python -m tools.generate_frame assets/storyboards/example_tiny_bed.storyboard.json --beat beat_01 --provider gemini
    python -m tools.generate_frame assets/storyboards/example_tiny_bed.storyboard.json --provider openai --model gpt-image-1
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from tools import REPO_ROOT, next_versioned_path, resolve_repo_path
from tools.render_prompt import compile_storyboard_prompts

DEFAULT_MODELS = {
    "gemini": "gemini-2.5-flash-image-preview",
    "openai": "gpt-image-1",
}

PROVIDER_ENV_VARS = {
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
}


def _load_dotenv_if_available() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(REPO_ROOT / ".env", override=False)


def _require_api_key(provider: str, explicit_key: str | None = None) -> str:
    if explicit_key:
        return explicit_key
    _load_dotenv_if_available()
    env_var = PROVIDER_ENV_VARS[provider]
    value = os.environ.get(env_var, "").strip()
    if not value or value.startswith("<YOUR_"):
        raise RuntimeError(
            f"Missing API key for provider '{provider}'. Set {env_var} in your environment "
            "or .env (see .env.example), or pass --dry-run to emit prompt packets offline."
        )
    return value


def _call_gemini_image(packet: dict[str, Any], *, api_key: str, model: str) -> bytes:
    """Call Gemini generateContent image generation endpoint using stdlib HTTP."""
    parts: list[dict[str, Any]] = [{"text": packet["compiled_prompt"]}]
    for rel_ref in packet.get("reference_images", []):
        ref_path = resolve_repo_path(rel_ref, REPO_ROOT)
        if ref_path.is_file():
            mime = "image/png" if ref_path.suffix.lower() == ".png" else "image/jpeg"
            parts.append(
                {
                    "inline_data": {
                        "mime_type": mime,
                        "data": base64.b64encode(ref_path.read_bytes()).decode("ascii"),
                    }
                }
            )

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        f"?key={api_key}"
    )
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Gemini API HTTP {exc.code}: {detail}") from exc

    for candidate in body.get("candidates", []):
        for part in candidate.get("content", {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                return base64.b64decode(inline["data"])
    raise RuntimeError(f"Gemini response did not include an image payload: {json.dumps(body)[:400]}")


def _call_openai_image(packet: dict[str, Any], *, api_key: str, model: str) -> bytes:
    """Call OpenAI Images Generations endpoint using stdlib HTTP."""
    url = "https://api.openai.com/v1/images/generations"
    payload = {
        "model": model,
        "prompt": packet["compiled_prompt"],
        "size": "1024x1536",
        "response_format": "b64_json",
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OpenAI API HTTP {exc.code}: {detail}") from exc

    data = body.get("data", [])
    if data and data[0].get("b64_json"):
        return base64.b64decode(data[0]["b64_json"])
    raise RuntimeError(f"OpenAI response did not contain b64_json image data: {json.dumps(body)[:400]}")


PROVIDERS = {
    "gemini": _call_gemini_image,
    "openai": _call_openai_image,
}


def generate_frames(
    storyboard_path: str | Path,
    *,
    beat_id: str | None = None,
    provider: str = "gemini",
    model: str | None = None,
    out_dir: str | Path | None = None,
    api_key: str | None = None,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """Generate static keyframe PNGs (or prompt packets in dry-run) for storyboard beats.

    Parameters:
        storyboard_path: Path to `<clip_id>.storyboard.json`.
        beat_id: Optional single beat ID (default: all beats in storyboard).
        provider: Image generation provider (`"gemini"` or `"openai"`).
        model: Optional model override (defaults to `DEFAULT_MODELS[provider]`).
        out_dir: Output directory (defaults to `assets/frames/<clip_id>`).
        api_key: Optional explicit API key (otherwise read from env/.env when not dry-run).
        dry_run: Emit exact versioned paths and prompt packets without calling external APIs.

    Returns:
        List of result dictionaries per beat containing `beat_id`, `output_image`,
        `prompt_packet`, `provider`, `model`, and `dry_run`.

    When to reach for it:
        Run in Stage 3 after validating the storyboard and preparing speaker faces.
        Always visually inspect generated keyframes before moving to Stage 4.
    """
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider '{provider}'; choose from {tuple(PROVIDERS.keys())}.")

    packets = compile_storyboard_prompts(storyboard_path, beat_id=beat_id, kind="keyframe")
    resolved_model = model or DEFAULT_MODELS[provider]
    resolved_key = None if dry_run else _require_api_key(provider, api_key)

    results: list[dict[str, Any]] = []
    for packet in packets:
        clip_id = packet["clip_id"]
        b_id = packet["beat_id"]
        target_dir = Path(out_dir) if out_dir else (REPO_ROOT / "assets" / "frames" / clip_id)
        output_png = next_versioned_path(target_dir, b_id, ".png")
        packet_json = output_png.with_suffix(".prompt.json")

        record: dict[str, Any] = {
            "dry_run": dry_run,
            "clip_id": clip_id,
            "beat_id": b_id,
            "provider": provider,
            "model": resolved_model,
            "output_image": str(output_png),
            "output_prompt_packet": str(packet_json),
            "reference_images": packet["reference_images"],
            "prompt_packet": packet,
        }

        if not dry_run:
            assert resolved_key is not None
            image_bytes = PROVIDERS[provider](packet, api_key=resolved_key, model=resolved_model)
            target_dir.mkdir(parents=True, exist_ok=True)
            output_png.write_bytes(image_bytes)
            packet_json.write_text(
                json.dumps(packet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )

        results.append(record)
    return results


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.generate_frame",
        description="Generate versioned Stage 3 keyframes via pluggable API adapters or emit --dry-run prompt packets.",
    )
    parser.add_argument("storyboard", type=Path, help="Path to <clip_id>.storyboard.json")
    parser.add_argument("--beat", default=None, help="Generate only a single beat_id (e.g. beat_01)")
    parser.add_argument(
        "--provider",
        choices=tuple(PROVIDERS.keys()),
        default="gemini",
        help="Image generation provider adapter (default: gemini)",
    )
    parser.add_argument("--model", default=None, help="Override provider model ID")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory (default: assets/frames/<clip_id>)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Output exact prompt packets and versioned target paths without calling external APIs.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        results = generate_frames(
            args.storyboard,
            beat_id=args.beat,
            provider=args.provider,
            model=args.model,
            out_dir=args.out_dir,
            dry_run=args.dry_run,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    label = "[dry-run] Prompt packet(s)" if args.dry_run else "Generated frame(s)"
    print(f"{label}: {len(results)} beat(s) via {args.provider}", file=sys.stderr)
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
