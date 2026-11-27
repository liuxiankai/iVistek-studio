# iVistek Studio

AI 样例辅助标注的配置、参考资料、批量任务与审核流程见 [操作说明](docs/ai-assisted-annotation.md)。首次使用默认关闭，需自行配置兼容视觉服务。

系统完整设计与实现边界见 [系统设计文档](docs/system-design.md)，日常操作见 [操作手册](docs/user-manual.md)。

从空目录重新建立的机器视觉平台。产品分为**服务端**和**工位端**，可安装在同一台电脑，也可分别部署；部署位置不改变服务职责和数据目录。

使用平台请先阅读 [操作手册](docs/user-manual.md)：按实际菜单说明数据导入、打标、数据集版本、模型训练与验证、工位视频源、检测应用、场景规则和现场通信，并包含多型号多面次示例、模型迭代及常见问题。

页面右下角提供全局 [对话式 AI 助手](docs/conversational-assistant.md)：小窗对话可放大全屏，与辅助标注共用一个多模态 AI 配置，可查询全部项目及模型效果，按指定项目准备标注、数据集、训练及验证任务；新建操作须确认，候选标注须审核。支持流式 Markdown 回复、历史对话、任务进度、取消及幂等恢复，不开放任意代码执行或现场控制。

Windows 原生发布包使用 `iVistek-server.exe` 和 `iVistek-station.exe` 两个产品入口。服务端自动管理平台、训练、推理，首次生成并保存通信凭据；工位首次启动自动打开连接页，同机可自动连接，跨电脑使用服务端网页生成的配对码（仍需双方证书），成功后保存连接信息。部署、配对和停止方式见 [原生发布说明](docs/native-release.md)。

## 目录

```text
server/                    服务端
  pyproject.toml, uv.lock   服务端工作区及依赖锁
  .python-version          服务端 Python 版本
  web/                     Vue + TypeScript 网页
    package.json           网页依赖、命令和 pnpm 版本
    pnpm-lock.yaml          网页依赖锁
    eslint.config.mjs      网页代码检查配置
  platform/                平台管理、工位配置、检测会话的所属包
  trainer/                 训练执行进程
  inference/               模型推理进程
  plugins/                 服务端插件 SDK 与场景插件包（uv workspace 成员）
  tests/                   后端与跨端集成测试
  var/                     服务端运行数据（不提交）
station/                   工位端独立 Python 包
  pyproject.toml, uv.lock   工位端独立依赖和锁文件
  .python-version          工位端 Python 版本
  src/ivistek_station/     视频采集、现场通信、画面推送的所属包
  var/                     工位运行数据（不提交）
shared/                    两端共用
  protocols/               protobuf 源文件
  contracts/               生成的 Python 协议包
  runtime/                 通信、认证、配置和进程设施
  tools/                   两端共用的启动、协议生成及架构检查工具
deploy/                    服务端、工位端配置及启动脚本
docs/                      架构、规范、进度说明
```

业务模块按实际开发逐步创建，不预建空的项目、数据集或插件实现。服务端场景插件拥有步骤、零件、覆盖和最终判定规则；工位端不加载插件、不执行模型，只连接服务端平台入口。

## 当前能做什么

已实现工作区依赖管理、四个独立进程入口、认证 RPC 健康检查、严格配置、开发进程管理，以及第一条项目与图片管理流程：

- 创建、搜索、编辑项目，归档和恢复；归档后只读。
- 类别使用英文/编号标识、中文说明和颜色；项目页与标注工作台均支持新增、编辑及删除未使用类别，内部 ID 保持稳定。
- 多图片选择或拖放导入、批次命名、上传进度和后台处理、取消批次。
- 视频上传与预览、按时间间隔和起止时间抽帧、抽帧任务恢复、来源视频及时间点追溯。
- 按内容去重，逐张记录损坏文件原因；后台队列在重启后恢复。
- 缩略图分页、文件名和批次筛选、原图预览、确认删除。
- 目标检测标注工作台：画框、移动缩放、类别切换、撤销重做、快捷键和自动保存；可用本项目已训练模型生成单图候选框，人工选择采纳后继续编辑和确认。
- 保存失败保留本地草稿、切图保存保护、修订冲突检测；标注状态及类别统计、异常小框筛选。
- 数据集版本快照、训练／验证／测试分组、继承基础版本的迭代、基础训练前检查和 YOLO 数据包导出。
- 基于数据集版本创建 YOLO 训练，查看轮次、验证指标和日志，取消任务；模型版本登记、权重下载及已有模型微调。训练引擎为可选依赖，见 [训练说明](docs/training.md)。

