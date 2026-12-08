import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import create_engine, inspect, text

from app import database, main
from app.database import SessionLocal
from app.models import User
from app.security import hash_password


CREATE = "/api/experiences"


def request_for(client, tokens):
    course = client.get("/api/courses").json()[0]
    headers = tokens("contributor_demo") | {"Idempotency-Key": uuid4().hex}
    body = {"course_id": course["id"], "term": "2026秋", "raw_text": "测试重试时保留这段已经保存的课程经验。"}
    return headers, body


def test_creation_key_replays_only_for_the_same_account_and_input(client, tokens):
    headers, body = request_for(client, tokens)
    created = client.post(CREATE, headers=headers, json=body)
    assert created.status_code == 200, created.text
    original = created.json()["experience"]
    replay = client.post(CREATE, headers=headers, json=body | {"raw_text": f"  {body['raw_text']}  "})
    assert replay.json()["experience"] == original
    changed = client.post(CREATE, headers=headers, json=body | {"raw_text": "另一段已经修改的课程经验。"})
    assert changed.status_code == 409, changed.text
    assert client.post(CREATE, headers=headers | {"Idempotency-Key": "invalid"}, json=body).status_code == 422

    with SessionLocal() as db:
        db.add(User(username="draft_retry_peer", display_name="重试验收贡献者", roles=["contributor"],
                    password_hash=hash_password("demo123!")))
        db.commit()
    peer = tokens("draft_retry_peer") | {"Idempotency-Key": headers["Idempotency-Key"]}
    other = client.post(CREATE, headers=peer, json=body).json()["experience"]
    assert other["id"] != original["id"]
    mine = client.get(f"{CREATE}/mine", headers=headers).json()["results"]
    assert [row["id"] for row in mine if row["raw_text"] == body["raw_text"]] == [original["id"]]


def test_retry_recovers_draft_when_post_commit_processing_failed(client, tokens, monkeypatch):
    headers, body = request_for(client, tokens)
    body["raw_text"] = "在源文本已落库后模拟一次提取处理失败。"
    calls = 0

    async def unavailable(*_args):
        nonlocal calls
        calls += 1
        raise HTTPException(503, detail="测试整理服务不可用")

    monkeypatch.setattr(main, "_extract_draft", unavailable)
    first = client.post(CREATE, headers=headers, json=body)
    assert first.status_code == 503
    retry = client.post(CREATE, headers=headers, json=body)
    assert retry.status_code == 200, retry.text
    draft = retry.json()["experience"]
    assert draft["raw_text"] == body["raw_text"]
    assert draft["status"] == "draft"
    assert draft["ai_processed_at"] is None
    assert calls == 1


def test_concurrent_retry_cannot_duplicate_draft_or_erase_manual_updates(client, tokens, monkeypatch):
    headers, body = request_for(client, tokens)
    body["raw_text"] = "模型整理完成前用第二个请求取回同一份草稿。"
    started = Event()
    release = Event()

    async def pending_extraction(*_args):
        started.set()
        while not release.is_set():
            await asyncio.sleep(.01)
        return dict.fromkeys(("difficulty", "assignments", "assessment", "advice"), "过期的整理结果"), "rule-fallback"

    monkeypatch.setattr(main, "_extract_draft", pending_extraction)
    with ThreadPoolExecutor(max_workers=1) as executor:
        first = executor.submit(client.post, CREATE, headers=headers, json=body)
        try:
            assert started.wait(5)
            replay = client.post(CREATE, headers=headers, json=body)
            assert replay.status_code == 200, replay.text
            draft = replay.json()["experience"]
            updated = client.patch(f"{CREATE}/{draft['id']}", headers=headers,
                                   json={"difficulty": "贡献者手动核对后的难点"})
            assert updated.status_code == 200, updated.text
        finally:
            release.set()
        created = first.result(timeout=5).json()["experience"]
    assert created["id"] == draft["id"]
    assert created["difficulty"] == "贡献者手动核对后的难点"


def test_existing_experiences_can_migrate_without_request_ids(tmp_path, monkeypatch):
    legacy = create_engine(f"sqlite:///{(tmp_path / 'legacy_draft.db').as_posix()}")
    monkeypatch.setattr(database, "engine", legacy)
    try:
        with legacy.begin() as connection:
            connection.execute(text("CREATE TABLE experiences (id INTEGER PRIMARY KEY, submitter_id INTEGER, raw_text TEXT)"))
            connection.execute(text("INSERT INTO experiences VALUES (1, 3, 'legacy first'), (2, 3, 'legacy second')"))
        database.ensure_schema_compatibility()
        database.ensure_schema_compatibility()
        assert any(index["name"] == "uq_experiences_submitter_create_request" and index["unique"]
                   for index in inspect(legacy).get_indexes("experiences"))
        columns = {column["name"] for column in inspect(legacy).get_columns("experiences")}
        assert {"original_metadata", "published_metadata"} <= columns
        with legacy.connect() as connection:
            rows = connection.execute(text("SELECT id, raw_text, create_request_id FROM experiences ORDER BY id")).all()
            assert rows == [(1, "legacy first", None), (2, "legacy second", None)]
    finally:
        legacy.dispose()
