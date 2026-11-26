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
  iVistek-server.exe          服务端唯一启动入口
  launch.py                  无业务逻辑的启动引导
  app/                       原生业务模块及插件元数据
  runtime/                   Python 与唯一一份第三方依赖
  web/                       正式网页
  config.example.toml         外部配置的示例，需按现场调整
  release.json               版本、依赖、文件校验和验收状态
station/
  iVistek-station.exe         工位端唯一启动入口
  launch.py / app/ / runtime/ / release.json
```

必须整体复制对应端目录。不要只复制 EXE、`.pyd`、cmd 或 Python.exe，也不要重命名服务 EXE。同机服务端只需一份 runtime；分开部署到不同机器时，各机器仍需自己的运行库。EXE 是程序入口，不是安装向导或单文件全量包。

现场需 Microsoft Visual C++ 2015–2022 x64 运行库；GPU 模式还需兼容 CUDA 12.6 的 NVIDIA 驱动。尚未做干净现场机器验收，不能将开发机验证当作所有现场环境都可用。

首次双击 `iVistek-server.exe`，会在 EXE 旁创建 `config.toml`，默认将数据写到包内 `var/platform`、`var/trainer`、`var/inference`。启动器自动生成一次通信凭据并保存，之后重复启动和重启电脑均使用同一凭据。平台、训练、推理仍是独立进程，由同一个入口管理；网页就绪后自动打开浏览器。

正式部署建议将配置放到固定的外部目录，并将 `data_dir` 改为现场稳定的绝对目录，升级时继续使用原配置及数据目录。可从 `config.example.toml` 创建配置；显式指定的配置文件不存在时会报错，不会另建配置。首次试运行使用空目录，不直接接管现有数据。各工位默认生成唯一身份。

### 工位首次连接

双击 `iVistek-station.exe`，未配对时会打开本机连接页，不再因未提供配对文件而直接退出：

1. 同机部署：先启动新版服务端，选择“连接本机平台”，点击“连接并启动”。自动连接限同一系统账户、回环地址、非 TLS 的平台；默认平台地址是 `127.0.0.1:45101`。非默认地址可使用配对码方式填写。
2. 分开部署：服务端网页进入“工位管理 → 接入工位 → 生成配对码”，工位选择“使用配对码”，填写平台连接地址、平台编号和配对码。跨电脑仍须配置双向 TLS 证书、服务端监听和允许的工位身份；工位编号必须对应证书身份。
3. 连接验证成功后保存配置和本机受保护凭据，自动交给启动器运行。到平台确认工位在线后配置视频源。配对成功不等于摄像头或检测应用已配置。

配对码有效期 5 分钟，单次使用，重新生成会替换旧码；连续 10 次无效尝试后需要重新生成。测试连接也会兑换配对码，但同一设置页面可以接着点击“连接并启动”，无需再次配对。关闭设置进程后未保存的配对结果会丢弃。远程证书校验不会被配对码绕过。

后续直接双击 EXE 即可。需要修改连接时，停止当前工位，再双击包内“工位连接设置.cmd”；也可使用 `iVistek-station.exe --setup`。无浏览器环境使用 `--setup --no-browser`，在本机打开启动窗口给出的地址。已有连接启动失败时，普通交互启动会重新打开设置并提示错误；`--no-browser` 的自动化启动保持失败退出。

设置页仅监听本机、每次启动具有独立访问凭据；RPC 密钥不返回浏览器、不写入浏览器存储。自动发现信息保存在当前账户的本地应用数据 `iVistek/local-connections` 中，Windows 使用 DPAPI 保护，正常停止平台时移除。只有连接并健康验证通过后才保存到工位数据目录。

配对文件保留为高级部署方式。指定外部配置启动、导出配对文件和停止服务的示例：

```powershell
# 服务端只需一个入口；如果配置是包内自动生成的 config.toml，可省略 --config
.\iVistek-server.exe --config D:\iVistek\config\server.toml

# 可在服务端运行时，另开终端导出工位配对文件（不会输出密钥内容）
.\iVistek-server.exe --config D:\iVistek\config\server.toml --export-pairing D:\iVistek\station.pairing.json

