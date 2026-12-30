"""Private original-file storage and consent-based document analysis, separate from public sources."""
import asyncio
import hashlib
import io
import unicodedata
import zipfile
from typing import Literal
from threading import BoundedSemaphore
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from .config import settings
from .course_management import lock_catalog
from .database import get_db
from . import file_import
from .file_import import MAX_BYTES
from .models import Experience, ExperienceAttachment, ExperienceAttachmentAnalysis, ExperienceAttachmentPublication, ExperienceAttachmentOriginalPublication, OperationLog, User, utcnow
from .services import attachment_ai, attachment_publication, document_summary, document_vision
from .services.input_policy import privacy_warnings
from .services.ai_review_decision import suspend_invalid_publications
from .security import get_current_session, get_current_user, has_role, require_roles

router = APIRouter(prefix="/api/experiences/{experience_id}/attachments", tags=["private review attachments"])
MAX_FILES = settings.attachment_max_files
MAX_TOTAL_BYTES = settings.attachment_total_mb * 1024 * 1024
EDITABLE = {"draft", "returned"}
REVIEWABLE = {"pending_review", "needs_more_evidence", "published", "withdrawn", "rejected"}
TYPES = {
    "txt": "text/plain", "md": "text/markdown", "csv": "text/csv",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp",
}
_slots = BoundedSemaphore(2)


def _experience(db, experience_id, user, *, write=False):
    exp = db.get(Experience, experience_id)
    if exp is None:
        raise HTTPException(404, "经验或附件不存在。")
    owner = exp.submitter_id == user.id
    reviewer = (has_role(user, "reviewer", "admin") and exp.status in REVIEWABLE
                and (exp.status != "rejected" or has_role(user, "admin")))
    if write:
        if not owner or not has_role(user, "contributor"):
            raise HTTPException(403, "仅原贡献者可以管理自己的附件。")
        if exp.status not in EDITABLE:
            raise HTTPException(409, "当前状态不可修改附件，请先修订经验。")
    elif not owner and not reviewer:
        raise HTTPException(403, "无权查看此经验的私有附件。")
    return exp, owner


def _files(db, exp, owner):
    query = select(ExperienceAttachment).where(ExperienceAttachment.experience_id == exp.id)
    if not owner:
        query = query.where(ExperienceAttachment.submitted_at.is_not(None))
    return db.scalars(query.order_by(ExperienceAttachment.id)).all()


def _metadata(file):
    return {"id": file.id, "filename": file.filename, "media_type": file.media_type,
            "byte_size": file.byte_size, "created_at": file.created_at.isoformat(),
            "submitted": file.submitted_at is not None}


def _name(encoded):
    try:
        name = unquote(encoded, errors="strict")
    except UnicodeError:
        raise HTTPException(422, "文件名编码无效。")
    if (not name or len(name.encode("utf-8")) > 255 or name != name.strip()
            or name.endswith(".") or any(c in '/\\:*?"<>|' or unicodedata.category(c).startswith("C") for c in name)
            or "." not in name or name.startswith(".")):
        raise HTTPException(422, "文件名无效，请使用普通文件名。")
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                *(f"LPT{i}" for i in range(1, 10))}
    if name.split(".", 1)[0].rstrip().upper() in reserved:
        raise HTTPException(422, "文件名无效，请使用普通文件名。")
    extension = name.rsplit(".", 1)[1].lower()
    if extension not in TYPES:
        raise HTTPException(415, "仅支持 TXT、MD、CSV、DOCX、PPTX、XLSX、PDF、PNG、JPEG 或 WebP。旧版 PPT 请另存为 PPTX。")
    return name, extension, TYPES[extension]


