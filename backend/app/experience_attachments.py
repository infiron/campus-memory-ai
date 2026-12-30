"""Private original-file storage, separate from OCR, public sources and AI inputs."""
import asyncio
import hashlib
import io
import unicodedata
import zipfile
from threading import BoundedSemaphore
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from .config import settings
from .course_management import lock_catalog
from .database import get_db
from .file_import import MAX_BYTES
from .models import Experience, ExperienceAttachment, OperationLog, User
from .security import get_current_session, get_current_user, has_role, require_roles

router = APIRouter(prefix="/api/experiences/{experience_id}/attachments", tags=["private review attachments"])
MAX_FILES = 3
MAX_TOTAL_BYTES = 20 * 1024 * 1024
EDITABLE = {"draft", "returned"}
REVIEWABLE = {"pending_review", "needs_more_evidence", "published", "withdrawn", "rejected"}
TYPES = {
    "txt": "text/plain",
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
        raise HTTPException(415, "仅支持 TXT、DOCX、PDF、PNG、JPEG 或 WebP。")
    return name, extension, TYPES[extension]


def _matches_format(data, extension):
    # Lightweight type checks only: no rendering, OCR, execution or unpacking.
    # Files are always offered as downloads, never embedded in the page.
    if extension == "txt":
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
    if extension == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = archive.infolist()
                names = {entry.filename for entry in entries}
                return (len(entries) <= 2000 and len(names) == len(entries)
                        and {"[Content_Types].xml", "word/document.xml"} <= names
                        and sum(entry.file_size for entry in entries) <= 100 * 1024 * 1024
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
    return {"results": [_metadata(file) for file in _files(db, exp, owner)],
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
        raise HTTPException(413, "每条经验最多 3 个附件，合计不得超过 20 MB。")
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
            raise HTTPException(413, "单个附件不得超过 10 MB。")
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, "附件上传繁忙，请稍后重试。")
    try:
        buffer = bytearray()
        try:
            async with asyncio.timeout(30):
                async for chunk in request.stream():
                    if len(buffer) + len(chunk) > MAX_BYTES:
                        raise HTTPException(413, "单个附件不得超过 10 MB。")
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
    db.delete(file)
    db.add(OperationLog(actor_id=user.id, action="experience.attachment_remove", target_type="experience",
                       target_id=str(exp.id), result="success", details={"attachment_id": attachment_id}))
    db.commit()
    return {"message": "已移除未送审附件。"}
