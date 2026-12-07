import logging
import math
import os
import time
from typing import List, Optional
import httpx

from apps.core.models import Organization

logger = logging.getLogger(__name__)

# Google shut down text-embedding-004 on Jan 14, 2026; gemini-embedding-001 is the active replacement
# with Matryoshka outputDimensionality support (768 matches IikoProductEmbedding.embedding).
GEMINI_EMBEDDING_MODEL = "gemini-embedding-001"
OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 768


def l2_normalize(values: List[float]) -> List[float]:
    """
    L2-нормализация вектора.
    Обязательна для gemini-embedding-001 при outputDimensionality < 3072,
    так как урезанные векторы не нормализованы по умолчанию.
    """
    norm = math.sqrt(sum(v * v for v in values))
    if norm <= 0.0:
        return values
    return [v / norm for v in values]


class EmbeddingService:
    def __init__(self, organization: Organization):
        self.org = organization
        self.last_error: Optional[str] = None
        self.last_http_status: Optional[int] = None

        raw_provider = (organization.vision_llm_provider or "gemini").lower()
        org_key = (organization.vision_llm_api_key or "").strip()
        env_gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
        env_openai_key = (os.environ.get("OPENAI_API_KEY") or "").strip()

        self.base_url = (organization.vision_llm_base_url or "").rstrip("/")

        if raw_provider == "openai":
            self.provider = "openai"
            self.api_key = org_key or env_openai_key
        elif raw_provider == "gemini":
            self.provider = "gemini"
            self.api_key = org_key or env_gemini_key
        else:
            # Провайдеры вроде anthropic / deepseek не имеют совместимого endpoint для эмбеддингов.
            # Пытаемся использовать системные ключи GEMINI_API_KEY / OPENAI_API_KEY из окружения.
            if env_gemini_key:
                self.provider = "gemini"
                self.api_key = env_gemini_key
                self.base_url = ""
            elif env_openai_key:
                self.provider = "openai"
                self.api_key = env_openai_key
                self.base_url = ""
            else:
                self.provider = raw_provider
                self.api_key = ""

    @property
    def model_name(self) -> str:
        return OPENAI_EMBEDDING_MODEL if self.provider == "openai" else GEMINI_EMBEDDING_MODEL

    def is_configured(self) -> bool:
        return self.provider in ("gemini", "openai") and bool(self.api_key)

    def get_configuration_error(self) -> Optional[str]:
        if self.provider not in ("gemini", "openai"):
            return (
                f"Провайдер '{self.provider}' не поддерживает генерацию векторных эмбеддингов. "
                f"Переключите Vision LLM на Gemini или OpenAI (либо задайте GEMINI_API_KEY / OPENAI_API_KEY на сервере)."
            )
        if not self.api_key:
            return "Не указан API-ключ для Vision LLM / эмбеддингов в настройках организации."
        return None

    def get_embedding(self, text: str) -> Optional[List[float]]:
        if not text or not self.is_configured():
            return None
        res = self.get_embeddings_batch([text])
        return res[0] if res else None

    def get_embeddings_batch(
        self, texts: List[str], batch_size: int = 50
    ) -> List[Optional[List[float]]]:
        self.last_error = None
        self.last_http_status = None

        if not texts or not self.is_configured():
            self.last_error = self.get_configuration_error()
            return [None] * len(texts)

        results: List[Optional[List[float]]] = []
        for i in range(0, len(texts), batch_size):
            chunk = texts[i : i + batch_size]
            chunk_embeddings = self._call_with_retry(chunk)
            results.extend(chunk_embeddings)

        return results

    def _call_with_retry(self, chunk: List[str]) -> List[Optional[List[float]]]:
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            try:
                if self.provider == "openai":
                    return self._embed_openai_batch(chunk)
                return self._embed_gemini_batch(chunk)
            except httpx.HTTPStatusError as e:
                status_code = e.response.status_code
                self.last_http_status = status_code
                body_preview = (e.response.text or "")[:300].strip()
                self.last_error = f"HTTP {status_code} ({self.provider}/{self.model_name}): {body_preview or str(e)}"
                logger.error(
                    f"Embedding API HTTP error ({len(chunk)} texts, attempt {attempt}/{max_attempts}): {self.last_error}"
                )
                # При 429 (rate limit) или 5xx пробуем повторить с паузой
                if status_code in (429, 500, 502, 503, 504) and attempt < max_attempts:
                    time.sleep(2.0 * attempt)
                    continue
                return [None] * len(chunk)
            except Exception as e:
                self.last_error = f"{self.provider}/{self.model_name}: {str(e)}"
                logger.error(
                    f"Error computing embeddings batch ({len(chunk)} texts, attempt {attempt}/{max_attempts}): {e}"
                )
                if attempt < max_attempts:
                    time.sleep(1.5 * attempt)
                    continue
                return [None] * len(chunk)
        return [None] * len(chunk)

    def _embed_gemini_batch(self, texts: List[str]) -> List[Optional[List[float]]]:
        base = self.base_url or "https://generativelanguage.googleapis.com"
        url = f"{base}/v1beta/models/{GEMINI_EMBEDDING_MODEL}:batchEmbedContents?key={self.api_key}"

        requests_payload = [
            {
                "model": f"models/{GEMINI_EMBEDDING_MODEL}",
                "content": {"parts": [{"text": (t or "")[:1000]}]},
                "outputDimensionality": EMBEDDING_DIMENSIONS,
            }
            for t in texts
        ]

        payload = {"requests": requests_payload}
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()

        embeddings_data = data.get("embeddings", [])
        output: List[Optional[List[float]]] = []
        for item in embeddings_data:
            vals = item.get("values")
            if vals:
                trimmed = vals[:EMBEDDING_DIMENSIONS] if len(vals) >= EMBEDDING_DIMENSIONS else vals
                output.append(l2_normalize(trimmed))
            else:
                output.append(None)

        while len(output) < len(texts):
            output.append(None)
        return output

    def _embed_openai_batch(self, texts: List[str]) -> List[Optional[List[float]]]:
        url = (
            f"{self.base_url}/v1/embeddings"
            if self.base_url
            else "https://api.openai.com/v1/embeddings"
        )
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": OPENAI_EMBEDDING_MODEL,
            "dimensions": EMBEDDING_DIMENSIONS,
            "input": [(t or "")[:1000] for t in texts],
        }

        with httpx.Client(timeout=60.0) as client:
            resp = client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()

        items = data.get("data", [])
        items.sort(key=lambda x: x.get("index", 0))
        output: List[Optional[List[float]]] = []
        for item in items:
            emb = item.get("embedding")
            output.append(l2_normalize(emb[:EMBEDDING_DIMENSIONS]) if emb else None)

        while len(output) < len(texts):
            output.append(None)
        return output
