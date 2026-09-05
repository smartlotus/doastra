# G1 审查包 — T00—T05 基础工程交付

- 执行 AI：ZCode（doastra 基础阶段首次派发，HANDOFF_TEMPLATES 第 1 节）
- 生成时间：2026-09-05（见各证据文件内 UTC 时间戳）
- 实施状态：**COMPLETE**（T00—T05 全部实现并实际运行）
- 执行验收：**PASS**（165 项测试全绿；6 集纳米链 gate PASS；隔离复核 PASS）
- 科学判断：**NOT_APPLICABLE**（本阶段是基础设施交付，不含研究结论；纳米 6 集全部 3 步内未达成功判据，属预期行为，不构成任何性能结论）
- Git：doastra 本地仓库（无远端，未 push），HEAD `2ff4e58d5bf01ef9a8850addd0bd6a3ae69b9977`，提交历史见第 8 节

---

## 1. 交付范围与停止点

按派发只实施 T00—T05，在 G1 停下。未实施、未启动 T06/T07 正式扫描、未训练、未操作实机、未修改旧 lerobot 树任何文件（隔离复核 0 漂移为证）。T06 以后的阶段票不存在，campaign 对无票 T06+ 一律拒绝（有测试覆盖）。

## 2. 修改文件（绝对路径 + 职责 + SHA256）

代码 hash 清单：`C:\Users\28389\Desktop\doastra\runs\spatial_v1\g1_evidence\code_hashes.json`（30 个文件全量）。要点：

