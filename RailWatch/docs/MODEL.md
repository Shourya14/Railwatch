# Phase 3 · Image verification

The default server records **Unconfirmed, inspect** while no checkpoint is configured. Critical sensor events are scheduled and simulated blocks are applied regardless of the image verdict. A checkpoint emits a class and softmax score. The decision uses a 0.70 threshold for the expected sensor class and 0.85 otherwise. An IR observation that predicts `no_defect` remains unconfirmed at any score. Scores are model outputs and require calibration on held-out data.

## Prepare and train

Obtain Rail-5k from the dataset authors under its terms and review the image annotations. Map reviewed surface anomalies to `surface_defect`. Add independently reviewed positives for `rail_gap` and `obstruction` from controlled references, plus explicitly reviewed `no_defect` from the mounted phone. Rail-5k alone does not cover all four classes. Mixed or ambiguous image-level labels need review before inclusion.

Create one CSV for each source, using paths relative to that CSV:

```csv
path,label,group
rail5k/surface/example.jpg,surface_defect,rail5k-section-a
car/reference/gap.jpg,rail_gap,car-trip-12-section-b
car/reference/object.jpg,obstruction,car-trip-12-section-c
car/normal/clear.jpg,no_defect,car-trip-12-section-d
```

Use a shared group ID anywhere images come from the same run, location, or near-duplicate sequence. For prospective testing, reserve whole unseen runs and sites. The preparation script validates files, rejects conflicting exact duplicates, partitions by group, and requires each class in each split.

```sh
pip install -r ml/requirements.txt
python -m ml.dataset rail5k.csv car.csv --out data/labelled
python -m ml.train data/labelled data/railwatch.pt --epochs 12
python -m ml.evaluate data/railwatch.pt data/labelled/test > evaluation.json
export RAILWATCH_MODEL="$PWD/data/railwatch.pt"
```

Launch or restart the backend with the exported model path. For a Docker deployment with a checkpoint, extend the image to install the ML requirements and mount the checkpoint read-only. The evaluation command reports precision, recall and support per class, plus a confusion matrix with true labels on rows. Run it before changing thresholds. Evaluate the fused policy separately by replaying each sensor and image combination.

A reasonable starting collection is 500–1,000 independently labelled images per positive class, with an equal or larger combined collection of normal and hard-negative images. Aim for at least 200 independent critical examples per class in a held-out test for initial estimates. For a supervised demo, treat 99% observed recall for each critical class as a development target and report confidence intervals and results by site, sunlight, weather, speed and blur. Even zero misses in 200 independent examples implies a one-sided 95% lower bound of only about 98.5%. Any operational acceptance criterion requires qualified safety review and independent validation.

```sh
curl -fsS "$RW_URL/analyze?sensor=IR_GAP" -H "X-API-Key: $RW_KEY" \
  -H 'Content-Type: image/jpeg' --data-binary @docs/demo-rail.jpg
```
