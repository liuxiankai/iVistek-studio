"""Bounded SSE decoding and safe, actionable provider diagnostics."""

import json
import time
from collections.abc import Callable
from typing import Protocol

from ..projects.models import BusinessError


class Stream(Protocol):
    def read1(self, size: int = -1) -> bytes: ...


def error_hint(raw: bytes) -> str:
    """Never expose raw provider text: gateways sometimes echo credentials or prompts."""
    try:
        value = json.loads(raw)
        error = value.get("error", value) if isinstance(value, dict) else {}
        if not isinstance(error, dict):
            return ""
        message = str(error.get("message", "")).lower()
        parameter = error.get("param")
        code = error.get("code")
        kind = error.get("type")
        if "stream=true" in message or "non-streaming" in message:
            return "该通道要求流式请求（stream=true）"
        for field, label in (
            ("response_format", "JSON 输出格式 response_format"),
            ("max_tokens", "输出长度 max_tokens"),
            ("max_completion_tokens", "输出长度 max_completion_tokens"),
            ("image_url", "图片输入 image_url"),
        ):
            if parameter == field or field in message:
                return f"服务商拒绝了{label}参数，请核对所选模型的接口支持范围"
        if code in ("invalid_api_key", "authentication_error"):
            return "服务商未接受当前 API 密钥"
        if code in ("insufficient_quota", "rate_limit_exceeded"):
            return "服务商额度不足或请求频率超限"
        if code == "model_not_found":
            return "所选模型不存在或当前账户没有访问权限"
        if code in (
            "server_error",
            "internal_error",
            "internal_server_error",
            "upstream_error",
        ) or kind in ("server_error", "internal_error", "upstream_error"):
            return "服务商或其上游服务内部错误，请稍后重试或检查服务商状态"
        if code in ("timeout", "request_timeout", "upstream_timeout") or "timed out" in message:
            return "服务商等待上游响应超时，请稍后重试"
        if code in ("overloaded_error", "service_unavailable") or kind == "overloaded_error":
            return "服务商当前繁忙或暂不可用，请稍后重试"
        if "too many images" in message or "maximum number of images" in message:
            return "参考图片数量超过所选模型的限制，请减少本次任务的类别或参考图片"
        if code == "context_length_exceeded":
            return "图片和参考资料超过模型上下文限制，请减少本次任务的类别或参考图片"
    except (ValueError, TypeError):
        pass
    return ""


def read_completion(
    stream: Stream,
    deadline: float,
    limit: int = 2_000_000,
    on_content: Callable[[str], None] | None = None,
) -> dict:
    """Require both a final choice and DONE; incomplete streams never become annotations."""
    pending = b""
    data: list[bytes] = []
    content: list[str] = []
    usage: dict = {}
    finish: str | None = None
    consumed = 0
    while True:
        if time.monotonic() >= deadline:
            raise TimeoutError("stream deadline")
        chunk = stream.read1(min(65536, limit - consumed + 1))
        if not chunk:
            raise ValueError("incomplete stream")
        consumed += len(chunk)
        if consumed > limit:
            raise ValueError("response size")
        pending += chunk
        while b"\n" in pending:
            line, pending = pending.split(b"\n", 1)
            line = line.removesuffix(b"\r")
            if line.startswith(b"data:"):
                data.append(line[5:].removeprefix(b" "))
            elif not line and data:
                payload = b"\n".join(data)
                data = []
                if payload == b"[DONE]":
                    if finish is None:
                        raise ValueError("missing finish reason")
                    return {
                        "choices": [
                            {"finish_reason": finish, "message": {"content": "".join(content)}}
                        ],
                        "usage": usage,
                    }
                event = json.loads(payload)
                if not isinstance(event, dict):
                    raise ValueError("invalid stream event")
                if event.get("error") is not None:
                    hint = error_hint(payload) or "服务商在生成过程中报告错误"
                    raise BusinessError(502, f"AI 流式响应失败：{hint}。未自动重试。")
                if event.get("usage") is not None:
                    if not isinstance(event["usage"], dict):
                        raise ValueError("invalid usage")
                    usage = event["usage"]
                choices = event.get("choices", [])
                if not isinstance(choices, list):
                    raise ValueError("invalid stream choices")
                for choice in choices:
                    if not isinstance(choice, dict) or choice.get("index", 0) != 0:
                        raise ValueError("unexpected stream choice")
                    delta = choice.get("delta", {})
                    if not isinstance(delta, dict) or delta.get("refusal"):
                        raise ValueError("invalid delta or refusal")
                    text = delta.get("content")
                    if text is not None:
                        if not isinstance(text, str) or (finish is not None and text):
                            raise ValueError("invalid content")
                        content.append(text)
                        if text and on_content:
                            on_content(text)
                    reason = choice.get("finish_reason")
                    if reason is not None:
                        if not isinstance(reason, str) or finish is not None:
                            raise ValueError("invalid finish reason")
                        finish = reason
