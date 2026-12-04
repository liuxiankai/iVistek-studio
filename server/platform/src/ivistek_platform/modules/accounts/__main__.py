import argparse
from getpass import getpass
from pathlib import Path

from filelock import FileLock, Timeout
from ivistek_runtime.config import load
from pydantic import SecretStr, ValidationError

from ...infrastructure.database import Database
from ..projects.models import BusinessError
from .service import Accounts, Credentials


def main() -> None:
    parser = argparse.ArgumentParser(description="在服务端认领默认工作空间")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    config = load(args.config)
    if "platform" not in config.nodes:
        parser.exit(2, "请使用包含平台节点的服务端配置。\n")
    password = getpass("所有者密码（至少 10 个字符）：")
    if password != getpass("再次输入密码："):
        parser.exit(2, "两次输入的密码不同。\n")
    try:
        values = Credentials(email=args.email, password=SecretStr(password))
        db = Database(config.nodes["platform"].data_dir / "platform.sqlite3")
        db.path.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(db.path.parent / ".instance.lock", timeout=0):
            db.migrate()
            Accounts(db).claim(values)
    except Timeout:
        parser.exit(2, "请先停止使用该数据目录的平台服务，再认领工作空间。\n")
    except ValidationError:
        parser.exit(2, "请检查邮箱和密码长度。\n")
    except BusinessError as error:
        parser.exit(2, error.message + "\n")
    print("默认工作空间已认领，可使用此邮箱登录。")


if __name__ == "__main__":
    main()
