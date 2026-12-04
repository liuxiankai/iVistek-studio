from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class InferenceEmpty(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class InferenceInfo(_message.Message):
    __slots__ = ("installed", "engine_version", "message")
    INSTALLED_FIELD_NUMBER: _ClassVar[int]
    ENGINE_VERSION_FIELD_NUMBER: _ClassVar[int]
    MESSAGE_FIELD_NUMBER: _ClassVar[int]
    installed: bool
    engine_version: str
    message: str
    def __init__(self, installed: bool = ..., engine_version: _Optional[str] = ..., message: _Optional[str] = ...) -> None: ...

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

class Prediction(_message.Message):
    __slots__ = ("names", "detections", "width", "height", "elapsed_ms", "limit_reached", "model_ms", "decode_ms", "runtime")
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
    names: _containers.RepeatedScalarFieldContainer[str]
    detections: _containers.RepeatedCompositeFieldContainer[Detection]
    width: int
    height: int
    elapsed_ms: float
    limit_reached: bool
    model_ms: float
    decode_ms: float
    runtime: _containers.ScalarMap[str, str]
    def __init__(self, names: _Optional[_Iterable[str]] = ..., detections: _Optional[_Iterable[_Union[Detection, _Mapping]]] = ..., width: _Optional[int] = ..., height: _Optional[int] = ..., elapsed_ms: _Optional[float] = ..., limit_reached: bool = ..., model_ms: _Optional[float] = ..., decode_ms: _Optional[float] = ..., runtime: _Optional[_Mapping[str, str]] = ...) -> None: ...
