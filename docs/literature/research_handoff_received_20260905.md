# 决策交接摘要

**原报告检索截止日期：2026-09-05。**
证据标签：**[论文证据]**=原论文直接支持；**[报告推断]**=原报告基于文献形成的研究判断；**[尚待实验]**=必须由本项目验证。

## 1. 总判断

1. **[论文证据] 空间泛化、因子化 OOD、示范空间覆盖、几何/3D/等变表示以及示范迁移都已有系统研究，不能把“机器人在新位置泛化差”本身当作新问题。** DemoGen 已直接定义并测量 *spatial effective range*；Factor World 已逐因子测 object position、camera、纹理、光照等变化；MimicGen、R2RGen 等已用几何迁移/生成数据扩大配置覆盖。[R1][R2][R4][R7]

2. **[论文证据] 与本项目最近的是 DemoGen，而不是经典 Push-T 工作。** DemoGen 已用稠密空间网格研究示范分布与有效范围，因此“成功率热图”“位置覆盖不足”“扩充位置数据后范围变大”都已有直接先例。[R1]

3. **[报告推断] 仍值得验证的窄问题是：在同一机械臂接触任务中，把 object-only、goal-only、object+goal joint translation 分开，建立带统计置信度的连续可靠区域，再比较 ACT 与 RGB Diffusion。** 原报告本次检索未找到完全匹配“机械臂 PushT + 双RGB + 2D绝对EE动作 + ACT/DP同数据”的系统实验；这只能表述为“本次检索未发现”，不能称为领域空白。[R1][R2]

4. **[报告推断] 原计划最需要修改的是 T07—T11：先完成因子化边界和执行机制诊断，再决定是否采新数据；新增数据阶段必须加入 current-support、random、uniform/stratified 三个强基线，boundary-guided 不能只和随机比较。** [R3][R8]

5. **[论文证据] 不应优先投入的“潜在创新”包括：object-/goal-relative 表示本身、SE(2)/SE(3)/SIM(3) equivariance、本体3D点云策略、MimicGen/DemoGen式几何示范迁移。** 这些都已有成熟工作；本项目若使用，应定位为轻量干预、基线或复用，而不是方法首创。[R7][R9]

6. **[尚待实验] 最大不确定性不是“是否存在掉点”，而是掉点究竟主要来自目标信息利用、绝对工作空间依赖、示范覆盖、接触闭环，还是视觉OOD；同时尚无证据表明 ACT A2 的 temporal ensemble / 高频重规划能够扩大空间外推边界。** [R5]

---

## 2. 最关键的8项工作

### R1

* **标题、年份、渠道：** *DemoGen: Synthetic Demonstration Generation for Data-Efficient Visuomotor Policy Learning*, 2025, RSS 2025，正式发表。
* **核心问题与方法：** 直接研究 visuomotor policy 的 *spatial effective range*，并用对象中心轨迹、3D点云编辑和规划生成空间增强示范。
* **关键证据：** MetaWorld Button 用 21×21=441 个位置；Precise-Peg-Insertion 用 full/half/fixed workspace，full 为45×45=2025配置，25–400 demos、3 seeds；有效范围明显随训练示范空间分布变化。
* **证据边界：** 主要改变对象配置；不等于独立目标位置泛化。方法需要 RGB-D/点云、分割、对象几何变换、规划等，不是纯双RGB方案。
* **直接关系：** 是本项目“空间边界”最强最近邻，意味着单纯画热图或证明覆盖不足贡献不够。
* **可复用：** 复用 *effective-range* 稠密评测协议，而不是首先复现其3D生成器。
* **来源：** 论文 https://www.roboticsproceedings.org/rss21/p157.html ；代码 https://github.com/TEA-Lab/DemoGen
* **阅读深度：** 全文/关键章节深读。
* **原报告核实：** 是。

### R2

* **标题、年份、渠道：** *Decomposing the Generalization Gap in Imitation Learning for Visual Robotic Manipulation*, 2024, ICRA 2024，正式发表。
* **核心问题与方法：** Factor World 将泛化差拆为11类环境因子，逐因子控制 OOD。
* **关键证据：** 19个任务；每种因子用100个新值测试，多任务、5 seeds；包括 object position、camera position、arm initialization、纹理、光照、干扰物等。
* **证据边界：** 是因子化OOD，不是连续成功概率边界；原报告未发现其设置独立的 goal-position 轴。
* **直接关系：** 支持 T07 使用 one-factor-at-a-time，而不是把所有空间变化混在一个“泛化”指标里。
* **可复用：** 因子化实验结构。
* **来源：** https://arxiv.org/abs/2307.03659 ；代码 https://github.com/RLAgent/factor-world
* **阅读深度：** 全文/关键章节深读。
* **原报告核实：** 是。

