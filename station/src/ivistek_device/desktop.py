"""Interactive Windows device entry point."""

import os
import queue
import re
import secrets
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import grpc
import win32crypt  # type: ignore[import-untyped,import-not-found]
from filelock import FileLock, Timeout
from ivistek_runtime.config import TLS, Config, Endpoint, Node, is_loopback
from pydantic import Field

from .__main__ import DeviceConfig, run


class Profile(Config):
    code: str = Field(repr=False)
    control_token: str = Field(repr=False)
    tls: TLS | None = None

    def save(self, path: Path) -> None:
        encrypted = win32crypt.CryptProtectData(
            self.model_dump_json().encode(), None, None, None, None, 1
        )
        pending = path.with_suffix(".tmp")
        pending.write_bytes(encrypted)
        pending.replace(path)

    @classmethod
    def read(cls, path: Path) -> "Profile":
        _, data = win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)
        return cls.model_validate_json(data)


def parse_code(code: str) -> tuple[str, str, str, bool]:
    match = re.fullmatch(r"(grpcs?)://([^|]+)\|([a-f0-9]{32})\|([\w-]{32,512})", code, re.ASCII)
    if not match:
        raise ValueError("请从设备管理复制完整连接码。")
    scheme, address, identifier, token = match.groups()
    if not is_loopback(address) and scheme != "grpcs":
        raise ValueError("跨机连接需要平台启用双向 TLS，请联系平台管理员。")
    return address, identifier, token, scheme == "grpcs"


