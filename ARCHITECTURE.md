# Doastra 架构与文件功能说明

> 本文描述仓库的科研自动 Agent 架构、每个文件的功能，以及与
> [pipeline-ops](C:\Users\28389\.agents\skills\pipeline-ops\SKILL.md) 的逐条对齐关系。
> 研究合同的权威来源是规划者文档（AGENTS / README / ISOLATION_AND_LAYOUT /
> IMPLEMENTATION_PLAN / STAGE_FILE_MAP / HANDOFF_TEMPLATES）+ 修订
> `docs/decisions/PLAN_AMENDMENT_2_1_LITERATURE.md`，本文不取代它们。
> 当前版本基线：Git `f21317e`（**发射就绪**：T06/T07 用户已批、票与 launch_plan 冻结，等发车指令；188 项测试全绿）。

## 1. 总体架构：五层科研自动 Agent

```text
┌───────────────────────────────────────────────────────────────────────┐
│ L5 协作层（多 Agent 互通）                                             │
│   .agents/（AGENTS·STATE·DECISIONS·claims·handoffs·incidents）        │
│   coordination/（项目自有协作区，G1 前交接）                            │
├───────────────────────────────────────────────────────────────────────┤
│ L4 状态与验收层（单一事实源 + 失败便宜）                                 │
│   pipeline_state.json   runs/<cid>/<rid>/gate_report·terminal·manifest │
├───────────────────────────────────────────────────────────────────────┤
│ L3 编排层（票链 · 串行调度 · 断点重入 · 资源锁）                         │
│   spatial.campaign（dispatch/run_spec_campaign/launch_chain）          │
│   spatial.nano                                                         │
├───────────────────────────────────────────────────────────────────────┤
│ L2 执行与分析层（受控环境 · 策略 · 记录 · 验收 · 分析 · 诊断）            │
│   env_adapter · policy_adapter · evaluate · verify · analyze           │
│   metrics · conditions · contracts · diagnostics · confirmation_design │
├───────────────────────────────────────────────────────────────────────┤
│ L1 隔离与取证层（隔离契约 · 只读资源 · 写路径防护）                       │
│   scripts/launch.ps1   spatial.isolation · inventory                   │
│   configs/resources.json                                               │
└───────────────────────────────────────────────────────────────────────┘
        ↓ 只读引用（旧树，永不写入；--recheck 持续核验）
   C:\Users\28389\Desktop\lerobot\so101-workspace（Python/权重/数据/XML/环境源码）
```

设计原则（对应 pipeline-ops）：**目标不是"一次过"，而是"失败便宜"**——
L0 失败可检测（每环 gate_report.json）→ L1 失败自动降级（attempt/resume 只补缺失）→
L2 失败升级给人（故障交接包）。当前停在 R01 审查门：T06/T07/T07M 全部等规划者票。

## 2. 逐文件功能

### 顶层

| 文件 | 功能 | 写者 |
|---|---|---|
| `AGENTS.md` | 规划者的 Doastra 执行协议（双根隔离、write-once、阶段票、GPU 串行）。**最高优先，不得修改** | 规划者 |
| `README.md` / `ISOLATION_AND_LAYOUT.md` / `IMPLEMENTATION_PLAN.md` / `STAGE_FILE_MAP.md` / `HANDOFF_TEMPLATES.md` | 规划文档 v2.0 五件套（意图、隔离合同、13 任务计划、阶段文件表、交接模板） | 规划者 |
| `ARCHITECTURE.md` | 本文件 | 执行 AI |
| `G1_REVIEW_PACKET.md` | G1 决策门证据包（T00—T05） | 执行 AI |
| `pipeline_state.json` | **权威状态**（单一事实源）：R01/T00—T12 各环 status/run_id/gate 指针/attempts/依赖 + 修订 2.1 数量；paused=审查门 | 仅编排器 |
| `pytest.ini` | pytest 默认（cache 进 `.runtime/pytest`、testpaths、-q） | 执行 AI |
| `.gitignore` | 排除 `.runtime/`、`.venv/`、`__pycache__/`、`runs/**/traces/*.npz`（大轨迹本地留证）、`runs/_selftest_*/` | 执行 AI |

### L1 隔离与取证层