### R3

* **标题、年份、渠道：** *Efficient Data Collection for Robotic Manipulation via Compositional Generalization*, 2024, RSS 2024，正式发表。
* **核心问题与方法：** 在相同采集 effort 下改变环境因子组合分布，以组合泛化减少数据需求。
* **关键证据：** 仿真 N=2 时各策略100 demos，N=5时1000 demos，并使用固定评估预算；真实机器人也比较不同采集分布。
* **证据边界：** 主要研究离散因子组合和未见组合，不是根据连续可靠边界主动选 xy；真实策略还使用 goal image。
* **直接关系：** 是 T11 “同预算采在哪里”的最重要基线依据。
* **可复用：** equal-effort 设计及 random/no-variation 对照思想。
* **来源：** https://iliad.stanford.edu/robot-data-comp/
* **阅读深度：** 全文/相关章节深读。
* **原报告核实：** 是；原报告未找到适合作为主要入口的独立通用代码仓库。

### R4

* **标题、年份、渠道：** *R2RGen: Real-to-Real 3D Data Generation for Spatially Generalized Manipulation*, 2026, RSS 2026，正式发表。
* **核心问题与方法：** 从单条真实示范进行 group-wise 3D augmentation 和 camera-aware 数据生成。
* **关键证据：** 真实机器人、点云策略；论文训练示例为5Hz、6000 epochs、单 RTX4090。
* **证据边界：** 依赖点云、RGB-D/3D处理和细粒度标注，资源条件与当前项目差异很大。
* **直接关系：** 说明“空间数据生成”已很拥挤，不宜作为8GB机器的第一路线。
* **可复用：** 主要作为相关工作和未来3D扩展参照。
* **来源：** https://r2rgen.github.io/
* **阅读深度：** 全文/实现章节深读。
* **原报告核实：** 是；截至截止日项目页标记 **Code coming soon**。

### R5

* **标题、年份、渠道：** *Learning Fine-Grained Bimanual Manipulation with Low-Cost Hardware*, 2023, RSS 2023，正式发表（ACT）。
* **核心问题与方法：** action chunking + temporal ensembling。
* **关键证据：** 原论文在关闭 temporal ensemble 时单独消融 chunk size，并另行消融 ensemble。
* **证据边界：** 不是空间OOD研究，不能推出 temporal ensemble 或更高 replanning frequency 会扩大空间泛化。
* **直接关系：** A2 同时改变执行步数和 ensemble，因此 T06/T07 前应拆分。
* **可复用：** 同权重推理消融，无需新数据或重训。
* **来源：** https://roboticsproceedings.org/rss19/p016.html
* **阅读深度：** 全文/关键消融深读。
* **原报告核实：** 是。

### R6

* **标题、年份、渠道：** *Diffusion Policy: Visuomotor Policy Learning via Action Diffusion*, 2023 RSS；2024 IJRR扩展，正式发表。
* **核心问题与方法：** 条件动作扩散与 receding-horizon action prediction。
* **关键证据：** simulated Push-T 为圆形二维 point-pusher、200 demos、2D action、目标固定、最多300步，指标为 target-area coverage；real Push-T 为 UR5、136 demos、多阶段任务，以终态 IoU 阈值成功。
* **证据边界：** 两种 Push-T 都不能与本项目15mm/5°成功率直接排名。原论文不同设置去噪次数也不同。
* **直接关系：** 必须作为协议区别和DP基线依据。
* **可复用：** receding horizon；低步数 DDIM 可作为工程消融，但效果必须重新实测。
* **来源：** https://diffusion-policy.cs.columbia.edu/
* **阅读深度：** 全文/Push-T及实现章节深读。
* **原报告核实：** 是。

### R7

