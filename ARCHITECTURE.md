# Doastra 架构与文件功能说明

> 本文描述仓库的科研自动 Agent 架构、每个文件的功能，以及与
> [pipeline-ops](C:\Users\28389\.agents\skills\pipeline-ops\SKILL.md) 协作的逐条对齐关系。
> 研究合同的权威来源仍是规划者的六份文档（AGENTS / README / ISOLATION_AND_LAYOUT /
> IMPLEMENTATION_PLAN / STAGE_FILE_MAP / HANDOFF_TEMPLATES），本文不取代它们。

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
│ L3 编排层（串行调度 · 断点重入 · 资源锁）                                │
│   spatial.campaign   spatial.nano                                      │
├───────────────────────────────────────────────────────────────────────┤
│ L2 执行层（受控环境 · 策略 · 记录 · 分析）                               │
│   spatial.env_adapter · policy_adapter · evaluate · verify · analyze   │
│   spatial.metrics · conditions · contracts                             │
├───────────────────────────────────────────────────────────────────────┤
│ L1 隔离与取证层（隔离契约 · 只读资源 · 写路径防护）                       │
│   scripts/launch.ps1   spatial.isolation · inventory                   │
│   configs/resources.json                                               │
└───────────────────────────────────────────────────────────────────────┘
        ↓ 只读引用（旧树，永不写入）
   C:\Users\28389\Desktop\lerobot\so101-workspace（Python/权重/数据/XML/环境源码）
