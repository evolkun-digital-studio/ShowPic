# Drapecam model training

**Status: collecting. No model has been trained on real feedback, so nothing has been learned yet.** Training works on
synthetic data in tests.

## Signals

| Signal | Weight |
|---|---|
| Rating card: good, or not good with named problems | 1.0 |
| Keep or redo | 0.3, since neither proves quality |

A rating belongs to one version of an image and replaces the earlier rating of that version. A rating outranks a keep
or redo. Only workspaces that agree to the current consent text are included.

## Model

One small logistic regression **per workspace**, in numpy. It learns from the quality check's scores which finished
image to recommend, and chooses only among images that the quality gate accepted.

## When a model is used

Current minimums for each workspace are in `app/core/config.py` (`learning_min_*`): 50 ratings across 10 garments, with
enough positive and negative ones.

1. About a fifth of the garments, fixed by hash, are kept out of training.
2. The model must rank those better than the quality score does, the 95 % range of the gain must stay above zero, and
   its probabilities must beat the average.
3. If it passes, it is used for that workspace **automatically**. There is no approval step or trial share.

Each run is recorded with its data hash, numbers and reason (`insufficient`, `rejected`, `active`, `retired`).

## Corrections are not training

Reported problems and written feedback also add fixed instructions to later prompts, see "From words to corrections" in
the architecture document. That is a rule, not a trained model. Whether the lines reduce problems with the real provider
has not been measured. `correction_outcomes` now collects the customers' answers needed to find out.

Written comments are not an input of the ranking model. A comment without Good or Not good is not a rating.

## Data for training an image or preference model later

`--unit correction` exports before and after pairs, only from workspaces that gave the separate training consent. No
job reads this export: starting a training is a decision for a person.

## Stopping a model

- Turn the switch off: the quality score ranks again at once.
- A changed or removed rating retires that workspace's model until the next successful run.
- Withdrawing consent deletes the workspace's feedback and models.

There is no rollback to an earlier model.

## Before calling it validated

1. Real ratings from consenting workspaces.
2. A frozen set of garment and result pairs judged by people who know garments.
3. Calibrated limits for the quality scores.