网页左侧按“模型开发”“现场检测”“系统管理”分组，分别提供项目管理；检测应用、检测记录、工位管理；运行状态、系统设置，并保留最近访问的项目。项目内提供“数据与标注”“类别与样例”“数据集版本”“模型开发”“AI 任务”五个主要入口：图片、导入记录与数据质量归入数据与标注，训练与模型验证归入模型开发，项目设置位于项目标题右侧。AI 服务配置位于系统设置；项目 AI 任务支持独立页面访问、刷新恢复和候选审核。原有页面地址继续有效。采用 Naive UI 中文控件与统一多主题样式，布局面向桌面工作台，使用 Lucide 线性图标，不使用 emoji。项目保存提供字段校验和成功提示，提交期间阻止重复保存和关闭弹窗。

已接入独立推理服务和离线模型验证，支持误检/漏检筛选、逐图对照、取消和断点恢复；可对比两个模型在同一基准上的结果，将问题图片回流到人工标注复核，见 [模型验证](docs/model-validation.md)。工位已支持自动注册、配置版本下发、多路视频文件/RTSP 和按需画面预览，见 [工位与视频源](docs/stations.md)。检测应用已支持固定模型与配置版本、独立视频采集、实时检测、目标框与类别数量、停止及会话记录，内置通用目标检测和制动阀错漏装插件，见 [检测应用](docs/detection.md)。制动阀已支持可配置安装位置、步骤、覆盖关系和最终判定，见 [装配检查](docs/brake-valve.md)。上位机 TCP 触发与结果反馈、数字孪生只读 WebSocket 订阅已接入，见 [现场通信](docs/field-communication.md)；厂家设备适配、外部步骤控制与多视频源协同待实现。旧项目代码未修改；健康检查连接成功只表示进程可访问。其他使用流程见 [项目与图片管理](docs/project-data.md)、[标注工作台](docs/annotations.md)、[数据集版本](docs/datasets.md) 和 [训练与模型版本](docs/training.md)。

本次清空前的完整目录保存在 `D:\WorkSpace\iVistek-studio-before-rebuild`。更早的 `xiankai-label` 和 `xiankai-label-bak` 保持独立，`installation-check` 未修改。

## 本机开始开发

现场联调入口：工位管理 → 联调与诊断。可模拟上位机指令、验证数字孪生查询/订阅，并查看连接、采集和检测状态，见 [使用说明](docs/station-diagnostics.md)。

数字孪生支持按需订阅配对 JPEG 与检测结果，终态、过期和断线时清空实时显示。联调页可开启「验证画面接收」，确认图像已接收和解码；另提供 [上位机 TCP 与数字孪生画面示例](station/examples/README.md)。该通道最高约每秒两次检测帧，实际摄像头、模型和外部设备仍需现场验收。

插件诊断入口：运行状态 → 场景插件。插件 SDK v2 已提供能力与结构版本校验、独立会话运行、结束回调及收尾回执；旧契约应用需按版本说明重新配置保存，历史记录保留。前端组件注册、多方案路由、现场新请求接替和统一判定输出均已实现，新增场景遵循 [插件开发规范](docs/plugin-development.md)。另有通用 [目标数量检查](docs/quantity-check.md) 及装配插件的持续复核模式。

