# 项目状态（唯一给人看的状态页）

> 规则：只反映"现在"，一屏以内。过时内容移入 `.agents/handoffs/` 归档。
> 最后更新：2026-09-05（T06/T07 已获批，等发车） by ZCode (exec AI)

## 现在

- 正在跑：空闲（等用户发车指令；T06/T07 票已预注册于 `configs/launch/`）
- 上一结果：R01 纳米 PASS — `runs/spatial_v1/20260905T083853Z-bb8a5778/gate_report.json`（16/16 集，4 变体，0 缺失 0 重复）

## 流水线全景

| 环节 | 状态 | run_id / 锚点 | 验收票 |
|---|---|---|---|
| T00—T05 | PASS | git 锚点见 G1 包 | G1_REVIEW_PACKET.md |
| R01 增量nano | PASS | 20260905T083853Z-bb8a5778 | gate 16/16 + R01_REVIEW_PACKET.md |
| T06(240) | PENDING（用户已批） | spec+票就绪 | configs/launch/ticket_T06.json |
| T07(1520, 72h上限) | PENDING（用户已批，24h上限解除） | spec+票就绪（gate 字段发射时填充） | configs/launch/ticket_T07.json |
| T08 诊断+G2包 | PENDING（链末自动） | — | needs T07 gate |
| T07M(780) | BLOCKED | — | 可选，需单独决策，未入链 |

## 下一步

1. 全部代码就绪：T06(240)→T07(1520)→T08(诊断+G2包+确认集冻结) 整链可一键发射
2. 等用户"发车"指令后执行：`& .\scripts\launch.ps1 -Module spatial.campaign -ModuleArgs @('--launch-plan','C:\Users\28389\Desktop\doastra\configs\launch\launch_plan.json','--user-authorized')`
3. 中断恢复：重跑同一命令即自动跳过 PASS 环节、从断点续跑（不产生重复 key）

## 阻塞 / 待人决定

- 仅等待"发车"指令（用户 2026-09-05 已批 T06；T07 解除 24h 上限、按最坏 ~59h 设计、票面 72h）
- 预期总时长最坏 ~2.8 天（T06 ~8h + T07 ~59h + T08 数分钟）；期间机器需保持开机与登录会话
- T07M(780) 可选，未入链，需单独决策
