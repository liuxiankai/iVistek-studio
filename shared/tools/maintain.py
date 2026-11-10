"""Cross-platform CLI for preflight and offline data backup/restore."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from ivistek_runtime.config import compose, load
from ivistek_runtime.maintenance import MaintenanceError, backup, restore, verify
from ivistek_runtime.maintenance.backup import plan_restore
from ivistek_runtime.maintenance.preflight import Check, check

ROOT = Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="iVistek Studio 启动检查与离线备份恢复（不会自动停服务）"
    )
    parser.add_argument("action", choices=("check", "backup", "verify", "plan", "restore"))
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--server", action="store_true", help="服务端本机数据")
    selection.add_argument("--station", action="store_true", help="工位端本机数据")
    parser.add_argument("--config", type=Path, action="append", help="自定义本机配置，可重复指定")
    parser.add_argument("--destination", type=Path, help="新备份目录；不覆盖旧备份")
    parser.add_argument("--source", type=Path, help="需要验证或恢复的备份目录")
    parser.add_argument("--connections", action="store_true", help="检查外部服务的认证健康连接")
    parser.add_argument("--json", action="store_true", help="输出可供脚本读取的 JSON")
    args = parser.parse_args(argv)
    if args.config and (args.server or args.station):
        parser.error("--config 不能与 --server/--station 同时使用")
    if args.action == "backup" and not args.destination:
        parser.error("backup 需要 --destination")
    if args.action in {"verify", "plan", "restore"} and not args.source:
        parser.error(f"{args.action} 需要 --source")
    checks: list[Check] = []
    try:
        if args.action == "verify":
            manifest = verify(args.source)
            result: dict[str, object] = {
                "action": "verify",
                "ok": True,
                "services": manifest.services,
                "files": len(manifest.files),
                "bytes": sum(item.size for item in manifest.files),
            }
        else:
            paths = args.config or (
                [ROOT / "deploy/server.toml"]
                if args.server
                else [ROOT / "deploy/station.toml"]
                if args.station
                else [ROOT / "deploy/server.toml", ROOT / "deploy/station.toml"]
            )
            config = compose([load(path) for path in paths])
            if args.action == "check":
                checks = check(config, ROOT, connections=args.connections)
                result = {
                    "action": "check",
                    "ok": not any(item.state == "fail" for item in checks),
                    "checks": [item.json() for item in checks],
                }
            elif args.action == "plan":
                manifest = plan_restore(config, args.source)
                targets = [
                    {
                        "role": role,
                        "service_id": node.service_id,
                        "directory": str(node.data_dir),
                        "empty": True,
                    }
                    for role, node in config.nodes.items()
                ]
                result = {
                    "action": "plan",
                    "ok": True,
                    "identities_match": True,
                    "targets": targets,
                    "message": "仅核验备份和展示恢复目标，未写入数据；恢复时会再次检查目录及服务锁。",
                }
            else:
                manifest = (
                    backup(config, args.destination)
                    if args.action == "backup"
                    else restore(config, args.source)
                )
                result = {
                    "action": args.action,
                    "ok": True,
                    "services": manifest.services,
                    "files": len(manifest.files),
                    "bytes": sum(item.size for item in manifest.files),
                    "directory": str(args.destination.resolve())
                    if args.action == "backup"
                    else {role: str(node.data_dir) for role, node in config.nodes.items()},
                }
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.action == "check":
            for item in checks:
                print(
                    f"[{ {'pass': '通过', 'fail': '未通过', 'notice': '提示'}[item.state] }] {item.name}：{item.message}"
                )
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    except (MaintenanceError, ValueError, OSError, sqlite3.Error, RuntimeError) as error:
        reason = (
            str(error)
            if isinstance(error, MaintenanceError)
            else "维护未完成，请检查配置、目录权限、磁盘空间和备份文件；原始异常内容未输出。"
        )
        if args.json:
            print(
                json.dumps(
                    {"action": args.action, "ok": False, "message": reason}, ensure_ascii=False
                )
            )
        else:
            print(f"维护未完成：{reason}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
