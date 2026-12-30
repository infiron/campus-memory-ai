"""Contributor-only transient extraction, deliberately separate from publication."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import BoundedSemaphore
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .config import settings
from .security import require_roles
from .services.input_policy import privacy_warnings

router = APIRouter(prefix="/api/experiences/file-import", tags=["file import"])
MAX_BYTES = settings.attachment_max_mb * 1024 * 1024
WINDOWS_OCR_LANGUAGES = ("zh-Hans-CN", "en-US")
MEDIA_TYPES = {
    "text/plain", "text/csv", "text/markdown", "application/pdf",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "image/png", "image/jpeg", "image/webp",
}
# Limit expensive extraction to one in-flight upload per server process.
_slots = BoundedSemaphore(1)
_worker = Path(__file__).parent / "services" / "file_import_worker.py"
_contributor = Annotated[object, Depends(require_roles("contributor"))]


def ocr_engine():
    configured = settings.ocr_engine
    if configured == "auto":
        return "windows" if sys.platform == "win32" else "tesseract"
    if configured not in {"windows", "tesseract"}:
        raise HTTPException(503, "OCR_ENGINE 设置无效，请使用 auto、windows 或 tesseract。")
    return configured


@router.get("")
def capability(_user: _contributor):
    engine = ocr_engine()
    return {"enabled": settings.file_import_enabled, "max_bytes": MAX_BYTES, "max_text": None, "max_pages": None, "max_experience_text": 12000, "max_files": settings.attachment_max_files,
            "max_total_bytes": settings.attachment_total_mb * 1024 * 1024,
            "vision_configured": settings.attachment_vision_enabled and settings.llm_enabled,
            "model_configured": settings.llm_enabled, "ocr_engine": engine, "ocr_languages": list(WINDOWS_OCR_LANGUAGES) if engine == "windows" else []}


def _worker_environment():
    # Do not pass provider API keys, database settings or authentication secrets
    # to the document decoder process. Keep only OS/runtime/OCR essentials.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
        "LANG", "LC_ALL", "TESSDATA_PREFIX", "LD_LIBRARY_PATH",
    }}
    env["CAMPUS_DOCUMENT_MAX_BYTES"] = str(MAX_BYTES)
    return env


def render_pdf_pages(data, destination):
    completed = subprocess.run([sys.executable, str(_worker), "--render-pdf", str(destination)],
                               input=data, capture_output=True, timeout=settings.document_timeout_seconds,
                               env=_worker_environment(), check=False)
    if completed.returncode:
        raise ValueError("PDF visual rendering failed")
    payload = json.loads(completed.stdout)
    if "error" in payload:
        raise ValueError("PDF visual rendering failed")
    return payload["result"]["pages"]


def _extract(data, media_type, engine, language, mode="transient"):
    try:
        completed = subprocess.run(
            [sys.executable, str(_worker), media_type, settings.ocr_executable, settings.ocr_languages, engine, language, mode],
            input=data, capture_output=True, timeout=settings.document_timeout_seconds, env=_worker_environment(), check=False,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "文件处理达到服务器时间限制；请重试或由管理员提高 DOCUMENT_TIMEOUT_SECONDS。")
    except OSError:
        raise HTTPException(503, "文件提取服务暂不可用。")
    if completed.returncode != 0:
        raise HTTPException(503, "文件提取服务暂不可用。")
    try:
        payload = json.loads(completed.stdout)
    except (ValueError, UnicodeError):
        raise HTTPException(503, "文件提取结果无效，请重试。")
    if "error" in payload:
        raise HTTPException(payload["status"], payload["error"])
    result = payload["result"]
    return {**result, "privacy_warnings": privacy_warnings(result["text"])}


@router.post("", openapi_extra={"requestBody": {"required": True, "content": {
    media: {"schema": {"type": "string", "format": "binary"}} for media in sorted(MEDIA_TYPES)
}}})
async def import_file(request: Request, _user: _contributor):
    if not settings.file_import_enabled:
        raise HTTPException(503, "文件导入尚未启用，请联系管理员。")
    engine = ocr_engine()
    language = request.query_params.get("ocr_language")
    if engine == "windows":
        language = language or WINDOWS_OCR_LANGUAGES[0]
        if language not in WINDOWS_OCR_LANGUAGES:
            raise HTTPException(422, "请选择简体中文或英语 OCR。")
    elif language is not None:
        raise HTTPException(422, "当前 OCR 引擎不支持单独选择识别语言。")
    else:
        language = ""
    media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media not in MEDIA_TYPES:
        raise HTTPException(415, "仅支持 TXT、MD、CSV、DOCX、PPTX、XLSX、PDF、PNG、JPEG、WebP 文件。")
    length = request.headers.get("content-length")
    if length is not None:
        try:
            if int(length) < 0:
                raise ValueError
            if int(length) > MAX_BYTES:
                raise HTTPException(413, f"文件大小不得超过 {MAX_BYTES // (1024 * 1024)} MB。")
        except ValueError:
            raise HTTPException(400, "文件长度无效。")
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, "当前正在提取其他文件，请稍后重试。")
    try:
        data = bytearray()
        try:
            async with asyncio.timeout(300):
                async for chunk in request.stream():
                    if len(data) + len(chunk) > MAX_BYTES:
                        raise HTTPException(413, f"文件大小不得超过 {MAX_BYTES // (1024 * 1024)} MB。")
                    data.extend(chunk)
        except TimeoutError:
            raise HTTPException(408, "文件上传超时，请重试。")
        if not data:
            raise HTTPException(422, "不能上传空文件。")
        return await run_in_threadpool(_extract, bytes(data), media, engine, language)
    finally:
        _slots.release()
