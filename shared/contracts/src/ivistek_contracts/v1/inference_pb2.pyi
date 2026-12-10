from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class InferenceEmpty(_message.Message):
    __slots__ = ("include_gpu",)
    INCLUDE_GPU_FIELD_NUMBER: _ClassVar[int]
    include_gpu: bool
    def __init__(self, include_gpu: bool = ...) -> None: ...

class InferenceGpu(_message.Message):
    __slots__ = ("name", "memory_mib")
    NAME_FIELD_NUMBER: _ClassVar[int]
    MEMORY_MIB_FIELD_NUMBER: _ClassVar[int]
    name: str
    memory_mib: int
    def __init__(self, name: _Optional[str] = ..., memory_mib: _Optional[int] = ...) -> None: ...

class InferenceInfo(_message.Message):
    __slots__ = ("installed", "engine_version", "message", "gpu_reported", "gpus")
    INSTALLED_FIELD_NUMBER: _ClassVar[int]
    ENGINE_VERSION_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    GPU_REPORTED_FIELD_NUMBER: _ClassVar[int]
    GPUS_FIELD_NUMBER: _ClassVar[int]
    installed: bool
    engine_version: str
    message: str
    gpu_reported: bool
    gpus: _containers.RepeatedCompositeFieldContainer[InferenceGpu]
    def __init__(self, installed: bool = ..., engine_version: _Optional[str] = ..., message: _Optional[str] = ..., gpu_reported: bool = ..., gpus: _Optional[_Iterable[_Union[InferenceGpu, _Mapping]]] = ...) -> None: ...

class ModelKey(_message.Message):
    __slots__ = ("sha256",)
    SHA256_FIELD_NUMBER: _ClassVar[int]
    sha256: str
    def __init__(self, sha256: _Optional[str] = ...) -> None: ...

class ModelPresence(_message.Message):
    __slots__ = ("exists",)
    EXISTS_FIELD_NUMBER: _ClassVar[int]
    exists: bool
    def __init__(self, exists: bool = ...) -> None: ...

class ModelChunk(_message.Message):
    __slots__ = ("sha256", "size", "data")
    SHA256_FIELD_NUMBER: _ClassVar[int]
    SIZE_FIELD_NUMBER: _ClassVar[int]
    DATA_FIELD_NUMBER: _ClassVar[int]
    sha256: str
    size: int
    data: bytes
    def __init__(self, sha256: _Optional[str] = ..., size: _Optional[int] = ..., data: _Optional[bytes] = ...) -> None: ...

class PredictSpec(_message.Message):
    __slots__ = ("model_sha256", "image_sha256", "image_size_bytes", "confidence", "image_size", "device")
    MODEL_SHA256_FIELD_NUMBER: _ClassVar[int]
    IMAGE_SHA256_FIELD_NUMBER: _ClassVar[int]
    IMAGE_SIZE_BYTES_FIELD_NUMBER: _ClassVar[int]
    CONFIDENCE_FIELD_NUMBER: _ClassVar[int]
    IMAGE_SIZE_FIELD_NUMBER: _ClassVar[int]
    DEVICE_FIELD_NUMBER: _ClassVar[int]
    model_sha256: str
    image_sha256: str
    image_size_bytes: int
    confidence: float
    image_size: int
    device: str
    def __init__(self, model_sha256: _Optional[str] = ..., image_sha256: _Optional[str] = ..., image_size_bytes: _Optional[int] = ..., confidence: _Optional[float] = ..., image_size: _Optional[int] = ..., device: _Optional[str] = ...) -> None: ...

class PredictChunk(_message.Message):
    __slots__ = ("spec", "data")
    SPEC_FIELD_NUMBER: _ClassVar[int]
    DATA_FIELD_NUMBER: _ClassVar[int]
    spec: PredictSpec
    data: bytes
    def __init__(self, spec: _Optional[_Union[PredictSpec, _Mapping]] = ..., data: _Optional[bytes] = ...) -> None: ...

class Detection(_message.Message):
    __slots__ = ("class_index", "confidence", "x", "y", "width", "height")
    CLASS_INDEX_FIELD_NUMBER: _ClassVar[int]
    CONFIDENCE_FIELD_NUMBER: _ClassVar[int]
    X_FIELD_NUMBER: _ClassVar[int]
    Y_FIELD_NUMBER: _ClassVar[int]
    WIDTH_FIELD_NUMBER: _ClassVar[int]
    HEIGHT_FIELD_NUMBER: _ClassVar[int]
    class_index: int
    confidence: float
    x: float
    y: float
    width: float
    height: float
    def __init__(self, class_index: _Optional[int] = ..., confidence: _Optional[float] = ..., x: _Optional[float] = ..., y: _Optional[float] = ..., width: _Optional[float] = ..., height: _Optional[float] = ...) -> None: ...

