from __future__ import annotations

import json
import io
import zipfile
import mimetypes
import sqlite3
import time
import uuid
from pathlib import Path
import fitz
from PIL import Image, ImageOps

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse

from ai_engine.image_processing.processor import (
    ImageProcessor,
    ImageProcessingError,
)
from backend.app.core.security import require_roles
from backend.app.services.processing_runs import utc_now
from backend.app.services.academic_service import ensure_answer_rows
from backend.app.services.htr_runtime import HTRRuntimeUnavailable, get_htr_engine


router = APIRouter(prefix="/uploads", tags=["Uploads"])

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_DOCUMENT_BYTES = 30 * 1024 * 1024
MAX_PDF_PAGES = 30
EXAM_DOCUMENT_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".docx", ".txt"}


def _ensure_teacher_exam_access(manager, exam_id: int, actor: dict | None) -> None:
    if not actor or actor.get("RoleName") != "Teacher":
        return
    with manager.connection() as conn:
        row = conn.execute("SELECT CreatedByUserId FROM Exams WHERE ExamId=?", (exam_id,)).fetchone()
    if row is not None and row["CreatedByUserId"] is not None and int(row["CreatedByUserId"]) != int(actor["UserId"]):
        raise HTTPException(status_code=403, detail="لا يمكنك الوصول إلى ملفات اختبار تابع لمعلم آخر.")


def _ensure_teacher_exam_student_access(manager, exam_student_id: int, actor: dict | None) -> None:
    if not actor or actor.get("RoleName") != "Teacher":
        return
    with manager.connection() as conn:
        row = conn.execute(
            "SELECT E.CreatedByUserId FROM ExamStudents ES JOIN Exams E ON E.ExamId=ES.ExamId WHERE ES.ExamStudentId=?",
            (exam_student_id,),
        ).fetchone()
    if row is not None and row["CreatedByUserId"] is not None and int(row["CreatedByUserId"]) != int(actor["UserId"]):
        raise HTTPException(status_code=403, detail="لا يمكنك رفع أوراق لطالب في اختبار تابع لمعلم آخر.")


