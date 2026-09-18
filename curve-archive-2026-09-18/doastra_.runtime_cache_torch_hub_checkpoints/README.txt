# 数据卡 / DATA CARD —— 先读这个再看图

- 这张图描述的对象（唯一路径）：doastra/.runtime/cache/torch/hub/checkpoints
- 项目/仓库：doastra
- 指标来源文件：未找到日志
- 行数：0
- x 轴字段：无（该单元没有可用的步号/更新数字段）；含义见下方字段字典，未列出的字段一律按日志原名保留、含义未确认

## 保留与删除（删除已执行，本目录是唯一留存）
- 该 checkpoints 单元总大小：0.0 GB
- 保留：首步 + 末步 + final_model（若存在）；实际保留 []
- 删除的中间步：0 个，共 0.0 GB（其中权重 0.0 GB、训练态/优化器态 0.0 GB）
- 全部步号：[]

## 身份字段（原样摘自 run 自己的 manifest/terminal，未做推断）

## 字段字典（只写这台机器上已被代码/日志证实的含义）
- step: 训练步号（日志记录时的 step 字段），x 轴候选
- updates: 已完成的参数更新次数；doastraforgpt 用它当 x 轴
- loss: 训练损失（minibatch，未做验证集校正）
- grad_norm: 梯度范数（裁剪前）
- lr: 当前学习率
- skips: 被跳过的更新累计数（坏梯度等）
- bad_grads: 坏梯度累计数
- vram_mb: 显存占用 MB
- total_updates: 该阶段计划的总更新数（预算）
- elapsed: 累计耗时 秒
- gpu_allocated_gib: torch 已分配显存 GiB
- ts: 日志行时间戳（本地时区）
- attempt: 同一次训练的 attempt id（对应 logs/<id>.jsonl）
- batch_hash: 该 batch 的内容哈希，用于复现输入

## 警示
- 不要把这些曲线当作能力结论：loss/grad_norm 只反映训练管道，成功率等能力指标在 eval 侧，不在本图。
- 若某字段不在字段字典里，含义未确认，不要猜；回到“指标来源文件”里查原始日志。
- 生成方式：curve_archive.py + label_archive.py (Qoder agent), 2026-09-18；生成时间见文件时间戳。

curves.png 重绘：失败或无可绘数值（保留原图/无图）
