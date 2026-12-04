"""Isolated Ultralytics execution. Paths in this process belong only to the trainer."""

import argparse
import importlib
import math
import os
import shutil
import sys
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

import psutil

from .history import Epoch, Recorder
from .processes import stop_process_tree
from .storage import ExportSpec, Job, digest, extract_dataset


class TrainingProgress(Protocol):
    epoch: int
    metrics: Mapping[str, float]
    lr: Mapping[str, float]
    tloss: object
    fitness: float | None
    best_fitness: float | None
    device: object
    amp: object
    batch_size: int
    train_loader: object

    def label_loss_items(self, loss_items: object, prefix: str) -> Mapping[str, float]: ...


def parent_guard() -> None:
    # A closed parent pipe stops orphan GPU work on Windows and Linux alike.
    # Blocking CRT reads can deadlock native library loading on Windows.
    descriptor = sys.stdin.fileno()
    os.set_blocking(descriptor, False)
    while True:
        try:
            os.read(descriptor, 1)
            break
        except BlockingIOError:
            time.sleep(0.5)
    try:
        stop_process_tree(os.getpid(), include_parent=False)
    finally:
        os._exit(75)


def cache_policy(directory: Path, image_size: int, workers: int, available: int) -> bool:
    # Windows spawn may copy each dataset into both train/validation workers.
    # Use an upper bound on resized RGB pixels, a copy margin and reserved RAM.
    count = sum(1 for path in (directory / "images").rglob("*") if path.is_file())
    estimate = count * image_size**2 * 3 * (2 * workers + 3) * 1.5
    return bool(count and estimate <= available * 0.35)


