# 单进程编译包

平台、训练、推理可以分别构建。Windows 原生服务端打包使用 [原生业务包发布](native-release.md)。源码安装和云端发布见 [安装说明](installation.md)。

## 构建环境

Python 3.13，Nuitka 4.3.5；服务端 uv 锁文件包含 `build` 依赖组。先准备所需端的依赖；现有 GPU 开发环境只补充构建工具，避免重装或替换 CUDA 依赖：

```powershell
# 在 server/ 下执行；不会同步或卸载现有其他依赖
uv pip install --python .venv/Scripts/python.exe nuitka==4.3.5
```

新建环境可以使用各端锁文件安装相应运行依赖和 `build` 组。训练、推理构建环境须安装项目锁定的 engine 依赖。平台构建还需要 Node.js、pnpm 和网页依赖。默认自动寻找编译器；Windows 可显式选择 `--compiler msvc` 或 `--compiler zig`，Zig 首次使用可能联网下载工具。

## 构建命令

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
$env:IVISTEK_COMPILED_INFERENCE='D:/releases/inference/ivistek-inference.exe'
$env:IVISTEK_COMPILED_TRAINER='D:/releases/trainer/ivistek-trainer.exe'
$env:IVISTEK_TEST_WEIGHTS='D:/models/yolo26n.pt'
uv run --no-sync pytest tests/test_compiled_smoke.py -v
uv run --no-sync pytest tests/test_compiled_training.py -v
```

未指定产物的用例会跳过。平台用例检查项目 API 和网页路由；推理测试验证 CPU/CUDA 模型调用；训练测试通过 RPC 提交任务并下载模型及导出结果。

验收清除 Python 环境路径，并在临时工作目录启动，用于发现对开发目录的依赖；这仍不等同于干净现场机器验收。