| 文件 | 功能 |
|---|---|
| `scripts/launch.ps1` | **唯一 Python 入口**。cwd=NEW_ROOT → 建 `.runtime` 子目录 → 进程级环境变量（字节码禁写/缓存重定向/HF 离线等）→ 模块白名单（pytest、spatial.*）→ 参数数组调用旧 Python `-B`。exit code 契约 0/2/3/4 |
| `src/spatial/__init__.py` | 包标识，零导入副作用 |
| `src/spatial/isolation.py` | `resolve_output`（词法+物理双包含检查：拒 `../`、外部绝对路径、junction 逃逸）；`validate_resources`；`assert_runtime_isolated`（cwd/字节码/PYTHONPATH/12 个缓存变量/HF 离线） |
| `src/spatial/inventory.py` | T00 取证（hash 树、快照、历史 2×2 重算、complete 勘误、目标定位审计、源码语义核对、环境盘点）+ `--recheck` 隔离复核（基线增量对比，0 漂移=PASS） |
| `configs/resources.json` | 只读资源钉死清单（role=read_only）+ output_roots + forbidden_write_roots |

### L2 执行与分析层

| 文件 | 功能 |
|---|---|
| `src/spatial/conditions.py` | 确定性条件表：`v1_26`（home+target12+joint12+锚点，语义永不静默变更）与 `v2_38`（=26+12 个 object_shift，修订 2.1）；ID 防浮点碰撞；纯 stdlib 不碰 RNG |
| `src/spatial/contracts.py` | spec/变体校验（错误含字段名）：变体枚举 act_a0/act_step1_no_te/act_a2/diffusion；step1 身份合同（nas=1∧te=null）；builtin v1_26/v2_38；指纹；`inference_seed` 公式；XML sha256 |
| `src/spatial/env_adapter.py` | 只读加载旧 PushT（`__file__`+sha256 留痕）；`apply_condition`：恰一次 reset 后按 kind 施加——target_shift 移 T_sign、joint_shift 双移、**object_shift 仅移 block**；mj_forward 重渲染；真值记录（EE=Fixed_Jaw，weld 证据校验，mocap 命令位分列）；初始判据 + 旧 helper 布尔交叉核验 |
| `src/spatial/metrics.py` | 完整 0—180° 角差（180 不折叠）；pose_match（15mm∧5°）；Wilson（n=0→None）；exact McNemar；tau=.80 分级；seed 聚类 bootstrap |
| `src/spatial/policy_adapter.py` | 显式 checkpoint 加载（指纹重 hash 不符即停，**无 latest_checkpoint**）；镜像旧 load_policy 语义（LeRobot API，不自创归一化）；A2/step1/A0 互斥切换（config 标志与 ensembler/queue 对象同换）；`fix_obs_batch` 逐字保留；独立 warmup |
| `src/spatial/evaluate.py` | 单集执行与防篡改记录：逐集 policy.reset、推理种子、NaN/坏形状→error 且不进环境；CUDA 同步计时；28 列行 + 12 数组 NPZ（t0 含、t0 无动作）；`.tmp` 校验后原子封存；文件名=SHA256(key)，拒绝覆写 |
| `src/spatial/verify.py` | **验收门**：expected/observed 键集合严格一致（缺/多/重全 FAIL）；trace hash/长度/终点一致性；checkpoint 重 hash；重建 episodes.csv；`gate_report.json` 一次写入后冻结；`synthetic_run` 测试造数 |
| `src/spatial/analyze.py` | 离线分析：逐条件汇总（n=0→unknown）、逐轴响应表/图（**target/joint/object 三类** × x/y）、home 配对（共同有效 seed 交集）、report.md（无固定结论模板） |
| `src/spatial/diagnostics.py` | T06 `BASELINE_REPORT`（新 home 率 vs 历史参考、repeat 翻转、末态波动、计时）；T07 补充（初始距离/朝向分布、相对 home 下降）；T08 四情形汇总（A 目标独动失败+joint稳 / B 双失败 / C A2-vs-DP 配对 / D 小大位移）、**"仍向旧目标移动"可计算终点响应** + 替代解释（timeout/未接触/近未动）、G2_REVIEW_PACKET 生成 |
| `src/spatial/confirmation_design.py` | 确认集预注册规则（修订 2.1 §7 继承计划 7-T08）：每轴×每模型选率最接近 tau 的点（同距取小位移）+ 相邻点；冻结为 JSON+SHA256，二次冻结内容不同即拒 |

### L3 编排层

| 文件 | 功能 |
|---|---|
| `src/spatial/campaign.py` | 阶段票校验（REPLACE 占位/空 write_roots/hash 链断/issued_by∈{planner,user_direct_launch}）；**无票 T06+ 硬拒绝**；`run_spec_campaign` 通用阶段运行器（pilot 计时、预算守卫 1.5×最慢、条件置换 seed74001 入 manifest、t0 布局截图、确定性轨迹选择、resume 只补缺失、T06 home<0.50 暂停链）；`launch_chain` 发车链（需显式用户授权旗标；运行时从实际 gate 填票 hash 链）；PID 锁（活锁不抢/死锁接管留痕）；心跳 60s；GPU 预检（**按 PID 只计其他进程**显存，>500MiB 拒发 exit 3）；`campaign_state.json` + `pipeline_state.json` 唯一写者 |
| `src/spatial/nano.py` | 纳米链（V1 6 集 / R01 16 集共用代码路径）：load→condition→record→verify→analyze 全链；terminal.json 一次写入；resume-from；预算外推（含队列模式高估警示） |

