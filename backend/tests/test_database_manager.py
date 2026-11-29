from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.app.database.database_manager import DatabaseManager


class DatabaseManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_root = Path(tempfile.mkdtemp(prefix="madar_manager_test_"))
        self.project_root = self.temp_root / "Madar"
        db_dir = self.project_root / "backend" / "app" / "database"
        db_dir.mkdir(parents=True)
        source_schema = Path(__file__).resolve().parents[1] / "app" / "database" / "schema.sql"
        (db_dir / "schema.sql").write_text(source_schema.read_text(encoding="utf-8"), encoding="utf-8")
        self.manager = DatabaseManager(base_dir=self.project_root)

    def tearDown(self) -> None:
        import shutil
        shutil.rmtree(self.temp_root, ignore_errors=True)

    def test_initialize_creates_database_and_directories(self) -> None:
        path = self.manager.initialize_database()
        self.assertTrue(path.exists())
        self.assertTrue(self.manager.original_images_dir.is_dir())
        self.assertTrue(self.manager.processed_images_dir.is_dir())
        self.assertTrue(self.manager.exports_dir.is_dir())
        self.assertTrue(self.manager.backups_dir.is_dir())
        self.assertTrue((self.manager.storage_dir / "exam_documents").is_dir())

    def test_initialize_is_idempotent_and_does_not_overwrite(self) -> None:
        path = self.manager.initialize_database()
        with self.manager.connection() as conn:
            conn.execute("INSERT INTO Students (AcademicId, FullName) VALUES (?, ?)", ("S-001", "Student One"))
        before = path.stat().st_size
        self.manager.initialize_database()
        with self.manager.connection() as conn:
            count = conn.execute("SELECT COUNT(*) FROM Students").fetchone()[0]
        self.assertEqual(count, 1)
        self.assertGreaterEqual(path.stat().st_size, before)

    def test_existing_v1_database_gets_additive_exam_documents_migration(self) -> None:
        self.manager.initialize_database()
        with self.manager.connection() as conn:
            conn.execute("DROP INDEX IF EXISTS IX_ExamDocuments_ExamId")
            conn.execute("DROP TABLE IF EXISTS ExamDocuments")
            conn.execute("DELETE FROM SchemaMigrations WHERE Version=2")
        self.manager.initialize_database()
        with self.manager.connection() as conn:
            table = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ExamDocuments'").fetchone()
            version = conn.execute("SELECT MAX(Version) FROM SchemaMigrations").fetchone()[0]
        self.assertIsNotNone(table)
        self.assertEqual(version, 4)

    def test_existing_v2_database_gets_additive_course_catalog_migration(self) -> None:
        import re

        legacy_root = self.temp_root / "LegacyV2"
        legacy_schema_dir = legacy_root / "backend" / "app" / "database"
        legacy_schema_dir.mkdir(parents=True)
        schema_text = (Path(__file__).resolve().parents[1] / "app" / "database" / "schema.sql").read_text(encoding="utf-8")
        schema_text = re.sub(r"CREATE TABLE Courses \(.*?\n\);\n\n", "", schema_text, count=1, flags=re.S)
        schema_text = re.sub(r"CREATE TABLE CourseStudents \(.*?\n\);\n\n", "", schema_text, count=1, flags=re.S)
        schema_text = schema_text.replace("    CourseId INTEGER,\n", "")
        schema_text = schema_text.replace("    FOREIGN KEY (CourseId) REFERENCES Courses(CourseId) ON DELETE SET NULL\n", "")
        schema_text = schema_text.replace("    FOREIGN KEY (CreatedByUserId) REFERENCES Users(UserId) ON DELETE SET NULL,\n);", "    FOREIGN KEY (CreatedByUserId) REFERENCES Users(UserId) ON DELETE SET NULL\n);")
        schema_text = schema_text.replace("CREATE INDEX IX_Courses_CreatedByUserId ON Courses(CreatedByUserId);\n", "")
        schema_text = schema_text.replace("CREATE INDEX IX_Students_CreatedByUserId ON Students(CreatedByUserId);\n", "")
        schema_text = schema_text.replace("CREATE INDEX IX_CourseStudents_CourseId ON CourseStudents(CourseId);\n", "")
        schema_text = schema_text.replace("CREATE INDEX IX_CourseStudents_StudentId ON CourseStudents(StudentId);\n", "")
        schema_text = schema_text.replace("CREATE INDEX IX_Exams_CourseId ON Exams(CourseId);\n", "")
        schema_text = schema_text.replace("\nINSERT INTO SchemaMigrations (Version, Description)\nVALUES (3, 'Course catalog, course-student membership, and exam-course relationships.');\n", "")
        schema_text = schema_text.replace("\nINSERT INTO SchemaMigrations (Version, Description)\nVALUES (4, 'Student ownership tracking for per-teacher workspace isolation.');\n", "")
        (legacy_schema_dir / "schema.sql").write_text(schema_text, encoding="utf-8")

        legacy_manager = DatabaseManager(base_dir=legacy_root)
        legacy_manager.ensure_directories()
        import sqlite3
        legacy_conn = sqlite3.connect(legacy_manager.db_path)
        legacy_conn.executescript(schema_text)
        legacy_conn.execute("INSERT INTO Students(AcademicId, FullName) VALUES('LEG-1','Legacy Student')")
        legacy_conn.execute("INSERT INTO Exams(Title, SubjectName, TotalMarks) VALUES('Legacy Exam','Arabic',10)")
        legacy_conn.commit()
        legacy_conn.close()
        with legacy_manager.connection() as conn:
            before = conn.execute("SELECT MAX(Version) FROM SchemaMigrations").fetchone()[0]
        self.assertEqual(before, 2)

        legacy_manager.initialize_database()
        with legacy_manager.connection() as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            columns = {row[1] for row in conn.execute("PRAGMA table_info(Exams)")}
            student_columns = {row[1] for row in conn.execute("PRAGMA table_info(Students)")}
            version = conn.execute("SELECT MAX(Version) FROM SchemaMigrations").fetchone()[0]
            legacy_student = conn.execute("SELECT FullName FROM Students WHERE AcademicId='LEG-1'").fetchone()[0]
            legacy_exam = conn.execute("SELECT Title FROM Exams WHERE SubjectName='Arabic'").fetchone()[0]
        self.assertIn("Courses", tables)
        self.assertIn("CourseStudents", tables)
        self.assertIn("CourseId", columns)
        self.assertIn("CreatedByUserId", student_columns)
        self.assertEqual(version, 4)
        self.assertEqual(legacy_student, "Legacy Student")
        self.assertEqual(legacy_exam, "Legacy Exam")

    def test_foreign_keys_enabled_on_every_connection(self) -> None:
        self.manager.initialize_database()
        conn = self.manager.get_connection()
        try:
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        finally:
            conn.close()

    def test_backup_is_created_and_valid(self) -> None:
        self.manager.initialize_database()
        backup = self.manager.create_backup(notes="unit test")
        self.assertTrue(backup.is_file())
        self.manager._validate_database_file(backup)
        with self.manager.connection() as conn:
            row = conn.execute(
                "SELECT OperationType, Status FROM BackupHistory ORDER BY BackupId DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(tuple(row), ("BACKUP", "SUCCESS"))

    def test_restore_creates_safety_backup_and_history(self) -> None:
        self.manager.initialize_database()
        with self.manager.connection() as conn:
            conn.execute("INSERT INTO Students (AcademicId, FullName) VALUES (?, ?)", ("S-OLD", "Old Student"))
        backup = self.manager.create_backup(notes="before change")
        with self.manager.connection() as conn:
            conn.execute("DELETE FROM Students WHERE AcademicId = ?", ("S-OLD",))
            conn.execute("INSERT INTO Students (AcademicId, FullName) VALUES (?, ?)", ("S-NEW", "New Student"))

        self.manager.restore_backup(backup, notes="restore test")
        with self.manager.connection() as conn:
            ids = {row[0] for row in conn.execute("SELECT AcademicId FROM Students")}
            operations = [tuple(row) for row in conn.execute(
                "SELECT OperationType, Status FROM BackupHistory ORDER BY BackupId"
            )]
        self.assertIn("S-OLD", ids)
        self.assertNotIn("S-NEW", ids)
        self.assertIn(("RESTORE", "SUCCESS"), operations)
        self.assertIn(("BACKUP", "SUCCESS"), operations)

    def test_restore_rejects_invalid_database(self) -> None:
        self.manager.initialize_database()
        bad_file = self.temp_root / "not_a_madar_db.sqlite3"
        bad_file.write_text("not a sqlite database", encoding="utf-8")
        with self.assertRaises(Exception):
            self.manager.restore_backup(bad_file)


if __name__ == "__main__":
    unittest.main(verbosity=2)
