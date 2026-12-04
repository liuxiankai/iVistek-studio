# 安装、运行、自启和版本回退

面向现场代码保护的新构建入口见 [Windows 原生业务包发布](native-release.md)。以下安装工具尚未接入编译产物，仍属于源码安装。

GitHub Actions 可预构建服务端网页，并在云主机用 Supervisor 管理服务。主机准备、发布与回退见 [云端 CI/CD](cloud-release.md)。

当前支持从源码安装：服务端、工位端分别拥有独立安装目录、锁定依赖和版本记录。服务端运行构建后的正式网页，不使用 Vite。正式运行不需要 Node.js、pnpm 或 uv 常驻；安装和升级需要 uv，服务端还需要 Node.js 与 pnpm，依赖未缓存时需要联网。

这是源码安装流程。默认网页仅监听本机，远程访问通过 HTTPS 反向代理提供团队登录，跨机器 RPC 必须配置双向 TLS。Windows 开机运行、Linux systemd 和现场多机验收需在目标环境完成。

## 首次安装

在完整源码目录执行，先安装对应端的开发依赖。Windows 示例：

```powershell
.\deploy\manage.cmd install --side server --config D:\Config\server.toml --root D:\iVistek\server --release 2026.11.05 --engine
.\deploy\manage.cmd install --side station --config D:\Config\station.toml --root D:\iVistek\station --release 2026.11.05
```

Linux 将入口换成 `bash deploy/manage.sh`，路径换成目标机器的路径，例如 `--root /opt/ivistek/server`。同机安装时两端仍使用各自目录和端口，不引入新的产品模式。

- `--root` 必须是不存在的新目录。安装失败保留现场，修复原因后换一个新目录重试。
- `--config` 是所选端的配置模板，服务身份和连接设置保留；所有本机 `data_dir` 改为安装目录下 `data/<角色>`。**不会迁移或复用开发数据**。
- 证书路径解析为原文件的绝对路径，不复制私钥。正式证书应放在稳定位置，允许运行账户读取。
- 安装前在终端设置配置指定的服务凭据环境变量，默认 `IVISTEK_RPC_TOKEN`，两端应一致。没有外部连接的服务端允许自动生成，保存于安装目录 `credentials.json`；安装工位时使用相同凭据。不要把凭据写入命令参数。
- 服务端 `--engine` 安装锁文件中的 CUDA 12.6 训练/推理依赖；工位不接受此参数。不加时仍可安装平台、连接外部计算服务，本机模型引擎保持未安装状态。GPU 驱动和实际模型效果另行验收。
- 安装会短暂启动本机服务验证，再停止。工位验证可能向配置中的平台注册，请填写正确的平台。成功只说明进程和网页可启动，不表示模型、摄像头或现场通信全部可用。

安装结果：

```text
安装目录/
  installation.json          活动版本、配置及回退信息
  credentials.json           服务凭据，须限制访问
  config/                    初始配置及恢复后生成的配置
  data/                      各服务独立的数据目录
  releases/<版本>/           版本源码、独立环境和正式网页
  python/                    安装自己的 Python，不依赖用户缓存
  backups/                   升级及回退前的数据备份
  logs/                      每服务 5 MiB 日志，最多保留 3 份旧日志
  control/                   启动入口、锁、维护记录和自启配置
```

发布快照排除开发数据、原虚拟环境、node_modules、测试产物、隐藏配置及证书文件。旧版本环境保留，升级不移动虚拟环境路径。不要移动安装目录或随意删除旧版：自启入口的基础解释器可能仍在首次安装版本中。

已有数据迁入应先完整备份，再把安装配置的数据目录指向另一组空目录，使用 [维护工具](maintenance.md) 恢复，保持服务身份一致。不能直接覆盖首次启动验证生成的数据库。

## 运行与停止

```powershell
.\deploy\manage.cmd run --root D:\iVistek\server
.\deploy\manage.cmd status --root D:\iVistek\server
.\deploy\manage.cmd stop --root D:\iVistek\server
```

`run` 前台运行，保持窗口打开。显示 `READY` 后访问配置中的 HTTP 地址，默认 `http://127.0.0.1:8100`。平台直接提供网页和接口，页面刷新正常，缺失 API 和静态文件返回 404。

脱离开发目录时用安装目录的稳定入口，解释器路径取首次安装版本：

