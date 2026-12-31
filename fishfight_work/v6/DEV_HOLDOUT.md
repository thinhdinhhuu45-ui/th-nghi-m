# Seed allocation for v6 agent selection

This file is fixed before the final candidate is frozen. It is a validity protocol, not a benchmark threshold change.

- Development only: G3b seeds 1--4 and G4/sub/fps seeds 1--4. Seed 1 was used for policy screening; seeds 2--4 are development validation, not holdout.
- Holdout, not used for policy selection: G3b and G4/sub/fps seeds 5 and 6. These seeds have not been run for the candidate policies in this work session.
- Final full-grid holdout base seed: `424242`. The earlier full-grid run used base seed `20261229`; it is not reused for final candidate selection.
- The frozen simulator, its thresholds, and `bench/hash_lock.py` are never edited. Any new runner only calls the original `physics_sim` functions.
- If a policy is changed after looking at a holdout result, that result moves to development and a new unused seed must be allocated before further selection.
