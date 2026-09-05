# 项目状态（唯一给人看的状态页）

> 规则：只反映"现在"，一屏以内。过时内容移入 `.agents/handoffs/` 归档。
> 最后更新：2026-09-05 by ZCode (exec AI)

## 现在

- 正在跑：空闲（G1 决策门，pipeline_state.json `paused=true`）
- 上一结果：T05 纳米链 PASS — `runs/spatial_v1/20260905T050335Z-56bc8d80/gate_report.json`（6/6 集，0 缺失 0 重复）

## 流水线全景

| 环节 | 状态 | run_id / 锚点 | 验收票 |
|---|---|---|---|
| T00 取证 | PASS | runs/bootstrap | runs/bootstrap/inventory.json |
| T01 合同 | PASS | git b9e9723 | pytest exit 0 |
| T02 环境 | PASS | git 46c143a | pytest exit 0 |
| T03 策略 | PASS | git b7c413c | pytest exit 0（含真实3模型冒烟） |
| T04 验收 | PASS | git 502ee99 | pytest exit 0 |
| T05 纳米 | PASS | 20260905T050335Z-56bc8d80 | gate_report.json + 隔离复核 PASS |
| G1 审查 | RUNNING | — | G1_REVIEW_PACKET.md |
| T06—T12 | BLOCKED | — | 等阶段票 |

## 下一步

1. 规划者审查 `G1_REVIEW_PACKET.md`，签发 T06 阶段票 + T06 spec（裁决 Diffusion 预算分批方案）
2. 执行 AI 凭票跑：`& .\scripts\launch.ps1 -Module spatial.campaign -ModuleArgs @('--spec','<T06 spec>','--stage','T06','--ticket','<票路径>')`

## 阻塞 / 待人决定

- T06+ 全部等阶段票（campaign 对无票 T06+ 硬拒绝，有测试）
- Diffusion 1000 步外推超 T06/T07 墙钟预算：需规划者决定分批/预算修订（证据：G1 包第 5 节）
