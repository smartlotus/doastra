# R01_REVIEW_PACKET — 文献对照增量（计划修订 2.1 / DISPATCH_R01）

- 执行 AI：ZCode；生成时间：2026-09-05（UTC 时间戳见各证据文件）
- 实施状态：**COMPLETE**；执行验收：**PASS**（187 项测试全绿；R01 16 集 gate PASS；隔离复核 PASS）
- 科学判断：**NOT_APPLICABLE**（基础设施增量 + 16 集链路验证；3 步内零成功为设计使然，不构成性能结论）
- Git HEAD（本包生成时）：`69ab4796ede41e25354f02242d49ed10cc7e5a05`（随后提交记录证据文件）

---

## 1. 修改列表（全部在 doastra 内；旧 V1 文件与 runs 原样保留）

| 文件 | 修改内容 |
|---|---|
| `src/spatial/conditions.py` | 新增 `BUILTIN_SET_ID_V2="v2_38"` 与 `build_v2_conditions()`：V1 的 26 条件原样保留 + 12 个 object_shift 点（`object_x_p010` … `object_y_m040`）；`build_conditions` 显式区分 v1_26/v2_38，禁止悄悄改变旧语义 |
| `src/spatial/contracts.py` | `ALLOWED_MODEL_VARIANTS` 增加 `act_step1_no_te`；`ALLOWED_CONDITION_KINDS` 增加 `object_shift`；variant 身份合同：step1 必须 nas=1 且 te=null；builtin 校验接受 v2_38 |
| `src/spatial/env_adapter.py` | `apply_condition` 支持 object_shift：仅平移 block qpos xy（目标/机械臂/相机不动），mj_forward 后重渲染 |
| `src/spatial/analyze.py` | 轴响应表与图加入 object_shift（kind 循环） |
| `src/spatial/campaign.py` / `verify.py` / `diagnostics.py` / `confirmation_design.py` | 上一轮已实现的阶段运行器/发车链/验收/诊断工具（本轮无行为变更，仅保留） |
| `configs/model_variants_v2.json` | 4 变体：act_a0 / **act_step1_no_te（新增）** / act_a2 / diffusion；三个 ACT 变体共用同一 checkpoint 与指纹（sha256 与 T00 基线一致）；step1 身份注明 ≠ 历史 A1（queue3） |
| `configs/protocol_v2_nano.json` | R01 专用纳米 spec：home + object_x_p010 × 4 变体 × 2 seeds × 3 步 = 16 集 |
| `configs/protocol_v2_design.json` | 240/1520/可选 780 的**仅设计**预算文档（非可启动 spec，campaign 无法用它发射） |
| `configs/launch/`（已删除） | 上一轮预注册的 T06/T07 票与 launch plan **按修订 2.1 撤销**（规划者不签发 T06 票，执行 AI 不得自签票） |
| `tests/spatial/test_v2_increment.py`（新增 9 项） | 同权重、step1 身份、队列/TE 互斥、object 只动物体、joint 保相对位移、26/38、非法 builtin 拒绝、v1 选择 object id 拒绝、报告新轴 |

## 2. 实际命令与 exit code（均经隔离 launcher，cwd=doastra）

| 命令 | exit code |
|---|---|
| `& .\scripts\launch.ps1 -Module pytest -ModuleArgs @('tests/spatial')` | **0**（187 passed；其中受影响旧测试 165 项全部保持通过，新增 v2/R01 测试 9 + 阶段链 13 等） |
| `& .\scripts\launch.ps1 -Module spatial.campaign -ModuleArgs @('--spec','C:\Users\28389\Desktop\doastra\configs\protocol_v2_nano.json','--check-only')` | **0**（16 keys / home+object_x_p010 / 4 变体） |
| `& .\scripts\launch.ps1 -Module spatial.nano -ModuleArgs @('--spec','C:\Users\28389\Desktop\doastra\configs\protocol_v2_nano.json')` | **0**（gate PASS） |
| `& .\scripts\launch.ps1 -Module spatial.inventory -ModuleArgs @('--recheck','C:\Users\28389\Desktop\doastra\runs\bootstrap\inventory.json')` | **0**（verdict PASS） |

