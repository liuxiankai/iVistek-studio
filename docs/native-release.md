# Windows 原生业务包发布

当前采用：自研业务包编译为 `.pyd`，第三方 Python/PyTorch/CUDA 依赖保留官方运行文件。服务端平台、训练、推理共用一份运行库，各自仍是独立进程，通过 RPC 通信。

这提高了业务代码的逆向成本，不代表无法逆向；官方库的 Python 源文件、Python 标准库和浏览器 JavaScript 可见是正常的。原生 EXE 在本进程加载包内 Python DLL，`launch.py` 只负责启动原生入口，不包含业务逻辑。现场运行不依赖开发目录、uv、pnpm、Node.js 或系统 Python。

## 构建

使用 Windows x64、Python 3.13。在对应端的环境补齐 `build` 依赖组，服务端安装锁定的 training/inference 引擎依赖。不要为了构建重置现有 CUDA 环境。

```powershell
# 在 server/ 下
uv run --no-sync python ../shared/tools/build_bundle.py --side server --engine --version 0.1.0 --compiler zig

```

产物在 `server/var/releases/<版本>/server/`。默认构建并发为 4，每个包完成后删除中间 C 文件；`--keep-build` 仅供排查问题使用。构建日志、编译报告和原生模块留在对应端 `var/build/<版本>/`，不交付。

构建同时生成原生 Windows x64 EXE 入口，优先使用 PATH 中或 Nuitka 已下载的 Zig，也支持 Visual Studio x64 开发者终端中的 `cl`。EXE 不封装或解压运行库，不启动额外的包装进程；各服务仍独立运行，训练子进程使用包内 Python。

验收后，在对应端使用下面的命令生成 ZIP 和 SHA-256 文件。压缩过程校验清单和 ZIP 完整性，不另外复制一份未压缩运行库：

```powershell
uv run --no-sync python ../shared/tools/archive_bundle.py var/releases/0.1.0/server
# 仅在重新验收尚未发布的试包后，可加 --replace；新 ZIP 完整校验通过才替换旧 ZIP。
```

构建会检查项目声明与已安装包元数据是否一致。若提示某个本地包元数据过期，仅重新安装该包，例如在 `server/` 执行 `uv pip install --python .venv/Scripts/python.exe --no-deps -e trainer`；不会因此替换 PyTorch。不要忽略元数据错误，否则可选依赖可能漏打包。

同一版本不允许覆盖，构建目录有互斥锁。第三方文件按所选运行依赖的安装记录收集，不复制开发环境、用户 `.pth`、私有配置或用户数据。最终目录先构建和校验，再同盘原子改名，失败不会留下外观完整的发布目录。

## 目录和启动

```text
server/
  iVistek-server.exe          服务端唯一启动入口
  launch.py                  无业务逻辑的启动引导
  app/                       原生业务模块及包元数据
  runtime/                   Python 与唯一一份第三方依赖
  web/                       正式网页
  config.example.toml         外部配置的示例，需按现场调整
  release.json               版本、依赖、文件校验和验收状态
```

必须整体复制对应端目录。不要只复制 EXE、`.pyd`、cmd 或 Python.exe，也不要重命名服务 EXE。同机服务端只需一份 runtime；分开部署到不同机器时，各机器仍需自己的运行库。EXE 是程序入口，不是安装向导或单文件全量包。

现场需 Microsoft Visual C++ 2015–2022 x64 运行库；GPU 模式还需兼容 CUDA 12.6 的 NVIDIA 驱动。尚未做干净现场机器验收，不能将开发机验证当作所有现场环境都可用。

首次双击 `iVistek-server.exe`，会在 EXE 旁创建 `config.toml`，默认将数据写到包内 `var/platform`、`var/trainer`、`var/inference`。启动器自动生成一次通信凭据并保存，之后重复启动和重启电脑均使用同一凭据。平台、训练、推理仍是独立进程，由同一个入口管理；网页就绪后自动打开浏览器。

正式部署建议将配置放到固定的外部目录，并将 `data_dir` 改为现场稳定的绝对目录，升级时继续使用原配置及数据目录。可从 `config.example.toml` 创建配置；显式指定的配置文件不存在时会报错，不会另建配置。首次试运行使用空目录，不直接接管现有数据。


## 启停与验收

使用 `iVistek-server.exe --config <配置文件> --no-browser` 启动指定配置，使用相同入口与配置加 `--stop` 停止。实际构建的 EXE 可通过 `IVISTEK_NATIVE_SERVER` 指定给 `server/tests/test_native_product.py`，验证重启、凭据复用与子进程退出。具体引擎需要使用真实模型运行验证。
