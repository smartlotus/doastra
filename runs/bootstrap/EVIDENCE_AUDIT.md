# T00 Evidence Audit (historical forensics & frozen inputs)

- Generated: 2026-09-05T03:47:18Z by `spatial.inventory`
- Verdict: **PASS**
- NEW_ROOT: `C:\Users\28389\Desktop\doastra` (writable)
- SOURCE_ROOT: `C:\Users\28389\Desktop\lerobot\so101-workspace` (read-only, untouched)

## 1. Scope and declarations

- Actually run (evidence in this packet): unit tests for isolation/inventory via scripts/launch.ps1 (pytest); this read-only inventory audit (stdlib csv recomputation, hashing, snapshots)
- Planned but NOT run: nano chain (T05), baseline/scans (T06/T07), training (T10), real-machine work
- GPU started by this audit: False
- Old-tree writes: none observed during this audit (snapshot before/after identical)
- Snapshot scope (DECLARED PARTIAL, not a whole-tree claim):
  - env_source: `C:\Users\28389\Desktop\lerobot\so101-workspace\work\pushT-so100\src`
  - act_checkpoint: `C:\Users\28389\Desktop\lerobot\so101-workspace\work\outputs\01-new-stage\training\act\checkpoints_2026-08-27_23-14\final_model`
  - diffusion_checkpoint: `C:\Users\28389\Desktop\lerobot\so101-workspace\work\models\so100-pusht-diffusion`
  - dataset_meta: `C:\Users\28389\Desktop\lerobot\so101-workspace\work\data\so100-pusht\meta`
  - alpha_probe: `C:\Users\28389\Desktop\lerobot\so101-workspace\work\outputs\alpha\_probe\act_pilot_a0a1a2`
  - alpha_probe_parent: `C:\Users\28389\Desktop\lerobot\so101-workspace\work\outputs\alpha\_probe`
  - historical_eval_dir: `C:\Users\28389\Desktop\lerobot\so101-workspace\work\outputs\01-new-stage\evaluation`
  - xml_dir: `C:\Users\28389\Desktop\lerobot\so101-workspace\reference\pushT-so100\chernyadev mujoco_menagerie add-so-arm100 trs_so_arm100`

## 2. Pinned resources and hashes

| resource | role | exists | sha256 (file or tree files) |
|---|---|---|---|
| python_interpreter | read_only | True | 7075cb605dd9d759… |
| act_checkpoint | read_only | True | 7 files hashed |
| diffusion_checkpoint | read_only | True | 43 files hashed |
| dataset | read_only | True | 96 files hashed |
| dataset_meta_info | read_only | True | 2d0d2e6e8053a3c6… |
| env_xml | read_only | True | bc51a5c52f53c554… |
| env_xml_include | read_only | True | 8ccdc8af86e9897f… |
| env_source | read_only | True | 32 files hashed |
| eval_policies_source | read_only | True | 1ba0d170c1ce8a1b… |
| label_report | read_only | True | f66f616788829d28… |
| alpha_probe | read_only | True | 8 files hashed |
| act_horizon_pilot_source | read_only | True | e924ee0b1c963663… |
| historical_eval_dir | read_only | True | 39 files hashed |
| historical_diffusion_csv | read_only | True | 7469bbf3b48a7120… |
| probe_analysis | read_only | True | a661463d51bf5a9e… |
| probe_manifest | read_only | True | 49c8473aab74e6bd… |

Full SHA256 values are in `inventory.json` (resources section).

## 3. Checkpoint identities

- **act**: type=act, chunk_size=16, n_action_steps=6, temporal_ensemble_coeff=None, horizon=None, num_inference_steps=None
- **diffusion**: type=diffusion, chunk_size=None, n_action_steps=6, temporal_ensemble_coeff=None, horizon=16, num_inference_steps=None
- A2 uses the ACT weights with n_action_steps=1, temporal_ensemble_coeff=0.01 (chunk_size=16) at inference only; see act_horizon_pilot.apply_mode.
- A2/ACT shared weights: probe manifest md5=2aaa62fbf51b460b564897eb4fb85af6, current md5=2aaa62fbf51b460b564897eb4fb85af6, match=True

## 4. Recomputed historical tables (stdlib csv, no old code executed)

- A2 vs Diffusion 2x2 (valid, initial-success excluded): both=72 A2-only=15 Diff-only=10 neither=2 n_valid=99 (raw common=100)
- Plan claim: both=72 A2-only=15 Diff-only=10 neither=2 n=99 → match=True
- Recomputed exact McNemar p (double-tail) = 0.424356; historical analysis.json claim = 0.42435622215270996

| model | n_raw | n_valid | success(raw) | success(valid) | plan claim (valid) | match |
|---|---|---|---|---|---|---|
| A0_queue6 | 100 | 99 | 78 | 77 | 77 | True |
| A1_queue3 | 100 | 99 | 46 | 45 | 45 | True |
| A2_temporal_ens | 100 | 99 | 88 | 87 | 87 | True |
| diffusion | 100 | 99 | 83 | 82 | 82 | True |

