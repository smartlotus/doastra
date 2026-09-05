# 决策流水（append-only：日期 | 决策 | 理由 | 证据/commit）

| 日期 | 决策 | 理由 | 证据 |
|---|---|---|---|
| 2026-09-05 | doastra 初始化本地 git 仓库（无远端），用户指令后推送到 GitHub 远端 | 计划 manifest 要求 commit/dirty 状态；commit 即交接锚点 | 04c0b3b 起 |
| 2026-09-05 | 新模块哈希/快照工具放入 inventory.py（T00），隔离复核以 `--recheck` 子命令实现（T05） | T00 证据 write-once 后 T05 只读复算；不新增 T05 代码面 | 2ff4e58 |
| 2026-09-05 | 复制 torchvision resnet18 权重到 .runtime/cache/torch 并记录 sha256（不下载、不改旧缓存） | ACT backbone 必需；TORCH_HOME 已重定向进 doastra | configs/protocol_v1.json cache_mirror |
| 2026-09-05 | 测试与运行保持"单活 GL renderer"纪律（串行 env 工厂） | 实测同一进程两个活 renderer 产生全黑帧 | test_env_adapter.py 注释 + git 46c143a |
| 2026-09-05 | 修正 forward-counting 语义：A0 与 Diffusion 均为队列模式（1 次前向≈6 个动作），A2 每步前向 | 证据诚实性；纳米实测延迟模式（diffusion 首调 ~1.6s 后续 ~2ms） | cbefa85 |
| 2026-09-05 | 采用 pipeline-ops 协作区（.agents/ + pipeline_state.json），与项目自有 coordination/ 并存并定义演进规则 | 用户指令"结构对齐 pipeline-ops"；根 AGENTS.md（规划者协议）不被覆盖，本文件只管协作流程 | 本次提交 |
| 2026-09-05 | 不整体采纳 scaffold 的 .gitignore.recommended（删除该参考文件） | runs/ 下的 NPZ/CSV/JSON 是小体积验收证据，必须入库；.runtime/ 已被现有 .gitignore 排除 | 本次提交 + .gitignore |
| 2026-09-05 | GitHub 远端建为 private | 研究代码默认最小可见性，用户可随时改公开 | gh repo create |
| 2026-09-05 | 实现全自动化发车链（T06→T07→T08/G2包），campaign 增加 run_spec_campaign 与 launch_chain | 用户指令"构建全自动化流程，等发车指令"；T06/T07 用既有模块（STAGE_FILE_MAP），T08 的确定性部分（四情形/旧目标响应/确认集预注册规则）按计划 7-T08 实现，T09—T12 仍按门冻结不建空壳 | 本次提交 |
| 2026-09-05 | 阶段票 issued_by 扩展为 {planner, user_direct_launch} | 根协议规定"用户负责派发"；用户"发车"指令即直接派发授权，票仍强制 hash 链/预算/禁训练字段；链启动时记录 issued_at_utc | 本次提交 |
| 2026-09-05 | T07 票的 prerequisite_gate 字段由链在运行时从 T06 实际 gate 填充（对应计划"G1预先条件授权"）；直接用该票文件走 --ticket 会被校验拒绝 | gate hash 依赖 T06 运行结果，无法预写；运行时填充保持 hash 链完整 | 本次提交 |
| 2026-09-05 | .gitignore 排除 runs/**/traces/*.npz 与 runs/_selftest_*/ | T07 轨迹约 260MB 不适合入库；验收票/JSON/CSV/报告仍入库，trace hash 由 gate 本地核验 | 本次提交 |
| 2026-09-05 | gpu_preflight 只统计其他进程的显存占用（--query-compute-apps 按 PID 排除自身） | 同解释器内先前的 CUDA 上下文不应阻塞后续阶段；全量测试暴露此问题 | 本次提交 |
| 2026-09-05 | 撤销上一轮自签的 T06/T07 阶段票与 configs/launch/（含 launch_plan），改按修订2.1交付 R01 | 规划者明确"不签发T06批准票""不能自签T06/T07票"；修订2.1数量变更（240/1520/780） | 本次提交 |
| 2026-09-05 | 新增 act_step1_no_te（队列1无TE）与 object_shift 12条件（v2_38=26+12），v1_26 语义逐行不变 | DISPATCH_R01 必须完成项；修订2.1 §4/§5 | 本次提交 |
| 2026-09-05 | T06/T07 预算估计：T06≈8h<12h；T07 的 Diffusion 最坏≈59h≫24h（20%失败≈17h），需规划者分批决策 | R01 实测外推，粗界；禁止缩步数/挑有利点 | R01_REVIEW_PACKET §7 |
| 2026-09-05 | 用户直接批准：T06（240集/12h）照批；T07 解除 24h 上限按最坏 ~59h 设计（票面 72h 含裕量） | 用户为最高派发权威（根协议：用户负责派发与资源决策）；票以 issued_by=user_direct_launch 记录，hash 链/预算/禁训练字段完整 | configs/launch/（票+launch_plan） |
| 2026-09-05 | 发车链定稿：T06→T07→T08（诊断+G2包+确认集冻结），G2 停止；T07M 不入链 | 用户批准范围仅 T06/T07；修订2.1 规定 T07M 需单独决策、不自动追加 | configs/launch/launch_plan.json |
| 2026-09-05 | 修复 condition_order_seed 双位置读取（spec 顶层或 seeds 下均接受），补测试 | T07 v2 spec 将置换种子放在 seeds 下，原实现只读顶层会导致置换失效 | 本次提交 |
