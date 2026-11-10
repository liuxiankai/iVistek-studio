"""Video-file sampling follows media frames, independently of decode/scheduling jitter."""


class FileSampler:
    def __init__(self, source_fps: float, target_fps: int) -> None:
        self.step = max(1.0, source_fps / target_fps)
        self.next_frame = 0.0

    def take(self, index: int) -> bool:
        # Round to the nearest source frame. 25.0069 fps must not randomly drop
        # frames when configured for 25 fps because Windows woke a little early.
        if index + 0.5 < self.next_frame:
            return False
        self.next_frame += self.step
        return True

    def reset(self) -> None:
        self.next_frame = 0.0