def _matches_format(data, extension):
    # Lightweight type checks only: no rendering, OCR, execution or unpacking.
    # Only separately authorized raster originals may later be previewed.
    if extension in {"txt", "md", "csv"}:
        try:
            decoded = data.decode("utf-8-sig")
            return bool(decoded.strip()) and "\x00" not in decoded
        except UnicodeError:
            return False
    if extension == "pdf":
        return data.startswith(b"%PDF-")
    if extension == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if extension in {"jpg", "jpeg"}:
        return data.startswith(b"\xff\xd8\xff")
    if extension == "webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if extension in {"docx", "pptx", "xlsx"}:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = archive.infolist()
                names = {entry.filename for entry in entries}
                required = {"docx": "word/document.xml", "pptx": "ppt/presentation.xml",
                            "xlsx": "xl/workbook.xml"}[extension]
                return (len(entries) <= 50000 and len(names) == len(entries)
                        and {"[Content_Types].xml", required} <= names
                        and sum(entry.file_size for entry in entries) <= 512 * 1024 * 1024
                        and not any(entry.flag_bits & 1 or "vbaproject" in entry.filename.lower()
                                    for entry in entries))
        except (ValueError, zipfile.BadZipFile, OSError):
            return False
    return False


def _lookup(db, exp, owner, attachment_id):
    file = db.get(ExperienceAttachment, attachment_id)
    if file is None or file.experience_id != exp.id or (not owner and file.submitted_at is None):
        raise HTTPException(404, "附件不存在或不可访问。")
    return file


@router.get("")
def list_attachments(experience_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    exp, owner = _experience(db, experience_id, user)
    results = []
    for file in _files(db, exp, owner):
        analysis = db.get(ExperienceAttachmentAnalysis, file.id)
        publication = db.get(ExperienceAttachmentPublication, file.id)
        results.append({**_metadata(file), "analysis_status": _analysis_status(analysis, file),
                        "publication_status": _publication_state(db, exp, file, publication)})
    return {"results": results,
            "analysis_enabled": settings.file_import_enabled,
            "can_upload": settings.file_import_enabled and owner and has_role(user, "contributor")
                          and exp.status in EDITABLE,
            "max_files": MAX_FILES, "max_bytes": MAX_BYTES, "max_total_bytes": MAX_TOTAL_BYTES}


def _store(db, request, experience_id, filename, media, data):
    # Recheck session and state after the bounded upload, under the same lock as confirmation.
    lock_catalog(db)
    db.expire_all()
    session = get_current_session(request.headers.get("authorization"), db)
    user = db.get(User, session.user_id)
    exp, _ = _experience(db, experience_id, user, write=True)
    if not settings.file_import_enabled:
        raise HTTPException(503, "原始附件上传未启用。")
    files = _files(db, exp, True)
    digest = hashlib.sha256(data).hexdigest()
    for file in files:
        if file.sha256 == digest and file.filename == filename:
            return _metadata(file)  # safe retry after an uncertain response
    if len(files) >= MAX_FILES or sum(file.byte_size for file in files) + len(data) > MAX_TOTAL_BYTES:
        raise HTTPException(413, f"每条经验最多 {MAX_FILES} 个附件，合计不得超过 {MAX_TOTAL_BYTES // (1024 * 1024)} MB。")
    file = ExperienceAttachment(experience_id=exp.id, filename=filename, media_type=media,
                                byte_size=len(data), sha256=digest, content=data)
    db.add(file)
    db.flush()
    db.add(OperationLog(actor_id=user.id, action="experience.attachment_add", target_type="experience",
                       target_id=str(exp.id), result="success", details={"attachment_id": file.id}))
    db.commit()
    return _metadata(file)


@router.post("")
async def upload_attachment(
    experience_id: int, request: Request, filename: str = Header(alias="X-Attachment-Name", max_length=2048),
    db: Session = Depends(get_db), user: User = Depends(require_roles("contributor"))
):
    if not settings.file_import_enabled:
        raise HTTPException(503, "原始附件上传未启用。")
    _experience(db, experience_id, user, write=True)
    db.rollback()  # do not hold a database transaction during the network upload
    name, extension, media = _name(filename)
    length = request.headers.get("content-length")
    if length is not None:
        try:
            size = int(length)
            if size < 0:
                raise ValueError
        except ValueError:
            raise HTTPException(400, "文件长度无效。")
        if size > MAX_BYTES:
            raise HTTPException(413, f"单个附件不得超过 {MAX_BYTES // (1024 * 1024)} MB。")
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, "附件上传繁忙，请稍后重试。")
    try:
        buffer = bytearray()
        try:
            async with asyncio.timeout(300):
                async for chunk in request.stream():
                    if len(buffer) + len(chunk) > MAX_BYTES:
                        raise HTTPException(413, f"单个附件不得超过 {MAX_BYTES // (1024 * 1024)} MB。")
                    buffer.extend(chunk)
        except TimeoutError:
            raise HTTPException(408, "附件上传超时，请重试。")
        data = bytes(buffer)
        if not data or not await run_in_threadpool(_matches_format, data, extension):
            raise HTTPException(422, "文件为空或内容与扩展名不符。")
        try:
            return await run_in_threadpool(_store, db, request, experience_id, name, media, data)
        except SQLAlchemyError:
            # Database exception strings can contain the original binary or filename.
            # Do not leak those values into the server log or HTTP error.
            db.rollback()
            raise HTTPException(503, "附件保存失败，请稍后重试。") from None
    finally:
        _slots.release()


