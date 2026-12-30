"""Public attachment text is a reviewed extension of its parent source, never another origin."""
from collections import defaultdict
from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import select

from ..models import ExperienceAttachment, ExperienceAttachmentPublication, SourceRecord, utcnow
from .input_policy import privacy_warnings
from .source_policy import public_source_filters


def text_digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def valid_snapshot(file, publication):
    return bool(publication and publication.file_sha256 == file.sha256
                and publication.text.strip() and publication.text_sha256 == text_digest(publication.text)
                and not privacy_warnings(file.filename + "\n" + publication.text))


def submitted_publications(db, exp_id):
    return db.execute(select(ExperienceAttachment, ExperienceAttachmentPublication)
        .join(ExperienceAttachmentPublication, ExperienceAttachmentPublication.attachment_id == ExperienceAttachment.id)
        .where(ExperienceAttachment.experience_id == exp_id)).all()


def approve_publications(db, exp, selected_ids, reviewer_id):
    """Called only inside the existing locked, human approval transaction."""
    selected = set(selected_ids)
    if len(selected) != len(selected_ids):
        raise HTTPException(422, "附件发布选择重复。")
    if selected and not exp.publication_authorized_at:
        raise HTTPException(409, "贡献者须确认当前经验及附件发布授权。")
    rows = submitted_publications(db, exp.id)
    allowed = {file.id for file, publication in rows
               if file.submitted_at is not None and valid_snapshot(file, publication)}
    if selected - allowed:
        raise HTTPException(409, "所选附件未获贡献者授权、已撤回或文本核验失败，请刷新后重新审核。")
    now = utcnow()
    for file, publication in rows:
        publication.approved_at = now if file.id in selected else None
        publication.approved_by = reviewer_id if file.id in selected else None
    return bool(rows)


def published_documents(db, source_ids):
    """One visibility gate shared by public search, detail, question answering and citation revalidation."""
    ids = set(source_ids)
    if not ids:
        return {}
    # Bound IN clauses for SQLite/MySQL and fetch only requested sources.
    documents = defaultdict(list)
    ids = sorted(ids)
    for start in range(0, len(ids), 400):
        rows = db.execute(
            select(SourceRecord.id, ExperienceAttachment, ExperienceAttachmentPublication)
            .join(ExperienceAttachment, ExperienceAttachment.experience_id == SourceRecord.experience_id)
            .join(ExperienceAttachmentPublication, ExperienceAttachmentPublication.attachment_id == ExperienceAttachment.id)
            .where(SourceRecord.id.in_(ids[start:start + 400]), SourceRecord.permission == "full_text_allowed",
                   *public_source_filters(include_link_only=False), ExperienceAttachment.submitted_at.is_not(None),
                   ExperienceAttachmentPublication.approved_at.is_not(None),
                   ExperienceAttachmentPublication.approved_by.is_not(None))
            .order_by(SourceRecord.id, ExperienceAttachment.id)
        )
        for source_id, file, publication in rows:
            if not valid_snapshot(file, publication):
                continue
            documents[source_id].append({"attachment_id": file.id, "filename": file.filename,
                                         "text": publication.text, "text_sha256": publication.text_sha256})
    return dict(documents)


def citation_pointer(document, start, end):
    return {"attachment_id": document["attachment_id"], "filename": document["filename"],
            "text_sha256": document["text_sha256"], "start": start, "end": end}


def citation_current(db, source_id, pointer, quote):
    if not isinstance(pointer, dict):
        return False
    start, end = pointer.get("start"), pointer.get("end")
    if type(start) is not int or type(end) is not int:
        return False
    for document in published_documents(db, [source_id]).get(source_id, []):
        if (document["attachment_id"] == pointer.get("attachment_id")
                and document["filename"] == pointer.get("filename")
                and document["text_sha256"] == pointer.get("text_sha256")
                and 0 <= start < end <= len(document["text"])):
            return document["text"][start:end] == quote
    return False