@router.get("/pages/{page_id}/image")
def get_answer_page_image(
    page_id: int,
    request: Request,
    variant: str = Query(default="original", pattern="^(original|processed)$"),
    actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer")),
):
    """Serve an image already registered in AnswerPages, never an arbitrary path."""
    manager = getattr(request.app.state, "db_manager", None)
    if manager is None:
        raise HTTPException(status_code=503, detail="Database manager is not initialized")
    if actor.get("RoleName") == "Teacher":
        with manager.connection() as conn:
            owner = conn.execute(
                """SELECT E.CreatedByUserId FROM AnswerPages P
                   JOIN AnswerSheets S ON S.AnswerSheetId=P.AnswerSheetId
                   JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
                   JOIN Exams E ON E.ExamId=ES.ExamId
                   WHERE P.PageId=?""",
                (page_id,),
            ).fetchone()
        if owner is not None and owner["CreatedByUserId"] is not None and int(owner["CreatedByUserId"]) != int(actor["UserId"]):
            raise HTTPException(status_code=403, detail="لا يمكنك عرض صورة ورقة تابعة لمعلم آخر.")

    column = "OriginalImagePath" if variant == "original" else "PreprocessedImagePath"
    with manager.connection() as conn:
        row = conn.execute(
            f"SELECT {column} AS ImagePath FROM AnswerPages WHERE PageId=?",
            (page_id,),
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Answer page not found")
    if not row["ImagePath"]:
        raise HTTPException(status_code=404, detail=f"{variant.title()} image is not available")

    image_path = (manager.base_dir / str(row["ImagePath"])).resolve()
    allowed_root = (
        manager.original_images_dir if variant == "original" else manager.processed_images_dir
    ).resolve()
    try:
        image_path.relative_to(allowed_root)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Stored image path is outside the expected image directory") from exc

    if not image_path.is_file():
        raise HTTPException(status_code=404, detail="Stored answer image is missing")

    media_type, _ = mimetypes.guess_type(image_path.name)
    if not media_type or not media_type.startswith("image/"):
        raise HTTPException(status_code=415, detail="Stored file is not a supported image")

    return FileResponse(
        image_path,
        media_type=media_type,
        filename=image_path.name,
        content_disposition_type="inline",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def remove_generated_files(base_dir: Path, paths: list[str]) -> None:
    """Remove generated images if database persistence fails."""
    for relative_path in paths:
        try:
            path = (base_dir / relative_path).resolve()
            path.relative_to(base_dir.resolve())
            path.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass


@router.post("/answer-page", status_code=201)
def upload_answer_page(
    request: Request,
    exam_student_id: int = Form(..., gt=0),
    page_number: int = Form(..., gt=0),
    file: UploadFile = File(...),
):
    manager = request.app.state.db_manager
    _ensure_teacher_exam_student_access(manager, exam_student_id, getattr(request.state, "current_user", None))

    filename = file.filename or ""
    suffix = Path(filename).suffix.lower()

    if suffix not in ImageProcessor.ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail="Unsupported image format.",
        )

    temp_dir = manager.storage_dir / "temp_uploads"
    temp_dir.mkdir(parents=True, exist_ok=True)

    temp_path = temp_dir / f"{uuid.uuid4().hex}{suffix}"
    generated_paths: list[str] = []

    try:
        total_bytes = 0

        with temp_path.open("wb") as destination:
            while True:
                chunk = file.file.read(1024 * 1024)

                if not chunk:
                    break

                total_bytes += len(chunk)

                if total_bytes > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="Image exceeds the 20 MB upload limit.",
                    )

                destination.write(chunk)

        if total_bytes == 0:
            raise HTTPException(
                status_code=400,
                detail="Uploaded image is empty.",
            )

        # Validate the student-exam relationship before image processing.
        with manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")

            exam_student = conn.execute(
                """
                SELECT ExamStudentId
                FROM ExamStudents
                WHERE ExamStudentId = ?
                """,
                (exam_student_id,),
            ).fetchone()

            if exam_student is None:
                raise HTTPException(
                    status_code=404,
                    detail="Student is not registered in this exam.",
                )

            sheets = conn.execute(
                """
                SELECT AnswerSheetId, ProcessingStatus
                FROM AnswerSheets
                WHERE ExamStudentId = ?
                ORDER BY AnswerSheetId
                """,
                (exam_student_id,),
            ).fetchall()

            if len(sheets) > 1:
                raise HTTPException(
                    status_code=409,
                    detail="Multiple answer sheets exist for this exam student.",
                )
            if sheets and sheets[0]["ProcessingStatus"] in {"REVIEWED", "FINALLY_APPROVED"}:
                raise HTTPException(
                    status_code=409,
                    detail="This answer sheet is already reviewed or finally approved.",
                )

            if sheets:
                existing_page = conn.execute(
                    """
                    SELECT PageId
                    FROM AnswerPages
                    WHERE AnswerSheetId = ? AND PageNumber = ?
                    """,
                    (sheets[0]["AnswerSheetId"], page_number),
                ).fetchone()

                if existing_page:
                    raise HTTPException(
                        status_code=409,
                        detail="This answer page already exists.",
                    )

        # Process the uploaded image and capture a durable processing record.
        processor = ImageProcessor(project_root=manager.base_dir)
        image_started_at = utc_now()
        image_started_counter = time.perf_counter()
        result = processor.process_image(temp_path)
        image_completed_at = utc_now()
        image_duration_ms = max(0, int(round((time.perf_counter() - image_started_counter) * 1000)))

        generated_paths = [
            result.original_path,
            result.processed_path,
        ]

        # Persist the answer sheet and page atomically.
        with manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")

            exam_student = conn.execute(
                """
                SELECT ExamStudentId
                FROM ExamStudents
                WHERE ExamStudentId = ?
                """,
                (exam_student_id,),
            ).fetchone()

            if exam_student is None:
                raise HTTPException(
                    status_code=404,
                    detail="Exam student no longer exists.",
                )

            sheets = conn.execute(
                """
                SELECT AnswerSheetId, ProcessingStatus
                FROM AnswerSheets
                WHERE ExamStudentId = ?
                ORDER BY AnswerSheetId
                """,
                (exam_student_id,),
            ).fetchall()

            if len(sheets) > 1:
                raise HTTPException(
                    status_code=409,
                    detail="Multiple answer sheets exist for this exam student.",
                )
            if sheets and sheets[0]["ProcessingStatus"] in {"REVIEWED", "FINALLY_APPROVED"}:
                raise HTTPException(
                    status_code=409,
                    detail="This answer sheet is already reviewed or finally approved.",
                )

            if sheets:
                answer_sheet_id = sheets[0]["AnswerSheetId"]
            else:
                cursor = conn.execute(
                    """
                    INSERT INTO AnswerSheets (ExamStudentId)
                    VALUES (?)
                    """,
                    (exam_student_id,),
                )
                answer_sheet_id = cursor.lastrowid

            # Every sheet starts with one answer record per configured exam question.
            # This keeps the gradebook complete even when a sheet is created by upload.
            ensure_answer_rows(conn, int(answer_sheet_id))

            existing_page = conn.execute(
                """
                SELECT PageId
                FROM AnswerPages
                WHERE AnswerSheetId = ? AND PageNumber = ?
                """,
                (answer_sheet_id, page_number),
            ).fetchone()

            if existing_page:
                raise HTTPException(
                    status_code=409,
                    detail="This answer page already exists.",
                )

            cursor = conn.execute(
                """
                INSERT INTO AnswerPages (
                    AnswerSheetId,
                    PageNumber,
                    OriginalImagePath,
                    PreprocessedImagePath,
                    ImageQualityStatus,
                    ImageWidth,
                    ImageHeight
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    answer_sheet_id,
                    page_number,
                    result.original_path,
                    result.processed_path,
                    result.quality_status,
                    result.image_width,
                    result.image_height,
                ),
            )

            page_id = cursor.lastrowid

            processing_status = "REQUIRES_REVIEW" if result.quality_status != "VALID" else "SUCCEEDED"
            run_cursor = conn.execute(
                """
                INSERT INTO AIProcessingRuns (
                    AnswerSheetId, PageId, Stage, ModelName, ModelVersion, Status,
                    InputReference, OutputReference, OutputJson, StartedAt, CompletedAt, DurationMs
                ) VALUES (?, ?, 'IMAGE_PROCESSING', 'Madar-ImageProcessor', '1.0.0', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    answer_sheet_id,
                    page_id,
                    processing_status,
                    result.original_path,
                    result.processed_path,
                    json.dumps(result.to_dict(), ensure_ascii=False),
                    image_started_at,
                    image_completed_at,
                    image_duration_ms,
                ),
            )
            processing_run_id = int(run_cursor.lastrowid)
            if processing_status == "REQUIRES_REVIEW":
                conn.execute(
                    "UPDATE AnswerSheets SET ProcessingStatus='PENDING_REVIEW', UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerSheetId=? AND ProcessingStatus NOT IN ('REVIEWED','FINALLY_APPROVED')",
                    (answer_sheet_id,),
                )

        return {
            "status": "success",
            "message": "Answer page uploaded and processed successfully.",
            "answer_sheet_id": answer_sheet_id,
            "page_id": page_id,
            "exam_student_id": exam_student_id,
            "page_number": page_number,
            "processing_run_id": processing_run_id,
            "image": result.to_dict(),
        }

    except HTTPException:
        remove_generated_files(manager.base_dir, generated_paths)
        raise

    except ImageProcessingError as exc:
        remove_generated_files(manager.base_dir, generated_paths)
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except sqlite3.IntegrityError as exc:
        remove_generated_files(manager.base_dir, generated_paths)
        raise HTTPException(
            status_code=409,
            detail="Database integrity conflict while saving the answer page.",
        ) from exc

    except Exception as exc:
        remove_generated_files(manager.base_dir, generated_paths)
        raise HTTPException(
            status_code=500,
            detail="Unexpected error while uploading the answer page.",
        ) from exc

    finally:
        temp_path.unlink(missing_ok=True)
        file.file.close()


