# 阶段文件分工

路径均相对doastra，模块裸名均在src/spatial。表中为执行AI要开发的文件，本轮规划者不编写研究程序。

## 执行顺序

T00先建立launcher、isolation、resources与隔离测试，再只读取证。主计划T05的launcher条目是复核，不允许把隔离拖到T05才做。
每任务只负责当前范围；完成实现、实际测试与证据包后继续已派发的下一任务。在G1/G2/G3停下交规划者。

|任务|代码/配置|产物与验收|
|---|---|---|
|T00|scripts/launch.ps1；__init__.py、isolation.py、inventory.py；configs/resources.json；tests/spatial/conftest.py、test_isolation.py、test_inventory.py|资源清单/hash、结果重算、输出越界拒绝、隔离预检|
|T01|contracts.py、conditions.py；configs/protocol_v1.json、model_variants.json；test_contracts.py、test_conditions.py|26条件、冻结schema/seed/spec hash|
|T02|env_adapter.py、metrics.py；test_env_adapter.py、test_metrics.py|home一致性、平移/复位、2×2判据、完整角差|
|T03|policy_adapter.py、evaluate.py；test_policy_adapter.py、test_evaluate.py|A0/A2切换、reset、CSV/NPZ、异常记录|
|T04|verify.py、analyze.py；test_verify.py、test_analysis.py|完整性验收、图、合成缺行/hash错必拒绝、零成功可PASS|
|T05|nano.py、campaign.py；test_campaign.py|6集3步nano、重入测试、隔离复核、G1_REVIEW_PACKET|
|T06|已有模块与基线spec/阶段票|180集新seed基线、重复波动、BASELINE_REPORT|
|T07|已有模块与扫描spec|1040集、配对轨迹、逐条件成功率/区间|
|T08|diagnostics.py、confirmation_design.py及对应tests|替代解释、独立确认条件、文献映射、G2_REVIEW_PACKET|
|T09|data_manifest.py、splits.py、demo_quality.py及对应tests；configs/data_protocol.json|doastra新数据卡、来源、质量与split，采集资源必须明确|
|T10|train.py、train_state.py、training_nano.py及对应tests；configs/training/|新训练配置、150步/恢复预演、新checkpoint、独立测试|
|T11|acquisition.py、data_efficiency.py及对应tests；configs/acquisition/|随机/均匀/边界引导同预算曲线，不用最终测试标签选择|
|T12|transfer_eval.py及G3指定任务adapter和tests|第二任务或实机评估、复现包、主张—证据表|

T08—T12接口在对应决策门结合真实结果冻结，不提前创建空壳；训练配方、采集量与方法选择由规划者明确，不交给执行AI临场猜。

## 统一收工

- 实际命令/exit code、代码hash、输入hash、完整性与隔离检查入该run报告。
- 协作交接写doastra/coordination/handoffs；释放自己claim，不写旧STATE。
- 技术修正复测受影响任务与nano；策略低分不能触发挑结果重跑。
- 上游gate/spec必须明确路径和hash；不可扫描目录拿最新结果。
- 规划者读取原始证据后判断下一阶段，不只接受总结。

## 完成层次

T00—T05通过：基础工程完成。
T06—T08通过并解释局限：第一轮能力画像完成。
T09—T11完成同预算对照：改进证据完成。
T12或用户明确缩小范围后的终验收：研究交付完成。
计划写完、代码写完均不代表已验证泛化改进。