class MaskPoint(_message.Message):
    __slots__ = ("x", "y")
    X_FIELD_NUMBER: _ClassVar[int]
    Y_FIELD_NUMBER: _ClassVar[int]
    x: float
    y: float
    def __init__(self, x: _Optional[float] = ..., y: _Optional[float] = ...) -> None: ...

class MaskContour(_message.Message):
    __slots__ = ("points", "hole")
    POINTS_FIELD_NUMBER: _ClassVar[int]
    HOLE_FIELD_NUMBER: _ClassVar[int]
    points: _containers.RepeatedCompositeFieldContainer[MaskPoint]
    hole: bool
    def __init__(self, points: _Optional[_Iterable[_Union[MaskPoint, _Mapping]]] = ..., hole: bool = ...) -> None: ...

class InstanceMask(_message.Message):
    __slots__ = ("instance", "contours")
    INSTANCE_FIELD_NUMBER: _ClassVar[int]
    CONTOURS_FIELD_NUMBER: _ClassVar[int]
    instance: Detection
    contours: _containers.RepeatedCompositeFieldContainer[MaskContour]
    def __init__(self, instance: _Optional[_Union[Detection, _Mapping]] = ..., contours: _Optional[_Iterable[_Union[MaskContour, _Mapping]]] = ...) -> None: ...

class PoseKeypoint(_message.Message):
    __slots__ = ("index", "x", "y", "confidence")
    INDEX_FIELD_NUMBER: _ClassVar[int]
    X_FIELD_NUMBER: _ClassVar[int]
    Y_FIELD_NUMBER: _ClassVar[int]
    CONFIDENCE_FIELD_NUMBER: _ClassVar[int]
    index: int
    x: float
    y: float
    confidence: float
    def __init__(self, index: _Optional[int] = ..., x: _Optional[float] = ..., y: _Optional[float] = ..., confidence: _Optional[float] = ...) -> None: ...

class InstancePose(_message.Message):
    __slots__ = ("instance", "keypoints")
    INSTANCE_FIELD_NUMBER: _ClassVar[int]
    KEYPOINTS_FIELD_NUMBER: _ClassVar[int]
    instance: Detection
    keypoints: _containers.RepeatedCompositeFieldContainer[PoseKeypoint]
    def __init__(self, instance: _Optional[_Union[Detection, _Mapping]] = ..., keypoints: _Optional[_Iterable[_Union[PoseKeypoint, _Mapping]]] = ...) -> None: ...

class Prediction(_message.Message):
    __slots__ = ("names", "detections", "width", "height", "elapsed_ms", "limit_reached", "model_ms", "decode_ms", "runtime", "source_image_sha256", "instance_masks", "instance_poses")
    class RuntimeEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: str
        def __init__(self, key: _Optional[str] = ..., value: _Optional[str] = ...) -> None: ...
    NAMES_FIELD_NUMBER: _ClassVar[int]
    DETECTIONS_FIELD_NUMBER: _ClassVar[int]
    WIDTH_FIELD_NUMBER: _ClassVar[int]
    HEIGHT_FIELD_NUMBER: _ClassVar[int]
    ELAPSED_MS_FIELD_NUMBER: _ClassVar[int]
    LIMIT_REACHED_FIELD_NUMBER: _ClassVar[int]
    MODEL_MS_FIELD_NUMBER: _ClassVar[int]
    DECODE_MS_FIELD_NUMBER: _ClassVar[int]
    RUNTIME_FIELD_NUMBER: _ClassVar[int]
    SOURCE_IMAGE_SHA256_FIELD_NUMBER: _ClassVar[int]
    INSTANCE_MASKS_FIELD_NUMBER: _ClassVar[int]
    INSTANCE_POSES_FIELD_NUMBER: _ClassVar[int]
    names: _containers.RepeatedScalarFieldContainer[str]
    detections: _containers.RepeatedCompositeFieldContainer[Detection]
    width: int
    height: int
    elapsed_ms: float
    limit_reached: bool
    model_ms: float
    decode_ms: float
    runtime: _containers.ScalarMap[str, str]
    source_image_sha256: str
    instance_masks: _containers.RepeatedCompositeFieldContainer[InstanceMask]
    instance_poses: _containers.RepeatedCompositeFieldContainer[InstancePose]
    def __init__(self, names: _Optional[_Iterable[str]] = ..., detections: _Optional[_Iterable[_Union[Detection, _Mapping]]] = ..., width: _Optional[int] = ..., height: _Optional[int] = ..., elapsed_ms: _Optional[float] = ..., limit_reached: bool = ..., model_ms: _Optional[float] = ..., decode_ms: _Optional[float] = ..., runtime: _Optional[_Mapping[str, str]] = ..., source_image_sha256: _Optional[str] = ..., instance_masks: _Optional[_Iterable[_Union[InstanceMask, _Mapping]]] = ..., instance_poses: _Optional[_Iterable[_Union[InstancePose, _Mapping]]] = ...) -> None: ...