- Historical `complete=false` artifact: analysis.json compared n_valid=99 against n_raw_rows=100; the difference is exactly the single initial-success seed excluded from the primary denominator per P-05, not missing rows. All seeds 1000-1099 are present in the CSVs.
  - historical flags: {'A0_queue6': False, 'A1_queue3': False, 'A2_temporal_ens': False}

## 5. Dataset and target localisation

- info.json: {'total_episodes': 208, 'total_frames': 25923, 'fps': 10, 'codebase_version': 'v3.0', 'robot_type': 'so100_arm'} — matches plan claims: True
- Target localisation (estimates, not ground truth): total=208, localised=204, missing=4 [11, 102, 113, 187]
- shift from XML pose (mm): min=1.1, median=2.4, max=51.8; histogram={'lt_1mm': 0, '1_2mm': 48, '2_3mm': 120, '3_5mm': 27, '5_10mm': 4, 'gte_10mm': 5}
- No episode measures <0.05mm from the XML pose: the localisation method carries a ~1.1-3mm systematic offset (calib_resid_mm=1.82), so episodes genuinely pushed at the XML pose appear in the small-shift cluster. episodes_shift_below_5mm=195 reproduces the report's episodes_at_xml_pose=195 exactly under a <5mm reading.
- Report claims: 204 localised / 195 at XML / median shift 2.4 mm
- Estimated positions from pixel localisation (calib_resid_mm=1.82), not ground truth; the 4 invalid episodes are excluded from localisation, and no 60-episode survey may substitute for this full-208-episode accounting.
- Per-episode estimated positions: `inventory.json` → target_localisation.episodes

## 6. Source-semantics checks (plan section 1 vs actual code)

- block_yaw_quaternion_written_as_cos_sin_rad: OK
- note_physical_yaw_is_2x_sampling_rad: quaternion (cos r, 0, 0, sin r) encodes rotation 2r; sampling rad in [-0.5, 0.5) means physical yaw in [-1.0, 1.0) rad. Verified from code above; do not confuse the sampling parameter with the physical angle.
- env_success_predicate_15mm_5deg: OK
- block_x_home_0p25_range_0p05: OK
- helper_success_uses_full_abs_yaw_error_0_180: OK
- helper_returned_dyaw_folds_min_180_minus_e: OK
- eval_policies_contains_tdmpc_global_patch_so_never_import: OK
- eval_policies_contains_latest_checkpoint_discovery_so_never_use: OK
- a2_mode_reference_n_action_steps_1_te_0p01: OK
- a0_reference_queue6: OK

## 7. Isolation

- Runtime violations: none
- Snapshot diffs during audit: none
- Bytecode: PYTHONDONTWRITEBYTECODE=1 and -B enforced by the launcher; old __pycache__ listings are in the declared snapshot scope and diffed before/after.

## 8. Environment

- Git: available=True, is_repo=True, head=04c0b3b0f811196d14bf456a914f74fff086d57d, dirty=True
- Disk: {'new_root': {'path': 'C:\\Users\\28389\\Desktop\\doastra', 'total_gb': 952.6, 'used_gb': 785.3, 'free_gb': 167.3}, 'source_root': {'path': 'C:\\Users\\28389\\Desktop\\lerobot\\so101-workspace', 'total_gb': 952.6, 'used_gb': 785.3, 'free_gb': 167.3}}
- Python-like processes: [{'name': 'python.exe', 'pid': '9380'}]
- GPU (query only): ['NVIDIA GeForce RTX 5060 Laptop GPU, 0 MiB, 8151 MiB, 0 %']
- Versions: {'python': '3.10.20 | packaged by Anaconda, Inc. | (main, Jun 11 2026, 15:13:20) [MSC v.1942 64 bit (AMD64)]', 'executable': 'C:\\Users\\28389\\Desktop\\lerobot\\so101-workspace\\envs\\so101\\python.exe', 'platform': 'Windows-10-10.0.26100-SP0', 'numpy': '2.2.6', 'torch': '2.10.0+cu128', 'torch_build_cuda': '12.8', 'note': 'torch.cuda never queried in T00; no GPU start', 'mujoco': '3.3.7', 'lerobot': '0.4.4', 'gymnasium': '1.2.2', 'pytest': '9.1.1', 'matplotlib': '3.10.9'}

## 9. Limitations

- Snapshot scope covers only the declared directories; unrelated old-tree changes elsewhere are invisible to this audit by design.
- Target localisation values are pixel-reprojection estimates with the report's own calibration error; they are not ground truth.
- Recomputed McNemar p is an informational cross-check; authoritative statistics live in spatial.metrics (T02) and are used from T04 on.
- This audit reads the old tree only through pinned absolute paths; nothing was executed from it (no old `main`, no act_horizon_pilot run).
