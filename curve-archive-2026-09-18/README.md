# doastra —— 训练曲线归档（curve-archive-2026-09-18）

**这批文件是什么**：删除中间 checkpoint 之前，从各 run 的训练日志里抽出来的完整指标与曲线。
删除之后，这里是那些曲线的唯一留存，所以每个子目录都自带 README.txt 数据卡。

## 目录结构
- `index.tsv` / `INDEX.md`：全部单元一览（大小、步数、保留哪些步、有没有图）
- 每个子目录 = 一个 `checkpoints*` 单元，名字就是它在 Desktop 下的路径（`/` 换成 `_`）
  - `README.txt` 数据卡（先读它）
  - `metrics.csv` 原始逐行指标（列名=日志字段名）
  - `curves.png` 曲线图（图内已印来源路径、run_id、x 轴、字段含义）
  - `provenance.json` 该 run 自己的 manifest/terminal/heartbeat 原文拷贝 + 大小与删除清单

## 阅读规则
1. 子目录名里的 `checkpoints_2026-08-27_23-14` 这类时间戳是**同一次实验的不同 checkpoint 目录**，
   不是同一个；同一个父目录下多个单元是各自独立的 run，别合并解读。
2. 图上的 x 轴可能是 `step` 也可能是 `updates`（两个项目的日志字段不同），数据卡里写明了。
3. 没有 `curves.png` 的单元 = 该 run 在盘上找不到可解析日志（status=NO_METRICS），
   这些单元的中间步**没有被删除**，需要时仍可回到原目录查。
4. 损失下降不等于能力强。能力/成功率指标在 eval 侧，不在本归档里。
5. 部分 run 的 `terminal.json`/`heartbeat.json` 里 `checkpoint` 字段指向已删除的中间步（见各
   单元 README.txt 的“悬空指针”条目）。这些是 run 自己的权威记录，归档脚本刻意没有改写它们。

单元总数：1   重绘成功：0   无可绘数据：1   含悬空指针：0
生成：curve_archive.py + label_archive.py (Qoder agent), 2026-09-18

