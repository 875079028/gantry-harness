"""Model configuration CRUD + connectivity test (admin writes, all reads)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_secret, encrypt_secret, mask_secret
from app.core.deps import get_current_user, require_admin
from app.db import get_db
from app.models import Conversation, ModelConfig, ModelKind, User
from app.schemas import (
    LocalModelOut,
    ModelConfigCreate,
    ModelConfigOut,
    ModelConfigUpdate,
    ModelProviderOut,
    ModelTestResult,
)
from app.services.model_providers import PROVIDERS, provider_ids
from app.services.model_test import test_model

router = APIRouter(prefix="/model-configs", tags=["model-configs"])


def _normalize_base_url(url: str) -> str:
    # Users often paste the full endpoint; the OpenAI SDK appends the path itself.
    url = url.rstrip("/")
    for suffix in ("/chat/completions", "/embeddings"):
        if url.endswith(suffix):
            url = url[: -len(suffix)]
    return url


def _to_out(config: ModelConfig) -> ModelConfigOut:
    out = ModelConfigOut.model_validate(config)
    out.api_key_masked = mask_secret(decrypt_secret(config.api_key_enc))
    return out


async def _get_or_404(db: AsyncSession, config_id: int) -> ModelConfig:
    config = await db.get(ModelConfig, config_id)
    if config is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "模型配置不存在")
    return config


async def _clear_default(db: AsyncSession, kind: str, keep_id: int | None = None):
    stmt = update(ModelConfig).where(ModelConfig.kind == kind)
    if keep_id is not None:
        stmt = stmt.where(ModelConfig.id != keep_id)
    await db.execute(stmt.values(is_default=False))


@router.get("/providers", response_model=list[ModelProviderOut])
async def list_providers(_: User = Depends(get_current_user)):
    return [
        ModelProviderOut(
            id=p["id"], label=p["label"], thinking_supported=p["thinking"] is not None
        )
        for p in PROVIDERS
    ]


@router.get("/local-models", response_model=list[LocalModelOut])
async def list_local_models(_: User = Depends(get_current_user)):
    from app.services.local_embeddings import LOCAL_MODELS

    return [
        LocalModelOut(id=m.id, label=m.label, dim=m.dim, max_length=m.max_length)
        for m in LOCAL_MODELS
    ]


@router.get("", response_model=list[ModelConfigOut])
async def list_configs(
    kind: str | None = None,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    stmt = select(ModelConfig).order_by(ModelConfig.id)
    if kind:
        stmt = stmt.where(ModelConfig.kind == kind)
    configs = (await db.scalars(stmt)).all()
    return [_to_out(c) for c in configs]


@router.post("", response_model=ModelConfigOut, status_code=201)
async def create_config(
    body: ModelConfigCreate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if body.kind == ModelKind.EMBEDDING and body.embed_dim is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Embedding 模型必须填写向量维度"
        )
    if body.provider not in provider_ids():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "未知的模型提供商")
    config = ModelConfig(
        kind=body.kind,
        name=body.name,
        base_url=_normalize_base_url(body.base_url),
        api_key_enc=encrypt_secret(body.api_key),
        model_name=body.model_name,
        params_json=body.params_json,
        embed_dim=body.embed_dim,
        provider=body.provider,
        input_modalities=body.input_modalities,
        max_input_tokens=body.max_input_tokens,
        max_output_tokens=body.max_output_tokens,
        thinking=body.thinking,
        is_default=body.is_default,
        created_by=admin.id,
    )
    db.add(config)
    await db.flush()
    if config.is_default:
        await _clear_default(db, config.kind, keep_id=config.id)
    await db.commit()
    await db.refresh(config)
    return _to_out(config)


@router.patch("/{config_id}", response_model=ModelConfigOut)
async def update_config(
    config_id: int,
    body: ModelConfigUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
):
    config = await _get_or_404(db, config_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("provider") is not None and data["provider"] not in provider_ids():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "未知的模型提供商")
    if "api_key" in data:
        api_key = data.pop("api_key")
        if api_key:
            config.api_key_enc = encrypt_secret(api_key)
    if "base_url" in data and data["base_url"]:
        data["base_url"] = _normalize_base_url(data["base_url"])
    was_default = config.is_default
    for field, value in data.items():
        setattr(config, field, value)
    if was_default and not config.is_default:
        # Mirror the delete guard: each kind must keep at least one default model.
        other_default = await db.scalar(
            select(ModelConfig.id).where(
                ModelConfig.kind == config.kind,
                ModelConfig.id != config.id,
                ModelConfig.is_default.is_(True),
            )
        )
        if other_default is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "默认模型不能取消默认，请先将其他模型设为默认"
            )
    if config.is_default:
        await _clear_default(db, config.kind, keep_id=config.id)
    await db.commit()
    await db.refresh(config)
    return _to_out(config)


@router.delete("/{config_id}", status_code=204)
async def delete_config(
    config_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
):
    config = await _get_or_404(db, config_id)
    if config.is_default:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "默认模型不能删除，请先将其他模型设为默认")
    # Conversations fall back to the default model after deletion.
    await db.execute(
        update(Conversation)
        .where(Conversation.model_config_id == config_id)
        .values(model_config_id=None)
    )
    await db.delete(config)
    await db.commit()


@router.post("/{config_id}/default", response_model=ModelConfigOut)
async def set_default(
    config_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_admin),
):
    config = await _get_or_404(db, config_id)
    config.is_default = True
    await _clear_default(db, config.kind, keep_id=config.id)
    await db.commit()
    await db.refresh(config)
    return _to_out(config)


@router.post("/{config_id}/test", response_model=ModelTestResult)
async def test_config(
    config_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    config = await _get_or_404(db, config_id)
    return await test_model(config)