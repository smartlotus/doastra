# 有限示范下 ACT / Diffusion 空间泛化研究实施计划

> 面向执行 AI：按本计划逐任务实施；不得跨越决策门。采用任务级实现、验证和证据交接；不要求执行宿主安装任何特定 skill，也不要求多 Agent 并行。本计划的具体规范优先于通用工作流建议。

**版本：** 2.0（doastra隔离版），2026-09-05。**状态：** 规划完成，所有实现和新实验尚未开始。

**目标：** 测量两种策略的空间可靠范围，区分数据、表示和执行因素，在有限示范预算下扩大可靠范围，最终以跨模型和实机/第二任务验证形成完整研究。

**架构：** 新建独立 `spatial` Python 包，复用现有策略加载和 MuJoCo 环境，新增受控条件、明确指纹、轨迹记录和离线分析。旧 Alpha 看门狗、旧模型、旧实验均只读；新研究用独立 campaign 清单和验收票推进。

**技术栈：** Windows PowerShell、项目内 Python、MuJoCo、NumPy、PyTorch、LeRobot；优先已有 pytest、matplotlib。标准 CSV/JSON/NPZ 保存，不新增数据库、Web 面板或调度服务。

## 0. 项目边界：本节取代旧计划的写入规则

- NEW_ROOT = C:\Users\28389\Desktop\doastra，是唯一新增和修改文件的目录。
- SOURCE_ROOT = C:\Users\28389\Desktop\lerobot\so101-workspace，只读资源根。
- 第1节证据表里的相对路径相对SOURCE_ROOT；其他代码、测试、配置、产物路径全部相对NEW_ROOT。
- 先读doastra的AGENTS.md、ISOLATION_AND_LAYOUT.md、STAGE_FILE_MAP.md，再执行本计划。任何旧输出默认值均不适用。
- 旧lerobot整体只读，包括模型、数据、环境、源码、cache、Git、.agents和状态。不得在旧目录写claims、STATE、pull/push、pip install、训练输出或字节码。
- doastra是独立项目，不是旧仓库worktree，不创建指向旧树的可写链接，不移动或删除旧规划文件。
- 所有新代码在src/spatial，测试在tests/spatial，结果在runs，缓存/临时文件在.runtime，派生数据在data/derived，新checkpoint在各新run内部。
- 旧模型直接按明确绝对路径加载；旧Python可以只读复用，但必须先经隔离launcher禁写pyc、重定向缓存并验证实际副作用。
- 本轮只有规划文档。执行者首次实施T00—T05；G1审查后正式扫描；训练按G2具体化；本计划不授权实机运动。
- MUST表示必须，MUST NOT表示禁止。资源缺失提交阻塞包，不搜索最新模型替代，不向其他文件夹暂存。
- GPU和渲染严格串行；新项目锁只能约束新项目，发射前检查全机资源，冲突时不启动，不kill其他任务。
- 不直接运行旧脚本main，尤其act_horizon_pilot会覆盖旧结果；旧纳米脚本不能代表新项目入口，新项目独立实现nano。
- 旧项目协作协议仅可只读用于了解资源状态；其写回要求不适用于doastra。使用doastra/coordination自己的协作记录。
## 1. 已知事实与禁止写入结论

数据 208 集/25,923 帧/10 Hz；双 RGB + 五关节状态；二维末端绝对坐标动作。方块起点 x∈[.20,.30]、y∈[-.05,.05] m，目标默认(.25,0)。初始四元数代码使用 cos(rad)、sin(rad)，物理 yaw = 2×rad，勿错把采样参数当真实角度。

固定目标：Diffusion 82/99，ACT 原配置78/99，A0 77/99，A1 45/99，A2 87/99。A2 与 Diffusion 配对 p≈.424；共同成功72，A2独有15，Diffusion独有10，共同失败2。A2 点估计更高不等于显著优越，也不等于两模型等效。

A2 是相同权重的推理配置：chunk16、每步预测、时间集成系数.01。原配置执行6步。移位(.1983,0)探针五模型0/20，其中 ACT 不是 A2。当前 Diffusion 为作者检查点、100步 DDPM；后续同数据重训与作者检查点必须分栏。

MUST NOT 将整集墙钟用时当实机速度；MUST NOT 将少数示范出现过的目标位置称为完整联合分布内测试；MUST NOT 预先宣布“模型只记坐标”“所有模型均有同一边界”“本方向无人研究”。

