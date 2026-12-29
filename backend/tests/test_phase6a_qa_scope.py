import pytest
from fastapi import HTTPException

from app.database import SessionLocal
from app.models import Course
from app.services.qa_scope import resolve_scope


def test_course_scope_disambiguates_names_schools_and_terms(client):
    with SessionLocal() as db:
        alpha, beta, extended, disabled = (
            Course(name=name, school=school, code=code, active=active)
            for name, school, code, active in (
                ("Scoped Algebra", "Synthetic North", "QA-N", True),
                ("Scoped Algebra", "Synthetic South", "QA-S", True),
                ("Scoped Algebra Lab", "Synthetic North", "QA-L", True),
                ("Synthetic Retired Topic", "Synthetic North", "QA-R", False),
            )
        )
        db.add_all([alpha, beta, extended, disabled])
        db.flush()
        assert resolve_scope(db, "scoped algebra lab 2026年春季怎么复习？", None, None) == (extended.id, "2026春")
        assert resolve_scope(db, "Synthetic South scoped algebra 怎么复习？", None, " 2026年春季 ") == (beta.id, "2026春")
        assert resolve_scope(db, "怎么复习？", alpha.id, None) == (alpha.id, None)
        for question, course_id, term, status in (
            ("scoped algebra 怎么复习？", None, None, 422),
            ("Synthetic South scoped algebra 怎么复习？", alpha.id, None, 422),
            ("scoped algebra 2026春怎么复习？", alpha.id, "2025秋", 422),
            ("Synthetic Retired Topic 怎么复习？", None, None, 404),
            ("怎么复习？", disabled.id, None, 404),
        ):
            with pytest.raises(HTTPException) as error:
                resolve_scope(db, question, course_id, term)
            assert error.value.status_code == status
        db.rollback()
