"""Fixed-camera white-label placement demo. No model, filenames or device access."""

import base64

import cv2
import numpy as np
from ivistek_plugin_sdk import Capabilities, Category, EndContext, Observation, SceneResult
from ivistek_plugin_sdk.image import Check, ImageInspectionDetails, Overlay, Point
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class Region(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    x: float = Field(ge=0, lt=1)
    y: float = Field(ge=0, lt=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def bounds(self) -> "Region":
        if self.x + self.width > 1 or self.y + self.height > 1:
            raise ValueError("区域不能超出画面")
        return self

    def overlay(self, label: str, role: str = "reference") -> Overlay:
        return Overlay.model_validate(
            {
                "label": label,
                "role": role,
                "points": [
                    {"x": self.x, "y": self.y},
                    {"x": self.x + self.width, "y": self.y},
                    {"x": self.x + self.width, "y": self.y + self.height},
                    {"x": self.x, "y": self.y + self.height},
                ],
            }
        )


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    search: Region = Region(x=0.52, y=0.43, width=0.34, height=0.39)
    allowed: Region = Region(x=0.56, y=0.50, width=0.26, height=0.275)
    angle_tolerance: float = Field(default=5, ge=0, le=45)
    reference_angle: float = Field(default=0, ge=-90, le=90)
    offset_tolerance: float = Field(default=0.20, ge=0, le=0.5)
    min_area_ratio: float = Field(default=0.12, gt=0, lt=1)

    @model_validator(mode="after")
    def nested(self) -> "Settings":
        a, s = self.allowed, self.search
        if (
            a.x < s.x
            or a.y < s.y
            or a.x + a.width > s.x + s.width
            or a.y + a.height > s.y + s.height
        ):
            raise ValueError("搜索区域必须包含允许贴标区域")
        return self


class LabelScene:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def evaluate(self, observation: Observation) -> SceneResult:
        if observation.task != "image" or not observation.image_base64 or observation.truncated:
            raise ValueError("需要完整图片观测")
        content = base64.b64decode(observation.image_base64, validate=True)
        image = cv2.imdecode(np.frombuffer(content, np.uint8), cv2.IMREAD_COLOR)
        if image is None or max(image.shape[:2]) > 1280:
            raise ValueError("图片无效或超过尺寸限制")
        height, width = image.shape[:2]
        s, a = self.settings.search, self.settings.allowed
        x, y = int(s.x * width), int(s.y * height)
        crop = image[y : int((s.y + s.height) * height), x : int((s.x + s.width) * width)]
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        green = cv2.inRange(hsv, (30, 65, 35), (95, 255, 255))
        checks: list[Check] = []
        overlays = [s.overlay("标签搜索范围"), a.overlay("允许贴标区域")]
        if np.count_nonzero(green) / green.size < 0.25:
            checks.append(
                Check(
                    name="画面有效性",
                    status="unknown",
                    message="未找到足够的绿色板面，请检查图片与区域配置",
                )
            )
            return self.result(checks, overlays)
        white = cv2.inRange(hsv, (0, 0, 155), (180, 85, 255))
        # Remove thin silkscreen lines before contour measurement. Scale with input resolution.
        kernel = max(3, round(width / 180)) | 1
        mask = cv2.morphologyEx(white, cv2.MORPH_OPEN, np.ones((kernel, kernel), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        minimum = self.settings.min_area_ratio * a.width * a.height * width * height
        candidates = [c for c in contours if cv2.contourArea(c) >= minimum]
        if not candidates:
            checks.append(
                Check(
                    name="标签存在", status="fail", message="漏贴：搜索范围内未检测到完整白色标签"
                )
            )
            overlays.append(a.overlay("漏贴位置", "issue"))
            return self.result(checks, overlays)
        if len(candidates) != 1:
            checks.append(
                Check(name="标签定位", status="unknown", message="发现多个标签候选，无法唯一定位")
            )
            return self.result(checks, overlays)
        rect = cv2.minAreaRect(candidates[0])
        (cx, cy), (rw, rh), angle = rect
        if min(rw, rh) < 1 or max(rw, rh) / min(rw, rh) < 1.2:
            checks.append(
                Check(
                    name="标签定位",
                    status="unknown",
                    message="白色区域形状不符合矩形标签，请检查反光或遮挡",
                )
            )
            return self.result(checks, overlays)
        angle = angle if rw >= rh else angle - 90
        relative = abs((angle - self.settings.reference_angle + 90) % 180 - 90)
        corners = cv2.boxPoints(rect)
        points = tuple(
            Point(x=float((corners[i, 0] + x) / width), y=float((corners[i, 1] + y) / height))
            for i in range(4)
        )
        angle_ok = relative <= self.settings.angle_tolerance
        dx = ((cx + x) / width - (a.x + a.width / 2)) / a.width
        dy = ((cy + y) / height - (a.y + a.height / 2)) / a.height
        offset_ok = max(abs(dx), abs(dy)) <= self.settings.offset_tolerance
        sides = []
        for name, outside in [
            ("左", any(p.x < a.x for p in points)),
            ("右", any(p.x > a.x + a.width for p in points)),
            ("上", any(p.y < a.y for p in points)),
            ("下", any(p.y > a.y + a.height for p in points)),
        ]:
            if outside:
                sides.append(name)
        checks.extend(
            [
                Check(name="标签存在", status="pass", message="已检测到白色标签"),
                Check(
                    name="贴标角度",
                    status="pass" if angle_ok else "fail",
                    message=f"{'角度正常' if angle_ok else '贴歪'}：偏转 {relative:.1f}°，允许 ≤ {self.settings.angle_tolerance:g}°",
                ),
                Check(
                    name="贴标位置",
                    status="pass" if offset_ok and not sides else "fail",
                    message=f"{'位置正常' if offset_ok and not sides else '贴偏'}：中心横向偏移 {dx:+.1%}，纵向偏移 {dy:+.1%}（相对允许区域）；"
                    + (f"超出{'、'.join(sides)}边界" if sides else "未超出边界"),
                ),
            ]
        )
        overlays.append(
            Overlay(
                label="标签轮廓",
                role="target" if angle_ok and offset_ok and not sides else "issue",
                points=points,
            )
        )
        return self.result(checks, overlays)

    @staticmethod
    def result(checks: list[Check], overlays: list[Overlay]) -> SceneResult:
        unknown = any(c.status == "unknown" for c in checks)
        failed = [c.message for c in checks if c.status == "fail"]
        return SceneResult(
            outcome="incomplete" if unknown else "fail" if failed else "pass",
            terminal=not unknown,
            message="无法判定，请检查画面或配置"
            if unknown
            else "；".join(failed)[:300]
            if failed
            else "标签存在，角度与位置符合设置要求",
            counts={},
            details=ImageInspectionDetails(
                checks=tuple(checks),
                overlays=tuple(overlays),
                note="按配置的搜索区域、允许区域和容差判定；检测对象应保持固定位置。",
            ).model_dump(mode="json"),
        )

    def finish(self, context: EndContext) -> dict[str, JsonValue]:
        return {}

    def close(self) -> None:
        pass


class LabelPlugin:
    id = "label_placement"
    version = "0.2.0"
    api_version = 4
    config_version = 1
    result_version = 1
    name = "贴标位置检查"
    description = "检查固定区域内白色标签的存在、角度与位置，无需训练模型。"
    tasks = ("image",)
    capabilities = Capabilities(inputs=("image",), can_complete=True)

    def validate(
        self, config: dict[str, JsonValue], categories: tuple[Category, ...]
    ) -> dict[str, JsonValue]:
        if categories:
            raise ValueError("图像测量不使用模型类别")
        return Settings.model_validate(config).model_dump(mode="json")

    def create(self, config: dict[str, JsonValue], categories: tuple[Category, ...]) -> LabelScene:
        return LabelScene(Settings.model_validate(self.validate(config, categories)))
