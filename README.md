# iVistek Studio

iVistek Studio 用于管理机器视觉项目、标注图像、训练模型和复核验证结果。平台、训练和推理各自独立运行。用户通过网页加入工作空间，按项目角色协作。

## 项目、数据与模型

- 创建、搜索、编辑项目，归档和恢复；归档后只读。
- 类别使用英文/编号标识、中文说明和颜色；项目页与标注工作台均支持新增、编辑及删除未使用类别，内部 ID 保持稳定。
- 多图片选择或拖放导入、批次命名、上传进度和后台处理、取消批次。
- 视频上传与预览、按时间间隔和起止时间抽帧、抽帧任务恢复、来源视频及时间点追溯。
- 按内容去重，逐张记录损坏文件原因；后台队列在重启后恢复。
- 缩略图分页、文件名和批次筛选、原图预览、确认删除。
- 目标检测标注工作台：画框、移动缩放、类别切换、撤销重做、快捷键和自动保存；可用本项目已训练模型生成单图候选框，人工选择采纳后继续编辑和确认。
- 保存失败保留本地草稿、切图保存保护、修订冲突检测；标注状态及类别统计、异常小框筛选。
- 数据集版本快照、训练／验证／测试分组、继承基础版本的迭代、基础训练前检查和 YOLO 数据包导出。
- 基于数据集版本创建 YOLO 训练，查看轮次、验证指标和日志，取消任务；模型版本登记、权重下载及已有模型微调。训练引擎为可选依赖，见 [训练说明](docs/training.md)。

项目中可以对比两个模型在同一数据集上的验证结果，从误检或漏检回到原图复核。数据管理支持图片回收站、依赖查询与磁盘占用统计。[操作手册](docs/user-manual.md) · [验证与模型对比](docs/model-validation.md) · [存储管理](docs/storage-management.md)

项目模型可以为单图生成候选框，也可配置外部视觉服务进行样例辅助标注。全局助手支持项目查询和准备任务，候选标注由用户审核。[样例辅助标注](docs/ai-assisted-annotation.md) · [对话助手](docs/conversational-assistant.md)

## 本机开发

现场检测支持工作空间内共享检测模板和设备、组合项目模型、发布设备应用和上位机触发。设备安装、模板配置和触发协议见[现场检测](docs/field-inspection.md)。

安装 Python 3.13、uv、Node.js 和 pnpm 后，从仓库根目录启动服务。配置为 `deploy/server.toml`，启动器管理网页及三个后台进程。

```powershell
.\deploy\start.cmd
.\deploy\start.cmd --stop
```

Linux 使用 `bash deploy/start.sh` 和 `bash deploy/start.sh --stop`。浏览器访问 [本机工作台](http://127.0.0.1:5173)。开发网关使用 8100，三个服务默认使用 45101 至 45103。首次打开本机网页可创建所有者。启用本机模型引擎前，请按训练说明安装对应依赖。[部署与账号](docs/deployment.md) · [训练环境](docs/training.md)

## 工程目录

| 目录 | 职责 |
| --- | --- |
| `server/platform` | 网页 API、账号、项目、数据库、任务协调 |
| `server/trainer`、`server/inference` | 独立训练和推理服务 |
| `server/web` | React 与 TypeScript 网页，使用 pnpm |
| `server/plugins/inspection_rules` | 声明式判断、跨帧确认与依据 |
| `station` | 工控机采集、设备上报、发布接收和上位机接口 |
| `shared/protocols`、`shared/contracts` | RPC 定义及生成代码 |
| `shared/runtime`、`shared/tools` | 通信、配置、进程管理和构建 |
| `deploy` | 源码启动、部署和维护入口 |
| `server/tests`、`server/web/tests` | 后端与网页测试 |

服务端 Python 依赖由 `server/pyproject.toml` 和 `server/uv.lock` 管理。运行数据归各服务的数据目录所有。质量检查命令见 [开发规范](AGENTS.md)。

系统架构、备份恢复、Windows 原生交付与云端流水线各自有独立说明。[系统设计](docs/system-design.md) · [维护](docs/maintenance.md) · [原生发布](docs/native-release.md) · [云端 CI/CD](docs/cloud-release.md)