独立 [检测记录](docs/detection-records.md) 页面支持按产品、工位、方案和时间查询，回看配对关键画面、场景快照、结束原因及版本信息。默认按 30 天、256 MB、每会话 100 条保存，全平台最多 10,000 条关键记录，可修改策略；不保存完整录像。迁移 16 保留旧会话摘要，不补造历史画面。

维护入口：Windows 使用 `deploy\maintain.cmd`，Linux 使用 `bash deploy/maintain.sh`，支持启动检查、离线备份、完整性验证、恢复预览和恢复到空目录，见 [备份恢复说明](docs/maintenance.md)。独立源码安装、正式网页运行、自启配置、升级和数据回退使用 `deploy/manage.cmd`（Linux：`bash deploy/manage.sh`），见 [安装说明](docs/installation.md)。离线安装包、签名发布及目标机器开机验收仍待完成。

需要 uv、Python 3.13、Node.js 22.17 或更新的 22.x、pnpm 10.12.4。根目录不再管理依赖，也不创建运行环境。

### 一键启动（推荐）

Windows 双击 `deploy/start.cmd`，或在项目目录执行：

```powershell
.\deploy\start.cmd
```

Linux 在项目目录执行：

```sh
bash deploy/start.sh
```

脚本按锁文件检查并安装两端和网页的依赖，首次运行需要联网。默认同时读取 `deploy/server.toml` 和 `deploy/station.toml`，启动平台、训练、推理、工位进程和网页开发服务。出现“网页已启动”后访问 <http://127.0.0.1:5173>；保持启动窗口打开，按 Ctrl+C 停止本次启动的全部进程。加 `--server` 仅安装并启动服务端及网页；加 `--station` 仅安装并启动工位端，不要求 Node.js 或 pnpm。