证据入口：

|内容|只读来源|
|---|---|
|环境/动作/成功判定|`work/pushT-so100/src/env_gym_ee.py`、`src/helper.py`|
|加载/预处理/逐集reset|`work/pushT-so100/src/eval_policies.py`|
|A2模式切换|`work/outputs/alpha/_probe/act_horizon_pilot.py`（仅阅读，运行会覆写历史）|
|配对分析|`work/outputs/alpha/_probe/act_pilot_a0a1a2/analysis.json`及三份CSV|
|主表|`work/outputs/alpha/offline_analysis/20260831_master_episode_table/`|
|ACT权重|`work/outputs/01-new-stage/training/act/checkpoints_2026-08-27_23-14/final_model`|
|Diffusion权重|`work/models/so100-pusht-diffusion`|
|场景XML|`reference/pushT-so100/chernyadev mujoco_menagerie add-so-arm100 trs_so_arm100/human_env.xml`|
|示范元数据|`work/data/so100-pusht/meta/info.json`|
|目标定位重建结果|`work/data/so100-pusht-reward-labels-v2/label_report.json`（估计值，不冒充真值）|

历史 helper 的成功布尔用原始角误差，返回 dyaw 却折叠为 min(180-error,error)。新记录用完整0—180°误差，保留旧列用于对照；不改旧代码。历史 `analysis.complete=false` 的计算把剔除初始达标后的99与原始100比较，不能据此误判CSV未跑完。T00须核实。

## 2. 阶段图与交付标准

`T00取证 → T01合同 → T02环境 → T03评估 → T04分析与验收 → T05纳米链 → G1规划者审查 → T06基线 → T07空间扫描 → T08结果解释 → G2研究选择 → T09示范设计 → T10同预算训练 → T11数据效率 → G3跨任务选择 → T12实机/第二任务与论文证据`

- 代码阶段通过 = 独立测试与合同满足；不要求策略成功。
- 运行阶段通过 = 预注册任务全部有合法结果，或明确列出失败/排除；不能将缺失悄悄当失败、也不能删除困难样本。
- 科学判断单独记录 `SUPPORTED / NOT_SUPPORTED / INCONCLUSIVE`。零成功可以是完整有效的实验结果。
- T08 是首个完整研究交付里程碑；不因训练尚未派发而称整个长期研究完成。

## 3. 文件与接口合同

所有模块在NEW_ROOT/src/spatial，裸文件名也相对此目录。各阶段文件职责见STAGE_FILE_MAP.md。新包文件各负一个职责：

|文件|职责|
|---|---|
|`spatial/__init__.py`|包标识，无导入副作用|
|`contracts.py`|配置、条件、身份字段与校验|
|`inventory.py`|历史取证、路径存在性、哈希与版本|
|`conditions.py`|确定性生成配对条件表|
|`env_adapter.py`|重置后施加条件、真值观测；不把真值送入策略|
|`policy_adapter.py`|显式检查点加载、A0/A2配置、reset|
|`evaluate.py`|串行episode执行和记录|
|`metrics.py`|角差、Wilson区间、配对统计|
|`verify.py`|完整性/指纹/行键/有限性验收|
|`analyze.py`|汇总CSV、图、研究报告|
|`nano.py`|专用纳米端到端链|
|`campaign.py`|读取清单、串行调度和阶段票校验|

测试目录新增`tests/spatial/conftest.py`：将NEW_ROOT/src加入sys.path，确保从NEW_ROOT运行pytest也能导入spatial；不修改全局PYTHONPATH或旧测试配置。fixture `v1_spec()`使用4.1完整条件常量与临时合法配置，不能读取不存在的生产spec。

接口必须按以下签名实现，允许补充私有辅助函数，不得静默改名：

```python
def build_conditions(spec: dict) -> list[dict]: ...
def validate_spec(spec: dict) -> None: ...  # 无效则 ValueError，消息含字段名
def load_policy_variant(model_spec: dict, dataset_path: str, device: str) -> tuple: ...
# 返回(policy, preprocessor, postprocessor, policy_type)
def apply_condition(env, condition: dict, env_seed: int) -> tuple[dict, dict]: ...
# 返回最终渲染obs与initial_truth；内部只调用一次env.reset
def run_episode(env, policy_bundle: tuple, condition: dict, seeds: dict,
                max_steps: int, trace_path: str) -> dict: ...
def verify_run(run_dir: str) -> dict: ...
def analyze_run(run_dir: str, output_dir: str) -> dict: ...
```

