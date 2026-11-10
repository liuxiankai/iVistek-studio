# Windows 原生业务包发布

当前采用：自研业务包和场景插件编译为 `.pyd`，第三方 Python/PyTorch/CUDA 依赖保留官方运行文件。服务端平台、训练、推理共用一份运行库，各自仍是独立进程，通过 RPC 通信。工位端拥有独立运行库，不包含模型引擎。

这提高了业务代码的逆向成本，不代表无法逆向；官方库的 Python 源文件、Python 标准库和浏览器 JavaScript 可见是正常的。原生 EXE 在本进程加载包内 Python DLL，`launch.py` 只负责启动原生入口，不包含业务逻辑。现场运行不依赖开发目录、uv、pnpm、Node.js 或系统 Python。

## 构建

使用 Windows x64、Python 3.13。在对应端的环境补齐 `build` 依赖组，服务端安装锁定的 training/inference 引擎依赖。不要为了构建重置现有 CUDA 环境。

```powershell
# 在 server/ 下
uv run --no-sync python ../shared/tools/build_bundle.py --side server --engine --version 0.1.0 --compiler zig

# 在 station/ 下
uv run --no-sync python ../shared/tools/build_bundle.py --side station --version 0.1.0 --compiler zig
```

产物分别在 `server/var/releases/<版本>/server/`、`station/var/releases/<版本>/station/`。默认构建并发为 4，每个包完成后删除中间 C 文件；`--keep-build` 仅供排查问题使用。构建日志、编译报告和原生模块留在对应端 `var/build/<版本>/`，不交付。

构建同时生成原生 Windows x64 EXE 入口，优先使用 PATH 中或 Nuitka 已下载的 Zig，也支持 Visual Studio x64 开发者终端中的 `cl`。EXE 不封装或解压运行库，不启动额外的包装进程；各服务仍独立运行，训练和采集子进程使用包内 Python。

验收后，在对应端使用下面的命令生成 ZIP 和 SHA-256 文件。压缩过程校验清单和 ZIP 完整性，不另外复制一份未压缩运行库：

```powershell
uv run --no-sync python ../shared/tools/archive_bundle.py var/releases/0.1.0/server
# 工位端最后一级目录换成 station
# 仅在重新验收尚未发布的试包后，可加 --replace；新 ZIP 完整校验通过才替换旧 ZIP。
```

构建会检查项目声明与已安装包元数据是否一致。若提示某个本地包元数据过期，仅重新安装该包，例如在 `server/` 执行 `uv pip install --python .venv/Scripts/python.exe --no-deps -e trainer`；不会因此替换 PyTorch。不要忽略元数据错误，否则可选依赖可能漏打包。

同一版本不允许覆盖，构建目录有互斥锁。第三方文件按所选运行依赖的安装记录收集，不复制开发环境、用户 `.pth`、私有配置或用户数据。最终目录先构建和校验，再同盘原子改名，失败不会留下外观完整的发布目录。

## 目录和启动

```text
server/
  platform.exe / trainer.exe / inference.exe
  platform.cmd / trainer.cmd / inference.cmd
  launch.py                  无业务逻辑的启动引导
  app/                       原生业务模块及插件元数据
  runtime/                   Python 与唯一一份第三方依赖
  web/                       正式网页
  config.example.toml         外部配置的示例，需按现场调整
  release.json               版本、依赖、文件校验和验收状态
station/
  station.exe / station.cmd
  launch.py / app/ / runtime/ / release.json
```

必须整体复制对应端目录。不要只复制 EXE、`.pyd`、cmd 或 Python.exe，也不要重命名服务 EXE。同机服务端只需一份 runtime；分开部署到不同机器时，各机器仍需自己的运行库。EXE 是程序入口，不是安装向导或单文件全量包。

现场需 Microsoft Visual C++ 2015–2022 x64 运行库；GPU 模式还需兼容 CUDA 12.6 的 NVIDIA 驱动。尚未做干净现场机器验收，不能将开发机验证当作所有现场环境都可用。

把包内 `config.example.toml` 复制到外部配置目录，沿用 `deploy/server.toml`、`deploy/station.toml` 的结构。将模板 `data_dir` 改为现场稳定的绝对目录；首次试运行使用空目录，不直接接管现有数据。两端必须设置一致的服务凭据，各工位配置唯一身份、端口和自己的数据目录。