| 文件 | 职责 |
|---|---|
| `C:\Users\28389\Desktop\doastra\scripts\launch.ps1` | 唯一 Python 入口：cwd=NEW_ROOT、先建 .runtime、进程级环境变量表、模块白名单（pytest / spatial.*）、参数数组调用旧 Python `-B`，退出码透传 |
| `src\spatial\isolation.py` | resolve_output（词法+物理双包含检查，拒绝 ../、外部绝对路径、junction 逃逸）、validate_resources、assert_runtime_isolated / runtime_isolation_violations |
| `src\spatial\inventory.py` | T00 取证（hash、快照、2×2 重算、complete 标志勘误、目标定位审计、源码语义核对、环境盘点）+ `--recheck` 隔离复核 |
| `src\spatial\contracts.py` | spec/variant 校验（字段名入错误消息）、指纹、spec_fingerprint、inference_seed 公式 |
| `src\spatial\conditions.py` | 固定 26 条件（1+12+12+1），无 RNG、确定性、ID 防浮点碰撞（`target_x_m020`/`joint_y_p040`/`target_x_m0517` 全部按计划示例） |
| `src\spatial\env_adapter.py` | 单次 reset 后施加条件（qpos 平移 + T_sign body_pos 平移 + mj_forward + 重渲染）、真值记录（EE=Fixed_Jaw，weld 证据校验）、初始判据、旧 helper 布尔交叉核验 |
| `src\spatial\metrics.py` | 完整 0—180° 角差（180 不折叠）、折叠值仅作对照、pose_match、Wilson、exact McNemar、seed 聚类 bootstrap、tau=.80 分级 |
| `src\spatial\policy_adapter.py` | 显式 checkpoint 加载（指纹不符即停，无 latest_checkpoint）、A0/A2 互斥切换（镜像旧 apply_mode）、fix_obs_batch 逐字语义、独立计时 warmup |
| `src\spatial\evaluate.py` | 单集执行：逐集 policy.reset、推理种子公式、NaN/维度错记 error 且不进环境、3.2 全字段行 + NPZ（t0 含、t0 无动作）、.tmp 校验后原子封存、文件名=SHA256(key)、拒绝覆写 |
| `src\spatial\verify.py` | 验收门：expected/observed 键集合严格一致、trace hash/长度/终点与 CSV 一致性、checkpoint 重 hash、重建 episodes.csv、gate_report.json 一次写入后冻结 |
| `src\spatial\analyze.py` | 逐条件汇总（n=0 → unknown）、逐轴响应表/图（target/joint 分开）、home 配对（仅共同有效 seed 交集）、report.md（无固定结论模板） |
| `src\spatial\campaign.py` | 阶段票校验（REPLACE 占位/空 allowed_write_roots/hash 链断即拒）、PID 锁（活锁不抢、死锁接管并记录）、心跳 60s、GPU 预检（忙则拒发 exit 3）、campaign_state.json 唯一写者 |
| `src\spatial\nano.py` | 6 集端到端链（load→condition→record→verify→analyze）、resume-from（显式 key+hash 引用，只补缺失）、terminal.json 一次写入、预算外推 |
| `configs\resources.json` / `model_variants.json` / `protocol_v1.json` | 只读资源钉死路径、变体身份字段+权重指纹（A0/A2 同权重）、T05 纳米冻结 spec（含 XML sha256、T06/T07 预算参考节） |
| `tests\spatial\`（11 个文件） | 165 项测试（明细第 4 节） |

Git 状态：工作树 clean（本包生成时的散件已在 `g1_evidence/`，随后一并提交）。

## 3. 实际运行命令与退出码（PowerShell，cwd 均为 `C:\Users\28389\Desktop\doastra`）

| # | 命令（均经隔离 launcher） | exit code |
|---|---|---|
| 1 | `& .\scripts\launch.ps1 -Module pytest -ModuleArgs @('tests/spatial')` | **0**（165 passed，最终版） |
| 2 | `& .\scripts\launch.ps1 -Module spatial.inventory -ModuleArgs @('--output-root','C:\Users\28389\Desktop\doastra\runs\bootstrap')` | **0**（verdict=PASS） |
| 3 | `& .\scripts\launch.ps1 -Module spatial.campaign -ModuleArgs @('--spec','C:\Users\28389\Desktop\doastra\configs\protocol_v1.json','--check-only')` | **0** |
| 4 | `& .\scripts\launch.ps1 -Module spatial.nano -ModuleArgs @('--spec','C:\Users\28389\Desktop\doastra\configs\protocol_v1.json')` | **0**（gate PASS） |
| 5 | `& .\scripts\launch.ps1 -Module spatial.inventory -ModuleArgs @('--recheck','C:\Users\28389\Desktop\doastra\runs\bootstrap\inventory.json')` | **0**（verdict=PASS） |
| 6 | 白名单负测试：`launch.ps1 -Module os ...` | **2**（not whitelisted，测试断言） |

原始输出存档：`runs\spatial_v1\g1_evidence\check_only_output.json`、`nano_run_output.json`、`isolation_recheck.json`。

开发过程中的真实失败与修复（均以测试锁定）：NEW_ROOT 推导层级错误；`np.savez` 对 `.tmp` 后缀自动加 `.npz`（破坏原子封存合同）→ 改文件对象写入；第二个活 GL renderer 使渲染全黑 → 测试改串行 env 工厂；隔离复核基线结构误报 → 归一化比较；`xml_sha256` 假设必存在 → 改可选。

## 4. 测试与验证证据

165 passed / 0 failed / 0 skipped（`pytest tests/spatial`，exit 0）。分布：

- test_isolation（14）：旧 checkpoint 输出拒绝、`../lerobot` 拒绝、外部绝对路径拒绝、**junction 逃逸拒绝**（junction 建在 doastra/.runtime/tmp 内指向 NEW_ROOT.parent，测试后 os.rmdir 清理，目标未写）、launcher 白名单正/负、资源角色/缺失、运行时隔离变量。
- test_inventory（11）：初始达标剔除、重复 seed 拒绝、不相交种子交集=0、真实历史表重算（72/15/10/2@99、A0 77 / A1 45 / A2 87 / Diffusion 82）、complete 标志勘误、目标定位 208/204/4、A2 共权 md5 一致、缺失资源指名 FAIL。
- test_conditions（10）：计划原文测试 `test_condition_count_and_home`、26 ID 精确匹配、RNG 不变性（Python+NumPy state）、确定性 hash、NaN/重复 ID/home 矛盾拒绝、编码无碰撞。
- test_contracts（14）：字段名入错误、NaN 坐标、非法模型、缺失/篡改 checkpoint 指纹、seed 公式、指纹稳定、真实 model_variants/protocol_v1 校验。
- test_metrics（26）：角差 0/5/6/179/180（180 不折叠）、Wilson 已知值、McNemar(15,10)=0.424356…、tau 分级、n=0→unknown、聚类 bootstrap 确定性。
- test_env_adapter（13）：home 与原环境同 seed 逐像素一致、reset 恰一次、target_only 不动物体、joint_shift 保相对位移、A→B→A 不累积、2×2 判据、yaw 边界、EE≠mocap 命令位、weld 证据。
- test_policy_adapter（9）+ test_evaluate（14）：A2→ensembler / A0→queue 互斥切换、指纹硬停、NaN/坏形状 error 且 env 零步进、跨集 reset、已有 key 拒绝覆写、键名不入文件名、**真实 A0/A2/Diffusion 各 3 步冒烟**（真实加载、真实环境）。
- test_verify（10）+ test_analysis（11）：删一条→FAIL、改权重 hash→FAIL、**零成功但完整→PASS**、重复行→FAIL、意外 key→FAIL、终点不一致→FAIL、gate 冻结、n=0→unknown、配对交集（初始达标集合不同）、图与表、报告无固定结论模板。
- test_campaign（13）：票全部拒收路径、无票 T06 拒绝、锁活/死/重入、心跳、**故障注入第三集→封存失败 run→resume 只补 4 缺失→两 attempt 无重复 key**。

## 5. 纳米链（T05）证据

运行目录：`C:\Users\28389\Desktop\doastra\runs\spatial_v1\20260905T050335Z-56bc8d80\`

- **验收票**：`gate_report.json` — verdict=PASS，counts = expected 6 / observed 6 / missing 0 / unexpected 0 / duplicate 0 / error 0 / non-finite 0
- `manifest.json`：spec sha256 `37a2c9245603…`（全值在文件内）、git HEAD `cbefa85780fd…`（manifest 生成时点）、权重/config 指纹、预期 key 清单（6）
- 6 集：3 模型 × seeds{31000,31001} × home × 3 步；全部 success=False（3 步内未达 15mm∧5°，纳米的本意是链路验证）
- `terminal.json`：verdict PASS，墙钟 26.45s，磁盘 75,805 B
- `analysis/`：summary_by_condition.csv、axis_response.csv、cluster_bootstrap.csv、paired_vs_home.csv、figures/、report.md
- 关键观测（诚实记录）：
  - A0 与 Diffusion 均为**队列模式**（一次前向产 6 动作）：diffusion 每集首调 ~1.6s（去噪链），后续 ~2ms 出队；A2 每步都前向 ~20ms
  - **预算外推（粗界，非承诺）**：diffusion 若 1000 步全跑满 ≈ 30.7h/180ep（T06 上限 12h）、88.5h/520ep（T07 上限 24h）——线性外推高估队列模式最多 ~6×，但即使按队列摊销，diffusion 的 T07 预算也紧张；**计划规定不得为此减 max_steps/减去噪步数，需要规划者给分批方案或预算修订**
- 故障注入与续跑证据：tests/spatial/test_campaign.py（真实代码路径，假 env），两 attempt 键集不相交、并集=全 6 key

## 6. 隔离与取证

- **T00 取证**：`runs\bootstrap\inventory.json` + `EVIDENCE_AUDIT.md`（verdict PASS）
  - 历史表重算：A2/Diffusion 2×2 = 72/15/10/2 @99 ✓；exact McNemar 复算 p=0.424356 与 analysis.json 一致 ✓
  - `complete=false` 勘误：99 有效 vs 100 原始行 = 恰好 1 个初始达标种子（P-05），非缺行；4 份 CSV 均含 seeds 1000—1099 全部行
  - A2/ACT 共权：probe manifest md5 `2aaa62fb…` = 当前 model.safetensors md5 ✓
  - 数据：208 集 / 25,923 帧 / 10 Hz ✓；目标定位 204/208 可定位，缺失 [11,102,113,187]；shift<5mm 恰 195 集，与报告 `episodes_at_xml_pose=195` 吻合（1.1–3mm 簇为 1.82mm 标定残差）
  - 源码语义核对：四元数 cos/sin(rad)（物理 yaw=2×rad）、15mm∧5° 判据、x∈0.25±0.05、helper 布尔用完整角差而返回 dyaw 折叠、eval_policies 含 TDMPC 全局补丁（本项目从不导入）——全部 OK
- **T05 隔离复核**：`runs\spatial_v1\g1_evidence\isolation_recheck.json` — verdict **PASS**：声明范围内 16 项资源（含全部权重/config/XML/源码/数据 meta/历史 CSV）0 hash 漂移；8 个声明目录 0 快照漂移（**旧树无新 .pyc/日志/lock/缓存**）；0 缺失
- 快照基线：`runs\bootstrap\snapshots\scope_before.json` / `scope_after.json`（声明范围见 EVIDENCE_AUDIT 第 1 节；不冒称覆盖全旧树）
- 缓存实际位置：全部在 `C:\Users\28389\Desktop\doastra\.runtime\`（cache/hf、cache/torch、torch_extensions、tmp、pytest、matplotlib、cuda、cache/numba）。唯一镜像资产：`\.runtime\cache\torch\hub\checkpoints\resnet18-f37072fd.pth`（ACT backbone 必需，sha256 `f37072fd…`，来源=用户旧 torch 缓存只读复制，来源未动，记录于 protocol_v1.json `environment.cache_mirror`）
- GPU/渲染串行：campaign.gpu_preflight 发射前只读查询（>500 MiB 视为忙→exit 3 拒发，不杀进程）；测试已建立单活 renderer 纪律（两个活 renderer 会产生全黑帧，已实证并规避）

## 7. 资源与预算

- 环境：旧 Python 3.10.20（只读复用）、torch 2.10.0+cu128、mujoco 3.3.7、lerobot 0.4.4、GPU RTX 5060 Laptop 8GB；未创建 doastra/.venv（旧环境依赖完备，无新依赖需求）
- 磁盘：C: 剩余 ~167GB；本项目产物总占用 <5MB
- 计时（真实，3 步纳米）：A0 0.042s/集、A2 0.081s/集、Diffusion 1.84s/集；外推与警示见 terminal.json `projection_T06_T07` 及第 5 节
- 未消耗任何"重试"；无未完成项

## 8. 提交历史（doastra 本地 git，无远端）

```
2ff4e58 T05: isolation recheck mode (baseline hash + snapshot comparison), drift normalization fix
cbefa85 T05: correct forward-counting note (A0+diffusion are queue-mode), CLI mains for campaign/verify/analyze
9f5bc83 T05: campaign (tickets/lock/heartbeat/state), nano chain (6-episode full pipeline, resume), tests incl fault-injection resume
502ee99 T04: verify gate (keys, hashes, trace consistency, frozen verdict) + analyze (Wilson, unknown-not-zero, paired intersection, figures, report) + tests
c7b04c5 T03 fix: fix_obs_batch test now documents verbatim old semantics (singleton second dim squeeze)
b7c413c T03: policy adapter (explicit loading, A0/A2 switch), episode runner (sealing, keys, timing) + tests incl real 3-step smokes
46c143a T02: env adapter (condition application, truth recording, EE identity), metrics (full yaw error, Wilson, McNemar, cluster bootstrap) + tests
b9e9723 T01: contracts, conditions (26), model variants + protocol v1 configs, tests
af19486 T00 evidence: bootstrap inventory PASS, 32 tests green
04c0b3b T00: isolation launcher, path guards, inventory tool, tests
```

## 9. 局限与注意事项（给规划者）

1. 纳米 6 集全部 3 步未成功——这是设计使然（3 步 < 历史成功所需步数），不是故障，也不预测 T06 成绩。
2. Diffusion 的 T06/T07 线性外推超出计划墙钟上限；队列摊销后仍偏紧。按计划不可降 max_steps 或去噪步数，需规划者决定分批方案/预算修订。
3. 隔离是进程级纪律（cwd、环境变量、-B、写路径校验、快照对比），不是 OS 沙箱；声明快照范围之外旧树变化不可见。
4. GL 渲染在同一进程并存两个 MuJoCo renderer 时会出现全黑帧（已实证）；测试与运行纪律保持单活 renderer。后续 T06/T07 实现若引入并行/多环境渲染需重新验证此点。
5. 目标定位数据是像素重投影估计（残差 1.82mm），不是真值；T07 可行性标注仍需专家证据。
6. doastra 本地 git 仓库为本执行期创建（无远端、未推送），用于代码 hash 追溯；如不需要可由用户决定去留。

## 10. 可立即执行的命令（变量已赋值）

```powershell
# 复跑全部测试（隔离环境）
Set-Location 'C:\Users\28389\Desktop\doastra'
& .\scripts\launch.ps1 -Module pytest -ModuleArgs @('tests/spatial')

