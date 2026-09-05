# R01：文献对照增量派发

你是执行AI，负责已有doastra基础工程的增量完善，不重做T00—T05，不自行改研究目标。

## 先读

1. C:\Users\28389\Desktop\doastra\AGENTS.md
2. ISOLATION_AND_LAYOUT.md
3. IMPLEMENTATION_PLAN.md
4. docs/decisions/PLAN_AMENDMENT_2_1_LITERATURE.md（涉及条款覆盖旧计划）
5. G1_REVIEW_PACKET.md及当前真实代码/spec。

只写doastra，lerobot整体只读。检查本项目claims，不覆盖其他执行者工作。

## 必须完成

- 新增act_step1_no_te；保持A0/A2/DP行为，确认与旧A1 queue3区别。
- 增加object_shift的12条件；V1仍26，新协议38，显式版本选择。
- 逐层更新contracts、conditions、env_adapter、policy_adapter、evaluate/verify/analyze的支持；不得只改配置而漏验收/图例。
- 旧配置与原始结果不改。创建configs/model_variants_v2.json、protocol_v2_nano.json和protocol_v2_design.json。design只描述240/1520/可选780预算，不伪装可启动票。
- 更新测试：模型同权重、队列/TE互斥reset、object只变物体、共同平移保持相对位置、旧26与新38、非法协议拒绝、报告显示新轴、重复key与hash门。
- 原165项测试数量不作为门槛；运行现有受影响测试与新增测试，报告真实数量和失败。不修改测试来迎合错误实现。
- 专用nano为home与object_x_p010、4模型、2seed、3步，共16集；新run冻结来源，旧6集保留。
- nano必须经过真实四变体加载→条件→记录→验收→分析；低成功率不算故障。
- 隔离审计记录旧实际输入前后hash、缓存真实路径；不重训、不修改旧环境。
- 提供240基线/1520扫描和可选机制面板预算估计，说明nano外推局限及原预算是否足够。

## 文件范围

允许维护doastra/src/spatial、tests/spatial、scripts中确实受影响文件；新增上面v2配置；结果写新runs；交接写coordination。不得覆盖旧protocol_v1、model_variants、原G1包和旧runs。别批量整理无关代码。

## 交付

在新run生成R01_REVIEW_PACKET.md，写清：
- 修改列表、Git/代码hash、实际命令/exit code。
- 旧协议兼容测试、新变体与38条件证据。
- 新16集gate与原始轨迹绝对路径、隔离检查。
- 尚未运行的240/1520/机制面板，分别注明仅设计。
- 预算、局限、前置G1证据索引。

在此停止，交还规划者。不能自签T06/T07票，不能开始训练、采集或视觉/评分目标解耦实验。
