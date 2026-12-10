# iVistek Studio 开发规范

## 产品边界

- `server/` 包含网页、平台、训练和推理。启动配置描述本机服务及外部连接。数据目录按服务归属组织。
- `station/` 是独立设备端，负责采集、资源上报、接收应用版本和上位机通信。现场判断在服务端执行。设备算力通过独立推理进程使用。
- `shared/` 只放协议和技术设施，不放零件、步骤、覆盖关系等场景规则。
- 不修改同级的旧项目、备份或 installation-check；新代码只写本项目。

## 工具

- 服务端使用 `server/` 内的 uv workspace，设备端使用 `station/` 独立 uv 项目，网页使用 `server/web/` 独立 pnpm 项目。锁文件分别保存在各项目中。
- Python 执行使用 `uv run`；前端使用 `pnpm`，禁止混用 npm/yarn。
- 不提交环境、依赖目录、模型、数据、运行凭据和证书私钥。
- 不在仓库根目录创建包管理文件、虚拟环境或 node_modules。公共包通过路径依赖引用。
- 根目录不创建 tests、tools、var。后端/跨端测试放 server/tests，网页测试放 server/web/tests；共用开发工具放 shared/tools；运行数据写入所属端 var，启动控制文件跟随配置的数据目录。

## 编码与模块

- 平台、训练、推理各自是独立进程，进程间统一 RPC，不互相导入业务包或访问对方目录。
- 每个 Python 包使用 `src` 布局；业务按功能组织，只在实际需要时增加分层，不创建空业务模块。
- 前端按功能组织，组件专属逻辑留在功能内；真正复用后再提取公共组件。
- 新建和改版网页沿用 Ant Design Pro 官方模板。交互优先使用 Ant Design 对应组件，项目内导航放在项目正文，标注和工作流分别使用专用画布和 AntV X6。
- Python 有类型注解，TypeScript 使用 strict，禁止用 any 掩盖接口类型。
- 使用结构化配置，拒绝未知字段；RPC 有认证、截止时间和消息大小上限。非回环通信必须使用双向 TLS。
- 协议源放 `shared/protocols`，生成代码放 `shared/contracts`，不手改生成文件。
- 公共模块独立于项目型号和零件名称。新增协议先定义契约并验证通用场景。
- 检测规则开发遵循 `docs/plugin-development.md`。设备端不得导入服务端业务包。
- 用户界面使用中文、统一图标，不使用 emoji；未实现功能不能显示为就绪。

## 验证与汇报

- 日常开发使用 `main`；`release/hidden-field-detection` 仅用于隐藏现场检测菜单的专用发布。开始修改前核对分支，发布分支操作结束后切回 `main`，保留未提交改动。
- 每次修改并完成验证后，重启受影响的本项目运行服务，确认页面和接口可访问，方便用户直接观察；沿用当前启动配置和数据目录，并在汇报中说明重启结果。
- 在 `server/` 运行 `uv run ruff check --config pyproject.toml platform trainer inference plugins ../shared tests`，对应 `ruff format --check`，另运行 `uv run mypy`、`uv run pytest`。
- 在 `station/` 运行 `uv run ruff check .`、`uv run ruff format --check .`、`uv run mypy`。
- 在 `server/`：`uv run python ../shared/tools/check_architecture.py`、`uv run python ../shared/tools/generate_protocols.py --check`。
- 在 `server/web/`：`pnpm lint`、`pnpm typecheck`、`pnpm build`、`pnpm test:ui`。
- 配置、权限、并发、数据一致性和进程管理验证失败路径；不为简单文案机械增加测试。
- 明确区分已实现、协议草案和计划功能。不能把健康检查通过描述为模型可用。
