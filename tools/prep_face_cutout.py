"""Stage 2 speaker asset processor: adds a thin jagged white paper cutout border.

Takes a transparent PNG speaker face cutout, normalizes its height, expands the
alpha silhouette with a deterministic scissors-cut jagged contour filled in solid
flat `#FFFFFF` white with ZERO drop shadow or feathering, and saves to `assets/base/faces/`.

Usage:
    python -m tools.prep_face_cutout raw_face.png -o assets/base/faces/narrator_neutral.png
    python -m tools.prep_face_cutout raw_face.png --border-px 12 --jaggedness 0.4 --dry-run
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

from tools import REPO_ROOT, next_versioned_path


def _build_jagged_paper_border(
    alpha_mask: Image.Image,
    *,
    border_px: int,
    jaggedness: float,
    seed: int,
) -> Image.Image:
    """Create a crisp binary alpha mask of a thin, slightly jagged white paper border.

    Combines an inner uniform morphological dilation (so no hair/ear detail loses its
    border) with a radially sampled, slightly jagged outer polygon around the face
    silhouette so edges look hand-cut with scissors rather than digitally feathered.
    """
    width, height = alpha_mask.size
    binary = alpha_mask.point(lambda p: 255 if p > 20 else 0, mode="L")

    # Inner safety border guarantees complete coverage around tight concave contours.
    inner_radius = max(1, int(round(border_px * 0.65)))
    kernel_inner = inner_radius * 2 + 1
    inner_mask = binary.filter(ImageFilter.MaxFilter(size=kernel_inner))

    # Full dilated mask gives the outer envelope to sample organic scissors vertices.
    kernel_outer = max(3, border_px * 2 + 1)
    outer_mask = binary.filter(ImageFilter.MaxFilter(size=kernel_outer))

    # Compute silhouette centroid from binary pixels.
    bbox = binary.getbbox()
    if not bbox:
        raise ValueError("Input image is completely transparent (no face pixels found).")
    cx = (bbox[0] + bbox[2]) / 2.0
    cy = (bbox[1] + bbox[3]) / 2.0

    # Sample outer boundary radii along discrete angles and add deterministic hand-cut jitter.
    rng = random.Random(seed)
    num_rays = max(36, min(96, int(round((width + height) / 14))))
    max_r = math.hypot(width, height)
    outer_px = outer_mask.load()
    polygon: list[tuple[float, float]] = []

    for i in range(num_rays):
        angle = (2.0 * math.pi * i) / num_rays
        dx = math.cos(angle)
        dy = math.sin(angle)
        farthest = 0.0
        # Walk outward in 2px steps to capture the true outer boundary along this ray.
        step = 2.0
        r = 0.0
        while r <= max_r:
            px = int(round(cx + dx * r))
            py = int(round(cy + dy * r))
            if px < 0 or px >= width or py < 0 or py >= height:
                break
            if outer_px[px, py] > 0:
                farthest = r
            r += step

        if farthest > 0.0:
            jitter = rng.uniform(-jaggedness, jaggedness) * border_px * 0.55
            final_r = max(1.0, farthest + jitter)
            polygon.append((cx + dx * final_r, cy + dy * final_r))

    jagged_layer = Image.new("L", (width, height), 0)
    if len(polygon) >= 3:
        draw = ImageDraw.Draw(jagged_layer)
        draw.polygon(polygon, fill=255)

    # Intersect jagged polygon with slightly over-dilated mask so deep concavities stay tight,
    # then union with inner_mask so the white paper border never breaks.
    clamp_kernel = max(3, int(round(border_px * 1.45)) * 2 + 1)
    clamp_mask = binary.filter(ImageFilter.MaxFilter(size=clamp_kernel))

    jagged_bytes = jagged_layer.tobytes()
    clamp_bytes = clamp_mask.tobytes()
    inner_bytes = inner_mask.tobytes()
    merged = bytes(
        255 if (inner_bytes[idx] or (jagged_bytes[idx] and clamp_bytes[idx])) else 0
        for idx in range(len(inner_bytes))
    )
    return Image.frombytes("L", (width, height), merged)


def prep_face_cutout(
    input_path: str | Path,
    *,
    output_path: str | Path | None = None,
    border_px: int = 10,
    jaggedness: float = 0.35,
    target_height: int = 512,
    seed: int = 42,
    overwrite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Process a transparent PNG speaker portrait into a normalized paper-cutout PNG.

    Parameters:
        input_path: Transparent RGBA PNG of a speaker's face (background already removed).
        output_path: Destination PNG path (defaults to `assets/base/faces/<stem>.png`).
        border_px: White paper cutout border thickness in pixels at `target_height`.
        jaggedness: Organic scissors-cut roughness in `[0.0, 1.0]` (default 0.35).
        target_height: Normalized output face height in pixels (default 512).
        seed: Deterministic RNG seed for reproducible jagged contour.
        overwrite: Replace `output_path` if it exists; otherwise create `_v<N>` version.
        dry_run: Validate input transparency and return planned dimensions without writing.

    Returns:
        Dictionary with `input_path`, `output_path`, `size`, `border_px`, and `dry_run`.

    What it does NOT handle:
        Background removal from opaque photos — feed it an already-transparent RGBA PNG.
        Never adds drop shadows, soft shadows, or glow around the white border.
    """
    src = Path(input_path)
    if not src.is_file():
        raise FileNotFoundError(f"Face cutout input not found: {src}")
    if border_px < 1:
        raise ValueError(f"border_px must be >= 1, got {border_px}")
    if not (0.0 <= jaggedness <= 1.0):
        raise ValueError(f"jaggedness must be between 0.0 and 1.0, got {jaggedness}")

    img = Image.open(src).convert("RGBA")
    alpha = img.getchannel("A")
    alpha_min, alpha_max = alpha.getextrema()
    if alpha_min == 255:
        raise ValueError(
            f"Input image '{src}' has no transparent pixels (solid opaque background). "
            "Remove the background first so the face has an alpha channel."
        )
    if alpha_max == 0:
        raise ValueError(f"Input image '{src}' is completely empty/transparent.")

    bbox = alpha.getbbox()
    if not bbox:
        raise ValueError(f"No opaque face pixels found in '{src}'.")
    cropped = img.crop(bbox)

    # Normalize face height while preserving aspect ratio.
    scale = target_height / float(cropped.height)
    new_w = max(1, int(round(cropped.width * scale)))
    new_h = max(1, int(round(cropped.height * scale)))
    resized = cropped.resize((new_w, new_h), Image.Resampling.LANCZOS)

    pad = int(math.ceil(border_px * 2.0)) + 4
    canvas_w = new_w + pad * 2
    canvas_h = new_h + pad * 2

    if output_path is None:
        dest = REPO_ROOT / "assets" / "base" / "faces" / f"{src.stem}.png"
    else:
        dest = Path(output_path)

    if dest.exists() and not overwrite:
        dest = next_versioned_path(dest.parent, dest.stem, dest.suffix or ".png")

    if dry_run:
        return {
            "dry_run": True,
            "input_path": str(src),
            "output_path": str(dest),
            "output_size": [canvas_w, canvas_h],
            "border_px": border_px,
            "jaggedness": jaggedness,
            "shadow": "none",
        }

    padded_face = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    padded_face.paste(resized, (pad, pad))

    border_mask = _build_jagged_paper_border(
        padded_face.getchannel("A"),
        border_px=border_px,
        jaggedness=jaggedness,
        seed=seed,
    )

    # Flat solid #FFFFFF paper cutout backing with ZERO shadow or feathering.
    paper_border = Image.new("RGBA", (canvas_w, canvas_h), (255, 255, 255, 0))
    paper_border.putalpha(border_mask)

    composite = Image.alpha_composite(paper_border, padded_face)
    dest.parent.mkdir(parents=True, exist_ok=True)
    composite.save(dest, format="PNG", optimize=True)

    return {
        "dry_run": False,
        "input_path": str(src),
        "output_path": str(dest),
        "output_size": [canvas_w, canvas_h],
        "border_px": border_px,
        "jaggedness": jaggedness,
        "shadow": "none",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.prep_face_cutout",
        description="Add a thin, slightly jagged solid-white paper border (zero shadow) to a transparent face PNG.",
    )
    parser.add_argument("input", type=Path, help="Transparent RGBA PNG face cutout")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Destination PNG path (default: assets/base/faces/<stem>.png)",
    )
    parser.add_argument(
        "--border-px",
        type=int,
        default=10,
        help="Solid white paper border thickness in pixels (default: 10)",
    )
    parser.add_argument(
        "--jaggedness",
        type=float,
        default=0.35,
        help="Scissors-cut contour jaggedness in [0.0, 1.0] (default: 0.35)",
    )
    parser.add_argument(
        "--target-height",
        type=int,
        default=512,
        help="Normalized face height in pixels before padding (default: 512)",
    )
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite output if it exists instead of creating _v<N>.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate input image and preview output dimensions without writing.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = prep_face_cutout(
            args.input,
            output_path=args.output,
            border_px=args.border_px,
            jaggedness=args.jaggedness,
            target_height=args.target_height,
            seed=args.seed,
            overwrite=args.overwrite,
            dry_run=args.dry_run,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    status = "[dry-run] Planned face cutout" if args.dry_run else "Saved face cutout"
    print(f"{status}: {result['output_path']} ({result['output_size'][0]}x{result['output_size'][1]})", file=sys.stderr)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
