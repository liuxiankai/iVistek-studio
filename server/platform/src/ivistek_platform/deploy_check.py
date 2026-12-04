"""Report active platform work before a scheduled maintenance window."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from ivistek_runtime.installation.state import deployment, read

from .modules.projects.deletion import PROJECT_JOBS


def active_work(database: Path) -> list[str]:
    checks = [(table, f"state NOT IN {states}", label) for table, states, label in PROJECT_JOBS]
    checks.extend(
        [
            ("detection_sessions", "state IN ('loading','waiting','running')", "现场检测"),
            ("assistant_actions", "state='executing'", "助手操作"),
        ]
    )
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        return [
            label
            for table, condition, label in checks
            if db.execute(f"SELECT 1 FROM {table} WHERE {condition} LIMIT 1").fetchone()
        ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    root = parser.parse_args().root
    config = deployment(root, read(root))
    busy = active_work(config.nodes["platform"].data_dir / "platform.sqlite3")
    if busy:
        parser.exit(1, "仍在执行：" + "、".join(busy) + "。请待任务结束后发布。\n")


if __name__ == "__main__":
    main()