_IMAGE_DOC_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}


def _select_docs_for_type(docs: list, doc_type: str) -> list:
    """Return the active document(s) for a given DocumentType (ordered oldest->newest).

    If the latest upload is a multi-image sequence (individual image files), collect all
    consecutive image uploads of that type so every photographed page is extracted.
    """
    typed = [d for d in docs if d["DocumentType"] == doc_type]
    if not typed:
        return []
    first_ext = Path(str(typed[0]["StoredPath"])).suffix.lower()
    if first_ext not in _IMAGE_DOC_EXTENSIONS:
        return [typed[0]]
    image_group = []
    for doc in typed:
        if Path(str(doc["StoredPath"])).suffix.lower() in _IMAGE_DOC_EXTENSIONS:
            image_group.append(doc)
        else:
            break
    image_group.reverse()
    return image_group


def auto_extract_exam_questions_if_needed(
    manager,
    exam_id: int,
    actor_user_id: int,
    htr_engine=None,
    app=None,
) -> int:
    """If an exam has 0 questions but has uploaded ExamDocuments, extract and save questions automatically."""
    from backend.app.schemas.academic import BulkQuestionCreate
    from backend.app.services.academic_service import AcademicService
    from backend.app.services.document_parser import build_questions_from_documents, extract_text_from_file

    with manager.connection() as conn:
        q_count = int(conn.execute("SELECT COUNT(*) FROM Questions WHERE ExamId=?", (exam_id,)).fetchone()[0])
        if q_count > 0:
            return 0
        exam = conn.execute("SELECT ExamId, TotalMarks FROM Exams WHERE ExamId=?", (exam_id,)).fetchone()
        if exam is None:
            return 0
        docs = conn.execute(
            """SELECT DocumentId, DocumentType, OriginalFilename, StoredPath
               FROM ExamDocuments WHERE ExamId=? ORDER BY CreatedAt DESC, DocumentId DESC""",
            (exam_id,),
        ).fetchall()

    if not docs:
        return 0

    exam_docs = _select_docs_for_type(docs, "EXAM_PAPER")
    model_docs = _select_docs_for_type(docs, "MODEL_ANSWER")
    allowed_root = (manager.storage_dir / "exam_documents").resolve()

    def _read_docs(doc_rows: list) -> str:
        parts: list[str] = []
        for doc_row in doc_rows:
            file_path = (manager.base_dir / str(doc_row["StoredPath"])).resolve()
            try:
                file_path.relative_to(allowed_root)
            except ValueError:
                continue
            if not file_path.is_file():
                continue
            text, _ = extract_text_from_file(file_path, htr_engine=htr_engine)
            if text.strip():
                parts.append(text.strip())
        return "\n\n".join(parts)

    def _read_doc(doc_row) -> str:
        nonlocal htr_engine
        if doc_row is None:
            return ""
        file_path = (manager.base_dir / str(doc_row["StoredPath"])).resolve()
        try:
            file_path.relative_to(allowed_root)
        except ValueError:
            return ""
        if not file_path.is_file():
            return ""
        text, _ = extract_text_from_file(file_path, htr_engine=htr_engine)
        if not text.strip() and file_path.suffix.lower() in {
            ".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"
        } and app is not None:
            try:
                htr_engine = htr_engine or get_htr_engine(app)
            except HTRRuntimeUnavailable as exc:
                raise HTTPException(
                    status_code=503,
                    detail="الملف المصور لا يحتوي نصاً رقمياً وتعذر تشغيل OCR لاستخراج الأسئلة.",
                ) from exc
            text, _ = extract_text_from_file(file_path, htr_engine=htr_engine)
        return text

    exam_text = _read_docs(exam_docs)
    model_text = _read_docs(model_docs)
    raw_questions = build_questions_from_documents(
        exam_text=exam_text,
        model_text=model_text,
        total_marks=float(exam["TotalMarks"]),
    )
    if not raw_questions:
        return 0

    validated = BulkQuestionCreate(questions=raw_questions)
    result = AcademicService(manager).create_questions_bulk(
        exam_id,
        [item.model_dump() for item in validated.questions],
        actor_user_id,
    )
    return int(result["created_count"])