# 重看纳米验收票与报告
& .\scripts\launch.ps1 -Module spatial.verify  -ModuleArgs @('--run-dir','C:\Users\28389\Desktop\doastra\runs\spatial_v1\20260905T050335Z-56bc8d80')
& .\scripts\launch.ps1 -Module spatial.analyze -ModuleArgs @('--run-dir','C:\Users\28389\Desktop\doastra\runs\spatial_v1\20260905T050335Z-56bc8d80','--output-dir','C:\Users\28389\Desktop\doastra\runs\spatial_v1\analysis_review')

# 隔离复核（对比 T00 基线）
& .\scripts\launch.ps1 -Module spatial.inventory -ModuleArgs @('--recheck','C:\Users\28389\Desktop\doastra\runs\bootstrap\inventory.json')
```

T06 正式发射命令形态（**无真实阶段票，禁止执行**，票与 T06 spec 须由规划者签发后填入）：

```powershell
& .\scripts\launch.ps1 -Module spatial.campaign -ModuleArgs @('--spec','<规划者签发的T06 spec绝对路径>','--stage','T06','--ticket','<规划者签发的票绝对路径>')
```

## 11. 下一步（仅建议，不自行派发）

- G1 审查通过后由规划者签发 T06 阶段票与 T06 spec（env_seeds 31000—31019、3 repeats、3 模型、max_steps 1000、预算 12h/分批决策）。
- 建议规划者预先裁决 diffusion 预算策略（分批 / 缩减 T07 模型集合 / 修订预算），避免 T07 中途触发预算暂停。
