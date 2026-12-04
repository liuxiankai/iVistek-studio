"""Install and manage one product side. No implicit OS service registration."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from filelock import FileLock, Timeout
from ivistek_runtime.installation import autostart, manager, supervisor
from ivistek_runtime.installation.state import read
from ivistek_runtime.maintenance.backup import absolute
from ivistek_runtime.maintenance.models import MaintenanceError

ROOT = Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="iVistek 服务端/工位端安装、运行、升级与回滚")
    parser.add_argument(
        "action",
        choices=("install", "run", "stop", "status", "upgrade", "rollback", "recover", "autostart"),
    )
    parser.add_argument("--root", type=Path, required=True, help="独立安装目录")
    parser.add_argument("--side", choices=("server", "station"))
    parser.add_argument("--config", type=Path, help="首次安装的配置模板；数据写入安装目录")
    parser.add_argument("--release", help="新版本名称；不覆盖已有版本")
    parser.add_argument(
        "--prebuilt-web", action="store_true", help="使用发布包内已构建的服务端网页"
    )
    parser.add_argument(
        "--engine", action="store_true", help="服务端安装锁定的训练/推理引擎（CUDA 12.6）"
    )
    parser.add_argument("--account", default="ivistek", help="生成 Linux 自启配置的运行账户")
    args = parser.parse_args(argv)
    if args.prebuilt_web and (args.action not in {"install", "upgrade"} or args.side == "station"):
        parser.error("--prebuilt-web 仅用于服务端安装或升级")
    if args.action == "install" and not (args.side and args.config and args.release):
        parser.error("install 需要 --side、--config 和 --release")
    if args.action == "upgrade" and not args.release:
        parser.error("upgrade 需要 --release")
    if args.action != "install" and (args.side or args.config or args.engine):
        parser.error("--side、--config、--engine 仅用于首次安装")
    try:
        root = absolute(args.root)
        if args.action == "install":
            state = manager.install(
                ROOT,
                root,
                args.side,
                args.release,
                args.config,
                engine=args.engine,
                prebuilt_web=args.prebuilt_web,
            )
            autostart.generate(root, args.account)
            result: object = state.model_dump()
        elif args.action == "run":
            return supervisor.run(root)
        elif args.action == "stop":
            read(root)
            supervisor.request_stop(root)
            result = {"stopped": True}
        elif args.action == "status":
            state = read(root)
            result = {
                "side": state.side,
                "release": state.active,
                "config": str(root / state.config),
                "running": supervisor.running(root),
                "maintenance": (root / "control/maintenance").exists(),
                "previous": state.previous,
                "logs": str(root / "logs"),
            }
        elif args.action == "upgrade":
            result = manager.upgrade(
                ROOT, root, args.release, prebuilt_web=args.prebuilt_web
            ).model_dump()
        elif args.action == "rollback":
            result = manager.rollback(root).model_dump()
        elif args.action == "recover":
            with FileLock(root / "control/operation.lock", timeout=0):
                supervisor.request_stop(root)
                result = manager.recover(root).model_dump()
        else:
            with FileLock(root / "control/operation.lock", timeout=0):
                result = autostart.generate(root, args.account)
        print(json.dumps({"ok": True, "result": result}, ensure_ascii=False, indent=2))
        return 0
    except (
        MaintenanceError,
        ValueError,
        OSError,
        RuntimeError,
        Timeout,
        subprocess.SubprocessError,
    ) as error:
        reason = (
            str(error)
            if isinstance(error, MaintenanceError)
            else (
                "安装被占用或操作失败，请检查配置、权限、依赖安装输出和 logs；未输出原始配置或凭据。"
            )
        )
        print(f"操作未完成：{reason}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
