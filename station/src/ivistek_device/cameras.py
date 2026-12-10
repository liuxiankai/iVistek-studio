import threading
import time

import cv2


class CameraReader:
    def __init__(self, source: str) -> None:
        self.source = source
        self.condition = threading.Condition()
        self.closed = False
        self.frame = b""
        self.stamp = 0.0
        self.last_read = time.monotonic()
        self.thread: threading.Thread | None = None

    def read(self, after: float = 0) -> tuple[float, bytes]:
        with self.condition:
            self.last_read = time.monotonic()
            if self.closed:
                raise ValueError("相机绑定已变更")
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(target=self.capture, daemon=True)
                self.thread.start()

            def fresh() -> bool:
                return self.stamp > max(after, time.monotonic() - 1) and bool(self.frame)

            if (
                not self.condition.wait_for(
                    lambda: fresh() or self.closed or self.thread is None, timeout=6
                )
                or not fresh()
            ):
                raise ValueError("相机未返回新画面，请检查连接或视频源")
            return self.stamp, self.frame

    def capture(self) -> None:
        stream = cv2.VideoCapture()
        try:
            if self.source.isdigit():
                stream.open(int(self.source))
            else:
                stream.open(
                    self.source,
                    cv2.CAP_FFMPEG,
                    [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 3000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 3000],
                )
            while stream.isOpened():
                with self.condition:
                    if self.closed or time.monotonic() - self.last_read > 10:
                        break
                ok, image = stream.read()
                if not ok:
                    break
                ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if not ok or len(encoded) > 1900 * 1024:
                    break
                with self.condition:
                    self.frame, self.stamp = encoded.tobytes(), time.monotonic()
                    self.condition.notify_all()
        except (OSError, cv2.error):
            pass  # read() reports a missing fresh frame to the caller.
        finally:
            stream.release()
            with self.condition:
                self.thread = None
                self.condition.notify_all()

    def close(self) -> None:
        with self.condition:
            self.closed = True
            self.condition.notify_all()


class Cameras:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.readers: dict[str, CameraReader] = {}

    def configure(self, bindings: dict[str, str]) -> None:
        with self.lock:
            for key in list(self.readers):
                if bindings.get(key) != self.readers[key].source:
                    self.readers.pop(key).close()
            for key, source in bindings.items():
                if key not in self.readers:
                    self.readers[key] = CameraReader(source)

    def read(self, identifier: str, after: float = 0) -> tuple[float, bytes]:
        with self.lock:
            reader = self.readers.get(identifier)
        if not reader:
            raise ValueError("摄像头绑定不存在")
        return reader.read(after)
