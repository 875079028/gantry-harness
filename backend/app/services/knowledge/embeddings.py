"""Embedding model resolution: config lookup, encoder cache, chunk splitting.

The default embedding ModelConfig lives in app.db; the encoder itself is
expensive to build (ONNX session load), so instances are cached per config
version. ``identity`` pins which model built a base's vectors: retrieval
skips bases whose identity no longer matches until they are reindexed.
"""

from cachetools import LRUCache
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_secret
from app.models import ModelConfig, ModelKind

# Encoder instances are expensive to build (ONNX session load); config
# edits invalidate the entry via updated_at.
emb_cache: LRUCache = LRUCache(maxsize=4)

CHUNK_SIZE = 800
CHUNK_OVERLAP = 120
# Retrieval granularity cap: even 8k-context encoders chunk finer than this.
MAX_CHUNK_CHARS = 1000
# Chinese-aware boundaries: default separators split on spaces, which
# rarely exist in CJK text; sentence punctuation keeps chunks coherent.
SPLIT_SEPARATORS = ["\n\n", "\n", "。", "！", "？", "；", " ", ""]


async def get_embedding_config(db: AsyncSession) -> ModelConfig | None:
    """Default embedding model config, falling back to the first one."""
    configs = (
        await db.scalars(
            select(ModelConfig)
            .where(ModelConfig.kind == ModelKind.EMBEDDING)
            .order_by(ModelConfig.is_default.desc(), ModelConfig.id)
        )
    ).all()
    return configs[0] if configs else None


def make_embeddings(config: ModelConfig) -> Embeddings:
    # provider="local" runs a vendored ONNX encoder in-process; the registry
    # owns pooling / prefixes / sequence ceiling per model family.
    if config.provider == "local":
        from app.services.local_embeddings import OnnxEmbeddings, get_spec

        return OnnxEmbeddings(get_spec(config.model_name))
    kwargs = {}
    if config.embed_dim:
        kwargs["dimensions"] = config.embed_dim
    # Same construction as services.model_test: raw tokenization disabled
    # so non-OpenAI providers accept the input as-is.
    return OpenAIEmbeddings(
        base_url=config.base_url,
        api_key=decrypt_secret(config.api_key_enc),
        model=config.model_name,
        check_embedding_ctx_length=False,
        **kwargs,
    )


def max_tokens(config: ModelConfig | None) -> int | None:
    """Sequence ceiling of the encoder, when it has one (local ONNX)."""
    if config is not None and config.provider == "local":
        from app.services.local_embeddings import get_spec

        return get_spec(config.model_name).max_length
    return None


def embedding_identity(config: ModelConfig) -> dict:
    return {"model_name": config.model_name, "dim": config.embed_dim}


def identity_matches(meta: dict, config: ModelConfig | None) -> bool:
    return config is not None and meta.get("embedding") == embedding_identity(config)


def embeddings_for(config: ModelConfig) -> Embeddings:
    key = (config.id, config.updated_at.isoformat() if config.updated_at else "")
    embeddings = emb_cache.get(key)
    if embeddings is None:
        embeddings = make_embeddings(config)
        emb_cache[key] = embeddings
    return embeddings


def clear_embedding_cache() -> None:
    emb_cache.clear()


def splitter(max_length: int | None = None) -> RecursiveCharacterTextSplitter:
    # Chinese runs ~1 char/token: keep chunks under the encoder's ceiling
    # (minus prefix/special-token margin) or tails get silently truncated.
    if max_length:
        size = min(max_length - 50, MAX_CHUNK_CHARS)
        overlap = max(1, size // 7)
    else:
        size, overlap = CHUNK_SIZE, CHUNK_OVERLAP
    return RecursiveCharacterTextSplitter(
        chunk_size=size,
        chunk_overlap=overlap,
        separators=SPLIT_SEPARATORS,
    )
