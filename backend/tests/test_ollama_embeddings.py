import asyncio
from dataclasses import replace
import json
import math
import os
from time import perf_counter

import httpx
import pytest

from app import ai_review_worker
from app.models import Experience, SourceRecord
from app.services.ai_review import process_one
from app.services.ai_review_retrieval import ClaimPassage
from app.services.ollama_embeddings import OllamaEmbeddings
from test_ai2_claims import add_source, structured
from test_ai_review import confirm, draft, get_review, pilot

ENDPOINT = "http://localhost:11434/api/embed"
MODEL = "bge-m3:latest"
LIVE = pytest.mark.skipif(os.getenv("RUN_OLLAMA_LIVE_TESTS") != "1",
                          reason="Set RUN_OLLAMA_LIVE_TESTS=1 to use the local Ollama installation")


def passage(text, source_id=1, version="v1"):
    return ClaimPassage(source_id, version, "same_term", text, 0, len(text), "2026春",
                        (0, len(text)), False, 1.0)


class MockOllama:
    def __init__(self):
        self.digest = "model-digest-1"
        self.batches = []
        self.output = None

    def __call__(self, request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": self.digest}]})
        assert request.url.path == "/api/embed" and request.method == "POST"
        batch = json.loads(request.content)
        assert request.headers.get("authorization") is None
        assert batch["model"] == MODEL and batch["truncate"] is False
        assert "闭卷".encode() in request.content or "成绩".encode() in request.content
        self.batches.append(batch["input"])
        if self.output is not None:
            return httpx.Response(200, json={"embeddings": self.output})
        return httpx.Response(200, json={"embeddings": [[3, 4]] * len(batch["input"])})


def test_utf8_batch_deduplication_and_cache_versioning():
    async def run():
        mock = MockOllama()
        async with httpx.AsyncClient(transport=httpx.MockTransport(mock)) as client:
            service = OllamaEmbeddings(client, ENDPOINT, MODEL, 2)
            exam = passage("课程采用闭卷笔试")
            same_text = passage(exam.passage, source_id=2)
            query = "期末成绩如何计算"
            result = await service.for_job()(query, [exam, same_text])
            assert result == pytest.approx({1: 1.0, 2: 1.0})
            assert mock.batches[-1] == [query, exam.passage]
            await service.for_job()(query, [exam, same_text])
            assert mock.batches[-1] == [query]
            # The same job can reuse the query vector across ranking buckets.
            job = service.for_job()
            await job(query, [exam])
            calls = len(mock.batches)
            await job(query, [same_text])
            assert len(mock.batches) == calls
            await service.for_job()(query, [passage(exam.passage, version="v2")])
            assert mock.batches[-1] == [query, exam.passage]
            mock.digest = "model-digest-2"
            await service.for_job()(query, [exam])
            assert mock.batches[-1] == [query, exam.passage]

    asyncio.run(run())


def test_passage_cache_is_bounded_and_expires(monkeypatch):
    from app.services import ollama_embeddings

    clock = [0.0]
    monkeypatch.setattr(ollama_embeddings, "monotonic", lambda: clock[0])

    async def run():
        mock = MockOllama()
        async with httpx.AsyncClient(transport=httpx.MockTransport(mock)) as client:
            service = OllamaEmbeddings(client, ENDPOINT, MODEL, 2, cache_entries=1, cache_ttl=5)
            first = passage("闭卷笔试", source_id=1)
            second = passage("期末成绩占比", source_id=2)
            query = "课程考核成绩"
            for item in (first, second, first):
                await service.for_job()(query, [item])
                assert mock.batches[-1] == [query, item.passage]
            assert len(service._passages) == 1
            clock[0] = 4
            await service.for_job()(query, [first])
            assert mock.batches[-1] == [query]
            clock[0] = 6
            await service.for_job()(query, [first])
            assert mock.batches[-1] == [query, first.passage]

    asyncio.run(run())


@pytest.mark.parametrize("vectors", [[], [[1, 0]], [[1, 0], [1]], [[1, 0], [False, 1]], [[1, 0], [0, 0]]])
def test_invalid_vectors_disable_reranking_for_that_job(vectors):
    async def run():
        mock = MockOllama()
        mock.output = vectors
        async with httpx.AsyncClient(transport=httpx.MockTransport(mock)) as client:
            service = OllamaEmbeddings(client, ENDPOINT, MODEL, 2)
            job = service.for_job()
            assert await job("闭卷考核", [passage("期末闭卷")]) == {}
            assert await job("闭卷考核", [passage("期末闭卷")]) == {}
            assert len(mock.batches) == 1 and not service._passages

    asyncio.run(run())


def test_model_change_during_batch_does_not_cache_vectors():
    async def run():
        mock = MockOllama()

        def request(req):
            result = mock(req)
            if req.url.path == "/api/embed":
                mock.digest = "replaced"
            return result

        async with httpx.AsyncClient(transport=httpx.MockTransport(request)) as client:
            service = OllamaEmbeddings(client, ENDPOINT, MODEL, 2)
            assert await service.for_job()("闭卷考核", [passage("期末闭卷")]) == {}
            assert not service._passages

    asyncio.run(run())


def enqueue_multi_claim(structured):
    _, sessions, _ = structured
    raw = "本班采用闭卷考试，期末成绩占60%。"
    exp_id = draft(structured, raw)
    assert confirm(structured, exp_id).status_code == 200
    with sessions.begin() as db:
        exp = db.get(Experience, exp_id)
        source_id = add_source(db, exp, f"reused-{exp_id}", "本班采用闭卷笔试，期末成绩占60%。")
        blocked_id = add_source(db, exp, f"blocked-{exp_id}", raw, permission="link_only")
    return exp_id, source_id, blocked_id


def test_shared_source_across_claims_is_revalidated_and_cache_cannot_restore_revoked_report(structured):
    _, sessions, _ = structured
    exp_id, source_id, _ = enqueue_multi_claim(structured)
    mock = MockOllama()

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(mock)) as client:
            provider = OllamaEmbeddings(client, ENDPOINT, MODEL, 2)
            assert await process_one(embedding_provider=provider)
            assert provider._passages
            report = get_review(structured, exp_id).json()["report"]["claim_review"]
            assert report["retrieval_version"] == "claim-hybrid-v1"
            assert report["embedding"]["provider"] == "ollama"
            assert all({item["source_id"] for item in claim["evidence"]} == {source_id} for claim in report["claims"])
            with sessions.begin() as db:
                db.get(SourceRecord, source_id).permission = "link_only"
            masked = get_review(structured, exp_id).json()
            assert masked["reason"] == "evidence_changed" and "report" not in masked

            previous_calls = len(mock.batches)
            new_id = draft(structured, "本班采用闭卷考试，期末成绩占60%。")
            assert confirm(structured, new_id).status_code == 200
            assert await process_one(embedding_provider=provider)
            new_report = get_review(structured, new_id).json()["report"]["claim_review"]
            assert all(not claim["evidence"] for claim in new_report["claims"])
            assert len(mock.batches) == previous_calls

    asyncio.run(run())