代码中的省略号仅为接口声明；交付实现不得含空函数或伪结果。

### 3.1 目录、指纹与重入

每次运行建 `runs/<campaign_id>/<run_id>/`；ID使用UTC时间戳加8位随机后缀。run内容：

```text
manifest.json          # 创建后冻结，记录输入来源与SHA256
conditions.json        # 创建后冻结，明确每个测试条件
episodes.csv           # 由成功封存的单集记录确定性汇总
episodes/<key>.json    # 单集临时写，校验后原子rename；不得覆写
traces/<key>.npz       # 含t=0；未封存文件用.tmp后缀
heartbeat.json         # 运行中可原子更新
terminal.json          # 本次尝试终态，只写一次
gate_report.json       # 验收票；冻结
report.md              # 离线分析来源与局限
```

发生中断：新建 attempt run，manifest 的 `resume_from_run` 指向原run；显式引用已验收单集及其hash，只执行缺失key。新汇总同时保留source_run。禁止把两个attempt同一key计数两次。禁止续写已封存terminal或manifest。

Windows磁盘文件名必须用SHA256(逻辑key UTF-8)完整十六进制值，不直接使用含竖线的逻辑key；JSON保留原始key并校验映射。

episode key = `protocol_version|model_variant|condition_id|env_seed|inference_repeat|train_seed_id`；作者检查点的train_seed_id写`author_unknown`，不得填猜测值。

manifest必须记录：schema_version、run_id、campaign_id、stage_id、UTC时间、绝对输入路径、checkpoint权重及config的SHA256、运行时策略配置、XML哈希、数据meta哈希、代码文件哈希、Git commit/dirty状态、Python/依赖/GPU版本、seed清单、预期key数量、max_steps、预算、前置gate路径和SHA256、协议哈希。

验收票：`verdict=PASS|FAIL|PASS_WITH_LIMITATIONS`，expected/observed/missing/duplicate counts、非有限值、指纹检查、测试证据、limitations、可推进阶段列表。PASS_WITH_LIMITATIONS不能自动越过研究决策门。

### 3.2 逐集与轨迹字段

episodes：key各字段；success；initial_success；valid_for_primary；steps；task_sim_time_s；episode_wall_s；policy_call_count；policy_compute_ms_total；policy_latency_ms_p50/p95；timeout；error_type；final_dx_m/dy_m/dxy_m；final_yaw_error_deg；coverage；source_run；trace_sha256。

NPZ数组：t、block_xy、block_yaw、target_xy、target_yaw、ee_xy、action_xy、joint_state、dxy、yaw_error_deg、coverage。状态数组长度=steps+1；action长度=steps。t0无动作。记录角度单位rad，派生误差单位deg。真值只进入日志/指标，不进入当前纯视觉策略输入。

策略计时用CUDA同步包围select_action及设备相关预后处理；图像渲染、env.step另计。明确队列取动作和真正网络前向区别；无法可靠计数网络前向时标unknown，不能用select_action次数冒充。计时warmup独立完成，结束后重新reset策略与环境。所有模型同一计时口径。

## 4. 科学协议 V1

### 4.1 条件

初期只测目标平移与共同平移，朝向/相机固定。单位m。

- `home`：delta=(0,0)。
- `target_shift`：仅目标加delta，物体保持原seed生成位置。
- `joint_shift`：目标与物体位置同时加delta；机械臂初始姿态保持不变。因此并非全系统平移等变测试，报告必须写明。
- delta：(+.01,0)、(-.01,0)、(+.02,0)、(-.02,0)、(+.04,0)、(-.04,0)、(0,+.01)、(0,-.01)、(0,+.02)、(0,-.02)、(0,+.04)、(0,-.04)。
- 另加历史锚点`target_shift` delta=(-.0517,0)。总26个条件：1+12+12+1。
- 相同env_seed必须产生同一基础物体初态；条件生成不额外消耗环境RNG。使用reset后保存的同一基准状态施加delta，不重新抽样。
- 阈值15mm大于10mm扰动，10mm下成功不能单独证明目标跟随。必须分析有符号终点位置随目标变化的响应；不可只读success。
- 150mm的环境输入限制是编程保护，不是可达性证明。出现出桌、碰撞、目标不可见均记录，不删除；逐条件给任务可行性`confirmed/unknown/invalid_setup`。无专家成功轨迹或独立可达证据时，不把零成功归因于模型泛化失败。

