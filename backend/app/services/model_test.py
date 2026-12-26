"""Connectivity test for chat / embedding model configs."""

import time

from app.core.crypto import decrypt_secret
from app.models import ModelConfig, ModelKind
from app.schemas import ModelTestResult


async def test_model(config: ModelConfig) -> ModelTestResult:
    api_key = decrypt_secret(config.api_key_enc)
    started = time.perf_counter()
    try:
        if config.kind == ModelKind.CHAT:
            from langchain_openai import ChatOpenAI

            model = ChatOpenAI(
                base_url=config.base_url,
                api_key=api_key,
                model=config.model_name,
                max_tokens=8,
                timeout=30,
                max_retries=0,
            )
            response = await model.ainvoke("请回复 ok")
            detail = str(response.content)[:120]
            return ModelTestResult(
                ok=True,
                latency_ms=int((time.perf_counter() - started) * 1000),
                detail=detail,
            )

        if config.kind == ModelKind.IMAGE:
            # Reserved kind: config storage only, no generation call yet.
            return ModelTestResult(
                ok=False,
                latency_ms=0,
                detail="图像生成模型为预留类型，功能尚未开放，暂不支持连通性测试",
            )

        from app.services.knowledge import make_embeddings

        embeddings = make_embeddings(config)
        vector = await embeddings.aembed_query("ping")
        return ModelTestResult(
            ok=True,
            latency_ms=int((time.perf_counter() - started) * 1000),
            detail="embedding 调用成功",
            embed_dim=len(vector),
        )
    except Exception as exc:  # noqa: BLE001 - surface any provider error to the UI
        return ModelTestResult(
            ok=False,
            latency_ms=int((time.perf_counter() - started) * 1000),
            detail=str(exc)[:400],
        )