import { formatDate, formatNumber } from '../lib/format'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, downloadFile } from '../lib/api'
import { Alert, Button, Card, Empty, Field, Loading, Modal, Status } from '../components/common'
import SheetReview from './SheetReview'

const typeLabels = {
  MULTIPLE_CHOICE: 'اختيار من متعدد',
  TRUE_FALSE: 'صح أو خطأ',
  FILL_BLANK: 'أكمل الفراغ',
  SHORT_ANSWER: 'إجابة قصيرة',
  ESSAY: 'مقالي',
  ASSIGNMENT: 'واجب',
}

const initialQuestion = {
  question_number: 1,
  question_type: 'MULTIPLE_CHOICE',
  question_text: '',
  model_answer: '',
  max_marks: '1',
}

function defaultOptionsForType(type) {
  if (type === 'TRUE_FALSE') {
    return [
      { choice_label: 'أ', choice_text: 'صح', is_correct: true },
      { choice_label: 'ب', choice_text: 'خطأ', is_correct: false },
    ]
  }
  return [
    { choice_label: 'A', choice_text: '', is_correct: true },
    { choice_label: 'B', choice_text: '', is_correct: false },
    { choice_label: 'C', choice_text: '', is_correct: false },
    { choice_label: 'D', choice_text: '', is_correct: false },
  ]
}

function questionKeyPreview(question) {
  if (['MULTIPLE_CHOICE', 'TRUE_FALSE'].includes(question.QuestionType)) {
    const correct = (question.choices || []).find((c) => Boolean(c.IsCorrect))
    return correct ? `الإجابة الصحيحة: ${correct.ChoiceLabel} — ${correct.ChoiceText}` : null
  }
  if (question.accepted_answers?.length) {
    return `إجابات مقبولة: ${question.accepted_answers.map((a) => a.AnswerText).join(' / ')}`
  }
  if (question.ModelAnswer) {
    const text = String(question.ModelAnswer)
    return `النموذج: ${text.length > 90 ? `${text.slice(0, 90)}…` : text}`
  }
  return null
}