### 4.2 样本与预算

这些数值是V1的探索预算，不是统计功效保证。G1可在观察新结果前修订，必须升协议版本。

|阶段|环境seed|推理重复|模型|最大episode数量|
|---|---|---|---|---:|
|nano|31000—31001|1|A0、A2、Diffusion|6，每集3步，home|
|T06基线|31000—31019|3|A0、A2、Diffusion|180，每集1000步|
|T07探索|32000—32019|1|A2、Diffusion|1040，每集1000步，26条件|
|后续确认|33000—33099|由G2冻结|由G2冻结|不开跑，见T08选择规则|

推理随机种子=1000000+1000×repeat+env_seed，各模型同编号；设置Python/NumPy/Torch/CUDA seed，记录确定性开关。相同seed不能保证GPU或接触动力学逐位复现，应测量重复波动。

T06最多12 GPU/评估墙钟小时，T07最多24小时；使用T05/T06估计，不承诺时长。预测超过限额时提交分批方案，不减max_steps、不减少Diffusion去噪步数、不只跑较快模型。运行到预算边界在单集结束后停，记PARTIAL与剩余key；不得宣布完成。预算包括重试。

发射下一集前，剩余预算必须大于已观测最慢单集用时的1.5倍；尚无估计时先完成短预演并使用1000步外推上界。已开始单集不因预算中途截短，实际超额如实记录，停止后续发射。资源上限不是将1000步临时改小的理由。

训练seed与推理seed不同。重复推理的60行不等于60个独立初态；统计以env_seed为聚类单位。先完成20个初态的探索再决定确认样本量，不以p值显著为追加样本停止条件。

### 4.3 指标与统计

- 主指标：初态未达标episode中，在1000步内首次达到15mm且真实yaw误差≤5°的比例；与历史判据对齐。初始达标的行保留但不入主分母。
- 同时报告全部初态结果与initial_success数量，尤其目标变化时排除集合不同。
- 跨条件配对另外使用两条件共同有效的seed交集；报告交集分母，不能将不同集合当配对。
- 次指标：连续覆盖率、最终有符号dx/dy、完整yaw误差、轨迹是否趋近旧目标、任务仿真时间、墙钟与推理延迟。coverage不是IoU。
- 20个初态给Wilson95%区间。零成功不写成真实概率严格为零。重复推理先按初态聚合，再使用seed聚类bootstrap，固定bootstrap seed=73001，2000次。
- 对单次配对二元结果使用exact McNemar；多个条件的探索p值不作为确证，确认阶段预先定义主比较和多重比较处理。
- V1可靠标准tau=.80。下置信界≥tau记`evidence_reliable`；上界<tau记`evidence_below_threshold`；其余`uncertain`。这是点位区间，不是整张图的同时置信保证。
- 初期输出离散点图和逐轴曲线，不将26点插值着色图当已证实连续区域，也不报告未经网格覆盖的可靠面积。
- 后续规则网格才能报告可靠点比例/面积近似，必须固定单元面积、可行域分母、未知点处理和不确定性。边界扫描区与独立确认区分开。

## 5. 可直接实施任务

### T00：历史取证与冻结输入

输入：第1节的只读路径。输出：`inventory.py`与新campaign下`inventory.json`、`EVIDENCE_AUDIT.md`。

- [ ] 列出路径和原始文件SHA256，读取实际checkpoint config，核对A2与原ACT共用权重。
- [ ] 使用标准库csv重新计算A2/Diffusion 2×2表，核对72/15/10/2与各99分母；差异必须说明来源，不修改原数据。
- [ ] 核对原始100行与99有效行，标出历史complete字段计算问题。
- [ ] 读取数据target定位的逐集字段，输出估计位置分布和缺失数；区分208总集、204可定位集，禁止用60集survey替代全量结论。
- [ ] 查看doastra Git状态、doastra协作记录、运行进程与可用磁盘，不启动GPU。写明已运行与仅计划的内容。

