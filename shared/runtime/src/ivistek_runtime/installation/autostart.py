"""Generate reviewable native autostart definitions; never register them implicitly."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from ..maintenance.models import MaintenanceError
from .state import python, read

DISPATCH = '''"""Stable dispatcher: select the active release on every start."""
import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
state = json.loads((root / "installation.json").read_text(encoding="utf-8"))
version, side = state["active"], state["side"]
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", version) or side not in {"server", "station"}:
    raise SystemExit("Invalid installation state")
release = root / "releases" / version
python = release / side / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
script = release / "shared/tools/deploy.py"
command = [str(python), str(script), *sys.argv[1:], "--root", str(root)]
if os.name != "nt":
    os.execv(str(python), command)
# Windows execv exits the original process; a scheduled task must keep owning its child.
def stop(*_):
    (root / "control/stop").touch()
signal.signal(signal.SIGINT, stop)
signal.signal(signal.SIGTERM, stop)
with subprocess.Popen(command, stdout=sys.stdout, stderr=sys.stderr,
                      creationflags=subprocess.CREATE_NO_WINDOW) as child:
    raise SystemExit(child.wait())
'''


def generate(root: Path, account: str = "ivistek") -> dict[str, str]:
    state = read(root)
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", account):
        raise MaintenanceError("Linux 服务账户名称格式无效。")
    if any(c in str(root) for c in "\r\n\x00"):
        raise MaintenanceError("安装目录不能包含控制字符。")
    directory = root / "control"
    directory.mkdir(exist_ok=True)
    dispatcher = directory / "dispatch.py"
    dispatcher.write_text(DISPATCH, encoding="utf-8")
    executable = python(root, state)
    windows_python = (
        executable
        if executable.name == "python.exe"
        else executable.parent.parent / "Scripts/python.exe"
    )
    linux_python = (
        executable if executable.name == "python" else executable.parent.parent / "bin/python"
    )
    namespace = "http://schemas.microsoft.com/windows/2004/02/mit/task"
    ET.register_namespace("", namespace)

    def element(parent: ET.Element, name: str, text: str | None = None, **attrs: str) -> ET.Element:
        result = ET.SubElement(parent, f"{{{namespace}}}{name}", attrs)
        result.text = text
        return result

    task = ET.Element(f"{{{namespace}}}Task", {"version": "1.2"})
    trigger = element(element(task, "Triggers"), "BootTrigger")
    element(trigger, "Enabled", "true")
    element(trigger, "Delay", "PT30S")
    principal = element(element(task, "Principals"), "Principal", id="ServiceAccount")
    element(principal, "UserId", "S-1-5-18")
    element(principal, "RunLevel", "HighestAvailable")
    settings = element(task, "Settings")
    element(settings, "MultipleInstancesPolicy", "IgnoreNew")
    element(settings, "DisallowStartIfOnBatteries", "false")
    element(settings, "StopIfGoingOnBatteries", "false")
    element(settings, "StartWhenAvailable", "true")
    element(settings, "ExecutionTimeLimit", "PT0S")
    restart = element(settings, "RestartOnFailure")
    element(restart, "Interval", "PT1M")
    element(restart, "Count", "3")
    action = element(element(task, "Actions", Context="ServiceAccount"), "Exec")
    element(action, "Command", str(windows_python))
    element(action, "Arguments", f'"{dispatcher}" run')
    element(action, "WorkingDirectory", str(root))
    xml_path = directory / "windows-task.xml"
    ET.ElementTree(task).write(xml_path, encoding="utf-16", xml_declaration=True)

    def quoted(path: Path) -> str:
        return (
            '"'
            + str(path)
            .replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("%", "%%")
            .replace("$", "$$")
            + '"'
        )

    service = directory / f"ivistek-{state.side}.service"
    service.write_text(
        f"[Unit]\nDescription=iVistek Studio {state.side}\nAfter=network-online.target\nWants=network-online.target\nStartLimitIntervalSec=300\nStartLimitBurst=3\n\n"
        f"[Service]\nType=simple\nUser={account}\nWorkingDirectory={quoted(root)}\n"
        f"ExecStart={quoted(linux_python)} {quoted(dispatcher)} run\n"
        "Restart=on-failure\nRestartSec=10\nTimeoutStopSec=45\nKillMode=mixed\nUMask=0077\nNoNewPrivileges=true\n\n"
        "[Install]\nWantedBy=multi-user.target\n",
        encoding="utf-8",
    )
    return {"windows": str(xml_path), "linux": str(service), "dispatcher": str(dispatcher)}
