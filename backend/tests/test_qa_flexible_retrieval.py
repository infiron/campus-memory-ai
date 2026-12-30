"""Offline end-to-end retrieval with approved, synthetic course resources."""
import asyncio
from dataclasses import replace
import hashlib

from sqlalchemy import select
from app.database import SessionLocal
from app.models import Course, SourceRecord
from app.services import ai, retrieval
from test_experience_attachments import upload, confirm
from test_attachment_publication import authorize


def ask(client, question, **scope):
    r = client.post("/api/qa", json={"question": question, **scope})
    assert r.status_code == 200, r.text
    return r.json()


def draft(client, owner, course, raw, term="2026秋"):
    r = client.post("/api/experiences", headers=owner,
        json={"course_id": course, "term": term, "raw_text": raw})
    assert r.status_code == 200, r.text
    return r.json()["experience"]["id"]


def publish(client, owner, reviewer, exp, text_ids=(), original_ids=()):
    confirm(client, exp, owner)
    r = client.post(f"/api/experiences/{exp}/review", headers=reviewer,
        json={"action": "approve", "claim_group": "合成灵活检索课程材料", "reason": "核对合成测试",
              "public_attachment_ids": list(text_ids), "public_original_attachment_ids": list(original_ids)})
    assert r.status_code == 200, r.text
    return r.json()["experience"]["source_id"]


def test_course_browse_short_queries_bilingual_full_text_and_attachments(client, tokens):
    owner, reviewer = [tokens(role) for role in ("contributor_demo", "reviewer_demo")]
    course = next(c for c in client.get("/api/courses").json() if c["name"] == "计算机网络")
    cid = course["id"]
    p1 = ("合成复习资料，前面的资料仅说明阅读过程。\n" * 90) + "青铜子网掩码需要先核对二进制位。三次握手可结合时序图核对。"
    sid1 = publish(client, owner, reviewer, draft(client, owner, cid, p1))
    sid2 = publish(client, owner, reviewer, draft(client, owner, cid, "动态路由实验建议按拓扑检查路由表。网际协议用于网络通信。"))
    exp = draft(client, owner, cid, "合成文档记录已审核。")
    path = f"/api/experiences/{exp}/attachments"
    text = ("普通章节说明。\n" * 140) + "开放最短路径优先实验采用链路状态表。"
    file_id = upload(client, path, owner, "网络层实验指导手册.txt", text.encode()).json()["id"]
    r = client.post(f"{path}/{file_id}/analysis", headers=owner, json={})
    assert r.status_code == 200, r.text
    authorize(client, path, file_id, owner, text)
    r = client.put(f"{path}/{file_id}/original-publication", headers=owner,
        json={"authorize": True, "expected_file_sha256": hashlib.sha256(text.encode()).hexdigest(),
              "expected_text_sha256": hashlib.sha256(text.encode()).hexdigest()})
    assert r.status_code == 200, r.text
    sid3 = publish(client, owner, reviewer, exp, [file_id], [file_id])
    other_term = publish(client, owner, reviewer, draft(client, owner, cid, "旧学期合成实验笔记。", term="2024秋"))
    pending = draft(client, owner, cid, "私有琥珀标记只供待审核。")
    confirm(client, pending, owner)
    for query in ("计算机网络", "计网", "CS205", "Computer Networks", "计算机网络有什么资料？", "计算机网络的学习资料"):
        result = ask(client, query)
        assert result["course_id"] == cid
        assert result["model_mode"] == "course-overview", (query, result["answer"])
        assert result["sufficiency"] == "informational"
        assert {sid1, sid2, sid3, other_term} <= {row["id"] for row in result["citations"]}
        assert all(row["course_name"] == "计算机网络" for row in result["citations"])
        assert all(row["citation_use"] == "supplement" for row in result["citations"])
        assert "私有琥珀" not in result["answer"]
    scoped = ask(client, "计算机网络2026年秋季")
    assert scoped["model_mode"] == "course-overview"
    assert {sid1, sid2, sid3} <= {row["id"] for row in scoped["citations"]}
    assert other_term not in {row["id"] for row in scoped["citations"]}

    for query, sid, phrase in (
        ("子网掩码", sid1, "青铜子网掩码"),
        ("subnet mask", sid1, "青铜子网掩码"),
        ("TCP three-way handshake", sid1, "三次握手"),
        ("路由", sid2, "动态路由"),
        ("IP", sid2, "网际协议"),
        ("OSPF", sid3, "开放最短路径优先"),
        ("计算机网络中怎么配置OSPF路由？", sid3, "开放最短路径优先"),
        ("网络层实验指导手册.txt", sid3, ""),
    ):
        result = ask(client, query, term="2026秋")
        hits = [row for row in result["citations"] if row["id"] == sid]
        assert hits and phrase in hits[0]["quote"], (query, result["answer"])
        if sid == sid3:
            assert hits[0]["attachment_filename"] == "网络层实验指导手册.txt"
    fallback = ask(client, "计算机网络火星着陆器的燃料系统参数", term="2026秋")
    assert not fallback["citations"] and fallback["sufficiency"] == "insufficient"
    assert {sid1, sid2, sid3} <= {row["id"] for row in fallback["related_materials"]}
    assert other_term not in {row["id"] for row in fallback["related_materials"]}
    assert "仅供查阅" in fallback["answer"]
    assert ask(client, "计算机网络", term="2031春")["citations"] == []
    assert ask(client, "计算机网络", term="2031春")["related_materials"] == []
    assert "暂无已发布" in ask(client, "计算机网络", term="2031春")["answer"]
    assert not ask(client, "计算机网络期末考试占总评多少")["citations"]
    url = f"/api/sources/{sid3}/attachments/{file_id}/original"
    assert client.get(url).content == text.encode()


def test_exact_short_latin_boundaries_and_unrelated_text():
    assert retrieval._best_passage("IP", "使用 RIP 路由协议。", [], False) is None
    assert retrieval._best_passage("IP", "网际协议的地址体系。", [], False)
    assert retrieval._best_passage("路由", "静态路由配置", [], False)
    assert retrieval._best_passage("火星着陆器系统参数是多少", "先记录例题计算步骤和整理笔记。", [], False) is None


def test_model_decline_preserves_real_matching_passage_as_context(monkeypatch):
    monkeypatch.setattr(ai, "settings", replace(ai.settings, ai_base_url="test", ai_api_key="test", ai_model="test"))
    async def decline(*args, **kwargs):
        return '{"source_codes":[]}'
    monkeypatch.setattr(ai, "_chat", decline)
    item = {"id": 1, "source_code": "SYN", "answer_excerpt": "开放最短路径优先实验采用链路状态表。",
        "citation_use": "primary", "_qa_topic_match": True, "independent_origin": ("x",)}
    text, mode, ids = asyncio.run(ai.answer_from_evidence("OSPF", [item]))
    assert mode == "insufficient" and ids == [1]
    assert item["citation_use"] == "supplement" and "模型未确认" in item["scope_note"]
    assert "开放最短路径优先" in text
