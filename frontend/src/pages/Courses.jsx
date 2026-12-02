import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api'
import { formatDate, formatNumber } from '../lib/format'
import { Alert, Button, Card, Empty, Field, Loading, Modal, PageTitle } from '../components/common'

const ACADEMIC_YEARS = [
  '2024 / 2025',
  '2025 / 2026',
  '2026 / 2027',
  '2027 / 2028',
  '2028 / 2029',
  '2029 / 2030',
]

const SEMESTERS = [
  'الفصل الأول',
  'الفصل الثاني',
  'الفصل الثالث',
  'الفصل الصيفي',
]

const blankCourse = { course_code: '', course_name: '', description: '', academic_year: '2026 / 2027', semester: 'الفصل الأول' }

export default function Courses({ user, notify, onOpenExam }) {
  const [courses, setCourses] = useState([])
  const [students, setStudents] = useState([])
  const [selectedCourse, setSelectedCourse] = useState(null)
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [courseModal, setCourseModal] = useState(false)
  const [studentModal, setStudentModal] = useState(false)
  const [editing, setEditing] = useState(false)
  const [form, setForm] = useState(blankCourse)
  const [studentSearch, setStudentSearch] = useState('')
  const [selectedStudentIds, setSelectedStudentIds] = useState([])
  const [saving, setSaving] = useState(false)

  const selectedCourseId = selectedCourse?.CourseId

  const loadCourses = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const result = await api(`/academic/courses?limit=200&search=${encodeURIComponent(query)}`)
      setCourses(result.items || [])
      if (selectedCourseId) {
        const updated = await api(`/academic/courses/${selectedCourseId}`)
        setSelectedCourse(updated)
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [query, selectedCourseId])

  useEffect(() => { loadCourses() }, [loadCourses])

  const openCourse = async (courseId) => {
    setError('')
    try {
      setSelectedCourse(await api(`/academic/courses/${courseId}`))
    } catch (err) {
      setError(err.message)
    }
  }

  const startCreate = () => {
    setEditing(false)
    setForm(blankCourse)
    setCourseModal(true)
  }

  const startEdit = () => {
    if (!selectedCourse) return
    setEditing(true)
    setForm({
      course_code: selectedCourse.CourseCode || '',
      course_name: selectedCourse.CourseName || '',
      description: selectedCourse.Description || '',
      academic_year: selectedCourse.AcademicYear || '',
      semester: selectedCourse.Semester || '',
    })
    setCourseModal(true)
  }

  const saveCourse = async (event) => {
    event.preventDefault()
    setSaving(true)
    setError('')
    try {
      const payload = Object.fromEntries(Object.entries(form).map(([key, value]) => [key, value.trim() || null]))
      let saved
      if (editing && selectedCourse) {
        saved = await api(`/academic/courses/${selectedCourse.CourseId}`, { method: 'PATCH', body: payload })
        notify('تم تحديث بيانات المقرر.', 'success')
      } else {
        saved = await api('/academic/courses', { method: 'POST', body: payload })
        notify('تم إنشاء المقرر بنجاح.', 'success')
      }
      setCourseModal(false)
      setSelectedCourse(saved)
      await loadCourses()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const openStudentModal = async () => {
    if (!selectedCourse) return
    setSaving(true)
    setError('')
    try {
      const result = await api('/academic/students?limit=500')
      setStudents(result.items || [])
      setSelectedStudentIds([])
      setStudentSearch('')
      setStudentModal(true)
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const currentMemberIds = useMemo(
    () => new Set((selectedCourse?.students || []).map((student) => Number(student.StudentId))),
    [selectedCourse],
  )
  const availableStudents = students.filter((student) =>
    !currentMemberIds.has(Number(student.StudentId)) &&
    `${student.FullName} ${student.AcademicId}`.toLowerCase().includes(studentSearch.toLowerCase()),
  )

  const addStudents = async (event) => {
    event.preventDefault()
    if (!selectedCourse || !selectedStudentIds.length) return
    setSaving(true)
    setError('')
    try {
      const result = await api(`/academic/courses/${selectedCourse.CourseId}/students`, {
        method: 'POST',
        body: { student_ids: selectedStudentIds },
      })
      notify(`تم ربط ${result.added_count} طالب بالمقرر، وتسجيلهم تلقائياً في اختباراته المرتبطة.`, 'success')
      setStudentModal(false)
      await openCourse(selectedCourse.CourseId)
      await loadCourses()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const removeStudent = async (student) => {
    if (!selectedCourse) return
    if (!window.confirm(`إزالة ${student.FullName} من المقرر؟ ستبقى تسجيلاته ودرجاته في الاختبارات السابقة محفوظة.`)) return
    try {
      await api(`/academic/courses/${selectedCourse.CourseId}/students/${student.StudentId}`, { method: 'DELETE' })
      notify('تمت إزالة الطالب من المقرر مع الاحتفاظ بالسجل الامتحاني.', 'success')
      await openCourse(selectedCourse.CourseId)
      await loadCourses()
    } catch (err) {
      setError(err.message)
    }
  }

  const archiveCourse = async () => {
    if (!selectedCourse) return
    if (!window.confirm(`أرشفة المقرر ${selectedCourse.CourseName}؟ لن يظهر ضمن المقررات النشطة، وستبقى بياناته واختباراته محفوظة.`)) return
    try {
      await api(`/academic/courses/${selectedCourse.CourseId}`, { method: 'PATCH', body: { is_active: false } })
      notify('تمت أرشفة المقرر.', 'success')
      setSelectedCourse(null)
      const refreshed = await api(`/academic/courses?limit=200&search=${encodeURIComponent(query)}`)
      setCourses(refreshed.items || [])
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <div className="page-stack">
      <PageTitle
        eyebrow="الإدارة الأكاديمية"
        title="المقررات الدراسية"
        subtitle="نظّم المقررات والطلاب والاختبارات في سجل أكاديمي واحد. إضافة الطالب إلى المقرر تربطه تلقائياً باختباراته الجديدة."
        actions={user.role_name !== 'Reviewer' ? <Button onClick={startCreate}>＋ إنشاء مقرر</Button> : null}
      />
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      <Card>
        <div className="toolbar">
          <div className="search-field"><span>⌕</span><input value={search} onChange={(event) => setSearch(event.target.value)} onKeyDown={(event) => event.key === 'Enter' && setQuery(search)} placeholder="ابحث برمز المقرر أو اسمه أو العام الدراسي..." /></div>
          <Button variant="secondary" onClick={() => setQuery(search)}>بحث</Button>
          <span className="toolbar-count">{courses.length} مقرر</span>
        </div>
        {loading ? <Loading /> : courses.length ? (
          <div className="course-grid">
            {courses.map((course) => (
              <button key={course.CourseId} className={`course-card ${selectedCourse?.CourseId === course.CourseId ? 'course-card-active' : ''}`} onClick={() => openCourse(course.CourseId)}>
                <div className="course-card-top"><span className="course-symbol">▦</span><span className="id-chip">{course.CourseCode}</span></div>
                <h3>{course.CourseName}</h3>
                <p>{[course.AcademicYear, course.Semester, user.role_name !== 'Teacher' && course.CreatedByFullName ? `المنشئ: ${course.CreatedByFullName}` : null].filter(Boolean).join(' · ') || 'مقرر دراسي'}</p>
                <div className="course-card-stats"><span>{formatNumber(course.StudentCount)} طالب</span><span>{formatNumber(course.ExamCount)} اختبار</span></div>
                <strong className="course-card-open">عرض المقرر ←</strong>
              </button>
            ))}
          </div>
        ) : <Empty title="لا توجد مقررات مسجلة" detail="أنشئ المقرر أولاً، ثم اربط به الطلاب وأنشئ اختباراته." />}
      </Card>

      {selectedCourse && (
        <div className="page-stack compact-stack">
          <Card
            title={`${selectedCourse.CourseName} · ${selectedCourse.CourseCode}`}
            subtitle={[selectedCourse.AcademicYear, selectedCourse.Semester, selectedCourse.Description].filter(Boolean).join(' — ')}
            action={<div className="inline-actions">{user.role_name !== 'Reviewer' && <><Button size="sm" variant="secondary" onClick={startEdit}>تعديل المقرر</Button><Button size="sm" variant="ghost" onClick={archiveCourse}>أرشفة</Button></>}</div>}
          >
            <div className="stats-grid stats-grid-compact">
              <div className="mini-stat"><span>الطلاب المسجلون</span><strong>{formatNumber(selectedCourse.StudentCount)}</strong></div>
              <div className="mini-stat"><span>الاختبارات المرتبطة</span><strong>{formatNumber(selectedCourse.ExamCount)}</strong></div>
              <div className="mini-stat"><span>حالة المقرر</span><strong>{selectedCourse.IsActive ? 'نشط' : 'مؤرشف'}</strong></div>
            </div>
          </Card>
          <div className="course-detail-grid">
            <Card title="طلاب المقرر" subtitle="هذه القائمة هي مصدر أسماء الطلاب عند رفع إجابات الاختبارات." action={user.role_name !== 'Reviewer' ? <Button size="sm" onClick={openStudentModal}>＋ ربط طلاب</Button> : null}>
              {selectedCourse.students?.length ? <div className="enrolled-list">{selectedCourse.students.map((student) => (
                <div className="enrolled-item" key={student.StudentId}>
                  <span className="avatar-small">{student.FullName?.trim()?.charAt(0) || 'ط'}</span>
                  <span className="enrolled-name"><strong>{student.FullName}</strong><small>{student.AcademicId}</small></span>
                  {user.role_name !== 'Reviewer' && <Button size="sm" variant="danger-ghost" onClick={() => removeStudent(student)}>إزالة</Button>}
                </div>
              ))}</div> : <Empty title="لا يوجد طلاب في هذا المقرر" detail="اربط الطلاب من قاعدة البيانات ليظهروا تلقائياً عند تجهيز الاختبارات." />}
            </Card>
            <Card title="اختبارات المقرر" subtitle="كل اختبار مرتبط بهذا المقرر يظهر هنا.">
              {selectedCourse.exams?.length ? <div className="course-exam-list">{selectedCourse.exams.map((exam) => (
                <div className="course-exam-item" key={exam.ExamId}>
                  <div><strong>{exam.Title}</strong><small>{formatDate(exam.ExamDate)} · {formatNumber(exam.TotalMarks)} درجة · {formatNumber(exam.EnrolledCount)} طالب</small></div>
                  <Button size="sm" onClick={() => onOpenExam(exam.ExamId)}>فتح الاختبار ←</Button>
                </div>
              ))}</div> : <Empty title="لا توجد اختبارات" detail="أنشئ اختباراً من قسم الاختبارات واربطه بهذا المقرر." />}
            </Card>
          </div>
        </div>
      )}

      {courseModal && (
        <Modal title={editing ? 'تعديل بيانات المقرر' : 'إنشاء مقرر جديد'} subtitle="يُستخدم رمز المقرر لتمييزه وربط الطلاب والاختبارات به." onClose={() => setCourseModal(false)}>
          <form className="form-stack" onSubmit={saveCourse}>
            <div className="form-row">
              <Field label="رمز المقرر"><input required minLength="2" maxLength="40" value={form.course_code} onChange={(event) => setForm({ ...form, course_code: event.target.value })} placeholder="مثال: CS101" /></Field>
              <Field label="اسم المقرر"><input required minLength="2" maxLength="200" value={form.course_name} onChange={(event) => setForm({ ...form, course_name: event.target.value })} placeholder="مثال: مهارات اللغة العربية" /></Field>
            </div>
            <div className="form-row">
              <Field label="العام الدراسي">
                <select value={form.academic_year} onChange={(event) => setForm({ ...form, academic_year: event.target.value })}>
                  <option value="">اختر العام الدراسي</option>
                  {form.academic_year && !ACADEMIC_YEARS.includes(form.academic_year) && (
                    <option value={form.academic_year}>{form.academic_year}</option>
                  )}
                  {ACADEMIC_YEARS.map((yr) => <option key={yr} value={yr}>{yr}</option>)}
                </select>
              </Field>
              <Field label="الفصل الدراسي">
                <select value={form.semester} onChange={(event) => setForm({ ...form, semester: event.target.value })}>
                  <option value="">اختر الفصل الدراسي</option>
                  {form.semester && !SEMESTERS.includes(form.semester) && (
                    <option value={form.semester}>{form.semester}</option>
                  )}
                  {SEMESTERS.map((sem) => <option key={sem} value={sem}>{sem}</option>)}
                </select>
              </Field>
            </div>
            <Field label="وصف المقرر"><textarea rows="3" value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} placeholder="وصف مختصر للمقرر (اختياري)" /></Field>
            <div className="form-actions"><Button type="button" variant="secondary" onClick={() => setCourseModal(false)}>إلغاء</Button><Button type="submit" disabled={saving}>{saving ? 'جارٍ الحفظ...' : 'حفظ المقرر'}</Button></div>
          </form>
        </Modal>
      )}

      {studentModal && selectedCourse && (
        <Modal title={`ربط الطلاب بمقرر ${selectedCourse.CourseName}`} subtitle="اختر الطلاب من قاعدة بيانات مدار. ستتم إضافتهم تلقائياً إلى الاختبارات المرتبطة بهذا المقرر." onClose={() => setStudentModal(false)} wide>
          <form className="form-stack" onSubmit={addStudents}>
            <div className="search-field search-field-full"><span>⌕</span><input value={studentSearch} onChange={(event) => setStudentSearch(event.target.value)} placeholder="ابحث باسم الطالب أو رقمه الأكاديمي..." /></div>
            <div className="select-list course-student-picker">
              {availableStudents.length ? availableStudents.map((student) => (
                <label className="select-list-item" key={student.StudentId}>
                  <input type="checkbox" checked={selectedStudentIds.includes(student.StudentId)} onChange={(event) => setSelectedStudentIds((current) => event.target.checked ? [...current, student.StudentId] : current.filter((id) => id !== student.StudentId))} />
                  <span><strong>{student.FullName}</strong><small>{student.AcademicId}</small></span>
                </label>
              )) : <Empty title="لا يوجد طلاب متاحون" detail="أضف الطلاب من صفحة الطلاب أولاً أو غيّر البحث." />}
            </div>
            <div className="form-actions"><span className="toolbar-count">{selectedStudentIds.length} طالب محدد</span><Button type="button" variant="secondary" onClick={() => setStudentModal(false)}>إلغاء</Button><Button type="submit" disabled={saving || !selectedStudentIds.length}>{saving ? 'جارٍ الربط...' : 'ربط الطلاب بالمقرر'}</Button></div>
          </form>
        </Modal>
      )}
    </div>
  )
}