def _populate_sheet_from_extracted_text(manager, answer_sheet_id: int, extracted_text: str) -> dict:
    """Split extracted digital student text by question and persist to QuestionAnswers."""
    from backend.app.services.document_parser import split_numbered_blocks
    from backend.app.services.grading_service import GradingService

    numbered = split_numbered_blocks(extracted_text)
    matched_count = 0

    with manager.connection() as conn:
        answers = conn.execute(
            """SELECT QA.AnswerId, QA.QuestionId, QA.IsApproved, Q.QuestionNumber, Q.QuestionType
               FROM QuestionAnswers QA
               JOIN Questions Q ON Q.QuestionId=QA.QuestionId
               WHERE QA.AnswerSheetId=?
               ORDER BY Q.QuestionNumber""",
            (answer_sheet_id,),
        ).fetchall()

        if not answers:
            return {"matched_answers": 0, "total_questions": 0}

        # Fallback if student did not write question headers
        if not numbered and extracted_text.strip():
            if len(answers) == 1:
                numbered = {int(answers[0]["QuestionNumber"]): extracted_text.strip()}
            else:
                paragraphs = [p.strip() for p in extracted_text.split("\n\n") if p.strip()]
                if len(paragraphs) >= len(answers):
                    for idx, ans in enumerate(answers):
                        numbered[int(ans["QuestionNumber"])] = paragraphs[idx]
                else:
                    numbered = {int(answers[0]["QuestionNumber"]): extracted_text.strip()}

        for ans in answers:
            if int(ans["IsApproved"]):
                continue
            q_num = int(ans["QuestionNumber"])
            ans_id = int(ans["AnswerId"])
            student_text = numbered.get(q_num, "").strip()
            if not student_text:
                continue
            matched_count += 1
            if ans["QuestionType"] in {"MULTIPLE_CHOICE", "TRUE_FALSE"}:
                choices = conn.execute(
                    "SELECT ChoiceId, ChoiceLabel, ChoiceText, IsCorrect FROM QuestionChoices WHERE QuestionId=? ORDER BY SortOrder",
                    (ans["QuestionId"],),
                ).fetchall()
                choice_id = GradingService._match_extracted_choice(student_text, list(choices))
                conn.execute(
                    """UPDATE QuestionAnswers
                       SET ExtractedText=?, EditedText=NULL, SelectedChoiceId=?, OcrConfidence=100,
                           NeedsOcrReview=?, IsEmptyAnswer=0, UpdatedAt=CURRENT_TIMESTAMP
                       WHERE AnswerId=? AND IsApproved=0""",
                    (student_text, choice_id, 1 if choice_id is None else 0, ans_id),
                )
            else:
                conn.execute(
                    """UPDATE QuestionAnswers
                       SET ExtractedText=?, EditedText=NULL, OcrConfidence=100, NeedsOcrReview=0,
                           IsEmptyAnswer=0, UpdatedAt=CURRENT_TIMESTAMP
                       WHERE AnswerId=? AND IsApproved=0""",
                    (student_text, ans_id),
                )

        conn.execute(
            "UPDATE AnswerSheets SET ProcessingStatus='PROCESSED', UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerSheetId=? AND ProcessingStatus='NOT_PROCESSED'",
            (answer_sheet_id,),
        )

    return {"matched_answers": matched_count, "total_questions": len(answers)}


@router.post("/answer-text-document", status_code=201)
def upload_student_text_document(
    request: Request,
    exam_student_id: int = Form(..., gt=0),
    auto_grade: bool = Form(default=True),
    file: UploadFile = File(...),
    actor: dict = Depends(require_roles("Admin", "Teacher")),
):
    """Upload a student's Word (DOCX), TXT, or digital PDF answer file, extract answers, and optionally auto-grade."""
    from backend.app.services.document_parser import extract_text_from_file
    from backend.app.services.grading_service import GradingService

    manager = request.app.state.db_manager
    _ensure_teacher_exam_student_access(manager, exam_student_id, actor)

    original_name = Path((file.filename or "student-answer").replace("\\", "/")).name[:240]
    suffix = Path(original_name).suffix.lower()
    if suffix not in {".docx", ".txt", ".pdf"}:
        raise HTTPException(status_code=415, detail="يُسمح لملف إجابة الطالب النصي بصيغ DOCX أو TXT أو PDF فقط.")

    payload = file.file.read(MAX_DOCUMENT_BYTES + 1)
    file.file.close()
    if not payload:
        raise HTTPException(status_code=400, detail="الملف المرفوع فارغ.")
    if len(payload) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="يتجاوز الملف الحد الأقصى 30 MB.")

    student_docs_dir = manager.storage_dir / "student_documents"
    student_docs_dir.mkdir(parents=True, exist_ok=True)
    stored_path = student_docs_dir / f"{uuid.uuid4().hex}{suffix}"
    stored_path.write_bytes(payload)

    try:
        if suffix == ".docx":
            try:
                with zipfile.ZipFile(stored_path) as archive:
                    names = set(archive.namelist())
                    if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                        raise ValueError("Invalid DOCX")
            except Exception as exc:
                raise HTTPException(status_code=415, detail="ملف Word (DOCX) غير صالح.") from exc
        elif suffix == ".pdf":
            if not payload.startswith(b"%PDF-"):
                raise HTTPException(status_code=415, detail="ملف PDF غير صالح.")

        htr_engine = getattr(request.app.state, "htr_engine", None)
        extracted_text, extraction_method = extract_text_from_file(stored_path, htr_engine=htr_engine)
        if not extracted_text.strip() and suffix == ".pdf":
            try:
                htr_engine = get_htr_engine(request.app)
            except HTRRuntimeUnavailable as exc:
                raise HTTPException(
                    status_code=503,
                    detail="ملف PDF لا يحتوي نصاً رقمياً وتعذر تشغيل OCR لقراءة صفحاته المصورة.",
                ) from exc
            extracted_text, extraction_method = extract_text_from_file(stored_path, htr_engine=htr_engine)
        if not extracted_text.strip():
            raise HTTPException(status_code=422, detail="لم يتم العثور على نص مقروء داخل ملف إجابة الطالب.")

        with manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            enrollment = conn.execute(
                "SELECT ExamStudentId, ExamId FROM ExamStudents WHERE ExamStudentId=?",
                (exam_student_id,),
            ).fetchone()
            if enrollment is None:
                raise HTTPException(status_code=404, detail="الطالب غير مسجل في هذا الاختبار.")
            exam_id = int(enrollment["ExamId"])
            sheet = conn.execute(
                "SELECT AnswerSheetId, ProcessingStatus FROM AnswerSheets WHERE ExamStudentId=?",
                (exam_student_id,),
            ).fetchone()
            if sheet and sheet["ProcessingStatus"] == "FINALLY_APPROVED":
                raise HTTPException(status_code=409, detail="ورقة إجابة هذا الطالب معتمدة نهائياً ولا يمكن تعديلها.")
            if sheet:
                answer_sheet_id = int(sheet["AnswerSheetId"])
            else:
                cursor = conn.execute("INSERT INTO AnswerSheets (ExamStudentId) VALUES (?)", (exam_student_id,))
                answer_sheet_id = int(cursor.lastrowid)

        # Auto-extract questions from uploaded Exam Paper / Model Answer if exam has 0 questions yet.
        auto_extracted_questions = auto_extract_exam_questions_if_needed(
            manager, exam_id, int(actor["UserId"]), htr_engine=htr_engine, app=request.app
        )

        with manager.connection() as conn:
            ensure_answer_rows(conn, answer_sheet_id)
            conn.execute(
                """INSERT INTO AuditLogs (PerformedByUserId, EntityName, EntityId, ActionType, Details)
                   VALUES (?, 'AnswerSheets', ?, 'STUDENT_DOCUMENT_UPLOADED', ?)""",
                (int(actor["UserId"]), str(answer_sheet_id), f"{original_name} ({extraction_method})"),
            )

        mapping = _populate_sheet_from_extracted_text(manager, answer_sheet_id, extracted_text)

        grading_result = None
        if auto_grade and mapping["total_questions"] > 0:
            grading_result = GradingService(manager).grade_answer_sheet(
                answer_sheet_id, htr_service=None, force_ocr=False
            )

        return {
            "status": "success",
            "answer_sheet_id": answer_sheet_id,
            "exam_id": exam_id,
            "exam_student_id": exam_student_id,
            "filename": original_name,
            "extraction_method": extraction_method,
            "auto_extracted_questions": auto_extracted_questions,
            "matched_answers": mapping["matched_answers"],
            "total_questions": mapping["total_questions"],
            "grading": grading_result,
        }
    except HTTPException:
        stored_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        stored_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"تعذر معالجة ملف إجابة الطالب: {exc}") from exc