代码 hash 清单：`C:\Users\28389\Desktop\doastra\runs\spatial_v1\g1_evidence\r01_code_hashes.json`（39 文件）。
原始输出：`runs\spatial_v1\g1_evidence\r01_nano_output.json`。

## 3. 新变体与 38 条件证据

- **同权重**：act_a0 / act_step1_no_te / act_a2 的 `model.safetensors`+`config.json` 指纹完全一致（测试 `test_v2_act_variants_share_weights`）。
- **step1 ≠ 历史 A1**：A1 = 队列 3 步；step1 = 队列 1 步、无 TE（身份合同测试锁定）。机制阶梯：A0(执行6)→step1(执行1) 隔离执行策略；step1→A2 隔离 TE 贡献。
- **队列/TE 互斥 reset**：step1 → `_action_queue(maxlen=1)` 且无 ensembler；A2 → ensembler 且无队列（测试覆盖，含切换往返）。
- **object_shift 环境证据**（真实 MuJoCo，测试 `test_object_shift_moves_only_block`）：同 seed 下仅 block 平移 +delta（x/y 各轴、yaw 不变），target 不动；joint_shift 仍保持 block-目标相对位移；object→home→object 不累积；条件施加后图像重渲染。
- **26/38**：v2 前 26 行与 v1 完全相同（逐行相等断言）；v1_26 选择 object id 被拒（旧语义不悄悄生长）；v2_38 显式选择 object id 通过。

## 4. R01 纳米链（16 集）