验收：输入不存在则FAIL并指明路径；禁止自动查找“最新”替代模型。测试`test_inventory.py`用小CSV覆盖初始达标剔除、重复seed拒绝、两表不相交种子。

### T01：配置合同与条件生成

输出：`contracts.py`、`conditions.py`、`tests/spatial/test_contracts.py`、`test_conditions.py`。

- [ ] 配置schema至少包含protocol_version、stage_id、model_specs、condition_specs、seeds、max_steps、budget_hours、checkpoint指纹和output_root。
- [ ] 校验单位为m、角度为rad、坐标有限、模型只允许act_a0/act_a2/diffusion、ID唯一、seed列表无重复。
- [ ] 按4.1生成固定26条件，不允许浮点格式造成不同ID碰撞。condition_id示例`target_x_m020`、`joint_y_p040`、`target_x_m0517`。
- [ ] 生成前后不改变Python/NumPy全局RNG；相同spec序列化后得到完全相同条件表与hash。

必须实现以下测试含义：

```python
def test_condition_count_and_home():
    rows = build_conditions(v1_spec())  # fixture必须写出4.1的完整常量
    assert len(rows) == 26
    assert len({r['condition_id'] for r in rows}) == 26
    assert sum(r['kind'] == 'home' for r in rows) == 1
```

另测NaN坐标、重复ID、非法模型、不存在检查点均明确失败。先确认错误输入测试失败，再补实现；不写只验证常量复制的空壳测试。

### T02：受控环境与真实角度记录

输出：`env_adapter.py`、`metrics.py`、`tests/spatial/test_env_adapter.py`、`test_metrics.py`。

- [ ] 通过隔离launcher后只读导入现有PushT，不运行旧入口main；使用reset后qpos平移与T_sign body_pos平移；调用mj_forward后重新get_observation，禁止返回施加条件前的旧图。
- [ ] 环境每次reset恢复home，防止上次条件累积。记录物体/目标真实位置、朝向、末端位置和关节状态。
- [ ] 从实际模型名字识别末端site/body并把选用名称记录到manifest。不得将mocap命令位置冒充真实末端位置；无法确定则阻塞这一字段与T05，不猜测。
- [ ] 用atan2(sin(delta),cos(delta))求最短角差，记录绝对值0—180°，180°不得折叠成0°。保留旧success计算并交叉核验新布尔值一致。
- [ ] 测home与原环境相同seed的block qpos/target pose/相机图；测试target_only不改物体，joint_shift保留物体-目标相对位移，A→B→A不累积。
- [ ] 进行2×2判据测试：环境目标home/probe × 方块home/probe；同位成功，跨位失败。测试yaw=0/5/6/179/180°。

验收：数值位置容差1e-9m；图像同运行进程要求逐像素一致，若驱动无法满足必须解释并由G1判定，不放宽后隐瞒。此测试允许短时渲染，先确认重资源空闲。

### T03：策略适配、串行评估和不可混淆的记录

输出：`policy_adapter.py`、`evaluate.py`、`tests/spatial/test_policy_adapter.py`、`test_evaluate.py`。

- [ ] 在doastra按旧load_policy的必要流程调用LeRobot库API，保持build_inference_frame、fix_obs_batch语义；不要直接导入含全局TDMPC猴补丁的旧eval_policies；禁止另写不同归一化。A2参考旧apply_mode实现，创建ACTTemporalEnsembler并清理互斥队列；每集policy.reset。
- [ ] 运行前核对权重/config/XML SHA256；不符直接失败。不得执行latest_checkpoint。
- [ ] 实现3.2轨迹与逐集记录；先写临时文件，验证长度、有限值、key后封存。policy输出NaN/维度错时记error，不送环境继续运行。
- [ ] t0按最终条件判初始达标；run结束分别记录terminated、timeout、异常；异常不算正常1000步失败。
- [ ] 用假policy/假env测试跨集reset、超时、初态达标、异常记录、已有key拒绝覆盖；用真实A0/A2/Diffusion各一次三步冒烟核对shape。

验收：所有伪数据测试通过；真实冒烟6集由T05统一运行，不在本任务启动正式评估。

### T04：离线验收与报告

输出：`verify.py`、`analyze.py`、`tests/spatial/test_verify.py`、`test_analysis.py`。