class DeviceWindow:
    def __init__(self, root: tk.Tk, path: Path) -> None:
        self.root, self.path = root, path
        self.profile: Profile | None = None
        self.worker: threading.Thread | None = None
        self.stop = threading.Event()
        self.events: queue.Queue[str | grpc.StatusCode] = queue.Queue()
        self.closing = False
        self.persisted = False
        root.title("iVistek 设备端")
        root.resizable(True, False)
        panel = ttk.Frame(root, padding=24)
        panel.pack(fill="both", expand=True)
        self.status = tk.StringVar(value="等待连接")
        ttk.Label(
            panel, textvariable=self.status, font=("Microsoft YaHei UI", 13, "bold"), wraplength=480
        ).pack(anchor="w")
        ttk.Label(panel, text="从平台「设备管理」复制连接码并粘贴到此处。").pack(
            anchor="w", pady=(16, 6)
        )
        self.code = tk.StringVar()
        self.entry = ttk.Entry(panel, textvariable=self.code, show="*", width=56)
        self.entry.pack(fill="x")
        self.entry.focus_set()
        actions = ttk.Frame(panel)
        actions.pack(fill="x", pady=(16, 0))
        self.button = ttk.Button(actions, text="连接平台", command=self.toggle)
        self.button.pack(side="left")
        self.certs = ttk.Button(actions, text="更换证书", command=self.change_certificates)
        self.control = ttk.Button(actions, text="复制上位机凭据", command=self.copy_control)
        self.control.state(["disabled"])
        self.control.pack(side="right")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Return>", lambda _: self.start() if self.worker is None else None)
        if path.exists():
            try:
                self.profile = Profile.read(path)
                self.code.set(self.profile.code)
                root.after_idle(self.start)
            except Exception:
                self.status.set("无法读取已保存的连接，请重新粘贴连接码。")
        root.after(150, self.poll)

    def copy_control(self) -> None:
        if self.profile:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.profile.control_token)
            messagebox.showinfo(
                "上位机凭据", "已复制。本机上位机连接地址为 127.0.0.1:45201。", parent=self.root
            )

    def toggle(self) -> None:
        if self.worker:
            self.stop.set()
            self.button.state(["disabled"])
            self.status.set("正在断开…")
        else:
            self.start()

    def change_certificates(self) -> None:
        if self.profile and not self.worker:
            self.profile.tls = None
            self.start()

    def start(self) -> None:
        code = self.code.get().strip()
        try:
            address, identifier, token, secure = parse_code(code)
        except ValueError as error:
            self.status.set(str(error))
            return
        profile = self.profile
        if profile is None or profile.code != code:
            profile = Profile(code=code, control_token=secrets.token_urlsafe(36))
        if secure and profile.tls is None:
            files = []
            for title in ("选择平台 CA 证书", "选择设备证书", "选择设备私钥"):
                filename = filedialog.askopenfilename(title=title, parent=self.root)
                if not filename:
                    self.status.set("请准备 CA 证书、设备证书和私钥后再连接。")
                    return
                files.append(Path(filename))
            profile.tls = TLS(ca=files[0], certificate=files[1], key=files[2])
        config = DeviceConfig(
            device_id=identifier,
            platform=Endpoint(address=address, token_env="IVISTEK_DEVICE_TOKEN", tls=profile.tls),
            controller=Node(
                service_id="inspection-control",
                data_dir=self.path.parent / identifier,
                endpoint=Endpoint(address="127.0.0.1:45201", token_env="IVISTEK_CONTROL_TOKEN"),
            ),
        )
        os.environ[config.platform.token_env] = token
        os.environ[config.controller.endpoint.token_env] = profile.control_token
        self.profile = profile
        self.certs.pack_forget()
        self.persisted = False
        self.stop.clear()
        self.status.set(f"正在连接 {address}…")
        self.entry.state(["disabled"])
        self.button.configure(text="断开连接")
        self.worker = threading.Thread(target=self.serve, args=(config,))
        self.worker.start()

    def serve(self, config: DeviceConfig) -> None:
        try:
            run(config, self.stop, self.events.put)
        except Timeout:
            self.events.put("该设备端已在运行。")
        except OSError:
            self.events.put("无法读取证书或设备目录，请检查文件及访问权限。")
        except Exception:
            self.events.put("设备端启动失败，请检查本机端口 45201 是否被占用。")
        finally:
            self.events.put("stopped")

    def poll(self) -> None:
        while not self.events.empty():
            event = self.events.get_nowait()
            if event == "stopped":
                self.worker = None
                if self.closing:
                    self.root.destroy()
                    return
                if self.status.get() == "正在断开…":
                    self.status.set("已断开")
                self.entry.state(["!disabled"])
                self.button.state(["!disabled"])
                self.button.configure(text="连接平台")
                self.control.state(["disabled"])
                if self.profile and self.profile.tls:
                    self.certs.pack(side="left", padx=6)
            elif isinstance(event, str):
                self.status.set(event)
            elif not self.stop.is_set():
                self.sync_status(event)
        self.root.after(150, self.poll)

    def sync_status(self, status: grpc.StatusCode) -> None:
        if not self.profile:
            return
        if status == grpc.StatusCode.OK:
            self.status.set("已连接平台")
            self.control.state(["!disabled"])
            if not self.persisted:
                try:
                    self.profile.save(self.path)
                    self.persisted = True
                except OSError:
                    self.status.set("已连接，本机无法保存连接信息。")
        elif status in (grpc.StatusCode.UNAUTHENTICATED, grpc.StatusCode.PERMISSION_DENIED):
            self.stop.set()
            self.status.set("平台拒绝连接，请检查连接码及设备证书。")
        else:
            self.status.set("平台暂不可达，正在重连。请检查网络、RPC 地址及证书。")

    def close(self) -> None:
        if not self.worker:
            self.root.destroy()
        elif messagebox.askyesno(
            "退出设备端", "退出会停止本机采集并断开平台连接。确定退出？", parent=self.root
        ):
            self.closing = True
            self.stop.set()
            self.button.state(["disabled"])
            self.status.set("正在退出…")


def main() -> int:
    root = tk.Tk()
    directory = Path(os.environ["LOCALAPPDATA"]) / "iVistek" / "Device"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with FileLock(directory / ".desktop.lock", timeout=0):
            DeviceWindow(root, directory / "connection.dat")
            root.mainloop()
    except Timeout:
        messagebox.showinfo("iVistek 设备端", "设备端窗口已打开。", parent=root)
    except OSError:
        messagebox.showerror("iVistek 设备端", "无法写入当前 Windows 用户的数据目录。", parent=root)
    return 0