### L4 状态与验收层（runs/ 证据树）

| 路径 | 功能 |
|---|---|
| `runs/<campaign_id>/<run_id>/manifest.json` | run 身份冻结（输入 hash、权重指纹、预期 key 全表、seeds、代码/git、resume 引用、条件执行顺序） |
| `…/conditions.json` + `…/episodes/<sha256(key)>.json` + `…/traces/*.npz` | 条件表冻结 / 单集封存（行+初始真值+交叉核验）/ 轨迹数组 |
| `…/episodes.csv` / `…/heartbeat.json` | 封存记录确定性重建 / 60s 心跳（活性信号） |
| `…/gate_report.json` | **验收票**：PASS/FAIL/PASS_WITH_LIMITATIONS + counts + violations；冻结 |
| `…/terminal.json` / `…/analysis/` / `…/BASELINE_REPORT.md` / `…/trace_selection.json` / `…/screenshots/` | 终态 / 分析输出 / 基线报告 / 确定性轨迹选择 / 布局核验截图 |
| `runs/bootstrap/` | T00 取证基线（inventory.json + EVIDENCE_AUDIT.md + 快照） |
| `runs/spatial_v1/20260905T050335Z-56bc8d80/` | V1 6 集纳米（T05）+ G1 前证据 |
| `runs/spatial_v1/20260905T083853Z-bb8a5778/` | **R01 16 集纳米 + R01_REVIEW_PACKET.md（当前交付）** |
| `runs/spatial_v1/g1_evidence/` | 原始输出存档（check-only、nano 输出、隔离复核、代码 hash 清单） |

### L5 协作层

| 路径 | 功能 |
|---|---|
| `.agents/AGENTS.md` | 协作协议（项目化）：三铁律、文件职责、**自主 Agent 动作白名单**（launcher-only、可写目录、禁杀进程、预算上限、发射前必过 nano） |
| `.agents/STATE.md` | 一屏状态页（当前：空闲，R01 审查门） |
| `.agents/DECISIONS.md` | 决策流水（append-only，含撤销自签票、预算估计等） |
| `.agents/claims/` | 认领锁（两个 claim 均已走完认领→释放生命周期） |
| `.agents/handoffs/` `.agents/incidents/` `.agents/templates/` | 交接 / 事故复盘 / pipeline-ops 模板副本 |
| `coordination/handoffs/` | G1 前交接（历史，保留） |
| `configs/model_variants.json` / `protocol_v1.json` | **V1 冻结文件（只读保留，修订 2.1 不追溯）** |
| `configs/model_variants_v2.json` | 4 变体（含 act_step1_no_te）；三 ACT 变体同权重同指纹；step1 ≠ 历史 A1 身份注明 |
| `configs/protocol_v2_nano.json` | R01 纳米 spec（16 集，已运行，gate PASS） |
| `configs/protocol_v2_design.json` | **仅设计**：T06=240 / T07=1520 / T07M=780 预算与复用规则；结构上不可启动（无 spec 字段，campaign 拒发） |
| `configs/launch/protocol_v2_t06.json` | **T06 冻结发射 spec**（用户 2026-09-05 直接批准）：home × 4 变体 × 20 seeds × 3 repeats × 1000 步 = 240 集，12h 上限，home<0.50 暂停链 |
| `configs/launch/protocol_v2_t07.json` | **T07 冻结发射 spec**（用户批准解除 24h 上限）：v2_38 全 38 条件 × A2+Diffusion × 20 seeds × 1000 步 = 1520 集，budget 72h（最坏 ~59h + 裕量），条件置换 seed 74001、布局截图、轨迹选择 |
| `configs/launch/ticket_T06.json` | T06 阶段票（issued_by=user_direct_launch，绑 T06 spec hash；前置 gate=R01 nano gate 的真实 hash；发车时生效并记录 issued_at_utc） |
| `configs/launch/ticket_T07.json` | T07 阶段票（前置 gate 字段由链在运行时从 T06 实际 gate 填充——对应计划"G1 预先条件授权"；直接走 --ticket 会被拒） |
| `configs/launch/launch_plan.json` | 发车链：T06 → gate → T07 → gate → T08（诊断+G2包+确认集冻结）→ **G2 停止**；含授权记录、中断恢复语义、时长预期（最坏 ~2.8 天）；T07M 未入链 |
| `docs/decisions/` | 规划者文件：PLAN_AMENDMENT_2_1_LITERATURE.md、DISPATCH_R01_LITERATURE_ALIGNMENT.md |
| `docs/literature/` | 规划者提供的外部文献摘要（转述，未独立核实） |
| `docs/decisions/`、`data/derived/` 其余 | 按阶段启用（T09 派生数据等） |
| `tests/spatial/`（14 文件，188 项） | 隔离/取证/条件/合同/环境/指标/策略/评估/验收/分析/编排/阶段链/诊断/确认集/v2 增量，含真实模型冒烟与故障注入 |