- [ ] 校验expected key集合与观测集合严格一致；缺失、重复、模型hash不符必须FAIL。不能仅比较总行数。
- [ ] 从单集记录重建episodes.csv，检查NPZ长度/单位/终点与CSV一致。
- [ ] 输出每条件success/分母/CI、excluded/error数；重复推理按seed聚类；配对只用共同有效seed。
- [ ] 作逐轴成功率和dx/dy响应图，区分target_shift/joint_shift、A2/Diffusion、未知可行性，输出PNG和原始绘图CSV。
- [ ] 测试全零、全成功、n=0、缺失条件、重复行、错误hash、初始达标集合不同。n=0必须unknown而不是0%或100%。
- [ ] 使用合成数据证明实际gate：删一条→FAIL；改权重hash→FAIL；零成功但数据完整→PASS。

验收：报告能明确区分执行有效和研究效果。不能生成“泛化成功”固定结论模板。

### T05：纳米链、预算估计与G1包

输出：`nano.py`、`campaign.py`、`tests/spatial/test_campaign.py`；`G1_REVIEW_PACKET.md`。

- [ ] 复核T00已实现的隔离launcher与输出防护，再实现CLI，参数见第6节；支持check-only、nano、执行指定stage和显式resume-from。
- [ ] campaign只读冻结spec和stage ticket，串行派发；只由campaign写本研究campaign_state.json，旧pipeline_state.json保持只读，本研究状态仅写doastra/runs/<campaign_id>/campaign_state.json。
- [ ] 阶段票必须包含stage_id、协议hash、前置gate hash、最大episodes、最大hours、允许写路径。T06以后无票拒绝执行。
- [ ] 实现资源锁与每60秒心跳；锁含PID/start_time，遇锁先查进程身份，不按超时直接删别人的锁。重资源冲突则不启动。
- [ ] 纳米跑2个seed×3模型×3步，共6集，经过真实load→env→record→verify→analyze全链。
- [ ] 故障注入：用假环境在第三集报错，封存失败run；新attempt显式复用前两集，只补缺失；最终没有重复key。不能为此故意中断真实训练。
- [ ] 提供少量真实计时估计与磁盘占用，推算180/1040集成本，说明1000步失败会提高预算；nano不能当精确成本估计。
- [ ] 打包所有代码hash、实际测试命令/exit code、6集验收票、原环境兼容测试、纳米入口说明、旧输入前后hash、实际缓存路径、隔离检查和精确T06拟运行命令。

**G1停止：** 将包交给规划者。不得自动开始T06。这里审查可执行结果，不要求用户重新设计参数。

## 6. 命令合同（实现后才可运行）

全部从doastra发起。scripts/launch.ps1由执行AI在T00实现，先重定向缓存、禁写字节码、校验根目录，再使用旧Python -B执行指定模块。详细职责见ISOLATION_AND_LAYOUT.md。

```powershell
Set-Location 'C:\Users\28389\Desktop\doastra'
& .\scripts\launch.ps1 -Module pytest -ModuleArgs @('tests/spatial','-q','-o','cache_dir=.runtime/pytest')
& .\scripts\launch.ps1 -Module spatial.inventory -ModuleArgs @('--output-root','C:\Users\28389\Desktop\doastra\runs\bootstrap')
```

后续模块接口：
- spatial.campaign --spec SPEC --check-only
- spatial.nano --spec SPEC
- spatial.campaign --spec SPEC --stage T06 --ticket TICKET
- spatial.verify --run-dir RUN
- spatial.analyze --run-dir RUN --output-dir NEW_ANALYSIS_DIR

SPEC/TICKET/RUN等是接口参数名称，不是实际文件。交接时必须经launcher传真实绝对路径和PowerShell字符串数组，不能交付未赋值变量或占位符命令。
所有模块均经本地launcher执行，禁止绕过隔离直接运行旧脚本。exit code：0=完整PASS，2=合同/指纹/隔离错误，3=预算或暂停，4=运行故障；非0不允许标完整。
## 7. 结果驱动阶段

### T06：新seed基线与重复稳定性（G1后）

- [ ] 执行4.2基线180集；先3模型各一集估时，再按清单运行。结果差不得自动调参。
- [ ] 报告每seed跨repeat成功翻转、步数与末态波动；A0复现偏差可能来自运行环境/数值敏感性，不强求逐集等于旧CSV。
- [ ] 比较新home成功率与旧值，报告区间，不用固定87/99作为验收阈值。
- [ ] home表现异常时核对加载指纹、归一化、动作单位、reset和环境版本；若技术检查全过，将差异交回规划者，不能无限重跑挑最好结果。

