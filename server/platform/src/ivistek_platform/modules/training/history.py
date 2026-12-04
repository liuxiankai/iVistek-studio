"""Validate bounded telemetry received through the training contract."""

import math

from ivistek_contracts.v1 import training_pb2 as pb


def evidence(job: pb.TrainingJob) -> dict[str, object]:
    if len(job.history) > 1000 or len(job.runtime) > 32:
        raise ValueError("训练历史超过允许大小")
    epochs = [item.epoch for item in job.history]
    if epochs != sorted(set(epochs)) or any(not 1 <= e <= job.epoch <= 1000 for e in epochs):
        raise ValueError("训练历史轮次无效")
    if job.best_epoch and job.best_epoch not in epochs:
        raise ValueError("最佳轮次缺少历史记录")
    for item in job.history:
        if (
            not math.isfinite(item.elapsed_seconds)
            or item.elapsed_seconds < 0
            or len(item.metrics) > 24
            or any(len(k) > 64 or not math.isfinite(v) for k, v in item.metrics.items())
        ):
            raise ValueError("训练历史指标无效")
    if any(len(k) > 64 or len(v) > 300 for k, v in job.runtime.items()):
        raise ValueError("训练运行信息超过允许大小")
    return {
        "history": [
            {
                "epoch": item.epoch,
                "metrics": dict(item.metrics),
                "elapsed_seconds": item.elapsed_seconds,
            }
            for item in job.history
        ],
        "best_epoch": job.best_epoch or None,
        "runtime": dict(job.runtime),
        "final_evaluated": job.final_evaluated,
    }
