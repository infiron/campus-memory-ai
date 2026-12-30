"""Bounded, non-persistent document extraction in a separate local process.

The HTTP route owns authentication and the overall deadline. This worker takes
only bytes on stdin; it never opens an uploaded filename or calls an AI API.
"""
from contextlib import closing
import base64
import io
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import unicodedata
import zipfile

from defusedxml import ElementTree
from PIL import Image, ImageOps
import pypdfium2 as pdfium

try:
    from .office_document import archive_for, xml, extract_slides, extract_sheets
except ImportError:  # direct worker entry point
    from office_document import archive_for, xml, extract_slides, extract_sheets

MAX_BYTES = int(os.getenv("CAMPUS_DOCUMENT_MAX_BYTES", str(100 * 1024 * 1024)))
MAX_PIXELS = 16_000_000
MAX_DIMENSION = 6000
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
IMAGE_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}


class ImportFailure(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def clean_text(text):
    return "".join(
        c for c in text.replace("\r\n", "\n").replace("\r", "\n")
        if c in "\n\t" or unicodedata.category(c) not in {"Cc", "Cs"}
    ).strip()


def check_image_size(image):
    w, h = image.size
    if not (0 < w <= MAX_DIMENSION and 0 < h <= MAX_DIMENSION and w * h <= MAX_PIXELS):
        raise ImportFailure(422, "图片尺寸过大，请缩小至 1600 万像素以内且每边不超过 6000 像素。")


def ocr(image, executable, languages, engine="tesseract", language=""):
    check_image_size(image)
    # Normalize orientation/transparency and avoid sending EXIF to the engine.
    with ImageOps.exif_transpose(image) as oriented:
        with oriented.convert("RGBA") as rgba:
            with Image.new("RGBA", rgba.size, "white") as white:
                white.alpha_composite(rgba)
                with white.convert("RGB") as rgb:
                    if engine == "windows":
                        # Built-in Windows OCR has a smaller per-side pixel limit.
                        rgb.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
                    png = io.BytesIO()
                    rgb.save(png, format="PNG")
    if engine == "windows":
        return windows_ocr(png.getvalue(), language)
    if engine != "tesseract":
        raise ImportFailure(503, "OCR 引擎配置无效。")
    return tesseract_ocr(png.getvalue(), executable, languages)


def windows_powershell():
    if sys.platform != "win32":
        raise ImportFailure(503, "Windows OCR 仅在 Windows 系统中可用。")
    root = Path(os.environ.get("SystemRoot") or os.environ.get("SYSTEMROOT") or r"C:\Windows")
    return str(root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")


def windows_ocr(png, language):
    if language not in {"zh-Hans-CN", "en-US"}:
        raise ImportFailure(422, "请选择简体中文或英语 OCR。")
    # EncodedCommand transports a fixed, reviewable local script without shell
    # interpolation. Uploaded bytes go only through stdin; language is allowlisted.
    executable = windows_powershell()
    script = Path(__file__).with_name("windows_ocr.ps1").read_text(encoding="utf-8")
    command = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        result = subprocess.run(
            [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
            input=png, capture_output=True, timeout=20, check=False,
            env={**os.environ, "CAMPUS_OCR_LANGUAGE": language},
        )
    except OSError:
        raise ImportFailure(503, "Windows OCR 暂不可用，请检查 Windows PowerShell。")
    except subprocess.TimeoutExpired:
        raise ImportFailure(504, "Windows OCR 识别超时，请缩小图片后重试。")
    if result.returncode == 10:
        raise ImportFailure(503, "Windows 未安装所选 OCR 语言，请检查语言包或选择其他语言。")
    if result.returncode == 12:
        raise ImportFailure(422, "图片超出 Windows OCR 的尺寸限制，请缩小图片。")
    if result.returncode != 0:
        stage = result.stderr.decode("utf-8", errors="replace").strip()
        detail = f"（阶段：{stage}）" if stage in {"init", "engine", "stream", "decode", "recognize"} else ""
        raise ImportFailure(503, "Windows OCR 识别失败" + detail + "，请检查系统 OCR 语言包。")
    return clean_text(result.stdout.decode("utf-8", errors="replace"))


def tesseract_ocr(png, executable, languages):
    try:
        installed = subprocess.run([executable, "--list-langs"], capture_output=True, timeout=5, check=False)
        available = set(installed.stdout.decode("utf-8", errors="replace").splitlines())
        if installed.returncode or not set(languages.split("+")).issubset(available):
            raise ImportFailure(503, "OCR 所需语言未安装，请管理员检查 OCR_LANGUAGES 和 Tesseract 语言包。")
        result = subprocess.run(
            [executable, "stdin", "stdout", "-l", languages, "--psm", "3"],
            input=png, capture_output=True, timeout=15, check=False,
            env={**os.environ, "OMP_THREAD_LIMIT": "2"},
        )
    except (FileNotFoundError, PermissionError):
        raise ImportFailure(503, "本地 OCR 未安装或不可执行，请联系管理员配置 Tesseract。")
    except subprocess.TimeoutExpired:
        raise ImportFailure(504, "OCR 识别超时，请上传更清晰、较小的图片或拆分 PDF。")
    if result.returncode != 0:
        raise ImportFailure(503, "OCR 暂不可用，请检查 Tesseract 和已安装的识别语言。")
    return clean_text(result.stdout.decode("utf-8", errors="replace"))


def from_docx(data):
    with archive_for(data) as archive:
        root = xml(archive, "word/document.xml")
        if root.tag != WORD_NS + "document":
            raise ImportFailure(422, "DOCX 正文格式无效。")
        paragraphs = []
        for paragraph in root.iter(WORD_NS + "p"):
            parts = []
            for node in paragraph.iter():
                if node.tag == WORD_NS + "t":
                    parts.append(node.text or "")
                elif node.tag == WORD_NS + "tab":
                    parts.append("\t")
                elif node.tag == WORD_NS + "br":
                    parts.append("\n")
            text = clean_text("".join(parts))
            if text:
                paragraphs.append(text)
    return "\n".join(paragraphs)


def combine_sections(parts):
    """Immutable offsets into the exact extracted text used by Q&A."""
    texts, sections, offset = [], [], 0
    for label, raw, visual_count, *other in parts:
        text = clean_text(raw)
        if text and texts:
            offset += 2
        start = offset
        if text:
            texts.append(text)
            offset += len(text)
        sections.append({"label": label, "start": start, "end": offset,
                         "visual_objects": visual_count, "status": other[0] if other else ("text" if text else "empty")})
    return "\n\n".join(texts), sections


def from_pdf(data, executable, languages, engine="tesseract", language="", allow_empty=False):
    if not data.startswith(b"%PDF-"):
        raise ImportFailure(422, "文件内容不是有效 PDF。")
    parts, methods, failed = [], [], []
    with pdfium.PdfDocument(data) as doc:
        count = len(doc)
        if not count:
            raise ImportFailure(422, "PDF 没有页面。")
        for index in range(count):
            with closing(doc[index]) as page:
                with closing(page.get_textpage()) as textpage:
                    text = clean_text(textpage.get_text_bounded())
                # Detect raster figures; count vector paths as a structural signal, not a semantic interpretation.
                rasters = sum(1 for _ in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]))
                paths = sum(1 for _ in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_PATH]))
                visual = rasters + paths
                status = "text"
                if text:
                    methods.append("pdf_text")
                # A scanned page may also contain a tiny searchable page number/header.
                # Supplement sparse text layers containing a raster image with full-page OCR.
                if not text or (rasters and len(text) < 80):
                    w, h = page.get_size()
                    if not (math.isfinite(w) and math.isfinite(h) and w > 0 and h > 0):
                        raise ImportFailure(422, "PDF 页面尺寸无效。")
                    scale = min(3.0, (MAX_DIMENSION - 1) / max(w, h),
                                math.sqrt((MAX_PIXELS - MAX_DIMENSION * 2) / (w * h)))
                    if scale <= 0:
                        raise ImportFailure(422, "PDF 页面尺寸无效。")
                    try:
                        with closing(page.render(scale=scale, may_draw_forms=False)) as bitmap:
                            with bitmap.to_pil() as image:
                                recovered = ocr(image, executable, languages, engine, language)
                        methods.append("ocr")
                        if text and recovered and recovered not in text:
                            text += "\n" + recovered
                        elif recovered:
                            text = recovered
                        status = "ocr" if text else "empty"
                    except ImportFailure as error:
                        # Keep processing every page; flag the exact failed pages.
                        if not allow_empty and not text:
                            raise
                        failed.append(index + 1)
                        status = "ocr_incomplete" if text else "ocr_failed"
                parts.append((f"第 {index + 1} 页", text, visual, status))
    text, sections = combine_sections(parts)
    warnings = ["PDF 全页解析：提取文字层，无文字层或只有少量文字且含图片的页面使用 OCR。页面图形与图片已检测；仅配置视觉模型后可理解图表内容。"]
    if failed:
        warnings.append("以下页面 OCR 失败，文字可能不完整：" + "、".join(map(str, failed)) + "。可重试或授权视觉模型分析。")
    return text, sorted(set(methods)), count, warnings, sections


