"""Stage 4 dual-mode beat animator: deterministic 2D cutout puppet (offline) + AI I2V wrapper.

Mode `local-cutout` (default for dialogue-heavy beats) runs 100% offline with Pillow +
FFmpeg: it reads the beat's WAV audio RMS envelope and renders an 8 fps stop-motion
video where the active speaker's cutout head tilts and bobs stiffly on speech peaks
and stays still during silence. Mode `i2v` compiles `prompts/03_i2v_animation.md` and
invokes a configured Image-to-Video API (Kling / Runway) or outputs a `--dry-run` packet.

Usage:
    python -m tools.animate_beat assets/storyboards/example_tiny_bed.storyboard.json --beat beat_01 --mode local-cutout --dry-run
    python -m tools.animate_beat assets/storyboards/example_tiny_bed.storyboard.json --beat beat_01 --mode local-cutout
    python -m tools.animate_beat assets/storyboards/example_tiny_bed.storyboard.json --beat beat_02 --mode i2v --provider kling --dry-run
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
import random
import struct
import subprocess
import sys
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any

from PIL import Image

from tools import (
    CANVAS_HEIGHT,
    CANVAS_WIDTH,
    DEFAULT_FPS,
    PAPER_RGB,
    REPO_ROOT,
    VALID_ANIMATION_MODES,
    find_latest_versioned_path,
    load_storyboard,
    next_versioned_path,
    parse_timestamp,
    require_ffmpeg,
    resolve_character_face,
    resolve_repo_path,
)
from tools.render_prompt import compile_beat_prompt

I2V_ENV_VARS = {
    "kling": "KLING_API_KEY",
    "runway": "RUNWAY_API_KEY",
}


def compute_wav_rms_envelope(
    wav_path: str | Path,
    *,
    start_sec: float,
    end_sec: float,
    fps: int = DEFAULT_FPS,
) -> list[float]:
    """Compute normalized `[0.0, 1.0]` per-frame audio RMS values for a beat window.

    Uses Python stdlib `wave` + `struct` on PCM 16-bit WAV audio (as produced by
    `tools/slice_media.py`), so zero paid APIs or external audio packages are needed.
    Normalized against the beat's 90th-percentile peak for consistent head-bob amplitude.
    """
    duration = max(0.0, end_sec - start_sec)
    frame_count = max(1, int(round(duration * fps)))
    path = Path(wav_path)
    if not path.is_file():
        raise FileNotFoundError(f"Beat audio WAV not found: {path}")

    with wave.open(str(path), "rb") as wf:
        sample_rate = wf.getframerate()
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        total_frames = wf.getnframes()
        if sampwidth != 2:
            raise ValueError(
                f"Expected 16-bit PCM WAV (produced by tools/slice_media.py), got {sampwidth * 8}-bit."
            )

        raw_rms: list[float] = []
        for idx in range(frame_count):
            t0 = start_sec + idx / float(fps)
            t1 = min(end_sec, start_sec + (idx + 1) / float(fps))
            f0 = max(0, min(total_frames, int(round(t0 * sample_rate))))
            f1 = max(f0, min(total_frames, int(round(t1 * sample_rate))))
            n_read = f1 - f0
            if n_read <= 0:
                raw_rms.append(0.0)
                continue
            wf.setpos(f0)
            raw_bytes = wf.readframes(n_read)
            sample_count = len(raw_bytes) // 2
            if sample_count == 0:
                raw_rms.append(0.0)
                continue
            samples = struct.unpack(f"<{sample_count}h", raw_bytes)
            if n_channels > 1:
                mono = samples[::n_channels]
            else:
                mono = samples
            mean_sq = sum(s * s for s in mono) / float(len(mono))
            raw_rms.append(math.sqrt(mean_sq) / 32768.0)

    non_zero = sorted(v for v in raw_rms if v > 1e-5)
    if not non_zero:
        return [0.0] * frame_count
    p90 = non_zero[min(len(non_zero) - 1, int(len(non_zero) * 0.90))]
    scale = max(p90, 1e-4)
    return [min(1.0, v / scale) for v in raw_rms]


def _paste_pivoted_cutout(
    canvas: Image.Image,
    face_img: Image.Image,
    *,
    anchor_x: int,
    anchor_y: int,
    scale: float,
    pivot_y: float,
    angle_deg: float,
    hop_px: int,
) -> None:
    """Composite a shadow-free cutout face PNG onto `canvas` with stiff cardboard-puppet tilt/bob."""
    target_h = max(32, int(round(canvas.height * scale)))
    ratio = target_h / float(face_img.height)
    target_w = max(32, int(round(face_img.width * ratio)))
    resized = face_img.resize((target_w, target_h), Image.Resampling.LANCZOS)

    # Rotate around neck pivot near bottom of cutout head for rigid cardboard puppet feel.
    center_x = target_w / 2.0
    center_y = target_h * pivot_y
    rotated = resized.rotate(
        angle_deg,
        resample=Image.Resampling.BICUBIC,
        expand=True,
        center=(center_x, center_y),
    )

    # Align rotated cutout so the neck pivot sits at (anchor_x, anchor_y - hop_px).
    dx_offset = (rotated.width - target_w) / 2.0
    dy_offset = (rotated.height - target_h) / 2.0
    paste_x = int(round(anchor_x - center_x - dx_offset))
    paste_y = int(round(anchor_y - center_y - dy_offset - hop_px))
    canvas.alpha_composite(rotated, dest=(paste_x, paste_y))


def _resolve_beat(storyboard: dict[str, Any], beat_id: str) -> dict[str, Any]:
    for beat in storyboard.get("beats", []):
        if beat.get("beat_id") == beat_id:
            return beat
    raise ValueError(f"Beat '{beat_id}' not found in storyboard '{storyboard.get('clip_id')}'.")


def _prepare_static_background(
    storyboard: dict[str, Any],
    beat: dict[str, Any],
    *,
    scene_path: Path | None,
    width: int,
    height: int,
) -> tuple[Image.Image, Image.Image | None]:
    """Load the static off-white paper canvas and optional ink body/scene overlay layer."""
    paper_ref = storyboard.get("canvas", {}).get("paper")
    paper_file = resolve_repo_path(paper_ref, REPO_ROOT) if paper_ref else None
    if paper_file and paper_file.is_file():
        paper = Image.open(paper_file).convert("RGBA").resize((width, height), Image.Resampling.LANCZOS)
    else:
        paper = Image.new("RGBA", (width, height), (*PAPER_RGB, 255))

    if scene_path and scene_path.is_file():
        scene = Image.open(scene_path).convert("RGBA").resize((width, height), Image.Resampling.LANCZOS)
        return paper, scene

    # Otherwise composite any configured transparent body PNGs onto an ink overlay layer.
    ink_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    has_body = False
    for char in beat.get("characters", []):
        body_ref = char.get("body_asset")
        if body_ref:
            body_file = resolve_repo_path(body_ref, REPO_ROOT)
            if body_file.is_file():
                body_img = Image.open(body_file).convert("RGBA")
                if body_img.size != (width, height):
                    body_img = body_img.resize((width, height), Image.Resampling.LANCZOS)
                ink_layer = Image.alpha_composite(ink_layer, body_img)
                has_body = True
    return paper, (ink_layer if has_body else None)


def animate_local_cutout(
    storyboard_path: str | Path,
    beat_id: str,
    *,
    audio_path: str | Path | None = None,
    scene_path: str | Path | None = None,
    out_path: str | Path | None = None,
    fps: int = DEFAULT_FPS,
    output_fps: int = 24,
    speech_threshold: float = 0.12,
    line_boil_px: int = 1,
    seed: int = 42,
    overwrite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Render an offline 8 fps cardboard-puppet stop-motion MP4 synced to beat WAV audio RMS.

    Parameters:
        storyboard_path: Path to `<clip_id>.storyboard.json`.
        beat_id: Beat identifier to animate (e.g. `"beat_01"`).
        audio_path: Clip WAV path (defaults to `assets/audio/clips/<clip_id>.wav`).
        scene_path: Optional scene/headless-body PNG (auto-discovers latest frame if omitted).
        out_path: Destination MP4 (defaults to `assets/video_beats/<clip_id>/<beat_id>.mp4`
            or next `_v<N>` if it already exists and `overwrite=False`).
        fps: Stop-motion animation cadence (default 8 fps).
        output_fps: Encoded container FPS (default 24; holds each 8 fps stop-motion frame cleanly).
        speech_threshold: Normalized RMS cutoff below which the active speaker stays still.
        line_boil_px: Subtle discrete ink-layer jitter in pixels (0 disables; paper stays static).
        seed: Deterministic seed for stop-motion bob direction and line boil.
        overwrite: Replace existing output file instead of auto-versioning.
        dry_run: Inspect inputs, frame count, and FFmpeg command without rendering.

    Returns:
        Dictionary with `mode`, `clip_id`, `beat_id`, `output_video`, `frame_count`,
        `duration_sec`, `speaking_frames`, `loaded_faces`, and `ffmpeg_command`.
    """
    storyboard = load_storyboard(storyboard_path)
    clip_id = storyboard["clip_id"]
    beat = _resolve_beat(storyboard, beat_id)
    start_sec = parse_timestamp(beat["start"])
    end_sec = parse_timestamp(beat["end"])
    duration_sec = round(end_sec - start_sec, 3)
    if duration_sec <= 0:
        raise ValueError(f"Beat '{beat_id}' has non-positive duration ({duration_sec}s).")

    canvas_cfg = storyboard.get("canvas", {})
    width = int(canvas_cfg.get("width", CANVAS_WIDTH))
    height = int(canvas_cfg.get("height", CANVAS_HEIGHT))
    frame_count = max(1, int(round(duration_sec * fps)))

    resolved_audio = (
        Path(audio_path)
        if audio_path
        else (REPO_ROOT / "assets" / "audio" / "clips" / f"{clip_id}.wav")
    )
    resolved_scene = Path(scene_path) if scene_path else find_latest_versioned_path(
        REPO_ROOT / "assets" / "frames" / clip_id, beat_id, ".png"
    )

    if out_path is None:
        beat_dir = REPO_ROOT / "assets" / "video_beats" / clip_id
        dest = beat_dir / f"{beat_id}.mp4"
    else:
        dest = Path(out_path)
    if dest.exists() and not overwrite:
        dest = next_versioned_path(dest.parent, dest.stem, dest.suffix or ".mp4")

    # Resolve speaker cutout face PNGs referenced in this beat.
    character_layers: list[dict[str, Any]] = []
    for char in beat.get("characters", []):
        sid = char["speaker_id"]
        face_rel = resolve_character_face(storyboard, sid, char.get("expression"))
        face_file = resolve_repo_path(face_rel, REPO_ROOT) if face_rel else None
        character_layers.append(
            {
                "speaker_id": sid,
                "face_path": str(face_file) if face_file else None,
                "face_exists": bool(face_file and face_file.is_file()),
                "head_anchor": char.get(
                    "head_anchor", {"x": width // 2, "y": height // 3, "scale": 0.23, "pivot_y": 0.85}
                ),
            }
        )

    ffmpeg_bin = "ffmpeg" if dry_run else require_ffmpeg("ffmpeg")
    ffmpeg_cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-framerate",
        str(fps),
        "-i",
        "pipe:0",
        "-r",
        str(output_fps),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
        "-movflags",
        "+faststart",
        str(dest),
    ]

    if dry_run:
        return {
            "dry_run": True,
            "mode": "local-cutout",
            "clip_id": clip_id,
            "beat_id": beat_id,
            "duration_sec": duration_sec,
            "fps": fps,
            "output_fps": output_fps,
            "frame_count": frame_count,
            "audio_path": str(resolved_audio),
            "scene_path": str(resolved_scene) if resolved_scene else None,
            "output_video": str(dest),
            "characters": character_layers,
            "ffmpeg_command": ffmpeg_cmd,
        }

    envelope = compute_wav_rms_envelope(
        resolved_audio, start_sec=start_sec, end_sec=end_sec, fps=fps
    )
    paper, ink_layer = _prepare_static_background(
        storyboard, beat, scene_path=resolved_scene, width=width, height=height
    )

    loaded_faces: dict[str, Image.Image] = {}
    for layer in character_layers:
        if layer["face_exists"] and layer["face_path"]:
            loaded_faces[layer["speaker_id"]] = Image.open(layer["face_path"]).convert("RGBA")

    if not loaded_faces:
        print(
            f"WARN: No face cutout PNGs found on disk for {beat_id}; rendering static/line-boil scene only.",
            file=sys.stderr,
        )

    active_speaker = beat.get("active_speaker", "none")
    rng = random.Random(seed)
    dest.parent.mkdir(parents=True, exist_ok=True)

    proc = subprocess.Popen(
        ffmpeg_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None
    speaking_frames = 0
    tilt_sign = 1

    try:
        for frame_idx, rms in enumerate(envelope):
            frame = paper.copy()

            if ink_layer is not None:
                if line_boil_px > 0:
                    jx = rng.randint(-line_boil_px, line_boil_px)
                    jy = rng.randint(-line_boil_px, line_boil_px)
                    frame.alpha_composite(ink_layer, dest=(jx, jy))
                else:
                    frame.alpha_composite(ink_layer)

            is_speaking = rms > speech_threshold
            if is_speaking:
                speaking_frames += 1
                if frame_idx % 2 == 0:
                    tilt_sign *= -1

            for layer in character_layers:
                sid = layer["speaker_id"]
                face_img = loaded_faces.get(sid)
                if face_img is None:
                    continue
                anchor = layer["head_anchor"]
                if sid == active_speaker and is_speaking:
                    # Stiff cardboard puppet tilt & vertical hop proportional to audio RMS.
                    angle_deg = tilt_sign * (3.5 + 7.5 * rms)
                    hop_px = int(round(4 + 12 * rms))
                else:
                    angle_deg = 0.0
                    hop_px = 0
                _paste_pivoted_cutout(
                    frame,
                    face_img,
                    anchor_x=int(anchor["x"]),
                    anchor_y=int(anchor["y"]),
                    scale=float(anchor.get("scale", 0.23)),
                    pivot_y=float(anchor.get("pivot_y", 0.85)),
                    angle_deg=angle_deg,
                    hop_px=hop_px,
                )

            proc.stdin.write(frame.convert("RGB").tobytes())
    finally:
        proc.stdin.close()

    stderr_bytes = proc.stderr.read() if proc.stderr else b""
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg local-cutout render failed:\n{stderr_bytes.decode('utf-8', errors='replace')}")

    return {
        "dry_run": False,
        "mode": "local-cutout",
        "clip_id": clip_id,
        "beat_id": beat_id,
        "duration_sec": duration_sec,
        "fps": fps,
        "output_fps": output_fps,
        "frame_count": len(envelope),
        "speaking_frames": speaking_frames,
        "loaded_faces": sorted(loaded_faces.keys()),
        "output_video": str(dest),
    }


def _load_dotenv_if_available() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(REPO_ROOT / ".env", override=False)


def animate_i2v(
    storyboard_path: str | Path,
    beat_id: str,
    *,
    scene_path: str | Path | None = None,
    provider: str = "kling",
    out_path: str | Path | None = None,
    api_key: str | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Compile `prompts/03_i2v_animation.md` and submit an AI Image-to-Video beat job.

    Use for physical gag beats (e.g., sliding a door under a mattress). For dialogue-heavy
    beats where timing to spoken audio matters most, use `animate_local_cutout` instead.
    """
    if provider not in I2V_ENV_VARS:
        raise ValueError(f"Unsupported I2V provider '{provider}'; choose from {tuple(I2V_ENV_VARS.keys())}.")

    storyboard = load_storyboard(storyboard_path)
    clip_id = storyboard["clip_id"]
    beat = _resolve_beat(storyboard, beat_id)
    packet = compile_beat_prompt(storyboard, beat, kind="i2v")

    keyframe = (
        Path(scene_path)
        if scene_path
        else find_latest_versioned_path(REPO_ROOT / "assets" / "frames" / clip_id, beat_id, ".png")
    )
    if out_path is None:
        dest = REPO_ROOT / "assets" / "video_beats" / clip_id / f"{beat_id}.mp4"
    else:
        dest = Path(out_path)
    if dest.exists() and not overwrite:
        dest = next_versioned_path(dest.parent, dest.stem, dest.suffix or ".mp4")

    endpoint = (
        "https://api.klingai.com/v1/videos/image2video"
        if provider == "kling"
        else "https://api.dev.runwayml.com/v1/image_to_video"
    )

    if dry_run:
        return {
            "dry_run": True,
            "mode": "i2v",
            "provider": provider,
            "endpoint": endpoint,
            "clip_id": clip_id,
            "beat_id": beat_id,
            "input_keyframe": str(keyframe) if keyframe else None,
            "output_video": str(dest),
            "duration_sec": packet["duration_sec"],
            "prompt_packet": packet,
        }

    if not keyframe or not keyframe.is_file():
        raise FileNotFoundError(
            f"Keyframe image required for I2V mode was not found for '{beat_id}'. "
            "Run Stage 3 (`tools/generate_frame.py`) or pass --scene <path>."
        )

    _load_dotenv_if_available()
    env_var = I2V_ENV_VARS[provider]
    resolved_key = api_key or os.environ.get(env_var, "").strip()
    if not resolved_key or resolved_key.startswith("<YOUR_"):
        raise RuntimeError(
            f"Missing API key for I2V provider '{provider}'. Set {env_var} in your environment "
            "or .env (see .env.example), or run with --mode local-cutout / --dry-run."
        )

    image_b64 = base64.b64encode(keyframe.read_bytes()).decode("ascii")
    if provider == "kling":
        payload = {
            "model_name": "kling-v1-6",
            "image": image_b64,
            "prompt": packet["compiled_prompt"],
            "negative_prompt": packet["negative_contract"],
            "duration": "5" if packet["duration_sec"] <= 5 else "10",
            "aspect_ratio": "9:16",
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {resolved_key}",
        }
    else:
        payload = {
            "model": "gen3a_turbo",
            "promptImage": f"data:image/png;base64,{image_b64}",
            "promptText": packet["compiled_prompt"],
            "duration": 5 if packet["duration_sec"] <= 5 else 10,
            "ratio": "768:1280",
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {resolved_key}",
            "X-Runway-Version": "2024-11-06",
        }

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            response_body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{provider} I2V API HTTP {exc.code}: {detail}") from exc

    dest.parent.mkdir(parents=True, exist_ok=True)
    job_file = dest.with_suffix(".i2v_job.json")
    job_file.write_text(
        json.dumps({"provider": provider, "response": response_body, "target_video": str(dest)}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    return {
        "dry_run": False,
        "mode": "i2v",
        "provider": provider,
        "clip_id": clip_id,
        "beat_id": beat_id,
        "job_file": str(job_file),
        "output_video": str(dest),
        "api_response": response_body,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.animate_beat",
        description="Animate a single storyboard beat via offline 2D local-cutout mode or AI I2V API.",
    )
    parser.add_argument("storyboard", type=Path, help="Path to <clip_id>.storyboard.json")
    parser.add_argument("--beat", required=True, help="Beat ID to animate (e.g. beat_01)")
    parser.add_argument(
        "--mode",
        choices=VALID_ANIMATION_MODES,
        default=None,
        help="Animation mode override (defaults to the beat's storyboard animation_mode)",
    )
    parser.add_argument("--audio", type=Path, default=None, help="Clip WAV audio path (local-cutout mode)")
    parser.add_argument("--scene", type=Path, default=None, help="Scene/keyframe PNG override")
    parser.add_argument("--fps", type=int, default=DEFAULT_FPS, help="Stop-motion cadence fps (default: 8)")
    parser.add_argument(
        "--output-fps",
        type=int,
        default=24,
        help="Encoded container fps holding each stop-motion frame (default: 24)",
    )
    parser.add_argument(
        "--provider",
        choices=tuple(I2V_ENV_VARS.keys()),
        default="kling",
        help="I2V API provider when --mode i2v (default: kling)",
    )
    parser.add_argument("-o", "--out", type=Path, default=None, help="Output MP4 path")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing output file")
    parser.add_argument("--dry-run", action="store_true", help="Preview render/API plan without executing")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        storyboard = load_storyboard(args.storyboard)
        beat = _resolve_beat(storyboard, args.beat)
        mode = args.mode or beat.get("animation_mode", "local-cutout")

        if mode == "local-cutout":
            result = animate_local_cutout(
                args.storyboard,
                args.beat,
                audio_path=args.audio,
                scene_path=args.scene,
                out_path=args.out,
                fps=args.fps,
                output_fps=args.output_fps,
                seed=args.seed,
                overwrite=args.overwrite,
                dry_run=args.dry_run,
            )
        else:
            result = animate_i2v(
                args.storyboard,
                args.beat,
                scene_path=args.scene,
                provider=args.provider,
                out_path=args.out,
                overwrite=args.overwrite,
                dry_run=args.dry_run,
            )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    status = "[dry-run] Planned beat animation" if args.dry_run else "Animated beat"
    print(f"{status}: {result['beat_id']} ({result['mode']}) -> {result['output_video']}", file=sys.stderr)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
