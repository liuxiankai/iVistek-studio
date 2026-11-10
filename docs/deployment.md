# 两端配置与数据目录

产品只有服务端和工位端。安装在同一台电脑只是部署位置相同，不引入新的运行模式。默认数据目录固定为：

```text
server/var/
  platform/          项目数据库、图片、训练记录和已登记模型
  trainer/           预训练权重、接收资源、训练任务及输出
  inference/         推理进程数据
  .launchers/        服务端启动控制
  verification/      隔离验收数据，不参与默认启动
  maintenance/       本机迁移备份及核验清单
station/var/
  station/           工位进程数据
  .launchers/        工位端启动控制
```

平台数据库在 `platform/platform.sqlite3`，图片在 `platform/images`；已登记模型在 `platform/training/models`。官方预训练模型缓存位于 `trainer/pretrained`，原始训练输出位于 `trainer/jobs`。跨进程资源通过 RPC 传输，各服务只访问自己的目录。

## 启动

Windows：

```powershell
.\deploy\start.cmd                 # 同时启动两端及网页
.\deploy\start.cmd --server        # 仅服务端及网页
.\deploy\start.cmd --station       # 仅工位端，不安装网页依赖
.\deploy\start.cmd --stop          # 停止两份默认配置对应的启动组
.\deploy\setup-station.cmd         # 打开工位首次接入设置，可检查连接、保存配置及启动工位
```

Linux 使用 `bash deploy/start.sh`，支持相同参数。分别停止时使用 `--server --stop` 或 `--station --stop`。如果服务原本在同一个启动组内，停止其中任一服务会停止该组；分别启动的两端互不连带停止。

工位设置入口在 Linux 使用 `bash deploy/setup-station.sh`。它读取工位配置并启动仅本机可访问的临时设置页，不启动服务端。设置页运行的工位通过页面“停止工位”或设置窗口 Ctrl+C 停止，不属于 `start --stop` 管理的启动组；两种入口之间仍通过实例锁防止重复运行。首次设置与凭据规则见 [工位接入](stations.md#首次接入)。

组合启动只是同时读取 `deploy/server.toml` 和 `deploy/station.toml`。子进程分别读取其所属配置，数据目录与单独启动完全相同。运行状态页面展示平台配置中的服务连接；工位通过主动注册出现在独立的“工位管理”页面，可配置视频源与预览，见 [工位说明](stations.md)。

启动器按每个服务的数据目录获取控制锁，组合启动与单独启动不能同时占用同一个服务。进程本身还有实例锁。不会通过查找端口强行关闭其他程序。

## 配置规则

- `nodes.<服务>`：声明本机进程，包括 `service_id`、`data_dir`、RPC `endpoint`，可指定监听 `bind`。
- `remotes.<服务>`：声明外部服务，仅包含身份和连接信息，没有 `data_dir`。
- `web`：平台 HTTP 监听设置，工位配置不需要填写。
- 路径相对各自配置文件解析；合并启动不会重新解释路径。同一角色不能在同一文件里同时声明为本机和外部服务。
- 平台需要训练及推理连接；可以是本机节点，也可以是外部连接。工位只连接平台。训练、推理进程也可分别独立启动。
- 同时传入多份配置时，不能重复声明本机服务；外部引用若对应本次启动的服务，身份、地址和凭据变量必须一致。

分别启动服务端、工位端前，在两个启动环境中显式设置相同的 `IVISTEK_RPC_TOKEN`（32～512 位无空白 ASCII）。仅当全部依赖由同一启动器启动且都使用回环地址时，开发工具才可临时生成凭据。临时凭据不能用于另一个独立启动的进程组。

跨机器连接必须使用双向 TLS，配置双方证书、CA 和允许的对端身份；已有认证规则不因去掉部署模式而放宽。网页仍只监听回环地址，远程用户认证与 HTTPS 尚未接入。

## 将训练进程单独部署

把服务端配置中的 `nodes.trainer` 改为 `remotes.trainer`，删除其 `data_dir`、`bind` 和 `allowed_peers`，保留训练服务身份及连接设置。训练机器配置自己的 `nodes.trainer`、本机数据目录、监听和证书。实际跨机器部署时双方填写可达地址与双向 TLS。

同机验证可使用两份独立配置：

```toml
# 平台侧：此段替代 nodes.trainer，其余平台和推理节点保持原配置
[remotes.trainer]
service_id = "trainer-local"
[remotes.trainer.endpoint]
address = "127.0.0.1:45102"
```

```toml
# 训练侧：例如保存为 deploy/trainer.toml
[nodes.trainer]
service_id = "trainer-local"
data_dir = "../server/var/trainer"
[nodes.trainer.endpoint]
address = "127.0.0.1:45102"
```

两侧设置凭据后可分别执行 `uv run --no-sync python ../shared/tools/dev.py --config <配置绝对路径>`。也可在同一电脑用重复的 `--config` 参数组合启动。启动训练机器时不会启动平台，也不会读取平台数据目录。以上为开发启动入口。服务端和工位端独立源码安装、自启配置、升级与数据回退见 [安装说明](installation.md)；当前安装器要求服务端包含平台，单独训练/推理机器仍使用独立进程入口。离线安装包及实际多机器验收尚未交付。

## 本次数据迁移

日常维护使用 `deploy/maintain.cmd`（Linux：`bash deploy/maintain.sh`）。已经支持按所选本机配置进行启动检查、离线数据备份、校验和向空目录恢复；与部署位置无关。具体范围、停止步骤、恢复配置和凭据保管见 [备份恢复](maintenance.md)。下面记录的是此前一次目录迁移，不代替日常备份。

2026-11-05 将本机旧目录下的服务数据迁到固定目录。迁移前保存完整备份，迁移后核对文件 SHA-256、数据库完整性、外键和业务记录数量。2 个项目、42 张图片、1 份标注保持不变；当时没有数据集版本、训练任务和已登记模型。备份和核验清单在 `server/var/maintenance/data-layout-20261105-093000/`。旧启动控制文件也保存在该备份目录，不再参与运行。

程序不再接受旧的模式字段或旧配置文件。其他电脑使用自己的历史数据时，应先停止服务、备份数据，并明确迁移到新目录或将 `data_dir` 指向原有数据；不要直接启动一个空目录后误以为原项目丢失。
