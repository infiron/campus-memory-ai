from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import SourcePermissionEvidence, SourceRecord, User, utcnow
from .input_policy import privacy_warnings, validate_source_url
from .retrieval import source_dict
from .source_policy import ALLOWED_RAG_PERMISSIONS


class SourceAuthorization(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    permission_basis: str = Field(default="", max_length=1000)
    permission_basis_url: str = Field(default="", max_length=2000)
    permission_grantor: str = Field(default="", max_length=200)
    permission_usage: str = Field(default="", max_length=1000)
    permission_reference: str = Field(default="", max_length=2000)

    def has_permission_evidence(self) -> bool:
        return any((self.permission_basis, self.permission_basis_url, self.permission_grantor,
                    self.permission_usage, self.permission_reference))


def validate_permission_basis(body: SourceAuthorization) -> None:
    if any(len(value) < 2 for value in (body.permission_grantor, body.permission_usage,
                                       body.permission_reference or body.permission_basis_url)):
        raise HTTPException(422, "请填写授权方、获准用途及可追溯的许可依据编号或链接。")
    if any(privacy_warnings(value) for value in (
        body.permission_basis, body.permission_basis_url, body.permission_grantor,
        body.permission_usage, body.permission_reference,
    )):
        raise HTTPException(422, "许可依据或链接可能含有私人联系方式，请先脱敏。")
    if body.permission_basis_url:
        validate_source_url(body.permission_basis_url)
    if body.permission_reference.startswith(("http:", "https:")):
        validate_source_url(body.permission_reference)


def record_permission_basis(
    db: Session, source: SourceRecord, body: SourceAuthorization, reviewer: User, permission: str,
) -> SourcePermissionEvidence:
    validate_permission_basis(body)
    validate_source_url(source.url)
    verified_at = utcnow()
    proof = SourcePermissionEvidence(
        source_code=source.source_code, grantor=body.permission_grantor, usage=body.permission_usage,
        reference=body.permission_reference or body.permission_basis_url, locator=source.url,
        basis=body.permission_basis or None, basis_url=body.permission_basis_url or None,
        permission=permission, verified_by=reviewer.id, verified_at=verified_at,
    )
    db.add(proof)
    source.permission_basis = body.permission_basis or None
    source.permission_basis_url = body.permission_basis_url or None
    source.permission_verified_by = reviewer.id
    source.permission_verified_at = verified_at
    db.flush()
    return proof


def clear_permission_basis(source: SourceRecord) -> None:
    source.permission_basis = None
    source.permission_basis_url = None
    source.permission_verified_by = None
    source.permission_verified_at = None


def current_permission_evidence(db: Session, source: SourceRecord) -> SourcePermissionEvidence | None:
    if source.permission_verified_at is None:
        return None
    return db.scalar(select(SourcePermissionEvidence).where(
        SourcePermissionEvidence.source_code == source.source_code,
        SourcePermissionEvidence.verified_at == source.permission_verified_at,
        SourcePermissionEvidence.verified_by == source.permission_verified_by,
        SourcePermissionEvidence.locator == source.url,
        SourcePermissionEvidence.permission == source.permission,
        SourcePermissionEvidence.legacy.is_(False),
    ))


def archive_legacy_permission(db: Session, source: SourceRecord) -> SourcePermissionEvidence | None:
    if not (source.permission_basis or source.permission_basis_url or source.permission_verified_by):
        return None
    proof = SourcePermissionEvidence(
        source_code=source.source_code, locator=source.url, permission=source.permission,
        basis=source.permission_basis, basis_url=source.permission_basis_url,
        verified_by=source.permission_verified_by, verified_at=source.permission_verified_at, legacy=True,
    )
    db.add(proof)
    db.flush()
    return proof


def permission_audit_ref(source: SourceRecord, proof: SourcePermissionEvidence | None) -> dict | None:
    if not proof and not (source.permission_basis or source.permission_basis_url or source.permission_verified_by):
        return None
    return {
        "evidence_id": proof.id if proof else None,
        "verified_by": source.permission_verified_by,
        "verified_at": source.permission_verified_at.isoformat() + "Z" if source.permission_verified_at else None,
    }


def source_for_registry(
    db: Session, source: SourceRecord, *, include_permission: bool = False,
    include_review: bool = False, summary: bool = False,
) -> dict:
    data = source_dict(db, source, include_content=not summary)
    data["updated_at"] = source.updated_at.isoformat()
    if summary and "content_unavailable_reason" not in data:
        data["content_excerpt"] = source.content_excerpt[:300]
    if include_review and "content_unavailable_reason" not in data:
        data.update(claim_review=source.claim_review, quality_review=source.quality_review,
                    unresolved_conflict=source.unresolved_conflict)
    if include_permission and source.experience_id is None:
        proof = current_permission_evidence(db, source)
        data["permission_review_required"] = source.permission in ALLOWED_RAG_PERMISSIONS and proof is None
        record = permission_audit_ref(source, proof)
        if record:
            record.update(basis=source.permission_basis, url=source.permission_basis_url)
            if proof:
                record.update(grantor=proof.grantor, usage=proof.usage, locator=proof.locator, reference=proof.reference)
            if source.permission_verifier:
                record["verifier_name"] = source.permission_verifier.display_name
        data["permission_record"] = record
    return data
