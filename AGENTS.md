# Doastra执行协议

先读README、ISOLATION_AND_LAYOUT、IMPLEMENTATION_PLAN、STAGE_FILE_MAP及当前阶段派发。

1. 唯一新文件和修改范围是C:\Users\28389\Desktop\doastra。
2. C:\Users\28389\Desktop\lerobot整体只读，含源码、模型、数据、Python环境、Git、.agents、缓存、日志与状态。
3. 不在旧项目pull/push/commit、pip install、写claims或STATE，不运行旧脚本main，不从旧目录启动写文件任务。
4. 所有输出resolve后验证在doastra，拒绝../、外部绝对路径和junction逃逸；不创建指向旧树的可写目录链接。
5. T00先实现隔离launcher，再导入torch/mujoco或旧源码。禁写旧pyc，缓存与临时文件全部在doastra。
6. 模型使用明确绝对路径并核对hash，不自动找最新，不更换权重以改善成绩。
7. 本项目协作记录在coordination，实验状态在runs。不修改旧Alpha看门狗或旧pipeline_state。
8. GPU/渲染串行；新项目锁不能约束其他方向，发射前检查资源，不kill其他进程。
9. 首次仅T00—T05，在G1交回；后续按阶段票实施，不自动训练或操作实机。
10. 历史产物write-once；负结果保留，策略失败不触发技术重试。
11. 缺依赖不修改旧环境；需要独立环境时在doastra/.venv创建并记录差异，下载和新资源按派发范围处理。
12. 遇权限不足报告具体动作和路径，不转存其他目录。不得自动发布远端。

收工交付：真实命令/exit code、代码和输入hash、原始数据、验收票、隔离审计、未完成项和精确重入命令。代码完成、实验完整性、科学结论分别报告。
