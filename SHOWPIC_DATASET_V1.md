# ShowPic Dataset v1

One record per generated image, derived from the production tables by the `v_generation_record_v1` view
(`backend/alembic/versions/0009_dataset_v1.py`) and exported by `backend/app/scripts/export_dataset.py`. The view is
the single definition of a record; the exporter adds deduplication, the `split` column and the manifest.

A second unit, `--unit attempt`, has one record per **stored image of an output slot**, including the images a redo
replaced (table `output_attempts`, view `v_generation_attempt_v1`, migration 0010). It is built on the record view,
so it inherits every filter, privacy gate and scrub below; see section 2b.

A third unit, `--unit correction`, has one record per **corrected regeneration**; see section 2c.

## 1. Purpose & intended use

The dataset describes what was asked for (garment, model, preset, look, prompt), what was generated (provider, model,
seed, QA), what it cost, and what the brand did with the result (kept it, asked for a redo, left it). It is meant for:

- **QA-score predictor**: predict `qa_score` / `output_status` from the inputs, to skip or retry generations early.
- **Prompt / preset ranker**: rank presets, looks and prompt modes by keep rate for a garment category.
- **Cost and latency estimator**: predict `cost_usd`, `shoot_cost_usd` and `shoot_latency_ms_p50` before a shoot runs.
- **Keep-rate forecasting**: forecast how many images of a shoot will be kept, for credit holds and capacity planning.

**Out of scope.** Anything involving a person's likeness: training or evaluating face, identity or body models,
generating images of a specific person, or matching records to people. Re-identification of any kind, including of
workspaces (`workspace_hash` exists for grouping and skew analysis, not to be joined back to tenants) and of the brand
models behind `brand_model_id`. Image-generation training: the export holds no pixels, and fetching them through
`output_id` for that purpose is not an intended use of this release.

## 2. Record schema

Types are the parquet types (`records.jsonl` carries the same values; JSON columns are nested objects there and JSON
text in parquet). "Null" says whether the column can be NULL; numeric columns are never coerced to 0.

