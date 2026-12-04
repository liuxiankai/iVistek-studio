from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class TrainingStorageRequest(_message.Message):
    __slots__ = ("job_ids",)
    JOB_IDS_FIELD_NUMBER: _ClassVar[int]
    job_ids: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, job_ids: _Optional[_Iterable[str]] = ...) -> None: ...

class TrainingStorageItem(_message.Message):
    __slots__ = ("kind", "key", "job_ids", "bytes", "complete", "cleanable", "reason", "fingerprint", "state")
    KIND_FIELD_NUMBER: _ClassVar[int]
    KEY_FIELD_NUMBER: _ClassVar[int]
    JOB_IDS_FIELD_NUMBER: _ClassVar[int]
    BYTES_FIELD_NUMBER: _ClassVar[int]
    COMPLETE_FIELD_NUMBER: _ClassVar[int]
    CLEANABLE_FIELD_NUMBER: _ClassVar[int]
    REASON_FIELD_NUMBER: _ClassVar[int]
    FINGERPRINT_FIELD_NUMBER: _ClassVar[int]
    STATE_FIELD_NUMBER: _ClassVar[int]
    kind: str
    key: str
    job_ids: _containers.RepeatedScalarFieldContainer[str]
    bytes: int
    complete: bool
    cleanable: bool
    reason: str
    fingerprint: str
    state: str
    def __init__(self, kind: _Optional[str] = ..., key: _Optional[str] = ..., job_ids: _Optional[_Iterable[str]] = ..., bytes: _Optional[int] = ..., complete: bool = ..., cleanable: bool = ..., reason: _Optional[str] = ..., fingerprint: _Optional[str] = ..., state: _Optional[str] = ...) -> None: ...

class TrainingStorageReply(_message.Message):
    __slots__ = ("items",)
    ITEMS_FIELD_NUMBER: _ClassVar[int]
    items: _containers.RepeatedCompositeFieldContainer[TrainingStorageItem]
    def __init__(self, items: _Optional[_Iterable[_Union[TrainingStorageItem, _Mapping]]] = ...) -> None: ...

class TrainingStorageClean(_message.Message):
    __slots__ = ("request_id", "kind", "key", "fingerprint")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    KEY_FIELD_NUMBER: _ClassVar[int]
    FINGERPRINT_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    kind: str
    key: str
    fingerprint: str
    def __init__(self, request_id: _Optional[str] = ..., kind: _Optional[str] = ..., key: _Optional[str] = ..., fingerprint: _Optional[str] = ...) -> None: ...

class TrainingStorageResult(_message.Message):
    __slots__ = ("request_id", "released_bytes", "state", "reason")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    RELEASED_BYTES_FIELD_NUMBER: _ClassVar[int]
    STATE_FIELD_NUMBER: _ClassVar[int]
    REASON_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    released_bytes: int
    state: str
    reason: str
    def __init__(self, request_id: _Optional[str] = ..., released_bytes: _Optional[int] = ..., state: _Optional[str] = ..., reason: _Optional[str] = ...) -> None: ...

