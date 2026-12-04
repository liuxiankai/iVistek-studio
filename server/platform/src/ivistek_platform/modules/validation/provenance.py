"""Frozen evaluation semantics and bounded facts from the actual inference worker."""

from collections.abc import Mapping

EVALUATOR = "confidence-greedy-same-class-iou-v1"
FIELDS = {
    "ultralytics",
    "torch",
    "cuda",
    "device",
    "device_name",
    "precision",
    "preprocessing",
    "postprocessing",
}


def runtime(values: Mapping[str, str]) -> dict[str, str]:
    if not values:
        return {}
    if set(values) != FIELDS or any(not value or len(value) > 300 for value in values.values()):
        raise ValueError("推理运行信息缺失或超出约定，不能保存为完整验证口径")
    return dict(values)


def difference(a: dict[str, object], b: dict[str, object], *, strict: bool = False) -> str:
    if a.get("evaluator") != b.get("evaluator"):
        return "评估算法版本不同或旧报告未记录，请在当前版本重新验证"
    left, right = a.get("runtime"), b.get("runtime")
    if not left or not right:
        if strict or bool(left) != bool(right):
            return "报告缺少推理运行口径，请重新验证后再比较"
        return ""
    if left != right:
        return "推理引擎、设备、精度或图像处理版本不同，请统一环境重新验证"
    return ""
