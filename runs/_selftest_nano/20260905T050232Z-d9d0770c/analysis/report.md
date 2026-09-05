# Analysis report — run `20260905T050232Z-d9d0770c`

- Generated: 2026-09-05T05:02:32Z by `spatial.analyze`
- Gate verdict: **PASS** — completeness/consistency claim only, no performance claim. PASS means the run is COMPLETE and internally consistent; it makes no claim about policy performance. Zero-success conditions with complete data PASS.
- Counts: {'expected': 6, 'observed': 6, 'missing': 0, 'unexpected': 0, 'duplicate_keys': 0, 'error_episodes': 0, 'non_finite_fields': 0}
- Spec: `C:\Users\28389\Desktop\doastra\.runtime\tmp\pytest-of-28389\pytest-28\test_terminal_and_gate_are_wri0\nano_spec.json` (sha256 10de1031c169a82549e485d4d1d05fb40c677afa9b4736112052d8584f7778d5)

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
| act_a2 | home | home | 2 | 0 | 0.000 | [0.000, 0.658] | evidence_below_threshold | 0 | 0 | 2 |
| diffusion | home | home | 2 | 0 | 0.000 | [0.000, 0.658] | evidence_below_threshold | 0 | 0 | 2 |

## Limitations

- V1 is an exploratory budget, not a powered design; intervals are point-wise, not simultaneous over the condition map.
- No claims of generalisation success or failure are made by this template; conclusions belong to the planner's review of the raw evidence.
- The 150 mm programmatic input limit is a guard, not a reachability proof.
- GPU/driver nondeterminism can vary repeats; determinism switches are recorded per episode.

## Figures

- none (no shifted conditions present in this run)

## Sources

- episodes.csv rebuilt from sealed records: `C:\Users\28389\Desktop\doastra\runs\_selftest_nano\20260905T050232Z-d9d0770c\episodes.csv`
- gate report: `C:\Users\28389\Desktop\doastra\runs\_selftest_nano\20260905T050232Z-d9d0770c\gate_report.json`
- manifest: `C:\Users\28389\Desktop\doastra\runs\_selftest_nano\20260905T050232Z-d9d0770c\manifest.json`
