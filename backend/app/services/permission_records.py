from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import SourceRecord, User, utcnow
from .input_policy import privacy_warnings, validate_source_url
from .retrieval import source_dict


def validate_permission_basis(note: str, url: str, *, required: bool) -> None:
    if len(note) < 2 and (required or note or url):
        raise HTTPException(status_code=422, detail="请填写至少 2 个字符的许可依据，说明获准用途。")
    if privacy_warnings(note) or privacy_warnings(url):
        raise HTTPException(status_code=422, detail="许可依据或链接可能含有私人联系方式，请先脱敏。")
    if url:
        validate_source_url(url)


def record_permission_basis(source: SourceRecord, note: str, url: str, reviewer: User) -> None:
    source.permission_basis = note
    source.permission_basis_url = url or None
    source.permission_verified_by = reviewer.id
    source.permission_verified_at = utcnow()


def clear_permission_basis(source: SourceRecord) -> None:
    source.permission_basis = None
    source.permission_basis_url = None
    source.permission_verified_by = None
    source.permission_verified_at = None


def permission_snapshot(source: SourceRecord) -> dict | None:
    if not source.permission_basis:
        return None
    return {
        "basis": source.permission_basis,
        "url": source.permission_basis_url,
        "verified_by": source.permission_verified_by,
        "verified_at": source.permission_verified_at.isoformat() + "Z" if source.permission_verified_at else None,
    }


def source_for_registry(db: Session, source: SourceRecord) -> dict:
    data = source_dict(db, source)
    data["updated_at"] = source.updated_at.isoformat()
    data["claim_review"] = source.claim_review
    data["quality_review"] = source.quality_review
    data["unresolved_conflict"] = source.unresolved_conflict
    if source.experience_id is None:
        data["permission_record"] = permission_snapshot(source)
        if data["permission_record"] and source.permission_verifier:
            data["permission_record"]["verifier_name"] = source.permission_verifier.display_name
    return data
