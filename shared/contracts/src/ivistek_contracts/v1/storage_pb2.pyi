from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class StorageRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class StorageBucket(_message.Message):
    __slots__ = ("path", "files", "bytes")
    PATH_FIELD_NUMBER: _ClassVar[int]
    FILES_FIELD_NUMBER: _ClassVar[int]
    BYTES_FIELD_NUMBER: _ClassVar[int]
    path: str
    files: int
    bytes: int
    def __init__(self, path: _Optional[str] = ..., files: _Optional[int] = ..., bytes: _Optional[int] = ...) -> None: ...

class StorageReply(_message.Message):
    __slots__ = ("service_id", "role", "data_directory", "disk_free_bytes", "total_bytes", "buckets", "complete", "skipped", "measured_at")
    SERVICE_ID_FIELD_NUMBER: _ClassVar[int]
    ROLE_FIELD_NUMBER: _ClassVar[int]
    DATA_DIRECTORY_FIELD_NUMBER: _ClassVar[int]
    DISK_FREE_BYTES_FIELD_NUMBER: _ClassVar[int]
    TOTAL_BYTES_FIELD_NUMBER: _ClassVar[int]
    BUCKETS_FIELD_NUMBER: _ClassVar[int]
    COMPLETE_FIELD_NUMBER: _ClassVar[int]
    SKIPPED_FIELD_NUMBER: _ClassVar[int]
    MEASURED_AT_FIELD_NUMBER: _ClassVar[int]
    service_id: str
    role: str
    data_directory: str
    disk_free_bytes: int
    total_bytes: int
    buckets: _containers.RepeatedCompositeFieldContainer[StorageBucket]
    complete: bool
    skipped: int
    measured_at: str
    def __init__(self, service_id: _Optional[str] = ..., role: _Optional[str] = ..., data_directory: _Optional[str] = ..., disk_free_bytes: _Optional[int] = ..., total_bytes: _Optional[int] = ..., buckets: _Optional[_Iterable[_Union[StorageBucket, _Mapping]]] = ..., complete: bool = ..., skipped: _Optional[int] = ..., measured_at: _Optional[str] = ...) -> None: ...