首次配置工位可打开网页 **工位管理 → 接入工位**。需要单独设置时，在工位电脑运行 `deploy/setup-station.cmd`（Linux：`bash deploy/setup-station.sh`），通过本机设置页填写连接信息、测试连接、保存并启动工位。已有同机组合启动不需要再次启动；分别运行时需提供一致的接入凭据，跨电脑还需双方证书，见 [首次接入](docs/stations.md#首次接入)。

也可以在另一个终端执行 `deploy\start.cmd --stop`（Windows）或 `bash deploy/start.sh --stop`（Linux），无需重新安装依赖。脚本拒绝重复启动；任何所属进程意外退出时会清理同组进程，不按端口强制结束其他程序。

网页端口被占用时加 `--web-port 5174`。自定义配置使用开发工具 `dev.py --config <绝对路径>`，可重复指定多个配置，启动和停止使用同一组参数。网页接口地址会自动跟随平台配置，无需再手动设置代理地址。这是本地开发入口，不是 Windows/Linux 的生产安装或自启服务。配置规则与分开部署示例见 [部署与数据目录](docs/deployment.md)。

### 分步启动

在 `server/` 执行：

```sh
uv sync --frozen
```

在 `station/` 执行 `uv sync --frozen`。这会分别生成 `server/.venv` 和 `station/.venv`；两端独立解析、独立锁定依赖，公共包通过 `../shared` 路径依赖引用。

回到 `server/` 同时启动两端：

```sh
uv run --no-sync python ../shared/tools/dev.py
```

启动器分别使用服务端和工位端自己的解释器，不把工位包安装进服务端环境。

在 `server/web/` 执行：

```sh
pnpm install --frozen-lockfile
pnpm dev
```

打开 <http://127.0.0.1:5173>。网页网关为 `127.0.0.1:8100`，RPC 端口为 `45101`～`45104`。网页是单个 pnpm 项目，不需要根目录 package.json 或 pnpm workspace。

启动前会检查网页、平台接口和全部本机 RPC 监听地址。端口被占用或被系统禁止绑定时，会显示具体服务和地址，并在启动子进程前退出。Windows 可能把部分高位端口保留给系统组件；默认 RPC 端口已避开本机遇到的 `51001`～`51004` 保留区间。若其他电脑仍有冲突，请调整部署配置中的对应端口及连接地址，无需修改系统的端口保留设置。

两个终端分别按 Ctrl+C 停止。也可在 `server/` 执行 `uv run --no-sync python ../shared/tools/dev.py --stop` 停止默认配置对应的服务。

当本次启动包含全部依赖服务且均使用回环地址时，开发启动器可自动生成临时服务凭据，只供其子进程共享，不写入配置。分开启动或跨机器连接时，应显式设置一致的服务凭据。任意子服务退出，会停止本次启动的其他进程。该工具不是生产服务管理器，不提供任务排空或自动重启。

## 服务端与工位端分开运行

先停止正在组合运行的两端，在两个终端设置相同的 `IVISTEK_RPC_TOKEN`（32～512 位无空白 ASCII）。服务端在 `server/` 执行第一条，工位端在 `station/` 执行第二条：

```sh
uv run --no-sync python ../shared/tools/dev.py --server --web
uv run --no-sync python ../shared/tools/dev.py --station
```

服务端只启动平台、训练、推理；工位端只启动工位进程。停止时使用相同参数并添加 `--stop`。数据始终保存在 `server/var/platform`、`server/var/trainer`、`server/var/inference` 和 `station/var/station`。工位配置中的 `remotes.platform` 只有平台身份和连接信息，没有远程数据目录或模型地址。

跨机器 RPC 必须配置双向 TLS；当前网页只允许回环访问，远程网页登录和 HTTPS 入口尚未实现。独立源码安装可直接提供构建后的网页，仍不等同于离线生产安装包。

## 独立依赖

工位端日常开发在 `station/` 执行 `uv sync --frozen`。只安装运行依赖并直接启动工位进程时：

```sh
uv sync --frozen --no-dev
uv run --frozen --no-dev ivistek-station --config ../deploy/station.toml
```

执行前设置 `IVISTEK_RPC_TOKEN`。工位不安装平台、训练、推理或网页依赖，也不需要 pnpm。此操作只改变工位自己的环境，不影响服务端。两端的源码安装都需要同仓库中的 `shared/`，独立安装包的打包流程尚未实现。

## 质量检查

在 `server/` 执行（`server/tests/` 的跨端测试要求先安装工位开发环境；网页测试在 `server/web/tests/`）：

```sh
uv run ruff check --config pyproject.toml platform trainer inference plugins ../shared tests
uv run ruff format --check --config pyproject.toml platform trainer inference plugins ../shared tests
uv run mypy
uv run python ../shared/tools/check_architecture.py
uv run python ../shared/tools/generate_protocols.py --check
uv run pytest
```

在 `station/` 执行：

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

在 `server/web/` 执行：

```sh
pnpm lint
pnpm typecheck
pnpm build
pnpm exec playwright install chromium
pnpm test:ui
```

修改协议后在 `server/` 执行 `uv run python ../shared/tools/generate_protocols.py`。依赖变更更新所属端的锁文件；修改公共包依赖时重新生成并验证两端的 uv.lock。浏览器测试默认不依赖后端；设置 `IVISTEK_LIVE=1` 后增加真实连接及项目导入全流程验证，**会创建测试项目**，应使用独立数据目录和端口启动服务端。用 `IVISTEK_API_URL` 指定测试后端地址，`IVISTEK_BROWSER` 指定本机浏览器路径；额外设置 `IVISTEK_SCALE_PROJECT` 为准备好的 1000 张图片测试项目 ID 可验证大项目分页。测试网页默认独立使用 15173 端口（可通过 `IVISTEK_TEST_WEB_PORT` 修改），拒绝复用已经运行的网页进程，以免测试写入日常数据。

视频浏览器验收另外设置 `IVISTEK_TEST_VIDEO` 为一段 3 秒以上、能解码且不同时间画面不同的本地视频绝对路径；配合 `IVISTEK_LIVE=1` 验证范围抽帧、来源预览和取消上传。

详细约定见 [AGENTS.md](AGENTS.md)、[架构边界](docs/architecture.md)、[开发计划](docs/roadmap.md)。