function QuestionsTab({ examId, user, notify, onChanged }) {
  const [questions, setQuestions] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState(null)
  const [editForm, setEditForm] = useState({ question_text: '', model_answer: '', max_marks: '1' })
  const [saving, setSaving] = useState(false)
  const [form, setForm] = useState(initialQuestion)
  const [options, setOptions] = useState(defaultOptionsForType('MULTIPLE_CHOICE'))
  const [accepted, setAccepted] = useState('')
  const [criteria, setCriteria] = useState([{ criterion_title: '', criterion_description: '', allocated_marks: '' }])

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try { setQuestions(await api(`/academic/exams/${examId}/questions`)) }
    catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [examId])
  useEffect(() => { load() }, [load])

  const openForm = () => {
    const maxNum = questions.reduce((max, item) => Math.max(max, Number(item.QuestionNumber) || 0), 0)
    setForm({ ...initialQuestion, question_number: maxNum + 1 })
    setAccepted('')
    setOptions(defaultOptionsForType('MULTIPLE_CHOICE'))
    setCriteria([{ criterion_title: 'تطابق الإجابة مع النموذج', criterion_description: '', allocated_marks: '' }])
    setError(''); setOpen(true)
  }

  const handleTypeChange = (nextType) => {
    setForm((current) => ({ ...current, question_type: nextType }))
    if (nextType === 'TRUE_FALSE' || nextType === 'MULTIPLE_CHOICE') {
      setOptions(defaultOptionsForType(nextType))
    }
  }

  const create = async (event) => {
    event.preventDefault(); setSaving(true); setError('')
    try {
      const type = form.question_type
      const payload = {
        question_number: Number(form.question_number),
        question_type: type,
        question_text: form.question_text.trim(),
        model_answer: form.model_answer.trim() || null,
        max_marks: Number(form.max_marks),
        choices: [],
        accepted_answers: [],
        rubric_criteria: [],
      }
      if (['MULTIPLE_CHOICE', 'TRUE_FALSE'].includes(type)) {
        payload.choices = options
          .filter((item) => item.choice_text.trim())
          .map((item, index) => ({ ...item, choice_label: item.choice_label || String.fromCharCode(65 + index), sort_order: index + 1 }))
        if (payload.choices.length < 2) throw new Error('أدخل خيارين على الأقل.')
        if (payload.choices.filter((item) => item.is_correct).length !== 1) throw new Error('حدد إجابة صحيحة واحدة فقط.')
        if (type === 'TRUE_FALSE' && payload.choices.length !== 2) throw new Error('سؤال صح أو خطأ يحتاج خيارين فقط.')
      }
      if (['FILL_BLANK', 'SHORT_ANSWER'].includes(type)) {
        payload.accepted_answers = accepted.split('\n').map((item) => item.trim()).filter(Boolean)
          .map((answer_text, index) => ({ answer_text, case_sensitive: false, normalize_arabic: true, sort_order: index + 1 }))
        if (!payload.accepted_answers.length) throw new Error('أدخل إجابة مقبولة واحدة على الأقل، كل إجابة في سطر.')
        if (type === 'SHORT_ANSWER' && !payload.model_answer) {
          payload.model_answer = payload.accepted_answers[0].answer_text
        }
      }
      if (['ESSAY', 'ASSIGNMENT'].includes(type)) {
        payload.rubric_criteria = criteria
          .filter((item) => item.criterion_title.trim() && item.criterion_description.trim() && item.allocated_marks !== '')
          .map((item, index) => ({
            criterion_title: item.criterion_title.trim(),
            criterion_description: item.criterion_description.trim(),
            allocated_marks: Number(item.allocated_marks),
            sort_order: index + 1,
          }))
        if (!payload.rubric_criteria.length && payload.model_answer) {
          payload.rubric_criteria = [{
            criterion_title: 'تطابق الإجابة مع النموذج',
            criterion_description: payload.model_answer,
            allocated_marks: payload.max_marks,
            sort_order: 1,
          }]
        }
        if (!payload.rubric_criteria.length) throw new Error('أضف معيار Rubric واحداً على الأقل أو أدخل الإجابة النموذجية.')
        const sum = payload.rubric_criteria.reduce((total, item) => total + item.allocated_marks, 0)
        if (Math.abs(sum - payload.max_marks) > 0.0001) throw new Error(`مجموع درجات المعايير (${sum}) يجب أن يساوي الدرجة القصوى (${payload.max_marks}).`)
        if (type === 'ESSAY' && !payload.model_answer) throw new Error('الإجابة النموذجية مطلوبة للسؤال المقالي.')
      }
      await api(`/academic/exams/${examId}/questions`, { method: 'POST', body: payload })
      setOpen(false); notify('تمت إضافة السؤال وتحديث سجلات الإجابات المرتبطة.', 'success')
      await load()
      onChanged?.()
    } catch (err) { setError(err.message) }
    finally { setSaving(false) }
  }

  const openEdit = (question) => {
    setEditing(question)
    setEditForm({
      question_text: question.QuestionText || '',
      model_answer: question.ModelAnswer || '',
      max_marks: String(question.MaxMarks || '1'),
    })
    setError('')
  }

  const saveEdit = async (event) => {
    event.preventDefault()
    if (!editing) return
    setSaving(true); setError('')
    try {
      const body = {
        question_text: editForm.question_text.trim(),
        max_marks: Number(editForm.max_marks),
      }
      if (['SHORT_ANSWER', 'ESSAY', 'ASSIGNMENT', 'FILL_BLANK'].includes(editing.QuestionType)) {
        body.model_answer = editForm.model_answer.trim() || null
      }
      await api(`/academic/questions/${editing.QuestionId}`, { method: 'PATCH', body })
      setEditing(null)
      notify('تم تحديث السؤال بنجاح.', 'success')
      await load()
      onChanged?.()
    } catch (err) { setError(err.message) }
    finally { setSaving(false) }
  }

  const removeQuestion = async (question) => {
    if (!window.confirm(`حذف السؤال رقم ${question.QuestionNumber}؟ (لا يمكن حذف سؤال يحتوي بالفعل على إجابات طلاب)`)) return
    setError('')
    try {
      await api(`/academic/questions/${question.QuestionId}`, { method: 'DELETE' })
      notify('تم حذف السؤال.', 'success')
      await load()
      onChanged?.()
    } catch (err) { setError(err.message) }
  }

  const updateOption = (index, patch) => setOptions((current) => current.map((item, i) => i === index ? { ...item, ...patch } : item))
  const type = form.question_type
  const objective = ['MULTIPLE_CHOICE', 'TRUE_FALSE'].includes(type)

  return (
    <div className="page-stack compact-stack">
      <div className="section-heading"><div><h2>أسئلة الاختبار ومفتاح الإجابة ({questions.length})</h2><p>عرّف الأسئلة ومفتاح الإجابة يدوياً هنا، أو استخرجها تلقائياً من ورقة الاختبار ونموذج الإجابة في تبويب «ملفات الاختبار».</p></div>
        {user.role_name !== 'Reviewer' && <Button onClick={openForm}>＋ إضافة سؤال</Button>}
      </div>
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      {loading ? <Loading /> : questions.length ? (
        <div className="question-list">
          {questions.map((question) => {
            const preview = questionKeyPreview(question)
            return (
              <div className="question-row" key={question.QuestionId}>
                <div className="question-number">{question.QuestionNumber}</div>
                <div className="question-main">
                  <strong>{question.QuestionText}</strong>
                  {preview && <div className="question-key-preview">{preview}</div>}
                  <div className="question-meta">
                    <span>{typeLabels[question.QuestionType] || question.QuestionType}</span>
                    <span>{formatNumber(question.MaxMarks)} درجة</span>
                    {question.choices?.length > 0 && <span>{question.choices.length} خيارات</span>}
                    {question.accepted_answers?.length > 0 && <span>{question.accepted_answers.length} إجابات مقبولة</span>}
                    {question.rubric_criteria?.length > 0 && <span>{question.rubric_criteria.length} معايير</span>}
                  </div>
                </div>
                <div className="inline-actions">
                  {user.role_name !== 'Reviewer' && (
                    <>
                      <Button size="sm" variant="ghost" onClick={() => openEdit(question)}>تعديل</Button>
                      <Button size="sm" variant="danger-ghost" onClick={() => removeQuestion(question)}>حذف</Button>
                    </>
                  )}
                  <span className="id-chip">#{question.QuestionId}</span>
                </div>
              </div>
            )
          })}
        </div>
      ) : <Empty title="لم تتم إضافة أسئلة بعد" detail="أضف الأسئلة يدوياً هنا أو ارفع ورقة الاختبار ونموذج الإجابة في تبويب «ملفات الاختبار» لاستخراجها تلقائياً." />}

      {open && (
        <Modal title="إضافة سؤال للاختبار" subtitle="تحقق من نوع السؤال ومفتاح الإجابة قبل الحفظ." onClose={() => setOpen(false)} wide>
          <form className="form-stack" onSubmit={create}>
            {error && <Alert tone="danger">{error}</Alert>}
            <div className="form-row form-row-three">
              <Field label="رقم السؤال"><input type="number" min="1" required value={form.question_number} onChange={(e) => setForm({ ...form, question_number: e.target.value })} /></Field>
              <Field label="نوع السؤال"><select value={type} onChange={(e) => handleTypeChange(e.target.value)}>
                {Object.entries(typeLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select></Field>
              <Field label="الدرجة القصوى"><input type="number" min="0.01" step="0.25" required value={form.max_marks} onChange={(e) => setForm({ ...form, max_marks: e.target.value })} /></Field>
            </div>
            <Field label="نص السؤال"><textarea rows="3" required value={form.question_text} onChange={(e) => setForm({ ...form, question_text: e.target.value })} placeholder="اكتب نص السؤال..." /></Field>
            {['SHORT_ANSWER', 'ESSAY', 'ASSIGNMENT'].includes(type) && <Field label="الإجابة النموذجية"><textarea rows="3" value={form.model_answer} onChange={(e) => setForm({ ...form, model_answer: e.target.value })} placeholder="الإجابة النموذجية..." /></Field>}
            {objective && (
              <div className="builder-panel">
                <div className="builder-title"><strong>خيارات الإجابة</strong><small>اختر إجابة صحيحة واحدة فقط.</small></div>
                {options.slice(0, type === 'TRUE_FALSE' ? 2 : 4).map((option, index) => (
                  <div className="option-builder" key={index}>
                    <span className="option-letter">{option.choice_label}</span>
                    <input aria-label={`الخيار ${option.choice_label}`} value={option.choice_text} onChange={(e) => updateOption(index, { choice_text: e.target.value })} placeholder={`نص الخيار ${option.choice_label}`} required />
                    <label className="correct-choice"><input type="radio" name="correct-choice" checked={option.is_correct} onChange={() => setOptions((current) => current.map((item, i) => ({ ...item, is_correct: i === index })))} /> صحيح</label>
                  </div>
                ))}
              </div>
            )}
            {['FILL_BLANK', 'SHORT_ANSWER'].includes(type) && <Field label="الإجابات المقبولة" hint="اكتب كل صيغة مقبولة في سطر مستقل.">
              <textarea rows="4" value={accepted} onChange={(e) => setAccepted(e.target.value)} placeholder={'مثال:\nالإجابة الأولى\nصيغة بديلة'} />
            </Field>}
            {['ESSAY', 'ASSIGNMENT'].includes(type) && (
              <div className="builder-panel">
                <div className="builder-title"><strong>معايير التصحيح (Rubric)</strong><small>إذا تركت الوصف فارغاً سيُنشأ معيار تلقائي من الإجابة النموذجية بالدرجة الكاملة.</small></div>
                {criteria.map((item, index) => (
                  <div className="criterion-builder" key={index}>
                    <div className="criterion-top"><strong>المعيار {index + 1}</strong>{criteria.length > 1 && <Button size="sm" variant="danger-ghost" type="button" onClick={() => setCriteria((current) => current.filter((_, i) => i !== index))}>حذف</Button>}</div>
                    <div className="form-row"><Field label="عنوان المعيار"><input value={item.criterion_title} onChange={(e) => setCriteria((current) => current.map((x, i) => i === index ? { ...x, criterion_title: e.target.value } : x))} /></Field>
                      <Field label="الدرجة"><input type="number" min="0" step="0.25" value={item.allocated_marks} onChange={(e) => setCriteria((current) => current.map((x, i) => i === index ? { ...x, allocated_marks: e.target.value } : x))} placeholder={form.max_marks} /></Field></div>
                    <Field label="وصف المعيار / الكلمات المفتاحية"><textarea rows="2" value={item.criterion_description} onChange={(e) => setCriteria((current) => current.map((x, i) => i === index ? { ...x, criterion_description: e.target.value } : x))} /></Field>
                  </div>
                ))}
                <Button type="button" variant="secondary" size="sm" onClick={() => setCriteria((current) => [...current, { criterion_title: '', criterion_description: '', allocated_marks: '' }])}>＋ إضافة معيار</Button>
              </div>
            )}
            <div className="form-actions"><Button type="button" variant="secondary" onClick={() => setOpen(false)}>إلغاء</Button><Button type="submit" disabled={saving}>{saving ? 'جارٍ الحفظ...' : 'حفظ السؤال'}</Button></div>
          </form>
        </Modal>
      )}

      {editing && (
        <Modal title={`تعديل السؤال رقم ${editing.QuestionNumber}`} subtitle="تحديث نص السؤال أو الإجابة النموذجية أو الدرجة." onClose={() => setEditing(null)}>
          <form className="form-stack" onSubmit={saveEdit}>
            {error && <Alert tone="danger">{error}</Alert>}
            <Field label="نص السؤال"><textarea rows="3" required value={editForm.question_text} onChange={(e) => setEditForm({ ...editForm, question_text: e.target.value })} /></Field>
            {['SHORT_ANSWER', 'ESSAY', 'ASSIGNMENT', 'FILL_BLANK'].includes(editing.QuestionType) && (
              <Field label="الإجابة النموذجية"><textarea rows="3" value={editForm.model_answer} onChange={(e) => setEditForm({ ...editForm, model_answer: e.target.value })} /></Field>
            )}
            <Field label="الدرجة القصوى"><input type="number" min="0.01" step="0.25" required value={editForm.max_marks} onChange={(e) => setEditForm({ ...editForm, max_marks: e.target.value })} /></Field>
            <div className="form-actions"><Button type="button" variant="secondary" onClick={() => setEditing(null)}>إلغاء</Button><Button type="submit" disabled={saving}>{saving ? 'جارٍ التحديث...' : 'حفظ التعديلات'}</Button></div>
          </form>
        </Modal>
      )}
    </div>
  )
}

function EnrollmentTab({ examId, user, notify, onChanged }) {
  const [courseStudents, setCourseStudents] = useState([])
  const [allStudents, setAllStudents] = useState([])
  const [hasCourse, setHasCourse] = useState(false)
  const [showAllStudents, setShowAllStudents] = useState(false)
  const [enrollments, setEnrollments] = useState([])
  const [selected, setSelected] = useState([])
  const [search, setSearch] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [quickOpen, setQuickOpen] = useState(false)
  const [quickStudent, setQuickStudent] = useState({ academic_id: '', full_name: '' })
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const examData = await api(`/academic/exams/${examId}`)
      const [allData, enrollmentData, courseData] = await Promise.all([
        api('/academic/students?limit=500'),
        api(`/academic/exams/${examId}/enrollments`),
        examData.CourseId ? api(`/academic/courses/${examData.CourseId}/students`).catch(() => []) : Promise.resolve([]),
      ])
      setHasCourse(Boolean(examData.CourseId))
      setCourseStudents(Array.isArray(courseData) ? courseData : (courseData.items || []))
      setAllStudents(Array.isArray(allData) ? allData : (allData.items || []))
      setEnrollments(enrollmentData || [])
    } catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [examId])
  useEffect(() => { load() }, [load])

  const enrolledIds = useMemo(() => new Set(enrollments.map((item) => Number(item.StudentId))), [enrollments])
  const sourceStudents = hasCourse && !showAllStudents ? courseStudents : allStudents
  const visibleStudents = sourceStudents.filter((item) => !enrolledIds.has(Number(item.StudentId)) &&
    `${item.FullName} ${item.AcademicId}`.toLowerCase().includes(search.toLowerCase()))

  const selectAllVisible = () => {
    setSelected(visibleStudents.map((s) => s.StudentId))
  }

  const submit = async () => {
    if (!selected.length) return
    setBusy(true); setError('')
    try {
      const result = await api(`/academic/exams/${examId}/enrollments`, { method: 'POST', body: { student_ids: selected } })
      notify(`تم ربط ${result.added_count} طالب بالاختبار بنجاح.`, 'success')
      setSelected([])
      await load()
      onChanged?.()
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }

  const createAndEnroll = async (event) => {
    event.preventDefault()
    setBusy(true); setError('')
    try {
      const created = await api('/academic/students', { method: 'POST', body: quickStudent })
      await api(`/academic/exams/${examId}/enrollments`, { method: 'POST', body: { student_ids: [created.StudentId] } })
      notify(`تمت إضافة الطالب ${created.FullName} وربطه بالاختبار فوراً.`, 'success')
      setQuickStudent({ academic_id: '', full_name: '' })
      setQuickOpen(false)
      await load()
      onChanged?.()
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }

  const remove = async (student) => {
    if (!window.confirm(`إزالة ${student.FullName} من هذا الاختبار؟`)) return
    try {
      await api(`/academic/exams/${examId}/enrollments/${student.StudentId}`, { method: 'DELETE' })
      notify('تمت إزالة التسجيل.', 'success')
      await load()
      onChanged?.()
    } catch (err) { setError(err.message) }
  }

  if (loading) return <Loading />
  return (
    <div className="page-stack compact-stack">
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      <div className="enrollment-columns">
        {user.role_name !== 'Reviewer' && (
          <Card
            title="ربط طلاب بالاختبار"
            subtitle="اختر الطلاب لربطهم بهذا الاختبار، أو أضف طالباً جديداً مباشرة."
            action={<Button size="sm" variant="secondary" onClick={() => setQuickOpen(true)}>＋ طالب جديد</Button>}
          >
            <div className="search-field search-field-full"><span>⌕</span><input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="ابحث بالاسم أو الرقم الأكاديمي..." /></div>
            {hasCourse && (
              <div className="inline-actions" style={{ marginBottom: 10 }}>
                <label className="check-line">
                  <input type="checkbox" checked={showAllStudents} onChange={(e) => { setShowAllStudents(e.target.checked); setSelected([]) }} />
                  عرض جميع الطلاب المسجلين بحسابي (وليس طلاب المقرر فقط)
                </label>
              </div>
            )}
            <div className="select-list">
              {visibleStudents.length ? visibleStudents.map((student) => (
                <label className="select-list-item" key={student.StudentId}>
                  <input type="checkbox" checked={selected.includes(student.StudentId)} onChange={(e) => setSelected((current) => e.target.checked ? [...current, student.StudentId] : current.filter((id) => id !== student.StudentId))} />
                  <span><strong>{student.FullName}</strong><small>{student.AcademicId}</small></span>
                </label>
              )) : <Empty title="لا يوجد طلاب متاحون للربط" detail="اضغط «＋ طالب جديد» أعلاه لإضافة طالب وربطه فوراً، أو فعّل عرض جميع الطلاب." />}
            </div>
            <div className="form-actions split-actions">
              <div className="inline-actions">
                <span className="toolbar-count">{selected.length} محدد</span>
                {visibleStudents.length > 0 && <Button size="sm" variant="ghost" type="button" onClick={selectAllVisible}>تحديد الكل ({visibleStudents.length})</Button>}
              </div>
              <Button onClick={submit} disabled={busy || !selected.length}>{busy ? 'جارٍ الربط...' : 'ربط المحددين بالاختبار'}</Button>
            </div>
          </Card>
        )}
        <Card title={`الطلاب المرتبطون بالاختبار (${enrollments.length})`} subtitle="يمكن رفع أوراق الإجابة وتصحيحها لكل طالب في هذه القائمة.">
          {enrollments.length ? <div className="enrolled-list">{enrollments.map((item) => (
            <div className="enrolled-item" key={item.ExamStudentId}>
              <span className="avatar-small">{item.FullName?.trim()?.charAt(0) || 'ط'}</span>
              <span className="enrolled-name"><strong>{item.FullName}</strong><small>{item.AcademicId} · تسجيل #{item.ExamStudentId}</small></span>
              {user.role_name !== 'Reviewer' && <Button size="sm" variant="danger-ghost" onClick={() => remove(item)}>إزالة</Button>}
            </div>
          ))}</div> : <Empty title="لا يوجد طلاب مرتبطون بعد" detail="اختر الطلاب من القائمة الجانبية أو أضف طالباً جديداً لربطه بهذا الاختبار." />}
        </Card>
      </div>

      {quickOpen && (
        <Modal title="إضافة طالب جديد وربطه بالاختبار" subtitle="يُحفظ الطالب في قاعدة البيانات ويُسجّل تلقائياً في هذا الاختبار." onClose={() => setQuickOpen(false)}>
          <form className="form-stack" onSubmit={createAndEnroll}>
            <Field label="الرقم الأكاديمي"><input required maxLength="80" value={quickStudent.academic_id} onChange={(e) => setQuickStudent({ ...quickStudent, academic_id: e.target.value })} placeholder="مثال: 2026-101" /></Field>
            <Field label="اسم الطالب"><input required minLength="2" maxLength="200" value={quickStudent.full_name} onChange={(e) => setQuickStudent({ ...quickStudent, full_name: e.target.value })} placeholder="الاسم الكامل" /></Field>
            <div className="form-actions"><Button type="button" variant="secondary" onClick={() => setQuickOpen(false)}>إلغاء</Button><Button type="submit" disabled={busy}>{busy ? 'جارٍ الحفظ...' : 'إضافة وربط بالاختبار'}</Button></div>
          </form>
        </Modal>
      )}
    </div>
  )
}

function SheetsTab({ examId, exam, user, notify, onOpenSheet, onChanged }) {
  const [sheets, setSheets] = useState([])
  const [enrollments, setEnrollments] = useState([])
  const [selectedEnrollment, setSelectedEnrollment] = useState('')
  const [pageNumber, setPageNumber] = useState('1')
  const [files, setFiles] = useState([])
  const [autoGradeOnUpload, setAutoGradeOnUpload] = useState(true)
  const [loading, setLoading] = useState(true)
  const [uploading, setUploading] = useState(false)
  const [gradingAll, setGradingAll] = useState(false)
  const [gradingSheetId, setGradingSheetId] = useState(null)
  const [batchSummary, setBatchSummary] = useState(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const [sheetData, enrollmentData] = await Promise.all([
        api(`/academic/exams/${examId}/answer-sheets`),
        api(`/academic/exams/${examId}/enrollments`),
      ])
      setSheets(sheetData || []); setEnrollments(enrollmentData || [])
      setSelectedEnrollment((current) => {
        const chosen = current || (enrollmentData?.length ? String(enrollmentData[0].ExamStudentId) : '')
        const existingSheet = (sheetData || []).find((s) => String(s.ExamStudentId) === String(chosen))
        setPageNumber(String((existingSheet?.PageCount || 0) + 1))
        return chosen
      })
    } catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [examId])
  useEffect(() => { load() }, [load])

  const sheetByEnrollment = useMemo(() => new Map(sheets.map((sheet) => [Number(sheet.ExamStudentId), sheet])), [sheets])

  const handleEnrollmentChange = (value) => {
    setSelectedEnrollment(value)
    const existing = sheetByEnrollment.get(Number(value))
    setPageNumber(String((existing?.PageCount || 0) + 1))
  }

  const addFiles = (selected) => {
    const incoming = Array.from(selected || [])
    if (incoming.length) setFiles((current) => [...current, ...incoming])
  }

  const upload = async (event) => {
    event.preventDefault()
    if (!files.length || !selectedEnrollment) return
    setUploading(true); setError('')
    let nextPage = Number(pageNumber)
    let uploadedPages = 0
    let uploadedDocs = 0
    let lastSheetId = null
    let lastGrading = null
    try {
      for (const file of files) {
        const lower = file.name.toLowerCase()
        if (lower.endsWith('.docx') || lower.endsWith('.txt')) {
          const form = new FormData()
          form.append('exam_student_id', selectedEnrollment)
          form.append('auto_grade', autoGradeOnUpload ? 'true' : 'false')
          form.append('file', file)
          const result = await api('/uploads/answer-text-document', { method: 'POST', body: form })
          uploadedDocs += 1
          lastSheetId = result.answer_sheet_id
          if (result.grading) lastGrading = result.grading
        } else if (lower.endsWith('.pdf')) {
          const form = new FormData()
          form.append('exam_student_id', selectedEnrollment)
          form.append('page_number', String(nextPage))
          form.append('file', file)
          const result = await api('/uploads/answer-document', { method: 'POST', body: form })
          nextPage += Number(result.pages_processed || 0)
          uploadedPages += Number(result.pages_processed || 0)
          lastSheetId = result.answer_sheet_id || result.pages?.[0]?.answer_sheet_id || lastSheetId
        } else {
          const form = new FormData()
          form.append('exam_student_id', selectedEnrollment)
          form.append('page_number', String(nextPage))
          form.append('file', file)
          const result = await api('/uploads/answer-page', { method: 'POST', body: form })
          nextPage += 1
          uploadedPages += 1
          lastSheetId = result.answer_sheet_id || lastSheetId
        }
      }

      // If images or PDFs were uploaded and auto-grade is enabled, run sheet grading right away
      if (autoGradeOnUpload && !lastGrading && lastSheetId && (exam?.QuestionCount > 0 || exam?.DocumentCount > 0)) {
        try {
          lastGrading = await api(`/grading/answer-sheets/${lastSheetId}/grade`, { method: 'POST' })
        } catch {
          // Keep upload success even if grading needs manual question setup
        }
      }

      if (lastGrading) {
        notify(
          `تم رفع إجابة الطالب وتصحيحها آلياً: ${formatNumber(lastGrading.total_suggested_score)} / ${formatNumber(lastGrading.max_marks)} (${formatNumber(lastGrading.percentage)}%)`,
          'success',
        )
      } else if (uploadedDocs) {
        notify(`تم رفع وقراءة ${uploadedDocs} ملف إجابة طالب بنجاح.`, 'success')
      } else {
        notify(`تم رفع ومعالجة ${uploadedPages} صفحة إجابة بنجاح.`, 'success')
      }

      setFiles([])
      for (const id of ['answer-page-word', 'answer-page-files', 'answer-page-camera', 'answer-page-pdf']) {
        const input = document.getElementById(id)
        if (input) input.value = ''
      }
      setPageNumber(String(nextPage))
      await load()
      onChanged?.()
    } catch (err) {
      setError(`${err.message}${uploadedPages || uploadedDocs ? ` (تمت معالجة ${uploadedPages + uploadedDocs} عنصر قبل الخطأ)` : ''}`)
      await load()
    } finally { setUploading(false) }
  }

  const createManualSheet = async (enrollment) => {
    setError('')
    try {
      const created = await api(`/academic/exams/${examId}/answer-sheets`, {
        method: 'POST',
        body: { exam_student_id: Number(enrollment.ExamStudentId) },
      })
      notify(`تم إنشاء ورقة إجابة للطالب ${enrollment.FullName}.`, 'success')
      await load()
      onChanged?.()
      onOpenSheet(created.AnswerSheetId)
    } catch (err) { setError(err.message) }
  }

  const gradeSingleSheet = async (sheet) => {
    setGradingSheetId(sheet.AnswerSheetId); setError('')
    try {
      const result = await api(`/grading/answer-sheets/${sheet.AnswerSheetId}/grade`, { method: 'POST' })
      notify(`تم تصحيح ورقة ${sheet.FullName}: ${formatNumber(result.total_suggested_score)} / ${formatNumber(result.max_marks)} (${formatNumber(result.percentage)}%)`, 'success')
      await load()
      onChanged?.()
    } catch (err) { setError(err.message) }
    finally { setGradingSheetId(null) }
  }

  const gradeAllSheets = async () => {
    setGradingAll(true); setError(''); setBatchSummary(null)
    try {
      const result = await api(`/grading/exams/${examId}/grade-all`, { method: 'POST' })
      setBatchSummary(result)
      notify(`تم تصحيح ${result.graded_sheets_count} ورقة إجابة آلياً بمتوسط ${formatNumber(result.average_suggested_percent)}%.`, 'success')
      await load()
      onChanged?.()
    } catch (err) { setError(err.message) }
    finally { setGradingAll(false) }
  }

  if (loading) return <Loading />
  const pendingEnrollments = enrollments.filter((item) => !sheetByEnrollment.has(Number(item.ExamStudentId)))
  const canAutoGrade = (exam?.QuestionCount || 0) > 0 || (exam?.DocumentCount || 0) > 0

  return (
    <div className="page-stack compact-stack">
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}

      {user.role_name !== 'Reviewer' && (
        <div className="grading-banner">
          <div>
            <strong>التصحيح الآلي الجماعي للاختبار</strong>
            <p>يقرأ النظام إجابات الطلاب (سواء كانت ملفات Word أو PDF أو صوراً عبر HTR) ويصححها تلقائياً وفق نموذج الإجابة ومعايير التصحيح دفعة واحدة.</p>
          </div>
          <Button onClick={gradeAllSheets} disabled={gradingAll || !sheets.length || !canAutoGrade}>
            {gradingAll ? 'جارٍ التصحيح الآلي...' : `⚡ تصحيح جميع الأوراق (${sheets.length})`}
          </Button>
        </div>
      )}

      {batchSummary && (
        <Alert tone="success" onClose={() => setBatchSummary(null)}>
          اكتمل التصحيح الآلي لـ {formatNumber(batchSummary.graded_sheets_count)} ورقة إجابة · متوسط الدرجات المقترحة: {formatNumber(batchSummary.average_suggested_percent)}%
          {batchSummary.missing_sheets_count > 0 ? ` · (${formatNumber(batchSummary.missing_sheets_count)} طالب بدون ورقة مرفوعة)` : ''}
        </Alert>
      )}

      {user.role_name !== 'Reviewer' && (
        <Card title="رفع إجابة الطالب (Word أو PDF أو صور)" subtitle="اختر الطالب، ثم ارفع ملف إجابته بصيغة Word (DOCX) أو نص (TXT) أو PDF أو صور ليتم استخراج الإجابات وتصحيحها تلقائياً.">
          <form className="form-stack" onSubmit={upload}>
            <div className="form-row">
              <Field label="الطالب المرتبط بالاختبار">
                <select required value={selectedEnrollment} onChange={(e) => handleEnrollmentChange(e.target.value)}>
                  {enrollments.map((item) => {
                    const sh = sheetByEnrollment.get(Number(item.ExamStudentId))
                    return (
                      <option key={item.ExamStudentId} value={item.ExamStudentId}>
                        {item.FullName} — {item.AcademicId}{sh ? ` (ورقة #${sh.AnswerSheetId} · ${sh.PageCount} صفحة)` : ' (لم تُرفع ورقة بعد)'}
                      </option>
                    )
                  })}
                </select>
              </Field>
              <Field label="رقم أول صفحة (للصور/PDF)"><input type="number" min="1" required value={pageNumber} onChange={(e) => setPageNumber(e.target.value)} /></Field>
            </div>
            <div className="document-upload-grid">
              <Field label="ملف إجابة Word أو نص (DOCX / TXT)" hint="يقرأ إجابات الطالب النصية بدقة 100% ويصححها فوراً.">
                <input id="answer-page-word" type="file" accept=".docx,.txt,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain" onChange={(e) => addFiles(e.target.files)} />
              </Field>
              <Field label="ملف إجابات PDF" hint="يدعم PDF النصي والممسوح ضوئياً (حتى 30 صفحة).">
                <input id="answer-page-pdf" type="file" accept="application/pdf,.pdf" onChange={(e) => addFiles(e.target.files)} />
              </Field>
              <Field label="اختيار صور متعددة" hint="PNG, JPG, JPEG, TIFF, BMP, WEBP — حتى 20 MB للصورة.">
                <input id="answer-page-files" type="file" accept="image/*" multiple onChange={(e) => addFiles(e.target.files)} />
              </Field>
              <Field label="التصوير بالكاميرا" hint="على الهاتف يفتح الكاميرا الخلفية.">
                <input id="answer-page-camera" type="file" accept="image/*" capture="environment" onChange={(e) => addFiles(e.target.files)} />
              </Field>
            </div>
            {files.length > 0 && (
              <div className="selected-files">
                <div className="inline-actions" style={{ justifyContent: 'space-between' }}>
                  <strong>الملفات المختارة ({files.length})</strong>
                  <Button type="button" size="sm" variant="danger-ghost" onClick={() => setFiles([])}>مسح القائمة</Button>
                </div>
                {files.map((item, index) => <span key={`${item.name}-${index}`}>{item.name} · {(item.size / 1024 / 1024).toFixed(2)} MB</span>)}
              </div>
            )}
            <div className="form-actions split-actions">
              <label className="check-line">
                <input type="checkbox" checked={autoGradeOnUpload} onChange={(e) => setAutoGradeOnUpload(e.target.checked)} />
                تشغيل التصحيح الآلي فوراً بعد رفع الملف
              </label>
              <Button type="submit" disabled={uploading || !files.length || !selectedEnrollment}>
                {uploading ? 'جارٍ الرفع والتصحيح...' : `رفع ${files.length || ''} ملف ${autoGradeOnUpload ? 'وتصحيح الإجابات' : 'وحفظ الإجابات'}`}
              </Button>
            </div>
          </form>
          {!enrollments.length && <Alert tone="warning">اربط الطلاب بالاختبار أولاً من تبويب «ربط الطلاب» قبل رفع أوراق الإجابة.</Alert>}
          {!canAutoGrade && <Alert tone="warning">لا توجد أسئلة أو ملفات اختبار بعد. ارفع ورقة الاختبار ونموذج الإجابة أو أضف الأسئلة أولاً.</Alert>}
        </Card>
      )}

      <Card title={`أوراق الإجابة (${sheets.length})`} subtitle="اضغط «⚡ تصحيح الآن» للتصحيح الآلي الفوري أو «مراجعة الورقة» للتفاصيل وتعديل الدرجات.">
        {sheets.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>الطالب</th>
                  <th>الرقم الأكاديمي</th>
                  <th>الصفحات</th>
                  <th>المصححة / الأسئلة</th>
                  <th>الدرجة المصححة</th>
                  <th>الحالة</th>
                  <th>الإجراءات</th>
                </tr>
              </thead>
              <tbody>{sheets.map((sheet) => (
                <tr key={sheet.AnswerSheetId}>
                  <td><strong>{sheet.FullName}</strong><small className="cell-sub">ورقة #{sheet.AnswerSheetId}</small></td>
                  <td>{sheet.AcademicId}</td>
                  <td>{formatNumber(sheet.PageCount)}</td>
                  <td>{formatNumber(sheet.GradedCount || 0)} / {formatNumber(sheet.AnswerCount)}</td>
                  <td>
                    <strong>
                      {sheet.GradedCount > 0 ? `${formatNumber(sheet.ProvisionalScore)} / ${formatNumber(exam?.AllocatedQuestionMarks || exam?.TotalMarks)}` : '—'}
                    </strong>
                  </td>
                  <td><Status value={sheet.ProcessingStatus} /></td>
                  <td className="actions-cell">
                    <div className="inline-actions">
                      {user.role_name !== 'Reviewer' && sheet.ProcessingStatus !== 'FINALLY_APPROVED' && (
                        <Button
                          size="sm"
                          variant="secondary"
                          disabled={gradingSheetId === sheet.AnswerSheetId || gradingAll || !canAutoGrade}
                          onClick={() => gradeSingleSheet(sheet)}
                        >
                          {gradingSheetId === sheet.AnswerSheetId ? 'تصحيح...' : '⚡ تصحيح الآن'}
                        </Button>
                      )}
                      <Button size="sm" onClick={() => onOpenSheet(sheet.AnswerSheetId)}>مراجعة الورقة ←</Button>
                    </div>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <Empty title="لا توجد أوراق إجابة بعد" detail="ارفع ملف Word أو PDF أو صور إجابات الطالب من النموذج أعلاه ليتم تصحيحها فوراً." />}
      </Card>

      {pendingEnrollments.length > 0 && (
        <Card title={`طلاب بدون ورقة إجابة (${pendingEnrollments.length})`} subtitle="يمكنك رفع ملفات إجاباتهم من النموذج أعلاه أو فتح ورقة إدخال يدوي مباشرة.">
          <div className="enrolled-list">
            {pendingEnrollments.map((item) => (
              <div className="enrolled-item" key={item.ExamStudentId}>
                <span className="avatar-small">{item.FullName?.trim()?.charAt(0) || 'ط'}</span>
                <span className="enrolled-name"><strong>{item.FullName}</strong><small>{item.AcademicId}</small></span>
                {user.role_name !== 'Reviewer' && (
                  <Button size="sm" variant="secondary" onClick={() => createManualSheet(item)}>＋ إنشاء ورقة وتصحيح يدوي</Button>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  )
}

function ExamDocumentsPanel({ examId, user, notify, onChanged, onGoToQuestions }) {
  const [documents, setDocuments] = useState([])
  const [examPaper, setExamPaper] = useState(null)
  const [modelAnswer, setModelAnswer] = useState(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [extracting, setExtracting] = useState(false)
  const [savingBulk, setSavingBulk] = useState(false)
  const [drafts, setDrafts] = useState(null)
  const [extractMeta, setExtractMeta] = useState(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const result = await api(`/uploads/exams/${examId}/documents`)
      setDocuments(result.items || [])
    } catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [examId])
  useEffect(() => { load() }, [load])

  const uploadDocument = async (type) => {
    const file = type === 'EXAM_PAPER' ? examPaper : modelAnswer
    if (!file) return
    setBusy(type); setError('')
    try {
      const form = new FormData()
      form.append('exam_id', String(examId))
      form.append('document_type', type)
      form.append('file', file)
      await api('/uploads/exam-document', { method: 'POST', body: form })
      if (type === 'EXAM_PAPER') setExamPaper(null)
      else setModelAnswer(null)
      const input = document.getElementById(type === 'EXAM_PAPER' ? 'exam-paper-file' : 'model-answer-file')
      if (input) input.value = ''
      notify(type === 'EXAM_PAPER' ? 'تم حفظ ورقة الاختبار.' : 'تم حفظ نموذج الإجابة.', 'success')
      await load()
      onChanged?.()
    } catch (err) { setError(err.message) }
    finally { setBusy('') }
  }

  const deleteDocument = async (doc) => {
    if (!window.confirm(`حذف الملف "${doc.OriginalFilename}"؟`)) return
    setError('')
    try {
      await api(`/uploads/exam-documents/${doc.DocumentId}`, { method: 'DELETE' })
      notify('تم حذف الملف.', 'success')
      await load()
      onChanged?.()
    } catch (err) { setError(err.message) }
  }

  const extractQuestions = async () => {
    setExtracting(true); setError('')
    try {
      const result = await api(`/uploads/exams/${examId}/extract-questions`, { method: 'POST' })
      setExtractMeta(result)
      setDrafts(result.questions || [])
      if (!result.questions?.length) {
        notify('تم فحص الملفات لكن لم يُعثر على أسئلة مرقّمة واضحة. يمكنك إضافة الأسئلة يدوياً من تبويب «الأسئلة».', 'warning')
      } else {
        notify(`تم استخراج ${result.questions.length} سؤال مع مفتاح الإجابة للمراجعة والحفظ.`, 'success')
      }
    } catch (err) { setError(err.message) }
    finally { setExtracting(false) }
  }

  const rebalanceCriteria = (criteria, targetTotal) => {
    if (!criteria?.length || !(targetTotal > 0)) return criteria || []
    const currentSum = criteria.reduce((sum, item) => sum + (Number(item.allocated_marks) || 0), 0)
    let running = 0
    return criteria.map((item, idx) => {
      const isLast = idx === criteria.length - 1
      let marks
      if (isLast) {
        marks = Math.max(0.25, Number((targetTotal - running).toFixed(2)))
      } else if (currentSum > 0) {
        marks = Math.max(0.25, Number(((Number(item.allocated_marks) / currentSum) * targetTotal).toFixed(2)))
      } else {
        marks = Math.max(0.25, Number((targetTotal / criteria.length).toFixed(2)))
      }
      running += marks
      return { ...item, allocated_marks: marks, sort_order: idx + 1 }
    })
  }

  const updateDraft = (index, patch) => {
    setDrafts((current) => current.map((item, i) => {
      if (i !== index) return item
      const updated = { ...item, ...patch }
      if (patch.max_marks !== undefined && updated.rubric_criteria?.length) {
        const numericMax = Number(patch.max_marks)
        if (numericMax > 0) {
          updated.rubric_criteria = rebalanceCriteria(updated.rubric_criteria, numericMax)
        }
      }
      if (patch.model_answer !== undefined && updated.rubric_criteria?.length === 1) {
        updated.rubric_criteria = [{ ...updated.rubric_criteria[0], criterion_description: patch.model_answer }]
      }
      return updated
    }))
  }

  const saveExtractedQuestions = async () => {
    if (!drafts?.length) return
    setSavingBulk(true); setError('')
    try {
      const cleaned = drafts.map((q) => {
        const maxMarks = Number(q.max_marks)
        const base = {
          question_number: Number(q.question_number),
          question_type: q.question_type,
          question_text: String(q.question_text || '').trim() || `السؤال ${q.question_number}`,
          model_answer: q.model_answer ? String(q.model_answer).trim() : null,
          max_marks: maxMarks,
          choices: q.choices || [],
          accepted_answers: q.accepted_answers || [],
          rubric_criteria: q.rubric_criteria || [],
        }
        if (['ESSAY', 'ASSIGNMENT'].includes(base.question_type)) {
          const modelText = base.model_answer || base.question_text
          base.model_answer = modelText
          const validCriteria = (base.rubric_criteria || [])
            .filter((item) => item && String(item.criterion_title || '').trim())
            .map((item, idx) => ({
              criterion_title: String(item.criterion_title).trim(),
              criterion_description: String(item.criterion_description || modelText).trim(),
              allocated_marks: Number(item.allocated_marks) || 0,
              sort_order: idx + 1,
            }))
          base.rubric_criteria = validCriteria.length
            ? rebalanceCriteria(validCriteria, maxMarks)
            : [{
                criterion_title: 'تطابق الإجابة مع النموذج',
                criterion_description: modelText,
                allocated_marks: maxMarks,
                sort_order: 1,
              }]
          base.choices = []
          base.accepted_answers = []
        } else if (base.question_type === 'FILL_BLANK') {
          const acceptedList = base.accepted_answers.length
            ? base.accepted_answers
            : [{ answer_text: base.model_answer || base.question_text, case_sensitive: false, normalize_arabic: true, sort_order: 1 }]
          base.accepted_answers = acceptedList
          base.choices = []
          base.rubric_criteria = []
        } else if (base.question_type === 'SHORT_ANSWER') {
          const modelText = base.model_answer || base.accepted_answers?.[0]?.answer_text || base.question_text
          base.model_answer = modelText
          base.accepted_answers = base.accepted_answers.length
            ? base.accepted_answers
            : [{ answer_text: modelText, case_sensitive: false, normalize_arabic: true, sort_order: 1 }]
          base.choices = []
          base.rubric_criteria = []
        }
        return base
      })
      const result = await api(`/academic/exams/${examId}/questions/bulk`, {
        method: 'POST',
        body: { questions: cleaned },
      })
      notify(`تم حفظ ${result.created_count} سؤال ومفتاح إجابة في الاختبار بنجاح!`, 'success')
      setDrafts(null)
      setExtractMeta(null)
      onChanged?.()
      onGoToQuestions?.()
    } catch (err) { setError(err.message) }
    finally { setSavingBulk(false) }
  }

  const docTypeLabels = { EXAM_PAPER: 'ورقة الاختبار', MODEL_ANSWER: 'نموذج الإجابة' }
  if (loading) return <Loading />
  return (
    <div className="page-stack compact-stack">
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      {user.role_name !== 'Reviewer' && (
        <div className="document-upload-grid">
          <Card title="1. رفع ورقة الاختبار" subtitle="PDF أو Word (DOCX) أو ملف نصي (TXT) أو صورة.">
            <form className="form-stack" onSubmit={(event) => { event.preventDefault(); uploadDocument('EXAM_PAPER') }}>
              <Field label="ملف ورقة الاختبار"><input id="exam-paper-file" type="file" accept=".pdf,.docx,.txt,image/*" onChange={(e) => setExamPaper(e.target.files?.[0] || null)} required /></Field>
              <Button type="submit" disabled={!examPaper || busy === 'EXAM_PAPER'}>{busy === 'EXAM_PAPER' ? 'جارٍ الرفع...' : 'رفع ورقة الاختبار'}</Button>
            </form>
          </Card>
          <Card title="2. رفع نموذج الإجابة" subtitle="ارفع نموذج الإجابة المرجعي PDF أو DOCX أو TXT أو صورة ليُبنى مفتاح التصحيح تلقائياً.">
            <form className="form-stack" onSubmit={(event) => { event.preventDefault(); uploadDocument('MODEL_ANSWER') }}>
              <Field label="ملف نموذج الإجابة"><input id="model-answer-file" type="file" accept=".pdf,.docx,.txt,image/*" onChange={(e) => setModelAnswer(e.target.files?.[0] || null)} required /></Field>
              <Button type="submit" disabled={!modelAnswer || busy === 'MODEL_ANSWER'}>{busy === 'MODEL_ANSWER' ? 'جارٍ الرفع...' : 'رفع نموذج الإجابة'}</Button>
            </form>
          </Card>
        </div>
      )}

      {user.role_name !== 'Reviewer' && documents.length > 0 && (
        <div className="grading-banner">
          <div>
            <strong>استخراج الأسئلة ومفتاح التصحيح من الملفات المرفوعة</strong>
            <p>يقرأ النظام ورقة الاختبار ونموذج الإجابة، ويستخرج الأسئلة والخيارات والإجابات الصحيحة تلقائياً لتتمكن من مراجعتها وحفظها بضغطة واحدة.</p>
          </div>
          <Button onClick={extractQuestions} disabled={extracting}>
            {extracting ? 'جارٍ تحليل الملفات...' : '⚡ استخراج الأسئلة ومفتاح الإجابة'}
          </Button>
        </div>
      )}

      {drafts && (
        <Card
          title={`الأسئلة المستخرجة للمراجعة (${drafts.length})`}
          subtitle={`المصدر: ${[extractMeta?.exam_document, extractMeta?.model_document].filter(Boolean).join(' + ')} · راجع الأسئلة والإجابات الصحيحة والدرجات ثم اضغط حفظ.`}
          action={
            <div className="inline-actions">
              <Button size="sm" variant="secondary" onClick={() => setDrafts(null)}>إلغاء</Button>
              <Button size="sm" variant="success" disabled={savingBulk || !drafts.length} onClick={saveExtractedQuestions}>
                {savingBulk ? 'جارٍ الحفظ...' : `✓ اعتماد وحفظ (${drafts.length}) سؤال`}
              </Button>
            </div>
          }
        >
          {drafts.length ? (
            <div className="extracted-list">
              {drafts.map((q, idx) => (
                <div className="extracted-item" key={`${q.question_number}-${idx}`}>
                  <div className="extracted-head">
                    <div className="inline-actions">
                      <span className="question-number">{q.question_number}</span>
                      <strong>{typeLabels[q.question_type] || q.question_type}</strong>
                    </div>
                    <div className="inline-actions">
                      <label className="inline-mark-field">
                        <span>الدرجة:</span>
                        <input type="number" min="0.25" step="0.25" value={q.max_marks} onChange={(e) => updateDraft(idx, { max_marks: e.target.value })} />
                      </label>
                      <Button size="sm" variant="danger-ghost" onClick={() => setDrafts((cur) => cur.filter((_, i) => i !== idx))}>حذف</Button>
                    </div>
                  </div>
                  <Field label="نص السؤال">
                    <input value={q.question_text} onChange={(e) => updateDraft(idx, { question_text: e.target.value })} />
                  </Field>
                  {['MULTIPLE_CHOICE', 'TRUE_FALSE'].includes(q.question_type) ? (
                    <div className="extracted-choices">
                      {(q.choices || []).map((choice, cIdx) => (
                        <label className={`choice-pill ${choice.is_correct ? 'choice-pill-correct' : ''}`} key={cIdx}>
                          <input
                            type="radio"
                            name={`draft-correct-${idx}`}
                            checked={Boolean(choice.is_correct)}
                            onChange={() => {
                              const nextChoices = q.choices.map((c, j) => ({ ...c, is_correct: j === cIdx }))
                              updateDraft(idx, { choices: nextChoices })
                            }}
                          />
                          <span><b>{choice.choice_label}</b> {choice.choice_text}</span>
                        </label>
                      ))}
                    </div>
                  ) : (
                    <>
                      <Field label="الإجابة النموذجية / المفتاحية">
                        <textarea
                          rows="3"
                          value={q.model_answer || (q.accepted_answers || []).map((a) => a.answer_text).join(' / ')}
                          onChange={(e) => {
                            const val = e.target.value
                            const patch = { model_answer: val }
                            if (['FILL_BLANK', 'SHORT_ANSWER'].includes(q.question_type)) {
                              patch.accepted_answers = val.split('/').map((s) => s.trim()).filter(Boolean).map((answer_text, i) => ({
                                answer_text, case_sensitive: false, normalize_arabic: true, sort_order: i + 1,
                              }))
                            }
                            updateDraft(idx, patch)
                          }}
                        />
                      </Field>
                      {q.rubric_criteria?.length > 0 && (
                        <div className="question-answer-preview">
                          <strong>معايير التصحيح المستخرجة ({q.rubric_criteria.length}):</strong>{' '}
                          {q.rubric_criteria.map((c) => `${c.criterion_title} (${formatNumber(c.allocated_marks)} د)`).join(' · ')}
                        </div>
                      )}
                    </>
                  )}
                </div>
              ))}
            </div>
          ) : <Empty title="لم تُستخرج أسئلة" detail="تأكد أن الملف يحتوي على أسئلة مرقمة مثل (1- ... ، 2- ...) أو أضف الأسئلة يدوياً في تبويب الأسئلة." />}
        </Card>
      )}

      <Card title={`ملفات الاختبار المحفوظة (${documents.length})`} subtitle="الملفات محفوظة في مساحة تخزين مدار ومرتبطة بهذا الاختبار.">
        {documents.length ? <div className="document-list">{documents.map((item) => (
          <div className="document-list-item" key={item.DocumentId}>
            <span className="document-type-chip">{docTypeLabels[item.DocumentType] || item.DocumentType}</span>
            <div className="document-file-meta"><strong>{item.OriginalFilename}</strong><small>{(item.FileSizeBytes / 1024 / 1024).toFixed(2)} MB · {new Date(item.CreatedAt).toLocaleString('ar')}</small></div>
            <div className="inline-actions">
              <Button size="sm" variant="secondary" onClick={() => downloadFile(`/uploads/exam-documents/${item.DocumentId}`, item.OriginalFilename)}>فتح / تنزيل</Button>
              {user.role_name !== 'Reviewer' && <Button size="sm" variant="danger-ghost" onClick={() => deleteDocument(item)}>حذف</Button>}
            </div>
          </div>
        ))}</div> : <Empty title="لم تُرفع ملفات بعد" detail="ارفع ورقة الاختبار ونموذج الإجابة من النموذج أعلاه ثم اضغط «استخراج الأسئلة ومفتاح الإجابة»." />}
      </Card>
    </div>
  )
}

function ResultsTab({ examId, user, notify, onOpenSheet }) {
  const [data, setData] = useState(null)
  const [analytics, setAnalytics] = useState(null)
  const [loading, setLoading] = useState(true)
  const [approvingAll, setApprovingAll] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const [results, report] = await Promise.all([
        api(`/academic/exams/${examId}/results`),
        api(`/reports/exams/${examId}/analytics`).catch(() => null),
      ])
      setData(results); setAnalytics(report)
    } catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [examId])
  useEffect(() => { load() }, [load])

  const approveAllReady = async () => {
    const note = window.prompt('أدخل ملاحظة الاعتماد الجماعي (3 أحرف على الأقل):', 'تمت المراجعة والاعتماد النهائي للدرجات الجاهزة')
    if (!note || note.trim().length < 3) return
    setApprovingAll(true); setError('')
    try {
      const result = await api(`/academic/exams/${examId}/approve-all`, {
        method: 'POST',
        body: { approval_note: note.trim() },
      })
      notify(
        `تم اعتماد ${result.approved_count} إجابة نهائياً${result.pending_teacher_review ? ` (${result.pending_teacher_review} بانتظار مراجعة المعلم أولاً)` : ''}.`,
        result.approved_count > 0 ? 'success' : 'warning',
      )
      await load()
    } catch (err) { setError(err.message) }
    finally { setApprovingAll(false) }
  }

  if (loading) return <Loading />
  return (
    <div className="page-stack compact-stack">
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      <div className="stats-grid stats-grid-compact">
        <div className="mini-stat"><span>الطلاب المرتبطون</span><strong>{formatNumber(data?.enrolled_count)}</strong></div>
        <div className="mini-stat"><span>الأسئلة</span><strong>{formatNumber(data?.question_count)}</strong></div>
        <div className="mini-stat"><span>نتائج معتمدة نهائياً</span><strong>{formatNumber(data?.items?.filter((item) => item.final_score !== null).length)}</strong></div>
        <div className="mini-stat"><span>بانتظار الاعتماد</span><strong>{formatNumber(data?.items?.filter((item) => item.final_score === null).length)}</strong></div>
      </div>
      <Card
        title="كشف الدرجات"
        subtitle="تظهر الدرجة المصححة المبدئية فور التصحيح، وتُعتمد الدرجة النهائية بواسطة مسؤول النظام."
        action={
          <div className="inline-actions">
            {user?.role_name === 'Admin' && (
              <Button size="sm" variant="success" disabled={approvingAll} onClick={approveAllReady}>
                {approvingAll ? 'جارٍ الاعتماد...' : '✓ اعتماد جميع النتائج الجاهزة'}
              </Button>
            )}
            <Button size="sm" variant="secondary" onClick={() => downloadFile(`/reports/exams/${examId}/export?format=xlsx`, `madar-exam-${examId}.xlsx`)}>تنزيل Excel</Button>
            <Button size="sm" variant="secondary" onClick={() => downloadFile(`/reports/exams/${examId}/export?format=csv`, `madar-exam-${examId}.csv`)}>تنزيل CSV</Button>
          </div>
        }
      >
        {data?.items?.length ? <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>الطالب</th>
                <th>الرقم الأكاديمي</th>
                <th>الحالة</th>
                <th>الإنجاز</th>
                <th>الدرجة المصححة (المبدئية)</th>
                <th>الدرجة النهائية المعتمدة</th>
                <th />
              </tr>
            </thead>
            <tbody>{data.items.map((item) => (
              <tr key={item.StudentId}>
                <td><strong>{item.FullName}</strong></td>
                <td>{item.AcademicId}</td>
                <td><Status value={item.result_status} /></td>
                <td>
                  <div className="progress-cell">
                    <span>{item.approved_count}/{item.question_count}</span>
                    <div className="progress-track"><i style={{ width: `${item.completion_percent}%` }} /></div>
                  </div>
                </td>
                <td>
                  {item.provisional_score === null || item.provisional_score === undefined
                    ? '—'
                    : `${formatNumber(item.provisional_score)} / ${formatNumber(data.exam.TotalMarks)}`}
                </td>
                <td>
                  <strong className={item.final_score !== null ? 'text-success' : ''}>
                    {item.final_score === null ? 'بانتظار الاعتماد' : `${formatNumber(item.final_score)} / ${formatNumber(data.exam.TotalMarks)}`}
                  </strong>
                </td>
                <td>
                  {item.AnswerSheetId && onOpenSheet && (
                    <Button size="sm" variant="ghost" onClick={() => onOpenSheet(item.AnswerSheetId)}>مراجعة ←</Button>
                  )}
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div> : <Empty title="لا توجد نتائج" detail="اربط الطلاب بالاختبار وأضف الأسئلة وارفع أوراق الإجابة ثم شغّل التصحيح." />}
      </Card>
      {analytics && (
        <Card title="ملخص التحليل" subtitle="المؤشرات المحسوبة من النتائج المعتمدة نهائياً فقط.">
          <div className="analytics-grid">
            <div><span>متوسط الدرجات</span><strong>{analytics.summary?.average_final_percent == null ? '—' : `${formatNumber(analytics.summary.average_final_percent)}%`}</strong></div>
            <div><span>نسبة النجاح</span><strong>{analytics.summary?.pass_rate_percent == null ? '—' : `${formatNumber(analytics.summary.pass_rate_percent)}%`}</strong></div>
            <div><span>عدد الناجحين</span><strong>{formatNumber(analytics.summary?.passed_count)}</strong></div>
            <div><span>عدد الراسبين</span><strong>{formatNumber(analytics.summary?.failed_count)}</strong></div>
          </div>
        </Card>
      )}
    </div>
  )
}

export default function ExamWorkspace({ examId, user, onBack, notify, initialSheetId }) {
  const [exam, setExam] = useState(null)
  const [tab, setTab] = useState(initialSheetId ? 'sheets' : 'overview')
  const [sheetId, setSheetId] = useState(initialSheetId || null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try { setExam(await api(`/academic/exams/${examId}`)) }
    catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [examId])
  useEffect(() => { load() }, [load])

  const openSheet = (id) => { setSheetId(id); setTab('review') }
  const tabs = [
    ['overview', 'نظرة عامة'],
    ['files', 'ملفات الاختبار ونموذج الإجابة'],
    ['questions', `الأسئلة (${exam?.QuestionCount || 0})`],
    ['enrollments', `ربط الطلاب (${exam?.EnrolledCount || 0})`],
    ['sheets', `أوراق الإجابة والتصحيح (${exam?.SheetCount || 0})`],
    ['results', 'النتائج والتصدير'],
  ]

  if (loading && !exam) return <Loading label="جارٍ فتح الاختبار..." />
  if (!exam) return <Alert tone="danger">{error || 'تعذر تحميل الاختبار.'}</Alert>

  if (tab === 'review' && sheetId) {
    return <SheetReview sheetId={sheetId} user={user} onBack={() => { setSheetId(null); setTab('sheets'); load() }} notify={notify} />
  }

  const checklist = [
    { key: 'files', done: (exam.DocumentCount || 0) > 0, title: '1. رفع ورقة الاختبار ونموذج الإجابة', detail: `${formatNumber(exam.DocumentCount || 0)} ملف مرفوع — يمكنك استخراج الأسئلة تلقائياً.` },
    { key: 'questions', done: (exam.QuestionCount || 0) > 0, title: '2. إعداد الأسئلة ومفتاح التصحيح', detail: `${formatNumber(exam.QuestionCount)} سؤال · ${formatNumber(exam.AllocatedQuestionMarks)} / ${formatNumber(exam.TotalMarks)} درجة.` },
    { key: 'enrollments', done: (exam.EnrolledCount || 0) > 0, title: '3. ربط الاختبار بالطلاب', detail: `${formatNumber(exam.EnrolledCount)} طالب مرتبط بهذا الاختبار.` },
    { key: 'sheets', done: (exam.SheetCount || 0) > 0, title: '4. رفع أوراق إجابات الطلاب وتشغيل التصحيح الآلي', detail: `${formatNumber(exam.SheetCount || 0)} ورقة إجابة جاهزة للتصحيح والمراجعة.` },
    { key: 'results', done: false, title: '5. مراجعة الدرجات والاعتماد النهائي والتصدير', detail: 'استعراض كشف الدرجات وتصدير ملفات Excel و CSV.' },
  ]

  return (
    <div className="page-stack">
      <div className="back-row"><Button variant="ghost" onClick={onBack}>→ قائمة الاختبارات</Button><span>مساحة إدارة الاختبار</span></div>
      <div className="exam-workspace-hero">
        <div className="exam-icon-large">▤</div>
        <div className="exam-workspace-info">
          <div className="eyebrow">{exam.CourseName || exam.SubjectName} · اختبار #{exam.ExamId}{user?.role_name !== 'Teacher' && exam.CreatedByFullName ? ` · المعلم: ${exam.CreatedByFullName}` : ''}</div>
          <h1>{exam.Title}</h1>
          <p>{formatDate(exam.ExamDate)} <span>•</span> الدرجة الكلية {formatNumber(exam.TotalMarks)}</p>
        </div>
        <div className="exam-workspace-counts">
          <div><strong>{formatNumber(exam.QuestionCount)}</strong><span>سؤال</span></div>
          <div><strong>{formatNumber(exam.EnrolledCount)}</strong><span>طالب</span></div>
          <div><strong>{formatNumber(exam.SheetCount || 0)}</strong><span>ورقة</span></div>
        </div>
      </div>
      {error && <Alert tone="danger">{error}</Alert>}
      <nav className="tabs-nav" aria-label="أقسام الاختبار">
        {tabs.map(([key, label]) => <button key={key} className={tab === key ? 'active' : ''} onClick={() => setTab(key)}>{label}</button>)}
      </nav>
      {tab === 'overview' && (
        <div className="dashboard-columns">
          <Card title="مسار التصحيح المتكامل" subtitle="انقر على أي خطوة للانتقال إليها مباشرة.">
            <div className="checklist-stack">
              {checklist.map((step) => (
                <button key={step.key} className={`checklist-row ${step.done ? 'checklist-done' : ''}`} onClick={() => setTab(step.key)}>
                  <span className="checklist-dot">{step.done ? '✓' : '•'}</span>
                  <div><strong>{step.title}</strong><small>{step.detail}</small></div>
                  <b>انتقال ←</b>
                </button>
              ))}
            </div>
          </Card>
          <Card title="ملخص الاختبار" subtitle="بيانات محفوظة في قاعدة البيانات.">
            <div className="detail-list">
              <div><span>اسم المادة</span><strong>{exam.SubjectName}</strong></div>
              <div><span>المقرر المرتبط</span><strong>{exam.CourseName ? `${exam.CourseCode} — ${exam.CourseName}` : 'اختبار مستقل'}</strong></div>
              <div><span>تاريخ الاختبار</span><strong>{formatDate(exam.ExamDate)}</strong></div>
              <div><span>الدرجة الكلية</span><strong>{formatNumber(exam.TotalMarks)}</strong></div>
              <div><span>الدرجات الموزعة على الأسئلة</span><strong>{formatNumber(exam.AllocatedQuestionMarks)}</strong></div>
            </div>
          </Card>
        </div>
      )}
      {tab === 'files' && <ExamDocumentsPanel examId={examId} user={user} notify={notify} onChanged={load} onGoToQuestions={() => setTab('questions')} />}
      {tab === 'questions' && <QuestionsTab examId={examId} user={user} notify={notify} onChanged={load} />}
      {tab === 'enrollments' && <EnrollmentTab examId={examId} user={user} notify={notify} onChanged={load} />}
      {tab === 'sheets' && <SheetsTab examId={examId} exam={exam} user={user} notify={notify} onOpenSheet={openSheet} onChanged={load} />}
      {tab === 'results' && <ResultsTab examId={examId} user={user} notify={notify} onOpenSheet={openSheet} />}
    </div>
  )
}
