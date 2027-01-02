# Outfit planning and ranking

`intelligence/styling.py` implements typed candidate generation, source retrieval, constraint filtering,
explainable ranking and prompt serialization. `auto_styling` defaults false. The existing shoot API
currently enables it only with `style_id="none"`, the `studio-white` preset, realistic mode and no locked
reference/model mode. Its admin feature flag must also be enabled. Other combinations are rejected
before a shoot credit hold. The reference-only customer shoot UI has not gained an unreferenced mode.

The uploaded garment profile and garment ID are the immutable anchor. Supporting components use a
closed category/colour/fit/slot schema. A compatibility-rule fallback enumerates component types and
neutral palettes by anchor category; it does not hardcode the example outfits in the product brief.
Approved complete outfit observations can supply additional candidates. Hidden/non-editable regions
are removed before ranking; a half-body context never requests footwear. With styling off or no allowed
edit regions the result explicitly preserves existing clothes and contributes no prompt instructions.

Weights are versioned (`outfit-rules-v1`) and stored in intelligence controls. Missing historical acceptance,
fit, season or preference evidence is omitted and remaining rule weights are normalized. Supported trend
evidence adds a bounded explicit bonus; absence is not a negative training label. Scores are descriptive
heuristics, not probabilities or calibrated confidence. The full candidate list, selected plan, score
breakdown, strategy and evidence IDs are recorded in output generation metadata. No trained outfit
ranking model is claimed.

The selected plan is appended to the existing prompt through validated component vocabulary, below
mandatory product rules; its version is appended to the recorded prompt strategy version. Locked and
identity shoots record their actual builder version rather than the legacy builder's version.
No external document text becomes instructions. A current
`styling_color` request overrides historical colour preferences. Retrieval/planning failure preserves the
existing generation path; it cannot add a provider call or debit credits.

Example API request extension for an otherwise valid existing Studio White shoot:

```json
{"style_id":"none","auto_styling":true,"styling_color":"black"}
```

Do not send that extension to the model/reference shoot: approved masks for supporting-clothing edits
are absent. No new code weakens face, pose, background, framing or anchor locks. Neural compatibility,
rich silhouette/fabric/occasion reasoning, learned outfit ranking and customer UI activation remain partial
or blocked. Tests in `test_intelligence_styling.py` exercise the actual existing generation-to-prompt path
with explicit test providers, including unchanged credits after a referenced styling refusal.