- 运行目录：`C:\Users\28389\Desktop\doastra\runs\spatial_v1\20260905T083853Z-bb8a5778\`
- **验收票**：`gate_report.json` — verdict **PASS**，counts = 16/16、missing 0、unexpected 0、duplicate 0、error 0、非有限 0
- 轨迹（NPZ，sha256 已入票与 episodes/*.json）：同目录 `traces\`；单集记录 `episodes\`；分析输出 `analysis\`
- 每集 3 步，全部 success=False（3 步 < 历史成功所需步数：**低成功率不算故障**，修订 2.1 §6）
- 实测计时（每变体 4 集）：A0 0.059s/集（~10ms/调用）、step1 0.109s/集（~27ms/调用，每步前向 ✓）、A2 0.108s/集（~26ms/调用）、Diffusion 2.44s/集（~804ms/调用，首调去噪 ~1.6s 后续出队）；总墙钟 42.9s
- 旧 6 集 V1 nano（`20260905T050335Z-56bc8d80`）原样保留，未复用其验收票

## 5. 隔离检查

- `--recheck` verdict **PASS**：声明范围 16 项资源 0 hash 漂移、8 个目录 0 快照漂移（旧树无新 pyc/日志/lock/缓存）、0 缺失
- 报告：`runs\spatial_v1\g1_evidence\isolation_recheck.json`；快照基线 `runs\bootstrap\snapshots\scope_before.json`
- 缓存实际位置不变：`doastra\.runtime\`（hf/torch/tmp/pytest/matplotlib/cuda/numba）；resnet18 镜像 sha256 记录于 v2 spec `environment.cache_mirror`
- 不重训、不改旧环境、GPU 仅推理（R01 无 CUDA 训练）

## 6. 尚未运行（仅设计，全部需规划者票）

| 阶段 | 设计 | 条数 | 状态 |
|---|---|---|---|
| T06 基线 | home，4 变体，31000—31019，3 重复，1000 步 | 240 | 仅设计，无票 |
| T07 主扫描 | 38 条件，A2+Diffusion，32000—32019，1 重复，1000 步 | 1520 | 仅设计，无票 |
| T07M 机制面板 | 13 条件 × 3 ACT 变体，32000—32019 | 780（若 A2 复用 T07 key 则新跑 520） | G1 单独决策，不自动追加 |

## 7. 预算估计（最坏情形线性外推；nano 不能当精确成本）

按 R01 实测外推到 1000 步（env 步进 ~13ms/步 + 策略外推）：

| 变体 | 最坏单集(1000步) | 依据与警示 |
|---|---|---|
| act_a0 | ~16s | 队列模式：167 次前向 × ~18ms；外推**高估**（3 步 nano 摊不开队列） |
| act_step1_no_te | ~40s | 每步前向 27ms，外推最忠实 |
| act_a2 | ~39s | 同上 |
| diffusion | ~280s | 队列模式（1 去噪/6 步）：167 × 1.6s；**失败集跑满 1000 步是成本主体** |

- **T06（240）**：A0 80×16s + step1 80×40s + A2 80×39s + DP 80×280s ≈ **8h < 12h 上限**（有余量；成功率高于最坏时显著更低）
- **T07（1520）**：A2 760×39s ≈ 8.2h；DP 760×280s ≈ **59h ≫ 24h 上限**。DP 实际成本取决于大位移失败率：若 ~20% 失败 ≈ 17h（贴近上限）；~40% 失败即超。**需要规划者决策**：分批运行 / 缩减预注册设计 / 接受 PARTIAL；按计划禁止临时缩步数或只保留有利点
- **T07M（780，可选）**：ACT 三变体 ≈ 5.5h（A2 复用后新跑 ~3.3h）
- 外推局限：3 步 nano 看不到 1000 步失败的长度分布；T06 自身前几集可校准

## 8. 局限

1. R01 的 3 步零成功不说明任何变体优劣；机制阶梯的结论必须来自 T06/T07 正式运行。
2. object_offset 可能同时改变可达性/遮挡/接触路径（修订 2.1 §5），不能当作"只改变一个视觉因素"。
3. 预算数字是粗界；成功集长度分布（历史 A2 ~215 步、A0 ~301 步均值）会使实际成本低于最坏估计，但 DP 失败集的 1000 步成本主导不确定性。
4. 文献仍为外部摘要转述（`docs/literature/research_handoff_received_20260905.md`），未独立核实原文。

## 9. 前置 G1 证据索引

- `G1_REVIEW_PACKET.md`（T00—T05：165 测试、6 集 nano PASS、隔离 PASS）
- `runs\bootstrap\inventory.json` + `EVIDENCE_AUDIT.md`（历史取证：2×2 重算 72/15/10/2@99、A2 共权、208/204 目标定位）
- `runs\spatial_v1\20260905T050335Z-56bc8d80\gate_report.json`（V1 nano 验收票）
- 修订与派发：`docs\decisions\PLAN_AMENDMENT_2_1_LITERATURE.md`、`docs\decisions\DISPATCH_R01_LITERATURE_ALIGNMENT.md`

## 10. 停止声明

按 DISPATCH_R01 在此停止：**不签发 T06/T07 票、不开始训练、不采集、不做视觉/评分目标解耦**。R01_REVIEW_PACKET 交还规划者，与 G1 原始证据一并核查后再决定正式基线与扫描。

## 11. 下一步（仅建议）

1. 规划者审查本包后，若批准 T06：签发绑定新 spec hash 的阶段票（240 集，12h 上限；DP 部分如超预算需预先分批）。
2. T07 发射前需裁决 DP 失败集成本策略（见第 7 节）与 T07M 是否启用。
3. 重入命令：`& .\scripts\launch.ps1 -Module pytest -ModuleArgs @('tests/spatial')`；`& .\scripts\launch.ps1 -Module spatial.verify -ModuleArgs @('--run-dir','C:\Users\28389\Desktop\doastra\runs\spatial_v1\20260905T083853Z-bb8a5778')`