@router.post("/answer-document", status_code=201)
def upload_answer_document(
    request: Request,
    exam_student_id: int = Form(..., gt=0),
    page_number: int = Form(..., gt=0),
    file: UploadFile = File(...),
    actor: dict = Depends(require_roles("Admin", "Teacher")),
):
    """Convert a multi-page PDF answer packet into processed answer-page images."""
    filename = (file.filename or "").replace("\\", "/")
    if Path(filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=415, detail="Upload a PDF file for this endpoint.")
    payload = file.file.read(MAX_DOCUMENT_BYTES + 1)
    file.file.close()
    if not payload:
        raise HTTPException(status_code=400, detail="Uploaded PDF is empty.")
    if len(payload) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds the 30 MB upload limit.")
    if not payload.startswith(b"%PDF-"):
        raise HTTPException(status_code=415, detail="The uploaded file is not a valid PDF.")

    try:
        pdf = fitz.open(stream=payload, filetype="pdf")
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Unable to read the uploaded PDF.") from exc
    if pdf.page_count < 1 or pdf.page_count > MAX_PDF_PAGES:
        pdf.close()
        raise HTTPException(status_code=422, detail=f"PDF must contain between 1 and {MAX_PDF_PAGES} pages.")

    manager = request.app.state.db_manager
    results = []
    digital_text_parts: list[str] = []
    try:
        for index, page in enumerate(pdf):
            page_text = (page.get_text("text") or "").strip()
            if page_text:
                digital_text_parts.append(page_text)
            pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            png_bytes = pixmap.tobytes("png")
            page_upload = UploadFile(
                filename=f"answer-page-{page_number + index}.png",
                file=io.BytesIO(png_bytes),
            )
            result = upload_answer_page(
                request=request,
                exam_student_id=exam_student_id,
                page_number=page_number + index,
                file=page_upload,
            )
            results.append(result)
    except HTTPException as exc:
        if results:
            raise HTTPException(
                status_code=409,
                detail=f"تم حفظ {len(results)} صفحة قبل تعذر إكمال الملف: {exc.detail}",
            ) from exc
        raise
    finally:
        pdf.close()

    # If the uploaded PDF had embedded digital text, populate QuestionAnswers automatically.
    digital_text = "\n".join(digital_text_parts).strip()
    if results and len(digital_text) >= 10:
        answer_sheet_id = int(results[0]["answer_sheet_id"])
        with manager.connection() as conn:
            exam_row = conn.execute(
                "SELECT ExamId FROM ExamStudents WHERE ExamStudentId=?", (exam_student_id,)
            ).fetchone()
        if exam_row is not None:
            auto_extract_exam_questions_if_needed(
                manager, int(exam_row["ExamId"]), int(actor["UserId"]), app=request.app
            )
            with manager.connection() as conn:
                ensure_answer_rows(conn, answer_sheet_id)
        _populate_sheet_from_extracted_text(manager, answer_sheet_id, digital_text)

    return {
        "status": "success",
        "answer_sheet_id": results[0]["answer_sheet_id"] if results else None,
        "exam_student_id": exam_student_id,
        "first_page_number": page_number,
        "pages_processed": len(results),
        "pages": results,
    }