```powershell
& D:\iVistek\server\releases\2026.11.05\server\.venv\Scripts\python.exe D:\iVistek\server\control\dispatch.py run
```

最后的 `run` 可换成 `status`、`stop`、`rollback` 或 `recover`。入口每次读取活动版本。Linux 解释器为对应版本的 `server/.venv/bin/python`；工位改为 `station/.venv/...`。

`status.running` 只代表管理进程占有运行锁，业务状态在网页查看。重复启动被拒绝；子服务异常退出时停止整组。停止先请求服务协作退出，超时才清理本次启动的子进程，不按端口结束其他程序。

## 开机自启

安装后 `control` 中已有 Windows 任务 XML 与 Linux systemd 文件。可重新生成：

```powershell
.\deploy\manage.cmd autostart --root D:\iVistek\server
```

Linux 可加 `--account vision` 指定已存在的运行账户，默认 `ivistek`。文件包含本机绝对路径，必须在目标机器生成，不能跨系统复制。工具只生成配置，不自动注册系统任务。

Windows 任务开机延迟 30 秒，以 SYSTEM 运行，无需保存登录密码。安装代码、数据、凭据和证书应限制为管理员与 SYSTEM 可修改，不能放在普通用户可写的共享目录中；文件继承所在目录的 Windows 权限。由管理员确认权限后注册：

```powershell
schtasks /Create /TN iVistek-server /XML D:\iVistek\server\control\windows-task.xml
schtasks /Run /TN iVistek-server
```

工位使用独立名称 `iVistek-station` 和工位 XML。不覆盖同名任务。故障最多自动重试 3 次，每次间隔 1 分钟。维护前禁用任务，再协作停止；完成后重新启用并启动：

```powershell
schtasks /Change /TN iVistek-server /Disable
.\deploy\manage.cmd stop --root D:\iVistek\server
# 完成维护后
schtasks /Change /TN iVistek-server /Enable
schtasks /Run /TN iVistek-server
```

Linux 先创建专用账户，使其能访问安装目录、证书和需要的 GPU/视频设备，再由管理员安装本机生成的服务文件：

```sh
sudo cp /opt/ivistek/server/control/ivistek-server.service /etc/systemd/system/ivistek-server.service
sudo systemctl daemon-reload
sudo systemctl enable --now ivistek-server
```

维护前执行 `sudo systemctl stop ivistek-server`，完成后执行 `sudo systemctl start ivistek-server`。异常会自动重试，5 分钟内最多 3 次；停止超时 45 秒后由系统清理剩余进程。目录归运行账户所有，`credentials.json` 必须仅账户可读写（0600），代码和凭据不授予其他账户写权限。

## 升级、回退及中断恢复

从**新版本完整源码目录**执行，保持安装位置，指定未使用的版本名称：

```powershell
.\deploy\manage.cmd upgrade --root D:\iVistek\server --release 2026.11.06
```

先准备新版本依赖与网页，失败不停止旧版。准备成功后进入维护状态，停止本安装进程、备份数据、启动新版验证。成功后切换活动版本并保持停止，由操作者启动或重新启用自启，不静默恢复现场检测。升级保留首次安装的引擎选择。

新版验证失败时停止新版，从升级前备份恢复到另一组数据目录，验证旧版并切回。失败现场保留，不让旧程序打开已经迁移的数据库。维护期间不要编辑配置或另外启动相同数据目录的服务。

回退最近一次成功升级：

```powershell
.\deploy\manage.cmd rollback --root D:\iVistek\server
```

回退同时恢复到**升级前的数据时间点**。升级后新增的标注、模型和记录不会出现在回退后的页面，但回退前另存完整备份，原目录也保留。当前是单步回退，回退成功后不提供反复切换。

断电、磁盘故障或强制退出可能留下 `control/maintenance` 和 `pending.json`，自动启动会拒绝继续。修复故障后执行：

```powershell
.\deploy\manage.cmd recover --root D:\iVistek\server
```

如果已开始新版验证，按维护记录恢复操作前的版本和数据；如果尚未开始数据变更，则解除维护状态。恢复失败继续保留记录，不手动删除标记强行启动。安装目录中的备份还应复制到其他存储，它不代替灾备。

流程管理单个服务端或工位端，不自动协调其他机器。现场升级先停检测，安排两端兼容版本，再分别验收连接、视频、模型和业务规则。