* **标题、年份、渠道：** *MimicGen: A Data Generation System for Scalable Robot Learning using Human Demonstrations*, 2023, CoRL 2023，正式发表。
* **核心问题与方法：** 将人类示范分成对象中心子任务，并重定向到新场景配置生成大规模数据。
* **关键证据：** 少于约200条人类示范生成超过50K示范；公开版本覆盖大量任务。
* **证据边界：** 通常需要对象状态、仿真语义、控制器 rollout；不是简单RGB增强。
* **直接关系：** 自动空间扩充已不是新颖点。
* **可复用：** 对象相对轨迹变换思想、human-vs-generated 对照。
* **来源：** https://mimicgen.github.io/ ；代码 https://github.com/NVlabs/mimicgen
* **阅读深度：** 原论文、项目页和官方仓库核对；原报告未明确记录为全文逐节深读。
* **原报告核实：** 部分到充分核实。

### R8

* **标题、年份、渠道：** *Equivariant Diffusion Policy*, CoRL 2024；IJRR OnlineFirst 2026扩展，正式发表。
* **核心问题与方法：** 将 SO(2) 等变性编码进 diffusion denoiser，利用几何对称降低数据需求。
* **关键证据：** MimicGen仿真与少量实机示范均有实验。
* **证据边界：** 使用专用等变网络/3D动作处理；不等于“把动作改成 goal-relative 坐标”。
* **直接关系：** 证明显式空间对称先验已有成熟工作；轻量相对坐标只能定位为简化干预。
* **可复用：** 用于定义 joint translation / rotation 等结构化测试。
* **来源：** https://equidiff.github.io/
* **阅读深度：** 原报告列入深读工作；版本结果需分开引用。
* **原报告核实：** 是，但 CoRL 与2026 IJRR摘要中的聚合提升数字不同，不得混写。

---

## 3. 必须保留的区别

* **物体起点 vs 目标位置：** DemoGen/Factor World 对 object position 有直接证据；本项目的 goal-only 是更关键但尚待验证的独立轴。不能用“物体换位置”的文献替代“目标换位置”的证据。[R1][R2]
* **joint translation vs 整个系统平移：** 原报告的 joint translation 仅指 object 与 goal 同时加相同 Δ，使二者相对几何近似不变；**机器人基座、相机、工作台一起平移原报告未覆盖**，两者不得等同。
* **插值 vs 外推 vs 未见组合：** Gao 主要是未见 factor combination；DemoGen 测 unseen spatial configurations，但具体点是训练支持内插值还是超出支持外推，应按实际训练位置几何关系标注，不能都称 extrapolation。[R1][R3]
* **数据数量 vs 空间覆盖：** T11 必须固定新增示范数，并尽量匹配帧数/轨迹长度、训练步数；否则“更多覆盖”与“更多数据”不可分。[R3][R10]
* **纯RGB vs 3D/特权信息：** DemoGen、R2RGen、DP3、EquiBot 等强方法普遍依赖 RGB-D/点云或几何处理；MuJoCo object pose 可用于 oracle 诊断，但若部署不可获得，就不能作为普通输入基线。
* **离线选择 vs 主动专家查询 vs 在线纠错：** boundary-guided 是“选择下一批初始/目标配置”；Diff-DAgger 是 rollout 中按状态请求专家；Demo curation 是从已有数据中筛选。三者实验成本和信息条件不同，不能统称 active imitation learning。[R11]
* **同预算提升：** 同 demo budget 还不等于同总成本。boundary-guided 需要额外边界评估 rollout；原报告建议匹配数据与训练预算，但**如何计入选择/评估成本未完整解决**，应单独报告。

---

## 4. 对现有计划的修改建议

1. **T06—T07｜新增对照。** 同一 ACT 权重、chunk_size=16，至少比较：6步执行/无ensemble；1步执行/无ensemble；1步执行/coeff=0.01。用于分别估计 replanning 与 temporal ensemble。依据[R5]。否则不能解释A2提升来源。**无需新数据/重训/额外传感器，算力低。**

2. **T07｜修改扫描设计。** 明确分成 object-only、goal-only、joint translation，并让 ACT A2 与 Diffusion 使用相同空间点和 reset seeds 做 paired evaluation。依据[R1][R2]。否则目标利用、绝对坐标依赖和接触困难会混在一起。**无需重训，主要增加rollout。**

3. **T07—T08｜新增可靠边界统计。** 定义 \(p(success|x)\)、物理 feasible region、可靠阈值区域；边界格点增加重复并用 Wilson/Jeffreys 类二项区间，搜索地图与最终 holdout 地图分开。[R12][R13] 否则少量3/5、4/5结果容易被误判成边界。**无需新训练。**