@router.post("/exam-document", status_code=201)
def upload_exam_document(
    request: Request,
    exam_id: int = Form(..., gt=0),
    document_type: str = Form(...),
    file: UploadFile = File(...),
    actor: dict = Depends(require_roles("Admin", "Teacher")),
):
    """Store an exam paper or model-answer reference document against an exam."""
    if document_type not in {"EXAM_PAPER", "MODEL_ANSWER"}:
        raise HTTPException(status_code=422, detail="document_type must be EXAM_PAPER or MODEL_ANSWER.")

    original_name = (file.filename or "uploaded-document").replace("\\", "/")
    original_name = Path(original_name).name[:240]
    suffix = Path(original_name).suffix.lower()
    if suffix not in EXAM_DOCUMENT_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Allowed formats: PDF, DOCX, TXT, PNG, JPG, JPEG, TIFF, BMP, WEBP.")

    manager = request.app.state.db_manager
    _ensure_teacher_exam_access(manager, exam_id, actor)
    exam_documents_dir = manager.storage_dir / "exam_documents"
    exam_documents_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}{suffix}"
    destination = exam_documents_dir / stored_name
    size = 0

    try:
        with destination.open("wb") as output:
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_DOCUMENT_BYTES:
                    raise HTTPException(status_code=413, detail="Document exceeds the 30 MB upload limit.")
                output.write(chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="Uploaded document is empty.")

        # Verify the file's actual structure rather than trusting its extension.
        if suffix == ".pdf":
            try:
                with destination.open("rb") as stream:
                    if stream.read(5) != b"%PDF-":
                        raise ValueError("Missing PDF signature")
                with fitz.open(destination) as pdf_document:
                    if pdf_document.page_count < 1:
                        raise ValueError("PDF has no pages")
            except Exception as exc:
                raise HTTPException(status_code=415, detail="Invalid PDF file.") from exc
            media_type = "application/pdf"
        elif suffix == ".docx":
            try:
                with zipfile.ZipFile(destination) as archive:
                    names = set(archive.namelist())
                    if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                        raise ValueError("Invalid DOCX structure")
            except Exception as exc:
                raise HTTPException(status_code=415, detail="Invalid DOCX file.") from exc
            media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        elif suffix == ".txt":
            media_type = "text/plain; charset=utf-8"
        else:
            try:
                with Image.open(destination) as image:
                    image.verify()
            except Exception as exc:
                raise HTTPException(status_code=415, detail="Invalid image file.") from exc
            media_type = mimetypes.guess_type(original_name)[0] or "application/octet-stream"

        relative_path = destination.relative_to(manager.base_dir).as_posix()
        with manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            exam = conn.execute("SELECT ExamId FROM Exams WHERE ExamId=?", (exam_id,)).fetchone()
            if exam is None:
                raise HTTPException(status_code=404, detail="Exam not found.")
            cursor = conn.execute(
                """INSERT INTO ExamDocuments
                   (ExamId, DocumentType, OriginalFilename, StoredPath, MediaType, FileSizeBytes, UploadedByUserId)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (exam_id, document_type, original_name, relative_path, media_type, size, int(actor["UserId"])),
            )
            document_id = int(cursor.lastrowid)
            conn.execute(
                """INSERT INTO AuditLogs (PerformedByUserId, EntityName, EntityId, ActionType, Details)
                   VALUES (?, 'Exams', ?, 'EXAM_DOCUMENT_UPLOADED', ?)""",
                (int(actor["UserId"]), str(exam_id), f"{document_type}: {original_name}"),
            )
        return {
            "document_id": document_id,
            "exam_id": exam_id,
            "document_type": document_type,
            "filename": original_name,
            "media_type": media_type,
            "size_bytes": size,
        }
    except HTTPException:
        destination.unlink(missing_ok=True)
        raise
    except sqlite3.IntegrityError as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=409, detail="Unable to register this exam document.") from exc
    except Exception as exc:
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="Unexpected error while saving the exam document.") from exc
    finally:
        file.file.close()


@router.post("/answer-pages-batch", status_code=201)
def upload_answer_pages_batch(
    request: Request,
    exam_student_id: int = Form(..., gt=0),
    start_page_number: int | None = Form(default=None, ge=1),
    files: list[UploadFile] = File(...),
    actor: dict = Depends(require_roles("Admin", "Teacher")),
):
    """Upload multiple student answer page images in a single request with safe sequential page numbering."""
    if not files:
        raise HTTPException(status_code=400, detail="يرجى اختيار صورة واحدة على الأقل.")
    if len(files) > MAX_PDF_PAGES:
        raise HTTPException(status_code=422, detail=f"الحد الأقصى لرفع الصور في المرة الواحدة هو {MAX_PDF_PAGES} صورة.")

    manager = request.app.state.db_manager
    _ensure_teacher_exam_student_access(manager, exam_student_id, actor)

    with manager.connection() as conn:
        used_pages = {
            int(row[0])
            for row in conn.execute(
                """SELECT P.PageNumber
                   FROM AnswerPages P
                   JOIN AnswerSheets S ON S.AnswerSheetId=P.AnswerSheetId
                   WHERE S.ExamStudentId=?""",
                (exam_student_id,),
            ).fetchall()
        }

    next_page = start_page_number if start_page_number is not None else (max(used_pages) + 1 if used_pages else 1)
    results: list[dict] = []
    for upload_file in files:
        while next_page in used_pages:
            next_page += 1
        try:
            result = upload_answer_page(
                request=request,
                exam_student_id=exam_student_id,
                page_number=next_page,
                file=upload_file,
            )
        except HTTPException as exc:
            if results:
                raise HTTPException(
                    status_code=exc.status_code,
                    detail=f"تم رفع {len(results)} من أصل {len(files)} صور قبل حدوث خطأ في ({upload_file.filename}): {exc.detail}",
                ) from exc
            raise
        used_pages.add(next_page)
        next_page += 1
        results.append(result)

    return {
        "status": "success",
        "answer_sheet_id": results[0]["answer_sheet_id"] if results else None,
        "exam_student_id": exam_student_id,
        "pages_processed": len(results),
        "pages": results,
    }


@router.post("/exam-documents", status_code=201)
def upload_exam_documents_batch(
    request: Request,
    exam_id: int = Form(..., gt=0),
    document_type: str = Form(...),
    files: list[UploadFile] = File(...),
    actor: dict = Depends(require_roles("Admin", "Teacher")),
):
    """Upload one or multiple files (e.g. multiple photos of an exam paper or model answer).

    When 2+ images are uploaded together, they are combined in order into a single high-resolution
    multi-page PDF so question extraction reads every page seamlessly.
    """
    if document_type not in {"EXAM_PAPER", "MODEL_ANSWER"}:
        raise HTTPException(status_code=422, detail="document_type must be EXAM_PAPER or MODEL_ANSWER.")
    if not files:
        raise HTTPException(status_code=400, detail="يرجى اختيار ملف واحد على الأقل.")
    if len(files) > MAX_PDF_PAGES:
        raise HTTPException(status_code=422, detail=f"الحد الأقصى لعدد الصور في الدفعة الواحدة هو {MAX_PDF_PAGES}.")

    if len(files) == 1:
        single = upload_exam_document(
            request=request,
            exam_id=exam_id,
            document_type=document_type,
            file=files[0],
            actor=actor,
        )
        return {**single, "files_merged": 1, "items": [single]}

    # Check if all uploaded files are images -> bundle cleanly into one multi-page PDF
    suffixes = [Path((f.filename or "").replace("\\", "/")).suffix.lower() for f in files]
    if all(s in _IMAGE_DOC_EXTENSIONS for s in suffixes):
        manager = request.app.state.db_manager
        _ensure_teacher_exam_access(manager, exam_id, actor)
        exam_documents_dir = manager.storage_dir / "exam_documents"
        exam_documents_dir.mkdir(parents=True, exist_ok=True)
        stored_name = f"{uuid.uuid4().hex}.pdf"
        destination = exam_documents_dir / stored_name
        pdf_doc = fitz.open()
        total_raw = 0
        try:
            for idx, up in enumerate(files, start=1):
                raw = up.file.read(MAX_UPLOAD_BYTES + 1)
                up.file.close()
                if not raw:
                    raise HTTPException(status_code=400, detail=f"الصورة رقم {idx} فارغة.")
                if len(raw) > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail=f"الصورة رقم {idx} تتجاوز الحد الأقصى 20 MB.")
                total_raw += len(raw)
                if total_raw > MAX_DOCUMENT_BYTES * 3:
                    raise HTTPException(status_code=413, detail="إجمالي حجم الصور يتجاوز الحد المسموح به.")
                try:
                    with Image.open(io.BytesIO(raw)) as img:
                        img = ImageOps.exif_transpose(img).convert("RGB")
                        w, h = img.size
                        buf = io.BytesIO()
                        img.save(buf, format="JPEG", quality=92)
                        img_bytes = buf.getvalue()
                except Exception as exc:
                    raise HTTPException(status_code=415, detail=f"الصورة رقم {idx} ({up.filename}) غير صالحة.") from exc
                page = pdf_doc.new_page(width=float(w), height=float(h))
                page.insert_image(fitz.Rect(0, 0, float(w), float(h)), stream=img_bytes)

            pdf_doc.save(str(destination), deflate=True)
            pdf_doc.close()
            size = destination.stat().st_size
            prefix = "ورقة-الاختبار" if document_type == "EXAM_PAPER" else "نموذج-الإجابة"
            merged_name = f"{prefix}-{len(files)}-صفحات.pdf"
            relative_path = destination.relative_to(manager.base_dir).as_posix()
            with manager.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute("SELECT 1 FROM Exams WHERE ExamId=?", (exam_id,)).fetchone() is None:
                    raise HTTPException(status_code=404, detail="Exam not found.")
                cursor = conn.execute(
                    """INSERT INTO ExamDocuments
                       (ExamId, DocumentType, OriginalFilename, StoredPath, MediaType, FileSizeBytes, UploadedByUserId)
                       VALUES (?, ?, ?, ?, 'application/pdf', ?, ?)""",
                    (exam_id, document_type, merged_name, relative_path, size, int(actor["UserId"])),
                )
                document_id = int(cursor.lastrowid)
                conn.execute(
                    """INSERT INTO AuditLogs (PerformedByUserId, EntityName, EntityId, ActionType, Details)
                       VALUES (?, 'Exams', ?, 'EXAM_DOCUMENT_UPLOADED', ?)""",
                    (int(actor["UserId"]), str(exam_id), f"{document_type}: {merged_name} ({len(files)} images)"),
                )
            return {
                "document_id": document_id,
                "exam_id": exam_id,
                "document_type": document_type,
                "filename": merged_name,
                "media_type": "application/pdf",
                "size_bytes": size,
                "files_merged": len(files),
                "items": [{"document_id": document_id, "filename": merged_name}],
            }
        except HTTPException:
            pdf_doc.close()
            destination.unlink(missing_ok=True)
            raise
        except Exception as exc:
            pdf_doc.close()
            destination.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail="تعذر دمج الصور وحفظ المستند.") from exc

    # Otherwise store each non-image file individually
    items = []
    for up in files:
        items.append(
            upload_exam_document(
                request=request,
                exam_id=exam_id,
                document_type=document_type,
                file=up,
                actor=actor,
            )
        )
    return {**items[-1], "files_merged": len(items), "items": items}


@router.get("/exams/{exam_id}/documents")
def list_exam_documents(
    exam_id: int,
    request: Request,
    actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer")),
):
    manager = request.app.state.db_manager
    _ensure_teacher_exam_access(manager, exam_id, actor)
    with manager.connection() as conn:
        exam = conn.execute("SELECT ExamId FROM Exams WHERE ExamId=?", (exam_id,)).fetchone()
        if exam is None:
            raise HTTPException(status_code=404, detail="Exam not found.")
        rows = conn.execute(
            """SELECT DocumentId, ExamId, DocumentType, OriginalFilename, MediaType,
                      FileSizeBytes, UploadedByUserId, CreatedAt
               FROM ExamDocuments WHERE ExamId=? ORDER BY CreatedAt DESC, DocumentId DESC""",
            (exam_id,),
        ).fetchall()
    return {"items": [dict(row) for row in rows], "total": len(rows)}


@router.get("/exam-documents/{document_id}")
def get_exam_document(
    document_id: int,
    request: Request,
    actor: dict = Depends(require_roles("Admin", "Teacher", "Reviewer")),
):
    manager = request.app.state.db_manager
    with manager.connection() as conn:
        row = conn.execute(
            "SELECT ExamId, OriginalFilename, StoredPath, MediaType FROM ExamDocuments WHERE DocumentId=?",
            (document_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Exam document not found.")
    _ensure_teacher_exam_access(manager, int(row["ExamId"]), actor)
    path = (manager.base_dir / str(row["StoredPath"])).resolve()
    allowed_root = (manager.storage_dir / "exam_documents").resolve()
    try:
        path.relative_to(allowed_root)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Stored document path is outside the allowed directory.") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Stored exam document is missing.")
    inline = row["MediaType"] in {"application/pdf", "image/png", "image/jpeg", "image/webp", "image/tiff", "image/bmp", "text/plain; charset=utf-8"}
    return FileResponse(
        path,
        media_type=str(row["MediaType"]),
        filename=str(row["OriginalFilename"]),
        content_disposition_type="inline" if inline else "attachment",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.delete("/exam-documents/{document_id}")
def delete_exam_document(
    document_id: int,
    request: Request,
    actor: dict = Depends(require_roles("Admin", "Teacher")),
):
    manager = request.app.state.db_manager
    with manager.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT DocumentId, ExamId, DocumentType, OriginalFilename, StoredPath FROM ExamDocuments WHERE DocumentId=?",
            (document_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Exam document not found.")
        _ensure_teacher_exam_access(manager, int(row["ExamId"]), actor)
        conn.execute("DELETE FROM ExamDocuments WHERE DocumentId=?", (document_id,))
        conn.execute(
            """INSERT INTO AuditLogs (PerformedByUserId, EntityName, EntityId, ActionType, Details)
               VALUES (?, 'Exams', ?, 'EXAM_DOCUMENT_DELETED', ?)""",
            (int(actor["UserId"]), str(row["ExamId"]), f"{row['DocumentType']}: {row['OriginalFilename']}"),
        )
    try:
        stored = (manager.base_dir / str(row["StoredPath"])).resolve()
        stored.relative_to((manager.storage_dir / "exam_documents").resolve())
        stored.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass
    return {"deleted": True, "document_id": document_id}


@router.post("/exams/{exam_id}/extract-questions")
def extract_exam_questions(
    exam_id: int,
    request: Request,
    actor: dict = Depends(require_roles("Admin", "Teacher")),
):
    """Parse uploaded EXAM_PAPER and MODEL_ANSWER documents into structured question drafts."""
    from backend.app.services.document_parser import build_questions_from_documents, extract_text_from_file

    manager = request.app.state.db_manager
    _ensure_teacher_exam_access(manager, exam_id, actor)
    with manager.connection() as conn:
        exam = conn.execute(
            """SELECT E.ExamId, E.TotalMarks,
                      (SELECT COALESCE(SUM(Q.MaxMarks), 0) FROM Questions Q WHERE Q.ExamId=E.ExamId) AS AllocatedMarks,
                      (SELECT COALESCE(MAX(Q.QuestionNumber), 0) FROM Questions Q WHERE Q.ExamId=E.ExamId) AS MaxQuestionNumber
               FROM Exams E WHERE E.ExamId=?""",
            (exam_id,),
        ).fetchone()
        if exam is None:
            raise HTTPException(status_code=404, detail="Exam not found.")
        docs = conn.execute(
            """SELECT DocumentId, DocumentType, OriginalFilename, StoredPath, MediaType
               FROM ExamDocuments WHERE ExamId=? ORDER BY CreatedAt DESC, DocumentId DESC""",
            (exam_id,),
        ).fetchall()

    if not docs:
        raise HTTPException(status_code=422, detail="ارفع ورقة الاختبار أو نموذج الإجابة أولاً ثم أعد المحاولة.")

    exam_docs = _select_docs_for_type(docs, "EXAM_PAPER")
    model_docs = _select_docs_for_type(docs, "MODEL_ANSWER")

    htr_engine = getattr(request.app.state, "htr_engine", None)

    allowed_root = (manager.storage_dir / "exam_documents").resolve()


    def _safe_extract_group(doc_rows: list) -> tuple[str, str]:
        if not doc_rows:
            return "", "none"
        parts: list[str] = []
        methods: list[str] = []
        for doc_row in doc_rows:
            file_path = (manager.base_dir / str(doc_row["StoredPath"])).resolve()
            try:
                file_path.relative_to(allowed_root)
            except ValueError:
                continue
            if not file_path.is_file():
                continue
            text, method = extract_text_from_file(file_path, htr_engine=htr_engine)
            if text.strip():
                parts.append(text.strip())
            if method:
                methods.append(method)
        return "\n\n".join(parts), (methods[0] if len(set(methods)) == 1 else "+".join(dict.fromkeys(methods)) or "none")

    def _safe_extract(doc_row) -> tuple[str, str]:
        nonlocal htr_engine
        if doc_row is None:
            return "", "none"
        file_path = (manager.base_dir / str(doc_row["StoredPath"])).resolve()
        try:
            file_path.relative_to(allowed_root)
        except ValueError:
            return "", "invalid_path"
        if not file_path.is_file():
            return "", "missing_file"
        extracted, method = extract_text_from_file(file_path, htr_engine=htr_engine)
        if not extracted.strip() and file_path.suffix.lower() in {
            ".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"
        }:
            try:
                htr_engine = htr_engine or get_htr_engine(request.app)
            except HTRRuntimeUnavailable as exc:
                raise HTTPException(
                    status_code=503,
                    detail="الملف المصور لا يحتوي نصاً رقمياً وتعذر تشغيل OCR لاستخراج الأسئلة.",
                ) from exc
            extracted, method = extract_text_from_file(file_path, htr_engine=htr_engine)
        return extracted, method

    exam_text, exam_method = _safe_extract_group(exam_docs)
    model_text, model_method = _safe_extract_group(model_docs)

    remaining_marks = max(0.0, float(exam["TotalMarks"]) - float(exam["AllocatedMarks"] or 0))
    budget_marks = remaining_marks if remaining_marks > 0 else float(exam["TotalMarks"])
    start_num = int(exam["MaxQuestionNumber"] or 0) + 1

    questions = build_questions_from_documents(
        exam_text=exam_text,
        model_text=model_text,
        total_marks=budget_marks,
        start_question_number=start_num,
    )
    # Offset question numbers if exam already has questions with overlapping numbers
    if start_num > 1 and questions:
        for idx, q in enumerate(questions):
            q["question_number"] = start_num + idx

    return {
        "exam_id": exam_id,
        "exam_document": " + ".join(str(d["OriginalFilename"]) for d in exam_docs) if exam_docs else None,
        "model_document": " + ".join(str(d["OriginalFilename"]) for d in model_docs) if model_docs else None,
        "exam_extraction_method": exam_method,
        "model_extraction_method": model_method,
        "exam_text": exam_text,
        "model_text": model_text,
        "remaining_marks": round(remaining_marks, 2),
        "questions": questions,
        "count": len(questions),
    }

