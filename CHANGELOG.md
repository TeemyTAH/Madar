# Changelog

## 1.2.0 — Phase 5 Academic Management

- Added PBKDF2 password hashing, HMAC Bearer tokens, first-admin bootstrap, login, and admin-only user creation.
- Added authentication middleware for all versioned API routes and documented Bearer security in OpenAPI.
- Added student, exam, question, enrollment, answer-sheet, and gradebook APIs.
- Added objective/accepted-answer/rubric question configuration validation.
- Added teacher response editing and score adjustment, plus admin final-score approval.
- Added audit logging for academic mutations and grade decisions.
- Answer-sheet creation and uploads now initialize per-question answer rows; newly added questions backfill existing sheets.
- Added Phase 5 integration and authorization tests.
- Verification: 53 pytest tests passed.

## 1.1.0 — Phases 2–4

- Added Arabic HTR inference, page segmentation, and processing-run persistence.
- Added deterministic objective grading and a review-only rubric evidence baseline.
- Added upload, HTR, answer-region, and grading API routes.


## 1.3.0 — Phase 6: Reports and Analytics

- Added authenticated reporting endpoints for institution overview, exam analytics, question difficulty, student transcripts, teacher activity reports, and gradebooks.
- Added Excel exports with Gradebook, Question Analysis, Summary, and Score Distribution worksheets.
- Added UTF-8 BOM CSV exports for Arabic compatibility.
- Enforced final-approval-only totals and per-question export values; provisional scores are excluded.
- Added audit events for successful gradebook exports.
- Added reporting regression tests for analytics, pending/final separation, teacher self-access, exports, formula-injection protection, API authentication, and empty exams.
- Kept the teacher-facing interface (Phase 7) and final end-to-end integration/release validation (Phase 8) pending by design.


## 1.4.0 — Phases 7–8: Arabic RTL UI and API integration

- Replaced the default React/Vite starter screen with the Madar Arabic RTL workspace.
- Added session-based login and first-admin bootstrap UI, with role-aware Admin/Teacher/Reviewer navigation.
- Connected dashboard, student and exam management, question setup, student enrollment, answer-page uploads, answer-sheet review, grading, final approval, reporting, and Excel/CSV downloads to the existing API.
- Added a crop/region selector that saves normalized answer regions and calls answer-level HTR.
- Added authenticated answer-sheet page listing without exposing filesystem paths.
- Added authenticated original/processed answer-image delivery constrained to the expected Madar image directories.
- Added frontend development proxy, setup documentation, and a PowerShell lint/build verification script.
- Added API integration tests for page listing, protected image delivery, and storage path traversal protection.
- Verification: 63 backend pytest tests passed. Frontend npm/lint/build verification is pending on the target Windows machine.


## 1.5.0 — Integrated teacher workflow

- Added safe public Teacher self-registration and bootstrap-status endpoint.
- Added exam-paper and model-answer reference document uploads, listing, and downloads.
- Added additive SQLite migration for `ExamDocuments` and isolated document storage.
- Added multi-image and mobile-camera answer uploads plus multi-page PDF answer packet rendering.
- Extended exam creation to accept an optional exam-paper file.
- Added the exam files tab and documented structured per-question answer-key setup.
- Preserved existing Excel/CSV grade exports and approval safeguards.


## 1.6.0 — Course catalog and integrated academic workflow

- Added additive SQLite schema migration v3: Courses, CourseStudents, and nullable Exams.CourseId; existing exam and student records are preserved.
- Added authenticated course CRUD, course-student membership, course detail, and course archive endpoints with audit logging.
- Linked exams to courses and automatically enrolled current course members when an exam is created; students added later to a course are also enrolled in its linked exams.
- Added the Arabic RTL Courses workspace with course cards, course metadata, student membership management, linked exam list, and archive action.
- Updated exam creation to select a course and display its course name; answer-sheet enrollment selection now uses the selected course's database student list.
- Added course count and course labels to the dashboard overview.
- Added explicit Admin sign-in, existing-user sign-in, and new-user registration entry modes. Public registration remains Teacher-only.
- Preserved existing exam document attachments, manual structured question keys, model-answer reference upload, multiple image/camera/PDF answer upload, HTR, human review, Admin approval, and Excel/CSV exports.
- Verification: 70 backend tests passed; all 13 JavaScript/JSX source files passed syntax parsing. Frontend npm lint/build remains to be run on the target Windows machine because the package registry was unavailable in this environment.