## 3. 单集数据流

```text
campaign.plan_from_spec          确定性 key（protocol_version|variant|condition|seed|repeat|train_seed_id）
  └→ nano / run_spec_campaign    pilot 估时 → 预算守卫 → 串行派发
       └→ policy_adapter         指纹核验 → LeRobot 加载 → A0/step1/A2 互斥模式切换
            └→ env_adapter       reset×1 → 按 kind 施加 → mj_forward → 重渲染 → 初始判据
                 └→ evaluate     推理循环（NaN 拒入环境）→ .tmp 校验 → 原子封存 JSON+NPZ
                      └→ verify  键集合/hash/长度/终点一致性 → gate_report.json（冻结）
                           └→ analyze / diagnostics  汇总·配对·图·四情形·旧目标响应·G2包
                                └→ confirmation_design  确认集预注册选择 + 冻结
```

## 4. pipeline-ops 对齐表（当前实际状态）

| pipeline-ops 准则 | 本仓库实现 | 状态 |
|---|---|---|
| 1. run 目录 write-once | `runs/<cid>/<rid>/`，manifest/conditions/gate/terminal 封存，失败保留另起 attempt | ✅ |
| 2. 验收票 + 指认制 | gate_report.json；campaign 凭显式 gate hash 引用前置，禁止扫描最新 | ✅ |
| 3. 纳米预演（质量阈值分层） | V1 6 集 + R01 16 集两次真实 nano；gate 只查管道完整性；长跑前 check-only | ✅ |
| 4. 单一事实源 | `pipeline_state.json`（编排器独占写）+ `campaign_state.json`（campaign 独占写） | ✅ |
| 5. resume 携带语义状态 | resume-from 显式 key+hash 引用、只补缺失、跨 attempt 禁重复 key（故障注入测试覆盖：nano 与 stage runner 双路径） | ✅ |
| 失败 playbook / 故障交接包 | HANDOFF_TEMPLATES §4 + `.agents/incidents/`；exit 2/3/4 区分合同/暂停/故障 | ✅ |
| 多 Agent：claims 锁 | `.agents/claims/` 两个 claim 均完整走完 认领→释放 | ✅ |
| 多 Agent：STATE.md 拆分 | 一屏 STATE + DECISIONS 流水 + handoffs/incidents 归档 | ✅ |
| 多 Agent：动作白名单 | `.agents/AGENTS.md`（launcher-only、可写目录、预算上限、禁杀进程） | ✅ |
| 脚手架 | 已运行（幂等，规划者根部文档零覆盖） | ✅ |
| git 交接纪律 | 本地 git + GitHub 私有远端（smartlotus/doastra），commit 关联证据 | ✅ |
| 重资源串行 | GPU 预检按 PID 排除自身后 >500MiB 拒发；PID 锁；单活 GL renderer 纪律 | ✅ |

**诚实说明**：T00—T05 实施时未加载 pipeline-ops skill，遵循项目规划文档（两者同源于
PushT 流水线实践，机制重合）；自 pipeline-ops 对齐轮起，协作流程显式按该 skill 运行
（脚手架、STATE/DECISIONS、claims、git push）。

## 5. 当前状态与下一步

- 已完成：T00—T05（G1 包）、R01 增量（修订 2.1：act_step1_no_te、object_shift/v2_38、16 集纳米 PASS）
- **用户批准（2026-09-05）**：T06 直接批准；T07 解除 24h 上限、按最坏 ~59h 设计（票面 72h）
- **当前状态：发射就绪，等"发车"指令。** 发车后整链自动运行：T06（240 集，最坏 ~8h）→ gate → T07（1520 集，最坏 ~59h）→ gate → T08（诊断 + G2 包 + 确认集冻结，数分钟）→ **G2 停止**（不训练、不采集）
- 中断恢复：重跑同一命令自动跳过 PASS 环节、从断点续跑（显式 key+hash 复用，零重复 key）；心跳每 60s 更新
- 发射命令：`& .\scripts\launch.ps1 -Module spatial.campaign -ModuleArgs @('--launch-plan','C:\Users\28389\Desktop\doastra\configs\launch\launch_plan.json','--user-authorized')`
- T07M（780，可选）未入链，需单独决策
- 机器要求：发射期间保持开机与登录会话（GL 渲染需要真实桌面会话）