def prepare_local_font(config: Path, system_fonts: Path) -> None:
    """Use the machine's installed Arial instead of downloading it at first training."""
    source = system_fonts / "arial.ttf"
    destination = config / "Ultralytics" / "Arial.ttf"
    if not source.is_file() or destination.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=destination.parent, suffix=".tmp", delete=False
        ) as output:
            temporary = Path(output.name)
            with source.open("rb") as incoming:
                shutil.copyfileobj(incoming, output)
        temporary.replace(destination)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def execute(directory: Path) -> None:
    threading.Thread(target=parent_guard, daemon=True).start()
    job = Job.model_validate_json((directory / "job.json").read_text(encoding="utf-8"))
    spec = job.spec
    if isinstance(spec, ExportSpec):
        from .export import export_onnx

        export_onnx(directory, spec)
        return
    print("正在准备训练数据…", flush=True)
    root = directory.parent.parent
    source = root / "blobs" / spec.dataset_sha256
    started = time.monotonic()
    if digest(source) != spec.dataset_sha256:
        raise RuntimeError("训练数据包内容校验失败")
    extract_dataset(source, directory / "dataset")
    print(f"数据校验与解压完成，用时 {time.monotonic() - started:.1f} 秒", flush=True)
    print("正在加载训练引擎…", flush=True)
    os.chdir(directory)
    os.environ["YOLO_CONFIG_DIR"] = str(root / "engine-config")
    os.environ["YOLO_AUTOINSTALL"] = "false"
    if os.name == "nt":
        prepare_local_font(
            root / "engine-config", Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        )
    engine = importlib.import_module("ultralytics")
    torch = importlib.import_module("torch")
    from .detection import DeploymentTrainer

    # Disable remote experiment integrations; training is tracked by our own durable task.
    engine.settings.update({"sync": False, "wandb": False, "mlflow": False, "comet": False})
    cache = root / "pretrained"
    cache.mkdir(exist_ok=True)
    cached = cache / spec.preset if spec.preset else None
    model_source: str = str(cached) if cached and cached.is_file() else spec.preset
    if spec.weights_sha256:
        weights = root / "blobs" / spec.weights_sha256
        if digest(weights) != spec.weights_sha256:
            raise RuntimeError("初始模型内容校验失败")
        local_weights = directory / "initial.pt"
        shutil.copyfile(weights, local_weights)
        model_source = str(local_weights)
    model = engine.YOLO(model_source, task="detect")
    if cached and not cached.exists():
        temporary = cached.with_suffix(".part")
        shutil.copyfile(directory / spec.preset, temporary)
        temporary.replace(cached)

    recorder = Recorder(directory / "progress.json")
    training_started = time.monotonic()
    epoch_pending = False

    def epoch_started(trainer: TrainingProgress) -> None:
        nonlocal epoch_pending
        epoch_pending = True

    def finite(values: Mapping[str, float]) -> dict[str, float]:
        return {str(k): float(v) for k, v in values.items() if math.isfinite(float(v))}

    def progress(trainer: TrainingProgress) -> None:
        nonlocal epoch_pending
        # final_eval may increment trainer.epoch before emitting this callback.
        # Only an actual training-epoch start can authorize a history sample.
        if not epoch_pending:
            return
        values = finite(trainer.metrics)
        values.update(finite(trainer.label_loss_items(trainer.tloss, prefix="train")))
        values.update(finite(trainer.lr))
        recorder.epoch(
            Epoch(
                epoch=int(trainer.epoch) + 1,
                metrics=values,
                elapsed_seconds=time.monotonic() - training_started,
            ),
            best=trainer.fitness is not None and trainer.fitness == trainer.best_fitness,
        )
        epoch_pending = False

    def finished(trainer: TrainingProgress) -> None:
        recorder.finish(finite(trainer.metrics))

    def runtime(trainer: TrainingProgress) -> None:
        nonlocal training_started
        training_started = time.monotonic()
        initial = Path(str(model.ckpt_path))
        recorder.runtime(
            {
                "ultralytics": str(engine.__version__),
                "torch": str(torch.__version__),
                "cuda": str(torch.version.cuda or "未使用"),
                "device": str(trainer.device),
                "device_name": str(torch.cuda.get_device_name(trainer.device))
                if str(trainer.device).startswith("cuda")
                else "CPU",
                "amp": str(bool(trainer.amp)).lower(),
                "workers": str(getattr(trainer.train_loader, "num_workers", workers)),
                "batch": str(trainer.batch_size),
                "image_size": str(spec.image_size),
                "seed": str(spec.seed),
                "cache_requested": "ram" if use_cache else "off",
                "initial_sha256": digest(initial) if initial.is_file() else "",
                "validation_revision": "square-single-class-v1",
                "nms_iou": "0.7",
                "max_det": "1000",
                "patience": "0",
            }
        )

    model.add_callback("on_train_start", runtime)
    model.add_callback("on_train_epoch_start", epoch_started)
    model.add_callback("on_fit_epoch_end", progress)
    model.add_callback("on_train_end", finished)
    device = ("0" if torch.cuda.is_available() else "cpu") if spec.device == "auto" else spec.device
    workers = min(spec.workers, max(1, (os.cpu_count() or 2) // 2)) if device != "cpu" else 0
    use_cache = spec.image_cache == "auto" and cache_policy(
        directory / "dataset", spec.image_size, workers, psutil.virtual_memory().available
    )
    print(
        f"训练设置：设备 {device}，加载进程 {workers}，混合精度 {'自动检查' if spec.amp and device != 'cpu' else '关闭'}，内存缓存 {'启用' if use_cache else '关闭（设置或内存预算）'}",
        flush=True,
    )
    model.train(
        trainer=DeploymentTrainer,
        data=str(directory / "dataset" / "data.yaml"),
        epochs=spec.epochs,
        imgsz=spec.image_size,
        rect=False,
        iou=0.7,
        max_det=1000,
        batch=spec.batch,
        device=device,
        seed=spec.seed,
        project=str(directory),
        name="output",
        exist_ok=False,
        workers=workers,
        cache="ram" if use_cache else False,
        plots=False,
        patience=0,
        save=True,
        verbose=False,
        amp=spec.amp and device != "cpu",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    execute(args.directory.resolve())


if __name__ == "__main__":
    main()
