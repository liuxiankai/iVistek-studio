# iVistek Studio 开发规范

## 产品边界

- 产品只有服务端和工位端，可同机安装或分别部署。不引入第三种产品/部署模式，不按部署方式划分数据目录；启动配置只描述本机服务及外部连接。
- `server/` 拥有网页、平台、训练、推理、工位注册/运行配置、检测会话和场景插件。
- `station/` 负责视频采集、现场通信、画面推送及配置执行。工位不加载场景插件或模型。
- `shared/` 只放协议和技术设施，不放零件、步骤、覆盖关系等场景规则。
- 不修改同级的旧项目、备份或 installation-check；新代码只写本项目。

## 工具

- 服务端使用 `server/` 内的 uv workspace；工位使用 `station/` 独立 uv 项目；网页使用 `server/web/` 独立 pnpm 项目。锁文件分别保存在各项目中。
- Python 执行使用 `uv run`；前端使用 `pnpm`，禁止混用 npm/yarn。
- 不提交环境、依赖目录、模型、数据、运行凭据和证书私钥。
- 不在仓库根目录创建包管理文件、虚拟环境或 node_modules。公共包通过路径依赖引用，不能同时加入两端的 workspace。工位不得依赖服务端包。
- 根目录不创建 tests、tools、var。后端/跨端测试放 server/tests，网页测试放 server/web/tests；共用开发工具放 shared/tools；运行数据写入所属端 var，启动控制文件跟随配置的数据目录。

## 编码与模块

- 平台、训练、推理、工位各自是独立进程，进程间统一 RPC，不互相导入业务包或访问对方目录。
- 每个 Python 包使用 `src` 布局；业务按功能组织，只在实际需要时增加分层，不创建空业务模块。
- 前端按功能组织，组件专属逻辑留在功能内；真正复用后再提取公共组件。
- Python 有类型注解，TypeScript 使用 strict，禁止用 any 掩盖接口类型。
- 使用结构化配置，拒绝未知字段；RPC 有认证、截止时间和消息大小上限。非回环通信必须使用双向 TLS。
- 协议源放 `shared/protocols`，生成代码放 `shared/contracts`，不手改生成文件。
- 服务端插件负责场景规则，检测框架负责会话隔离、版本固定、错误处理及对外调用。插件不直接连接设备。
- 严格按平台开发：新增公共框架不得按具体插件 ID、产品型号、面次数量或零件名称分支。场景差异放插件和配置，协议/SDK 新能力先定义契约并用独立通用插件测试，不能只用制动阀验证。插件开发遵循 `docs/plugin-development.md`。
- 用户界面使用中文、统一图标，不使用 emoji；未实现功能不能显示为就绪。

## 验证与汇报

- 在 `server/`：`uv run ruff check --config pyproject.toml platform trainer inference plugins ../shared tests`，对应 `ruff format --check`，`uv run mypy`、`uv run pytest`。
- 在 `station/`：`uv run ruff check .`、`uv run ruff format --check .`、`uv run mypy`。
- 在 `server/`：`uv run python ../shared/tools/check_architecture.py`、`uv run python ../shared/tools/generate_protocols.py --check`。
- 在 `server/web/`：`pnpm lint`、`pnpm typecheck`、`pnpm build`、`pnpm test:ui`。
- 配置、权限、并发、数据一致性和进程管理验证失败路径；不为简单文案机械增加测试。
- 明确区分已实现、协议草案和计划功能。不能把健康检查通过描述为模型可用。
