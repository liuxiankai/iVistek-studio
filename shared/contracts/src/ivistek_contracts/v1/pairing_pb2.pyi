from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional

DESCRIPTOR: _descriptor.FileDescriptor

class PairingRequest(_message.Message):
    __slots__ = ("code", "station_id", "platform_id")
    CODE_FIELD_NUMBER: _ClassVar[int]
    STATION_ID_FIELD_NUMBER: _ClassVar[int]
    PLATFORM_ID_FIELD_NUMBER: _ClassVar[int]
    code: str
    station_id: str
    platform_id: str
    def __init__(self, code: _Optional[str] = ..., station_id: _Optional[str] = ..., platform_id: _Optional[str] = ...) -> None: ...

class PairingReply(_message.Message):
    __slots__ = ("platform_id", "credential")
    PLATFORM_ID_FIELD_NUMBER: _ClassVar[int]
    CREDENTIAL_FIELD_NUMBER: _ClassVar[int]
    platform_id: str
    credential: str
    def __init__(self, platform_id: _Optional[str] = ..., credential: _Optional[str] = ...) -> None: ...
