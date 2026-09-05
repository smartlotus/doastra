# 项目状态（唯一给人看的状态页）

> 规则：只反映"现在"，一屏以内。过时内容移入 `.agents/handoffs/` 归档。
> 最后更新：2026-09-05（R01 完成） by ZCode (exec AI)

## 现在

- 正在跑：空闲（R01 审查门，pipeline_state.json `paused=true`）
- 上一结果：R01 纳米 PASS — `runs/spatial_v1/20260905T083853Z-bb8a5778/gate_report.json`（16/16 集，4 变体，0 缺失 0 重复）

## 流水线全景

| 环节 | 状态 | run_id / 锚点 | 验收票 |
|---|---|---|---|
| T00 取证 | PASS | runs/bootstrap | runs/bootstrap/inventory.json |
| T01—T04 | PASS | git b9e9723 / 46c143a / b7c413c / 502ee99 | pytest exit 0 |
| T05 纳米(V1 6集) | PASS | 20260905T050335Z-56bc8d80 | gate_report.json + 隔离复核 PASS |
| G1 审查 | RUNNING | — | G1_REVIEW_PACKET.md |
| R01 增量nano | PASS | 20260905T083853Z-bb8a5778 | gate 16/16 + R01_REVIEW_PACKET.md |
| T06(240)/T07(1520)/T07M(780) | BLOCKED | — | 等规划者票（修订2.1 数量，仅设计 protocol_v2_design.json） |

## 下一步

1. R01 已完成（计划修订2.1 + DISPATCH_R01：新变体 act_step1_no_te、38 条件、16 集真实 nano PASS、187 测试全绿）
2. R01_REVIEW_PACKET 交规划者核查（与 G1 证据一并），再决定 T06/T07/T07M 正式票
3. 上一轮自签的 T06/T07 票与 configs/launch/ 已按"不能自签票"撤销；launch_chain 机器保留待票

## 阻塞 / 待人决定

- T06(240)/T07(1520)/T07M(780) 全部等规划者票（campaign 对无票阶段硬拒绝）
- T07 的 Diffusion 最坏外推约 59h 超出 24h 上限（20% 失败约 17h）：需规划者预先决定分批/缩减设计；禁止缩步数或挑有利点（R01_REVIEW_PACKET §7）