```

设计原则（对应 pipeline-ops）：**目标不是"一次过"，而是"失败便宜"**——
L0 失败可检测（每环 gate_report.json）→ L1 失败自动降级（resume/attempt run）→
L2 失败升级给人（故障交接包）。

## 2. 逐文件功能

### 顶层

| 文件 | 功能 | 写者 |
|---|---|---|
| `AGENTS.md` | 规划者的 Doastra 执行协议（12 条铁律：双根隔离、write-once、阶段票、GPU 串行等）。**最高优先，任何 Agent 不得修改** | 规划者 |
| `README.md` | 项目意图、推进流程、阅读顺序（规划文档 v2.0） | 规划者 |
| `ISOLATION_AND_LAYOUT.md` | 双根路径、launcher 职责表、环境变量表、Python 防护合同、隔离验收清单 | 规划者 |
| `IMPLEMENTATION_PLAN.md` | 13 任务（T00—T12）步骤、协议 V1、指标、预算、验收、停止点 | 规划者 |
| `STAGE_FILE_MAP.md` | 每阶段应创建的代码/配置/产物对照表 | 规划者 |
| `HANDOFF_TEMPLATES.md` | 派发/结果包/故障包/阶段票的可复制模板 | 规划者 |
| `ARCHITECTURE.md` | 本文件：架构、逐文件功能、pipeline-ops 对齐 | 执行 AI |
| `G1_REVIEW_PACKET.md` | G1 决策门证据包（T00—T05 全部证据索引） | 执行 AI |
| `pytest.ini` | pytest 默认：cache 进 `.runtime/pytest`、testpaths、-q | 执行 AI |
| `.gitignore` | 排除 `.runtime/`、`.venv/`、`__pycache__/`（runs/ 下的小体积证据**有意入库**） | 执行 AI |
| `pipeline_state.json` | **权威状态**（单一事实源）：14 个环节的状态/run_id/gate 指针/attempts/依赖；paused=G1 门 | 仅编排器 |

### L1 隔离与取证层

| 文件 | 功能 |
|---|---|
| `scripts/launch.ps1` | **唯一 Python 入口**。cwd=NEW_ROOT → 先建 `.runtime` 子目录 → 设置进程级环境变量（PYTHONDONTWRITEBYTECODE/PYTHONNOUSERSITE/PYTHONPATH/HF_*/TORCH_*/TMP/TEMP/TMPDIR/CUDA_CACHE_PATH 等，收工还原）→ 校验模块白名单（pytest、spatial.*）→ 参数数组调用旧 Python `-B`（绝不拼字符串进 shell）。exit code 契约：0/2/3/4 |
| `src/spatial/__init__.py` | 包标识，零导入副作用（不引 torch/mujoco/lerobot） |
| `src/spatial/isolation.py` | `resolve_output`（词法 abspath + 物理 resolve 双包含检查：拒 `../`、外部绝对路径、junction 逃逸）；`validate_resources`（资源缺失报错不替代）；`assert_runtime_isolated`/`runtime_isolation_violations`（cwd/字节码禁写/PYTHONPATH/12 个缓存变量/HF 离线） |
| `src/spatial/inventory.py` | T00 取证：资源 hash 树、目录 before/after 快照、stdlib csv 重算历史 2×2 表、complete 标志勘误、目标定位 208/204 审计、源码语义文本核对、版本/Git/磁盘/进程/GPU 盘点；`--recheck`：对基线做增量 hash+快照对比（T05 隔离复核） |
| `configs/resources.json` | 只读资源钉死清单（旧 Python/ACT/Diffusion/数据/XML/环境源码/历史证据，全部带 role=read_only 与说明）；`output_roots`；`forbidden_write_roots` |

### L2 执行层

| 文件 | 功能 |
|---|---|
| `src/spatial/conditions.py` | 确定性生成 V1 固定 26 条件（home + target_shift 12 + joint_shift 12 + 历史锚点 `target_x_m0517`）；纯 stdlib 不碰 RNG；ID 编码防浮点碰撞；`conditions_hash` |
| `src/spatial/contracts.py` | spec/变体校验（错误消息必含字段名）：单位 m、坐标有限、模型枚举 act_a0/act_a2/diffusion、seed 无重复、budget>0、output_root 过 resolve_output、XML sha256 校验；checkpoint 指纹 sha256；`spec_fingerprint`；`inference_seed = base + stride×repeat + env_seed` |
| `src/spatial/env_adapter.py` | 只读加载旧 PushT（临时 sys.path + `__file__`/sha256 留痕）；`apply_condition`：恰一次 `env.reset(seed)` 后按条件平移 T_sign body_pos（target_shift）或再加 block qpos（joint_shift），mj_forward 后重渲染（绝不返回条件前旧图）；真值记录（block/target/EE/关节/mocap 命令位**分列**）；初始判据 + 旧 helper 布尔交叉核验；`set_block_pose` 仅测试用 |
| `src/spatial/metrics.py` | 完整 0—180° 角差（`atan2(sin,cos)`，180 不折叠）；折叠值仅对照旧列；`pose_match`（15mm∧5°）；Wilson 95%（n=0→None）；exact McNemar；`classify_reliable`（tau=.80 → reliable/below/uncertain/unknown）；seed 聚类 bootstrap（重复推理不当独立样本） |
| `src/spatial/policy_adapter.py` | 显式 checkpoint 加载（权重/config 指纹重 hash 不符即停；**无 latest_checkpoint**）；镜像旧 load_policy 语义走 LeRobot API（from_pretrained→eval→pre/post processors，不自创归一化）；A2 切换镜像旧 apply_mode（config 标志与 ensembler/queue 对象同时换）；`fix_obs_batch` 逐字保留；`warmup_policy` 独立计时预热（后重置） |
| `src/spatial/evaluate.py` | 单集执行与防篡改记录：逐集 `policy.reset`、推理种子公式、NaN/坏形状 → error 且**不进环境**；计时 CUDA 同步包围 select_action（渲染/step 另计）；3.2 全字段行（episodes.csv 28 列）+ NPZ 12 数组（t0 含、t0 无动作）；`.tmp` 校验（长度/有限值/key）后原子 rename；文件名=SHA256(逻辑 key)，拒绝覆写 |
| `src/spatial/verify.py` | **验收门**：expected/observed 键集合严格一致（缺失/意外/重复全 FAIL，不看总行数）；trace hash/长度/终点与 CSV 一致性；checkpoint 重 hash；重建 episodes.csv；逐条件计数；`gate_report.json` 一次写入后冻结（重入返回冻结票）；`synthetic_run` 供测试造合成 run |
| `src/spatial/analyze.py` | 离线分析：逐条件汇总（成功率/Wilson/分级/**n=0=unknown**）；逐轴响应表（target/joint×x/y 分开）；home 配对（仅共同有效 seed 交集 + exact McNemar）；PNG 图 + 原始绘图 CSV；report.md（无固定结论模板，区分执行有效 vs 研究效果） |

### L3 编排层

| 文件 | 功能 |
|---|---|
| `src/spatial/campaign.py` | 串行调度：`--check-only`（零运行全校验）；阶段票校验（REPLACE 占位/空 allowed_write_roots/hash 链断/decision≠APPROVED → 拒）；**无票 T06+ 硬拒绝**；PID campaign 锁（活锁不抢、死锁接管留痕、永不按超时删锁）；心跳 60s 原子更新；GPU 预检（>500MiB 拒发 exit 3）；`campaign_state.json` 唯一写者（旧 pipeline_state 只读）；`plan_from_spec` 确定性展开全部 episode key |
| `src/spatial/nano.py` | 纳米链（2 seed × 3 模型 × 3 步 × home = 6 集）：真实 load→condition→record→verify→analyze 全链；terminal.json 一次写入；resume-from（显式 key+hash 引用已封存集，只补缺失，跨 attempt 无重复 key）；预算余量检查（<1.5× 最慢单集停发，exit 3）；T06/T07 成本外推（含队列模式高估警示） |

### L4 状态与验收层

| 路径 | 功能 |
|---|---|
| `pipeline_state.json` | 跨 campaign 权威登记：T00—T12 每环 status/run_id/gate 指针/attempts/depends_on；decision_gates G1/G2/G3 |
| `runs/<campaign_id>/<run_id>/manifest.json` | run 身份冻结：输入路径+hash、权重指纹、预期 key 全列表、seed、代码/git/python、resume_from_run+已封存 key 引用 |
| `runs/.../conditions.json` | 本 run 条件表冻结（hash 入 manifest） |
| `runs/.../episodes/<sha256(key)>.json` | 单集封存记录（行 + 初始真值 + 种子 + 交叉核验） |
| `runs/.../traces/<sha256(key)>.npz` | 轨迹（t/block/target/ee/action/joint/dxy/yaw/coverage，t0 含） |
| `runs/.../episodes.csv` | 由封存单集确定性重建的汇总 |
| `runs/.../heartbeat.json` | 60s 心跳（活性信号，非完成记录） |
| `runs/.../gate_report.json` | **验收票**：verdict ∈ PASS/FAIL/PASS_WITH_LIMITATIONS + counts + violations；冻结 |
| `runs/.../terminal.json` | 本次尝试终态（verdict/墙钟/磁盘/计时/外推），一次写入 |
| `runs/.../analysis/` | analyze 输出（CSV/PNG/report.md） |
| `runs/bootstrap/` | T00 取证基线（inventory.json + EVIDENCE_AUDIT.md + 快照） |
| `runs/spatial_v1/g1_evidence/` | G1 包原始输出存档（check_only/nano 输出/隔离复核/代码 hash 清单） |

### L5 协作层

| 路径 | 功能 |
|---|---|
| `.agents/AGENTS.md` | 协作协议（项目化）：三铁律、文件职责、动作白名单（launcher-only、可写目录、禁止动作、预算上限、发射前必过 nano） |
| `.agents/STATE.md` | 一屏状态页（只反映"现在"） |
| `.agents/DECISIONS.md` | 决策流水（append-only） |
| `.agents/claims/` | 文件/领域认领锁 |
| `.agents/handoffs/`、`.agents/incidents/` | 交接与事故复盘（G1 起新交接写这里；`coordination/` 保留 G1 前历史） |
| `.agents/templates/` | pipeline-ops 模板副本 |
| `coordination/handoffs/` | G1 前交接（`20260905_T00-T05_G1_handoff.md`） |
| `configs/model_variants.json` | 三个模型变体身份（A0 队列控制 / A2 时间集成 / Diffusion 作者检查点），权重指纹，train_seed_id=author_unknown |
| `configs/protocol_v1.json` | T05 冻结 spec（nano）+ 协议 V1 常量（判据/tau/bootstrap）+ T06/T07 预算参考（不可运行节） |
| `configs/` 其余 | 阶段 spec 的落点（T06 spec 待规划者签发） |
| `docs/literature/`、`docs/decisions/`、`data/derived/` | 文献/决策文档/派生数据的规划落点（按阶段启用） |
| `tests/spatial/`（11 文件） | 165 项测试：隔离/取证/条件/合同/环境/指标/策略/评估/验收/分析/编排，含真实模型冒烟与故障注入 |

## 3. 单集数据流（A→B→C→D 环内的一个 episode）

```text
campaign.plan_from_spec          生成确定性 key 清单（protocol_version|variant|condition|seed|repeat|train_seed）
  └→ nano/campaign 派发
       └→ policy_adapter.load_policy_variant   指纹核验 → LeRobot 加载 → A0/A2 模式
            └→ env_adapter.apply_condition     reset×1 → 平移 → mj_forward → 重渲染 → 初始判据
                 └→ evaluate.run_episode       推理循环（NaN 拒入环境）→ .tmp 校验 → 原子封存 JSON+NPZ
                      └→ verify.verify_run     键集合/hash/长度/终点一致性 → gate_report.json（冻结）
                           └→ analyze.analyze_run  汇总/配对/图 → report.md