@router.get("/{attachment_id}/download")
def download_attachment(experience_id: int, attachment_id: int, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    exp, owner = _experience(db, experience_id, user)
    file = _lookup(db, exp, owner, attachment_id)
    extension = file.filename.rsplit(".", 1)[1].lower()
    return Response(content=file.content, media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename=\"attachment.{extension}\"; filename*=UTF-8''{quote(file.filename, safe='')}",
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox",
    })


@router.delete("/{attachment_id}")
def delete_attachment(experience_id: int, attachment_id: int, db: Session = Depends(get_db),
                      user: User = Depends(require_roles("contributor"))):
    lock_catalog(db)
    exp, owner = _experience(db, experience_id, user, write=True)
    file = _lookup(db, exp, owner, attachment_id)
    if file.submitted_at is not None:
        raise HTTPException(409, "已送审附件为审核记录，不能删除；修订时可添加补充附件。")
    original = db.get(ExperienceAttachmentOriginalPublication, file.id)
    if original is not None:
        db.delete(original)
        db.flush()
    publication = db.get(ExperienceAttachmentPublication, file.id)
    if publication is not None:
        db.delete(publication)
        db.flush()
    analysis = db.get(ExperienceAttachmentAnalysis, file.id)
    if analysis is not None:
        db.delete(analysis)
        db.flush()
    db.delete(file)
    db.add(OperationLog(actor_id=user.id, action="experience.attachment_remove", target_type="experience",
                       target_id=str(exp.id), result="success", details={"attachment_id": attachment_id}))
    db.commit()
    return {"message": "已移除未送审附件。"}


class AnalysisRequest(BaseModel):
    ocr_language: Literal["zh-Hans-CN", "en-US"] | None = None
    refresh: StrictBool = False
    use_model: StrictBool = False
    use_vision: StrictBool = False


_analysis_slots = BoundedSemaphore(2)


def _analysis_status(analysis, file):
    if analysis is None or analysis.file_sha256 != file.sha256:
        return "not_analyzed"
    return "ready" if analysis.text else "needs_review"


