"""Study-tool endpoints: summaries, notes, explanations and quizzes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.database import User
from app.schemas import (
    QuizOut,
    QuizRequest,
    QuizResult,
    QuizSubmission,
    StudyRequest,
    SummaryOut,
)
from app.services import study as study_service
from app.services.auth import get_current_user

router = APIRouter(prefix="/api/study", tags=["study"])


@router.post("/summary", response_model=SummaryOut)
def summary(request: StudyRequest, user: User = Depends(get_current_user)) -> SummaryOut:
    """Create a short or detailed summary."""
    result = study_service.generate_summary(request.document_ids, request.mode or "short")
    return SummaryOut(**result)


@router.post("/notes", response_model=SummaryOut)
def notes(request: StudyRequest, user: User = Depends(get_current_user)) -> SummaryOut:
    """Create revision notes."""
    result = study_service.generate_notes(request.document_ids)
    return SummaryOut(**result)


@router.post("/explain", response_model=SummaryOut)
def explain(request: StudyRequest, user: User = Depends(get_current_user)) -> SummaryOut:
    """Explain a topic in simple terms."""
    result = study_service.explain_topic(request.question or "", request.document_ids)
    return SummaryOut(**result)


@router.post("/quiz", response_model=QuizOut)
def create_quiz(request: QuizRequest, user: User = Depends(get_current_user)) -> QuizOut:
    """Generate a mixed quiz (multiple-choice, true/false, short answer)."""
    result = study_service.generate_quiz(
        document_ids=request.document_ids,
        num_mcq=request.num_mcq,
        num_true_false=request.num_true_false,
        num_short_answer=request.num_short_answer,
    )
    return QuizOut(**result)


@router.post("/quiz/score", response_model=QuizResult)
def score(request: QuizSubmission, user: User = Depends(get_current_user)) -> QuizResult:
    """Score a submitted quiz and return explanations."""
    result = study_service.score_quiz(request.quiz_id, request.answers)
    return QuizResult(**result)