```

## 4. pipeline-ops 对齐表（逐准则）

| pipeline-ops 准则 | 本仓库实现 | 状态 |
|---|---|---|
| 1. run 目录 write-once | `runs/<cid>/<rid>/`，manifest/conditions/gate/terminal 封存，失败保留另起 attempt | ✅ |
| 2. 验收票 + 指认制 | gate_report.json（PASS/FAIL/PASS_WITH_LIMITATIONS）；campaign 凭显式 gate hash 引用前置，**禁止扫描最新**（inventory 钉死路径） | ✅ |
| 3. 纳米预演 | 6 集×3 步全链 nano；gate 只查管道完整性（零成功仍 PASS）；长跑需 check-only 绿 | ✅ |
| 4. 单一事实源 | `pipeline_state.json`（编排器独占写）+ `campaign_state.json`（spatial.campaign 独占写）；心跳/日志只是只读视图 | ✅ |
| 5. resume 携带语义状态 | resume-from：显式 key+trace_sha256 引用已封存集，只补缺失，跨 attempt 禁重复 key（故障注入测试覆盖） | ✅ |
| 失败 playbook / 故障交接包 | HANDOFF_TEMPLATES §4 模板 + `.agents/incidents/`；退出码 2/3/4 区分合同/暂停/故障 | ✅ |
| 多 Agent：claims 锁 | `.agents/claims/`（本次对齐工作自身已走完 认领→释放 生命周期） | ✅ |
| 多 Agent：STATE.md 拆分 | 一屏 STATE.md + DECISIONS.md 流水 + handoffs/incidents 归档 | ✅ |
| 多 Agent：动作白名单 | `.agents/AGENTS.md` 白名单节：launcher-only、可写目录、禁杀进程、预算上限 | ✅ |
| 脚手架 scaffold_workspace.py | 已运行（幂等，根部规划文档零覆盖） | ✅ |
| git 交接纪律 | 本地 git（10+ 提交，commit 关联证据）+ GitHub 私有远端（本次创建） | ✅ |
| 重资源串行 | GPU 预检拒发（exit 3）、PID 锁、单活 GL renderer 纪律 | ✅ |

**诚实说明**：T00—T05 实施时**没有加载** pipeline-ops skill，遵循的是本项目规划文档；两者同源于
PushT 流水线实践，机制天然重合。本次按用户指令完成显式对齐（`.agents/` 协作区、
pipeline_state.json、claims 生命周期、脚手架），上表为对齐后的实际状态。
