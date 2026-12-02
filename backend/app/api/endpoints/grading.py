from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from backend.app.services.grading_service import (
    GradingConfigurationError,
    GradingConflictError,
    GradingNotFoundError,
    GradingProcessingError,
    GradingService,
)
from backend.app.services.htr_service import HTRService
from backend.app.services.htr_runtime import HTRRuntimeUnavailable, get_htr_engine

router = APIRouter(prefix="/grading", tags=["AI Grading"])


def _get_optional_htr_service(request: Request, manager, *, answer_sheet_id: int | None = None,
                              exam_id: int | None = None) -> HTRService | None:
    """Load OCR only for grading jobs that contain uploaded page images."""
    with manager.connection() as conn:
        if answer_sheet_id is not None:
            has_pages = conn.execute(
                "SELECT 1 FROM AnswerPages WHERE AnswerSheetId=? LIMIT 1", (answer_sheet_id,)
            ).fetchone() is not None
        elif exam_id is not None:
            has_pages = conn.execute(
                """SELECT 1 FROM AnswerPages P
                   JOIN AnswerSheets S ON S.AnswerSheetId=P.AnswerSheetId
                   JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
                   WHERE ES.ExamId=? LIMIT 1""",
                (exam_id,),
            ).fetchone() is not None
        else:
            has_pages = False
    if not has_pages:
        return None
    try:
        return HTRService(manager, engine=get_htr_engine(request.app))
    except HTRRuntimeUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail="تعذر تشغيل محرك قراءة الكتابة العربية. راجع سجلات Backend وتأكد من تثبيت onnxruntime ووجود ملفات النموذج.",
        ) from exc


def _check_teacher_owns_exam(manager, exam_id: int, request: Request) -> None:
    actor = getattr(request.state, "current_user", None)
    if not actor or actor.get("RoleName") != "Teacher":
        return
    with manager.connection() as conn:
        row = conn.execute("SELECT CreatedByUserId FROM Exams WHERE ExamId=?", (exam_id,)).fetchone()
    if row is not None and row["CreatedByUserId"] is not None and int(row["CreatedByUserId"]) != int(actor["UserId"]):
        raise HTTPException(status_code=403, detail="لا يمكنك تصحيح اختبار تابع لمعلم آخر.")


def _check_teacher_owns_sheet(manager, answer_sheet_id: int, request: Request) -> None:
    actor = getattr(request.state, "current_user", None)
    if not actor or actor.get("RoleName") != "Teacher":
        return
    with manager.connection() as conn:
        row = conn.execute(
            """SELECT E.CreatedByUserId
               FROM AnswerSheets S
               JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
               JOIN Exams E ON E.ExamId=ES.ExamId
               WHERE S.AnswerSheetId=?""",
            (answer_sheet_id,),
        ).fetchone()
    if row is not None and row["CreatedByUserId"] is not None and int(row["CreatedByUserId"]) != int(actor["UserId"]):
        raise HTTPException(status_code=403, detail="لا يمكنك تصحيح ورقة إجابة تابعة لمعلم آخر.")


def _check_teacher_owns_answer(manager, answer_id: int, request: Request) -> None:
    actor = getattr(request.state, "current_user", None)
    if not actor or actor.get("RoleName") != "Teacher":
        return
    with manager.connection() as conn:
        row = conn.execute(
            """SELECT E.CreatedByUserId
               FROM QuestionAnswers QA
               JOIN AnswerSheets S ON S.AnswerSheetId=QA.AnswerSheetId
               JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
               JOIN Exams E ON E.ExamId=ES.ExamId
               WHERE QA.AnswerId=?""",
            (answer_id,),
        ).fetchone()
    if row is not None and row["CreatedByUserId"] is not None and int(row["CreatedByUserId"]) != int(actor["UserId"]):
        raise HTTPException(status_code=403, detail="لا يمكنك تصحيح إجابة تابعة لمعلم آخر.")


@router.post("/answers/{answer_id}/evaluate")
def evaluate_answer(answer_id: int, request: Request):
    """Create a deterministic or heuristic score suggestion; never final-approve it."""
    manager = getattr(request.app.state, "db_manager", None)
    if manager is None:
        raise HTTPException(status_code=503, detail="Database manager is not initialized")
    _check_teacher_owns_answer(manager, answer_id, request)
    try:
        return GradingService(manager).evaluate(answer_id)
    except GradingNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except GradingConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except GradingConfigurationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Answer evaluation failed") from exc


@router.post("/answer-sheets/{answer_sheet_id}/grade")
def grade_answer_sheet(
    answer_sheet_id: int,
    request: Request,
    force_ocr: bool = Query(default=False),
):
    """Run OCR (if pages exist) and auto-grade every unapproved question on an answer sheet."""
    from backend.app.api.endpoints.uploads import auto_extract_exam_questions_if_needed

    manager = getattr(request.app.state, "db_manager", None)
    if manager is None:
        raise HTTPException(status_code=503, detail="Database manager is not initialized")
    _check_teacher_owns_sheet(manager, answer_sheet_id, request)
    actor = getattr(request.state, "current_user", None)
    if actor:
        with manager.connection() as conn:
            row = conn.execute(
                "SELECT ES.ExamId FROM AnswerSheets S JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId WHERE S.AnswerSheetId=?",
                (answer_sheet_id,),
            ).fetchone()
        if row is not None:
            auto_extract_exam_questions_if_needed(
                manager, int(row["ExamId"]), int(actor["UserId"]),
                htr_engine=getattr(request.app.state, "htr_engine", None), app=request.app,
            )
    htr_service = _get_optional_htr_service(request, manager, answer_sheet_id=answer_sheet_id)
    try:
        return GradingService(manager).grade_answer_sheet(
            answer_sheet_id, htr_service=htr_service, force_ocr=force_ocr
        )
    except GradingNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except GradingConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except GradingConfigurationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GradingProcessingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Sheet grading failed") from exc


@router.post("/exams/{exam_id}/grade-all")
def grade_exam(
    exam_id: int,
    request: Request,
    force_ocr: bool = Query(default=False),
):
    """Run OCR and auto-grading across all uploaded answer sheets for an exam."""
    from backend.app.api.endpoints.uploads import auto_extract_exam_questions_if_needed

    manager = getattr(request.app.state, "db_manager", None)
    if manager is None:
        raise HTTPException(status_code=503, detail="Database manager is not initialized")
    _check_teacher_owns_exam(manager, exam_id, request)
    actor = getattr(request.state, "current_user", None)
    if actor:
        auto_extract_exam_questions_if_needed(
            manager, exam_id, int(actor["UserId"]),
            htr_engine=getattr(request.app.state, "htr_engine", None), app=request.app,
        )
    htr_service = _get_optional_htr_service(request, manager, exam_id=exam_id)
    try:
        return GradingService(manager).grade_exam(
            exam_id, htr_service=htr_service, force_ocr=force_ocr
        )
    except GradingNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except GradingConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except GradingConfigurationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GradingProcessingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Exam batch grading failed") from exc

