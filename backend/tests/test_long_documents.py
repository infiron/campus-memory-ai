"""Synthetic full-length lecture materials and simulated configured AI responses."""
import base64
import hashlib
import io
import json
import zipfile
from dataclasses import replace
from types import SimpleNamespace

from PIL import Image
from app import experience_attachments as attachments, file_import
from app.services import attachment_ai, document_vision
from test_file_import import submit
from test_attachment_ai import setup
from test_experience_attachments import confirm
from test_attachment_publication import authorize
from test_qa_flexible_retrieval import ask, draft, publish


def lecture_pdf(pages=24):
    # Every page has searchable text, a genuine vector figure, and an identifiable late passage.
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    ids = []
    for i in range(pages):
        page_id = len(objects) + 1
        ids.append(page_id)
        lines = [f"Page {i+1} lecture material: routing protocol and example number {j+1}." for j in range(19)]
        lines.append("Final lecture secret keyword: ZIRCONLATEPROTOCOL" if i == pages - 1 else f"Summary of page {i+1}.")
        stream = ("20 130 150 60 re S 20 130 m 170 190 l S\nBT /F1 10 Tf 45 760 Td 15 TL\n" +
                  "\n".join(f"({line}) Tj T*" for line in lines) + "\nET").encode()
        objects.extend([f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {page_id+1} 0 R >>".encode(),
                        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"])
    kids = " ".join(f"{x} 0 R" for x in ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>".encode()
    output = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return bytes(output)


def lecture_pptx():
    buf = io.BytesIO()
    p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    order = list(range(22, 0, -1))
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("ppt/presentation.xml", f'<p:presentation xmlns:p="{p}" xmlns:r="{r}"><p:sldIdLst>' +
                   "".join(f'<p:sldId id="{255+i}" r:id="rId{i}"/>' for i in order) + "</p:sldIdLst></p:presentation>")
        z.writestr("ppt/_rels/presentation.xml.rels", '<Relationships>' +
                   "".join(f'<Relationship Id="rId{i}" Type="{r}/slide" Target="slides/slide{i}.xml"/>' for i in order) + "</Relationships>")
        for i in order:
            body = ("Lecture slide " + str(i) + ": packet forwarding principle. ") * 20
            if i == 1:
                body += "LASTSLIDEKEYWORD"
            z.writestr(f"ppt/slides/slide{i}.xml", f'<p:sld xmlns:p="{p}" xmlns:a="{a}"><a:p><a:r><a:t>{body}</a:t></a:r></a:p></p:sld>')
    return buf.getvalue()


def lecture_xlsx():
    buf = io.BytesIO()
    s = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{s}" xmlns:r="{r}"><sheets><sheet name="Practice" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", f'<Relationships><Relationship Id="rId1" Type="{r}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{s}"><sheetData><row><c r="A1" t="inlineStr"><is><t>Subnet practice</t></is></c><c r="B1"><f>2+3</f><v>5</v></c></row></sheetData></worksheet>')
    return buf.getvalue()


def test_full_pdf_and_powerpoint_are_not_truncated(client, tokens):
    owner = tokens("contributor_demo")
    caps = client.get("/api/experiences/file-import", headers=owner).json()
    assert caps["max_text"] is None and caps["max_pages"] is None and caps["max_bytes"] >= 100 * 1024**2
    for name, data, pages, keyword in [
        ("Lecture.pdf", lecture_pdf(), 24, "ZIRCONLATEPROTOCOL"),
        ("Lecture.pptx", lecture_pptx(), 22, "LASTSLIDEKEYWORD"),
    ]:
        _, _, path = setup(client, owner, name, data)
        response = client.post(path, headers=owner, json={})
        assert response.status_code == 200, response.text[:400]
        result = response.json()
        assert result["status"] == "ready", result["extraction"]
        assert len(result["text"]) > 12000 and keyword in result["text"]
        assert result["extraction"]["pages"] == pages
        assert len(result["extraction"]["sections"]) == pages
        assert keyword in json.dumps(result["document_summary"]["sections"], ensure_ascii=False)
        assert result["document_summary"]["total_chunks"] > 1
        if name.endswith(".pdf"):
            assert result["document_summary"]["visual_sections"] == pages
        else:
            assert result["text"].startswith("Lecture slide 22")
    _, _, path = setup(client, owner, "practice.xlsx", lecture_xlsx())
    out = client.post(path, headers=owner, json={}).json()
    assert "Subnet practice" in out["text"] and "=2+3" in out["text"]


def test_long_text_is_published_and_late_content_is_searchable(client, tokens):
    owner, reviewer = tokens("contributor_demo"), tokens("reviewer_demo")
    course = next(c for c in client.get("/api/courses").json() if c["name"] == "计算机网络")
    exp = draft(client, owner, course["id"], "合成完整课件分享。")
    from test_experience_attachments import upload
    path = f"/api/experiences/{exp}/attachments"
    data = lecture_pdf()
    fid = upload(client, path, owner, "Full lecture.pdf", data).json()["id"]
    result = client.post(f"{path}/{fid}/analysis", headers=owner, json={}).json()
    assert len(result["text"]) > 12000
    authorize(client, path, fid, owner, result["text"])
    original = client.put(f"{path}/{fid}/original-publication", headers=owner,
        json={"authorize": True, "expected_file_sha256": hashlib.sha256(data).hexdigest(),
              "expected_text_sha256": hashlib.sha256(result["text"].encode()).hexdigest()})
    assert original.status_code == 200, original.text
    sid = publish(client, owner, reviewer, exp, [fid], [fid])
    hits = ask(client, "ZIRCONLATEPROTOCOL", course_id=course["id"])["citations"]
    assert any(h["id"] == sid and "ZIRCONLATEPROTOCOL" in h["quote"] for h in hits)
    assert client.get(f"/api/sources/{sid}/attachments/{fid}/original").content == data


def test_ai_batches_all_text_and_actual_pdf_page_images(client, tokens, monkeypatch):
    owner = tokens("contributor_demo")
    _, _, path = setup(client, owner, "Lecture.pdf", lecture_pdf(14))
    for module in (attachments, attachment_ai, document_vision):
        monkeypatch.setattr(module, "settings", replace(module.settings, ai_base_url="http://mock.invalid",
                                                        attachment_vision_enabled=True))
    text_batches, visual_pages = [], []
    async def text_chat(messages, **kwargs):
        incoming = messages[1]["content"]
        if not incoming.startswith("{"):
            return SimpleNamespace(value="Synthetic full-document synthesis")
        payload = json.loads(incoming)
        text_batches.append(" ".join(payload["attachment"]))
        return SimpleNamespace(value=json.dumps({"summary":{"difficulty":[],"assignments":[],"assessment":[],"advice":[]},
                    "findings":[],"overview":"Synthetic section summary","key_points":["Study routing examples"]}))
    async def vision_chat(messages, **kwargs):
        parts = messages[1]["content"]
        if isinstance(parts, str):
            return SimpleNamespace(value="Synthetic synthesis of all PDF page visuals")
        numbers = []
        for item in parts:
            if item["type"] == "text" and item["text"].startswith("第 "):
                numbers.append(int(item["text"].split()[1]))
            if item["type"] == "image_url":
                raw = base64.b64decode(item["image_url"]["url"].split(",", 1)[1])
                with Image.open(io.BytesIO(raw)) as image:
                    assert image.format == "JPEG" and image.width > 500 and image.height > 500
        visual_pages.extend(numbers)
        return SimpleNamespace(value=json.dumps([{"page": n, "summary": "Synthetic visual figure interpretation", "uncertain": ""} for n in numbers]))
    monkeypatch.setattr(attachment_ai, "chat", text_chat)
    monkeypatch.setattr(document_vision, "chat", vision_chat)
    assert client.post(path, headers=owner, json={"use_vision":True}).status_code == 422
    local = client.post(path, headers=owner, json={}).json()
    assert not text_batches and not visual_pages and local["document_summary"]["mode"] == "local-extractive"
    result = client.post(path, headers=owner, json={"use_model":True,"use_vision":True})
    assert result.status_code == 200, result.text[:400]
    out = result.json()
    assert len(text_batches) > 1 and "ZIRCONLATEPROTOCOL" in text_batches[-1]
    assert out["document_summary"]["mode"] == "model-all"
    assert visual_pages == list(range(1, 15))
    assert out["visual_analysis"]["status"] == "complete" and out["visual_analysis"]["analyzed_pages"] == 14


def test_vision_privacy_and_role(client, tokens, monkeypatch):
    owner, reviewer = tokens("contributor_demo"), tokens("reviewer_demo")
    exp, _, path = setup(client, owner, "lecture.pdf", lecture_pdf(1))
    assert client.post(path, headers=owner, json={"use_model":True,"use_vision":True}).status_code == 422
    monkeypatch.setattr(attachments, "settings", replace(attachments.settings, ai_base_url="http://mock.invalid", attachment_vision_enabled=True))
    confirm(client, exp, owner)
    assert client.post(path, headers=reviewer, json={"use_model":True,"use_vision":True}).status_code == 403


def test_partial_provider_failure_preserves_full_local_analysis(client, tokens, monkeypatch):
    owner = tokens("contributor_demo")
    _, _, path = setup(client, owner, "lecture.pdf", lecture_pdf(14))
    monkeypatch.setattr(attachment_ai, "settings", replace(attachment_ai.settings, ai_base_url="http://mock.invalid"))
    calls = []
    async def partial(messages, **kwargs):
        calls.append(messages)
        if len(calls) > 1:
            raise RuntimeError("synthetic offline")
        return SimpleNamespace(value=json.dumps({"summary":{"difficulty":[],"assignments":[],"assessment":[],"advice":[]},
                    "findings":[],"overview":"Synthetic first section","key_points":["Routing"]}))
    monkeypatch.setattr(attachment_ai, "chat", partial)
    out = client.post(path, headers=owner, json={"use_model":True}).json()
    assert out["document_summary"]["mode"] == "model-partial"
    assert out["document_summary"]["model_chunks"] == 1
    assert "ZIRCONLATEPROTOCOL" in json.dumps(out["document_summary"]["sections"])
    assert "ZIRCONLATEPROTOCOL" in out["text"] and out["model_note"] == "model-partial"


def test_multimodal_router_keeps_existing_text_model(client, monkeypatch):
    import asyncio
    from app.services import llm
    monkeypatch.setattr(llm, "settings", replace(llm.settings, ai_base_url="http://localhost:11434/v1",
        ai_api_key="synthetic", ai_model="text-model", llm_primary_adapter="ollama", llm_provider="openai_compatible",
        attachment_vision_enabled=True, attachment_vision_model="vision-model"))
    observed = []
    async def fake_transport(profile, payload, timeout):
        observed.append((profile.model, payload["messages"][0]["content"]))
        return {"model":profile.model,"choices":[{"message":{"content":"OK"}}]}
    monkeypatch.setattr(llm, "_request", fake_transport)
    parts = [{"type":"text","text":"test"},{"type":"image_url","image_url":{"url":"data:image/jpeg;base64,AAAA"}}]
    asyncio.run(llm.chat([{"role":"user","content":parts}], attachment_vision=True))
    asyncio.run(llm.chat([{"role":"user","content":"test"}]))
    assert observed == [("vision-model", parts), ("text-model", "test")]