4. **T08｜增加因果诊断，条件允许才做。** 独立移动“视觉目标标记”与“评分目标”，观察最终物体跟随哪个目标；若环境不能解耦则记录“不可实施”。否则0/20只能说明该配置失败，不能证明策略忽略目标。**无需新数据；需环境支持。**

5. **T09—T11｜修改为四组同预算采集。** current-support、random、uniform/stratified、boundary-guided；匹配新增N、帧数/轨迹长度、训练步数，并只在独立 holdout 地图比较 Δ可靠面积/N。依据[R3]及level-set方法[R12]。否则“边界引导有效”可能只是空间覆盖或数据量效应。**需要新示范和重训，中等成本。**

6. **T10—T12｜延期3D/等变大改造；优先轻量goal干预。** 只有 T07 显示 goal-only/joint-translation 有结构化异常后，再比较 baseline、显式goal xy、goal-relative action label；DP3/EquiBot/R2RGen类方法放后续。[R4][R8] **需要小规模重训，无额外传感器；3D路线则需新传感器/明显更多工程与算力。**

---

## 5. 最值得尝试的两条路线

### 路线A：因子化连续空间可靠边界

* **研究问题：** ACT A2 与 RGB Diffusion 对 object-only、goal-only、joint translation 是否呈现可重复、不同形态的可靠区域？
* **最近工作：** DemoGen 已做 spatial effective range；Factor World 已做因子分解。[R1][R2]
* **可能新增证据：** 同一机械臂接触任务中的目标/物体解耦、保持相对几何的 joint-translation counterfactual、ACT/DP同协议和统计置信边界。
* **最小实验：** 冻结权重；5×5或7×5粗网格；先少量筛查，再对候选边界增重复；同时完成ACT执行机制拆分。
* **简单基线：** 固定目标原分布、object-only、goal-only、joint translation；A2与Diffusion必须同点配对。
* **否定条件：** 三类曲线近似相同、不同重复/训练seed下地图不稳定且无法形成可重复归因。
* **适配度：** **高。** 主要是仿真评估，无大模型改造。
* **资源判断：** 8GB适配度为原报告工程估计，不是论文实测。
* **定位：** 首选 **benchmark/受控实证研究**，不是新算法论文。

### 路线B：固定示范预算下的边界引导采集

* **研究问题：** 同样新增N条遥操作示范，boundary-guided 是否比 random、uniform 和 current-support 扩大更多独立测试可靠区域？
* **最近工作：** Gao 已研究 equal-effort factor collection；Level Set Estimation 提供阈值边界主动采样方法。[R3][R12]
* **可能新增证据：** 将连续策略可靠边界直接用于下一批机器人示范配置选择，并用 Δ可靠面积/N 衡量。
* **最小实验：** 先只训练ACT；例如N=12或24/组，2–3训练seed；确认最优采集策略后再训练Diffusion。
* **简单基线：** current-support、random、uniform/stratified 缺一不可。
* **否定条件：** boundary-guided 在独立地图上不优于 uniform/random，或匹配轨迹长度/难度后优势消失。
* **适配度：** **中高。** 无需更大模型，但需要新增示范和多次重训。
* **资源判断：** 计算/工程成本为原报告估计。
* **定位：** **数据效率方法 + 实证**；若不胜强基线，应收缩为负结果/benchmark发现。

---

## 6. 基准与代码复用

### DemoGen spatial effective-range protocol

* **官方入口：** https://arxiv.org/html/2502.16932
* **可复用模块：** 稠密位置网格、有效范围与示范分布分析思路。
* **差异：** DemoGen主要改变对象配置并使用3D/RGB-D；本项目要增加独立目标轴和机械臂PushT成功阈值。
* **接入成本：** 只复用评测思想时低；复用生成方法则高。
* **ACT/DP：** 评测协议可直接用于两者。
* **待核实：** 最终网格尺度应由本项目物理可行域确定，不能机械照搬其厘米范围。

### Factor World

* **官方入口：** https://github.com/RLAgent/factor-world
* **可复用模块：** one-factor-at-a-time OOD 设计。
* **差异：** MetaWorld/旧 mujoco_py 栈，不是SO-100 PushT。
* **接入成本：** 中高，不建议直接迁移代码。
* **ACT/DP：** 协议思想可用；代码不可直接作为LeRobot评估器。
* **待核实：** Windows/当前MuJoCo依赖兼容性。

