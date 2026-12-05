<!--
Stage 4 Image-to-Video (I2V) prompt template for physical gag beats.
Compiled by `tools/render_prompt.py --kind i2v` together with
`prompts/style_contract.md` and consumed by `tools/animate_beat.py --mode i2v`.
-->

# Image-to-Video Stop-Motion Animation Prompt

Clip: {{CLIP_ID}} ({{CLIP_TITLE}})
Beat: {{BEAT_ID}} ({{BEAT_START}} -> {{BEAT_END}}, duration: {{BEAT_DURATION}}s)
Active Speaker: {{ACTIVE_SPEAKER}}
Target Cadence: {{FPS}} fps choppy stop-motion (9:16 vertical, {{CANVAS_WIDTH}}x{{CANVAS_HEIGHT}})

{{POSITIVE_CONTRACT}}

ANIMATION DIRECTIVE:
- Animate strictly from the provided static keyframe image with a stiff, choppy 6-8 fps paper-cutout stop-motion feel.
- Locked-off static camera on the flat off-white sketchbook paper background: ZERO camera pan, zoom, dolly, shake, or perspective drift.
- Photographic cutout heads remain completely rigid cardboard cutouts (NO lip-sync morphing, NO realistic eye blinking or muscle deformation, NO warping of the white paper cutout border).
- Active speaker ({{ACTIVE_SPEAKER}}) performs stiff, discrete cardboard-puppet head bobs/tilts synced to speech rhythm; inactive characters remain mostly still with only minimal 6-8 fps hand-drawn ink line-boil jitter.
- Scene action: {{SCENE_DESCRIPTION}}
- Characters in beat:
{{CHARACTERS_BLOCK}}
- Props in motion (minimal black fine-liner ink only, choppy stop-motion steps):
{{PROPS_BLOCK}}
- Framing: {{CAMERA_NOTES}}

{{NEGATIVE_CONTRACT}}
