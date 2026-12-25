"""Model provider registry: per-provider thinking parameter injection.

The frontend loads the list from GET /model-configs/providers and only
stores the provider id on ModelConfig; all provider-specific request
parameters are injected here so users never hand-write vendor JSON.

`thinking` maps the tri-state toggle (default/on/off) to ChatOpenAI kwargs:
- "default" injects nothing (follow the model's own default);
- None means the provider has no request-level switch (e.g. DeepSeek
  switches between deepseek-chat / deepseek-reasoner model names).
"""

from typing import Any

PROVIDERS: list[dict[str, Any]] = [
    {
        "id": "openai",
        "label": "OpenAI",
        # gpt-5 / o 系列按推理力度控制；minimal 为最接近关闭的档位
        "thinking": {
            "on": {"reasoning_effort": "medium"},
            "off": {"reasoning_effort": "minimal"},
        },
    },
    {
        "id": "deepseek",
        "label": "DeepSeek",
        # 官方 API 通过模型名切换思考（deepseek-reasoner），无请求级开关
        "thinking": None,
    },
    {
        "id": "qwen",
        "label": "通义千问（DashScope）",
        "thinking": {
            "on": {"extra_body": {"enable_thinking": True}},
            "off": {"extra_body": {"enable_thinking": False}},
        },
    },
    {
        "id": "zhipu",
        "label": "智谱 GLM",
        "thinking": {
            "on": {"extra_body": {"thinking": {"type": "enabled"}}},
            "off": {"extra_body": {"thinking": {"type": "disabled"}}},
        },
    },
    {
        "id": "volcengine",
        "label": "火山方舟（豆包）",
        # doubao-seed-1.6+ 支持请求级 thinking 开关，与智谱同构
        "thinking": {
            "on": {"extra_body": {"thinking": {"type": "enabled"}}},
            "off": {"extra_body": {"thinking": {"type": "disabled"}}},
        },
    },
    {
        "id": "siliconflow",
        "label": "硅基流动",
        "thinking": {
            "on": {"extra_body": {"enable_thinking": True}},
            "off": {"extra_body": {"enable_thinking": False}},
        },
    },
    {
        "id": "vllm",
        "label": "vLLM / 自部署",
        "thinking": {
            "on": {"extra_body": {"chat_template_kwargs": {"enable_thinking": True}}},
            "off": {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}},
        },
    },
    {
        "id": "other",
        "label": "其他（OpenAI 兼容）",
        "thinking": None,
    },
    {
        # Embedding-only: runs a vendored ONNX encoder in-process, no API.
        "id": "local",
        "label": "本地 ONNX",
        "thinking": None,
    },
]

_BY_ID = {p["id"]: p for p in PROVIDERS}

DEFAULT_PROVIDER = "other"


def provider_ids() -> set[str]:
    return set(_BY_ID)


def thinking_supported(provider: str) -> bool:
    p = _BY_ID.get(provider)
    return bool(p and p["thinking"])


def thinking_kwargs(provider: str, thinking: str) -> dict[str, Any]:
    """ChatOpenAI kwargs for the toggle; empty when default/unsupported."""
    p = _BY_ID.get(provider)
    if not p or not p["thinking"] or thinking not in ("on", "off"):
        return {}
    return dict(p["thinking"][thinking])


def merge_model_kwargs(
    thinking: dict[str, Any], params_json: dict[str, Any]
) -> dict[str, Any]:
    """Combine auto-injected thinking kwargs with user's advanced params.

    params_json wins on conflicts (escape hatch for unusual providers);
    extra_body dicts are merged instead of replaced.
    """
    merged = dict(thinking)
    for key, value in (params_json or {}).items():
        if (
            key == "extra_body"
            and isinstance(value, dict)
            and isinstance(merged.get("extra_body"), dict)
        ):
            merged["extra_body"] = {**merged["extra_body"], **value}
        else:
            merged[key] = value
    return merged