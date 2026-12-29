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

MAX_BYTES = 10 * 1024 * 1024
MAX_TEXT = 12000
MAX_PAGES = 10
MAX_PIXELS = 16_000_000
MAX_XML = 4 * 1024 * 1024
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


def check_length(text):
    if len(text) > MAX_TEXT:
        raise ImportFailure(422, "提取文字超过 12000 字，请拆分文件后重试。")
    return text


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
    return check_length(clean_text(result.stdout.decode("utf-8", errors="replace")))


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
    return check_length(clean_text(result.stdout.decode("utf-8", errors="replace")))


def from_docx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        if (len(names) > 2000 or names.count("word/document.xml") != 1
                or "[Content_Types].xml" not in names or any("vbaproject" in n.lower() for n in names)):
            raise ImportFailure(422, "仅支持有效的无宏 DOCX 文档。")
        entry = archive.getinfo("word/document.xml")
        if entry.file_size > MAX_XML:
            raise ImportFailure(422, "Word 正文过大，请拆分文档。")
        with archive.open(entry) as stream:
            payload = stream.read(MAX_XML + 1)
        if len(payload) > MAX_XML:
            raise ImportFailure(422, "Word 正文过大，请拆分文档。")
    root = ElementTree.fromstring(payload)
    if root.tag != WORD_NS + "document":
        raise ImportFailure(422, "DOCX 正文格式无效。")
    paragraphs = []
    total = 0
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
            total += len(text) + bool(paragraphs)
            if total > MAX_TEXT:
                raise ImportFailure(422, "提取文字超过 12000 字，请拆分文件后重试。")
            paragraphs.append(text)
    return "\n".join(paragraphs)


def from_pdf(data, executable, languages, engine="tesseract", language=""):
    if not data.startswith(b"%PDF-"):
        raise ImportFailure(422, "文件内容不是有效 PDF。")
    pages, methods, empty_pages = [], [], []
    total = 0
    with pdfium.PdfDocument(data) as doc:
        count = len(doc)
        if not 1 <= count <= MAX_PAGES:
            raise ImportFailure(422, "PDF 每次仅支持 1–10 页，请拆分后重试。")
        for index in range(count):
            with closing(doc[index]) as page:
                with closing(page.get_textpage()) as textpage:
                    if textpage.count_chars() > MAX_TEXT * 2:
                        raise ImportFailure(422, "PDF 正文过长，请拆分文件。")
                    text = clean_text(textpage.get_text_bounded())
                if text:
                    methods.append("pdf_text")
                else:
                    w, h = page.get_size()
                    if not (math.isfinite(w) and math.isfinite(h) and w > 0 and h > 0):
                        raise ImportFailure(422, "PDF 页面尺寸无效。")
                    # Up to roughly 216 dpi, while bounding allocation for unusual page sizes.
                    scale = min(3.0, (MAX_DIMENSION - 1) / max(w, h),
                                math.sqrt((MAX_PIXELS - MAX_DIMENSION * 2) / (w * h)))
                    if scale <= 0:
                        raise ImportFailure(422, "PDF 页面尺寸无效。")
                    with closing(page.render(scale=scale, may_draw_forms=False)) as bitmap:
                        with bitmap.to_pil() as image:
                            text = ocr(image, executable, languages, engine, language)
                    methods.append("ocr")
                if not text:
                    empty_pages.append(index + 1)
                else:
                    total += len(text) + (2 if pages else 0)
                    if total > MAX_TEXT:
                        raise ImportFailure(422, "提取文字超过 12000 字，请拆分文件后重试。")
                    pages.append(text)
    warnings = ["PDF 有文字层的页面直接提取文字；仅无文字层的页面使用 OCR。图中额外文字可能未被识别。"]
    if empty_pages:
        warnings.append("以下页面未识别到文字：" + "、".join(map(str, empty_pages)) + "。")
    return "\n\n".join(pages), sorted(set(methods)), count, warnings


def extract(data, media_type, executable, languages, engine="tesseract", language=""):
    if not data or len(data) > MAX_BYTES:
        raise ImportFailure(422, "文件为空或超过 10 MB。")
    pages = 1
    warnings = []
    if media_type == "text/plain":
        text = data.decode("utf-8-sig")
        if "\x00" in text:
            raise ImportFailure(422, "TXT 文件必须为 UTF-8 纯文本。")
        methods = ["text"]
    elif media_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        text = from_docx(data)
        methods = ["docx_text"]
        warnings.append("Word 仅提取正文与表格中的文字，不识别嵌入图片、页眉页脚。")
    elif media_type == "application/pdf":
        text, methods, pages, warnings = from_pdf(data, executable, languages, engine, language)
    elif media_type in IMAGE_FORMATS:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != IMAGE_FORMATS[media_type] or getattr(image, "n_frames", 1) != 1:
                raise ImportFailure(422, "图片格式不匹配或包含多帧，仅支持单张静态图片。")
            check_image_size(image)
            text = ocr(image, executable, languages, engine, language)
        methods = ["ocr"]
    else:
        raise ImportFailure(415, "不支持此文件类型。")
    text = check_length(clean_text(text))
    if not text:
        raise ImportFailure(422, "没有提取到可用文字，请更换清晰的文件或手动输入。")
    if "ocr" in methods:
        warnings.append("OCR 可能出现错字、漏字或排版错误，请与原文件逐字核对。")
        if engine == "windows":
            warnings.append("Windows OCR 按所选语言识别；中英文混合资料可能漏字，可切换语言重新识别。")
    return {"text": text, "methods": methods, "pages": pages, "warnings": warnings,
            "ocr_engine": engine if "ocr" in methods else None,
            "ocr_language": language if "ocr" in methods and engine == "windows" else None}


def main():
    try:
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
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
