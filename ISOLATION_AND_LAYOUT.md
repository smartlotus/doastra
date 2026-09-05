# 隔离与目录规范

本规范强制执行。所有程序由执行AI编写；当前没有这些实现。

## 双根与资源

NEW_ROOT = C:\Users\28389\Desktop\doastra
SOURCE_ROOT = C:\Users\28389\Desktop\lerobot\so101-workspace

只读资源：
- Python：SOURCE_ROOT/envs/so101/python.exe
- ACT：SOURCE_ROOT/work/outputs/01-new-stage/training/act/checkpoints_2026-08-27_23-14/final_model
- Diffusion：SOURCE_ROOT/work/models/so100-pusht-diffusion
- 数据：SOURCE_ROOT/work/data/so100-pusht
- XML：SOURCE_ROOT/reference/pushT-so100/chernyadev mujoco_menagerie add-so-arm100 trs_so_arm100/human_env.xml
- 环境/helper：SOURCE_ROOT/work/pushT-so100/src
- 历史证据路径：IMPLEMENTATION_PLAN第1节。

执行AI生成configs/resources.json，写上述实际绝对路径及只读角色。缺失直接报错，不自动下载或替代。

## 新项目树

```text
doastra/
  六份本地规划Markdown
  src/spatial/                 # 本方向全部Python模块
  tests/spatial/
  scripts/launch.ps1           # 唯一Python执行入口
  configs/resources.json
  configs/protocol_v1.json
  configs/model_variants.json
  coordination/claims/
  coordination/handoffs/
  coordination/incidents/
  docs/literature/
  docs/decisions/
  data/derived/
  runs/<campaign_id>/<run_id>/ # 新模型、轨迹、日志、结果、验收
  .runtime/cache/
  .runtime/tmp/
  .runtime/pytest/
  .runtime/matplotlib/
  .runtime/torch_extensions/
  .runtime/cuda/
  .runtime/logs/
  .venv/                      # 仅需要独立依赖且派发允许时
```

按阶段创建，不先生成空函数冒充完整工程。新checkpoint仅保存到doastra/runs中，不能save_pretrained回旧加载目录。

## T00：先实现隔离launcher

scripts/launch.ps1接受Module和ModuleArgs字符串数组，模块白名单限pytest及spatial.*；不得拼接字符串交给shell执行。
cwd必须NEW_ROOT。先创建.runtime各子目录，再设置进程级变量，然后调用指定旧Python -B。不要永久改系统环境。

|变量|值|
|---|---|
|PYTHONDONTWRITEBYTECODE|1，另传-B|
|PYTHONNOUSERSITE|1|
|PYTHONPATH|仅NEW_ROOT/src|
|PYTHONUTF8|1|
|HF_HOME|NEW_ROOT/.runtime/cache/hf|
|HF_HUB_CACHE|NEW_ROOT/.runtime/cache/hf/hub|
|HF_DATASETS_CACHE|NEW_ROOT/.runtime/cache/hf/datasets|
|HF_HUB_OFFLINE、HF_DATASETS_OFFLINE|1，初期只用本地资源|
|TORCH_HOME|NEW_ROOT/.runtime/cache/torch|
|TORCH_EXTENSIONS_DIR|NEW_ROOT/.runtime/torch_extensions|
|MPLCONFIGDIR|NEW_ROOT/.runtime/matplotlib|
|XDG_CACHE_HOME|NEW_ROOT/.runtime/cache|
|TMP、TEMP、TMPDIR|NEW_ROOT/.runtime/tmp|
|CUDA_CACHE_PATH|NEW_ROOT/.runtime/cuda|
|NUMBA_CACHE_DIR|NEW_ROOT/.runtime/cache/numba|

环境变量不是完整操作系统沙箱保证。宿主支持时给lerobot只读访问；不得修改旧目录ACL来做隔离。系统/驱动维护的系统状态不由本项目控制，不声称整个机器零写入；要求本任务及依赖不向旧资产或其他用户目录写任务文件。

旧缓存不能充当可写HF_HOME。额外资产可以明确只读引用；确需缓存镜像时只复制必要文件到doastra并记录hash，不改旧cache。不因缓存为空直接联网拉另一个模型。
旧环境缺依赖时列出实际版本，在doastra/.venv另建兼容环境，不能向旧Python安装。任何版本变化都要重过兼容和nano。

## Python防护与导入合同

新增src/spatial/isolation.py：
- resolve_output(path,new_root)：绝对化并解析已有父路径/链接；仅允许new_root内部，拒绝指向旧目录、外部目录和junction逃逸。
- validate_resources(config)：校验明确指定的只读资源与角色。
- assert_runtime_isolated()：在导入torch/mujoco前核对cwd、缓存变量、字节码禁写和输出根。
- 读资源字段与写输出字段分离。日志、figure、NPZ、视频、临时文件、save_pretrained全部经过写路径校验。

可临时向进程sys.path添加旧src以只读加载env_gym_ee/helper，记录实际__file__与SHA256，不改变旧文件。
不要导入act_horizon_pilot：其顶层创建旧输出目录。
不要直接导入eval_policies：包含TDMPC全局补丁和旧默认路径。新policy_adapter参考旧必要流程直接调用LeRobot API，不执行其main。
若需要修正旧helper或环境，使用doastra适配层/派生实现，记录行为差异，不修旧代码。
MuJoCo默认日志应因cwd为doastra而落新目录；真实失败后检查实际路径。

## 隔离验收

T00记录实际输入模型/config/XML/环境源码/helper/数据meta/历史CSV的hash，以及涉及目录文件名/大小/mtime快照，报告写doastra。T05重算比较；不每集重复hash大权重。
检查旧输入目录是否出现新pyc、日志、lock或cache。发现本任务写入立即隔离FAIL，报告真实路径，不为隐藏痕迹删除或改回旧文件。
其他研究可能更改共享资源；hash变化需报告输入漂移，不自动更新期望hash。快照仅覆盖已声明范围，不能冒称验证全旧树。

必测：旧checkpoint输出路径拒绝；../lerobot拒绝；外部绝对路径拒绝；junction逃逸拒绝（用doastra临时夹模拟，不在旧树创建）；导入不写旧pyc；nano前后输入hash一致；实际加载路径仍指旧模型。

## 并发

doastra维护自己的锁与campaign状态，不能写旧controller锁。重任务发射前只读检查活动训练/评估；冲突时暂停，不修改其他方向标记，不杀进程。
