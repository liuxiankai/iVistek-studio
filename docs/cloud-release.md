# 用 GitHub Actions 发布服务端

提交到 `main` 后，`Quality` 在 Windows 和 Linux 检查后端，在 Linux 构建网页并运行浏览器测试。Linux 使用构建出的包在临时目录演练安装、重复发布、升级和数据回退。成功的主分支运行提供 `server-<提交 SHA>` 制品，保留 14 天。PR 可以验证同一流程。当前主分支提交通过整套检查后自动发布，也可手动选择成功的运行重新发布。

## 首次准备云主机

1. 选定一个在容器重建后仍可用的持久挂载。安装目录、版本、数据、备份、凭据都放在该卷，预留升级前完整备份和回退副本的空间。另行备份到独立存储。示例使用 `/srv/ivistek/studio`，其父目录应归部署账户所有，首次执行前 `studio` 本身须尚未创建。
2. 建立专用非 root 部署账户，用单独的 SSH 密钥登录。安装 Bash、flock、tar、sha256sum、系统 Python 3、Supervisor 4 和 uv（当前 CI 为 0.10.9）。确保账户在非交互 SSH 会话中可以执行 uv，能够获取 Python 3.13、锁定的依赖，并具备 OpenCV 所需的系统库。首次云安装不带可选 GPU 引擎，后续升级沿用已安装的引擎选项。
3. 以部署账户创建私有配置目录。从已审查的源码或解压后的服务端包执行以下命令，替换示例路径。

   ```sh
   umask 077
   settings="$HOME/.config/ivistek-deploy"
   mkdir -p "$settings"
   printf '%s\n' /srv/ivistek/studio > "$settings/install-root"
   cp deploy/server.toml deploy/supervisord.conf "$settings/"
   ```

4. 本项目使用 `ivistek-studio.com`。在这份 `server.toml` 的 `[web]` 表填写 `public_origin = "https://ivistek-studio.com"`，保留回环监听。用同机 HTTPS 反向代理转发到平台，保留请求 Host，关闭对入口 HTML 的长期缓存及内容改写。配置示例见[团队网页登录](deployment.md#团队网页登录)。
5. 用部署账户执行 `supervisord -c "$settings/supervisord.conf"`，通过 `supervisorctl -c "$settings/supervisord.conf" status ivistek-server` 核对首次安装前显示 `STOPPED`。模板使用私有 Unix socket。容器要在启动时以同一账户拉起此 Supervisor，并保留配置和 SSH 公钥。首次安装成功后可把 `autostart` 改为 `true` 并在维护窗口重载程序配置，验证容器重启后能自动恢复。

## 设置 GitHub 并发布

在仓库 Settings → Environments 新建 `production`，限制部署分支为 `main`。填入下列环境变量和 secrets。

| 名称 | 类型 | 值 |
| --- | --- | --- |
| `DEPLOY_HOST`、`DEPLOY_PORT`、`DEPLOY_USER` | Variables | SSH 主机、端口、部署账户 |
| `PUBLIC_ORIGIN` | Variable | 与服务端配置相同的 HTTPS 来源，末尾不带斜杠 |
| `DEPLOY_SSH_KEY` | Secret | 专用部署私钥，公钥预先安装在部署账户下 |
| `DEPLOY_KNOWN_HOSTS` | Secret | 已通过云控制台指纹核实的 OpenSSH known_hosts 条目，非默认端口使用 `[主机]:端口` |

1. 安排维护窗口，让用户和工位暂停提交新任务并等待在途工作完成。升级脚本只读检查当前平台的活动任务，从检查到停止服务仍有时间间隔。
2. 将拟发布版本合入 `main`。在 Actions → Quality 查看检查结果，在 Deploy server 查看自动发布结果。发布验证制品、提交 SHA 和 SSH 主机密钥。Supervisor 接管后，Actions 从公网核对首页与制品一致、匿名会话禁止在线认领、匿名项目接口返回 401。
3. 如需重试，打开成功的 Quality 运行，从 URL 的 `/actions/runs/` 后复制运行编号。在 Actions → Deploy server → Run workflow 选择 `main` 并填入编号。
4. 首次安装成功后，在主机上认领默认空间。以下命令使用当前活动版本和配置，以部署账户在交互终端执行。密码由终端提示输入。

   ```sh
   settings="$HOME/.config/ivistek-deploy"
   root=$(cat "$settings/install-root")
   active=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["active"])' "$root/installation.json")
   config=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["config"])' "$root/installation.json")
   supervisorctl -c "$settings/supervisord.conf" stop ivistek-server
   "$root/releases/$active/server/.venv/bin/python" -m ivistek_platform.modules.accounts --config "$root/$config" --email admin@example.com
   supervisorctl -c "$settings/supervisord.conf" start ivistek-server
   ```

## 发布失败和回退

同一个已激活的提交可重复发布，脚本会确认服务已启动。此前已回退或准备失败的提交使用新的版本目录重试。若首次安装中断，应先检查并保留安装现场，再选新的空位置重试。

升级先构建新环境，再停止旧服务并备份数据。候选服务启动验收失败时，安装器尝试恢复升级前的程序和数据。若留下维护标记，先检查 `logs/`、磁盘与备份，再按[中断恢复说明](installation.md#升级回退及中断恢复)执行 `recover`。公网验收失败时发布任务会标红，先检查反向代理、域名和服务日志，避免一次网络故障触发数据回退。

需要主动回退时，暂停新写入和检测，确认可以回到升级前的数据时间点。在主机使用部署账户执行以下命令。回退前的数据另存于安装目录的备份中。

```sh
settings="$HOME/.config/ivistek-deploy"
root=$(cat "$settings/install-root")
supervisorctl -c "$settings/supervisord.conf" stop ivistek-server
python3 "$root/control/dispatch.py" rollback &&
    supervisorctl -c "$settings/supervisord.conf" start ivistek-server
```
