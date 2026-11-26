# 服务端场景插件

本目录归服务端，已实现“通用目标检测”“目标数量检查”“齐套漏装检查”和“制动阀错漏装”插件。步骤、必需零件和覆盖关系属于各场景插件，不写入工位或共享通信包。

`presence/` 是 `ivistek-scene-presence` 包，版本 1.0.0，使用 SDK 接口 3。按每条方案的必装类别和数量保留本轮峰值，正常结束时生成合格或漏装；异常不结算。配置说明见 [齐套漏装检查](../../docs/presence-check.md)，规则和跨端测试在 `test_presence_check.py`、`test_end_verdict.py`。

`sdk/` 是 `ivistek-plugin-sdk` 包；`detection/` 是 `ivistek-scene-detection` 包；`brake_valve/` 是 `ivistek-scene-brake-valve` 包。各自使用 `pyproject.toml` 和 `src` 布局，均加入服务端 uv workspace，由平台依赖并安装。规则测试在 `server/tests/test_brake_valve.py`，流程测试在 `server/tests/test_detection.py`。

`quantity/` 是 `ivistek-scene-quantity` 包，版本 1.0.0，使用 SDK v2。按类别配置数量上下限、连续确认帧数、最大间隔与置信度，支持持续观察或确认后结束；规则及平台输出测试在 `server/tests/test_quantity_check.py`，使用说明见 [目标数量检查](../../docs/quantity-check.md)。

新增场景使用独立包，并声明入口点：

```toml
[project.entry-points."ivistek.scenes"]
object_detection = "ivistek_scene_detection:DetectionPlugin"
```

入口点名与插件 ID 一致，ID 在服务端唯一；声明 `api_version=2` 或 `3`、实现版本 `version`、配置及结果结构版本、中文名称、说明、任务与能力声明、`validate(config, categories)` 和 `create(config, categories)`。正常结束候选需要接口 3。配置应拒绝未知字段，不能静默忽略错误。`create` 返回会话场景对象，提供 `evaluate(observation)`、`finish(context)` 和 `close()`。完整契约、错误路径、版本规则及新增插件验收见 [插件开发规范](../../docs/plugin-development.md)。通用目标检测版本为 1.3.0（SDK 3，结果结构 3），制动阀为 1.2.0（配置/结果结构版本 2）；各插件独立管理实现版本。旧制动阀应用需明确重新配置规则后保存，旧历史结果仍可查看。

制动阀内部 `evidence.py` 维护各安装位置的直接确认、撤销和覆盖链，`scene.py` 管理步骤与判定方式。持续检查产生非终态 pass/fail，可撤销和恢复，停止不会把末次通过转换为最终通过；规则不进入通用平台、SDK 或工位。

框架负责选择并校验模型、调用推理、传入固定类别与每帧观测、验证输出、持久化会话、超时和取消。插件只返回结构化场景结果，不直接加载模型、连接设备或访问平台数据库。当前通用插件配置为空，以全部模型类别各至少检出一次为检查条件，累计本轮检出记录，输出 pass/fail；正常结束提交最终 OK/NG，缺失名称写入消息和 details.missing。

观测携带帧序号与平台收帧时间相对会话采集准备完成的 `elapsed_seconds`，不能使用插件处理速度假定真实帧间隔。`SceneResult.terminal=true` 必须对应 `pass/fail`，框架在同一事务保存结果并将会话标为 `completed`，停止采集需求；其他结果保持会话运行。平台准备时间、离线、超时或用户停止不由插件伪造最终通过。

插件随服务端安装，重启后发现；不支持网页上传可执行代码或动态热安装。加载异常只停用对应插件，同名插件全部停用，运行状态页显示原因。插件身份发现、构造及配置校验属于受信任的服务端安装代码，必须快速、无设备访问和无副作用。场景创建与逐帧执行在独立子进程内，初始化 5 秒、逐帧 2 秒、收尾 2 秒超时；结束回执独立保存，不改变检测判定。停止或父进程退出时清理子进程。这提供故障隔离，并不是操作系统权限沙箱，仍只安装受信任插件。

制动阀插件包含专属配置表单、位置标定、步骤与零件规则、覆盖关系校验和判定展示，见 [场景说明](../../docs/brake-valve.md)。当前前端显式登记可编辑的四种场景，不对未知插件提供空白配置后假装支持。增加插件需要同时提供配置与结果界面。实例分割需先扩展 SDK 观测类型及推理输出，插件声明支持任务后再开放对应模型选择。