def _analysis_result(db, exp, file, analysis, user, owner):
    status = _analysis_status(analysis, file)
    can_model = owner and has_role(user, "contributor") and exp.status in EDITABLE and settings.file_import_enabled
    can_analyze = settings.file_import_enabled and (can_model or
        (has_role(user, "reviewer", "admin") and file.submitted_at is not None and exp.status in REVIEWABLE))
    engine = file_import.ocr_engine() if settings.file_import_enabled else None
    out = {"status": status, "can_analyze": can_analyze, "can_model": can_model,
           "model_configured": settings.llm_enabled, "vision_configured": settings.llm_enabled and settings.attachment_vision_enabled and file.media_type == "application/pdf", "ocr_engine": engine,
           "ocr_languages": list(file_import.WINDOWS_OCR_LANGUAGES) if engine == "windows" else []}
    out.update(_publication_details(db, exp, file, analysis, user, owner))
    if status == "not_analyzed":
        return out
    model = analysis.model_result
    document = ((model or {}).get("document_summary") or analysis.extraction.get("document_summary")
                or (document_summary.local_overview(analysis.text, analysis.extraction) if "error" not in analysis.extraction else None))
    out["document_summary"] = document
    out["visual_analysis"] = (model or {}).get("visual_analysis")
    fresh = model is not None and (model.get("document_summary") is not None or "visual_analysis" not in model) and analysis.model_raw_sha256 == attachment_ai.digest(exp.raw_text)
    out.update({"text": analysis.text, "extraction": analysis.extraction, "ocr_language": analysis.ocr_language,
                "updated_at": analysis.updated_at.isoformat(), "model_note": analysis.model_note,
                "summary_mode": "configured-model" if model is not None and (model.get("document_summary") or "visual_analysis" not in model) else "local-rules",
                "comparison_mode": "configured-model" if fresh else "local-rules",
                "comparison_stale": model is not None and not fresh,
                "summary": model["summary"] if model is not None else attachment_ai.rule_summary(analysis.text),
                "findings": model["findings"] if fresh else (
                    attachment_ai.local_findings(exp.raw_text, analysis.text) if analysis.text else [])})
    return out


def _analysis_access(db, exp_id, attachment_id, user, use_model=False):
    exp, owner = _experience(db, exp_id, user)
    file = _lookup(db, exp, owner, attachment_id)
    editable_owner = owner and has_role(user, "contributor") and exp.status in EDITABLE
    reviewing = has_role(user, "reviewer", "admin") and file.submitted_at is not None and exp.status in REVIEWABLE
    if not settings.file_import_enabled:
        raise HTTPException(503, "附件分析尚未启用。")
    if not editable_owner and not reviewing:
        raise HTTPException(403, "当前状态不可分析附件。")
    if use_model and not editable_owner:
        raise HTTPException(403, "仅贡献者在送审前可授权配置模型分析附件文字。")
    return exp, file, owner


