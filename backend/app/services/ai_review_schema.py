"""The mock provider returns references to verbatim text, never free-form conclusions."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


ClaimCategory = Literal["assessment_method", "grade_weight", "assignment_requirement", "lab_requirement",
                        "teaching_content", "learning_difficulty", "study_advice", "other"]
ClaimKind = Literal["fact", "subjective", "advice", "uncertain"]


class ProposedClaim(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=2, max_length=300)
    category: ClaimCategory
    kind: ClaimKind


class ClaimOutput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    claims: list[ProposedClaim] = Field(max_length=12)


class ReviewFinding(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    category: Literal["text_overlap"]
    source_id: int = Field(gt=0)
    submission_quote: str = Field(min_length=8, max_length=240)
    evidence_quote: str = Field(min_length=8, max_length=240)


class ReviewOutput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    findings: list[ReviewFinding] = Field(max_length=6)
