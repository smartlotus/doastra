# 执行与结果交接模板

## 1. 首次派发：复制给执行 AI

```text
你负责实施本地空间泛化研究计划的基础阶段。

新项目根：C:\Users\28389\Desktop\doastra；只读资源根：C:\Users\28389\Desktop\lerobot\so101-workspace
计划：C:\Users\28389\Desktop\doastra\IMPLEMENTATION_PLAN.md

先读doastra的AGENTS.md、README.md、ISOLATION_AND_LAYOUT.md、STAGE_FILE_MAP.md和IMPLEMENTATION_PLAN.md，再实施T00—T05。只在doastra写文件；lerobot整体只读。先实现隔离launcher和路径防护，再导入旧环境或加载模型。不执行旧项目写claims、STATE、pull/push规则。
目标是交付真实可运行的评测设施、测试和6集三步纳米验证，不是提高模型成绩。
不要启动T06/T07正式扫描，不要训练，不要操作实机，不要修改旧数据/模型/历史结果/Alpha看门狗。
按计划的文件与接口合同实现；按真实测试结果修复。发现计划与现有代码冲突时先核实并记录，不猜测API、不伪造通过。
可以自主完成这个范围内的常规实现选择，不要反复要求用户确认代码细节。
不能访问某路径或执行某动作时，完成不受影响部分并交付具体阻塞证据。
每个任务完成记录代码文件、验证命令、exit code和证据路径。
最终生成G1_REVIEW_PACKET.md，给出所有证据的绝对路径、实际运行命令、预算估计、隔离launcher测试、旧资产前后hash、缓存实际位置及纳米入口证据。
在G1停下，把证据包交还用户转交规划者，不自行签发后续阶段票。
```

## 2. 续接派发模板

规划者必须用真实值替换下列方括号字段，存在未替换字段时执行AI拒绝发车。

```text
继续执行空间泛化研究。
计划绝对路径：[计划路径]
本次允许阶段：[T06或明确范围]
前置验收票：[路径与SHA256]
冻结spec：[路径与SHA256]
阶段票：[路径与SHA256]
预算：[最大episodes、墙钟小时、训练更新数；不适用项明确写不适用]
本次代码与产物范围：[绝对目录]
停止位置：[G2或指定任务末尾]
已审查的限制：[逐项列出]
执行计划合同，不修改实验阈值或根据结果追加样本。
完成后提交本文件第3节的结果包。
```

## 3. 每阶段结果包

文件名：`G1_REVIEW_PACKET.md`、`G2_REVIEW_PACKET.md`或`STAGE_RESULT.md`。

```markdown
# 阶段结果

- stage_id / campaign_id / run_id：
- 实施状态：COMPLETE / PARTIAL / BLOCKED
- 执行验收：PASS / FAIL / PASS_WITH_LIMITATIONS
- 科学判断：SUPPORTED / NOT_SUPPORTED / INCONCLUSIVE / NOT_APPLICABLE
- 实际起止时间与耗时：
- 计划版本与spec SHA256：
- 输入gate及SHA256：

## 完成内容
逐项对应任务编号；未完成项明确列出。

## 修改文件
绝对路径、职责、代码hash；Git commit和dirty状态。

## 实际验证
逐条给已执行完整命令、exit code、输出文件。
声明未运行的检查，不得把计划命令列作测试证据。

## 数据与指标
expected/observed/missing/duplicate/excluded/error数量。
每模型每条件成功数/分母/区间；运行重复与训练重复分别报告。
主张必须关联原始CSV/NPZ和条件ID。

## 资源
GPU/环境版本、墙钟、单集最大时间、磁盘增长、重试次数、剩余预算。

## 异常与局限
技术失败、策略失败、未知可行性和统计不确定性分别写。

## 下一步
仅提出建议，不自行派发下一阶段。
给出下一步可直接执行的、变量已赋值的命令。

## 附件索引
manifest、conditions、episodes、traces、gate、报告、图、测试日志的绝对路径和SHA256。
```

空字段在提交时必须填写真实值或明确`不适用：原因`，不得保留模板空白。

## 4. 故障交接包

必须含：失败stage/run/key；触发命令；完整错误日志路径；已排除原因；实际根因或unknown；保留的已通过产物及hash；尚未执行的key；本次是否消耗重试；禁止操作；精确重入命令；需要规划者决定的唯一问题。

禁止只写“环境问题”“显存不够”“需要用户处理”。未知原因写unknown并列出已做的检查，不编造确定归因。

## 5. 交回规划者：用户复制

```text
执行模型已完成空间泛化研究的一个阶段，请按原计划审查并分析。
计划：C:\Users\28389\Desktop\doastra\IMPLEMENTATION_PLAN.md
结果包路径：[执行AI提供的绝对路径]

请先独立核对原始结果、配置指纹和验收票，区分代码完成、实验完整性与科学结论。
不要仅接受执行AI的总结，不要以低成功率判定执行失败。
说明当前证据支持和不支持什么、有哪些替代解释，判断是否满足下一阶段条件。
结合已返回的文献调查评估新颖性与重复工作风险。
若可推进，请生成具体下一阶段票和派发提示词；若不可推进，请给最小修正任务。
只访问doastra及lerobot指定只读资源；所有新文件写doastra。禁止修改lerobot。本次先分析与规划，不自行启动大规模实验。
```

## 6. 规划者阶段票字段

阶段票JSON由规划者根据审查生成，不由执行模型自批：

```json
{
  "schema_version": 1,
  "stage_id": "T06",
  "decision": "APPROVED",
  "protocol_sha256": "REPLACE_WITH_VERIFIED_HASH",
  "prerequisite_gate_path": "REPLACE_WITH_ABSOLUTE_PATH",
  "prerequisite_gate_sha256": "REPLACE_WITH_VERIFIED_HASH",
  "max_episodes": 180,
  "max_wall_hours": 12,
  "allow_training": false,
  "allow_hardware_motion": false,
  "accept_spatial_nano_for_this_campaign": true,
  "allowed_write_roots": [],
  "stop_after": "T06",
  "limitations_accepted": [],
  "issued_by": "planner",
  "issued_at_utc": "REPLACE_WITH_ACTUAL_TIME"
}
```

REPLACE字段和空allowed_write_roots均为无效票，campaign必须拒绝。票是任务范围与预算记录，不是绕过操作系统权限的凭证。

