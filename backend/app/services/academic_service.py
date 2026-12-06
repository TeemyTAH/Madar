from __future__ import annotations

import json
import sqlite3
from typing import Any

from backend.app.database.database_manager import DatabaseManager


class AcademicServiceError(RuntimeError):
    pass


class AcademicNotFoundError(AcademicServiceError):
    pass


class AcademicConflictError(AcademicServiceError):
    pass


class AcademicValidationError(AcademicServiceError):
    pass


class AcademicForbiddenError(AcademicServiceError):
    pass


def _teacher_owner_id(actor: dict[str, Any] | None) -> int | None:
    if actor and actor.get("RoleName") == "Teacher":
        return int(actor["UserId"])
    return None


def _dict(row: Any) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _audit(
    conn: sqlite3.Connection,
    actor_user_id: int,
    entity_name: str,
    entity_id: int | str,
    action: str,
    *,
    old_value: Any = None,
    new_value: Any = None,
    details: str | None = None,
) -> None:
    conn.execute(
        """INSERT INTO AuditLogs
           (PerformedByUserId, EntityName, EntityId, ActionType, OldValue, NewValue, Details)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            actor_user_id, entity_name, str(entity_id), action,
            json.dumps(old_value, ensure_ascii=False, default=str) if old_value is not None else None,
            json.dumps(new_value, ensure_ascii=False, default=str) if new_value is not None else None,
            details,
        ),
    )


def ensure_answer_rows(conn: sqlite3.Connection, answer_sheet_id: int) -> int:
    """Create a blank QuestionAnswers row for every question in the sheet's exam."""
    sheet = conn.execute(
        """SELECT ES.ExamId FROM AnswerSheets S
           JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
           WHERE S.AnswerSheetId=?""",
        (answer_sheet_id,),
    ).fetchone()
    if sheet is None:
        raise AcademicNotFoundError(f"Answer sheet {answer_sheet_id} was not found")
    before = conn.total_changes
    conn.execute(
        """INSERT OR IGNORE INTO QuestionAnswers (AnswerSheetId, QuestionId)
           SELECT ?, Q.QuestionId FROM Questions Q WHERE Q.ExamId=?""",
        (answer_sheet_id, int(sheet["ExamId"])),
    )
    return conn.total_changes - before


class AcademicService:
    def __init__(self, manager: DatabaseManager) -> None:
        self.manager = manager

    @staticmethod
    def _assert_course_access(conn: sqlite3.Connection, course_id: int, actor: dict[str, Any] | None) -> None:
        owner_id = _teacher_owner_id(actor)
        if owner_id is None:
            return
        row = conn.execute("SELECT CreatedByUserId FROM Courses WHERE CourseId=?", (course_id,)).fetchone()
        if row is not None and row["CreatedByUserId"] is not None and int(row["CreatedByUserId"]) != owner_id:
            raise AcademicForbiddenError("لا يمكنك الوصول إلى مقرر تابع لمستخدم آخر.")

    @staticmethod
    def _assert_exam_access(conn: sqlite3.Connection, exam_id: int, actor: dict[str, Any] | None) -> None:
        owner_id = _teacher_owner_id(actor)
        if owner_id is None:
            return
        row = conn.execute("SELECT CreatedByUserId FROM Exams WHERE ExamId=?", (exam_id,)).fetchone()
        if row is not None and row["CreatedByUserId"] is not None and int(row["CreatedByUserId"]) != owner_id:
            raise AcademicForbiddenError("لا يمكنك الوصول إلى اختبار تابع لمستخدم آخر.")

    @staticmethod
    def _assert_student_access(conn: sqlite3.Connection, student_id: int, actor: dict[str, Any] | None) -> None:
        owner_id = _teacher_owner_id(actor)
        if owner_id is None:
            return
        row = conn.execute("SELECT CreatedByUserId FROM Students WHERE StudentId=?", (student_id,)).fetchone()
        if row is None:
            return
        if row["CreatedByUserId"] is None or int(row["CreatedByUserId"]) == owner_id:
            return
        enrolled = conn.execute(
            """SELECT 1 FROM CourseStudents CS JOIN Courses C ON C.CourseId=CS.CourseId
               WHERE CS.StudentId=? AND C.CreatedByUserId=?
               UNION
               SELECT 1 FROM ExamStudents ES JOIN Exams E ON E.ExamId=ES.ExamId
               WHERE ES.StudentId=? AND E.CreatedByUserId=?
               LIMIT 1""",
            (student_id, owner_id, student_id, owner_id),
        ).fetchone()
        if enrolled is None:
            raise AcademicForbiddenError("لا يمكنك الوصول إلى طالب تابع لمستخدم آخر.")

    # ---------- Courses ----------
    def list_courses(
        self,
        *,
        search: str | None = None,
        limit: int = 100,
        offset: int = 0,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        term = f"%{search.strip()}%" if search and search.strip() else None
        owner_id = _teacher_owner_id(actor)
        with self.manager.connection() as conn:
            total = int(conn.execute(
                """SELECT COUNT(*) FROM Courses C
                   WHERE C.IsActive=1
                     AND (? IS NULL OR C.CreatedByUserId=?)
                     AND (? IS NULL OR C.CourseCode LIKE ? OR C.CourseName LIKE ? OR C.AcademicYear LIKE ?)""",
                (owner_id, owner_id, term, term, term, term),
            ).fetchone()[0])
            rows = conn.execute(
                """SELECT C.CourseId, C.CourseCode, C.CourseName, C.Description, C.AcademicYear,
                          C.Semester, C.IsActive, C.CreatedByUserId, C.CreatedAt, C.UpdatedAt,
                          U.FullName AS CreatedByFullName, U.Username AS CreatedByUsername,
                          (SELECT COUNT(*) FROM CourseStudents CS WHERE CS.CourseId=C.CourseId) AS StudentCount,
                          (SELECT COUNT(*) FROM Exams E WHERE E.CourseId=C.CourseId) AS ExamCount
                   FROM Courses C
                   LEFT JOIN Users U ON U.UserId=C.CreatedByUserId
                   WHERE C.IsActive=1
                     AND (? IS NULL OR C.CreatedByUserId=?)
                     AND (? IS NULL OR C.CourseCode LIKE ? OR C.CourseName LIKE ? OR C.AcademicYear LIKE ?)
                   ORDER BY C.CourseName COLLATE NOCASE, C.CourseCode LIMIT ? OFFSET ?""",
                (owner_id, owner_id, term, term, term, term, limit, offset),
            ).fetchall()
        return {"items": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}

    def get_course(self, course_id: int, *, actor: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.manager.connection() as conn:
            row = conn.execute(
                """SELECT C.*,
                          U.FullName AS CreatedByFullName, U.Username AS CreatedByUsername,
                          (SELECT COUNT(*) FROM CourseStudents CS WHERE CS.CourseId=C.CourseId) AS StudentCount,
                          (SELECT COUNT(*) FROM Exams E WHERE E.CourseId=C.CourseId) AS ExamCount
                   FROM Courses C
                   LEFT JOIN Users U ON U.UserId=C.CreatedByUserId
                   WHERE C.CourseId=?""",
                (course_id,),
            ).fetchone()
            if row is None:
                raise AcademicNotFoundError(f"Course {course_id} was not found")
            self._assert_course_access(conn, course_id, actor)
            course = dict(row)
            students = conn.execute(
                """SELECT S.StudentId, S.AcademicId, S.FullName, CS.EnrolledAt
                   FROM CourseStudents CS JOIN Students S ON S.StudentId=CS.StudentId
                   WHERE CS.CourseId=? ORDER BY S.FullName COLLATE NOCASE""",
                (course_id,),
            ).fetchall()
            exams = conn.execute(
                """SELECT E.ExamId, E.Title, E.SubjectName, E.ExamDate, E.TotalMarks,
                          (SELECT COUNT(*) FROM Questions Q WHERE Q.ExamId=E.ExamId) AS QuestionCount,
                          (SELECT COUNT(*) FROM ExamStudents ES WHERE ES.ExamId=E.ExamId) AS EnrolledCount
                   FROM Exams E WHERE E.CourseId=?
                   ORDER BY COALESCE(E.ExamDate, E.CreatedAt) DESC, E.ExamId DESC""",
                (course_id,),
            ).fetchall()
        course["students"] = [dict(item) for item in students]
        course["exams"] = [dict(item) for item in exams]
        return course

    def create_course(self, payload: dict[str, Any], actor_user_id: int) -> dict[str, Any]:
        try:
            with self.manager.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                cursor = conn.execute(
                    """INSERT INTO Courses
                       (CourseCode, CourseName, Description, AcademicYear, Semester, CreatedByUserId)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (payload["course_code"], payload["course_name"], payload.get("description"),
                     payload.get("academic_year"), payload.get("semester"), actor_user_id),
                )
                course_id = int(cursor.lastrowid)
                _audit(conn, actor_user_id, "Courses", course_id, "COURSE_CREATED", new_value=payload)
            return self.get_course(course_id)
        except sqlite3.IntegrityError as exc:
            raise AcademicConflictError("Course code already exists or course data conflicts") from exc

    def update_course(
        self,
        course_id: int,
        payload: dict[str, Any],
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not payload:
            raise AcademicValidationError("At least one course field must be provided")
        mapping = {
            "course_code": "CourseCode", "course_name": "CourseName", "description": "Description",
            "academic_year": "AcademicYear", "semester": "Semester", "is_active": "IsActive",
        }
        if set(payload) - set(mapping):
            raise AcademicValidationError("Unsupported course fields")
        values = dict(payload)
        if "is_active" in values:
            values["is_active"] = 1 if values["is_active"] else 0
        try:
            with self.manager.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                old = conn.execute("SELECT * FROM Courses WHERE CourseId=?", (course_id,)).fetchone()
                if old is None:
                    raise AcademicNotFoundError(f"Course {course_id} was not found")
                self._assert_course_access(conn, course_id, actor)
                assignments = ", ".join(f"{mapping[key]}=?" for key in values)
                conn.execute(
                    f"UPDATE Courses SET {assignments}, UpdatedAt=CURRENT_TIMESTAMP WHERE CourseId=?",
                    (*values.values(), course_id),
                )
                new = conn.execute("SELECT * FROM Courses WHERE CourseId=?", (course_id,)).fetchone()
                _audit(conn, actor_user_id, "Courses", course_id, "COURSE_UPDATED", old_value=dict(old), new_value=dict(new))
        except sqlite3.IntegrityError as exc:
            raise AcademicConflictError("Course code already exists") from exc
        return self.get_course(course_id)

    def delete_course(self, course_id: int, actor_user_id: int) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM Courses WHERE CourseId=?", (course_id,)).fetchone()
            if row is None:
                raise AcademicNotFoundError(f"Course {course_id} was not found")
            exam_count = int(conn.execute("SELECT COUNT(*) FROM Exams WHERE CourseId=?", (course_id,)).fetchone()[0])
            if exam_count:
                raise AcademicConflictError("Course has linked exams. Archive it instead of deleting it.")
            conn.execute("DELETE FROM Courses WHERE CourseId=?", (course_id,))
            _audit(conn, actor_user_id, "Courses", course_id, "COURSE_DELETED", old_value=dict(row))
        return {"deleted": True, "course_id": course_id}

    def list_course_students(self, course_id: int, *, actor: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self.get_course(course_id, actor=actor)
        with self.manager.connection() as conn:
            rows = conn.execute(
                """SELECT S.StudentId, S.AcademicId, S.FullName, S.CreatedAt, CS.EnrolledAt
                   FROM CourseStudents CS JOIN Students S ON S.StudentId=CS.StudentId
                   WHERE CS.CourseId=? ORDER BY S.FullName COLLATE NOCASE""",
                (course_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def add_course_students(
        self,
        course_id: int,
        student_ids: list[int],
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM Courses WHERE CourseId=?", (course_id,)).fetchone() is None:
                raise AcademicNotFoundError(f"Course {course_id} was not found")
            self._assert_course_access(conn, course_id, actor)
            placeholders = ",".join("?" for _ in student_ids)
            found = {int(row[0]) for row in conn.execute(
                f"SELECT StudentId FROM Students WHERE StudentId IN ({placeholders})", student_ids
            ).fetchall()}
            missing = sorted(set(student_ids) - found)
            if missing:
                raise AcademicNotFoundError(f"Students not found: {missing}")
            added: list[int] = []
            existing: list[int] = []
            for student_id in student_ids:
                self._assert_student_access(conn, student_id, actor)
                before = conn.total_changes
                conn.execute(
                    "INSERT OR IGNORE INTO CourseStudents (CourseId, StudentId) VALUES (?, ?)",
                    (course_id, student_id),
                )
                if conn.total_changes > before:
                    added.append(student_id)
                else:
                    existing.append(student_id)
                # New course members are automatically enrolled in all linked exams.
                conn.execute(
                    "INSERT OR IGNORE INTO ExamStudents (ExamId, StudentId) SELECT ExamId, ? FROM Exams WHERE CourseId=?",
                    (student_id, course_id),
                )
            _audit(conn, actor_user_id, "Courses", course_id, "COURSE_STUDENTS_ADDED",
                   new_value={"added_student_ids": added}, details=f"Already members: {existing}")
        return {"course_id": course_id, "added_student_ids": added, "already_member_student_ids": existing,
                "added_count": len(added), "students": self.list_course_students(course_id, actor=actor)}

    def remove_course_student(
        self,
        course_id: int,
        student_id: int,
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._assert_course_access(conn, course_id, actor)
            row = conn.execute(
                "SELECT * FROM CourseStudents WHERE CourseId=? AND StudentId=?", (course_id, student_id)
            ).fetchone()
            if row is None:
                raise AcademicNotFoundError("Student is not enrolled in this course")
            # Existing exam enrollments and submissions are retained as academic history.
            conn.execute("DELETE FROM CourseStudents WHERE CourseId=? AND StudentId=?", (course_id, student_id))
            _audit(conn, actor_user_id, "Courses", course_id, "COURSE_STUDENT_REMOVED", old_value=dict(row))
        return {"removed": True, "course_id": course_id, "student_id": student_id}

    # ---------- Students ----------
    def list_students(
        self,
        *,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        term = f"%{search.strip()}%" if search and search.strip() else None
        owner_id = _teacher_owner_id(actor)
        with self.manager.connection() as conn:
            if owner_id is not None:
                scope_sql = """(
                    S.CreatedByUserId=?
                    OR S.CreatedByUserId IS NULL
                    OR EXISTS (SELECT 1 FROM CourseStudents CS JOIN Courses C ON C.CourseId=CS.CourseId WHERE CS.StudentId=S.StudentId AND C.CreatedByUserId=?)
                    OR EXISTS (SELECT 1 FROM ExamStudents ES JOIN Exams E ON E.ExamId=ES.ExamId WHERE ES.StudentId=S.StudentId AND E.CreatedByUserId=?)
                )"""
                scope_params: tuple[Any, ...] = (owner_id, owner_id, owner_id)
            else:
                scope_sql = "1=1"
                scope_params = ()
            total = int(conn.execute(
                f"SELECT COUNT(*) FROM Students S WHERE {scope_sql} AND (? IS NULL OR S.AcademicId LIKE ? OR S.FullName LIKE ?)",
                (*scope_params, term, term, term),
            ).fetchone()[0])
            rows = conn.execute(
                f"""SELECT S.StudentId, S.AcademicId, S.FullName, S.CreatedByUserId, S.CreatedAt,
                           U.FullName AS CreatedByFullName
                    FROM Students S
                    LEFT JOIN Users U ON U.UserId=S.CreatedByUserId
                    WHERE {scope_sql} AND (? IS NULL OR S.AcademicId LIKE ? OR S.FullName LIKE ?)
                    ORDER BY S.FullName COLLATE NOCASE, S.StudentId LIMIT ? OFFSET ?""",
                (*scope_params, term, term, term, limit, offset),
            ).fetchall()
        return {"items": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}

    def get_student(self, student_id: int, *, actor: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.manager.connection() as conn:
            row = conn.execute(
                "SELECT StudentId, AcademicId, FullName, CreatedByUserId, CreatedAt FROM Students WHERE StudentId=?",
                (student_id,),
            ).fetchone()
            if row is None:
                raise AcademicNotFoundError(f"Student {student_id} was not found")
            self._assert_student_access(conn, student_id, actor)
        return dict(row)

    def create_student(self, payload: dict[str, Any], actor_user_id: int) -> dict[str, Any]:
        try:
            with self.manager.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                cursor = conn.execute(
                    "INSERT INTO Students (AcademicId, FullName, CreatedByUserId) VALUES (?, ?, ?)",
                    (payload["academic_id"], payload["full_name"], actor_user_id),
                )
                student_id = int(cursor.lastrowid)
                _audit(conn, actor_user_id, "Students", student_id, "STUDENT_CREATED", new_value=payload)
                row = conn.execute(
                    "SELECT StudentId, AcademicId, FullName, CreatedByUserId, CreatedAt FROM Students WHERE StudentId=?",
                    (student_id,),
                ).fetchone()
            return dict(row)
        except sqlite3.IntegrityError as exc:
            raise AcademicConflictError("Academic ID already exists or student data conflicts") from exc

    def update_student(
        self,
        student_id: int,
        payload: dict[str, Any],
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not payload:
            raise AcademicValidationError("At least one student field must be provided")
        allowed = {"academic_id": "AcademicId", "full_name": "FullName"}
        if set(payload) - set(allowed):
            raise AcademicValidationError("Unsupported student fields")
        try:
            with self.manager.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                old = conn.execute("SELECT * FROM Students WHERE StudentId=?", (student_id,)).fetchone()
                if old is None:
                    raise AcademicNotFoundError(f"Student {student_id} was not found")
                self._assert_student_access(conn, student_id, actor)
                assignments = ", ".join(f"{allowed[key]}=?" for key in payload)
                conn.execute(
                    f"UPDATE Students SET {assignments} WHERE StudentId=?",
                    (*payload.values(), student_id),
                )
                new = conn.execute("SELECT * FROM Students WHERE StudentId=?", (student_id,)).fetchone()
                _audit(conn, actor_user_id, "Students", student_id, "STUDENT_UPDATED", old_value=dict(old), new_value=dict(new))
            return {key: new[key] for key in ("StudentId", "AcademicId", "FullName", "CreatedAt")}
        except sqlite3.IntegrityError as exc:
            raise AcademicConflictError("Student data violates a uniqueness or required-field constraint") from exc

    def delete_student(self, student_id: int, actor_user_id: int) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM Students WHERE StudentId=?", (student_id,)).fetchone()
            if row is None:
                raise AcademicNotFoundError(f"Student {student_id} was not found")
            linked = int(conn.execute("SELECT COUNT(*) FROM ExamStudents WHERE StudentId=?", (student_id,)).fetchone()[0])
            if linked:
                raise AcademicConflictError("Student is enrolled in one or more exams and cannot be deleted")
            conn.execute("DELETE FROM Students WHERE StudentId=?", (student_id,))
            _audit(conn, actor_user_id, "Students", student_id, "STUDENT_DELETED", old_value=dict(row))
        return {"deleted": True, "student_id": student_id}

    # ---------- Exams ----------
    def list_exams(
        self,
        *,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        term = f"%{search.strip()}%" if search and search.strip() else None
        owner_id = _teacher_owner_id(actor)
        with self.manager.connection() as conn:
            total = int(conn.execute(
                """SELECT COUNT(*)
                   FROM Exams E LEFT JOIN Courses C ON C.CourseId=E.CourseId
                   WHERE (? IS NULL OR E.CreatedByUserId=?)
                     AND (? IS NULL OR E.Title LIKE ? OR E.SubjectName LIKE ? OR C.CourseName LIKE ? OR C.CourseCode LIKE ?)""",
                (owner_id, owner_id, term, term, term, term, term),
            ).fetchone()[0])
            rows = conn.execute(
                """SELECT E.ExamId, E.Title, E.SubjectName, E.CourseId, C.CourseCode, C.CourseName,
                          E.ExamDate, E.TotalMarks, E.CreatedByUserId, E.CreatedAt,
                          U.FullName AS CreatedByFullName, U.Username AS CreatedByUsername,
                          (SELECT COUNT(*) FROM Questions Q WHERE Q.ExamId=E.ExamId) AS QuestionCount,
                          (SELECT COUNT(*) FROM ExamStudents ES WHERE ES.ExamId=E.ExamId) AS EnrolledCount,
                          (SELECT COUNT(*) FROM ExamStudents ES JOIN AnswerSheets S ON S.ExamStudentId=ES.ExamStudentId WHERE ES.ExamId=E.ExamId) AS SheetCount
                   FROM Exams E
                   LEFT JOIN Courses C ON C.CourseId=E.CourseId
                   LEFT JOIN Users U ON U.UserId=E.CreatedByUserId
                   WHERE (? IS NULL OR E.CreatedByUserId=?)
                     AND (? IS NULL OR E.Title LIKE ? OR E.SubjectName LIKE ? OR C.CourseName LIKE ? OR C.CourseCode LIKE ?)
                   ORDER BY COALESCE(E.ExamDate, E.CreatedAt) DESC, E.ExamId DESC LIMIT ? OFFSET ?""",
                (owner_id, owner_id, term, term, term, term, term, limit, offset),
            ).fetchall()
        return {"items": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}

    def get_exam(self, exam_id: int, *, actor: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.manager.connection() as conn:
            row = conn.execute(
                """SELECT E.*, C.CourseCode, C.CourseName,
                          U.FullName AS CreatedByFullName, U.Username AS CreatedByUsername,
                          (SELECT COUNT(*) FROM Questions Q WHERE Q.ExamId=E.ExamId) AS QuestionCount,
                          (SELECT COALESCE(SUM(Q.MaxMarks),0) FROM Questions Q WHERE Q.ExamId=E.ExamId) AS AllocatedQuestionMarks,
                          (SELECT COUNT(*) FROM ExamStudents ES WHERE ES.ExamId=E.ExamId) AS EnrolledCount,
                          (SELECT COUNT(*) FROM ExamStudents ES JOIN AnswerSheets S ON S.ExamStudentId=ES.ExamStudentId WHERE ES.ExamId=E.ExamId) AS SheetCount,
                          (SELECT COUNT(*) FROM ExamDocuments D WHERE D.ExamId=E.ExamId) AS DocumentCount
                   FROM Exams E
                   LEFT JOIN Courses C ON C.CourseId=E.CourseId
                   LEFT JOIN Users U ON U.UserId=E.CreatedByUserId
                   WHERE E.ExamId=?""",
                (exam_id,),
            ).fetchone()
            if row is None:
                raise AcademicNotFoundError(f"Exam {exam_id} was not found")
            self._assert_exam_access(conn, exam_id, actor)
        return dict(row)

    def create_exam(
        self,
        payload: dict[str, Any],
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            course_id = payload.get("course_id")
            if course_id is not None:
                if conn.execute("SELECT 1 FROM Courses WHERE CourseId=? AND IsActive=1", (course_id,)).fetchone() is None:
                    raise AcademicNotFoundError(f"Active course {course_id} was not found")
                self._assert_course_access(conn, course_id, actor)
            cursor = conn.execute(
                """INSERT INTO Exams (CreatedByUserId, CourseId, Title, SubjectName, ExamDate, TotalMarks)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (actor_user_id, course_id, payload["title"], payload["subject_name"], payload.get("exam_date"), payload["total_marks"]),
            )
            exam_id = int(cursor.lastrowid)
            if course_id is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO ExamStudents (ExamId, StudentId) SELECT ?, StudentId FROM CourseStudents WHERE CourseId=?",
                    (exam_id, course_id),
                )
            _audit(conn, actor_user_id, "Exams", exam_id, "EXAM_CREATED", new_value=payload)
        return self.get_exam(exam_id)

    def update_exam(
        self,
        exam_id: int,
        payload: dict[str, Any],
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not payload:
            raise AcademicValidationError("At least one exam field must be provided")
        mapping = {"title": "Title", "subject_name": "SubjectName", "course_id": "CourseId", "exam_date": "ExamDate", "total_marks": "TotalMarks"}
        if set(payload) - set(mapping):
            raise AcademicValidationError("Unsupported exam fields")
        try:
            with self.manager.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                old = conn.execute("SELECT * FROM Exams WHERE ExamId=?", (exam_id,)).fetchone()
                if old is None:
                    raise AcademicNotFoundError(f"Exam {exam_id} was not found")
                self._assert_exam_access(conn, exam_id, actor)
                if payload.get("course_id") is not None:
                    if conn.execute("SELECT 1 FROM Courses WHERE CourseId=? AND IsActive=1", (payload["course_id"],)).fetchone() is None:
                        raise AcademicNotFoundError(f"Active course {payload['course_id']} was not found")
                    self._assert_course_access(conn, payload["course_id"], actor)
                assignments = ", ".join(f"{mapping[key]}=?" for key in payload)
                conn.execute(f"UPDATE Exams SET {assignments} WHERE ExamId=?", (*payload.values(), exam_id))
                if payload.get("course_id") is not None:
                    conn.execute(
                        "INSERT OR IGNORE INTO ExamStudents (ExamId, StudentId) SELECT ?, StudentId FROM CourseStudents WHERE CourseId=?",
                        (exam_id, payload["course_id"]),
                    )
                new = conn.execute("SELECT * FROM Exams WHERE ExamId=?", (exam_id,)).fetchone()
                _audit(conn, actor_user_id, "Exams", exam_id, "EXAM_UPDATED", old_value=dict(old), new_value=dict(new))
        except sqlite3.IntegrityError as exc:
            raise AcademicConflictError("Exam total marks cannot be lower than allocated question marks") from exc
        return self.get_exam(exam_id)

    def delete_exam(self, exam_id: int, actor_user_id: int) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM Exams WHERE ExamId=?", (exam_id,)).fetchone()
            if row is None:
                raise AcademicNotFoundError(f"Exam {exam_id} was not found")
            enrolled = int(conn.execute("SELECT COUNT(*) FROM ExamStudents WHERE ExamId=?", (exam_id,)).fetchone()[0])
            if enrolled:
                raise AcademicConflictError("Exam has enrollments; remove or archive it instead of deleting it")
            conn.execute("DELETE FROM Exams WHERE ExamId=?", (exam_id,))
            _audit(conn, actor_user_id, "Exams", exam_id, "EXAM_DELETED", old_value=dict(row))
        return {"deleted": True, "exam_id": exam_id}

    # ---------- Questions ----------
    def list_questions(self, exam_id: int, *, actor: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self.get_exam(exam_id, actor=actor)
        with self.manager.connection() as conn:
            ids = [int(row[0]) for row in conn.execute(
                "SELECT QuestionId FROM Questions WHERE ExamId=? ORDER BY QuestionNumber", (exam_id,)
            ).fetchall()]
        return [self.get_question(question_id, actor=actor) for question_id in ids]

    def get_question(self, question_id: int, *, actor: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.manager.connection() as conn:
            question = conn.execute("SELECT * FROM Questions WHERE QuestionId=?", (question_id,)).fetchone()
            if question is None:
                raise AcademicNotFoundError(f"Question {question_id} was not found")
            self._assert_exam_access(conn, int(question["ExamId"]), actor)
            choices = conn.execute(
                "SELECT ChoiceId, ChoiceLabel, ChoiceText, IsCorrect, SortOrder FROM QuestionChoices WHERE QuestionId=? ORDER BY SortOrder",
                (question_id,),
            ).fetchall()
            accepted = conn.execute(
                "SELECT AcceptedAnswerId, AnswerText, CaseSensitive, NormalizeArabic, SortOrder FROM AcceptedAnswers WHERE QuestionId=? ORDER BY SortOrder",
                (question_id,),
            ).fetchall()
            criteria = conn.execute(
                "SELECT CriterionId, CriterionTitle, CriterionDescription, AllocatedMarks, SortOrder FROM RubricCriteria WHERE QuestionId=? ORDER BY SortOrder",
                (question_id,),
            ).fetchall()
        result = dict(question)
        result["choices"] = [dict(row) for row in choices]
        result["accepted_answers"] = [dict(row) for row in accepted]
        result["rubric_criteria"] = [dict(row) for row in criteria]
        return result

    @staticmethod
    def _orders(items: list[dict[str, Any]]) -> list[int]:
        used = {int(item["sort_order"]) for item in items if item.get("sort_order") is not None}
        if len(used) != sum(item.get("sort_order") is not None for item in items):
            raise AcademicValidationError("Sort order values must be unique")
        result: list[int] = []
        next_value = 1
        for item in items:
            if item.get("sort_order") is not None:
                result.append(int(item["sort_order"]))
            else:
                while next_value in used:
                    next_value += 1
                result.append(next_value)
                used.add(next_value)
        if len(set(result)) != len(result):
            raise AcademicValidationError("Sort order values must be unique")
        return result

    def create_question(
        self,
        exam_id: int,
        payload: dict[str, Any],
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        choices = payload.get("choices", [])
        accepted = payload.get("accepted_answers", [])
        criteria = payload.get("rubric_criteria", [])
        choice_orders = self._orders(choices)
        accepted_orders = self._orders(accepted)
        criterion_orders = self._orders(criteria)
        try:
            with self.manager.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute("SELECT 1 FROM Exams WHERE ExamId=?", (exam_id,)).fetchone() is None:
                    raise AcademicNotFoundError(f"Exam {exam_id} was not found")
                self._assert_exam_access(conn, exam_id, actor)
                cursor = conn.execute(
                    """INSERT INTO Questions
                       (ExamId, QuestionNumber, QuestionType, QuestionText, ModelAnswer, MaxMarks)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (exam_id, payload["question_number"], payload["question_type"], payload["question_text"], payload.get("model_answer"), payload["max_marks"]),
                )
                question_id = int(cursor.lastrowid)
                for item, order in zip(choices, choice_orders):
                    conn.execute(
                        "INSERT INTO QuestionChoices (QuestionId, ChoiceLabel, ChoiceText, IsCorrect, SortOrder) VALUES (?, ?, ?, ?, ?)",
                        (question_id, item["choice_label"], item["choice_text"], int(item["is_correct"]), order),
                    )
                for item, order in zip(accepted, accepted_orders):
                    conn.execute(
                        "INSERT INTO AcceptedAnswers (QuestionId, AnswerText, CaseSensitive, NormalizeArabic, SortOrder) VALUES (?, ?, ?, ?, ?)",
                        (question_id, item["answer_text"], int(item["case_sensitive"]), int(item["normalize_arabic"]), order),
                    )
                for item, order in zip(criteria, criterion_orders):
                    conn.execute(
                        "INSERT INTO RubricCriteria (QuestionId, CriterionTitle, CriterionDescription, AllocatedMarks, SortOrder) VALUES (?, ?, ?, ?, ?)",
                        (question_id, item["criterion_title"], item["criterion_description"], item["allocated_marks"], order),
                    )
                sheet_ids = [int(row[0]) for row in conn.execute(
                    """SELECT S.AnswerSheetId FROM AnswerSheets S JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
                       WHERE ES.ExamId=?""", (exam_id,)
                ).fetchall()]
                for sheet_id in sheet_ids:
                    conn.execute(
                        "INSERT OR IGNORE INTO QuestionAnswers (AnswerSheetId, QuestionId) VALUES (?, ?)",
                        (sheet_id, question_id),
                    )
                _audit(conn, actor_user_id, "Questions", question_id, "QUESTION_CREATED", new_value=payload)
        except sqlite3.IntegrityError as exc:
            message = str(exc)
            if "Question marks exceed" in message:
                raise AcademicConflictError("Question marks exceed the exam total marks") from exc
            raise AcademicConflictError(f"Question configuration conflicts with existing data: {message}") from exc
        return self.get_question(question_id)

    def create_questions_bulk(
        self,
        exam_id: int,
        questions: list[dict[str, Any]],
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Atomically insert multiple questions (e.g. extracted from Exam Paper & Model Answer)."""
        created_ids: list[int] = []
        try:
            with self.manager.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute("SELECT 1 FROM Exams WHERE ExamId=?", (exam_id,)).fetchone() is None:
                    raise AcademicNotFoundError(f"Exam {exam_id} was not found")
                self._assert_exam_access(conn, exam_id, actor)
                sheet_ids = [int(row[0]) for row in conn.execute(
                    """SELECT S.AnswerSheetId FROM AnswerSheets S JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
                       WHERE ES.ExamId=?""", (exam_id,)
                ).fetchall()]
                for payload in questions:
                    choices = payload.get("choices", [])
                    accepted = payload.get("accepted_answers", [])
                    criteria = payload.get("rubric_criteria", [])
                    choice_orders = self._orders(choices)
                    accepted_orders = self._orders(accepted)
                    criterion_orders = self._orders(criteria)
                    cursor = conn.execute(
                        """INSERT INTO Questions
                           (ExamId, QuestionNumber, QuestionType, QuestionText, ModelAnswer, MaxMarks)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (exam_id, payload["question_number"], payload["question_type"], payload["question_text"], payload.get("model_answer"), payload["max_marks"]),
                    )
                    question_id = int(cursor.lastrowid)
                    created_ids.append(question_id)
                    for item, order in zip(choices, choice_orders):
                        conn.execute(
                            "INSERT INTO QuestionChoices (QuestionId, ChoiceLabel, ChoiceText, IsCorrect, SortOrder) VALUES (?, ?, ?, ?, ?)",
                            (question_id, item["choice_label"], item["choice_text"], int(item["is_correct"]), order),
                        )
                    for item, order in zip(accepted, accepted_orders):
                        conn.execute(
                            "INSERT INTO AcceptedAnswers (QuestionId, AnswerText, CaseSensitive, NormalizeArabic, SortOrder) VALUES (?, ?, ?, ?, ?)",
                            (question_id, item["answer_text"], int(item["case_sensitive"]), int(item["normalize_arabic"]), order),
                        )
                    for item, order in zip(criteria, criterion_orders):
                        conn.execute(
                            "INSERT INTO RubricCriteria (QuestionId, CriterionTitle, CriterionDescription, AllocatedMarks, SortOrder) VALUES (?, ?, ?, ?, ?)",
                            (question_id, item["criterion_title"], item["criterion_description"], item["allocated_marks"], order),
                        )
                    for sheet_id in sheet_ids:
                        conn.execute(
                            "INSERT OR IGNORE INTO QuestionAnswers (AnswerSheetId, QuestionId) VALUES (?, ?)",
                            (sheet_id, question_id),
                        )
                _audit(conn, actor_user_id, "Exams", exam_id, "QUESTIONS_BULK_CREATED", new_value={"count": len(created_ids), "question_ids": created_ids})
        except sqlite3.IntegrityError as exc:
            message = str(exc)
            if "Question marks exceed" in message:
                raise AcademicConflictError("مجموع درجات الأسئلة يتجاوز الدرجة الكلية للاختبار. عدّل درجات الأسئلة أو ارفع الدرجة الكلية للاختبار.") from exc
            raise AcademicConflictError(f"تعارض في أرقام الأسئلة أو بياناتها: {message}") from exc
        return {
            "exam_id": exam_id,
            "created_count": len(created_ids),
            "items": [self.get_question(qid) for qid in created_ids],
        }

    def update_question(
        self,
        question_id: int,
        payload: dict[str, Any],
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not payload:
            raise AcademicValidationError("At least one question field must be provided")
        mapping = {"question_text": "QuestionText", "model_answer": "ModelAnswer", "max_marks": "MaxMarks"}
        if set(payload) - set(mapping):
            raise AcademicValidationError("Unsupported question fields")
        try:
            with self.manager.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                old = conn.execute("SELECT * FROM Questions WHERE QuestionId=?", (question_id,)).fetchone()
                if old is None:
                    raise AcademicNotFoundError(f"Question {question_id} was not found")
                self._assert_exam_access(conn, int(old["ExamId"]), actor)
                if "model_answer" in payload and payload["model_answer"] is None and old["QuestionType"] in {"SHORT_ANSWER", "ESSAY"}:
                    raise AcademicValidationError("This question type requires a model answer")

                old_max = float(old["MaxMarks"])
                new_max = float(payload["max_marks"]) if "max_marks" in payload else old_max
                criteria = conn.execute(
                    "SELECT CriterionId, AllocatedMarks FROM RubricCriteria WHERE QuestionId=? ORDER BY SortOrder, CriterionId",
                    (question_id,),
                ).fetchall()

                def _compute_rebalanced(target_total: float) -> list[tuple[int, float]]:
                    if not criteria:
                        return []
                    old_sum = sum(float(c["AllocatedMarks"]) for c in criteria)
                    rebalanced: list[tuple[int, float]] = []
                    running = 0.0
                    for idx, crit in enumerate(criteria):
                        if idx == len(criteria) - 1:
                            val = round(max(0.0, target_total - running), 2)
                        elif old_sum > 0:
                            val = round(max(0.0, (float(crit["AllocatedMarks"]) / old_sum) * target_total), 2)
                        else:
                            val = round(target_total / len(criteria), 2)
                        running += val
                        rebalanced.append((int(crit["CriterionId"]), val))
                    return rebalanced

                if "max_marks" in payload and abs(new_max - old_max) > 1e-6:
                    # Never silently alter final-approved scores.
                    approved_conflict = conn.execute(
                        "SELECT 1 FROM QuestionAnswers WHERE QuestionId=? AND IsApproved=1 AND ApprovedScore > ?",
                        (question_id, new_max),
                    ).fetchone()
                    if approved_conflict is not None:
                        raise AcademicConflictError(
                            "لا يمكن تقليل الدرجة القصوى للسؤال لأقل من درجة معتمدة نهائياً."
                        )

                    rebalanced = _compute_rebalanced(new_max)

                    if new_max < old_max:
                        # Clamp unapproved scores & criterion evaluations first so triggers allow the reduction.
                        old_map = {int(c["CriterionId"]): float(c["AllocatedMarks"]) for c in criteria}
                        ordered_down = sorted(rebalanced, key=lambda pair: pair[1] - old_map.get(pair[0], 0.0))
                        for crit_id, crit_marks in ordered_down:
                            conn.execute(
                                """UPDATE AnswerCriterionEvaluations
                                   SET AwardedMarks = ?
                                   WHERE CriterionId = ? AND AwardedMarks > ?
                                     AND AnswerId IN (SELECT AnswerId FROM QuestionAnswers WHERE QuestionId=? AND IsApproved=0)""",
                                (crit_marks, crit_id, crit_marks, question_id),
                            )
                            conn.execute(
                                "UPDATE RubricCriteria SET AllocatedMarks=? WHERE CriterionId=?",
                                (crit_marks, crit_id),
                            )
                        conn.execute(
                            """UPDATE QuestionAnswers
                               SET SuggestedScore = CASE WHEN SuggestedScore IS NOT NULL AND SuggestedScore > ? THEN ? ELSE SuggestedScore END,
                                   AdjustedScore  = CASE WHEN AdjustedScore  IS NOT NULL AND AdjustedScore  > ? THEN ? ELSE AdjustedScore  END,
                                   UpdatedAt = CURRENT_TIMESTAMP
                               WHERE QuestionId = ? AND IsApproved = 0""",
                            (new_max, new_max, new_max, new_max, question_id),
                        )

                    assignments = ", ".join(f"{mapping[key]}=?" for key in payload)
                    conn.execute(f"UPDATE Questions SET {assignments} WHERE QuestionId=?", (*payload.values(), question_id))

                    if new_max > old_max and rebalanced:
                        # Update decreasing criteria first, then increasing, so intermediate SUM <= new_max.
                        old_map = {int(c["CriterionId"]): float(c["AllocatedMarks"]) for c in criteria}
                        ordered = sorted(rebalanced, key=lambda pair: pair[1] - old_map.get(pair[0], 0.0))
                        for crit_id, crit_marks in ordered:
                            conn.execute(
                                "UPDATE RubricCriteria SET AllocatedMarks=? WHERE CriterionId=?",
                                (crit_marks, crit_id),
                            )
                else:
                    assignments = ", ".join(f"{mapping[key]}=?" for key in payload)
                    conn.execute(f"UPDATE Questions SET {assignments} WHERE QuestionId=?", (*payload.values(), question_id))

                # Keep single-criterion rubric description in sync when model_answer is edited.
                if "model_answer" in payload and payload["model_answer"] and len(criteria) == 1:
                    conn.execute(
                        "UPDATE RubricCriteria SET CriterionDescription=? WHERE CriterionId=?",
                        (str(payload["model_answer"]), int(criteria[0]["CriterionId"])),
                    )

                new = conn.execute("SELECT * FROM Questions WHERE QuestionId=?", (question_id,)).fetchone()
                _audit(conn, actor_user_id, "Questions", question_id, "QUESTION_UPDATED", old_value=dict(old), new_value=dict(new))
        except sqlite3.IntegrityError as exc:
            message = str(exc)
            if "Question marks exceed" in message:
                raise AcademicConflictError(
                    "مجموع درجات الأسئلة يتجاوز الدرجة الكلية للاختبار. ارفع الدرجة الكلية للاختبار أولاً من زر «تعديل الاختبار»."
                ) from exc
            raise AcademicConflictError(f"تعذر تحديث السؤال بسبب تعارض في الدرجات: {message}") from exc
        return self.get_question(question_id)

    def delete_question(
        self,
        question_id: int,
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM Questions WHERE QuestionId=?", (question_id,)).fetchone()
            if row is None:
                raise AcademicNotFoundError(f"Question {question_id} was not found")
            self._assert_exam_access(conn, int(row["ExamId"]), actor)
            answers = int(conn.execute("SELECT COUNT(*) FROM QuestionAnswers WHERE QuestionId=?", (question_id,)).fetchone()[0])
            if answers:
                raise AcademicConflictError("Question already has student answers and cannot be deleted")
            conn.execute("DELETE FROM Questions WHERE QuestionId=?", (question_id,))
            _audit(conn, actor_user_id, "Questions", question_id, "QUESTION_DELETED", old_value=dict(row))
        return {"deleted": True, "question_id": question_id}

    # ---------- Enrollments ----------
    def enroll_students(
        self,
        exam_id: int,
        student_ids: list[int],
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM Exams WHERE ExamId=?", (exam_id,)).fetchone() is None:
                raise AcademicNotFoundError(f"Exam {exam_id} was not found")
            self._assert_exam_access(conn, exam_id, actor)
            placeholders = ",".join("?" for _ in student_ids)
            found = {int(row[0]) for row in conn.execute(
                f"SELECT StudentId FROM Students WHERE StudentId IN ({placeholders})", student_ids
            ).fetchall()}
            missing = sorted(set(student_ids) - found)
            if missing:
                raise AcademicNotFoundError(f"Students not found: {missing}")
            added: list[int] = []
            existing: list[int] = []
            for student_id in student_ids:
                self._assert_student_access(conn, student_id, actor)
                before = conn.total_changes
                conn.execute("INSERT OR IGNORE INTO ExamStudents (ExamId, StudentId) VALUES (?, ?)", (exam_id, student_id))
                if conn.total_changes > before:
                    added.append(student_id)
                else:
                    existing.append(student_id)
            _audit(conn, actor_user_id, "Exams", exam_id, "STUDENTS_ENROLLED", new_value={"added": added}, details=f"Existing enrollments: {existing}")
        return {"exam_id": exam_id, "added_student_ids": added, "already_enrolled_student_ids": existing, "added_count": len(added)}

    def list_enrollments(self, exam_id: int, *, actor: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self.get_exam(exam_id, actor=actor)
        with self.manager.connection() as conn:
            rows = conn.execute(
                """SELECT ES.ExamStudentId, ES.ExamId, ES.StudentId, S.AcademicId, S.FullName
                   FROM ExamStudents ES JOIN Students S ON S.StudentId=ES.StudentId
                   WHERE ES.ExamId=? ORDER BY S.FullName COLLATE NOCASE""",
                (exam_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def remove_enrollment(
        self,
        exam_id: int,
        student_id: int,
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._assert_exam_access(conn, exam_id, actor)
            row = conn.execute("SELECT * FROM ExamStudents WHERE ExamId=? AND StudentId=?", (exam_id, student_id)).fetchone()
            if row is None:
                raise AcademicNotFoundError("Enrollment was not found")
            if conn.execute("SELECT 1 FROM AnswerSheets WHERE ExamStudentId=?", (row["ExamStudentId"],)).fetchone():
                raise AcademicConflictError("Enrollment already has an answer sheet and cannot be removed")
            conn.execute("DELETE FROM ExamStudents WHERE ExamStudentId=?", (row["ExamStudentId"],))
            _audit(conn, actor_user_id, "ExamStudents", row["ExamStudentId"], "ENROLLMENT_REMOVED", old_value=dict(row))
        return {"removed": True, "exam_id": exam_id, "student_id": student_id}

    # ---------- Answer sheets and answers ----------
    def create_answer_sheet(
        self,
        exam_id: int,
        exam_student_id: int,
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._assert_exam_access(conn, exam_id, actor)
            enrollment = conn.execute(
                "SELECT ExamStudentId, ExamId FROM ExamStudents WHERE ExamStudentId=?",
                (exam_student_id,),
            ).fetchone()
            if enrollment is None or int(enrollment["ExamId"]) != exam_id:
                raise AcademicNotFoundError("Exam enrollment was not found for this exam")
            existing = conn.execute("SELECT AnswerSheetId FROM AnswerSheets WHERE ExamStudentId=?", (exam_student_id,)).fetchone()
            if existing is not None:
                raise AcademicConflictError(f"An answer sheet already exists: {existing['AnswerSheetId']}")
            cursor = conn.execute("INSERT INTO AnswerSheets (ExamStudentId) VALUES (?)", (exam_student_id,))
            sheet_id = int(cursor.lastrowid)
            created_answers = ensure_answer_rows(conn, sheet_id)
            _audit(conn, actor_user_id, "AnswerSheets", sheet_id, "ANSWER_SHEET_CREATED", new_value={"exam_student_id": exam_student_id, "initialized_answers": created_answers})
        return self.get_answer_sheet(sheet_id)

    def get_answer_sheet(self, answer_sheet_id: int, *, actor: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.manager.connection() as conn:
            row = conn.execute(
                """SELECT S.AnswerSheetId, S.ExamStudentId, S.ProcessingStatus, S.IsBlankOrUnreadable,
                          S.Notes, S.CreatedAt, S.UpdatedAt, ES.ExamId, E.Title AS ExamTitle, E.TotalMarks,
                          ES.StudentId, ST.AcademicId, ST.FullName
                   FROM AnswerSheets S JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
                   JOIN Exams E ON E.ExamId=ES.ExamId JOIN Students ST ON ST.StudentId=ES.StudentId
                   WHERE S.AnswerSheetId=?""",
                (answer_sheet_id,),
            ).fetchone()
            if row is None:
                raise AcademicNotFoundError(f"Answer sheet {answer_sheet_id} was not found")
            self._assert_exam_access(conn, int(row["ExamId"]), actor)
            result = dict(row)
            result["page_count"] = int(conn.execute("SELECT COUNT(*) FROM AnswerPages WHERE AnswerSheetId=?", (answer_sheet_id,)).fetchone()[0])
            result["answer_count"] = int(conn.execute("SELECT COUNT(*) FROM QuestionAnswers WHERE AnswerSheetId=?", (answer_sheet_id,)).fetchone()[0])
        return result

    def list_answer_sheets(self, exam_id: int, *, actor: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self.get_exam(exam_id, actor=actor)
        with self.manager.connection() as conn:
            rows = conn.execute(
                """SELECT S.AnswerSheetId, S.ExamStudentId, S.ProcessingStatus, S.IsBlankOrUnreadable,
                          ES.StudentId, ST.AcademicId, ST.FullName,
                          (SELECT COUNT(*) FROM AnswerPages P WHERE P.AnswerSheetId=S.AnswerSheetId) AS PageCount,
                          (SELECT COUNT(*) FROM QuestionAnswers A WHERE A.AnswerSheetId=S.AnswerSheetId) AS AnswerCount,
                          (SELECT COUNT(*) FROM QuestionAnswers A WHERE A.AnswerSheetId=S.AnswerSheetId AND (A.SuggestedScore IS NOT NULL OR A.AdjustedScore IS NOT NULL OR A.IsApproved=1)) AS GradedCount,
                          (SELECT COUNT(*) FROM QuestionAnswers A WHERE A.AnswerSheetId=S.AnswerSheetId AND A.IsApproved=1) AS ApprovedCount,
                          (SELECT COALESCE(SUM(COALESCE(A.ApprovedScore, A.AdjustedScore, A.SuggestedScore, 0)), 0) FROM QuestionAnswers A WHERE A.AnswerSheetId=S.AnswerSheetId) AS ProvisionalScore,
                          (SELECT COALESCE(SUM(A.ApprovedScore), 0) FROM QuestionAnswers A WHERE A.AnswerSheetId=S.AnswerSheetId AND A.IsApproved=1) AS ApprovedScoreSum
                   FROM AnswerSheets S JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
                   JOIN Students ST ON ST.StudentId=ES.StudentId
                   WHERE ES.ExamId=? ORDER BY ST.FullName COLLATE NOCASE""",
                (exam_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_sheet_answers(self, answer_sheet_id: int, *, actor: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        self.get_answer_sheet(answer_sheet_id, actor=actor)
        with self.manager.connection() as conn:
            rows = conn.execute(
                """SELECT QA.AnswerId, QA.QuestionId, Q.QuestionNumber, Q.QuestionType, Q.QuestionText,
                          Q.ModelAnswer, Q.MaxMarks, QA.SelectedChoiceId, QA.ExtractedText, QA.EditedText,
                          QA.OcrConfidence, QA.NeedsOcrReview, QA.IsEmptyAnswer, QA.SuggestedScore,
                          QA.SuggestedJustification, QA.EvaluationConfidence, QA.NeedsGradingReview,
                          QA.AdjustedScore, QA.TeacherJustification, QA.TeacherNotes,
                          QA.ApprovedScore, QA.IsApproved,
                          C.ChoiceLabel AS SelectedChoiceLabel, C.ChoiceText AS SelectedChoiceText
                   FROM QuestionAnswers QA JOIN Questions Q ON Q.QuestionId=QA.QuestionId
                   LEFT JOIN QuestionChoices C ON C.ChoiceId=QA.SelectedChoiceId
                   WHERE QA.AnswerSheetId=? ORDER BY Q.QuestionNumber""",
                (answer_sheet_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def update_answer_response(
        self,
        answer_id: int,
        payload: dict[str, Any],
        actor_user_id: int,
        *,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            answer = conn.execute(
                """SELECT QA.*, Q.QuestionType, Q.MaxMarks, Q.ExamId, S.ProcessingStatus
                   FROM QuestionAnswers QA JOIN Questions Q ON Q.QuestionId=QA.QuestionId
                   JOIN AnswerSheets S ON S.AnswerSheetId=QA.AnswerSheetId WHERE QA.AnswerId=?""",
                (answer_id,),
            ).fetchone()
            if answer is None:
                raise AcademicNotFoundError(f"Answer {answer_id} was not found")
            self._assert_exam_access(conn, int(answer["ExamId"]), actor)
            if int(answer["IsApproved"]) or answer["ProcessingStatus"] == "FINALLY_APPROVED":
                raise AcademicConflictError("Final-approved answers cannot be changed")
            if answer["QuestionType"] in {"MULTIPLE_CHOICE", "TRUE_FALSE"}:
                if "edited_text" in payload and payload["edited_text"] is not None:
                    raise AcademicValidationError("Objective answers must use selected_choice_id, not edited_text")
                choice_id = payload.get("selected_choice_id", answer["SelectedChoiceId"])
                if choice_id is not None:
                    valid = conn.execute("SELECT 1 FROM QuestionChoices WHERE ChoiceId=? AND QuestionId=?", (choice_id, answer["QuestionId"])).fetchone()
                    if valid is None:
                        raise AcademicValidationError("Selected choice does not belong to this question")
            elif payload.get("selected_choice_id") is not None:
                raise AcademicValidationError("Text questions cannot use selected_choice_id")

            if "is_empty_answer" in payload:
                is_empty = bool(payload["is_empty_answer"])
            elif (payload.get("edited_text") is not None) or (payload.get("selected_choice_id") is not None):
                is_empty = False
            else:
                is_empty = bool(answer["IsEmptyAnswer"])
            selected_choice = None if is_empty else payload.get("selected_choice_id", answer["SelectedChoiceId"])
            edited_text = None if is_empty else payload.get("edited_text", answer["EditedText"])
            extracted_text = None if is_empty else answer["ExtractedText"]
            conn.execute(
                """UPDATE QuestionAnswers SET SelectedChoiceId=?, EditedText=?, ExtractedText=?, IsEmptyAnswer=?,
                   SuggestedScore=NULL, SuggestedJustification=NULL, EvaluationConfidence=NULL, NeedsGradingReview=0,
                   AdjustedScore=NULL, ReviewedByUserId=NULL, TeacherJustification=NULL, TeacherNotes=NULL,
                   UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerId=? AND IsApproved=0""",
                (selected_choice, edited_text, extracted_text, int(is_empty), answer_id),
            )
            new = conn.execute("SELECT * FROM QuestionAnswers WHERE AnswerId=?", (answer_id,)).fetchone()
            conn.execute(
                "UPDATE AnswerSheets SET ProcessingStatus='PENDING_REVIEW', UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerSheetId=? AND ProcessingStatus<>'FINALLY_APPROVED'",
                (answer["AnswerSheetId"],),
            )
            _audit(conn, actor_user_id, "QuestionAnswers", answer_id, "ANSWER_RESPONSE_UPDATED", old_value=dict(answer), new_value=dict(new))
        return {"answer_id": answer_id, "selected_choice_id": selected_choice, "edited_text": edited_text, "is_empty_answer": is_empty}

    def adjust_grade(
        self,
        answer_id: int,
        *,
        score: float,
        justification: str,
        notes: str | None,
        teacher_user_id: int,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user = conn.execute("SELECT RoleName, IsActive FROM Users WHERE UserId=?", (teacher_user_id,)).fetchone()
            if user is None or user["RoleName"] != "Teacher" or int(user["IsActive"]) != 1:
                raise AcademicConflictError("Only an active Teacher may adjust a score")
            answer = conn.execute(
                """SELECT QA.*, Q.MaxMarks, Q.ExamId, S.ProcessingStatus FROM QuestionAnswers QA
                   JOIN Questions Q ON Q.QuestionId=QA.QuestionId JOIN AnswerSheets S ON S.AnswerSheetId=QA.AnswerSheetId
                   WHERE QA.AnswerId=?""",
                (answer_id,),
            ).fetchone()
            if answer is None:
                raise AcademicNotFoundError(f"Answer {answer_id} was not found")
            self._assert_exam_access(conn, int(answer["ExamId"]), actor)
            if int(answer["IsApproved"]) or answer["ProcessingStatus"] == "FINALLY_APPROVED":
                raise AcademicConflictError("Final-approved answers cannot be adjusted")
            if score > float(answer["MaxMarks"]):
                raise AcademicValidationError("Adjusted score exceeds question maximum marks")
            conn.execute(
                """UPDATE QuestionAnswers SET AdjustedScore=?, ReviewedByUserId=?, TeacherJustification=?,
                   TeacherNotes=?, NeedsGradingReview=0, NeedsOcrReview=0, UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerId=?""",
                (score, teacher_user_id, justification, notes, answer_id),
            )
            _audit(conn, teacher_user_id, "QuestionAnswers", answer_id, "TEACHER_SCORE_ADJUSTED", old_value={"adjusted_score": answer["AdjustedScore"]}, new_value={"adjusted_score": score, "justification": justification, "notes": notes})
            self._refresh_sheet_review_status(conn, int(answer["AnswerSheetId"]))
        return {"answer_id": answer_id, "adjusted_score": score, "reviewed_by_user_id": teacher_user_id, "status": "TEACHER_REVIEWED"}

    def teacher_review_sheet_all(
        self,
        answer_sheet_id: int,
        *,
        justification: str,
        notes: str | None,
        teacher_user_id: int,
        actor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Confirm/accept all suggested scores on a sheet in a single Teacher review step."""
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user = conn.execute("SELECT RoleName, IsActive FROM Users WHERE UserId=?", (teacher_user_id,)).fetchone()
            if user is None or user["RoleName"] != "Teacher" or int(user["IsActive"]) != 1:
                raise AcademicConflictError("Only an active Teacher may submit a sheet review")
            sheet = conn.execute(
                """SELECT S.AnswerSheetId, S.ProcessingStatus, ES.ExamId
                   FROM AnswerSheets S JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
                   WHERE S.AnswerSheetId=?""",
                (answer_sheet_id,),
            ).fetchone()
            if sheet is None:
                raise AcademicNotFoundError(f"Answer sheet {answer_sheet_id} was not found")
            self._assert_exam_access(conn, int(sheet["ExamId"]), actor)
            if sheet["ProcessingStatus"] == "FINALLY_APPROVED":
                raise AcademicConflictError("Final-approved answer sheet cannot be adjusted")
            rows = conn.execute(
                """SELECT QA.AnswerId, QA.SuggestedScore, QA.AdjustedScore, QA.IsApproved, Q.MaxMarks, Q.QuestionNumber
                   FROM QuestionAnswers QA JOIN Questions Q ON Q.QuestionId=QA.QuestionId
                   WHERE QA.AnswerSheetId=? AND QA.IsApproved=0
                   ORDER BY Q.QuestionNumber""",
                (answer_sheet_id,),
            ).fetchall()
            reviewed_count = 0
            skipped_count = 0
            skipped_questions: list[int] = []
            for row in rows:
                target_score = row["AdjustedScore"] if row["AdjustedScore"] is not None else row["SuggestedScore"]
                if target_score is None:
                    skipped_count += 1
                    skipped_questions.append(int(row["QuestionNumber"]))
                    continue
                clamped = max(0.0, min(float(row["MaxMarks"]), float(target_score)))
                conn.execute(
                    """UPDATE QuestionAnswers SET AdjustedScore=?, ReviewedByUserId=?, TeacherJustification=?,
                       TeacherNotes=?, NeedsGradingReview=0, NeedsOcrReview=0, UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerId=?""",
                    (clamped, teacher_user_id, justification, notes, int(row["AnswerId"])),
                )
                reviewed_count += 1
            if reviewed_count == 0:
                raise AcademicValidationError("لا توجد درجات مقترحة جاهزة للتأكيد؛ شغّل التصحيح الآلي أولاً.")
            _audit(conn, teacher_user_id, "AnswerSheets", answer_sheet_id, "TEACHER_SHEET_REVIEWED", new_value={"reviewed_count": reviewed_count, "skipped_count": skipped_count, "skipped_questions": skipped_questions}, details=justification)
            status = self._refresh_sheet_review_status(conn, answer_sheet_id)
        return {
            "answer_sheet_id": answer_sheet_id,
            "reviewed_count": reviewed_count,
            "skipped_count": skipped_count,
            "skipped_question_numbers": skipped_questions,
            "answer_sheet_status": status,
        }

    @staticmethod
    def _refresh_sheet_review_status(conn: sqlite3.Connection, answer_sheet_id: int) -> str:
        sheet = conn.execute("SELECT ProcessingStatus FROM AnswerSheets WHERE AnswerSheetId=?", (answer_sheet_id,)).fetchone()
        if sheet is None:
            raise AcademicNotFoundError("Answer sheet was not found")
        if sheet["ProcessingStatus"] == "FINALLY_APPROVED":
            return "FINALLY_APPROVED"
        counts = conn.execute(
            """SELECT COUNT(*) AS Total,
                      SUM(CASE WHEN IsApproved=1 THEN 1 ELSE 0 END) AS Approved,
                      SUM(CASE WHEN AdjustedScore IS NOT NULL OR (SuggestedScore IS NOT NULL AND NeedsGradingReview=0) THEN 1 ELSE 0 END) AS Reviewed
               FROM QuestionAnswers WHERE AnswerSheetId=?""",
            (answer_sheet_id,),
        ).fetchone()
        total = int(counts["Total"] or 0)
        approved = int(counts["Approved"] or 0)
        reviewed = int(counts["Reviewed"] or 0)
        if total > 0 and approved == total:
            status = "FINALLY_APPROVED"
        elif total > 0 and reviewed == total:
            status = "REVIEWED"
        else:
            status = "PENDING_REVIEW"
        conn.execute("UPDATE AnswerSheets SET ProcessingStatus=?, UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerSheetId=?", (status, answer_sheet_id))
        return status

    def approve_grade(self, answer_id: int, *, score: float | None, note: str, admin_user_id: int) -> dict[str, Any]:
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user = conn.execute("SELECT RoleName, IsActive FROM Users WHERE UserId=?", (admin_user_id,)).fetchone()
            if user is None or user["RoleName"] != "Admin" or int(user["IsActive"]) != 1:
                raise AcademicConflictError("Only an active Admin may approve a final score")
            answer = conn.execute(
                """SELECT QA.*, Q.MaxMarks FROM QuestionAnswers QA JOIN Questions Q ON Q.QuestionId=QA.QuestionId
                   WHERE QA.AnswerId=?""",
                (answer_id,),
            ).fetchone()
            if answer is None:
                raise AcademicNotFoundError(f"Answer {answer_id} was not found")
            if int(answer["IsApproved"]):
                raise AcademicConflictError("Answer already has a final approved score")
            if score is None:
                if int(answer["NeedsGradingReview"] or 0) and answer["AdjustedScore"] is None:
                    raise AcademicConflictError("This answer requires teacher review before administrator approval")
                score = answer["AdjustedScore"] if answer["AdjustedScore"] is not None else answer["SuggestedScore"]
            if score is None:
                raise AcademicValidationError("No score is available to approve; evaluate or adjust the answer first")
            if float(score) < 0 or float(score) > float(answer["MaxMarks"]):
                raise AcademicValidationError("Approved score must be within the question mark range")
            conn.execute(
                """UPDATE QuestionAnswers SET ApprovedScore=?, IsApproved=1, ApprovedByUserId=?,
                   NeedsGradingReview=0, NeedsOcrReview=0,
                   ApprovedAt=CURRENT_TIMESTAMP, UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerId=? AND IsApproved=0""",
                (float(score), admin_user_id, answer_id),
            )
            _audit(conn, admin_user_id, "QuestionAnswers", answer_id, "FINAL_SCORE_APPROVED", old_value={"approved_score": None}, new_value={"approved_score": float(score)}, details=note)
            sheet_status = self._refresh_sheet_review_status(conn, int(answer["AnswerSheetId"]))
        return {"answer_id": answer_id, "approved_score": float(score), "approved_by_user_id": admin_user_id, "answer_sheet_status": sheet_status, "is_approved": True}

    def approve_sheet_all(self, answer_sheet_id: int, *, note: str, admin_user_id: int) -> dict[str, Any]:
        """Approve every ready unapproved answer on a sheet (Admin only)."""
        with self.manager.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user = conn.execute("SELECT RoleName, IsActive FROM Users WHERE UserId=?", (admin_user_id,)).fetchone()
            if user is None or user["RoleName"] != "Admin" or int(user["IsActive"]) != 1:
                raise AcademicConflictError("Only an active Admin may approve final scores")
            if conn.execute("SELECT 1 FROM AnswerSheets WHERE AnswerSheetId=?", (answer_sheet_id,)).fetchone() is None:
                raise AcademicNotFoundError(f"Answer sheet {answer_sheet_id} was not found")
            rows = conn.execute(
                """SELECT QA.AnswerId, QA.SuggestedScore, QA.AdjustedScore, QA.NeedsGradingReview, Q.MaxMarks
                   FROM QuestionAnswers QA JOIN Questions Q ON Q.QuestionId=QA.QuestionId
                   WHERE QA.AnswerSheetId=? AND QA.IsApproved=0""",
                (answer_sheet_id,),
            ).fetchall()
            approved_count = 0
            pending_teacher_review = 0
            ungraded_count = 0
            for row in rows:
                score = row["AdjustedScore"] if row["AdjustedScore"] is not None else row["SuggestedScore"]
                if score is None:
                    ungraded_count += 1
                    continue
                final_val = max(0.0, min(float(row["MaxMarks"]), float(score)))
                conn.execute(
                    """UPDATE QuestionAnswers SET ApprovedScore=?, IsApproved=1, ApprovedByUserId=?,
                       NeedsGradingReview=0, NeedsOcrReview=0,
                       ApprovedAt=CURRENT_TIMESTAMP, UpdatedAt=CURRENT_TIMESTAMP WHERE AnswerId=? AND IsApproved=0""",
                    (final_val, admin_user_id, int(row["AnswerId"])),
                )
                approved_count += 1
            if approved_count:
                _audit(conn, admin_user_id, "AnswerSheets", answer_sheet_id, "SHEET_BATCH_APPROVED", new_value={"approved_count": approved_count}, details=note)
            sheet_status = self._refresh_sheet_review_status(conn, answer_sheet_id)
        return {
            "answer_sheet_id": answer_sheet_id,
            "approved_count": approved_count,
            "pending_teacher_review": pending_teacher_review,
            "ungraded_count": ungraded_count,
            "answer_sheet_status": sheet_status,
        }

    def approve_exam_all(self, exam_id: int, *, note: str, admin_user_id: int) -> dict[str, Any]:
        """Approve all ready answers across all answer sheets of an exam (Admin only)."""
        self.get_exam(exam_id)
        with self.manager.connection() as conn:
            sheet_ids = [
                int(row[0])
                for row in conn.execute(
                    """SELECT S.AnswerSheetId FROM AnswerSheets S
                       JOIN ExamStudents ES ON ES.ExamStudentId=S.ExamStudentId
                       WHERE ES.ExamId=?""",
                    (exam_id,),
                ).fetchall()
            ]
        total_approved = 0
        total_pending_teacher = 0
        total_ungraded = 0
        for sheet_id in sheet_ids:
            res = self.approve_sheet_all(sheet_id, note=note, admin_user_id=admin_user_id)
            total_approved += res["approved_count"]
            total_pending_teacher += res["pending_teacher_review"]
            total_ungraded += res["ungraded_count"]
        return {
            "exam_id": exam_id,
            "sheets_processed": len(sheet_ids),
            "approved_count": total_approved,
            "pending_teacher_review": total_pending_teacher,
            "ungraded_count": total_ungraded,
        }

    # ---------- Gradebook ----------
    def exam_results(self, exam_id: int, *, actor: dict[str, Any] | None = None) -> dict[str, Any]:
        exam = self.get_exam(exam_id, actor=actor)
        with self.manager.connection() as conn:
            rows = conn.execute(
                """SELECT ES.ExamStudentId, ST.StudentId, ST.AcademicId, ST.FullName,
                          S.AnswerSheetId, S.ProcessingStatus,
                          (SELECT COUNT(*) FROM Questions Q WHERE Q.ExamId=ES.ExamId) AS QuestionCount,
                          (SELECT COUNT(*) FROM QuestionAnswers QA WHERE QA.AnswerSheetId=S.AnswerSheetId) AS AnswerCount,
                          (SELECT COUNT(*) FROM QuestionAnswers QA WHERE QA.AnswerSheetId=S.AnswerSheetId AND (QA.SuggestedScore IS NOT NULL OR QA.AdjustedScore IS NOT NULL OR QA.IsApproved=1)) AS GradedCount,
                          (SELECT COUNT(*) FROM QuestionAnswers QA WHERE QA.AnswerSheetId=S.AnswerSheetId AND QA.IsApproved=1) AS ApprovedCount,
                          (SELECT COALESCE(SUM(QA.ApprovedScore),0) FROM QuestionAnswers QA WHERE QA.AnswerSheetId=S.AnswerSheetId AND QA.IsApproved=1) AS FinalScore,
                          (SELECT COALESCE(SUM(COALESCE(QA.ApprovedScore, QA.AdjustedScore, QA.SuggestedScore, 0)),0) FROM QuestionAnswers QA WHERE QA.AnswerSheetId=S.AnswerSheetId) AS ProvisionalScore
                   FROM ExamStudents ES JOIN Students ST ON ST.StudentId=ES.StudentId
                   LEFT JOIN AnswerSheets S ON S.ExamStudentId=ES.ExamStudentId
                   WHERE ES.ExamId=? ORDER BY ST.FullName COLLATE NOCASE""",
                (exam_id,),
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            q_count = int(item["QuestionCount"] or 0)
            approved = int(item["ApprovedCount"] or 0)
            graded = int(item["GradedCount"] or 0)
            item["question_count"] = q_count
            item["answer_count"] = int(item["AnswerCount"] or 0)
            item["graded_count"] = graded
            item["approved_count"] = approved
            item["final_score"] = float(item["FinalScore"] or 0) if q_count > 0 and approved == q_count else None
            item["provisional_score"] = round(float(item["ProvisionalScore"] or 0), 2) if graded > 0 else None
            item["completion_percent"] = round((approved / q_count) * 100, 2) if q_count else 0.0
            item["result_status"] = "FINAL" if item["final_score"] is not None else (item["ProcessingStatus"] or "NO_ANSWER_SHEET")
            items.append(item)
        return {"exam": exam, "items": items, "enrolled_count": len(items), "question_count": int(exam["QuestionCount"])}

