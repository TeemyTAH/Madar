# Madar — Initial integrated academic workflow

## Accounts and access

1. Open `http://127.0.0.1:5173/`.
2. Use one of the three entry modes: **مسؤول النظام** (an existing Admin account), **مستخدم سابق** (an existing account), or **مستخدم جديد** (self-registration). Public registration always creates a `Teacher` account; it never accepts a client-supplied role. First-admin setup appears only while the database has no administrator.
3. Admin manages users and performs final score approval. Teachers create courses, students, exams, questions, upload papers, review text and proposed scores. Reviewers have read-only access to academic records and reports.

## Courses, students, and exams

1. Open **المقررات** and create a course with a unique code, name, academic year, and semester.
2. Open the course and select **ربط طلاب** to associate existing student records with that course. Students remain in the central Students table; `CourseStudents` records course membership.
3. When a course is linked to a new exam, all current course members are automatically enrolled in that exam. Adding a student to a course later also enrolls that student in all exams already linked to the course. Historical exam registrations and submissions are retained if course membership is removed.
4. Open **الاختبارات** → **إنشاء اختبار**. Choose the course, title, date, and total marks. A course-linked exam inherits the course name as its subject. Standalone exams remain supported for compatibility.

## Questions and model answer

1. In the exam workspace, add questions manually in **الأسئلة**. Supported types include multiple choice, true/false, fill-in, short answer, essay, and assignment.
2. Configure the correct choice, accepted answer variants, or essay model answer and Rubric criteria. Rubric marks must add up to the question's maximum marks.
3. In **ملفات الاختبار**, upload the original exam paper and the model-answer reference as PDF, DOCX, or supported image. The model-answer attachment is stored as a reference; it is not automatically converted into structured question keys.

## Student answer capture, review, and export

1. Open **تسجيل الطلاب** to review course members already enrolled in the exam and add any extra students if needed.
2. Open **أوراق الإجابة**. The student selector displays names from the database enrollment records. Select the student, then upload multiple images, capture an image using the mobile rear camera, or upload a multi-page PDF packet.
3. Open the answer sheet, inspect its original/processed pages, map answer regions, run HTR, and correct extracted text. Run grading suggestions and review them; AI suggestions are not final grades.
4. The teacher reviews and adjusts grades. Admin performs final approval. Open **النتائج** and download Excel or CSV. Final totals are exposed only after all configured question scores have been approved.

## Compatibility and data safety

- Course catalog support is added as additive schema migration v3. Existing users, students, exams, answer sheets, AI runs, review history, and exports are preserved.
- Existing exams without a `CourseId` remain valid and can continue to enroll students directly.
- Course archive hides a course from the active catalog without deleting linked exams or academic history.
