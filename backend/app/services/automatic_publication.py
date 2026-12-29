"""Live eligibility for the evidence behind a synthetic automatic publication."""

from sqlalchemy import and_, distinct, func, or_, select

from ..models import (
    AIPublication, AIPublicationClaim, AIPublicationClaimEvidence, AIPublicationEvidence,
    AIPublicationManifest, Course, Experience, FeedbackGovernanceExecution, SourcePermissionEvidence, SourceRecord,
)

MINIMUM_INDEPENDENT_ORIGINS = 2


def open_automatic_publication(experience_id):
    return select(AIPublication).where(
        AIPublication.experience_id == experience_id, AIPublication.closed_at.is_(None),
    )


def _current_origins(dependency, relationship, *correlated):
    source = SourceRecord.__table__.alias("publication_witness")
    proof = SourcePermissionEvidence.__table__.alias("publication_proof")
    experience = Experience.__table__.alias("publication_witness_experience")
    proof_exists = select(1).select_from(proof).where(
        proof.c.id == dependency.c.proof_id, proof.c.source_code == source.c.source_code,
        proof.c.locator == source.c.url, proof.c.permission == source.c.permission,
        proof.c.verified_at == source.c.permission_verified_at,
        proof.c.verified_by == source.c.permission_verified_by, proof.c.legacy.is_(False),
    ).correlate(dependency, source).exists()
    witness_is_published = select(1).select_from(experience).where(
        experience.c.id == source.c.experience_id, experience.c.status == "published",
        experience.c.course_id == AIPublication.course_id,
    ).correlate(source, AIPublication).exists()
    return select(func.count(distinct(dependency.c.origin_id))).select_from(
        dependency.join(source, dependency.c.source_id == source.c.id),
    ).where(
        relationship,
        source.c.updated_at == dependency.c.source_updated_at,
        source.c.course_id == AIPublication.course_id,
        source.c.status == "active", source.c.demo_data.is_(True),
        source.c.permission.in_(("full_text_allowed", "abstract_allowed")),
        source.c.duplicate_of_id.is_(None), source.c.unresolved_conflict.is_(False),
        source.c.major_course_change.is_(False),
        or_(source.c.experience_id.is_(None), witness_is_published),
        or_(source.c.url == "", proof_exists & (source.c.link_status == "verified")),
    ).correlate(AIPublication, *correlated).scalar_subquery()


def invalid_automatic_publication():
    course_is_current = select(1).where(
        Course.id == AIPublication.course_id, Course.active.is_(True),
        Course.version == AIPublication.course_version,
    ).correlate(AIPublication).exists()
    legacy = AIPublicationEvidence.__table__
    evidence = AIPublicationClaimEvidence.__table__
    manifest_exists = select(1).where(AIPublicationManifest.publication_id == AIPublication.id).correlate(
        AIPublication,
    ).exists()
    claim_count = select(func.count(AIPublicationClaim.id)).where(
        AIPublicationClaim.publication_id == AIPublication.id,
    ).correlate(AIPublication).scalar_subquery()
    manifest_mismatch = select(1).where(
        AIPublicationManifest.publication_id == AIPublication.id,
        AIPublicationManifest.factual_claim_count != claim_count,
    ).correlate(AIPublication).exists()
    missing_support = select(1).where(
        AIPublicationClaim.publication_id == AIPublication.id,
        _current_origins(evidence, evidence.c.claim_row_id == AIPublicationClaim.id, AIPublicationClaim)
        < MINIMUM_INDEPENDENT_ORIGINS,
    ).correlate(AIPublication).exists()
    legacy_shortfall = and_(~manifest_exists,
                            _current_origins(legacy, legacy.c.publication_id == AIPublication.id)
                            < MINIMUM_INDEPENDENT_ORIGINS)
    return or_(AIPublication.suspended_at.is_not(None), ~course_is_current, legacy_shortfall,
               manifest_mismatch, missing_support)


def automatic_publication_blocked(experience_id):
    return open_automatic_publication(experience_id).where(invalid_automatic_publication()).exists()


def requires_governance_restore(db, experience_id: int) -> bool:
    return db.scalar(select(AIPublication.id).join(
        FeedbackGovernanceExecution, FeedbackGovernanceExecution.publication_id == AIPublication.id,
    ).where(AIPublication.experience_id == experience_id, AIPublication.closed_at.is_(None),
            AIPublication.suspended_at.is_not(None), FeedbackGovernanceExecution.action == "suspend",
    ).limit(1)) is not None
