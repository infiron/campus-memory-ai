"""Optional OpenAI-compatible Q&A embedding adapter. Empty/failed configuration cleanly falls back to keyword search."""
import math
import httpx
from ..config import settings

async def semantic_similarity_map(query: str, documents: list[tuple[int, str]]) -> dict[int, float]:
    if not (settings.qa_embedding_base_url and settings.qa_embedding_api_key and settings.qa_embedding_model) or not documents:
        return {}
    url = settings.qa_embedding_base_url.rstrip("/")
    if not url.endswith("/embeddings"):
        url += "/embeddings"
    inputs = [query] + [text[:6000] for _, text in documents]
    try:
        async with httpx.AsyncClient(timeout=settings.qa_embedding_timeout_seconds) as client:
            response = await client.post(url, headers={"Authorization": f"Bearer {settings.qa_embedding_api_key}", "Content-Type": "application/json"},
                                         json={"model": settings.qa_embedding_model, "input": inputs})
            response.raise_for_status()
            payload = response.json()
        rows = payload["data"]
        if not isinstance(rows, list) or len(rows) != len(inputs):
            return {}
        vectors = {}
        for row in rows:
            index, vector = row["index"], row["embedding"]
            if (type(index) is not int or not 0 <= index < len(inputs) or index in vectors
                    or not isinstance(vector, list) or not vector
                    or not all(type(value) in (int, float) and math.isfinite(value) for value in vector)):
                return {}
            vectors[index] = vector
        query_vector = vectors[0]
        if any(len(vector) != len(query_vector) for vector in vectors.values()):
            return {}

        def cosine(a, b):
            norm_a, norm_b = math.hypot(*a), math.hypot(*b)
            if not math.isfinite(norm_a) or not math.isfinite(norm_b) or not norm_a or not norm_b:
                return 0.0
            return math.fsum((x / norm_a) * (y / norm_b) for x, y in zip(a, b, strict=True))

        return {source_id: max(0.0, min(1.0, cosine(query_vector, vectors[index])))
                for index, (source_id, _) in enumerate(documents, 1)}
    except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError):
        # The caller continues with lexical retrieval; model outage must not block knowledge lookup.
        return {}
