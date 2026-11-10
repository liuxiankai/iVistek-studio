"""CPU ONNX conversion in the supervised trainer subprocess."""

import importlib
import os
import shutil
from pathlib import Path

from .storage import ExportSpec, digest


def export_onnx(directory: Path, spec: ExportSpec) -> None:
    root = directory.parent.parent
    source = root / "blobs" / spec.weights_sha256
    if digest(source) != spec.weights_sha256:
        raise RuntimeError("源模型内容校验失败")
    # Never let the engine install packages or write beside the original weights.
    os.environ["YOLO_AUTOINSTALL"] = "false"
    os.environ["YOLO_CONFIG_DIR"] = str(root / "engine-config")
    os.chdir(directory)
    try:
        onnx = importlib.import_module("onnx")
    except ImportError as error:
        raise RuntimeError("缺少 ONNX 导出依赖，请安装服务端 training 依赖后重试。") from error
    engine = importlib.import_module("ultralytics")
    engine.settings.update({"sync": False, "wandb": False, "mlflow": False, "comet": False})
    local = directory / "source.pt"
    shutil.copyfile(source, local)
    try:
        print("正在转换 ONNX：FP32、opset 17，使用 CPU…", flush=True)
        model = engine.YOLO(str(local))
        result = Path(
            model.export(
                format="onnx",
                imgsz=spec.image_size,
                batch=1,
                dynamic=spec.dynamic,
                device="cpu",
                half=False,
                simplify=False,
                opset=17,
                nms=False,
            )
        ).resolve()
        if result != local.with_suffix(".onnx").resolve():
            raise RuntimeError("导出引擎返回了意外的文件路径")
        print("正在校验 ONNX 文件…", flush=True)
        exported = onnx.load(str(result), load_external_data=False)
        if any(
            tensor.data_location == onnx.TensorProto.EXTERNAL
            for tensor in exported.graph.initializer
        ):
            raise RuntimeError("导出结果需要外部权重，当前仅支持单文件 ONNX")
        onnx.checker.check_model(exported)
        result.replace(directory / "model.onnx")
        print("ONNX 转换与结构校验完成。", flush=True)
    finally:
        local.unlink(missing_ok=True)
        local.with_suffix(".onnx").unlink(missing_ok=True)
