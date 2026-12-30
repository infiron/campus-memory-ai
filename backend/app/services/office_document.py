"""Read macro-free OOXML in document order; never execute, resolve external URLs or extract paths."""
import io
import posixpath
import zipfile
from defusedxml import ElementTree

MAX_ARCHIVE_EXPANDED = 512 * 1024 * 1024
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def local(tag):
    return tag.rsplit("}", 1)[-1]


def archive_for(data):
    archive = zipfile.ZipFile(io.BytesIO(data))
    infos = archive.infolist()
    names = {i.filename for i in infos}
    if (len(names) != len(infos) or len(infos) > 50000 or "[Content_Types].xml" not in names
            or sum(i.file_size for i in infos) > MAX_ARCHIVE_EXPANDED
            or any(i.flag_bits & 1 or "vbaproject" in i.filename.lower() for i in infos)):
        archive.close()
        raise ValueError("Unsupported OOXML archive")
    return archive


def xml(archive, path):
    # Archive-wide expansion bound protects XML and media; no external entities.
    with archive.open(path) as stream:
        return ElementTree.parse(stream).getroot()


def relations(archive, path):
    name = posixpath.join(posixpath.dirname(path), "_rels", posixpath.basename(path) + ".rels")
    if name not in archive.namelist():
        return {}
    out = {}
    for item in xml(archive, name):
        target = item.get("Target", "")
        if item.get("TargetMode") == "External" or not target or ":" in target or "\\" in target:
            continue
        target = (target.lstrip("/") if target.startswith("/") else
                  posixpath.normpath(posixpath.join(posixpath.dirname(path), target)))
        if target in archive.namelist():
            out[item.get("Id")] = (target, item.get("Type", ""))
    return out


def extract_slides(data):
    with archive_for(data) as archive:
        root = xml(archive, "ppt/presentation.xml")
        if root.tag != P + "presentation":
            raise ValueError("Invalid presentation")
        rels = relations(archive, "ppt/presentation.xml")
        slides = []
        for i, node in enumerate(root.iter(P + "sldId"), 1):
            path, kind = rels[node.get(REL + "id")]
            if not kind.endswith("/slide"):
                raise ValueError("Invalid slide relationship")
            slide = xml(archive, path)
            paragraphs = [
                "".join(n.text or "" for n in para.iter(A + "t"))
                for para in slide.iter(A + "p")
            ]
            # Include chart labels and titles stored in the chart XML, plus speaker notes.
            slide_rels = relations(archive, path)
            notes = []
            for related, kind in slide_rels.values():
                if kind.endswith("/notesSlide"):
                    notes.extend("".join(n.text or "" for n in para.iter(A + "t"))
                                 for para in xml(archive, related).iter(A + "p"))
                elif kind.endswith("/chart"):
                    chart = xml(archive, related)
                    paragraphs.extend(n.text or "" for n in chart.iter() if local(n.tag) in {"t", "v"})
            if any(notes):
                paragraphs += ["讲者备注：", *notes]
            visuals = sum(1 for n in slide.iter() if local(n.tag) in {"pic", "graphicFrame", "cxnSp"})
            slides.append((f"第 {i} 张幻灯片", "\n".join(p for p in paragraphs if p.strip()), visuals))
        if not slides:
            raise ValueError("Empty presentation")
        return slides


def extract_sheets(data):
    with archive_for(data) as archive:
        root = xml(archive, "xl/workbook.xml")
        if root.tag != S + "workbook":
            raise ValueError("Invalid workbook")
        rels = relations(archive, "xl/workbook.xml")
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            strings = ["".join(n.text or "" for n in si.iter(S + "t"))
                       for si in xml(archive, "xl/sharedStrings.xml").iter(S + "si")]
        sheets = []
        for sheet in root.iter(S + "sheet"):
            path, kind = rels[sheet.get(REL + "id")]
            if not kind.endswith("/worksheet"):
                continue
            rows = []
            page = xml(archive, path)
            for row in page.iter(S + "row"):
                cells = []
                for cell in row.iter(S + "c"):
                    value = cell.findtext(S + "v", "")
                    if cell.get("t") == "s":
                        value = strings[int(value)]
                    elif cell.get("t") == "inlineStr":
                        value = "".join(n.text or "" for n in cell.iter(S + "t"))
                    formula = cell.findtext(S + "f")
                    if formula is not None:
                        value = "=" + formula + (" → " + value if value else "")
                    if value:
                        cells.append(f"{cell.get('r', '')}: {value}")
                if cells:
                    rows.append(" | ".join(cells))
            sheets.append(("工作表 " + (sheet.get("name") or ""), "\n".join(rows), 0))
        if not sheets:
            raise ValueError("Empty workbook")
        return sheets