@router.get("/{attachment_id}/analysis")
def get_attachment_analysis(experience_id: int, attachment_id: int, response: Response,
                            db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    exp, owner = _experience(db, experience_id, user)
    file = _lookup(db, exp, owner, attachment_id)
    response.headers["Cache-Control"] = "private, no-store"
    return _analysis_result(db, exp, file, db.get(ExperienceAttachmentAnalysis, file.id), user, owner)


@router.post("/{attachment_id}/analysis")
async def analyze_attachment(experience_id: int, attachment_id: int, options: AnalysisRequest,
                             request: Request, response: Response, db: Session = Depends(get_db),
                             user: User = Depends(get_current_user)):
    """Analyze the saved bytes, not client-provided extracted text. No publication side effects."""
    if options.use_vision and not options.use_model:
        raise HTTPException(422, "视觉分析需要同时授权本次模型分析。")
    exp, file, owner = _analysis_access(db, experience_id, attachment_id, user, options.use_model)
    if options.use_vision and (not settings.attachment_vision_enabled or not settings.llm_enabled or file.media_type != "application/pdf"):
        raise HTTPException(422, "当前未配置 PDF 视觉模型。")
    previous = db.get(ExperienceAttachmentAnalysis, file.id)
    previous_updated_at = previous.updated_at if previous is not None else None
    valid = _analysis_status(previous, file) != "not_analyzed"
    if valid and not options.refresh and not options.use_model:
        response.headers["Cache-Control"] = "private, no-store"
        return _analysis_result(db, exp, file, previous, user, owner)
    if not _analysis_slots.acquire(blocking=False):
        raise HTTPException(429, "附件分析繁忙，请稍后重试。")
    try:
        engine = file_import.ocr_engine()
        language = ((options.ocr_language or (previous.ocr_language if valid else "") or
                     file_import.WINDOWS_OCR_LANGUAGES[0]) if engine == "windows" else "")
        raw_text, file_hash = exp.raw_text, file.sha256
        extract_again = not valid or options.refresh or (options.use_model and previous.extraction.get("version") != 2)
        if extract_again or options.use_vision:
            data, media = file.content, file.media_type
            if hashlib.sha256(data).hexdigest() != file_hash:
                raise HTTPException(409, "原始附件完整性校验失败，请联系管理员。")
        if not extract_again:
            text, extraction = previous.text, dict(previous.extraction)
            language = previous.ocr_language
        db.rollback()  # no transaction across OCR or model requests
        if extract_again:
            if not file_import._slots.acquire(blocking=False):
                raise HTTPException(429, "正在识别其他文件，请稍后重试。")
            try:
                try:
                    extracted = await run_in_threadpool(file_import._extract, data, media, engine, language, "saved")
                    text = extracted.pop("text")
                    extraction = extracted
                except HTTPException as exc:
                    # Keep the original attachment available; failures are visible/retryable.
                    text, extraction = "", {"error": str(exc.detail)}
            finally:
                file_import._slots.release()
        if "error" not in extraction and "document_summary" not in extraction:
            extraction["document_summary"] = await run_in_threadpool(document_summary.local_overview, text, extraction)
        model, note = None, None
        if options.use_model and (text or options.use_vision):
            # A fresh explicit request authorizes this call only, not future automatic sends.
            def authorize_dispatch():
                db.expire_all()
                try:
                    active_session = get_current_session(request.headers.get("authorization"), db)
                    active_user = db.get(User, active_session.user_id)
                    current_exp, current_file, _ = _analysis_access(db, experience_id, attachment_id, active_user, True)
                    if current_exp.raw_text != raw_text or current_file.sha256 != file_hash:
                        raise HTTPException(409, "附件或原文已修改，请重新发起分析。")
                    return current_file.filename
                finally:
                    db.rollback()
            filename_for_privacy = authorize_dispatch()
            if text:
                model, note = await attachment_ai.model_analysis(raw_text, text, extraction, authorize_dispatch)
            if options.use_vision:
                if privacy_warnings(filename_for_privacy + "\n" + text + "\n" + raw_text):
                    visual = {"status": "privacy-warning", "total_pages": extraction.get("pages", 0), "analyzed_pages": 0, "pages": []}
                else:
                    visual = await document_vision.analyze_pdf(data, text, extraction, raw_text, authorize_dispatch)
                # Retain visual coverage independently, even if text-model analysis was unavailable.
                model = model or {"summary": attachment_ai.rule_summary(text),
                                  "findings": attachment_ai.local_findings(raw_text, text)}
                model["visual_analysis"] = visual
        lock_catalog(db)
        db.expire_all()
        session = get_current_session(request.headers.get("authorization"), db)
        user = db.get(User, session.user_id)
        exp, file, owner = _analysis_access(db, experience_id, attachment_id, user, options.use_model)
        if file.sha256 != file_hash:
            raise HTTPException(409, "附件已变更，请刷新后重新分析。")
        existing = db.get(ExperienceAttachmentAnalysis, file.id)
        # Avoid replacing a concurrent successful result with an automatic local retry.
        if not options.refresh and not options.use_model and _analysis_status(existing, file) != "not_analyzed":
            response.headers["Cache-Control"] = "private, no-store"
            return _analysis_result(db, exp, file, existing, user, owner)
        if (existing.updated_at if existing is not None else None) != previous_updated_at:
            raise HTTPException(409, "附件已有新的分析结果，请刷新后重试。")
        # A failed retry must not destroy previously recovered text or model hints.
        if existing is not None and existing.text and not text:
            response.headers["Cache-Control"] = "private, no-store"
            return {**_analysis_result(db, exp, file, existing, user, owner),
                    "retry_error": extraction.get("error", "重新解析未获得文字，保留上次结果。")}
        if existing is None:
            existing = ExperienceAttachmentAnalysis(attachment_id=file.id, file_sha256=file_hash)
            db.add(existing)
        existing.text, existing.extraction, existing.ocr_language = text, extraction, language
        existing.file_sha256 = file_hash
        existing.model_result, existing.model_note = model, note
        existing.model_raw_sha256 = attachment_ai.digest(raw_text) if model is not None else None
        existing.updated_at = utcnow()
        db.add(OperationLog(actor_id=user.id, action="experience.attachment_analyze",
                            target_type="experience", target_id=str(exp.id), result="success",
                            details={"attachment_id": file.id, "mode": "configured-model" if model else "local-rules",
                                     "parsed": bool(text)}))
        db.commit()
        response.headers["Cache-Control"] = "private, no-store"
        return _analysis_result(db, exp, file, existing, user, owner)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(503, "附件分析暂无法保存，请稍后重试。") from None
    finally:
        _analysis_slots.release()


class PublicationAuthorization(BaseModel):
    authorize: StrictBool
    expected_text_sha256: str | None = Field(default=None, min_length=64, max_length=64)


def _publication_state(db, exp, file, publication):
    if not attachment_publication.valid_snapshot(file, publication):
        return "private"
    if publication.approved_at is not None and exp.status == "published":
        visible = exp.source and any(document["attachment_id"] == file.id for document in
            attachment_publication.published_documents(db, [exp.source.id]).get(exp.source.id, []))
        return "approved" if visible else "restricted"
    return "authorized"


def _publication_details(db, exp, file, analysis, user, owner):
    publication = db.get(ExperienceAttachmentPublication, file.id)
    status = _publication_state(db, exp, file, publication)
    contributor = owner and has_role(user, "contributor")
    current_text = analysis.text if _analysis_status(analysis, file) == "ready" else ""
    warnings = privacy_warnings(file.filename + "\n" + current_text)
    authorized = status != "private"
    original = db.get(ExperienceAttachmentOriginalPublication, file.id)
    original_authorized = attachment_publication.valid_original(file, publication, original)
    original_status = "private"
    if original_authorized:
        original_status = ("approved" if status == "approved" else "restricted") if (
            original.approved_at is not None and exp.status == "published") else "authorized"
    return {
        "publication": {
            "status": status,
            "authorized_text": publication.text if authorized else None,
            "authorized_at": publication.authorized_at.isoformat() if authorized else None,
            "text_sha256": publication.text_sha256 if authorized else None,
            "can_authorize": bool(contributor and exp.status in EDITABLE and settings.file_import_enabled
                                  and current_text and not warnings),
            "can_withdraw": bool(contributor and publication is not None),
            "can_review": bool(not owner and has_role(user, "reviewer", "admin")
                               and exp.status == "pending_review" and authorized and file.submitted_at is not None),
            "current_text_sha256": attachment_publication.text_digest(current_text) if current_text else None,
            "privacy_warnings": warnings,
            "original": {
                "status": original_status,
                "can_authorize": bool(contributor and exp.status in EDITABLE and authorized and
                                      settings.file_import_enabled),
                "can_withdraw": bool(contributor and original is not None),
                "can_review": bool(not owner and has_role(user, "reviewer", "admin") and exp.status == "pending_review"
                                   and original_authorized and file.submitted_at is not None),
                "file_sha256": file.sha256 if contributor or original_authorized else None,
            },
        }
    }


@router.put("/{attachment_id}/publication")
def set_attachment_publication(experience_id: int, attachment_id: int, body: PublicationAuthorization,
                               response: Response, db: Session = Depends(get_db),
                               user: User = Depends(require_roles("contributor"))):
    """Authorize the exact stored OCR snapshot, or withdraw its public-use authorization."""
    lock_catalog(db)
    exp, owner = _experience(db, experience_id, user)
    if not owner:
        raise HTTPException(403, "仅原贡献者可授权或撤回附件公开使用。")
    file = _lookup(db, exp, owner, attachment_id)
    analysis = db.get(ExperienceAttachmentAnalysis, file.id)
    publication = db.get(ExperienceAttachmentPublication, file.id)
    previously_approved = publication is not None and publication.approved_at is not None
    if body.authorize:
        _experience(db, experience_id, user, write=True)
        if not settings.file_import_enabled:
            raise HTTPException(503, "附件公开授权暂未启用。")
        if _analysis_status(analysis, file) != "ready":
            raise HTTPException(422, "请先解析文件并核对提取文字。")
        text = analysis.text
        digest = attachment_publication.text_digest(text)
        if digest != body.expected_text_sha256:
            raise HTTPException(409, "附件提取结果已变更，请刷新后重新核对并授权。")
        if privacy_warnings(file.filename + "\n" + text):
            raise HTTPException(422, "附件文字或文件名可能包含联系方式。请使用脱敏文件，不能直接公开。")
        if publication is None:
            publication = ExperienceAttachmentPublication(attachment_id=file.id, file_sha256=file.sha256,
                                                          text_sha256=digest, text=text, authorized_at=utcnow())
            db.add(publication)
        else:
            publication.text, publication.text_sha256, publication.file_sha256 = text, digest, file.sha256
            publication.authorized_at = utcnow()
            publication.approved_at = publication.approved_by = None
        action = "experience.attachment_publication_authorize"
    else:
        if publication is not None:
            db.delete(publication)
        action = "experience.attachment_publication_withdraw"
        # A pending reviewer must refresh after withdrawal; a public citation
        # must also become invalid, even if the experience itself stays visible.
        exp.updated_at = utcnow()
        if previously_approved and exp.source is not None:
            exp.source.updated_at = utcnow()
    # Changing or withdrawing text authorization also revokes the separate original consent.
    original = db.get(ExperienceAttachmentOriginalPublication, file.id)
    if original is not None:
        db.delete(original)
    db.add(OperationLog(actor_id=user.id, action=action, target_type="experience",
                       target_id=str(exp.id), result="success", details={"attachment_id": file.id}))
    db.flush()
    if not body.authorize and previously_approved:
        suspend_invalid_publications(db)
    db.commit()
    response.headers["Cache-Control"] = "private, no-store"
    return _publication_details(db, exp, file, analysis, user, owner)

class OriginalPublicationAuthorization(BaseModel):
    authorize: StrictBool
    expected_file_sha256: str | None = Field(default=None, min_length=64, max_length=64)
    expected_text_sha256: str | None = Field(default=None, min_length=64, max_length=64)


@router.put("/{attachment_id}/original-publication")
def set_original_publication(experience_id: int, attachment_id: int, body: OriginalPublicationAuthorization,
                             response: Response, db: Session = Depends(get_db),
                             user: User = Depends(require_roles("contributor"))):
    """Original bytes require distinct authorization, tied to the approved text snapshot."""
    lock_catalog(db)
    exp, owner = _experience(db, experience_id, user)
    if not owner:
        raise HTTPException(403, "仅原贡献者可授权或撤回原文件公开。")
    file = _lookup(db, exp, owner, attachment_id)
    publication = db.get(ExperienceAttachmentPublication, file.id)
    original = db.get(ExperienceAttachmentOriginalPublication, file.id)
    if body.authorize:
        _experience(db, experience_id, user, write=True)
        if not settings.file_import_enabled or not attachment_publication.valid_snapshot(file, publication):
            raise HTTPException(409, "请先核对并授权附件提取文字。")
        if body.expected_file_sha256 != file.sha256 or body.expected_text_sha256 != publication.text_sha256:
            raise HTTPException(409, "文件或文字授权已变化，请刷新后重新核对。")
        if original is None:
            original = ExperienceAttachmentOriginalPublication(attachment_id=file.id, file_sha256=file.sha256,
                text_sha256=publication.text_sha256, authorized_at=utcnow())
            db.add(original)
        else:
            original.file_sha256, original.text_sha256 = file.sha256, publication.text_sha256
            original.authorized_at = utcnow()
            original.approved_at = original.approved_by = None
        action = "experience.attachment_original_authorize"
    else:
        if original is not None:
            db.delete(original)
        exp.updated_at = utcnow()
        action = "experience.attachment_original_withdraw"
    db.add(OperationLog(actor_id=user.id, action=action, target_type="experience",
                       target_id=str(exp.id), result="success", details={"attachment_id": file.id}))
    db.commit()
    response.headers["Cache-Control"] = "private, no-store"
    return _publication_details(db, exp, file, db.get(ExperienceAttachmentAnalysis, file.id), user, owner)
