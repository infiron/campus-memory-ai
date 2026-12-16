"""Live eligibility for the evidence behind a synthetic automatic publication."""

from sqlalchemy import distinct, func, or_, select

from ..models import AIPublication, AIPublicationEvidence, Course, Experience, SourcePermissionEvidence, SourceRecord

MINIMUM_INDEPENDENT_ORIGINS = 2


def open_automatic_publication(experience_id):
    return select(AIPublication).where(
        AIPublication.experience_id == experience_id, AIPublication.closed_at.is_(None),
    )


def _current_origins():
    dependency = AIPublicationEvidence.__table__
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
        dependency.c.publication_id == AIPublication.id,
        source.c.updated_at == dependency.c.source_updated_at,
        source.c.course_id == AIPublication.course_id,
        source.c.status == "active", source.c.demo_data.is_(True),
        source.c.permission.in_(("full_text_allowed", "abstract_allowed")),
        source.c.duplicate_of_id.is_(None), source.c.unresolved_conflict.is_(False),
        source.c.major_course_change.is_(False),
        or_(source.c.experience_id.is_(None), witness_is_published),
        or_(source.c.url == "", proof_exists & (source.c.link_status == "verified")),
    ).correlate(AIPublication).scalar_subquery()


def invalid_automatic_publication():
    course_is_current = select(1).where(
        Course.id == AIPublication.course_id, Course.active.is_(True),
        Course.version == AIPublication.course_version,
    ).correlate(AIPublication).exists()
    return or_(AIPublication.suspended_at.is_not(None), ~course_is_current,
               _current_origins() < MINIMUM_INDEPENDENT_ORIGINS)


def automatic_publication_blocked(experience_id):
    return open_automatic_publication(experience_id).where(invalid_automatic_publication()).exists()
