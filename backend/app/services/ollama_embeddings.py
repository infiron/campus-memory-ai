"""Ollama embeddings for authorized synthetic review passages."""

from array import array
from collections import OrderedDict
from hashlib import sha256
import math
from time import monotonic
from urllib.parse import urlsplit, urlunsplit

import httpx

from .ai_review_retrieval import ClaimPassage

MAX_INPUTS = 8
CACHE_ENTRIES = 2048
CACHE_TTL_SECONDS = 600

CacheKey = tuple[str, str, str, int, int, str, int, int, str]


def _text_digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


class OllamaEmbeddings:
    def __init__(
        self, client: httpx.AsyncClient, endpoint: str, model: str, dimensions: int,
        *, cache_entries: int = CACHE_ENTRIES, cache_ttl: float = CACHE_TTL_SECONDS,
        passage_cache: OrderedDict | None = None,
    ):
        url = urlsplit(endpoint)
        if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
                or url.password is not None or url.path != "/api/embed" or url.query or url.fragment):
            raise ValueError("EMBEDDING_ENDPOINT must be an HTTP(S) URL ending in /api/embed")
        if not model or dimensions < 1 or cache_entries < 1 or cache_ttl <= 0:
            raise ValueError("Invalid Ollama model, dimensions or cache bounds")
        self.client = client
        self.endpoint = endpoint
        self.tags_url = urlunsplit((url.scheme, url.netloc, "/api/tags", "", ""))
        self.model = model
        self.dimensions = dimensions
        self.cache_entries = cache_entries
        self.cache_ttl = cache_ttl
        self._passages: OrderedDict[CacheKey, tuple[float, array]] = (OrderedDict() if passage_cache is None else passage_cache)

    async def model_digest(self) -> str:
        response = await self.client.get(self.tags_url)
        response.raise_for_status()
        model = self.model if ":" in self.model.rsplit("/", 1)[-1] else f"{self.model}:latest"
        for entry in response.json()["models"]:
            if entry.get("name") == model or entry.get("model") == model:
                digest = entry.get("digest")
                if isinstance(digest, str) and digest.strip():
                    return digest
        raise ValueError("The configured Ollama model is unavailable")

    async def embed(self, inputs: list[str]) -> list[array]:
        if not 1 <= len(inputs) <= MAX_INPUTS or any(not value.strip() for value in inputs):
            raise ValueError("Invalid Ollama embedding batch")
        response = await self.client.post(self.endpoint, json={
            "model": self.model, "input": inputs, "truncate": False,
        })
        response.raise_for_status()
        rows = response.json()["embeddings"]
        if not isinstance(rows, list) or len(rows) != len(inputs):
            raise ValueError("Ollama returned a mismatched vector count")
        return [self._unit_vector(row) for row in rows]

    def _unit_vector(self, row: object) -> array:
        if (not isinstance(row, list) or len(row) != self.dimensions
                or any(type(value) not in (int, float) or not math.isfinite(value) for value in row)):
            raise ValueError("Ollama returned an invalid vector")
        norm = math.hypot(*row)
        if not norm or not math.isfinite(norm):
            raise ValueError("Ollama returned a vector with invalid norm")
        return array("f", (value / norm for value in row))

    def _get(self, key: CacheKey) -> array | None:
        entry = self._passages.get(key)
        if entry is None:
            return None
        expires, vector = entry
        if expires <= monotonic():
            del self._passages[key]
            return None
        self._passages.move_to_end(key)
        return vector

    def _put(self, key: CacheKey, vector: array) -> None:
        self._passages[key] = (monotonic() + self.cache_ttl, vector)
        self._passages.move_to_end(key)
        if len(self._passages) > self.cache_entries:
            self._passages.popitem(last=False)

    def for_job(self) -> "OllamaReviewEmbeddings":
        return OllamaReviewEmbeddings(self)


class OllamaReviewEmbeddings:
    """Reuse vectors within a job only after the caller rechecks its evidence scope."""

    def __init__(self, provider: OllamaEmbeddings):
        self.provider = provider
        self.model_digest: str | None = None
        self._available = True
        self._vectors: dict[str, array] = {}

    async def __call__(self, query: str, candidates: list[ClaimPassage]) -> dict[int, float]:
        if not self._available or not candidates:
            return {}
        try:
            if self.model_digest is None:
                self.model_digest = await self.provider.model_digest()
            return await self._scores(query, candidates, self.model_digest)
        except (httpx.HTTPError, AttributeError, KeyError, TypeError, ValueError, OverflowError):
            self._available = False
            return {}

    async def _scores(self, query: str, candidates: list[ClaimPassage], model_digest: str) -> dict[int, float]:
        query_key = _text_digest(query)
        inputs = {query_key: query}
        passage_keys = []
        for item in candidates:
            text_key = _text_digest(item.passage)
            key = (self.provider.endpoint, self.provider.model, model_digest, self.provider.dimensions,
                   item.source_id, item.version, item.start, item.end, text_key)
            passage_keys.append((item.source_id, key))
            inputs[text_key] = item.passage
            cached = self.provider._get(key)
            if cached is not None:
                self._vectors[text_key] = cached

        missing = {key: value for key, value in inputs.items() if key not in self._vectors}
        if missing:
            vectors = await self.provider.embed(list(missing.values()))
            if await self.provider.model_digest() != self.model_digest:
                raise ValueError("Ollama model changed while embedding")
            self._vectors.update(zip(missing, vectors, strict=True))

        scores = {}
        for source_id, key in passage_keys:
            vector = self._vectors[key[-1]]
            if self.provider._get(key) is None:
                self.provider._put(key, vector)
            cosine = math.fsum(a * b for a, b in zip(self._vectors[query_key], vector, strict=True))
            scores[source_id] = max(0.0, min(1.0, cosine))
        return scores