| Column | Type | Source | Null | Meaning |
|---|---|---|---|---|
| `output_id` | string (UUID) | `outputs.id` | no | The record's id; resolves to the image inside ShowPic only. |
| `shoot_id` | string (UUID) | `outputs.shoot_id` | no | The shoot (batch of N images) this image belongs to. |
| `garment_id` | string (UUID) | `shoots.garment_id` | yes | The garment photographed; the split group key. |
| `brand_model_id` | string (UUID) | `shoots.brand_model_id` | yes | The brand or house model used, if any. |
| `preset_id` | string (UUID) | `shoots.preset_id` | no | The preset row. |
| `workspace_hash` | string (64 hex) | `sha256(outputs.workspace_id ‖ salt)` | no | Salted tenant hash; never the raw id. |
| `created_at` | timestamp (UTC) | `outputs.created_at` | no | When the output row was created; the export window filters on it. |
| `position` | int32 | `outputs.position` | no | Index of the image within its shoot. |
| `tool` | string | `shoots.tool` | no | `photoshoot`, or with `--include-generated-tool-inputs` the real tool name (`change_pose`, `enhance_image`, ...). |
| `tool_params` | JSON | `shoots.params`, scrubbed | yes | A tool run's own parameters; NULL for photoshoots. Legacy `*_reference_key` params (upload keys) are removed. |
| `root_shoot_id` | string (UUID) | lineage via `preset_snapshot.source_output_id` | no | The photoshoot the image descends from (a photoshoot row: its own shoot). |
| `root_garment_id` | string (UUID) | `shoots.garment_id` of the root | yes | The garment of that photoshoot; the split group key. |
| `garment_category` | string | `garments.category` | yes | Garment category (top, dress, jeans, ...). |
| `garment_attributes` | JSON | `garments.garment_json` | yes | Attributes read from the garment photo. |
| `garment_confirmed` | bool | `garments.confirmed` | yes | Whether the brand confirmed those attributes. |
| `garment_input_quality` | JSON | `garments.input_quality` | yes | Input checks (size, blur) of the garment photo. |
| `model_attributes` | JSON | `brand_models.attributes` | yes | Appearance attributes of the brand/house model. |
| `model_is_house` | bool | `brand_models.is_house` | yes | Curated house model rather than a brand's own model. |
| `model_ref_mode` | string | `shoots.model_ref_mode` | no | `inspiration` (new face) or `same_person` (keep identity). |
| `model_consent_confirmed` | bool | `brand_models.consent_confirmed` | yes | Consent record of the brand model. |
| `preset_slug` | string | `presets.slug` | yes | Preset identifier. NULL for tool runs (their `preset_id` points at studio-white only to satisfy a foreign key). |
| `preset_kind` | string | `presets.kind` | yes | `studio`, `lifestyle` or `flatlay`; NULL for tool runs. |
| `preset_version` | int32 | `presets.version` | yes | The preset's **current** version; the version at shoot time is in `preset_snapshot.version`. NULL for tool runs. |
| `preset_snapshot` | JSON | `shoots.preset_snapshot` | no | The preset as it was when the shoot was created (a tool run: its tool, source output and inputs). |
| `look` | JSON | `shoots.look` | no | Styling and model appearance options chosen for the shoot. |
| `resolved_look` | JSON | `outputs.generation_meta.resolved_look`, else `shoots.look` | no | The look used for **this image**: `vary_model` applied (region, gender, body type, hair), unknown values as `any`; appearance fields are `brand_model` when a brand model's photos set the person and `no_model` for flat lays. Recorded since migration 0012; older rows fall back to the shoot's look. |
| `look_source` | string | derived | no | `image` (recorded per image) or `shoot` (fallback to `look`). Replaced attempts are always `shoot`. |
| `reference_roles` | list\<string\> | distinct `shoots.references[].role` | no | Roles of the shoot's reference photos (model/outfit/pose); never their keys. May be empty. |
| `reference_count` | int32 | `jsonb_array_length(shoots.references)` | no | Number of reference photos. |
| `prompt_mode` | string | `shoots.prompt_mode` | no | `realistic` (our prompt) or `custom` (brand's scene text). |
| `prompt_text` | string | `outputs.prompt` | yes | The full prompt sent to the provider (contains the custom scene text when `custom`). |
| `has_custom_prompt` | bool | `shoots.custom_prompt IS NOT NULL` | no | Whether the brand wrote its own scene. |
| `seed` | int64 | `outputs.seed` | yes | **Not a seed, despite the name**: a random number drawn per try (`attempt_nonce` in code). It is never sent to the image provider (OpenAI's image edit API takes no seed), so an output can **not** be reproduced from it. Use it only to tell tries apart. |
| `provider` | string | `outputs.provider` | yes | Image provider. |
| `model_name` | string | `outputs.model` | yes | Image model. |
| `generation_meta` | JSON | `outputs.generation_meta`, scrubbed | no | Prompt version, preset, look, style reference, provider meta. `references` (storage keys) and `preview.owner` (a user id) are removed. Since prompt version `2026-12-23.1` also `style_strength` (`match` / `light_only` / `loose`) and `input_image_sizes` (`[w, h]` per input image, same order as `input_images`). |
| `output_status` | string | `outputs.status` | no | `ready`, `needs_review` or `failed`. |
| `qa_score` | float64 | `outputs.qa_score` | yes | Automatic QA score in [0, 1]. |
| `qa_details` | JSON | `outputs.qa_details` | no | QA breakdown (colour, print, attempts, low_confidence). Since prompt version `2026-12-23.1` also `garment_score` (garment-only score), `style_match` (photography vs the style reference, measured on the background; not in `score` while `QA_STYLE_WEIGHT` is 0) and `tries` (score, garment and style score, provider and QA time of every try, including the one not kept). `attempts` is the number of the kept try, not the number of tries. |
| `redo_count` | int32 | `outputs.redo_count` | no | Redos requested on this output slot. |
| `redo_reasons` | JSON | `outputs.redo_reasons`, scrubbed | no | List of `{reason, at}`; the previous image's key and the free-text note are removed. |
| `kept_at` | timestamp (UTC) | `outputs.kept_at` | yes | When the brand kept the image. |
| `label` | string | derived (section 3) | no | `keep`, `redo`, `reject` or `unlabeled`. |
| `cost_usd` | float64 | `outputs.cost_usd` | no | Provider cost of this output slot, **including every redo attempt**. |
| `shoot_cost_usd` | float64 | `sum(provider_calls.cost_usd)` per shoot | yes | All provider calls of the shoot; NULL when none were recorded. |
| `shoot_latency_ms_p50` | float64 | `percentile_cont(0.5)` of `provider_calls.latency_ms` | yes | Median provider latency of the shoot. |
| `provider_call_count` | int64 | `count(provider_calls)` per shoot | no | 0 when none were recorded. |
| `shoot_attempts` | int32 | `shoots.attempts` | no | Times a worker claimed the shoot (retries after crashes/timeouts). |
| `image_sha256` | string (64 hex) | `outputs.image_sha256` | yes | SHA-256 of the stored image bytes (exact dedup). NULL until hashed. |
| `image_phash` | int64 | `outputs.image_phash` | yes | 64-bit DCT perceptual hash, two's-complement signed (near dedup). |
| `signature` | list\<float32\> (64) | `outputs.signature` | yes | Colour/print signature used by QA (semantic dedup). |
| `split` | string | exporter (section 6) | no | `train`, `val` or `test`. |

There is no `image_key` column: storage keys have the form `ws/{workspace_id}/...` and would leak the raw workspace id.

## 2b. Attempt records (`--unit attempt`)

`output_attempts` keeps every stored image of an output slot: the pipeline appends a row in the same transaction that
writes `outputs.image_key`, and on a redo it marks the previous row `replaced_by_redo` with the redo reason. Older
outputs are filled by `python -m app.scripts.backfill_output_attempts` from the output row and from
`redo_reasons[].previous_key` where the old image is still stored. A missing old image is skipped and counted, never
invented, and leaves a gap in `attempt_no`. Old attempts carry only their image, hashes and redo reason: their prompt,
seed, model, QA and cost were overwritten by the redo. Their `created_at` is estimated from the redo history.

Attempt records have the output record's columns from `output_id` to `prompt_text`, then:

| Column | Type | Source | Null | Meaning |
|---|---|---|---|---|
| `attempt_id` | string (UUID) | `output_attempts.id` | no | The record's id (first column). |
| `attempt_no` | int32 | `output_attempts.attempt_no` | no | 1, 2, ... within the slot (second column). |
| `outcome` | string | `output_attempts.outcome` | no | `current` or `replaced_by_redo` (third column). |
| `created_at` | timestamp (UTC) | `output_attempts.created_at` | no | When this attempt was generated; the export window filters on it. |
| `prompt_text`, `prompt_version`, `seed`, `provider`, `model_name` | | `output_attempts` | yes | As generated for this attempt (`seed` is the per-try nonce, not reproducibility data: see above). |
| `has_custom_prompt` | bool | `shoots.custom_prompt IS NOT NULL` | no | As in the output record. |
| `output_status`, `kept_at` | | `outputs` | yes | The slot's status and keep time; NULL for replaced attempts. |
| `qa_score`, `qa_details` | | `output_attempts` | yes / no | QA **at generation time** (rescoring updates only `outputs`). |
| `redo_reason` | string | `output_attempts.redo_reason` | yes | The `RedoReason` code (`colour`, `logo`, `print`, `fit`, `face`, `pose`, `background`, `other`) that replaced it. |
| `label` | string | derived | no | `rejected_by_redo:<reason>` for replaced attempts, else the output label (section 3). |
| `cost_usd` | float64 | `output_attempts.cost_usd` | yes | This attempt alone (not cumulative); NULL when unknown (backfilled after redos). |
| `timings` | JSON | `output_attempts.timings` | no | `generate_ms`, `provider_latency_ms` (the kept try only), `qa_tries`, `total_ms`; since 2026-12-23 also `provider_ms` and `qa_ms` (every try), `preview_ms`, `fingerprint_ms`, `upload_ms`. Before 2026-12-23 `qa_tries` was the number of the kept try, so it undercounts runs where the first try was kept after a retry. `{"backfilled": true}` for old rows. |
| `shoot_cost_usd` … `shoot_attempts` | | as in the output record | | |
| `image_sha256`, `image_phash` | | `output_attempts` | yes | Hashes of this attempt's image. |
| `split` | string | exporter | no | As in the output record. |

There is no `signature`, `generation_meta`, `redo_count` or `redo_reasons` column, so `--dedup semantic` is not
available for attempts.

## 2c. Correction records (`--unit correction`)

One record per regeneration that was made from customer feedback (table `correction_outcomes`, view
`v_correction_pair_v1`, migration 0025). It joins the attempt before, the feedback, the attempt after, the measured
checks and the customer's answer. Use `--dedup off` or `--dedup exact`.

- **Consent:** only workspaces with the general consent and a separate training consent given after it. Deleted
  feedback is not in the view.
- **`preferred`:** `after` when the customer answered yes or partially, otherwise empty. "No" does not prove that the
  version before was better. **`verified_improvement`** needs a yes and no check that got worse.
- **`feedback_text`:** the customer's words with email addresses, links and phone numbers masked. Names are not masked,
  so read the text before giving the set to anyone else.

## 3. Label definition

```sql
CASE
  WHEN o.kept_at IS NOT NULL                 THEN 'keep'
  WHEN o.redo_count > 0                      THEN 'redo'
  WHEN o.status IN ('failed','needs_review') THEN 'reject'
  ELSE 'unlabeled'
END
```

Precedence is top-down: a kept image that needed redos first is `keep`.

Caveats:

- **`keep` is a user preference signal, not ground-truth quality.** Brands keep what they can use and can afford;
  a good image may go unkept because the brand needed only one of four, or never came back to the shoot.
- **`redo` labels the image that replaced the rejected one**, not the rejected image itself: a redo overwrites the
  output slot, and only the reason for the redo survives (in `redo_reasons`). A `redo` row is "an image produced after
  the brand rejected an earlier attempt in this slot".
- **`reject` is the automatic QA's verdict** (`failed` / `needs_review`), not the brand's.
- **`unlabeled` rows exist and are common**: `ready` images that were neither kept nor redone. They are not negatives.
- **Attempt records** add `rejected_by_redo:<reason>`: the brand asked for this exact image to be regenerated, for
  that reason. It is the closest thing to an explicit negative label, but still a preference: `other` and `pose`
  redos often reject a fine image. The current attempt of a redone slot keeps the output label (`redo` unless kept).

## 4. Collection & consent policy

A row enters the dataset only if its **workspace opted in** (`workspaces.ml_consent`, migration 0011), its shoot is
`done`, the output is `ready`, `needs_review` or `failed`, and it has a stored image.

**Workspace opt-in.** `ml_consent` is off for every workspace until its owner turns on "Allow ShowPic to use my
generated images to improve its models" in Settings (`PATCH /v1/workspace/ml-consent`, owner only; any member can read
it with `GET`). Turning it on records `ml_consent_at` and the `consent_policy_version` of the text shown
(`ML_CONSENT_POLICY_VERSION`); turning it off clears both, and every change is in `audit_log`
(`ml_consent_on` / `ml_consent_off`, with before and after). Both views require it directly. Turning it off removes the
workspace from every export made afterwards; versions already exported are immutable and are not rewritten.

The privacy gate then removes, verbatim from the view:

1. `shoots.model_ref_mode = 'same_person' AND COALESCE(brand_models.consent_confirmed, false) = false`
   (keeping a person's identity needs a consent record; a `same_person` shoot without a brand model has none).
2. `shoots.brand_model_id IS NOT NULL AND brand_models.is_house = false AND brand_models.consent_confirmed = false`
   (a brand's own model needs consent even in `inspiration` mode; curated house models do not).
3. Tool runs (change pose, enhance, model changer, ...) unless their **whole input lineage is ShowPic-generated**
   (`showpic_lineage_root(shoot_id)`): the tool's input is a ShowPic output (`preset_snapshot.source_output_id`,
   never an upload), that output's shoot qualifies in turn, the chain ends at a photoshoot, and every shoot on it
   passes gates 1–2. Tool runs on uploaded photos or on the garment photo can show real people with no consent record
   and never reach the views.

Tool runs that pass gate 3 are in the views but **not exported by default**: `--include-generated-tool-inputs` adds
them, with their real tool name and `tool_params` and no preset. A tool run given a different garment than its source
image's is dropped (it would belong to two split groups).

The counts are in `manifest.json` (`privacy_gate_excluded_rows`; each row is counted once, in this order):
`ml_consent_gate` (workspace not opted in), `consent_gate` (gates 1–2), `tool_gate` (gate 3),
`generated_tool_rows_not_requested` and `tool_rows_dropped_conflicting_garment`.

Workspace ids are replaced by `workspace_hash = sha256(workspace_id ‖ DATASET_EXPORT_SALT)`. The salt is read from
the environment by the exporter and passed to the view as a transaction-local setting; the view refuses to run
without it, so there is no default or unsalted hash. **Raw workspace ids and image bytes never leave the system**: the
view selects no storage key, the JSON columns are scrubbed of keys and user ids, and the exporter fails the whole
export if any value contains a `ws/...` key or any workspace id.

`DATASET_EXPORT_SALT` is set once and never changed: changing it changes every pseudonymous id (`workspace_hash`) and
every split across dataset versions. The exporter refuses a salt under 16 characters or the `.env.example`
placeholder.

## 5. Deduplication

Records are processed oldest first; a record is dropped when it duplicates one already kept, so each duplicate group
keeps its earliest record. Tiers run in order and are cumulative (`--dedup phash` = exact + phash, the default).
`exact` and `semantic` compare across all rows; `phash` only within one garment (`dedup.scope` in the manifest):

| Tier | Rule | Why |
|---|---|---|
| `exact` | same `image_sha256` | Identical bytes: retries that stored the same file, copies. |
| `phash` | Hamming distance ≤ **8** of 64 bits between `image_phash`, **within one garment** (the split group) | Re-encodes, resizes and tiny edits of one picture. 8 bits (12.5 %) is the usual pHash near-duplicate threshold. Only compared inside a garment: different garments shot in the same pose and scene can be a few bits apart and are not duplicates (the 0.1.0 pilot had 3 such cross-garment pairs at 6–8 bits). |
| `semantic` | cosine similarity > **0.97** between `signature`s (pgvector `<=>`, 32 nearest neighbours) | Near-identical compositions with different pixels. Opt-in: one index query per record (O(n·k)), and the signature is a 64-dim colour/print descriptor, so it can also merge different poses of the same garment and colourway. |

Records without the hash a tier needs are never dropped by it; their counts are in `manifest.json`
(`dedup.unhashed`), next to the drop count per tier. Hashes are written with every new image; older images are filled
by `python -m app.scripts.backfill_image_hashes`. Run it before exporting, or `exact`/`phash` will skip those rows.
The pHash matches `imagehash.phash` bit for bit, so hashes computed elsewhere are comparable.

Dedup runs **before** splitting. Exact copies across garments are removed; pHash near-duplicates are only
searched within a garment, and a garment never straddles splits, so a near-duplicate pair cannot leak across splits.

## 6. Splits & leakage

```
group     = COALESCE(root_garment_id, garment_id, 'nogarment:' || root_shoot_id)
bucket    = int(md5(group + DATASET_EXPORT_SALT)[:8], 16) % 100
split     = train if bucket < 70, val if bucket < 85, else test        (~70 / 15 / 15 by groups, not rows)
```

For a photoshoot row the root is its own shoot, so this is `COALESCE(garment_id, 'nogarment:' || shoot_id)`. A tool
run's image (with `--include-generated-tool-inputs`) is grouped with the garment and shoot it was derived from, and
every attempt of a slot with its output. The split depends only on the group and the salt: it is deterministic across
runs and machines, and a garment keeps its split as new data arrives. The exporter asserts that every `garment_id`,
`shoot_id`, `root_garment_id` and `root_shoot_id` lies in one split and refuses to write otherwise.

What this prevents:

- **The same garment's variants straddling train and test**: every shoot, preset and redo of one garment shares a
  split, so a model is never tested on a garment it has seen.
- **One shoot's N outputs straddling splits**: the images of a shoot share garment, prompt, look and often near-identical
  compositions; splitting them would leak nearly the answer.
- **A rejected attempt and its replacement straddling splits** (`--unit attempt`), and an edited image straddling its
  source (tool runs).

What it does not prevent: one brand model or one workspace's style appears in several splits (different garments). Group
by `brand_model_id` or `workspace_hash` yourself when evaluating generalisation to new models or new tenants.

## 7. Known biases

- **Workspace skew**: a few large tenants produce most images; their categories, presets and keep habits dominate.
  `manifest.json` reports the workspace count and the largest workspace's share.
- **Category imbalance**: tops and dresses far outnumber, say, sarees or knitwear (`category_distribution`).
- **Survivorship bias**: only shoots that reached `status = 'done'` are included. Shoots that failed outright
  (provider outages, permanent errors, timeouts) never do, so hard garments and fragile providers are under-represented,
  and `output_status = 'failed'` only covers failures inside otherwise completed shoots.
- **Preset popularity skew**: a handful of presets (studio white first) account for most rows; rankers learn little
  about rarely used presets (`preset_distribution`).
- **QA-score sparsity and drift on early rows**: early outputs have NULL or older-QA scores; the QA has changed over
  time (`maintenance.rescore_outputs` rewrites scores), so `qa_score` is the score at export time, not at generation.
- **Opt-in bias**: only workspaces whose owner opted in are present, so the dataset reflects the tenants who said yes,
  not production as a whole. Compare `ml_consent_gate` with `row_count` in the manifest.
- **Consent-gate bias**: `same_person` shoots and brands' own models without consent are absent, so identity-keeping
  shoots are under-represented relative to production.
- **Redo cost folding**: `cost_usd` includes rejected attempts in the same slot, so `redo` rows look more expensive.
  Attempt records carry the cost of each attempt alone (NULL where it was not recorded).
- **Attempt history gaps**: attempts replaced before `output_attempts` existed are present only while their old image
  is still stored, with no prompt, seed, model or QA. Rejections are therefore under-represented in old data.

`bias_report.json`, written next to the manifest, has counts and percentages overall and per split for: label,
garment category, preset, tool, prompt mode, region, skin tone, gender, body type, model source (`generated`, `house`,
`brand`), look source and provider/model. Any category under 5 % of its scope is listed in `under_5pct`. Region, skin
tone, gender and body type come from `resolved_look`: what the prompt **asked for** (`any` = left open), not
attributes read from the images. `look_source_rows` says how many rows used the per-image look and how many fell back
to the shoot's look (all rows generated before migration 0012; no backfill is possible, since `vary_model` choices
were never stored). For fallback rows of `vary_model` shoots the appearance columns show `any` although each image
had a concrete person.

## 8. Versioning

Each export is written once to `datasets/showpic_v{VERSION}/` (attempts: `showpic_v{VERSION}-attempts/`) with
`records.*`, `manifest.json`, `bias_report.json` and `README.md`, all files read-only. The exporter refuses an existing version
directory; there is no overwrite flag.

- **Pilot** (`0.x.y`): pipeline validation only, **not for training**. `0.1.0` is a single opted-in workspace;
  its manifest `notes` say so. `1.0.0` is reserved for the first dataset with several opted-in workspaces.
- **Patch** (`1.0.x`): re-export of the same definition over a new window or after the hash backfill.
- **Minor** (`1.x.0`): additive columns (a new view `v_generation_record_v1_x` or an added column), no change to
  existing values.
- **Major** (`x.0.0`): any change to the label logic, the row filters or privacy gate, the dedup thresholds, the split
  function, or `DATASET_EXPORT_SALT` (it re-shuffles every split and every `workspace_hash`).

| Version | Date | Change |
|---|---|---|
| 0.1.0 | 2026-12-22 | Pilot (one workspace): pipeline validation only, not for training. Views up to migration 0012. |
| 1.0.0 | planned | First release: views `v_generation_record_v1` (migration 0009) and `v_generation_attempt_v1` (migration 0010, `--unit attempt`), exact/phash/semantic dedup, lineage-grouped 70/15/15 splits, opt-in generated-input tool runs. |
| next | planned | Adds `--unit correction` (view `v_correction_pair_v1`, migration 0025). The other units are unchanged. |

## 9. Reproducing an export

`DATASET_EXPORT_SALT` must be the salt of the version being reproduced (at least 16 characters, kept in the secret
store, never in the repo). Parquet output needs `pyarrow` (in `backend/requirements.txt`; rebuild the image after
pulling this change). From `backend/`, against the production database at the `alembic_revision` and `git_sha` in the
manifest:

```bash
python -m app.scripts.backfill_image_hashes            # once, so older images are hashed
python -m app.scripts.backfill_output_attempts         # once, so older outputs have attempt rows
python -m app.scripts.export_dataset \
    --version 1.0.0 \
    --since 2026-01-01 --until 2026-12-31 \
    --out ./datasets \
    --format parquet --dedup phash
python -m app.scripts.export_dataset --unit attempt \
    --version 1.0.0 --since 2026-01-01 --until 2026-12-31 --out ./datasets --format parquet --dedup phash
```

Add `--include-generated-tool-inputs` only if the original manifest has `"include_generated_tool_inputs": true`,
`--finalized-only` if it has `"finalized_only": true`, and one `--note` per entry of its `notes`.

`--finalized-only` keeps only records of finalised shoots (`shoots.finalized_at` set), whose keep/redo labels can no
longer change; the manifest always reports `rows_from_unfinalized_shoots`. `--note TEXT` (repeatable) is copied into
the manifest's `notes`.

In Docker, mount the output directory (the containers only mount `backend/app`, so anything else written inside them
is lost): `docker compose run --rm --no-deps -e DATASET_EXPORT_SALT -v ./datasets:/app/datasets worker python -m
app.scripts.export_dataset ... --out /app/datasets`. Add
`--dry-run` (alias of `--stats-only`) to print the manifest and the bias report without writing anything. Rows created after the original export inside the same
window, and later keeps or redos, change the result: compare `row_count` and the distributions with the original
manifest.

## 10. Building exports from the API

Platform admins (users listed in `SITE_ADMIN_USER_IDS`, not workspace owners: a dataset spans every opted-in
workspace) can build and list exports without a shell:

- `POST /v1/admin/datasets` with `{"version": "0.2.0", "unit": "output" | "attempt", "since": "2026-01-01",
  "until": "2026-12-31", "flags": {"format", "dedup", "include_generated_tool_inputs", "finalized_only", "notes"}}`
  queues the Celery task `exports.build_dataset` (queue `exports`) and returns `202` with the task id. It answers
  `409 dataset_exists` for a version directory already on disk and `409 dataset_building` while the same version and
  unit is queued or running. Every request is in `audit_log` (`dataset_build`).
- `GET /v1/admin/datasets` lists every export on disk (version, unit, row count, split sizes, labels, notes, git sha,
  alembic revision, manifest SHA-256) and builds still in progress (`status: building`).

The worker writes to `DATASET_DIR` (default `datasets`, i.e. `/app/datasets`, mounted from `./datasets` for `api` and
`worker` in docker-compose). The task runs the same exporter as the CLI, so every rule above applies unchanged.

## 11. Experiment tracking

Every experiment is tied to one exact export through MLflow:

- **Server:** the `mlflow` service in docker-compose (MLflow 3.19.0, pinned, `services/mlflow`). Its backend store is
  the database `mlflow` on the `db` service, and artifacts go to the MinIO bucket `mlflow`; both are created on start.
  Artifacts are proxied by the server, so clients only need `MLFLOW_TRACKING_URI` (`http://mlflow:5000` in the
  backend containers). UI: <http://localhost:5005>, bound to `127.0.0.1` only.
- **Client:** `app.ml.tracking.start_run(name, dataset_version, prompt_version=None, params=None, unit="output")` is a
  context manager around `mlflow.start_run`. It refuses to start if `datasets/showpic_v{version}[-attempts]/` is not on
  disk or its manifest describes another version or unit. Every run records:

  | Where | Key | Value |
  |---|---|---|
  | tag + param | `dataset.version` / `dataset_version`, `dataset.unit` / `dataset_unit` | the export used |
  | tag + param | `dataset.manifest_sha256` / `dataset_manifest_sha256` | SHA-256 of the exact `manifest.json` bytes |
  | tag + param | `dataset.git_sha` / `dataset_git_sha` | the exporter's commit, from the manifest |
  | tag | `dataset.alembic_revision`, `dataset.schema_version`, `dataset.source_view`, `dataset.notes` | from the manifest |
  | tag | `code.git_sha` | the commit running the experiment (`GIT_SHA` in containers without git) |
  | tag + param | `prompt_version` | default `app.ai.prompts.PROMPT_VERSION` |
  | metrics | `dataset_row_count`, `dataset_split_{train,val,test}` | from the manifest |
  | artifacts | `dataset/manifest.json`, `dataset/bias_report.json` | copies of the export's metadata |

  Your own `params` are logged next to these and may not reuse their names. Only metadata goes to MLflow: never
  records, images or anything that identifies a workspace.
- **Register an export on its own** (a metadata-only run named `dataset-{version}[-attempts]`):
  `docker compose exec -e GIT_SHA=$(git rev-parse HEAD) api python -m app.ml.tracking --dataset-version 0.1.0`.
  The 0.1.0 pilot is logged this way in experiment `showpic`.
- To check that a run's dataset is still the one on disk, compare its `dataset.manifest_sha256` tag with
  `sha256sum datasets/showpic_v{version}/manifest.json`, or with `manifest_sha256` from `GET /v1/admin/datasets`.

## 12. Known gaps / TODO

- **Most pilot rows are unlabeled:** in 0.1.0, 25 of 31 output records are `unlabeled`: ready images nobody kept or
  redid. Finalising a shoot (by the brand, or `maintenance.auto_finalize` 7 days after the last change) only sets
  `finalized_at` and releases unkept credits; it does **not** change the label, and most of these rows are already in
  finalised shoots. What finalisation does give is certainty: in a finalised shoot "not kept" is the brand's final
  answer, while in an open shoot a keep or redo can still come. `--finalized-only` (added, default off for now) limits
  an export to those final rows; training exports should use it. Turning "finalised and not kept" into its own label
  (e.g. `not_kept`) would change the label definition, so it needs a major version and is not done.
- **Resolved look only for new images:** rows generated before migration 0012 use the shoot-level look
  (`look_source = shoot`); see `look_source_rows` in the bias report.

- **Web lint is broken (fix later):** `apps/web/eslint.config.mjs` imports `eslint-config-next/core-web-vitals`, which
  the installed `eslint-config-next` cannot resolve (`ERR_MODULE_NOT_FOUND`; Node suggests `core-web-vitals.js`), so
  `npx eslint` fails before linting anything. The dataset work only touched the web app through the Settings consent
  toggle, which was checked with `tsc --noEmit` only.
