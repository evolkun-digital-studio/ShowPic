# Drapecam learning architecture

A separate layer (`backend/app/learning/`) around the existing generator. It changes **which finished image is
recommended**, and it adds fixed **correction lines** to a prompt when a customer reports a problem, by button or in
words. It does not change the provider, the quality gate or credits.

```mermaid
flowchart TD
  SW[Admin → Settings<br/>Self-learning] -->|PATCH + revision| LS[(learning_settings)]
  GEN[Existing generation] --> QA[Existing quality gate] --> RES[Results]
  RES --> CARD[Rating card] --> FB[(generation_feedback)]
  RES --> KR[Keep and redo] --> FB
  FB --> FIX[Correction lines<br/>at most 3] --> GEN
  GATE --> FIX
  LS --> GATE{On, and the<br/>workspace agreed?}
  GATE --> CARD
  GATE --> KR
  BEAT[Scheduler, every minute] --> TICK[Learning job<br/>maintenance queue]
  LS --> TICK
  FB --> TICK -->|train, test on held-out garments| RUN[(learning_runs)]
  RUN -->|validated model only| REC[Recommended image]
  QA -->|otherwise: quality score| REC
```

## The switch

**Where:** Admin → Settings, "Self-learning". Off by default, one setting for the whole application.

| Status | Meaning |
|---|---|
| Off | Standard generation and ranking |
| Collecting feedback | On, and the learning job reported in during the last 3 minutes |
| Active | At least one consenting workspace has a validated model |
| Unavailable | The setting cannot be read, or the learning job has not reported in since the last change |

"Training" is not shown as its own status, because a run takes a moment inside the one-minute job.

### API

```
GET   /v1/admin/settings/self-learning
PATCH /v1/admin/settings/self-learning   {"enabled": true, "expected_revision": 1}

200 {"enabled": true, "revision": 2, "updated_at": "…", "status": "unavailable", "status_reason": "…"}
401 / 403   no session / not an administrator
409 stale_revision         someone else changed it first; nothing is saved
422                        not a real boolean or integer, or an unknown field
503 learning_unavailable   the setting cannot be saved
```

Right after switching on, the status is "Unavailable" until the next job, at most about a minute. The change and its
`audit_log` row are saved in one transaction.

### What on and off do

| Situation | Behaviour |
|---|---|
| Off | No feedback is recorded, no training runs, the quality score ranks, and the standard prompt is sent |
| Turned on again | Nothing from the off period is collected; models from an earlier revision are not used |
| Shoot in progress | Not affected |
| Consent withdrawn, or feedback deleted | Always processed, on or off |
| Setting unreadable | The quality score ranks |

## Customer feedback

`/v1/shoots/{id}/outputs/{id}/feedback`, own images only. The card is shown only while the switch is on. If the workspace
owner has not agreed yet, the card asks for that first (`needs_consent` in the GET answer).

| Request | Effect |
|---|---|
| `GET` | This version's rating and comment, what the next version will correct, and the last result |
| `PUT {signals, comment, expected_redo_count}` | Saves. Without `comment` the saved text stays; blank removes it. At most 1000 characters; no rating is needed |
| `DELETE` | Withdraws everything said about the image. The content can be restored for 24 hours, then it is erased |
| `POST …/restore` | Brings deleted feedback back |
| `PUT …/outcome {answer, expected_redo_count}` | "Did we fix your issue?" yes, partially or no |

Saving never generates an image and never touches credits.

## From words to corrections

```mermaid
flowchart LR
  SAVE[Save] -->|same transaction| ROW[(generation_feedback<br/>status pending)] --> JOB[learning.interpret_feedback]
  JOB --> AI[Text model] --> V[validated]
  JOB -.->|no key, failure or spend cap| RULES[Keyword rules] --> V
  V -->|only if the text is still the same| ROW
  REDO[Regenerate] --> W[Generation worker] -->|newest feedback, read now if still pending| ROW
  W --> REQ[Image request:<br/>photo, garment, previous version,<br/>standard prompt + corrections]
  REQ --> OUT[(correction_outcomes)]
```

- **The customer's text never enters an image prompt.** The text model may only choose codes from
  `app/learning/catalogue.py` (category, problem, location). The sentences are ours, and all of them mean "match the
  original garment". `interpret.validated` checks the codes when they are saved and again when they are used.
- Requests to change the model, hair, pose, body, background, framing or the garment's own design are not applied. The
  card says what stays as it is.
- The standard prompt, with every reference rule, is sent first and unchanged. The corrections follow it.
- The previous version goes last among the images, marked as "not a source" (`FEEDBACK_SEND_PREVIOUS`).
- The newest feedback on an image replaces all older feedback on it, also when the newest one is a deletion.

| Level | Source | When it is sent |
|---|---|---|
| 1. This image | Its newest feedback, plus the redo reason | When this image is regenerated |
| 2. This customer | A problem on at least 2 of the last 30 rated images of the garment type | New shoots of that type, unless such corrections did not help this customer |
| 3. All customers | A problem reported by at least 5 workspaces, on 20 images and 15 % of the rated images of the type | Only after an administrator applies it in Admin → Settings |

Level 3 stores counts only. All three levels stop when the switch is off or the workspace has not agreed. "Outfit match"
has no correction, because other clothes always stay as in the reference photo.

## Did the correction work?

Each corrected regeneration gets a `correction_outcomes` row that compares it with the version before.

| Property | Measured by | Without a vision model |
|---|---|---|
| Colour | Distance to the garment's colour, inside the garment | Measured |
| Sharpness | Edge detail inside the garment | Measured |
| Reference preservation | The quality report | Measured where a mask bundle exists |
| Logo, sleeves, garment details, fabric, fit, lighting | Vision model, which does not know which version is new | Unknown |

`FEEDBACK_JUDGE_MODEL` names the vision model. It is empty by default, because it adds one paid call per corrected image
and has not been checked against people. A missing measurement is recorded as `unknown`, never as a number. The margins
are starting values, not calibrated.

## Training data

`python -m app.scripts.export_dataset --unit correction --dedup off …` writes one record per corrected regeneration:
garment, reference, both versions, feedback, checks and the customer's answer. `preferred` and `verified_improvement`
serve preference ranking. Images are referenced by id, as in every export. Nothing is trained automatically.

This needs a **second consent** (Settings, "Also allow my garment photos and written feedback for training"), because the
general one promises that uploads are never used. It ends with the general consent. Deleted feedback leaves the set.
Email addresses, links and phone numbers in the text are masked; names are not.

## Data

| Migration | Adds |
|---|---|
| `0023` | `learning_settings` |
| `0024` | `generation_feedback`, `learning_runs`, and two worker-health columns on `learning_settings` |
| `0025` | Comment, corrections, context and undo on `generation_feedback`; `correction_outcomes`, `global_weaknesses`, `training_consents`; view `v_correction_pair_v1` |

Rows are deleted with their workspace. No image is stored. Each saved comment is one short text call (`FEEDBACK_MODEL`,
about $0.0002), recorded in `provider_calls` and stopped by the daily spend cap.

## Operation

The job is started by the `beat` service. In development, `beat` reads the mounted code but does not reload it, so
recreate it after a schedule change: `docker compose up -d --no-deps beat`.
