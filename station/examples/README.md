# 现场通信接入示例

这两个示例使用平台通用现场协议，不包含型号、面次、零件覆盖或场景规则。先按 [现场通信配置](../../docs/field-communication.md) 设置工位视频源、检测应用指令码、TCP 与数字孪生端口，并启动两端服务。示例不会自动创建工位或应用。

## 上位机 TCP

在 `station` 目录执行，先将现场通信凭据放入环境变量。这里的凭据是「工位管理 → 现场通信」保存的凭据，不是 RPC 凭据；示例不会打印它。

PowerShell：

```powershell
$env:IVISTEK_FIELD_TOKEN = '替换为现场通信凭据'
uv run --no-sync python -X utf8 examples/controller_client.py start --station-id station-01 --request-id 8e57e8b1-4a41-4e45-97d7-4f2ee774e640 --code LINE_A --product-id TEST-001
uv run --no-sync python -X utf8 examples/controller_client.py status --station-id station-01 --request-id 8e57e8b1-4a41-4e45-97d7-4f2ee774e640
uv run --no-sync python -X utf8 examples/controller_client.py subscribe --station-id station-01 --request-id 8e57e8b1-4a41-4e45-97d7-4f2ee774e640 --seconds 30
uv run --no-sync python -X utf8 examples/controller_client.py stop --station-id station-01 --request-id 8e57e8b1-4a41-4e45-97d7-4f2ee774e640
```

Linux 用 `export IVISTEK_FIELD_TOKEN='替换为现场通信凭据'` 设置凭据，其他命令相同。运行前安装工位锁定依赖，安装步骤见 [安装说明](../../docs/installation.md)；已配置的 GPU 环境请按现有依赖方案维护。

将 `station-01`、`LINE_A` 换为实际工位编号与应用指令码。每轮新检测生成新的 UUID，并在上位机保存；通信失败时通过原 UUID 查询或重试，示例不自动重发启动。多方案应用可传 `--inspection-item appearance --attributes '{"product_type":"B"}'`；仅启动携带这些字段。各命令输出 JSON，`start` 读取首个快照即退出，检测继续；持续观察使用 `subscribe`，正常观察期限到达后断开不会停止检测。

TCP 示例及时消费推送，长时间没有变化时查询原请求；收到终态或错误结束。启动返回 `loading` 只表示接受请求，实际模型加载可能随后失败。不要仅凭 `valid` 或 `terminal` 判断合格，应读取 `judgment.scope` 与 `judgment.outcome`。

跨电脑连接追加 `--host <工位地址> --port <端口> --ca <CA文件> --certificate <客户端证书> --key <客户端私钥>`。工位 TLS 启用后，回环连接也须携带证书参数；不支持跳过证书验证。

## 数字孪生画面

用现代浏览器打开同目录 `twin-viewer.html`，填写工位 WebSocket 地址、工位编号、上位机已经启动的请求 UUID 和现场凭据，点击「连接并订阅」。无需安装前端依赖。凭据只留在页面内存，不写本地存储；关闭页面后清除。

示例读取配对 JPEG、叠加检测框，显示类别数量及当前/最终判定。停止、替换、错误和过期时清空实时显示；连接中断后按 1～10 秒间隔重连原请求，不启动新检测。新产品需要明确输入新请求编号；客户端不猜测当前产品。此页面是接入参考，不是厂家数字孪生业务界面。

跨电脑使用 `wss://<工位地址>:<端口>`，浏览器需安装可信 CA 及客户端证书；证书须匹配工位地址。网页嵌入时遵守浏览器安全上下文与站点内容安全策略，HTTPS 页面使用 WSS。本地文件示例本身不持有或读取私钥文件。

该通道提供最高约 2 次/秒的检测帧，不是流畅原始视频。图像和检测结果共用一条消息，接收端使用请求/工位/会话/帧号校验，不能用独立视频的当前帧直接套用这里的旧检测框。消息格式、期限与资源限制见 [完整协议](../../docs/field-communication.md)。

## 平台内验证

进入「工位管理 → 联调与诊断」，选择「数字孪生 WebSocket（只读）」并开启「验证画面接收」，查询或订阅原请求。工位接收并解码第一条快照中的图像后，只保留帧号和字节数摘要。没有新鲜画面时明确提示无画面，此操作不启动检测，也不会持续显示视频。对外网络与实际设备仍需用上述客户端或厂家程序联调。
