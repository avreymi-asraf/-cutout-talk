<!--
Stage 3 parameterized keyframe image-generation template.
Compiled by `tools/render_prompt.py` together with `prompts/style_contract.md`
and a clip's `.storyboard.json`. Supports `full-scene` (with photographic face
references) and `headless-body` (blank space above collars for local 2D cutout
compositing) modes.
-->

# Keyframe Image Generation Prompt

Clip: {{CLIP_ID}} ({{CLIP_TITLE}})
Beat: {{BEAT_ID}} ({{BEAT_START}} -> {{BEAT_END}}, active speaker: {{ACTIVE_SPEAKER}})
Canvas: {{CANVAS_WIDTH}}x{{CANVAS_HEIGHT}} (9:16 vertical)
Keyframe Mode: {{KEYFRAME_MODE}}

{{POSITIVE_CONTRACT}}

MODE INSTRUCTIONS:
{{MODE_INSTRUCTIONS}}

SCENE COMPOSITION:
- Summary: {{SCENE_DESCRIPTION}}
- Dialogue beat context (visual mood only — DO NOT render any text): {{DIALOGUE_SUMMARY}}
- Framing & Safe Zone: {{CAMERA_NOTES}} Keep all characters and props in the middle-upper 75% of the 9:16 vertical page so the bottom 20% remains completely blank off-white paper for subtitles.

CHARACTERS:
{{CHARACTERS_BLOCK}}

PROPS (thin uneven black fine-liner ink outlines ONLY, zero fill colors):
{{PROPS_BLOCK}}

REFERENCE IMAGES TO ATTACH:
{{REFERENCES_BLOCK}}

{{NEGATIVE_CONTRACT}}
