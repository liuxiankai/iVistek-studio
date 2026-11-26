from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class StationIdentity(_message.Message):
    __slots__ = ("station_id", "registration_key", "boot_id")
    STATION_ID_FIELD_NUMBER: _ClassVar[int]
    REGISTRATION_KEY_FIELD_NUMBER: _ClassVar[int]
    BOOT_ID_FIELD_NUMBER: _ClassVar[int]
    station_id: str
    registration_key: str
    boot_id: str
    def __init__(self, station_id: _Optional[str] = ..., registration_key: _Optional[str] = ..., boot_id: _Optional[str] = ...) -> None: ...

class VideoSource(_message.Message):
    __slots__ = ("id", "name", "kind", "address", "username", "password", "enabled", "loop", "preview_fps", "preview_width")
    ID_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    ADDRESS_FIELD_NUMBER: _ClassVar[int]
    USERNAME_FIELD_NUMBER: _ClassVar[int]
    PASSWORD_FIELD_NUMBER: _ClassVar[int]
    ENABLED_FIELD_NUMBER: _ClassVar[int]
    LOOP_FIELD_NUMBER: _ClassVar[int]
    PREVIEW_FPS_FIELD_NUMBER: _ClassVar[int]
    PREVIEW_WIDTH_FIELD_NUMBER: _ClassVar[int]
    id: str
    name: str
    kind: str
    address: str
    username: str
    password: str
    enabled: bool
    loop: bool
    preview_fps: int
    preview_width: int
    def __init__(self, id: _Optional[str] = ..., name: _Optional[str] = ..., kind: _Optional[str] = ..., address: _Optional[str] = ..., username: _Optional[str] = ..., password: _Optional[str] = ..., enabled: bool = ..., loop: bool = ..., preview_fps: _Optional[int] = ..., preview_width: _Optional[int] = ...) -> None: ...

class SourceStatus(_message.Message):
    __slots__ = ("source_id", "state", "error_code", "width", "height")
    SOURCE_ID_FIELD_NUMBER: _ClassVar[int]
    STATE_FIELD_NUMBER: _ClassVar[int]
    ERROR_CODE_FIELD_NUMBER: _ClassVar[int]
    WIDTH_FIELD_NUMBER: _ClassVar[int]
    HEIGHT_FIELD_NUMBER: _ClassVar[int]
    source_id: str
    state: str
    error_code: str
    width: int
    height: int
    def __init__(self, source_id: _Optional[str] = ..., state: _Optional[str] = ..., error_code: _Optional[str] = ..., width: _Optional[int] = ..., height: _Optional[int] = ...) -> None: ...

class StationHeartbeat(_message.Message):
    __slots__ = ("identity", "hostname", "os", "agent_version", "protocol_major", "applied_revision", "sources", "config_error", "detection_statuses", "detection_protocol", "field_protocol", "field_revision", "field_state", "field_error", "diagnostic_protocol", "field_metrics_json", "diagnostic_report", "diagnostic_live_json")
    IDENTITY_FIELD_NUMBER: _ClassVar[int]
    HOSTNAME_FIELD_NUMBER: _ClassVar[int]
    OS_FIELD_NUMBER: _ClassVar[int]
    AGENT_VERSION_FIELD_NUMBER: _ClassVar[int]
    PROTOCOL_MAJOR_FIELD_NUMBER: _ClassVar[int]
    APPLIED_REVISION_FIELD_NUMBER: _ClassVar[int]
    SOURCES_FIELD_NUMBER: _ClassVar[int]
    CONFIG_ERROR_FIELD_NUMBER: _ClassVar[int]
    DETECTION_STATUSES_FIELD_NUMBER: _ClassVar[int]
    DETECTION_PROTOCOL_FIELD_NUMBER: _ClassVar[int]
    FIELD_PROTOCOL_FIELD_NUMBER: _ClassVar[int]
    FIELD_REVISION_FIELD_NUMBER: _ClassVar[int]
    FIELD_STATE_FIELD_NUMBER: _ClassVar[int]
    FIELD_ERROR_FIELD_NUMBER: _ClassVar[int]
    DIAGNOSTIC_PROTOCOL_FIELD_NUMBER: _ClassVar[int]
    FIELD_METRICS_JSON_FIELD_NUMBER: _ClassVar[int]
    DIAGNOSTIC_REPORT_FIELD_NUMBER: _ClassVar[int]
    DIAGNOSTIC_LIVE_JSON_FIELD_NUMBER: _ClassVar[int]
    identity: StationIdentity
    hostname: str
    os: str
    agent_version: str
    protocol_major: int
    applied_revision: int
    sources: _containers.RepeatedCompositeFieldContainer[SourceStatus]
    config_error: str
    detection_statuses: _containers.RepeatedCompositeFieldContainer[DetectionCaptureStatus]
    detection_protocol: int
    field_protocol: int
    field_revision: int
    field_state: str
    field_error: str
    diagnostic_protocol: int
    field_metrics_json: str
    diagnostic_report: DiagnosticReport
    diagnostic_live_json: str
    def __init__(self, identity: _Optional[_Union[StationIdentity, _Mapping]] = ..., hostname: _Optional[str] = ..., os: _Optional[str] = ..., agent_version: _Optional[str] = ..., protocol_major: _Optional[int] = ..., applied_revision: _Optional[int] = ..., sources: _Optional[_Iterable[_Union[SourceStatus, _Mapping]]] = ..., config_error: _Optional[str] = ..., detection_statuses: _Optional[_Iterable[_Union[DetectionCaptureStatus, _Mapping]]] = ..., detection_protocol: _Optional[int] = ..., field_protocol: _Optional[int] = ..., field_revision: _Optional[int] = ..., field_state: _Optional[str] = ..., field_error: _Optional[str] = ..., diagnostic_protocol: _Optional[int] = ..., field_metrics_json: _Optional[str] = ..., diagnostic_report: _Optional[_Union[DiagnosticReport, _Mapping]] = ..., diagnostic_live_json: _Optional[str] = ...) -> None: ...

