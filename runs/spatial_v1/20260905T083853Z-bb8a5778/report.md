# Analysis report — run `20260905T083853Z-bb8a5778`

- Generated: 2026-09-05T08:39:35Z by `spatial.analyze`
- Gate verdict: **PASS** — completeness/consistency claim only, no performance claim. PASS means the run is COMPLETE and internally consistent; it makes no claim about policy performance. Zero-success conditions with complete data PASS.
- Counts: {'expected': 16, 'observed': 16, 'missing': 0, 'unexpected': 0, 'duplicate_keys': 0, 'error_episodes': 0, 'non_finite_fields': 0}
- Spec: `C:\Users\28389\Desktop\doastra\configs\protocol_v2_nano.json` (sha256 4a6a0f3f1f1e1293567a8fdf160af6de7cb1589c92f1328a81ada99e0d5c8ca9)

## Method

- Primary denominator: episodes whose block was NOT already in tolerance at t0 (initial_success excluded, rows retained).
- Success: first reach of 15 mm AND yaw error (full 0-180 deg) <= 5 deg within max_steps.
- Wilson 95% intervals per condition; n=0 conditions are UNKNOWN, never 0%/100%.
- Paired comparisons use only the seed intersection valid in BOTH conditions; exact McNemar on the discordant pairs (exploratory, unadjusted).
- Repeated inference is clustered by env seed for any bootstrap (never treated as independent initial states).
- Conditions without expert/feasibility evidence are marked unknown feasibility; zero success there is NOT attributable to the model alone.
- joint_shift moves block+target together while the arm start pose stays fixed: it is NOT a full-system translation-equivalence test.

## Per-condition summary

| model | condition | kind | n_valid | succ | rate | Wilson95 | label | init_succ | err | timeout |
|---|---|---|---|---|---|---|---|---|---|---|
| act_a0 | home | home | 2 | 0 | 0.000 | [0.000, 0.658] | evidence_below_threshold | 0 | 0 | 2 |
| act_a0 | object_x_p010 | object_shift | 2 | 0 | 0.000 | [0.000, 0.658] | evidence_below_threshold | 0 | 0 | 2 |
| act_a2 | home | home | 2 | 0 | 0.000 | [0.000, 0.658] | evidence_below_threshold | 0 | 0 | 2 |
| act_a2 | object_x_p010 | object_shift | 2 | 0 | 0.000 | [0.000, 0.658] | evidence_below_threshold | 0 | 0 | 2 |
| act_step1_no_te | home | home | 2 | 0 | 0.000 | [0.000, 0.658] | evidence_below_threshold | 0 | 0 | 2 |
| act_step1_no_te | object_x_p010 | object_shift | 2 | 0 | 0.000 | [0.000, 0.658] | evidence_below_threshold | 0 | 0 | 2 |
| diffusion | home | home | 2 | 0 | 0.000 | [0.000, 0.658] | evidence_below_threshold | 0 | 0 | 2 |
| diffusion | object_x_p010 | object_shift | 2 | 0 | 0.000 | [0.000, 0.658] | evidence_below_threshold | 0 | 0 | 2 |

## Axis response (exploratory)

Signed endpoint offsets and success vs delta per axis are in `axis_response.csv` and `figures/`. A rate change with delta alone does not establish target-following; the signed endpoint response is the supporting evidence (plan 4.1).

## Paired vs home (common valid seeds only)

| model | condition | n_common | home_only | cond_only | both | neither | McNemar p |
|---|---|---|---|---|---|---|---|
| act_a0 | object_x_p010 | 2 | 0 | 0 | 0 | 2 | 1.0000 |
| act_a2 | object_x_p010 | 2 | 0 | 0 | 0 | 2 | 1.0000 |
| act_step1_no_te | object_x_p010 | 2 | 0 | 0 | 0 | 2 | 1.0000 |
| diffusion | object_x_p010 | 2 | 0 | 0 | 0 | 2 | 1.0000 |

## Limitations

- V1 is an exploratory budget, not a powered design; intervals are point-wise, not simultaneous over the condition map.
- No claims of generalisation success or failure are made by this template; conclusions belong to the planner's review of the raw evidence.
- The 150 mm programmatic input limit is a guard, not a reachability proof.
- GPU/driver nondeterminism can vary repeats; determinism switches are recorded per episode.

## Figures

- `C:\Users\28389\Desktop\doastra\runs\spatial_v1\20260905T083853Z-bb8a5778\analysis\figures\success_object_shift_x.png`
- `C:\Users\28389\Desktop\doastra\runs\spatial_v1\20260905T083853Z-bb8a5778\analysis\figures\signed_object_shift_x.png`
- `C:\Users\28389\Desktop\doastra\runs\spatial_v1\20260905T083853Z-bb8a5778\analysis\figures\signed_object_shift_y.png`

## Sources

- episodes.csv rebuilt from sealed records: `C:\Users\28389\Desktop\doastra\runs\spatial_v1\20260905T083853Z-bb8a5778\episodes.csv`
- gate report: `C:\Users\28389\Desktop\doastra\runs\spatial_v1\20260905T083853Z-bb8a5778\gate_report.json`
- manifest: `C:\Users\28389\Desktop\doastra\runs\spatial_v1\20260905T083853Z-bb8a5778\manifest.json`