交付：`BASELINE_REPORT.md`、180条记录、gate、计时。若任一模型home点估计<.50，暂停T07作技术/统计复核；这只是节约预算的诊断触发器，不是删除低分结果的理由。其余情况仍需T07阶段票，可由G1预先条件授权。

### T07：配对空间扫描

- [ ] 按26条件×20seed×2模型运行1040集，预算24小时。
- [ ] 一模型一次加载即可，但每episode reset；条件顺序使用固定seed=74001的置换，并在manifest记录，避免所有大位移都在运行末端。
- [ ] 输出逐条件环境状态截图用于布局核验；仅取每条件固定第一个seed，不挑成功案例。失败轨迹用确定性规则选：按seed最小的失败和成功各一条。
- [ ] 根据已存在专家证据标注可行性；未知保留。禁止仅凭策略失败排除条件。
- [ ] 输出成功率、置信区间、相对home下降、有符号终点响应、初始距离/朝向分布；明确target_shift本来就改变相对任务难度。

验收：完整性PASS不要求观察到边界。所有点都成功或都失败时如实说明采样范围不足/诊断不足。

### T08：G2解释包与确认设计

- [ ] 汇总四种情况：只动目标失败而共同平移较稳；两者均失败；A2与Diffusion差异；小位移与大位移差异。每项至少附对应条件和轨迹；只写关联，不自动升级因果。
- [ ] 把“仍向旧目标移动”定义成可计算终点响应证据，同时报告timeout、未接触、走失等替代解释。
- [ ] 接入外部AI文献报告，建立最近相关工作/可复用方法/区别/不确定性的表。未收到文献时提交基础结果，但不宣称创新。
- [ ] 提出独立确认集：从探索中按预先规则每轴选最接近tau的点及相邻点；距离相同时选较小位移；列出选出的真实condition_id。将选择记录冻结，再使用33000—33099新seed，不回写探索结果。
- [ ] 由规划者冻结重复数、主比较、多重比较处理、预算，以及是否增加二维网格。不能让执行AI根据p值追加样本。
- [ ] 生成`G2_REVIEW_PACKET.md`，回答最有证据的瓶颈、哪些解释尚无法区分、应选T09/T10哪一项。

**G2停止：** 不自动训练。不把“需要新示范”写成已采集完成。

### T09：空间覆盖与新增示范合同（G2后具体化）

目标：先检验数据分布，而不是同时改模型/表示/执行。

- [ ] 建立新派生数据集到doastra/data/derived，原数据只读；逐集保存真实目标、初态、采集方法、成功质量、split和来源hash。
- [ ] 用相同总episode预算比较集中位置与均匀位置采集，另匹配帧数/轨迹长度，报告不能完全匹配的差异。
- [ ] 由规划者基于采集资源冻结位置清单、episode数、专家来源和质量标准，再派发采集。仿真目标位姿真值可以记录，但纯视觉实验不得作为策略输入。
- [ ] 按目标位置/场景组合分训练、验证、测试；同一源轨迹的增强版本不得跨split；归一化只从训练集估计。
- [ ] 非新采集的轨迹平移必须保持观察、关节状态、动作与物理过程一致。禁止只平移图像却保留原绝对动作标签；无法保证一致性则采用真实重新执行并验证的示范。

交付：DATASET_CARD、逐集manifest、split清单、质量审核、精确训练输入。门：无专家数据来源/无采集授权则只完成工具，不伪造示范。

### T10：最小干预与公平训练

规划者只选一个主干预：空间覆盖，或显式目标/相对表示。禁止首次把所有候选组合在一起。

