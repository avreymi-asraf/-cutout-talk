<!--
Single source of truth for the repository's visual style contract.
Read by `tools/render_prompt.py` at prompt-compilation time and by agents before
authoring or reviewing any keyframe image, animation prompt, or face cutout.
-->

# Visual Style Contract (Single Source of Truth)

The comedy of these clips depends on deadpan, low-fi restraint: real human faces perched on crude hand-drawn sketchbook stick bodies over completely blank paper. Every extra color, drop shadow, or glossy effect breaks the illusion and dilutes the joke.

## Positive Rules (Mandatory)

- **Canvas:** Completely blank, flat, clean off-white sketchbook paper background (`1080x1920`, `9:16` vertical), matte and completely static across frames.
- **Characters:** Simple, crudely drawn stick-figure bodies sketched in thin uneven black fine-liner ink. Each character consists **strictly** of a flat olive-green doodled t-shirt, thin black stick arms, and thin black stick legs.
- **Heads:** Real photographic faces cleanly cut out with a thin, slightly jagged white paper border (`#FFFFFF`). **Proportional / moderate scale** (~1:2 to 1:2.5 head-to-body height ratio) — expressive and clearly readable, NOT giant bobbleheads.
- **Props:** Simple, minimal black fine-liner ink line drawings only, with zero fill colors.
- **Animation Feel:** Choppy, low-frame-rate stop-motion cadence (`6–8 fps`), subtle line-boil jitter on hand-drawn ink lines only, and stiff cardboard-puppet head bobbing/tilting synced strictly to whoever is speaking.

## Negative Rules (Strict Prohibitions)

- **ZERO drop shadows, soft shadows, ambient occlusion, or shading** around the photographic cutout faces, white paper borders, bodies, or props.
- **NO motion lines, NO arrows, NO squiggles, NO speed lines, NO highlighter marks.**
- **NO colors anywhere on the page** except the flat olive-green t-shirts and the natural photographic skin/hair tones of the cutout faces.
- **NO unintended text, sticky notes, captions, speech bubbles, or gibberish letters** inside the artwork.
- **NO 3D rendering, glossy lighting, gradients, painterly shading, smooth camera motion, or realistic facial morphing.**
- **NO giant bobblehead proportions** (heads must remain proportional/moderate at ~1:2 to 1:2.5 head-to-body height).

## Machine-Readable Prompt Blocks

<!-- BEGIN POSITIVE_CONTRACT -->
VISUAL STYLE CONTRACT (MANDATORY):
- Canvas: Completely blank, flat, clean off-white sketchbook paper background (1080x1920, 9:16 vertical), static across frames.
- Characters: Simple, crudely drawn stick-figure bodies sketched in thin uneven black fine-liner ink. Each character consists strictly of a flat olive-green doodled t-shirt, thin black stick arms, and thin black stick legs.
- Heads: Real photographic faces cleanly cut out with a thin, slightly jagged solid white (#FFFFFF) paper border. Proportional, moderate scale (~1:2 to 1:2.5 head-to-body height ratio — clearly readable and expressive, never giant bobbleheads).
- Props: Simple, minimal black fine-liner ink line drawings only, with zero fill colors.
- Animation Feel (when animated): Choppy 6-8 fps stop-motion cadence, subtle line-boil jitter on ink lines, stiff cardboard-puppet head bobbing/tilting synced to the active speaker.
<!-- END POSITIVE_CONTRACT -->

<!-- BEGIN NEGATIVE_CONTRACT -->
STRICT PROHIBITIONS (DO NOT INCLUDE):
- ZERO drop shadows, soft shadows, cast shadows, or shading around the photographic cutout faces or white paper borders.
- NO motion lines, NO arrows, NO squiggles, NO highlighter marks.
- NO colors anywhere on the page except the flat olive-green t-shirts and the natural photographic faces.
- NO unintended text, sticky notes, speech bubbles, watermarks, or gibberish letters.
- NO 3D rendering, glossy lighting, gradients, smooth camera motion, or realistic facial morphing.
- NO oversized bobblehead proportions.
<!-- END NEGATIVE_CONTRACT -->
