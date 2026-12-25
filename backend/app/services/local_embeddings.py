"""Local ONNX embeddings: a model registry + one generic inference class.

Models are vendored into the project (no runtime download):

    backend/models/<dir>/model.onnx      - exported encoder (fp32 or int8)
    backend/models/<dir>/tokenizer.json  - HF tokenizers file

Each registry entry declares the model's retrieval contract (pooling,
normalization, query/passage prefixes, sequence ceiling) because these
differ per family and silently getting them wrong degrades recall:
- bge-zh: CLS pooling, query-side instruction prefix only;
- e5: mean pooling, "query: " / "passage: " prefixes on BOTH sides;
- jina-v2-base-zh: mean pooling, no prefixes, 8k context.

Adding a model = one registry entry + vendored files; nothing else changes.
"""

import asyncio
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnxruntime as ort
from langchain_core.embeddings import Embeddings
from tokenizers import Padding, Tokenizer, Truncation

from app.core.config import BACKEND_DIR

MODELS_ROOT = BACKEND_DIR / "models"


@dataclass(frozen=True)
class LocalModelSpec:
    id: str  # HF-style full name, stored as ModelConfig.model_name
    label: str
    dim: int
    max_length: int
    pooling: str  # "cls" | "mean"
    normalize: bool = True
    query_prefix: str = ""
    doc_prefix: str = ""

    @property
    def dir_name(self) -> str:
        return self.id.rsplit("/", 1)[-1]

    @property
    def model_dir(self) -> Path:
        return MODELS_ROOT / self.dir_name


LOCAL_MODELS: list[LocalModelSpec] = [
    LocalModelSpec(
        id="BAAI/bge-small-zh-v1.5",
        label="BGE small 中文（512 维）",
        dim=512,
        max_length=512,
        pooling="cls",
        query_prefix="为这个句子生成表示以用于检索相关文章：",
    ),
    LocalModelSpec(
        id="jinaai/jina-embeddings-v2-base-zh",
        label="Jina v2 base 中文（768 维 · 8k 上下文）",
        dim=768,
        max_length=8192,
        pooling="mean",
    ),
    LocalModelSpec(
        id="intfloat/multilingual-e5-large",
        label="E5 large 多语（1024 维）",
        dim=1024,
        max_length=512,
        pooling="mean",
        query_prefix="query: ",
        doc_prefix="passage: ",
    ),
]

_BY_ID = {m.id: m for m in LOCAL_MODELS}


def get_spec(model_name: str) -> LocalModelSpec:
    spec = _BY_ID.get(model_name)
    if spec is None:
        names = "、".join(_BY_ID)
        raise ValueError(f"未知的本地模型 {model_name!r}，可选：{names}")
    return spec


class OnnxEmbeddings(Embeddings):
    """CPU ONNX encoder honoring one registry spec's retrieval contract."""

    def __init__(self, spec: LocalModelSpec) -> None:
        self.spec = spec
        onnx_path = spec.model_dir / "model.onnx"
        tok_path = spec.model_dir / "tokenizer.json"
        if not onnx_path.is_file() or not tok_path.is_file():
            raise FileNotFoundError(
                f"本地模型文件缺失：{spec.model_dir} 下需 model.onnx 与 tokenizer.json"
            )
        self.tokenizer = Tokenizer.from_file(str(tok_path))
        self.tokenizer.truncation = Truncation(max_length=spec.max_length)
        # tokenizers 1.x: encoding lives on the compiled tokenizer; padding
        # needs the vocab's real [PAD] id, so compile once to look it up.
        compiled = self.tokenizer.compile()
        pad_id = compiled.get_vocab().get("[PAD]", 0)
        self.tokenizer.padding = Padding(pad_id=pad_id, pad_token="[PAD]")
        self._compiled = self.tokenizer.compile()
        # Respect the host's resource budget: backend + sandboxes share 2 cores.
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(onnx_path), opts, providers=["CPUExecutionProvider"]
        )
        self._input_names = {i.name for i in self.session.get_inputs()}

    def _encode(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for start in range(0, len(texts), 64):
            batch = texts[start : start + 64]
            encs = self._compiled.encode_batch(batch)
            ids = np.array([e.ids for e in encs], dtype=np.int64)
            mask = np.array([e.attention_mask for e in encs], dtype=np.int64)
            feeds = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._input_names:
                feeds["token_type_ids"] = np.array(
                    [e.type_ids for e in encs], dtype=np.int64
                )
            hidden = self.session.run(None, feeds)[0]
            if hidden.ndim == 3:  # (B, L, H) token states -> pool
                if self.spec.pooling == "cls":
                    vecs = hidden[:, 0]
                else:
                    m = mask[..., None].astype(np.float32)
                    vecs = (hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)
            else:  # exporter already pooled to (B, H)
                vecs = hidden
            if self.spec.normalize:
                vecs = vecs / np.clip(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-9, None)
            out.extend(vecs.tolist())
        return out

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._encode([self.spec.doc_prefix + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._encode([self.spec.query_prefix + text])[0]

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self.embed_documents, texts)

    async def aembed_query(self, text: str) -> list[float]:
        return await asyncio.to_thread(self.embed_query, text)