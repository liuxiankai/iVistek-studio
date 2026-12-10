# 服务端配置与数据目录

平台数据库在 `platform/platform.sqlite3`，图片在 `platform/images`；已登记模型在 `platform/training/models`。官方预训练模型缓存位于 `trainer/pretrained`，原始训练输出位于 `trainer/jobs`。跨进程资源通过 RPC 传输，各服务只访问自己的目录。

## 开发启动

Windows 执行 `deploy\start.cmd`，Linux 执行 `bash deploy/start.sh`。使用相同入口加 `--stop` 停止。启动器读取 `deploy/server.toml`，对本机数据目录加锁并检查端口占用。

## 配置规则

- `nodes.<服务>`：声明本机进程，包括 `service_id`、`data_dir`、RPC `endpoint`，可指定监听 `bind`。
- `remotes.<服务>`：声明外部服务，仅包含身份和连接信息，没有 `data_dir`。
- `web`：平台 HTTP 监听设置。
- 路径相对各自配置文件解析；合并启动不会重新解释路径。同一角色不能在同一文件里同时声明为本机和外部服务。
- 平台需要训练及推理连接；可以是本机节点，也可以是外部连接。训练、推理进程也可分别独立启动。
- 同时传入多份配置时，不能重复声明本机服务；外部引用若对应本次启动的服务，身份、地址和凭据变量必须一致。

独立启动训练或推理前，在相关服务的启动环境中显式设置相同的 `IVISTEK_RPC_TOKEN`（32～512 位无空白 ASCII）。仅当全部依赖由同一启动器启动且都使用回环地址时，开发工具才可临时生成凭据。临时凭据不能用于另一个独立启动的进程组。

跨机器服务连接使用双向 TLS，配置双方证书、CA 和允许的对端身份。网页监听本机回环地址，可通过下述团队入口对外提供服务。

## 团队网页登录

1. 本机和云端部署都要求登录。首次在服务端本机打开回环地址，填写邮箱、密码并确认，即可成为默认工作空间的所有者。已有项目沿用原 ID、文件和历史引用。已初始化的平台直接显示登录页。
2. 无桌面的服务器可以在平台停止时从 `server/` 执行以下命令，按提示设置首个所有者的密码。公开域名仅提供登录和邀请入口，首个所有者应由服务端本机初始化。

   ```powershell
   uv run python -m ivistek_platform.modules.accounts --config ../deploy/server.toml --email admin@example.com
   ```

3. 本机开发使用原启动器和回环 HTTP。远程访问时，在配置的 `[web]` 中填写 `public_origin = "https://studio.example.com"` 并替换成实际域名。设置 `IVISTEK_WEB_DIR` 指向 `pnpm build` 生成的 `server/web/dist`，在同机反向代理上终止 TLS，保留原始 Host。以下 Caddy 配置使用平台 HTTP 端口。

   ```caddyfile
   studio.example.com {
       reverse_proxy 127.0.0.1:8100
   }
   ```

4. 所有者登录后可创建空间、指定管理员或转交所有权。“工作空间”管理空间成员、用量及最近操作。“项目设置 → 项目成员”可生成绑定邮箱、项目及角色的单次邀请，复制链接给受邀者。有效期七天，接受前可撤销。已有账号使用原密码接受，普通成员只看到明确分配的项目。移除成员后，新的数据请求按最新授权判定，已提交的训练仍归原项目。

默认工作空间的所有者同时负责整个平台。在默认空间内可管理整机存储和 AI 服务，也可使用全局助手。这些功能涉及整机资源与跨项目数据。转交默认空间所有权时，平台管理权限随之转交。其他工作空间的所有者管理各自空间内的项目、成员和用量。空间用量按图片原件和模型文件汇总，回收站图片仍计入。

空间所有者可创建空间、指定管理员和转交所有权。所有者与管理员可管理本空间的全部项目。普通空间成员按项目分配以下角色，同一账号在不同项目可有不同权限。

| 项目角色 | 可执行的操作 |
| --- | --- |
| 只读成员 | 查看项目图片、标注、数据版本、训练与验证结果 |
| 标注成员 | 包含只读权限，可编辑和保存图片标注 |
| 算法成员 | 包含标注权限，可导入图片、创建数据版本、提交和取消训练与验证、处理复核 |
| 项目负责人 | 包含算法权限，可管理项目成员与类别、归档或删除项目、批量清理图片、导出项目或数据集、下载权重和导出 ONNX |

运行开启 `IVISTEK_LIVE` 的网页联调用例时，使用独立测试数据目录，在对应的回环地址以测试所有者登录。将 Playwright 导出的登录状态文件路径设为 `IVISTEK_TEST_STORAGE_STATE`，将测试服务器地址设为 `IVISTEK_API_URL`。登录状态文件含会话凭据，应保存在仓库外，用完后删除。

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

两侧设置凭据后可分别执行 `uv run --no-sync python ../shared/tools/dev.py --config <配置绝对路径>`。也可在同一电脑用重复的 `--config` 参数组合启动。启动训练机器时不会启动平台，也不会读取平台数据目录。以上为开发启动入口。服务端独立源码安装、自启配置、升级与数据回退见 [安装说明](installation.md)；当前安装器要求服务端包含平台，单独训练/推理机器仍使用独立进程入口。离线安装包及实际多机器验收尚未交付。
