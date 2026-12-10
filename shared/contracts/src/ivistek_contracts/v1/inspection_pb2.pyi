from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class InspectionAck(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class DeviceGpu(_message.Message):
    __slots__ = ("name", "utilization", "used_mib", "total_mib")
    NAME_FIELD_NUMBER: _ClassVar[int]
    UTILIZATION_FIELD_NUMBER: _ClassVar[int]
    USED_MIB_FIELD_NUMBER: _ClassVar[int]
    TOTAL_MIB_FIELD_NUMBER: _ClassVar[int]
    name: str
    utilization: int
    used_mib: int
    total_mib: int
    def __init__(self, name: _Optional[str] = ..., utilization: _Optional[int] = ..., used_mib: _Optional[int] = ..., total_mib: _Optional[int] = ...) -> None: ...

class DeviceReport(_message.Message):
    __slots__ = ("device_id", "cpu_percent", "memory_used", "memory_total", "gpus", "applied")
    class AppliedEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: int
        def __init__(self, key: _Optional[str] = ..., value: _Optional[int] = ...) -> None: ...
    DEVICE_ID_FIELD_NUMBER: _ClassVar[int]
    CPU_PERCENT_FIELD_NUMBER: _ClassVar[int]
    MEMORY_USED_FIELD_NUMBER: _ClassVar[int]
    MEMORY_TOTAL_FIELD_NUMBER: _ClassVar[int]
    GPUS_FIELD_NUMBER: _ClassVar[int]
    APPLIED_FIELD_NUMBER: _ClassVar[int]
    device_id: str
    cpu_percent: float
    memory_used: int
    memory_total: int
    gpus: _containers.RepeatedCompositeFieldContainer[DeviceGpu]
    applied: _containers.ScalarMap[str, int]
    def __init__(self, device_id: _Optional[str] = ..., cpu_percent: _Optional[float] = ..., memory_used: _Optional[int] = ..., memory_total: _Optional[int] = ..., gpus: _Optional[_Iterable[_Union[DeviceGpu, _Mapping]]] = ..., applied: _Optional[_Mapping[str, int]] = ...) -> None: ...

class CameraBinding(_message.Message):
    __slots__ = ("id", "source")
    ID_FIELD_NUMBER: _ClassVar[int]
    SOURCE_FIELD_NUMBER: _ClassVar[int]
    id: str
    source: str
    def __init__(self, id: _Optional[str] = ..., source: _Optional[str] = ...) -> None: ...

class AppBinding(_message.Message):
    __slots__ = ("id", "version", "camera_id", "mode", "sample_fps")
    ID_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    CAMERA_ID_FIELD_NUMBER: _ClassVar[int]
    MODE_FIELD_NUMBER: _ClassVar[int]
    SAMPLE_FPS_FIELD_NUMBER: _ClassVar[int]
    id: str
    version: int
    camera_id: str
    mode: str
    sample_fps: float
    def __init__(self, id: _Optional[str] = ..., version: _Optional[int] = ..., camera_id: _Optional[str] = ..., mode: _Optional[str] = ..., sample_fps: _Optional[float] = ...) -> None: ...

class DevicePlan(_message.Message):
    __slots__ = ("cameras", "applications", "snapshot_id", "snapshot_camera")
    CAMERAS_FIELD_NUMBER: _ClassVar[int]
    APPLICATIONS_FIELD_NUMBER: _ClassVar[int]
    SNAPSHOT_ID_FIELD_NUMBER: _ClassVar[int]
    SNAPSHOT_CAMERA_FIELD_NUMBER: _ClassVar[int]
    cameras: _containers.RepeatedCompositeFieldContainer[CameraBinding]
    applications: _containers.RepeatedCompositeFieldContainer[AppBinding]
    snapshot_id: str
    snapshot_camera: str
    def __init__(self, cameras: _Optional[_Iterable[_Union[CameraBinding, _Mapping]]] = ..., applications: _Optional[_Iterable[_Union[AppBinding, _Mapping]]] = ..., snapshot_id: _Optional[str] = ..., snapshot_camera: _Optional[str] = ...) -> None: ...

class CameraSample(_message.Message):
    __slots__ = ("device_id", "snapshot_id", "jpeg", "error")
    DEVICE_ID_FIELD_NUMBER: _ClassVar[int]
    SNAPSHOT_ID_FIELD_NUMBER: _ClassVar[int]
    JPEG_FIELD_NUMBER: _ClassVar[int]
    ERROR_FIELD_NUMBER: _ClassVar[int]
    device_id: str
    snapshot_id: str
    jpeg: bytes
    error: str
    def __init__(self, device_id: _Optional[str] = ..., snapshot_id: _Optional[str] = ..., jpeg: _Optional[bytes] = ..., error: _Optional[str] = ...) -> None: ...

class Cycle(_message.Message):
    __slots__ = ("application_id", "request_id", "device_id", "version", "error")
    APPLICATION_ID_FIELD_NUMBER: _ClassVar[int]
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    DEVICE_ID_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    ERROR_FIELD_NUMBER: _ClassVar[int]
    application_id: str
    request_id: str
    device_id: str
    version: int
    error: str
    def __init__(self, application_id: _Optional[str] = ..., request_id: _Optional[str] = ..., device_id: _Optional[str] = ..., version: _Optional[int] = ..., error: _Optional[str] = ...) -> None: ...

class InspectionFrame(_message.Message):
    __slots__ = ("cycle", "image", "sequence")
    CYCLE_FIELD_NUMBER: _ClassVar[int]
    IMAGE_FIELD_NUMBER: _ClassVar[int]
    SEQUENCE_FIELD_NUMBER: _ClassVar[int]
    cycle: Cycle
    image: bytes
    sequence: int
    def __init__(self, cycle: _Optional[_Union[Cycle, _Mapping]] = ..., image: _Optional[bytes] = ..., sequence: _Optional[int] = ...) -> None: ...

class InspectionReply(_message.Message):
    __slots__ = ("result_json",)
    RESULT_JSON_FIELD_NUMBER: _ClassVar[int]
    result_json: str
    def __init__(self, result_json: _Optional[str] = ...) -> None: ...