def extract(data, media_type, executable, languages, engine="tesseract", language="", mode="transient"):
    if not data or len(data) > MAX_BYTES:
        raise ImportFailure(422, "文件为空或超过服务器文件大小限制。")
    pages, warnings, sections = 1, [], []
    if media_type in {"text/plain", "text/csv", "text/markdown"}:
        text = data.decode("utf-8-sig")
        if "\x00" in text:
            raise ImportFailure(422, "文本文件必须为 UTF-8 编码。")
        methods = ["text"]
    elif media_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        text = from_docx(data)
        methods = ["docx_text"]
        warnings.append("Word 提取全部正文与表格文字；嵌入图片、页眉页脚不作语义识别。")
    elif media_type == "application/vnd.openxmlformats-officedocument.presentationml.presentation":
        parts = extract_slides(data)
        text, sections = combine_sections(parts)
        pages, methods = len(parts), ["pptx_text"]
        warnings.append("按幻灯片顺序提取全部文字、可读取的图表标签和讲者备注；幻灯片图片及布局不作视觉解读，请转存 PDF 后使用视觉分析。")
    elif media_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":
        parts = extract_sheets(data)
        text, sections = combine_sections(parts)
        pages, methods = len(parts), ["xlsx_text"]
        warnings.append("读取全部工作表单元格与公式文本；不执行公式或宏，图表需核对原文件。")
    elif media_type == "application/pdf":
        text, methods, pages, warnings, sections = from_pdf(data, executable, languages, engine, language,
                                                              allow_empty=mode == "saved")
    elif media_type in IMAGE_FORMATS:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != IMAGE_FORMATS[media_type] or getattr(image, "n_frames", 1) != 1:
                raise ImportFailure(422, "图片格式不匹配或包含多帧，仅支持单张静态图片。")
            check_image_size(image)
            text = ocr(image, executable, languages, engine, language)
        methods = ["ocr"]
    else:
        raise ImportFailure(415, "不支持此文件类型。")
    if not sections:
        text = clean_text(text)
        sections = [{"label": "全文", "start": 0, "end": len(text), "visual_objects": int(media_type in IMAGE_FORMATS),
                     "status": "ocr" if "ocr" in methods else "text"}]
    if not text and not (mode == "saved" and media_type == "application/pdf" and sections):
        raise ImportFailure(422, "没有提取到可用文字，请更换清晰的文件或手动输入。")
    if "ocr" in methods:
        warnings.append("OCR 可能出现错字、漏字或排版错误，请与原文件核对。")
        if engine == "windows":
            warnings.append("Windows OCR 按所选语言识别；中英文混合资料可能漏字，可切换语言重新识别。")
    return {"text": text, "methods": methods, "pages": pages, "sections": sections,
            "warnings": warnings, "format": media_type, "version": 2,
            "ocr_engine": engine if "ocr" in methods else None,
            "ocr_language": language if "ocr" in methods and engine == "windows" else None}