@LIVE
def test_live_chinese_bge_m3_order_and_dimensions():
    pairs = [
        ("期末用闭卷笔试考核", "学期末进行不准查阅资料的书面考试", "这道菜需要用大火烹炒"),
        ("考试成绩占课程总评六成", "期末考核占总成绩的百分之六十", "周末的天气适合去郊外露营"),
    ]
    hard = ["本班采用闭卷考试", "本班采用开卷考试", "期末成绩占60%", "期末成绩占40%"]
    inputs = [text for pair in pairs for text in pair]

    async def run():
        async with httpx.AsyncClient(timeout=25, trust_env=False) as client:
            provider = OllamaEmbeddings(client, ENDPOINT, MODEL, 1024)
            digest = await provider.model_digest()
            started = perf_counter()
            first = await provider.embed(inputs)
            first_ms = (perf_counter() - started) * 1000
            started = perf_counter()
            second = await provider.embed(hard)
            second_ms = (perf_counter() - started) * 1000
        assert all(len(vector) == 1024 and math.hypot(*vector) == pytest.approx(1) for vector in first + second)
        print(f"model={MODEL} digest={digest} dimensions=1024 first_batch_ms={first_ms:.0f} followup_batch_ms={second_ms:.0f}")
        for index, label in enumerate(("assessment paraphrase", "weight paraphrase")):
            query, similar, unrelated = first[index * 3:index * 3 + 3]
            positive = math.fsum(a * b for a, b in zip(query, similar, strict=True))
            negative = math.fsum(a * b for a, b in zip(query, unrelated, strict=True))
            print(f"{label}: {positive:.4f} vs unrelated {negative:.4f}")
            assert positive > negative
        for start, label in ((0, "closed vs open book"), (2, "60% vs 40%")):
            a, b = second[start:start + 2]
            print(f"{label}: {math.fsum(x * y for x, y in zip(a, b, strict=True)):.4f}")

    asyncio.run(run())


@LIVE
@pytest.mark.parametrize("reachable", [True, False])
def test_live_worker_uses_ollama_and_falls_back_to_lexical(structured, monkeypatch, reachable):
    exp_id, source_id, _ = enqueue_multi_claim(structured)
    monkeypatch.setattr(ai_review_worker, "settings", replace(
        ai_review_worker.settings, embedding_provider="ollama",
        embedding_endpoint=ENDPOINT if reachable else "http://localhost:1/api/embed",
    ))
    asyncio.run(ai_review_worker.run_worker(once=True))
    report = get_review(structured, exp_id).json()["report"]["claim_review"]
    assert report["retrieval_version"] == ("claim-hybrid-v1" if reachable else "claim-lexical-v1")
    if reachable:
        assert report["embedding"]["dimensions"] == 1024
    else:
        assert "embedding" not in report
    assert all({item["source_id"] for item in claim["evidence"]} == {source_id} for claim in report["claims"])
    assert get_review(structured, exp_id, "contributor").json()["state"] == "completed"
