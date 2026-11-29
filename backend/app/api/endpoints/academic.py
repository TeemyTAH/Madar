from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from backend.app.core.security import require_roles
from backend.app.schemas.academic import (
    AnswerResponseUpdate,
    AnswerSheetCreate,
    BatchApproval,
    BatchTeacherReview,
    BulkQuestionCreate,
    CourseCreate,
    CourseStudentBatch,
    CourseUpdate,
    EnrollmentBatch,
    ExamCreate,
    ExamUpdate,
    GradeAdjustment,
    QuestionCreate,
    QuestionUpdate,
    ScoreApproval,
    StudentCreate,
    StudentUpdate,
)
from backend.app.services.academic_service import (
    AcademicConflictError,
    AcademicForbiddenError,
    AcademicNotFoundError,
    AcademicService,
    AcademicValidationError,
)

router = APIRouter(prefix="/academic", tags=["Academic Management"])


def _service(request: Request) -> AcademicService:
    manager = getattr(request.app.state, "db_manager", None)
    if manager is None:
        raise HTTPException(status_code=503, detail="Database manager is not initialized")
    return AcademicService(manager)


def _translate_error(exc: Exception) -> HTTPException:
    if isinstance(exc, AcademicForbiddenError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, AcademicNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, AcademicConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, AcademicValidationError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, sqlite3.IntegrityError):
        return HTTPException(status_code=409, detail=f"Database constraint conflict: {exc}")
    return HTTPException(status_code=500, detail="Academic operation failed")


def _call(operation):
    try:
        return operation()
    except HTTPException:
        raise
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/courses")
def list_courses(
    request: Request,
    search: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer")),
):
    return _call(lambda: _service(request).list_courses(search=search, limit=limit, offset=offset, actor=actor))


@router.post("/courses", status_code=status.HTTP_201_CREATED)
def create_course(payload: CourseCreate, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).create_course(payload.model_dump(), int(actor["UserId"])))


@router.get("/courses/{course_id}")
def get_course(course_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer"))):
    return _call(lambda: _service(request).get_course(course_id, actor=actor))


@router.patch("/courses/{course_id}")
def update_course(course_id: int, payload: CourseUpdate, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).update_course(course_id, payload.model_dump(exclude_unset=True), int(actor["UserId"]), actor=actor))


@router.delete("/courses/{course_id}")
def delete_course(course_id: int, request: Request, actor: dict = Depends(require_roles("Admin"))):
    return _call(lambda: _service(request).delete_course(course_id, int(actor["UserId"])))


@router.get("/courses/{course_id}/students")
def list_course_students(course_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer"))):
    return _call(lambda: _service(request).list_course_students(course_id, actor=actor))


@router.post("/courses/{course_id}/students")
def add_course_students(course_id: int, payload: CourseStudentBatch, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).add_course_students(course_id, payload.student_ids, int(actor["UserId"]), actor=actor))


@router.delete("/courses/{course_id}/students/{student_id}")
def remove_course_student(course_id: int, student_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).remove_course_student(course_id, student_id, int(actor["UserId"]), actor=actor))


@router.get("/students")
def list_students(
    request: Request,
    search: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer")),
):
    return _call(lambda: _service(request).list_students(search=search, limit=limit, offset=offset, actor=actor))


@router.post("/students", status_code=status.HTTP_201_CREATED)
def create_student(payload: StudentCreate, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).create_student(payload.model_dump(), int(actor["UserId"])))


@router.get("/students/{student_id}")
def get_student(student_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer"))):
    return _call(lambda: _service(request).get_student(student_id, actor=actor))


@router.patch("/students/{student_id}")
def update_student(student_id: int, payload: StudentUpdate, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).update_student(student_id, payload.model_dump(exclude_unset=True), int(actor["UserId"]), actor=actor))