class DetectionCapture(_message.Message):
    __slots__ = ("session_id", "source_id", "fps", "width")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    SOURCE_ID_FIELD_NUMBER: _ClassVar[int]
    FPS_FIELD_NUMBER: _ClassVar[int]
    WIDTH_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    source_id: str
    fps: int
    width: int
    def __init__(self, session_id: _Optional[str] = ..., source_id: _Optional[str] = ..., fps: _Optional[int] = ..., width: _Optional[int] = ...) -> None: ...

class DetectionCaptureStatus(_message.Message):
    __slots__ = ("session_id", "status")
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    session_id: str
    status: SourceStatus
    def __init__(self, session_id: _Optional[str] = ..., status: _Optional[_Union[SourceStatus, _Mapping]] = ...) -> None: ...

class StationAssignment(_message.Message):
    __slots__ = ("protocol_major", "revision", "enabled", "sources", "preview_sources", "preview_lease_seconds", "detection_captures", "field_revision", "field_config_json", "diagnostic_task", "video_sources", "diagnostic_live_json")
    PROTOCOL_MAJOR_FIELD_NUMBER: _ClassVar[int]
    REVISION_FIELD_NUMBER: _ClassVar[int]
    ENABLED_FIELD_NUMBER: _ClassVar[int]
    SOURCES_FIELD_NUMBER: _ClassVar[int]
    PREVIEW_SOURCES_FIELD_NUMBER: _ClassVar[int]
    PREVIEW_LEASE_SECONDS_FIELD_NUMBER: _ClassVar[int]
    DETECTION_CAPTURES_FIELD_NUMBER: _ClassVar[int]
    FIELD_REVISION_FIELD_NUMBER: _ClassVar[int]
    FIELD_CONFIG_JSON_FIELD_NUMBER: _ClassVar[int]
    DIAGNOSTIC_TASK_FIELD_NUMBER: _ClassVar[int]
    VIDEO_SOURCES_FIELD_NUMBER: _ClassVar[int]
    DIAGNOSTIC_LIVE_JSON_FIELD_NUMBER: _ClassVar[int]
    protocol_major: int
    revision: int
    enabled: bool
    sources: _containers.RepeatedCompositeFieldContainer[VideoSource]
    preview_sources: _containers.RepeatedScalarFieldContainer[str]
    preview_lease_seconds: int
    detection_captures: _containers.RepeatedCompositeFieldContainer[DetectionCapture]
    field_revision: int
    field_config_json: str
    diagnostic_task: DiagnosticTask
    video_sources: _containers.RepeatedScalarFieldContainer[str]
    diagnostic_live_json: str
    def __init__(self, protocol_major: _Optional[int] = ..., revision: _Optional[int] = ..., enabled: bool = ..., sources: _Optional[_Iterable[_Union[VideoSource, _Mapping]]] = ..., preview_sources: _Optional[_Iterable[str]] = ..., preview_lease_seconds: _Optional[int] = ..., detection_captures: _Optional[_Iterable[_Union[DetectionCapture, _Mapping]]] = ..., field_revision: _Optional[int] = ..., field_config_json: _Optional[str] = ..., diagnostic_task: _Optional[_Union[DiagnosticTask, _Mapping]] = ..., video_sources: _Optional[_Iterable[str]] = ..., diagnostic_live_json: _Optional[str] = ...) -> None: ...

