# 编译发布验证

后续采用 [Windows 原生业务包发布](native-release.md)：只编译自研代码，训练与推理共用官方运行库。本页保留最初全量编译试验的记录，不再作为推荐构建入口。

本阶段建立 Windows 编译发布链路，目标是提高现场交付代码的逆向成本。Nuitka 将业务 Python 代码编译为本机程序；不能保证无法反编译，也不保护运行时模型、密钥或浏览器接收到的 JavaScript。

## 当前验证结论（2026-11-09）

平台和工位编译包已通过网页、插件发现与独立会话、工位注册、配置下发及视频解码联调。试验产物分别约 0.20 GiB、0.29 GiB。

**训练/推理的第三方引擎全量编译试验已停止，构建入口暂时拒绝 `--engine`。** 两个角色分别编译约四千个依赖模块，重复处理 PyTorch、SymPy、ONNX 等开源库，构建成本过高且模型兼容性尚未验证。两项中间构建目录约 6.11 GiB、5.61 GiB，不是最终交付包；本机官方 CUDA 版 torch 本身约 3.87 GiB，不能承诺包含 GPU 引擎的完整安装包只有几十 MiB。

下一版发布方向是仅编译自研业务包/插件，保留官方第三方引擎运行库；同机服务端进程共用匹配版本的运行库，跨机器则各自安装所需运行库。此替代发布流程尚未实现或验收，不能使用下文保留的引擎试验命令作为正式发布方法。平台/工位已验证流程保留。

这是发布验证阶段，不是可直接交付的安装器。现有 `deploy/manage.cmd` / `manage.sh` 仍安装源码，尚未接入编译产物。不要把源码安装目录当作受保护的发布包。

## 产物与边界

- 产品仍只有服务端、工位端。服务端包含平台、训练、推理三个独立进程；工位端负责采集与现场通信，RPC 协议不变。
- 每个角色构建一个完整目录，目录内的 exe、动态库和资源必须一起交付，不能只复制 exe。
- 工位端不包含模型引擎。平台包含正式网页和构建时已安装的场景插件。训练、推理通过 `--engine` 构建含引擎的目录。
- Windows 现场机需要 Microsoft Visual C++ 2015–2022 x64 运行库；本次模型包构建已提示不能自动捆绑 `msvcp140.dll`。CUDA 执行还需要兼容显卡驱动。当前不能宣称是无需系统依赖的离线安装包。
- 当前插件随平台一起编译；新增插件需要重新构建平台。独立签名插件包、现场动态安装和升级不是本阶段已实现能力。
- 构建产物不包含用户图片、数据库、模型权重、现场配置、凭据或私钥。运行时继续用外部 `--config` 指定各服务独立数据目录。
- 构建参数、中间 C 文件、调试报告留在所属端 `var/build/`，**不能交付该目录**。通过文件检查的产物发布到所属端 `var/releases/<版本>/<角色>/`。

## 构建环境

Python 3.13，Nuitka 4.3.5；两端的 uv 锁文件包含独立 `build` 依赖组。先准备所需端的依赖；现有 GPU 开发环境只补充构建工具，避免重装或替换 CUDA 依赖：

```powershell
# 在 station/ 或 server/ 下执行；不会同步或卸载现有其他依赖
uv pip install --python .venv/Scripts/python.exe nuitka==4.3.5
```

新建环境可以使用各端锁文件安装相应运行依赖和 `build` 组。训练、推理构建环境须安装项目锁定的 engine 依赖。平台构建还需要 Node.js、pnpm 和网页依赖。默认自动寻找编译器；Windows 可显式选择 `--compiler msvc` 或 `--compiler zig`，Zig 首次使用可能联网下载工具。

## 构建命令

在 `station/`：

```powershell
uv run --no-sync python ../shared/tools/build_release.py --role station --version 0.1.0-pilot --compiler zig
```

在 `server/`：

```powershell
uv run --no-sync python ../shared/tools/build_release.py --role platform --version 0.1.0-pilot --compiler zig
```

以下是已停止的引擎全量编译试验命令，仅记录原试验方式；当前入口会拒绝执行：

```powershell
uv run --no-sync python ../shared/tools/build_release.py --role trainer --engine --version 0.1.0-pilot --compiler zig
uv run --no-sync python ../shared/tools/build_release.py --role inference --engine --version 0.1.0-pilot --compiler zig
```

`--jobs` 默认 4，限制同时编译任务数；已有发布目录不可覆盖。平台构建会先构建正式网页。未加 `--engine` 的训练/推理目录只能验证服务框架，不能用于模型验收。Linux 参数入口已预留，但须在 Linux 上重新构建和验收，Windows 产物不能跨系统运行。

构建结束会运行程序 `--help`，检查源码、字节码、调试符号、源码映射和常见私钥/凭据文件，再原子发布目录。公开 CA 证书可保留。`release.json` 记录角色、版本、依赖版本及文件 SHA-256；这只是清单，**不是数字签名或防篡改保证**。其中 `validation: executable-help-only` 不表示业务验收通过，`signed: false` 表示尚未签名。

## 实际运行验收

在 `server/` 指定实际编译产物，执行独立临时数据、动态端口的用例：

```powershell
$env:IVISTEK_COMPILED_PLATFORM='D:/releases/platform/ivistek-platform.exe'
$env:IVISTEK_COMPILED_STATION='D:/releases/station/ivistek-station.exe'
$env:IVISTEK_COMPILED_INFERENCE='D:/releases/inference/ivistek-inference.exe'
$env:IVISTEK_COMPILED_TRAINER='D:/releases/trainer/ivistek-trainer.exe'
$env:IVISTEK_TEST_WEIGHTS='D:/models/yolo26n.pt'
uv run --no-sync pytest tests/test_compiled_smoke.py -v
uv run --no-sync pytest tests/test_compiled_training.py -v
```

未指定的产物用例会跳过，不能计为验收通过。用例覆盖网页、插件发现与独立会话进程、工位注册、视频采集/编码/回传，以及真实模型上传、CPU/CUDA 推理和子进程退出。插件联调用固定 RPC 推理结果验证插件执行，不将其计为真实模型推理验收。训练用例通过 RPC 向编译后的训练服务上传数据和权重、提交任务、轮询队列并下载产物，验证一轮真实训练和固定/动态 ONNX 导出；还会用下载的模型执行推理，检查产物可用性。

验收清除 Python 环境路径，并在临时工作目录启动，用于发现对开发目录的依赖；这仍不等同于干净现场机器验收。

发布前还需验证真实训练、ONNX 导出、插件会话进程、RTSP 和现场通信；干净 Windows 机器上的显卡驱动与运行库；安装、升级、数据备份恢复和回退。后续再接入编译版安装器、代码签名、插件包签名及授权策略。界面不显示这些未完成能力为就绪。