- [ ] 为ACT和Diffusion各生成独立训练spec：输入特征、backbone、预训练、batch/累计梯度、有效优化步、LR调度、训练seed、验证频次与checkpoint选择规则。
- [ ] 同一数据split内比较原方案与干预；先单seed可行性，再确认至少3个训练seed（若预算不支持必须降级为探索结论）。不能用固定相同步数掩盖预训练/有效更新差异。
- [ ] 作者Diffusion仅作历史工程参照；机制比较使用已知训练合同的Diffusion。验证集选checkpoint，测试集只在选择冻结后评估。
- [ ] 训练纳米链150步、step100完整保存/恢复、检查optimizer/scheduler/scaler/RNG/sampler等实际恢复状态；不支持精确恢复则标weights-only且不能冒充等价续训。
- [ ] 比较home保持、未见位置、位置组合和预算成本；不以训练loss代替行为成功率。
- [ ] 若采用显式目标真值，单列oracle诊断组；部署版使用感知估计，并加噪声/误差评估。不得把oracle组称为纯视觉方法。

交付：训练spec、全量来源、学习曲线、独立测试、消融和失败案例。具体训练步数与数据预算由G2根据实测冻结，本版不凭空承诺40k最优。

### T11：同预算示范选择

- [ ] 只有T10表明新增数据能改变性能，才进入此阶段。
- [ ] 冻结共同初始数据、候选采集池、可查询信息和新增预算；比较随机、空间均匀、边界引导三种选择策略。
- [ ] 边界引导仅使用开发区域评估信息；最终测试区域不提供成功标签给选择器。计入边界测量的额外环境交互/专家时间成本。
- [ ] 每轮新增预算、训练更新预算相同；至少报告数据选择随机性与训练随机性。不能为边界法多训而不披露。
- [ ] 输出成功率/可靠网格比例随新增示范数量曲线；同时报告累计帧、采集时间、评估交互量与算力。
- [ ] 如果复杂选择法不优于均匀采集，如实保留负结果，优先推荐较简单方案。

交付：`DATA_EFFICIENCY_REPORT.md`及G3包。可靠面积仅在固定二维网格和明确可行域下计算。

### T12：跨任务/实机验证与研究收束

- [ ] G3选择一个第二任务或SO-100实机，不要求同时扩展多模型、多物体、多视角。
- [ ] 实机开始前给出具体动作范围、速度、标定、停止方式、人工在场与实验清单，用户授权后才运动；本计划不构成实机运动授权。
- [ ] 仿真二维mocap动作与实机关节/末端接口差异必须显式适配，不直接复用未验证动作。
- [ ] 复用评测协议和数据选择逻辑，不要求不同设备共享同一个厘米边界。使用相对物体尺寸位移等辅助尺度时仍报告原始米单位。
- [ ] 区分仿真内新位置泛化、实机内新位置泛化和零样本sim-to-real；未做的实验不得写成已证明。
- [ ] 输出可复现包：代码版本、数据卡、split、指纹、全部结果、分析命令、局限、论文主张—证据映射。

终态必须回答：边界如何测量；什么因素改变它；改进是否超出同预算简单基线；能外推到何种任务条件；哪些问题没有解决。

## 8. 恢复与失败处置

1. 合同、hash、shape、非有限数据错误：立即停止该阶段，不重试碰运气；写故障包，修复后重新nano，新run引用旧证据。
2. 明确瞬时I/O故障：最多2次重试，每次新attempt；不得无限循环。磁盘不足、驱动错误、OOM先查原因，禁止杀他人进程或静默切CPU改变口径。
3. 心跳中断不等于进程死。查PID及启动时间，保留现场；不删除锁、不自动重启活动进程。
4. 运行失败与策略零成功分开。后者不触发技术重试。
5. 宿主自动审批拒绝：原样摘要拒绝动作与理由，完成不受影响部分，不绕过权限。交接包写精确重入条件。
6. 每阶段交付实际命令、exit code、文件hash和明确下一步；不要仅说“测试通过”。

## 9. 规划者验收清单

- [ ] 项目范围、只读资产和已有协议受到保护。
- [ ] 当前执行阶段与阶段票相符，未自动发射后续训练。
- [ ] 权重、数据、环境与运行配置可追踪；A2确实启用。
- [ ] 初态配对、条件施加、真实角差和初始成功排除正确。
- [ ] 不把推理重复当独立训练、不混合探索和确认集。
- [ ] 置信区间、任务可行性和未测区域透明。
- [ ] 预算、失败、缺失和重试均记录；没有选择性报告。
- [ ] 负结果得到科学解释，未触发未经批准调参。
- [ ] 下一阶段依据实际结果和文献选择，有可证伪标准。

文档完成只意味着规划可派发。研究完成必须有T12或经用户明确缩小范围后的终验收票。