在各个启动终端设置现场分配的 `IVISTEK_RPC_TOKEN` 后运行，例如：

```powershell
# 三个终端分别运行服务端进程
.\trainer.exe --config D:\iVistek\config\server.toml
.\inference.exe --config D:\iVistek\config\server.toml
.\platform.exe --config D:\iVistek\config\server.toml

# 工位目录内的另一终端
.\station.exe --config D:\iVistek\config\station.toml
```

凭据不要写进交付包或命令参数。用 Ctrl+C 正常停止各服务。网页默认 `http://127.0.0.1:8100`，仍仅允许本机访问；跨机器 RPC 仍要求双向 TLS。

双击启动时，EXE 默认读取自身目录内的 `config.toml`；需要先按现场修改配置并设置凭据环境变量。没有配置时显示提示，不会自动使用示例或开发数据。也可以创建带 `--config` 参数的快捷方式，配置保存在安装目录外。双击失败时保留错误提示；控制台启动则保留退出码，方便自动化管理。启动平台 EXE 不会自动启动训练和推理，服务端仍需分别启动这三个进程。

当前 `deploy/manage.cmd` 的安装、升级和自启流程仍是源码版，**不能直接管理这种原生目录**。自动安装器、版本切换、代码签名及独立签名插件包需要后续接入。当前插件随平台编译，添加或修改插件后需重建平台业务包。

## 验收

在开发机 `server/` 中运行（路径换成实际产物）：

```powershell
$env:IVISTEK_COMPILED_PLATFORM='D:/release/server/platform.exe'
$env:IVISTEK_COMPILED_INFERENCE='D:/release/server/inference.exe'
$env:IVISTEK_COMPILED_TRAINER='D:/release/server/trainer.exe'
$env:IVISTEK_COMPILED_STATION='D:/release/station/station.exe'
$env:IVISTEK_TEST_WEIGHTS='D:/models/yolo26n.pt'
uv run --no-sync pytest tests/test_compiled_smoke.py tests/test_compiled_training.py -v
```

测试使用独立端口、凭据和临时数据，清除 Python 环境变量后启动发布目录，自带 Python 的路径白名单阻止借用开发机和用户 site-packages。覆盖网页、插件发现与独立会话、工位注册/视频编码回传、CPU/CUDA 推理、RPC 训练队列、多进程数据加载、best.pt 下载再推理、固定与动态 ONNX 导出再推理。插件联调用固定推理结果，其余模型测试使用真实引擎。没有配置的测试会跳过，不能算通过。

YOLO26 动态 ONNX 并非任意尺寸都可用：当前端到端模型 TopK 要求足够的候选网格，64×64 输入会报错；验收采用 320×320 及批量 2 的 160×160。这里没有改动模型的输出逻辑。

还未实现完全离线的模型资源准备：模型权重需自行提供。Windows 训练优先将本机已安装的 Arial 复制到本端引擎配置目录，避免首次训练联网下载字体；没有本机字体时仍可能触发引擎下载。训练/导出禁止自动安装依赖，但预置模型和 AMP 检查可能请求额外资源。当前产物不宣称已完成断网验收。

`release.json` 和压缩包 SHA-256 用于检查文件完整性，不是数字签名。未经业务验收的构建标为 `service-help-only`，不能据此判断模型可用。

## 本轮验证记录

2026-11-09，`native-pilot-01` 在本机 Windows / RTX 3070 Ti 上通过上述网页、工位视频、插件进程、CPU/CUDA 推理和真实训练/导出验证。训练使用 YOLO26n、1 轮、小型测试数据，验证流程可用，不代表模型精度达标或多工位性能验收。

动态 ONNX 以 320×320 单张和 160×160 批量 2 运行成功。字体修复后的训练及两项 ONNX 用例共耗时约 39 秒。当前仍为可验证的 ZIP 发布试包，没有安装向导、代码签名和干净机器验收。

同日增加原生 EXE 入口，每个约 73 KiB。通过 EXE 运行上述业务验收，以及路径、参数、运行隔离、缺失运行库、配置缺失、退出码和发布压缩包校验，共 22 项通过。错误弹窗使用中文。EXE 不改变网页界面，也不增加一份模型运行库。