@router.delete("/students/{student_id}")
def delete_student(student_id: int, request: Request, actor: dict = Depends(require_roles("Admin"))):
    return _call(lambda: _service(request).delete_student(student_id, int(actor["UserId"])))


@router.get("/exams")
def list_exams(
    request: Request,
    search: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer")),
):
    return _call(lambda: _service(request).list_exams(search=search, limit=limit, offset=offset, actor=actor))


@router.post("/exams", status_code=status.HTTP_201_CREATED)
def create_exam(payload: ExamCreate, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).create_exam(payload.model_dump(), int(actor["UserId"]), actor=actor))


@router.get("/exams/{exam_id}")
def get_exam(exam_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer"))):
    return _call(lambda: _service(request).get_exam(exam_id, actor=actor))


@router.patch("/exams/{exam_id}")
def update_exam(exam_id: int, payload: ExamUpdate, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).update_exam(exam_id, payload.model_dump(exclude_unset=True), int(actor["UserId"]), actor=actor))


@router.delete("/exams/{exam_id}")
def delete_exam(exam_id: int, request: Request, actor: dict = Depends(require_roles("Admin"))):
    return _call(lambda: _service(request).delete_exam(exam_id, int(actor["UserId"])))


@router.post("/exams/{exam_id}/enrollments")
def enroll_students(exam_id: int, payload: EnrollmentBatch, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).enroll_students(exam_id, payload.student_ids, int(actor["UserId"]), actor=actor))


@router.get("/exams/{exam_id}/enrollments")
def list_enrollments(exam_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer"))):
    return _call(lambda: _service(request).list_enrollments(exam_id, actor=actor))


@router.delete("/exams/{exam_id}/enrollments/{student_id}")
def remove_enrollment(exam_id: int, student_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).remove_enrollment(exam_id, student_id, int(actor["UserId"]), actor=actor))


@router.post("/exams/{exam_id}/questions", status_code=status.HTTP_201_CREATED)
def create_question(exam_id: int, payload: QuestionCreate, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).create_question(exam_id, payload.model_dump(), int(actor["UserId"]), actor=actor))


@router.post("/exams/{exam_id}/questions/bulk", status_code=status.HTTP_201_CREATED)
def create_questions_bulk(exam_id: int, payload: BulkQuestionCreate, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).create_questions_bulk(
        exam_id, [item.model_dump() for item in payload.questions], int(actor["UserId"]), actor=actor
    ))


@router.get("/exams/{exam_id}/questions")
def list_questions(exam_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer"))):
    return _call(lambda: _service(request).list_questions(exam_id, actor=actor))


@router.get("/questions/{question_id}")
def get_question(question_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer"))):
    return _call(lambda: _service(request).get_question(question_id, actor=actor))


@router.patch("/questions/{question_id}")
def update_question(question_id: int, payload: QuestionUpdate, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).update_question(question_id, payload.model_dump(exclude_unset=True), int(actor["UserId"]), actor=actor))


@router.delete("/questions/{question_id}")
def delete_question(question_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).delete_question(question_id, int(actor["UserId"]), actor=actor))


@router.post("/exams/{exam_id}/answer-sheets", status_code=status.HTTP_201_CREATED)
def create_answer_sheet(exam_id: int, payload: AnswerSheetCreate, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).create_answer_sheet(exam_id, payload.exam_student_id, int(actor["UserId"]), actor=actor))


