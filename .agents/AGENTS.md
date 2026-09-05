# AGENTS.md — doastra 多 Agent 协作协议（pipeline-ops 对齐）

> 任何 AI Agent 开工前必读。读完本文件 + STATE.md + pipeline_state.json 即可开工。
> **本项目协议层级**：根部 `AGENTS.md`（规划者的 Doastra 执行协议，最高优先）→ 本文件（协作流程）→
> `IMPLEMENTATION_PLAN.md` / `ISOLATION_AND_LAYOUT.md`（研究合同）。

## 三条铁律

1. **开工先读，收工必写**：开工 = `git pull` + 读 `.agents/STATE.md` / `pipeline_state.json` / 根部 `AGENTS.md`；收工 = 更新 STATE.md（一屏内）+ 追加 DECISIONS.md + 释放 claim + `git commit` + `git push`。交接靠机制（diff），不靠记忆。
2. **动文件先认领**：改共享代码/配置前在 `.agents/claims/` 写认领文件（owner/时间/范围/预计时长）；发现已被认领就停，不抢。陈旧 claim（owner 会话已结束）可释放，但必须在原文件留注。
3. **产物只写 run 目录，状态只有编排器能写**：任何人不准旁路写 `pipeline_state.json` 与 `runs/<campaign_id>/campaign_state.json`，不准覆盖历史产物（write-once：`manifest/conditions/gate_report/terminal/inventory` 封存后只读；失败保留原位另起新 run）。

## 文件职责

| 路径 | 职责 | 谁写 |
|---|---|---|
| `pipeline_state.json` | 权威状态（唯一事实源） | 仅编排器（spatial.campaign / 执行 AI 会话） |
| `.agents/STATE.md` | 给人看的一屏状态快照 | 任何 Agent 收工时 |
| `.agents/DECISIONS.md` | 决策流水（append-only） | 做决策的 Agent |
| `.agents/handoffs/` | 协作交接（一次一签） | 交接发起方 |
| `.agents/claims/` | 文件/领域锁 | 认领方 |
| `.agents/incidents/` | 事故复盘 + 故障交接包 | 处理方 |
| `runs/<campaign_id>/<run_id>/` | 实验产物（write-once） | 该 run 的执行者 |
| `coordination/` | 项目自有协作区（G1 前历史交接在此，向 `.agents/` 演进） | 执行/规划 AI |

## 与项目自有结构的关系（避免双头协议）

- 研究合同（协议 V1、隔离规则、阶段票）以根部 `AGENTS.md` + `IMPLEMENTATION_PLAN.md` 为准，本文件只管 **协作流程**；
- `coordination/handoffs/` 是项目规划文档指定的交接位置（G1 前的交接在那里）；**自 G1 起，新交接写 `.agents/handoffs/`**；
- 运行期机器状态在 `runs/<campaign_id>/campaign_state.json`（spatial.campaign 独占写）；`pipeline_state.json` 是跨 campaign 的权威登记，两者冲突时以 gate_report.json 原始证据裁决。

## 工作节奏

开工：pull → 读状态 → 查 claims → 认领 → 干活
收工：更新 STATE.md（一屏内）→ 记决策 → 释放 claim → commit + push

## 自主 Agent 动作白名单（本项目实际约束）

- **允许执行的脚本路径**：仅 `scripts/launch.ps1`（模块白名单 pytest / spatial.*）；skill 脚本（如 pipeline-ops scaffold）可在会话内直接运行，但只允许写 doastra
- **允许写入的目录**：仅 `C:\Users\28389\Desktop\doastra`（新产物进 `runs/<campaign_id>/<run_id>/`，缓存进 `.runtime/`，派生数据进 `data/derived/`）
- **禁止动作**：写旧 `C:\Users\28389\Desktop\lerobot` 树任何内容 / 杀他人进程 / 删非本次 run 文件 / 旁路写状态文件 / 绕过 launcher 直接跑旧脚本 / 自动训练与实机运动（需用户单独授权）/ 未经用户指令发布远端
- **预算上限**：重试最多 2 次（每次新 attempt run）；磁盘剩余 <20GB 停止发射；GPU 被占（nvidia-smi >500MiB）拒发（exit 3）
- **发射前检查**：改过任何代码 → 先过纳米预演（nano 的 gate 只查管道完整性，质量阈值只在长预算生效）；`spatial.campaign --spec ... --check-only` 绿了才长跑
- 遇白名单外动作：停下并生成故障交接包（`.agents/incidents/`），不绕路
