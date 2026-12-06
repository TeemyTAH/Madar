import { formatDate, formatNumber } from '../lib/format'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api'
import { Alert, Button, Card, DateSelect, Empty, Field, Loading, Modal, PageTitle } from '../components/common'

const emptyExam = { title: '', subject_name: '', course_id: '', exam_date: '', total_marks: '100' }

function getExamReadiness(exam) {
  const hasQuestions = (exam.QuestionCount || 0) > 0
  const hasStudents = (exam.EnrolledCount || 0) > 0
  if (hasQuestions && hasStudents) return { key: 'ready', label: 'جاهز للتصحيح', tone: 'ready' }
  if (!hasQuestions) return { key: 'needs_questions', label: 'يحتاج أسئلة', tone: 'warn' }
  return { key: 'needs_students', label: 'يحتاج طلاباً', tone: 'muted' }
}

export default function Exams({ user, onOpenExam, notify }) {
  const [items, setItems] = useState([])
  const [courses, setCourses] = useState([])
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [courseFilter, setCourseFilter] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [form, setForm] = useState(emptyExam)
  const [examFiles, setExamFiles] = useState([])
  const [modelFiles, setModelFiles] = useState([])
  const [saving, setSaving] = useState(false)

  const sortFilesNaturally = (list) => [...list].sort((a, b) => a.name.localeCompare(b.name, 'ar', { numeric: true, sensitivity: 'base' }))
  const appendFiles = (setter, fileList) => {
    const incoming = Array.from(fileList || [])
    if (!incoming.length) return
    setter((current) => sortFilesNaturally([...current, ...incoming]))
  }

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const result = await api(`/academic/exams?limit=100&search=${encodeURIComponent(query)}`)
      setItems(result.items || [])
    } catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [query])

  useEffect(() => { load() }, [load])
  useEffect(() => { api('/academic/courses?limit=500').then((result) => setCourses(result.items || [])).catch(() => setCourses([])) }, [])

  const counts = useMemo(() => {
    let ready = 0
    let needsQuestions = 0
    let needsStudents = 0
    for (const exam of items) {
      const state = getExamReadiness(exam).key
      if (state === 'ready') ready += 1
      else if (state === 'needs_questions') needsQuestions += 1
      else needsStudents += 1
    }
    return { all: items.length, ready, needsQuestions, needsStudents }
  }, [items])

  const visibleItems = useMemo(() => items.filter((exam) => {
    if (courseFilter && String(exam.CourseId || '') !== courseFilter) return false
    const readiness = getExamReadiness(exam).key
    if (statusFilter !== 'all' && readiness !== statusFilter) return false
    if (search.trim() && search.trim() !== query.trim()) {
      const hay = `${exam.Title} ${exam.SubjectName} ${exam.CourseName || ''}`.toLowerCase()
      if (!hay.includes(search.trim().toLowerCase())) return false
    }
    return true
  }), [items, courseFilter, statusFilter, search, query])

  const create = async (event) => {
    event.preventDefault(); setSaving(true); setError('')
    try {
      const created = await api('/academic/exams', {
        method: 'POST',
        body: { ...form, course_id: form.course_id ? Number(form.course_id) : null, total_marks: Number(form.total_marks), exam_date: form.exam_date || null },
      })
      const uploadNotes = []
      for (const [docType, fileList] of [['EXAM_PAPER', examFiles], ['MODEL_ANSWER', modelFiles]]) {
        if (!fileList.length) continue
        const uploadForm = new FormData()
        uploadForm.append('exam_id', String(created.ExamId))
        uploadForm.append('document_type', docType)
        for (const f of fileList) uploadForm.append('files', f)
        try {
          await api('/uploads/exam-documents', { method: 'POST', body: uploadForm })
          const label = docType === 'EXAM_PAPER' ? 'ورقة الاختبار' : 'نموذج الإجابة'
          uploadNotes.push(fileList.length > 1 ? `${label} (${fileList.length} ملفات)` : label)
        } catch (uploadError) {
          notify(`تم إنشاء الاختبار، لكن تعذر رفع ${docType === 'EXAM_PAPER' ? 'ورقة الاختبار' : 'نموذج الإجابة'}: ${uploadError.message}`, 'warning')
        }
      }
      if (uploadNotes.length) {
        let extractedMsg = ''
        try {
          const extracted = await api(`/uploads/exams/${created.ExamId}/extract-questions`, { method: 'POST' })
          if (extracted?.questions?.length) {
            const saved = await api(`/academic/exams/${created.ExamId}/questions/bulk`, {
              method: 'POST',
              body: { questions: extracted.questions },
            })
            extractedMsg = ` وتم استخراج وحفظ ${saved.created_count} سؤال ومفتاح الإجابة تلقائياً.`
          }
        } catch {
          extractedMsg = ' يمكنك استخراج الأسئلة من تبويب «ملفات الاختبار ونموذج الإجابة».'
        }
        notify(`✓ تم إنشاء الاختبار ورفع (${uploadNotes.join(' و ')}) بنجاح.${extractedMsg}`, 'success')
      } else {
        notify('✓ تم إنشاء الاختبار وحفظ بياناته بنجاح.', 'success')
      }
      setModalOpen(false); setForm(emptyExam); setExamFiles([]); setModelFiles([])
      await load()
      onOpenExam(created.ExamId)
    } catch (err) { setError(err.message) }
    finally { setSaving(false) }
  }

  return (
    <div className="page-stack">
      <PageTitle
        eyebrow="الإدارة الأكاديمية"
        title="الاختبارات"
        subtitle="إدارة الاختبارات، متابعة جاهزية الأسئلة والطلاب، وفتح مساحة التصحيح لكل اختبار."
        actions={user?.role_name !== 'Reviewer' ? (
          <Button onClick={() => { setForm(emptyExam); setExamFiles([]); setModelFiles([]); setModalOpen(true) }}>＋ إنشاء اختبار</Button>
        ) : null}
      />
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}

      <Card>
        <div className="filter-toolbar">
          <div className="search-field">
            <span>⌕</span>
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && setQuery(search)}
              placeholder="ابحث باسم الاختبار أو المادة..."
            />
          </div>
          {courses.length > 0 && (
            <select className="filter-select" value={courseFilter} onChange={(e) => setCourseFilter(e.target.value)}>
              <option value="">كل المقررات</option>
              {courses.map((course) => (
                <option key={course.CourseId} value={course.CourseId}>{course.CourseCode} — {course.CourseName}</option>
              ))}
            </select>
          )}
          <div className="filter-pills">
            {[
              ['all', `الكل (${counts.all})`],
              ['ready', `جاهز للتصحيح (${counts.ready})`],
              ['needs_questions', `يحتاج أسئلة (${counts.needsQuestions})`],
              ['needs_students', `يحتاج طلاباً (${counts.needsStudents})`],
            ].map(([id, label]) => (
              <button key={id} type="button" className={`filter-pill ${statusFilter === id ? 'active' : ''}`} onClick={() => setStatusFilter(id)}>
                {label}
              </button>
            ))}
          </div>
        </div>

        {loading ? <Loading /> : visibleItems.length ? (
          <div className="exam-grid">
            {visibleItems.map((exam) => {
              const readiness = getExamReadiness(exam)
              return (
                <button className="exam-card" key={exam.ExamId} onClick={() => onOpenExam(exam.ExamId)}>
                  <div className="exam-card-top">
                    <span className="exam-symbol">▤</span>
                    <span className={`exam-status-chip exam-status-${readiness.tone}`}>{readiness.label}</span>
                  </div>
                  <h3>{exam.Title}</h3>
                  <p>{exam.CourseName || exam.SubjectName}{user?.role_name !== 'Teacher' && exam.CreatedByFullName ? ` · ${exam.CreatedByFullName}` : ''}</p>
                  <div className="exam-card-meta">
                    <span>◷ {formatDate(exam.ExamDate)}</span>
                    <span>الدرجة: {formatNumber(exam.TotalMarks)}</span>
                  </div>
                  <div className="exam-card-footer">
                    <span>{formatNumber(exam.QuestionCount)} سؤال</span>
                    <span>{formatNumber(exam.EnrolledCount)} طالب</span>
                    <span>{formatNumber(exam.SheetCount || 0)} ورقة</span>
                    <b>فتح ←</b>
                  </div>
                </button>
              )
            })}
          </div>
        ) : (
          <Empty
            title={items.length ? 'لا توجد اختبارات مطابقة للفلتر' : 'لا توجد اختبارات بعد'}
            detail={items.length ? 'جرّب مسح البحث أو اختيار «الكل» لعرض جميع الاختبارات.' : 'أنشئ اختبارك الأول ثم ارفع ورقة الاختبار ونموذج الإجابة وسجّل الطلاب فيه.'}
            action={items.length ? <Button variant="secondary" onClick={() => { setSearch(''); setQuery(''); setStatusFilter('all'); setCourseFilter('') }}>عرض الكل</Button> : null}
          />
        )}
      </Card>

      {modalOpen && (
        <Modal title="إنشاء اختبار جديد" subtitle="أدخل البيانات الأساسية، ويمكنك إرفاق ورقة الاختبار ونموذج الإجابة الآن أو لاحقاً." onClose={() => setModalOpen(false)}>
          <form className="form-stack" onSubmit={create}>
            <div className="modal-section-title">1. البيانات الأساسية</div>
            <Field label="اسم الاختبار"><input required minLength="2" maxLength="200" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="مثال: اختبار منتصف الفصل" /></Field>
            <Field label="المقرر الدراسي" hint="ربط الاختبار بمقرر يضيف طلاب المقرر تلقائياً إلى الاختبار.">
              <select value={form.course_id} onChange={(e) => {
                const course = courses.find((item) => String(item.CourseId) === e.target.value)
                setForm({ ...form, course_id: e.target.value, subject_name: course?.CourseName || '' })
              }}>
                <option value="">بدون ربط بمقرر (اختبار مستقل)</option>
                {courses.map((course) => <option key={course.CourseId} value={course.CourseId}>{course.CourseCode} — {course.CourseName}</option>)}
              </select>
            </Field>
            <Field label="المادة / اسم المقرر"><input required minLength="2" maxLength="200" readOnly={Boolean(form.course_id)} value={form.subject_name} onChange={(e) => setForm({ ...form, subject_name: e.target.value })} placeholder="مثال: اللغة العربية" /></Field>
            <div className="form-row">
              <Field label="تاريخ الاختبار"><DateSelect value={form.exam_date} onChange={(val) => setForm({ ...form, exam_date: val })} /></Field>
              <Field label="الدرجة الكلية"><input required type="number" min="0.01" step="any" value={form.total_marks} onChange={(e) => setForm({ ...form, total_marks: e.target.value })} placeholder="مثال: 40 أو 100" /></Field>
            </div>

            <div className="modal-section-title">2. مرفقات الاختبار (اختياري)</div>
            <div className="form-row">
              <Field label="ورقة الاختبار" hint="PDF, DOCX, TXT أو عدة صور">
                <input type="file" accept=".pdf,.docx,.txt,image/*" multiple onChange={(e) => { appendFiles(setExamFiles, e.target.files); e.target.value = '' }} />
                {examFiles.length > 0 && (
                  <div className="file-chip-list">
                    {examFiles.map((f, idx) => (
                      <span className="file-chip" key={`${f.name}-${idx}`}>
                        {f.name}
                        <button type="button" onClick={() => setExamFiles((cur) => cur.filter((_, i) => i !== idx))}>×</button>
                      </span>
                    ))}
                  </div>
                )}
              </Field>
              <Field label="نموذج الإجابة" hint="PDF, DOCX, TXT أو عدة صور">
                <input type="file" accept=".pdf,.docx,.txt,image/*" multiple onChange={(e) => { appendFiles(setModelFiles, e.target.files); e.target.value = '' }} />
                {modelFiles.length > 0 && (
                  <div className="file-chip-list">
                    {modelFiles.map((f, idx) => (
                      <span className="file-chip" key={`${f.name}-${idx}`}>
                        {f.name}
                        <button type="button" onClick={() => setModelFiles((cur) => cur.filter((_, i) => i !== idx))}>×</button>
                      </span>
                    ))}
                  </div>
                )}
              </Field>
            </div>
            <div className="form-actions">
              <Button type="button" variant="secondary" onClick={() => setModalOpen(false)}>إلغاء</Button>
              <Button type="submit" disabled={saving}>{saving ? 'جارٍ الإنشاء والحفظ...' : 'إنشاء وحفظ الاختبار'}</Button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  )
}
