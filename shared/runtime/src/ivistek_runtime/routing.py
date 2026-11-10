"""Bounded routing metadata transported without interpreting business attributes."""

from typing import Annotated

from pydantic import Field, StringConstraints

RouteCode = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,60}$", strict=True)]
AttributeKey = Annotated[
    str,
    StringConstraints(
        pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,59}$", strip_whitespace=False, strict=True
    ),
]
AttributeValue = Annotated[
    str,
    StringConstraints(
        min_length=1,
        max_length=100,
        pattern=r"^[^\x00-\x1f\x7f]+$",
        strip_whitespace=True,
        strict=True,
    ),
]
Attributes = Annotated[dict[AttributeKey, AttributeValue], Field(max_length=16)]