### LIBERO

* **官方入口：** https://github.com/Lifelong-Robot-Learning/LIBERO
* **可复用模块：** LIBERO-Spatial / Goal 等 controlled shifts，可作为T12第二任务候选。
* **差异：** 多任务、robosuite体系，不提供本项目这种连续xy可靠地图。
* **接入成本：** 中等。
* **ACT/DP：** 可适配训练，但不是即插即用。
* **待核实：** 当前LeRobot版本、Windows及8GB训练成本。

---

## 7. 未解决问题与证据风险

* **阅读限制：** Zacharias et al. 2007 capability map 的开放全文访问受限；原报告仅使用可核实题名/会议/摘要级概念，未引用其未读数值。[R14]
* **摘要级数值风险：** 3D Diffusion Policy 部分聚合结果来自摘要；不能用其成功率与本项目比较。Equivariant Diffusion Policy 的 CoRL 2024 与 IJRR 2026 扩展版报告不同聚合提升，应按版本引用，不能合并。[R8]
* **代码状态：** R2RGen 截至2026-09-05项目页为 “Code coming soon”；之后是否发布，**待核实**。[R4]
* **原报告未覆盖：** 整个机器人/相机/场景整体坐标系共同平移；目标视觉标记与评分目标是否能在当前MuJoCo实现中独立控制；208 demos是否保存逐帧object/goal真值；正式可承担多少训练seed。
* **新颖性只能弱表述：** 原报告“本次检索未发现”完全匹配的 ACT+Diffusion机械臂PushT因子化连续边界研究，也未发现以“固定N条真人示范最大化Δ可靠区域”为主要目标的成熟机器人IL论文；均不得改写为“无人研究”。
* **需要修正的计数表述：** 主DOCX文献证据表标为24项，而其资源/参考材料还单独包含 ManiSkill3；文献计数口径并非完全一致，不影响核心判断，但后续写论文时应重新统一 bibliography。
* **重要成本风险：** boundary-guided 比 random/uniform 多使用边界测量和选点计算。即使示范N和训练步数相同，也应另外报告 acquisition-selection/evaluation overhead，避免把“同示范预算”写成“同总成本”。

---

## 8. 参考索引

* **[R1]** *DemoGen: Synthetic Demonstration Generation for Data-Efficient Visuomotor Policy Learning* — https://www.roboticsproceedings.org/rss21/p157.html
* **[R2]** *Decomposing the Generalization Gap in Imitation Learning for Visual Robotic Manipulation* — https://arxiv.org/abs/2307.03659
* **[R3]** *Efficient Data Collection for Robotic Manipulation via Compositional Generalization* — https://iliad.stanford.edu/robot-data-comp/
* **[R4]** *R2RGen: Real-to-Real 3D Data Generation for Spatially Generalized Manipulation* — https://r2rgen.github.io/
* **[R5]** *Learning Fine-Grained Bimanual Manipulation with Low-Cost Hardware* — https://roboticsproceedings.org/rss19/p016.html
* **[R6]** *Diffusion Policy: Visuomotor Policy Learning via Action Diffusion* — https://diffusion-policy.cs.columbia.edu/
* **[R7]** *MimicGen: A Data Generation System for Scalable Robot Learning using Human Demonstrations* — https://mimicgen.github.io/
* **[R8]** *Equivariant Diffusion Policy* — https://equidiff.github.io/
* **[R9]** *3D Diffusion Policy: Generalizable Visuomotor Policy Learning via Simple 3D Representations* — https://www.roboticsproceedings.org/rss20/p067.html
* **[R10]** *What Matters in Learning from Offline Human Demonstrations for Robot Manipulation* — https://proceedings.mlr.press/v164/mandlekar22a.html
* **[R11]** *Diff-DAgger: Uncertainty Estimation with Diffusion Policy for Robotic Manipulation* — https://diffdagger.github.io/
* **[R12]** *Active Learning for Level Set Estimation* — https://mlanthology.org/ijcai/2013/gotovos2013ijcai-active/
* **[R13]** *Interval Estimation for a Binomial Proportion* — https://projecteuclid.org/journals/statistical-science/volume-16/issue-2/Interval-Estimation-for-a-Binomial-Proportion/10.1214/ss/1009213286.full
* **[R14]** *Capturing Robot Workspace Structure: Representing Robot Capabilities* — https://elib.dlr.de/51226/
