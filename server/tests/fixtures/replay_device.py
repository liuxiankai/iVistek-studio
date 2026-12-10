"""Run the installed device entry point with two deterministic camera inputs."""

import time
from unittest.mock import patch

import numpy as np
from ivistek_device.__main__ import main
from numpy.typing import NDArray


class ReplayCamera:
    def __init__(self) -> None:
        self.opened = False
        self.frame = 0

    def open(self, source: int | str, *options: object) -> bool:
        self.opened = source == 0
        return self.opened

    def isOpened(self) -> bool:
        return self.opened

    def read(self) -> tuple[bool, NDArray[np.uint8]]:
        time.sleep(1 / 25)
        self.frame += 1
        return self.opened, np.full((60, 80, 3), self.frame % 255, dtype=np.uint8)

    def release(self) -> None:
        self.opened = False


if __name__ == "__main__":
    with patch("ivistek_device.cameras.cv2.VideoCapture", ReplayCamera):
        raise SystemExit(main())
