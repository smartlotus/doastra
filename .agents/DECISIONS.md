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
