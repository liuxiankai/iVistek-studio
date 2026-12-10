from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Rect(Config):
    x: Unit
    y: Unit
    width: Unit
    height: Unit

    @model_validator(mode="after")
    def bounds(self) -> Self:
        if (
            not self.width
            or not self.height
            or self.x + self.width > 1.000001
            or self.y + self.height > 1.000001
        ):
            raise ValueError("区域必须是画面内有效的矩形")
        return self

    def contains_center(self, box: "Rect") -> bool:
        return (
            self.x <= box.x + box.width / 2 <= self.x + self.width
            and self.y <= box.y + box.height / 2 <= self.y + self.height
        )