@router.get("/exams/{exam_id}/answer-sheets")
def list_answer_sheets(exam_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer"))):
    return _call(lambda: _service(request).list_answer_sheets(exam_id, actor=actor))


@router.get("/answer-sheets/{answer_sheet_id}")
def get_answer_sheet(answer_sheet_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer"))):
    return _call(lambda: _service(request).get_answer_sheet(answer_sheet_id, actor=actor))


@router.get("/answer-sheets/{answer_sheet_id}/answers")
def list_sheet_answers(answer_sheet_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer"))):
    return _call(lambda: _service(request).list_sheet_answers(answer_sheet_id, actor=actor))


@router.get("/answer-sheets/{answer_sheet_id}/pages")
def list_sheet_pages(
    answer_sheet_id: int,
    request: Request,
    actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer")),
):
    """List uploaded pages for a sheet without exposing filesystem paths."""
    manager = getattr(request.app.state, "db_manager", None)
    if manager is None:
        raise HTTPException(status_code=503, detail="Database manager is not initialized")
    # Enforce existence and Teacher ownership check via service
    _call(lambda: _service(request).get_answer_sheet(answer_sheet_id, actor=actor))
    with manager.connection() as conn:
        rows = conn.execute(
            """
            SELECT PageId, AnswerSheetId, PageNumber, ImageQualityStatus,
                   ImageWidth, ImageHeight, CreatedAt,
                   CASE WHEN OriginalImagePath IS NOT NULL THEN 1 ELSE 0 END AS HasOriginalImage,
                   CASE WHEN PreprocessedImagePath IS NOT NULL THEN 1 ELSE 0 END AS HasProcessedImage
            FROM AnswerPages
            WHERE AnswerSheetId=?
            ORDER BY PageNumber, PageId
            """,
            (answer_sheet_id,),
        ).fetchall()
    return {
        "answer_sheet_id": answer_sheet_id,
        "items": [dict(row) for row in rows],
        "total": len(rows),
    }


@router.patch("/answers/{answer_id}/response")
def update_answer_response(answer_id: int, payload: AnswerResponseUpdate, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher"))):
    return _call(lambda: _service(request).update_answer_response(answer_id, payload.model_dump(exclude_unset=True), int(actor["UserId"]), actor=actor))


@router.patch("/answers/{answer_id}/grade")
def adjust_grade(answer_id: int, payload: GradeAdjustment, request: Request, actor: dict = Depends(require_roles("Teacher"))):
    return _call(lambda: _service(request).adjust_grade(
        answer_id, score=payload.adjusted_score,
        justification=payload.teacher_justification, notes=payload.teacher_notes,
        teacher_user_id=int(actor["UserId"]), actor=actor,
    ))


@router.post("/answer-sheets/{answer_sheet_id}/teacher-review-all")
def teacher_review_sheet_all(answer_sheet_id: int, payload: BatchTeacherReview, request: Request, actor: dict = Depends(require_roles("Teacher"))):
    return _call(lambda: _service(request).teacher_review_sheet_all(
        answer_sheet_id,
        justification=payload.teacher_justification,
        notes=payload.teacher_notes,
        teacher_user_id=int(actor["UserId"]),
        actor=actor,
    ))


@router.post("/answers/{answer_id}/approve")
def approve_grade(answer_id: int, payload: ScoreApproval, request: Request, actor: dict = Depends(require_roles("Admin"))):
    return _call(lambda: _service(request).approve_grade(
        answer_id, score=payload.approved_score, note=payload.approval_note,
        admin_user_id=int(actor["UserId"]),
    ))


@router.post("/answer-sheets/{answer_sheet_id}/approve-all")
def approve_sheet_all(answer_sheet_id: int, payload: BatchApproval, request: Request, actor: dict = Depends(require_roles("Admin"))):
    return _call(lambda: _service(request).approve_sheet_all(
        answer_sheet_id, note=payload.approval_note, admin_user_id=int(actor["UserId"]),
    ))


@router.post("/exams/{exam_id}/approve-all")
def approve_exam_all(exam_id: int, payload: BatchApproval, request: Request, actor: dict = Depends(require_roles("Admin"))):
    return _call(lambda: _service(request).approve_exam_all(
        exam_id, note=payload.approval_note, admin_user_id=int(actor["UserId"]),
    ))


@router.get("/exams/{exam_id}/results")
def exam_results(exam_id: int, request: Request, actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer"))):
    return _call(lambda: _service(request).exam_results(exam_id, actor=actor))