class TrainingEmpty(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class TrainingInfo(_message.Message):
    __slots__ = ("installed", "engine_version", "message")
    INSTALLED_FIELD_NUMBER: _ClassVar[int]
    ENGINE_VERSION_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    installed: bool
    engine_version: str
    message: str
    def __init__(self, installed: bool = ..., engine_version: _Optional[str] = ..., message: _Optional[str] = ...) -> None: ...

class BlobKey(_message.Message):
    __slots__ = ("sha256",)
    SHA256_FIELD_NUMBER: _ClassVar[int]
    sha256: str
    def __init__(self, sha256: _Optional[str] = ...) -> None: ...

class BlobPresence(_message.Message):
    __slots__ = ("exists",)
    EXISTS_FIELD_NUMBER: _ClassVar[int]
    exists: bool
    def __init__(self, exists: bool = ...) -> None: ...

class BlobChunk(_message.Message):
    __slots__ = ("sha256", "size", "data")
    SHA256_FIELD_NUMBER: _ClassVar[int]
    SIZE_FIELD_NUMBER: _ClassVar[int]
    DATA_FIELD_NUMBER: _ClassVar[int]
    sha256: str
    size: int
    data: bytes
    def __init__(self, sha256: _Optional[str] = ..., size: _Optional[int] = ..., data: _Optional[bytes] = ...) -> None: ...

class JobKey(_message.Message):
    __slots__ = ("id",)
    ID_FIELD_NUMBER: _ClassVar[int]
    id: str
    def __init__(self, id: _Optional[str] = ...) -> None: ...

class OnnxExportSpec(_message.Message):
    __slots__ = ("id", "weights_sha256", "image_size", "dynamic")
    ID_FIELD_NUMBER: _ClassVar[int]
    WEIGHTS_SHA256_FIELD_NUMBER: _ClassVar[int]
    IMAGE_SIZE_FIELD_NUMBER: _ClassVar[int]
    DYNAMIC_FIELD_NUMBER: _ClassVar[int]
    id: str
    weights_sha256: str
    image_size: int
    dynamic: bool
    def __init__(self, id: _Optional[str] = ..., weights_sha256: _Optional[str] = ..., image_size: _Optional[int] = ..., dynamic: bool = ...) -> None: ...

class TrainingSpec(_message.Message):
    __slots__ = ("id", "dataset_sha256", "preset", "weights_sha256", "epochs", "image_size", "batch", "device", "seed", "workers", "amp", "image_cache")
    ID_FIELD_NUMBER: _ClassVar[int]
    DATASET_SHA256_FIELD_NUMBER: _ClassVar[int]
    PRESET_FIELD_NUMBER: _ClassVar[int]
    WEIGHTS_SHA256_FIELD_NUMBER: _ClassVar[int]
    EPOCHS_FIELD_NUMBER: _ClassVar[int]
    IMAGE_SIZE_FIELD_NUMBER: _ClassVar[int]
    BATCH_FIELD_NUMBER: _ClassVar[int]
    DEVICE_FIELD_NUMBER: _ClassVar[int]
    SEED_FIELD_NUMBER: _ClassVar[int]
    WORKERS_FIELD_NUMBER: _ClassVar[int]
    AMP_FIELD_NUMBER: _ClassVar[int]
    IMAGE_CACHE_FIELD_NUMBER: _ClassVar[int]
    id: str
    dataset_sha256: str
    preset: str
    weights_sha256: str
    epochs: int
    image_size: int
    batch: int
    device: str
    seed: int
    workers: int
    amp: bool
    image_cache: str
    def __init__(self, id: _Optional[str] = ..., dataset_sha256: _Optional[str] = ..., preset: _Optional[str] = ..., weights_sha256: _Optional[str] = ..., epochs: _Optional[int] = ..., image_size: _Optional[int] = ..., batch: _Optional[int] = ..., device: _Optional[str] = ..., seed: _Optional[int] = ..., workers: _Optional[int] = ..., amp: bool = ..., image_cache: _Optional[str] = ...) -> None: ...

class TrainingJob(_message.Message):
    __slots__ = ("id", "state", "epoch", "epochs", "metrics", "error", "log_tail", "artifact_sha256", "artifact_size", "history", "best_epoch", "runtime", "final_evaluated")
    class MetricsEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: float
        def __init__(self, key: _Optional[str] = ..., value: _Optional[float] = ...) -> None: ...
    class RuntimeEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    ID_FIELD_NUMBER: _ClassVar[int]
    STATE_FIELD_NUMBER: _ClassVar[int]
    EPOCH_FIELD_NUMBER: _ClassVar[int]
    EPOCHS_FIELD_NUMBER: _ClassVar[int]
    METRICS_FIELD_NUMBER: _ClassVar[int]
    ERROR_FIELD_NUMBER: _ClassVar[int]
    LOG_TAIL_FIELD_NUMBER: _ClassVar[int]
    ARTIFACT_SHA256_FIELD_NUMBER: _ClassVar[int]
    ARTIFACT_SIZE_FIELD_NUMBER: _ClassVar[int]
    HISTORY_FIELD_NUMBER: _ClassVar[int]
    BEST_EPOCH_FIELD_NUMBER: _ClassVar[int]
    RUNTIME_FIELD_NUMBER: _ClassVar[int]
    FINAL_EVALUATED_FIELD_NUMBER: _ClassVar[int]
    id: str
    state: str
    epoch: int
    epochs: int
    metrics: _containers.ScalarMap[str, float]
    error: str
    log_tail: str
    artifact_sha256: str
    artifact_size: int
    history: _containers.RepeatedCompositeFieldContainer[TrainingEpoch]
    best_epoch: int
    runtime: _containers.ScalarMap[str, str]
    final_evaluated: bool
    def __init__(self, id: _Optional[str] = ..., state: _Optional[str] = ..., epoch: _Optional[int] = ..., epochs: _Optional[int] = ..., metrics: _Optional[_Mapping[str, float]] = ..., error: _Optional[str] = ..., log_tail: _Optional[str] = ..., artifact_sha256: _Optional[str] = ..., artifact_size: _Optional[int] = ..., history: _Optional[_Iterable[_Union[TrainingEpoch, _Mapping]]] = ..., best_epoch: _Optional[int] = ..., runtime: _Optional[_Mapping[str, str]] = ..., final_evaluated: bool = ...) -> None: ...

class TrainingEpoch(_message.Message):
    __slots__ = ("epoch", "metrics", "elapsed_seconds")
    class MetricsEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: float
        def __init__(self, key: _Optional[str] = ..., value: _Optional[float] = ...) -> None: ...
    EPOCH_FIELD_NUMBER: _ClassVar[int]
    METRICS_FIELD_NUMBER: _ClassVar[int]
    ELAPSED_SECONDS_FIELD_NUMBER: _ClassVar[int]
    epoch: int
    metrics: _containers.ScalarMap[str, float]
    elapsed_seconds: float
    def __init__(self, epoch: _Optional[int] = ..., metrics: _Optional[_Mapping[str, float]] = ..., elapsed_seconds: _Optional[float] = ...) -> None: ...