class DiagnosticTask(_message.Message):
    __slots__ = ("id", "field_revision", "transport", "command_json", "expires_at", "connection_id")
    ID_FIELD_NUMBER: _ClassVar[int]
    FIELD_REVISION_FIELD_NUMBER: _ClassVar[int]
    TRANSPORT_FIELD_NUMBER: _ClassVar[int]
    COMMAND_JSON_FIELD_NUMBER: _ClassVar[int]
    EXPIRES_AT_FIELD_NUMBER: _ClassVar[int]
    CONNECTION_ID_FIELD_NUMBER: _ClassVar[int]
    id: str
    field_revision: int
    transport: str
    command_json: str
    expires_at: float
    connection_id: str
    def __init__(self, id: _Optional[str] = ..., field_revision: _Optional[int] = ..., transport: _Optional[str] = ..., command_json: _Optional[str] = ..., expires_at: _Optional[float] = ..., connection_id: _Optional[str] = ...) -> None: ...

class DiagnosticReport(_message.Message):
    __slots__ = ("id", "error_code", "reply_json", "elapsed_ms")
    ID_FIELD_NUMBER: _ClassVar[int]
    ERROR_CODE_FIELD_NUMBER: _ClassVar[int]
    REPLY_JSON_FIELD_NUMBER: _ClassVar[int]
    ELAPSED_MS_FIELD_NUMBER: _ClassVar[int]
    id: str
    error_code: str
    reply_json: str
    elapsed_ms: float
    def __init__(self, id: _Optional[str] = ..., error_code: _Optional[str] = ..., reply_json: _Optional[str] = ..., elapsed_ms: _Optional[float] = ...) -> None: ...

class FieldCommandRequest(_message.Message):
    __slots__ = ("identity", "field_revision", "command_json")
    IDENTITY_FIELD_NUMBER: _ClassVar[int]
    FIELD_REVISION_FIELD_NUMBER: _ClassVar[int]
    COMMAND_JSON_FIELD_NUMBER: _ClassVar[int]
    identity: StationIdentity
    field_revision: int
    command_json: str
    def __init__(self, identity: _Optional[_Union[StationIdentity, _Mapping]] = ..., field_revision: _Optional[int] = ..., command_json: _Optional[str] = ...) -> None: ...

class FieldReply(_message.Message):
    __slots__ = ("payload_json",)
    PAYLOAD_JSON_FIELD_NUMBER: _ClassVar[int]
    payload_json: str
    def __init__(self, payload_json: _Optional[str] = ...) -> None: ...

class StationFrame(_message.Message):
    __slots__ = ("identity", "revision", "source_id", "sequence", "jpeg", "session_id", "capture_time_ms")
    IDENTITY_FIELD_NUMBER: _ClassVar[int]
    REVISION_FIELD_NUMBER: _ClassVar[int]
    SOURCE_ID_FIELD_NUMBER: _ClassVar[int]
    SEQUENCE_FIELD_NUMBER: _ClassVar[int]
    JPEG_FIELD_NUMBER: _ClassVar[int]
    SESSION_ID_FIELD_NUMBER: _ClassVar[int]
    CAPTURE_TIME_MS_FIELD_NUMBER: _ClassVar[int]
    identity: StationIdentity
    revision: int
    source_id: str
    sequence: int
    jpeg: bytes
    session_id: str
    capture_time_ms: float
    def __init__(self, identity: _Optional[_Union[StationIdentity, _Mapping]] = ..., revision: _Optional[int] = ..., source_id: _Optional[str] = ..., sequence: _Optional[int] = ..., jpeg: _Optional[bytes] = ..., session_id: _Optional[str] = ..., capture_time_ms: _Optional[float] = ...) -> None: ...

class StationFrameAck(_message.Message):
    __slots__ = ("accepted",)
    ACCEPTED_FIELD_NUMBER: _ClassVar[int]
    accepted: bool
    def __init__(self, accepted: bool = ...) -> None: ...

class VideoFragment(_message.Message):
    __slots__ = ("identity", "revision", "source_id", "epoch", "sequence", "keyframe", "init", "data")
    IDENTITY_FIELD_NUMBER: _ClassVar[int]
    REVISION_FIELD_NUMBER: _ClassVar[int]
    SOURCE_ID_FIELD_NUMBER: _ClassVar[int]
    EPOCH_FIELD_NUMBER: _ClassVar[int]
    SEQUENCE_FIELD_NUMBER: _ClassVar[int]
    KEYFRAME_FIELD_NUMBER: _ClassVar[int]
    INIT_FIELD_NUMBER: _ClassVar[int]
    DATA_FIELD_NUMBER: _ClassVar[int]
    identity: StationIdentity
    revision: int
    source_id: str
    epoch: str
    sequence: int
    keyframe: bool
    init: bool
    data: bytes
    def __init__(self, identity: _Optional[_Union[StationIdentity, _Mapping]] = ..., revision: _Optional[int] = ..., source_id: _Optional[str] = ..., epoch: _Optional[str] = ..., sequence: _Optional[int] = ..., keyframe: bool = ..., init: bool = ..., data: _Optional[bytes] = ...) -> None: ...
