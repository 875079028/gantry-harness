"""ChatOpenAI variant that preserves provider thinking deltas.

langchain-openai 1.x targets the official OpenAI schema only and silently
drops non-standard fields. OpenAI-compatible providers (Zhipu GLM,
DashScope / Bailian, Volcengine Ark, vLLM, DeepSeek, ...) stream thinking
as ``delta.reasoning_content``; restore it into ``additional_kwargs`` so
EventTranslator can emit reasoning_delta events. The field is never sent
back upstream: ChatOpenAI's message serializer only picks known keys.
"""

from langchain_core.messages import AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk
from langchain_openai import ChatOpenAI


class ChatOpenAICompat(ChatOpenAI):
    """ChatOpenAI + reasoning_content passthrough for compatible providers."""

    def _convert_chunk_to_generation_chunk(
        self,
        chunk: dict,
        default_chunk_class: type,
        base_generation_info: dict | None,
    ) -> ChatGenerationChunk | None:
        generation = super()._convert_chunk_to_generation_chunk(
            chunk, default_chunk_class, base_generation_info
        )
        if generation is None or not isinstance(generation.message, AIMessageChunk):
            return generation
        choices = chunk.get("choices") or chunk.get("chunk", {}).get("choices", [])
        delta = (choices[0].get("delta") or {}) if choices else {}
        # `reasoning` covers gateways (e.g. OpenRouter) that rename the field.
        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
        if reasoning:
            generation.message.additional_kwargs["reasoning_content"] = reasoning
        return generation