# 工位目录内首次启动：导入服务端提供的配对文件
.\iVistek-station.exe --pairing-file D:\iVistek\station.pairing.json

# 配对成功后，工位可直接双击，或执行
.\iVistek-station.exe

# 正常停止对应配置启动的整组服务
.\iVistek-server.exe --config D:\iVistek\config\server.toml --stop
.\iVistek-station.exe --stop
```

配对文件包含通信凭据，应通过可信方式交给工位，不能提交 Git、放进发布包或公开分享。配对文件只传递平台身份和凭据，不包含现场地址或证书。工位在同机时可用默认连接地址；跨机器时先在工位 `config.toml` 中配置服务端地址、身份和双向 TLS 证书，并在服务端配置对应监听和允许的证书身份。配对不会绕过 TLS，也不会自动注册证书。

本机凭据、启动控制和轮转日志保存在主服务数据目录的 `.launcher/` 下（服务端为平台数据目录，工位端为工位数据目录）。Windows 凭据文件使用 DPAPI 加密，绑定当前 Windows 账户；更换账户或机器时，需要妥善迁移配对凭据，不能直接复制加密文件冒充可用。已有凭据文件损坏或配对不一致时会报错，不会静默重新生成。首次运行如已有有效的凭据环境变量，会保存该值，以支持既有配置；已有本机凭据后，以本机文件为准。

服务端配置了远程训练/推理时，不自动生成可能与远端不一致的密钥，首次部署应预先提供一致的凭据。正常整机部署及工位配对后不需要每次设置环境变量。启动检查包括端口、数据目录、运行库、证书以及远端认证。启动检查通过仅代表进程与连接可用，不代表模型精度或现场性能验收完成。

用 Ctrl+C 或 `--stop` 正常停止；启动器会先请求服务正常退出，再处理超时的自有进程。Windows 下直接关闭控制台或启动器异常退出，会通过作业对象终止其子进程，避免残留训练/采集进程；正在训练时优先正常停止。重复启动会提示已运行，不会停止其他实例。任何一个子服务异常退出会停止本次启动的其他服务，并保留日志。网页默认 `http://127.0.0.1:8100`，仍仅允许本机访问。后台使用可加 `--no-browser`。

当前 `deploy/manage.cmd` 的安装、升级和自启流程仍是源码版，**不能直接管理这种原生目录**。自动安装器、版本切换、代码签名及独立签名插件包需要后续接入。当前插件随平台编译，添加或修改插件后需重建平台业务包。

## 验收

在开发机 `server/` 中运行（路径换成实际产物）：

```powershell
$env:IVISTEK_NATIVE_SERVER='D:/release/server/iVistek-server.exe'
$env:IVISTEK_NATIVE_STATION='D:/release/station/iVistek-station.exe'
uv run --no-sync pytest tests/test_native_product.py -v

# 底层服务业务验收使用包内 launch.py 入口，无需交付单独的服务 EXE
$env:IVISTEK_COMPILED_PLATFORM='D:/release/server/launch.py'
$env:IVISTEK_COMPILED_INFERENCE='D:/release/server/launch.py'
$env:IVISTEK_COMPILED_TRAINER='D:/release/server/launch.py'
$env:IVISTEK_COMPILED_STATION='D:/release/station/launch.py'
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

2026-11-10，`native-pilot-02` 改为服务端、工位端两个统一入口，替代上一试包的四个手动服务入口。已验证持久凭据、Windows 加密存储、配对文件校验、工位重新启动、重复启动拦截、部分启动失败清理、启动期间停止、子服务异常退出及强制关闭入口后的子进程回收；同时通过原生包的网页、视频、CPU/CUDA 推理、GPU 训练和 ONNX 业务验证。源码后端回归为 495 项通过、13 项按条件跳过，另有本轮新增失败路径与实际 EXE 验证；不将跳过项视为通过。当前仍不包含安装向导、系统自启接入、代码签名、干净机器和完全离线验收。
