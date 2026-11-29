import { formatDate, formatNumber } from '../lib/format'
import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api'
import { Alert, Button, Card, Empty, Field, Loading, Modal, PageTitle } from '../components/common'

const emptyExam = { title: '', subject_name: '', course_id: '', exam_date: '', total_marks: '100' }

export default function Exams({ user, onOpenExam, notify }) {
  const [items, setItems] = useState([])
  const [courses, setCourses] = useState([])
  const [total, setTotal] = useState(0)
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [form, setForm] = useState(emptyExam)
  const [examFile, setExamFile] = useState(null)
  const [modelFile, setModelFile] = useState(null)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const result = await api(`/academic/exams?limit=100&search=${encodeURIComponent(query)}`)
      setItems(result.items || []); setTotal(result.total || 0)
    } catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [query])

  useEffect(() => { load() }, [load])
  useEffect(() => { api('/academic/courses?limit=500').then((result) => setCourses(result.items || [])).catch(() => setCourses([])) }, [])

  const create = async (event) => {
    event.preventDefault(); setSaving(true); setError('')
    try {
      const created = await api('/academic/exams', {
        method: 'POST',
        body: { ...form, course_id: form.course_id ? Number(form.course_id) : null, total_marks: Number(form.total_marks), exam_date: form.exam_date || null },
      })
      const uploadNotes = []
      for (const [docType, fileObj] of [['EXAM_PAPER', examFile], ['MODEL_ANSWER', modelFile]]) {
        if (!fileObj) continue
        const uploadForm = new FormData()
        uploadForm.append('exam_id', String(created.ExamId))
        uploadForm.append('document_type', docType)
        uploadForm.append('file', fileObj)
        try {
          await api('/uploads/exam-document', { method: 'POST', body: uploadForm })
          uploadNotes.push(docType === 'EXAM_PAPER' ? 'ورقة الاختبار' : 'نموذج الإجابة')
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
        notify(`تم إنشاء الاختبار ورفع (${uploadNotes.join(' و ')}) بنجاح.${extractedMsg}`, 'success')
      } else {
        notify('تم إنشاء الاختبار وحفظ بياناته.', 'success')
      }
      setModalOpen(false); setForm(emptyExam); setExamFile(null); setModelFile(null)
      await load()
      onOpenExam(created.ExamId)
    } catch (err) { setError(err.message) }
    finally { setSaving(false) }
  }

  return (
    <div className="page-stack">
      <PageTitle eyebrow="الإدارة الأكاديمية" title="الاختبارات" subtitle="إنشاء الاختبارات، رفع ورقة الاختبار ونموذج الإجابة، ربط الطلاب، والتصحيح الآلي."
        actions={user?.role_name !== 'Reviewer' ? <Button onClick={() => { setForm(emptyExam); setExamFile(null); setModelFile(null); setModalOpen(true) }}>＋ إنشاء اختبار</Button> : null} />
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      <Card>
        <div className="toolbar">
          <div className="search-field"><span>⌕</span><input value={search} onChange={(e) => setSearch(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && setQuery(search)} placeholder="ابحث باسم الاختبار أو المادة..." /></div>
          <Button variant="secondary" onClick={() => setQuery(search)}>بحث</Button>
          <span className="toolbar-count">{total} اختبار</span>
        </div>
        {loading ? <Loading /> : items.length ? (
          <div className="exam-grid">
            {items.map((exam) => (
              <button className="exam-card" key={exam.ExamId} onClick={() => onOpenExam(exam.ExamId)}>
                <div className="exam-card-top"><span className="exam-symbol">▤</span><span className="id-chip">#{exam.ExamId}</span></div>
                <h3>{exam.Title}</h3>
                <p>{exam.CourseName || exam.SubjectName}{user?.role_name !== 'Teacher' && exam.CreatedByFullName ? ` · ${exam.CreatedByFullName}` : ''}</p>
                <div className="exam-card-meta">
                  <span>◷ {formatDate(exam.ExamDate)}</span>
                  <span>الدرجة: {formatNumber(exam.TotalMarks)}</span>
                </div>
                <div className="exam-card-footer">
                  <span>{formatNumber(exam.QuestionCount)} أسئلة</span>
                  <span>{formatNumber(exam.EnrolledCount)} طلاب</span>
                  <span>{formatNumber(exam.SheetCount || 0)} أوراق</span>
                  <b>فتح التفاصيل ←</b>
                </div>
              </button>
            ))}
          </div>
        ) : <Empty title="لا توجد اختبارات" detail="أنشئ اختبارك الأول ثم ارفع ورقة الاختبار ونموذج الإجابة وسجّل الطلاب فيه." />}
      </Card>

      {modalOpen && (
        <Modal title="إنشاء اختبار جديد" subtitle="أدخل بيانات الاختبار ويمكنك رفع ورقة الاختبار ونموذج الإجابة مباشرة." onClose={() => setModalOpen(false)}>
          <form className="form-stack" onSubmit={create}>
            <Field label="اسم الاختبار"><input required minLength="2" maxLength="200" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="مثال: اختبار نهاية الفصل" /></Field>
            <Field label="المقرر الدراسي" hint="ربط الاختبار بمقرر يضيف طلاب المقرر تلقائياً إلى قائمة الاختبار.">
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
              <Field label="تاريخ الاختبار"><input type="date" value={form.exam_date} onChange={(e) => setForm({ ...form, exam_date: e.target.value })} /></Field>
              <Field label="الدرجة الكلية"><input required type="number" min="0.01" step="0.25" value={form.total_marks} onChange={(e) => setForm({ ...form, total_marks: e.target.value })} /></Field>
            </div>
            <div className="form-row">
              <Field label="ورقة الاختبار (اختياري)" hint="PDF, DOCX, TXT أو صورة">
                <input type="file" accept=".pdf,.docx,.txt,image/*" onChange={(e) => setExamFile(e.target.files?.[0] || null)} />
              </Field>
              <Field label="نموذج الإجابة (اختياري)" hint="PDF, DOCX, TXT أو صورة">
                <input type="file" accept=".pdf,.docx,.txt,image/*" onChange={(e) => setModelFile(e.target.files?.[0] || null)} />
              </Field>
            </div>
            <div className="form-actions"><Button type="button" variant="secondary" onClick={() => setModalOpen(false)}>إلغاء</Button><Button type="submit" disabled={saving}>{saving ? 'جارٍ الإنشاء...' : 'إنشاء الاختبار'}</Button></div>
          </form>
        </Modal>
      )}
    </div>
  )
}