def render_pdf(data, destination):
    """Only writes numbered, locally rendered JPEGs to the caller's temporary directory."""
    if not data.startswith(b"%PDF-") or len(data) > MAX_BYTES:
        raise ValueError("invalid PDF")
    total = 0
    with pdfium.PdfDocument(data) as doc:
        for index in range(len(doc)):
            with closing(doc[index]) as page:
                w, h = page.get_size()
                if not (math.isfinite(w) and math.isfinite(h) and w > 0 and h > 0):
                    raise ValueError("invalid dimensions")
                scale = min(3.0, 1800 / max(w, h))
                with closing(page.render(scale=scale, may_draw_forms=False)) as bitmap:
                    with bitmap.to_pil() as image:
                        with image.convert("RGB") as rgb:
                            path = Path(destination) / f"{index + 1:08d}.jpg"
                            rgb.save(path, format="JPEG", quality=90)
                total += path.stat().st_size
                if total > 2 * 1024**3:
                    raise ValueError("temporary visual storage exhausted")
        return len(doc)


def main():
    try:
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
        if sys.argv[1] == "--render-pdf":
            result = {"pages": render_pdf(data, sys.argv[2])}
        else:
            result = extract(data, *sys.argv[1:])
        response = {"result": result}
    except ImportFailure as error:
        response = {"error": error.message, "status": error.status}
    except UnicodeDecodeError:
        response = {"error": "TXT 文件必须使用 UTF-8 编码。", "status": 422}
    except Exception:
        # Never expose exception text, file contents, or system paths.
        response = {"error": "文件无法解析，可能已损坏、加密或格式不匹配。", "status": 422}
    sys.stdout.buffer.write(json.dumps(response, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
