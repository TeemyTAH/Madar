import { formatDate, formatNumber } from '../lib/format'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, downloadFile } from '../lib/api'
import { Alert, Button, Card, DateSelect, Empty, Field, Loading, Modal, Status } from '../components/common'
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
  const [savedNotice, setSavedNotice] = useState('')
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
      setOpen(false)
      setSavedNotice(`✓ تم حفظ السؤال رقم ${payload.question_number} بنجاح.`)
      notify('✓ تمت إضافة السؤال وتحديث سجلات الإجابات المرتبطة.', 'success')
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
      const qNum = editing.QuestionNumber
      setEditing(null)
      setSavedNotice(`✓ تم حفظ تعديلات السؤال رقم ${qNum} (الدرجة: ${formatNumber(body.max_marks)}) بنجاح.`)
      notify('✓ تم تحديث وحفظ السؤال بنجاح.', 'success')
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
      {savedNotice && <Alert tone="success" onClose={() => setSavedNotice('')}>{savedNotice}</Alert>}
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
              <Field label="الدرجة القصوى"><input type="number" min="0.01" step="any" required value={form.max_marks} onChange={(e) => setForm({ ...form, max_marks: e.target.value })} /></Field>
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
                      <Field label="الدرجة"><input type="number" min="0" step="any" value={item.allocated_marks} onChange={(e) => setCriteria((current) => current.map((x, i) => i === index ? { ...x, allocated_marks: e.target.value } : x))} placeholder={form.max_marks} /></Field></div>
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
            <Field label="الدرجة القصوى"><input type="number" min="0.01" step="any" required value={editForm.max_marks} onChange={(e) => setEditForm({ ...editForm, max_marks: e.target.value })} /></Field>
            <div className="form-actions"><Button type="button" variant="secondary" onClick={() => setEditing(null)}>إلغاء</Button><Button type="submit" disabled={saving}>{saving ? 'جارٍ الحفظ...' : '✓ حفظ التعديلات'}</Button></div>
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
  const [uploadMode, setUploadMode] = useState('images')
  const [uploadModalOpen, setUploadModalOpen] = useState(false)
  const [autoGradeOnUpload, setAutoGradeOnUpload] = useState(true)
  const [sheetSearch, setSheetSearch] = useState('')
  const [sheetFilter, setSheetFilter] = useState('all')
  const [loading, setLoading] = useState(true)
  const [uploading, setUploading] = useState(false)
  const [uploadStatusText, setUploadStatusText] = useState('')
  const [dragActive, setDragActive] = useState(false)
  const [savedNotice, setSavedNotice] = useState('')
  const [gradingAll, setGradingAll] = useState(false)
  const [gradingSheetId, setGradingSheetId] = useState(null)
  const [batchSummary, setBatchSummary] = useState(null)
  const [error, setError] = useState('')

  const sortFilesNaturally = (list) => [...list].sort((a, b) => a.name.localeCompare(b.name, 'ar', { numeric: true, sensitivity: 'base' }))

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

  const openUploadFor = (enrollmentId) => {
    if (enrollmentId) handleEnrollmentChange(String(enrollmentId))
    setFiles([])
    setError('')
    setUploadModalOpen(true)
  }

  const addFiles = (selected) => {
    const incoming = Array.from(selected || [])
    if (incoming.length) {
      setFiles((current) => sortFilesNaturally([...current, ...incoming]))
    }
  }

  const removeSelectedFile = (index) => {
    setFiles((current) => current.filter((_, i) => i !== index))
  }

  const upload = async (event) => {
    event.preventDefault()
    if (!files.length || !selectedEnrollment) return
    setUploading(true); setError(''); setSavedNotice('')
    let nextPage = Number(pageNumber)
    let uploadedPages = 0
    let uploadedDocs = 0
    let lastSheetId = null
    let lastGrading = null
    try {
      const textDocs = []
      const pdfDocs = []
      const imageFiles = []
      for (const file of files) {
        const lower = file.name.toLowerCase()
        if (lower.endsWith('.docx') || lower.endsWith('.txt')) textDocs.push(file)
        else if (lower.endsWith('.pdf')) pdfDocs.push(file)
        else imageFiles.push(file)
      }

      if (imageFiles.length > 0) {
        setUploadStatusText(`جارٍ رفع ومعالجة ${imageFiles.length} صورة معاً...`)
        const form = new FormData()
        form.append('exam_student_id', selectedEnrollment)
        form.append('start_page_number', String(nextPage))
        for (const img of imageFiles) form.append('files', img)
        const result = await api('/uploads/answer-pages-batch', { method: 'POST', body: form })
        const count = Number(result.pages_processed || imageFiles.length)
        nextPage += count
        uploadedPages += count
        lastSheetId = result.answer_sheet_id || lastSheetId
      }

      for (const file of pdfDocs) {
        setUploadStatusText(`جارٍ رفع ملف PDF: ${file.name}...`)
        const form = new FormData()
        form.append('exam_student_id', selectedEnrollment)
        form.append('page_number', String(nextPage))
        form.append('file', file)
        const result = await api('/uploads/answer-document', { method: 'POST', body: form })
        nextPage += Number(result.pages_processed || 0)
        uploadedPages += Number(result.pages_processed || 0)
        lastSheetId = result.answer_sheet_id || result.pages?.[0]?.answer_sheet_id || lastSheetId
      }

      for (const file of textDocs) {
        setUploadStatusText(`جارٍ قراءة وتصحيح ${file.name}...`)
        const form = new FormData()
        form.append('exam_student_id', selectedEnrollment)
        form.append('auto_grade', autoGradeOnUpload ? 'true' : 'false')
        form.append('file', file)
        const result = await api('/uploads/answer-text-document', { method: 'POST', body: form })
        uploadedDocs += 1
        lastSheetId = result.answer_sheet_id
        if (result.grading) lastGrading = result.grading
      }

      if (autoGradeOnUpload && !lastGrading && lastSheetId && (exam?.QuestionCount > 0 || exam?.DocumentCount > 0)) {
        setUploadStatusText('جارٍ استخراج النص وتشغيل التصحيح الآلي...')
        try {
          lastGrading = await api(`/grading/answer-sheets/${lastSheetId}/grade`, { method: 'POST' })
        } catch {
          // Keep upload success even if grading needs manual question setup
        }
      }

      let doneMsg = ''
      if (lastGrading) {
        doneMsg = `✓ تم رفع (${uploadedPages + uploadedDocs}) ملف وتصحيحها آلياً: ${formatNumber(lastGrading.total_suggested_score)} / ${formatNumber(lastGrading.max_marks)} (${formatNumber(lastGrading.percentage)}%)`
      } else if (uploadedDocs) {
        doneMsg = `✓ تم رفع وقراءة ${uploadedDocs} ملف إجابة طالب بنجاح.`
      } else {
        doneMsg = `✓ تم رفع ومعالجة ${uploadedPages} صفحة إجابة بنجاح.`
      }
      setSavedNotice(doneMsg)
      notify(doneMsg, 'success')
      setFiles([])
      setUploadModalOpen(false)
      setPageNumber(String(nextPage))
      await load()
      onChanged?.()
    } catch (err) {
      setError(`${err.message}${uploadedPages || uploadedDocs ? ` (تمت معالجة ${uploadedPages + uploadedDocs} عنصر قبل الخطأ)` : ''}`)
      await load()
    } finally { setUploading(false); setUploadStatusText('') }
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

  const pendingSheetsCount = sheets.filter((s) => s.ProcessingStatus === 'PENDING_REVIEW' || s.ProcessingStatus === 'NOT_PROCESSED').length
  const reviewedSheetsCount = sheets.filter((s) => s.ProcessingStatus === 'REVIEWED').length
  const approvedSheetsCount = sheets.filter((s) => s.ProcessingStatus === 'FINALLY_APPROVED').length

  const visibleSheets = sheets.filter((sheet) => {
    const matchesQuery = !sheetSearch.trim() || `${sheet.FullName} ${sheet.AcademicId}`.toLowerCase().includes(sheetSearch.toLowerCase())
    if (!matchesQuery) return false
    if (sheetFilter === 'pending') return sheet.ProcessingStatus === 'PENDING_REVIEW' || sheet.ProcessingStatus === 'NOT_PROCESSED'
    if (sheetFilter === 'reviewed') return sheet.ProcessingStatus === 'REVIEWED'
    if (sheetFilter === 'approved') return sheet.ProcessingStatus === 'FINALLY_APPROVED'
    return true
  })

  const uploadModes = [
    ['images', 'صور متعددة'],
    ['word', 'Word / نص'],
    ['pdf', 'ملف PDF'],
    ['camera', 'كاميرا'],
  ]

  return (
    <div className="page-stack compact-stack">
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      {savedNotice && <Alert tone="success" onClose={() => setSavedNotice('')}>{savedNotice}</Alert>}
      {batchSummary && (
        <Alert tone="success" onClose={() => setBatchSummary(null)}>
          اكتمل التصحيح الآلي لـ {formatNumber(batchSummary.graded_sheets_count)} ورقة إجابة · متوسط الدرجات المقترحة: {formatNumber(batchSummary.average_suggested_percent)}%
          {batchSummary.missing_sheets_count > 0 ? ` · (${formatNumber(batchSummary.missing_sheets_count)} طالب بدون ورقة مرفوعة)` : ''}
        </Alert>
      )}
      {!enrollments.length && <Alert tone="warning">اربط الطلاب بالاختبار أولاً من خطوة «الطلاب» قبل رفع أوراق الإجابة.</Alert>}
      {!canAutoGrade && <Alert tone="warning">لا توجد أسئلة أو ملفات اختبار بعد. ارفع ورقة الاختبار ونموذج الإجابة أو أضف الأسئلة أولاً.</Alert>}

      <Card
        title={`أوراق إجابات الطلاب (${sheets.length})`}
        subtitle="ارفع إجابات الطلاب أو شغّل التصحيح الآلي الجماعي ثم افتح أي ورقة للمراجعة."
        action={user.role_name !== 'Reviewer' ? (
          <div className="inline-actions">
            <Button variant="secondary" disabled={gradingAll || !sheets.length || !canAutoGrade} onClick={gradeAllSheets}>
              {gradingAll ? 'جارٍ التصحيح...' : `⚡ تصحيح الكل (${sheets.length})`}
            </Button>
            <Button disabled={!enrollments.length} onClick={() => openUploadFor()}>
              ＋ رفع إجابة طالب
            </Button>
          </div>
        ) : null}
      >
        {sheets.length > 0 && (
          <div className="filter-toolbar">
            <div className="search-field"><span>⌕</span><input value={sheetSearch} onChange={(e) => setSheetSearch(e.target.value)} placeholder="ابحث باسم الطالب أو الرقم الأكاديمي..." /></div>
            <div className="filter-pills">
              {[
                ['all', `الكل (${sheets.length})`],
                ['pending', `بانتظار المراجعة (${pendingSheetsCount})`],
                ['reviewed', `تمت المراجعة (${reviewedSheetsCount})`],
                ['approved', `معتمدة نهائياً (${approvedSheetsCount})`],
              ].map(([key, label]) => (
                <button key={key} type="button" className={`filter-pill ${sheetFilter === key ? 'active' : ''}`} onClick={() => setSheetFilter(key)}>{label}</button>
              ))}
            </div>
          </div>
        )}
        {visibleSheets.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>الطالب</th>
                  <th>الرقم الأكاديمي</th>
                  <th>الصفحات</th>
                  <th>المصححة</th>
                  <th>الدرجة</th>
                  <th>الحالة</th>
                  <th>الإجراءات</th>
                </tr>
              </thead>
              <tbody>{visibleSheets.map((sheet) => (
                <tr key={sheet.AnswerSheetId}>
                  <td><strong>{sheet.FullName}</strong><small className="cell-sub">ورقة #{sheet.AnswerSheetId}</small></td>
                  <td>{sheet.AcademicId}</td>
                  <td>{formatNumber(sheet.PageCount)}</td>
                  <td>{formatNumber(sheet.GradedCount || 0)} / {formatNumber(sheet.AnswerCount)}</td>
                  <td>
                    <span className={`score-badge ${sheet.GradedCount > 0 ? 'score-badge-ready' : ''}`}>
                      {sheet.GradedCount > 0 ? `${formatNumber(sheet.ProvisionalScore)} / ${formatNumber(exam?.AllocatedQuestionMarks || exam?.TotalMarks)}` : '—'}
                    </span>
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
                          {gradingSheetId === sheet.AnswerSheetId ? 'تصحيح...' : '⚡ تصحيح'}
                        </Button>
                      )}
                      <Button size="sm" onClick={() => onOpenSheet(sheet.AnswerSheetId)}>مراجعة ←</Button>
                    </div>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : (
          <Empty
            title={sheets.length ? 'لا توجد أوراق مطابقة للتصفية' : 'لا توجد أوراق إجابة مرفوعة بعد'}
            detail={sheets.length ? 'جرّب تغيير البحث أو إزالة الفلتر.' : 'اضغط «＋ رفع إجابة طالب» أعلاه لرفع ملف Word أو PDF أو صور إجابة الطالب.'}
          />
        )}
      </Card>

      {pendingEnrollments.length > 0 && (
        <Card title={`طلاب بانتظار رفع الإجابة (${pendingEnrollments.length})`} subtitle="ارفع ملف إجابة الطالب مباشرة أو أنشئ ورقة إدخال يدوي.">
          <div className="enrolled-list">
            {pendingEnrollments.map((item) => (
              <div className="enrolled-item" key={item.ExamStudentId}>
                <span className="avatar-small">{item.FullName?.trim()?.charAt(0) || 'ط'}</span>
                <span className="enrolled-name"><strong>{item.FullName}</strong><small>{item.AcademicId}</small></span>
                {user.role_name !== 'Reviewer' && (
                  <div className="inline-actions">
                    <Button size="sm" onClick={() => openUploadFor(item.ExamStudentId)}>＋ رفع إجابة</Button>
                    <Button size="sm" variant="ghost" onClick={() => createManualSheet(item)}>إدخال يدوي</Button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}

      {uploadModalOpen && user.role_name !== 'Reviewer' && (
        <Modal title="رفع إجابة طالب" subtitle="اختر الطالب وطريقة الرفع، وسيقرأ النظام الإجابات ويصححها تلقائياً." onClose={() => !uploading && setUploadModalOpen(false)} wide>
          <form className="form-stack" onSubmit={upload}>
            {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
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
              {uploadMode !== 'word' && (
                <Field label="رقم أول صفحة"><input type="number" min="1" required value={pageNumber} onChange={(e) => setPageNumber(e.target.value)} /></Field>
              )}
            </div>

            <div className="segmented-tabs" role="tablist" aria-label="نوع ملف الإجابة">
              {uploadModes.map(([key, label]) => (
                <button key={key} type="button" role="tab" aria-selected={uploadMode === key} className={uploadMode === key ? 'active' : ''} onClick={() => setUploadMode(key)}>
                  {label}
                </button>
              ))}
            </div>

            <div
              className={`dropzone-box ${dragActive ? 'dropzone-active' : ''}`}
              onDragOver={(e) => { e.preventDefault(); setDragActive(true) }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(e) => {
                e.preventDefault()
                setDragActive(false)
                addFiles(e.dataTransfer?.files)
              }}
            >
              {uploadMode === 'images' && (
                <>
                  <strong>اختر صورة أو عدة صور لإجابة الطالب معاً (أو اسحبها هنا)</strong>
                  <small>PNG, JPG, WEBP — تُرتّب وتُرفع دفعة واحدة حتى 30 صورة</small>
                  <input id="answer-page-files" type="file" accept="image/*" multiple onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
                </>
              )}
              {uploadMode === 'word' && (
                <>
                  <strong>اختر ملف إجابة الطالب بصيغة Word أو نص (DOCX / TXT)</strong>
                  <small>يُستخرج النص بدقة 100% ويُوزّع على الأسئلة تلقائياً</small>
                  <input id="answer-page-word" type="file" accept=".docx,.txt,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain" onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
                </>
              )}
              {uploadMode === 'pdf' && (
                <>
                  <strong>اختر ملف إجابات الطالب بصيغة PDF</strong>
                  <small>يدعم PDF النصي والممسوح ضوئياً (حتى 30 صفحة)</small>
                  <input id="answer-page-pdf" type="file" accept="application/pdf,.pdf" onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
                </>
              )}
              {uploadMode === 'camera' && (
                <>
                  <strong>التصوير مباشرة بكاميرا الهاتف أو الجهاز</strong>
                  <small>يمكنك إضافة عدة لقطات متتالية قبل الضغط على الرفع</small>
                  <input id="answer-page-camera" type="file" accept="image/*" capture="environment" onChange={(e) => { addFiles(e.target.files); e.target.value = '' }} />
                </>
              )}
            </div>

            {files.length > 0 && (
              <div className="selected-files">
                <div className="inline-actions" style={{ justifyContent: 'space-between' }}>
                  <strong>الملفات المختارة للرفع ({files.length})</strong>
                  <Button type="button" size="sm" variant="danger-ghost" onClick={() => setFiles([])}>مسح الكل</Button>
                </div>
                <div className="file-chip-list">
                  {files.map((item, index) => (
                    <span className="file-chip" key={`${item.name}-${index}`}>
                      {index + 1}. {item.name} ({(item.size / 1024 / 1024).toFixed(2)} MB)
                      <button type="button" aria-label="إزالة الملف" onClick={() => removeSelectedFile(index)}>×</button>
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div className="form-actions split-actions">
              <label className="check-line">
                <input type="checkbox" checked={autoGradeOnUpload} onChange={(e) => setAutoGradeOnUpload(e.target.checked)} />
                تشغيل التصحيح الآلي فوراً بعد الرفع
              </label>
              <div className="inline-actions">
                <Button type="button" variant="secondary" disabled={uploading} onClick={() => setUploadModalOpen(false)}>إلغاء</Button>
                <Button type="submit" disabled={uploading || !files.length || !selectedEnrollment}>
                  {uploading ? (uploadStatusText || 'جارٍ الرفع والتصحيح...') : `رفع ${files.length || ''} ملف ${autoGradeOnUpload ? 'وتصحيح' : 'وحفظ'}`}
                </Button>
              </div>
            </div>
          </form>
        </Modal>
      )}
    </div>
  )
}

function ExamDocumentsPanel({ examId, exam, user, notify, onChanged, onGoToQuestions }) {
  const [documents, setDocuments] = useState([])
  const [examPapers, setExamPapers] = useState([])
  const [modelAnswers, setModelAnswers] = useState([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState('')
  const [extracting, setExtracting] = useState(false)
  const [savingBulk, setSavingBulk] = useState(false)
  const [savedNotice, setSavedNotice] = useState('')
  const [drafts, setDrafts] = useState(null)
  const [extractMeta, setExtractMeta] = useState(null)
  const [error, setError] = useState('')

  const sortFilesNaturally = (list) => [...list].sort((a, b) => a.name.localeCompare(b.name, 'ar', { numeric: true, sensitivity: 'base' }))
  const appendDocFiles = (setter, fileList) => {
    const incoming = Array.from(fileList || [])
    if (!incoming.length) return
    setter((current) => sortFilesNaturally([...current, ...incoming]))
  }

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
    const fileList = type === 'EXAM_PAPER' ? examPapers : modelAnswers
    if (!fileList.length) return
    setBusy(type); setError(''); setSavedNotice('')
    try {
      const form = new FormData()
      form.append('exam_id', String(examId))
      form.append('document_type', type)
      for (const f of fileList) form.append('files', f)
      const res = await api('/uploads/exam-documents', { method: 'POST', body: form })
      if (type === 'EXAM_PAPER') setExamPapers([])
      else setModelAnswers([])
      const input = document.getElementById(type === 'EXAM_PAPER' ? 'exam-paper-file' : 'model-answer-file')
      if (input) input.value = ''
      const label = type === 'EXAM_PAPER' ? 'ورقة الاختبار' : 'نموذج الإجابة'
      const msg = fileList.length > 1
        ? `✓ تم رفع ودمج ${fileList.length} ملفات لـ ${label} وحفظها بنجاح (${res.filename || ''}).`
        : `✓ تم رفع وحفظ ${label} بنجاح.`
      setSavedNotice(msg)
      notify(msg, 'success')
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
  const hasExamPaper = documents.some((d) => d.DocumentType === 'EXAM_PAPER')
  const hasModelAnswer = documents.some((d) => d.DocumentType === 'MODEL_ANSWER')
  const draftTotalMarks = (drafts || []).reduce((sum, q) => sum + (Number(q.max_marks) || 0), 0)
  const examTotalMarks = Number(exam?.TotalMarks || 0)
  const overBudget = examTotalMarks > 0 && draftTotalMarks > examTotalMarks + 0.001

  if (loading) return <Loading />

  return (
    <div className="page-stack compact-stack">
      <div className="substep-bar" role="status">
        <div className={`substep-item ${!drafts ? 'substep-active' : 'substep-done'}`}>
          <span>{drafts ? '✓' : '1'}</span>
          <strong>رفع ملفات الاختبار</strong>
        </div>
        <div className="substep-sep" aria-hidden="true">←</div>
        <div className={`substep-item ${drafts ? 'substep-active' : ''}`}>
          <span>2</span>
          <strong>مراجعة وحفظ الأسئلة المستخرجة</strong>
        </div>
      </div>

      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      {savedNotice && <Alert tone="success" onClose={() => setSavedNotice('')}>{savedNotice}</Alert>}

      {/* STEP 2: Dedicated, focused Extracted Questions Review View (hides upload & files clutter) */}
      {drafts !== null ? (
        <div className="page-stack compact-stack">
          <div className="extract-review-bar">
            <div className="extract-review-meta">
              <Button size="sm" variant="ghost" onClick={() => setDrafts(null)}>→ العودة إلى الملفات</Button>
              <div className="extract-summary-chips">
                <span className="summary-chip">الأسئلة المستخرجة: <b>{formatNumber(drafts.length)}</b></span>
                <span className={`summary-chip ${overBudget ? 'summary-chip-danger' : 'summary-chip-ok'}`}>
                  مجموع الدرجات: <b>{formatNumber(draftTotalMarks)}</b>{examTotalMarks > 0 ? ` / ${formatNumber(examTotalMarks)}` : ''}
                </span>
                {extractMeta && (
                  <span className="summary-chip">المصدر: <b>{[extractMeta.exam_document, extractMeta.model_document].filter(Boolean).join(' + ')}</b></span>
                )}
              </div>
            </div>
            <div className="inline-actions">
              <Button size="sm" variant="secondary" disabled={extracting || savingBulk} onClick={extractQuestions}>
                {extracting ? 'جارٍ إعادة التحليل...' : '↻ إعادة الاستخراج'}
              </Button>
              <Button size="sm" variant="success" disabled={savingBulk || !drafts.length} onClick={saveExtractedQuestions}>
                {savingBulk ? 'جارٍ الحفظ...' : `✓ اعتماد وحفظ (${drafts.length}) سؤال`}
              </Button>
            </div>
          </div>

          {overBudget && (
            <Alert tone="warning">
              مجموع درجات الأسئلة المستخرجة ({formatNumber(draftTotalMarks)}) يتجاوز الدرجة الكلية للاختبار ({formatNumber(examTotalMarks)}). عدّل درجات الأسئلة أدناه أو ارفع الدرجة الكلية للاختبار قبل الحفظ.
            </Alert>
          )}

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
                        <input type="number" min="0.01" step="any" value={q.max_marks} onChange={(e) => updateDraft(idx, { max_marks: e.target.value })} />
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
                        <div className="question-key-preview">
                          <strong>معايير التصحيح المستخرجة ({q.rubric_criteria.length}):</strong>{' '}
                          {q.rubric_criteria.map((c) => `${c.criterion_title} (${formatNumber(c.allocated_marks)} د)`).join(' · ')}
                        </div>
                      )}
                    </>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <Card>
              <Empty title="لم تُستخرج أسئلة من الملفات" detail="تأكد أن الملف يحتوي على أسئلة واضحة أو أضف الأسئلة يدوياً من خطوة «الأسئلة»." />
              <div className="form-actions" style={{ justifyContent: 'center', marginTop: 12 }}>
                <Button variant="secondary" onClick={() => setDrafts(null)}>→ العودة إلى الملفات</Button>
                <Button onClick={() => onGoToQuestions?.()}>الانتقال لإضافة الأسئلة يدوياً</Button>
              </div>
            </Card>
          )}
        </div>
      ) : (
        /* STEP 1: Clean Upload + Saved Files List with 1 primary Extract button */
        <>
          {user.role_name !== 'Reviewer' && (
            <div className="document-upload-grid">
              <Card
                title="ورقة الاختبار"
                subtitle="PDF أو Word (DOCX) أو نص أو عدة صور معاً."
                action={hasExamPaper ? <span className="status status-success">✓ مرفوعة</span> : <span className="status status-neutral">غير مرفوعة</span>}
              >
                <form className="form-stack" onSubmit={(event) => { event.preventDefault(); uploadDocument('EXAM_PAPER') }}>
                  <Field label="اختيار ملف أو عدة صور">
                    <input id="exam-paper-file" type="file" accept=".pdf,.docx,.txt,image/*" multiple onChange={(e) => { appendDocFiles(setExamPapers, e.target.files); e.target.value = '' }} />
                  </Field>
                  {examPapers.length > 0 && (
                    <div className="file-chip-list">
                      {examPapers.map((f, idx) => (
                        <span className="file-chip" key={`${f.name}-${idx}`}>
                          {idx + 1}. {f.name}
                          <button type="button" onClick={() => setExamPapers((cur) => cur.filter((_, i) => i !== idx))}>×</button>
                        </span>
                      ))}
                    </div>
                  )}
                  <Button type="submit" variant={examPapers.length ? 'primary' : 'secondary'} disabled={!examPapers.length || busy === 'EXAM_PAPER'}>
                    {busy === 'EXAM_PAPER' ? 'جارٍ الرفع والحفظ...' : `رفع وحفظ ورقة الاختبار${examPapers.length > 1 ? ` (${examPapers.length})` : ''}`}
                  </Button>
                </form>
              </Card>
              <Card
                title="نموذج الإجابة"
                subtitle="PDF أو Word (DOCX) أو نص أو عدة صور معاً."
                action={hasModelAnswer ? <span className="status status-success">✓ مرفوع</span> : <span className="status status-neutral">غير مرفوع</span>}
              >
                <form className="form-stack" onSubmit={(event) => { event.preventDefault(); uploadDocument('MODEL_ANSWER') }}>
                  <Field label="اختيار ملف أو عدة صور">
                    <input id="model-answer-file" type="file" accept=".pdf,.docx,.txt,image/*" multiple onChange={(e) => { appendDocFiles(setModelAnswers, e.target.files); e.target.value = '' }} />
                  </Field>
                  {modelAnswers.length > 0 && (
                    <div className="file-chip-list">
                      {modelAnswers.map((f, idx) => (
                        <span className="file-chip" key={`${f.name}-${idx}`}>
                          {idx + 1}. {f.name}
                          <button type="button" onClick={() => setModelAnswers((cur) => cur.filter((_, i) => i !== idx))}>×</button>
                        </span>
                      ))}
                    </div>
                  )}
                  <Button type="submit" variant={modelAnswers.length ? 'primary' : 'secondary'} disabled={!modelAnswers.length || busy === 'MODEL_ANSWER'}>
                    {busy === 'MODEL_ANSWER' ? 'جارٍ الرفع والحفظ...' : `رفع وحفظ نموذج الإجابة${modelAnswers.length > 1 ? ` (${modelAnswers.length})` : ''}`}
                  </Button>
                </form>
              </Card>
            </div>
          )}

          <Card
            title={`الملفات المحفوظة للاختبار (${documents.length})`}
            subtitle="بعد رفع ورقة الاختبار ونموذج الإجابة، اضغط «استخراج الأسئلة» لفتح شاشة المراجعة والحفظ."
            action={user.role_name !== 'Reviewer' && documents.length > 0 ? (
              <Button onClick={extractQuestions} disabled={extracting}>
                {extracting ? 'جارٍ تحليل الملفات...' : '⚡ استخراج الأسئلة ومفتاح الإجابة'}
              </Button>
            ) : null}
          >
            {documents.length ? <div className="document-list">{documents.map((item) => (
              <div className="document-list-item" key={item.DocumentId}>
                <span className="document-type-chip">{docTypeLabels[item.DocumentType] || item.DocumentType}</span>
                <div className="document-file-meta"><strong>{item.OriginalFilename}</strong><small>{(item.FileSizeBytes / 1024 / 1024).toFixed(2)} MB · {new Date(item.CreatedAt).toLocaleString('ar')}</small></div>
                <div className="inline-actions">
                  <Button size="sm" variant="secondary" onClick={() => downloadFile(`/uploads/exam-documents/${item.DocumentId}`, item.OriginalFilename)}>فتح / تنزيل</Button>
                  {user.role_name !== 'Reviewer' && <Button size="sm" variant="danger-ghost" onClick={() => deleteDocument(item)}>حذف</Button>}
                </div>
              </div>
            ))}</div> : <Empty title="لم تُرفع ملفات بعد" detail="ارفع ورقة الاختبار ونموذج الإجابة من البطاقتين أعلاه لتفعيل الاستخراج التلقائي للأسئلة." />}
          </Card>
        </>
      )}
    </div>
  )
}

function ResultsTab({ examId, user, notify, onOpenSheet }) {
  const [data, setData] = useState(null)
  const [analytics, setAnalytics] = useState(null)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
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
  const items = data?.items || []
  const approvedTotal = items.filter((item) => item.final_score !== null).length
  const reviewedTotal = items.filter((item) => item.final_score === null && item.ProcessingStatus === 'REVIEWED').length
  const pendingTotal = items.filter((item) => item.final_score === null && item.AnswerSheetId !== null && item.ProcessingStatus !== 'REVIEWED').length
  const missingTotal = items.filter((item) => item.AnswerSheetId === null).length
  const unapprovedTotal = items.length - approvedTotal
  const filteredItems = items.filter((item) => {
    const matchesSearch = !search.trim() || `${item.FullName} ${item.AcademicId}`.toLowerCase().includes(search.toLowerCase())
    if (!matchesSearch) return false
    if (statusFilter === 'final') return item.final_score !== null
    if (statusFilter === 'reviewed') return item.final_score === null && item.ProcessingStatus === 'REVIEWED'
    if (statusFilter === 'pending') return item.final_score === null && item.AnswerSheetId !== null && item.ProcessingStatus !== 'REVIEWED'
    if (statusFilter === 'missing') return item.AnswerSheetId === null
    return true
  })

  return (
    <div className="page-stack compact-stack">
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      {user?.role_name === 'Teacher' && reviewedTotal > 0 && (
        <Alert tone="info">
          توجد {formatNumber(reviewedTotal)} ورقة في حالة «تمت مراجعة المعلم» — لتحويلها إلى «معتمد نهائياً» في التقارير، يُسجَّل الدخول بحساب مسؤول النظام (Admin) والضغط على «✓ اعتماد النتائج الجاهزة».
        </Alert>
      )}
      <div className="stats-grid stats-grid-five">
        <div className="mini-stat"><span>الطلاب المسجلون</span><strong>{formatNumber(data?.enrolled_count)}</strong></div>
        <div className="mini-stat"><span>معتمد نهائياً</span><strong className="text-success">{formatNumber(approvedTotal)}</strong></div>
        <div className="mini-stat"><span>تمت مراجعة المعلم</span><strong className="text-info">{formatNumber(reviewedTotal)}</strong></div>
        <div className="mini-stat"><span>متوسط المعتمد</span><strong>{analytics?.summary?.average_final_percent == null ? '—' : `${formatNumber(analytics.summary.average_final_percent)}%`}</strong></div>
        <div className="mini-stat"><span>نسبة النجاح</span><strong>{analytics?.summary?.pass_rate_percent == null ? '—' : `${formatNumber(analytics.summary.pass_rate_percent)}%`}</strong></div>
      </div>

      <Card
        title="كشف درجات الاختبار"
        subtitle="الدرجة المصححة تظهر فوراً بعد التصحيح، وتنتقل إلى «تمت مراجعة المعلم» بعد تأكيدك، ثم «معتمد نهائياً» بعد اعتماد المسؤول."
        action={
          <div className="inline-actions">
            {user?.role_name === 'Admin' && unapprovedTotal > 0 && (
              <Button size="sm" variant="success" disabled={approvingAll} onClick={approveAllReady}>
                {approvingAll ? 'جارٍ الاعتماد...' : '✓ اعتماد النتائج الجاهزة'}
              </Button>
            )}
            <Button size="sm" variant="secondary" onClick={() => downloadFile(`/reports/exams/${examId}/export?format=xlsx`, `madar-exam-${examId}.xlsx`)}>⬇ Excel</Button>
            <Button size="sm" variant="secondary" onClick={() => downloadFile(`/reports/exams/${examId}/export?format=csv`, `madar-exam-${examId}.csv`)}>⬇ CSV</Button>
          </div>
        }
      >
        {items.length > 0 && (
          <div className="filter-toolbar">
            <div className="search-field"><span>⌕</span><input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="ابحث باسم الطالب أو الرقم الأكاديمي..." /></div>
            <div className="filter-pills">
              {[
                ['all', `الكل (${items.length})`],
                ['final', `معتمد نهائياً (${approvedTotal})`],
                ['reviewed', `راجعه المعلم (${reviewedTotal})`],
                ['pending', `قيد المراجعة (${pendingTotal})`],
                ['missing', `بدون ورقة (${missingTotal})`],
              ].map(([key, label]) => (
                <button key={key} type="button" className={`filter-pill ${statusFilter === key ? 'active' : ''}`} onClick={() => setStatusFilter(key)}>{label}</button>
              ))}
            </div>
          </div>
        )}
        {filteredItems.length ? <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>الطالب</th>
                <th>الرقم الأكاديمي</th>
                <th>الإنجاز</th>
                <th>الدرجة الحالية</th>
                <th>الدرجة النهائية</th>
                <th>الحالة</th>
                <th />
              </tr>
            </thead>
            <tbody>{filteredItems.map((item) => (
              <tr key={item.StudentId}>
                <td><strong>{item.FullName}</strong></td>
                <td>{item.AcademicId}</td>
                <td>
                  <div className="progress-cell">
                    <span>{item.approved_count}/{item.question_count}</span>
                    <div className="progress-track"><i style={{ width: `${item.completion_percent}%` }} /></div>
                  </div>
                </td>
                <td>
                  <span className="score-badge">
                    {item.provisional_score === null || item.provisional_score === undefined
                      ? '—'
                      : `${formatNumber(item.provisional_score)} / ${formatNumber(data.exam.TotalMarks)}`}
                  </span>
                </td>
                <td>
                  <strong className={item.final_score !== null ? 'text-success' : item.ProcessingStatus === 'REVIEWED' ? 'text-info' : 'muted-text'}>
                    {item.final_score !== null
                      ? `${formatNumber(item.final_score)} / ${formatNumber(data.exam.TotalMarks)}`
                      : item.ProcessingStatus === 'REVIEWED'
                        ? 'بانتظار اعتماد المسؤول'
                        : 'قيد المراجعة'}
                  </strong>
                </td>
                <td><Status value={item.result_status} /></td>
                <td>
                  {item.AnswerSheetId && onOpenSheet && (
                    <Button size="sm" variant="ghost" onClick={() => onOpenSheet(item.AnswerSheetId)}>مراجعة ←</Button>
                  )}
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div> : <Empty title={items.length ? 'لا توجد نتائج مطابقة للتصفية' : 'لا توجد نتائج بعد'} detail={items.length ? 'جرّب مسح البحث أو اختيار «الكل».' : 'اربط الطلاب بالاختبار وارفع أوراق الإجابة ثم شغّل التصحيح.'} />}
      </Card>
    </div>
  )
}

export default function ExamWorkspace({ examId, user, onBack, notify, initialSheetId }) {
  const [exam, setExam] = useState(null)
  const [tab, setTab] = useState(initialSheetId ? 'sheets' : 'overview')
  const [sheetId, setSheetId] = useState(initialSheetId || null)
  const [loading, setLoading] = useState(true)
  const [editOpen, setEditOpen] = useState(false)
  const [editForm, setEditForm] = useState({ title: '', subject_name: '', exam_date: '', total_marks: '' })
  const [savingExam, setSavingExam] = useState(false)
  const [editError, setEditError] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try { setExam(await api(`/academic/exams/${examId}`)) }
    catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [examId])
  useEffect(() => { load() }, [load])

  const openEditExam = () => {
    if (!exam) return
    setEditForm({
      title: exam.Title || '',
      subject_name: exam.SubjectName || '',
      exam_date: exam.ExamDate ? String(exam.ExamDate).slice(0, 10) : '',
      total_marks: String(exam.TotalMarks ?? ''),
    })
    setEditError('')
    setEditOpen(true)
  }

  const saveEditExam = async (event) => {
    event.preventDefault()
    setSavingExam(true); setEditError('')
    try {
      await api(`/academic/exams/${examId}`, {
        method: 'PATCH',
        body: {
          title: editForm.title.trim(),
          subject_name: editForm.subject_name.trim(),
          exam_date: editForm.exam_date || null,
          total_marks: Number(editForm.total_marks),
        },
      })
      setEditOpen(false)
      notify(`✓ تم حفظ تعديلات الاختبار (الدرجة الكلية: ${formatNumber(Number(editForm.total_marks))}) بنجاح.`, 'success')
      await load()
    } catch (err) { setEditError(err.message) }
    finally { setSavingExam(false) }
  }

  const openSheet = (id) => { setSheetId(id); setTab('review') }
  const tabs = [
    { key: 'overview', label: 'نظرة عامة', step: null, done: false },
    { key: 'files', label: 'الملفات والاستخراج', step: '1', done: (exam?.DocumentCount || 0) > 0 },
    { key: 'questions', label: `الأسئلة (${exam?.QuestionCount || 0})`, step: '2', done: (exam?.QuestionCount || 0) > 0 },
    { key: 'enrollments', label: `الطلاب (${exam?.EnrolledCount || 0})`, step: '3', done: (exam?.EnrolledCount || 0) > 0 },
    { key: 'sheets', label: `التصحيح (${exam?.SheetCount || 0})`, step: '4', done: (exam?.SheetCount || 0) > 0 },
    { key: 'results', label: 'النتائج', step: '5', done: false },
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
      <nav className="tabs-nav stepper-tabs" aria-label="أقسام الاختبار">
        {tabs.map((item) => (
          <button key={item.key} className={tab === item.key ? 'active' : ''} onClick={() => setTab(item.key)}>
            {item.step && <span className={`tab-step-dot ${item.done ? 'done' : ''}`}>{item.done ? '✓' : item.step}</span>}
            <span>{item.label}</span>
          </button>
        ))}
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
          <Card
            title="ملخص الاختبار"
            subtitle="بيانات محفوظة في قاعدة البيانات."
            action={user?.role_name !== 'Reviewer' ? <Button size="sm" variant="secondary" onClick={openEditExam}>✎ تعديل الاختبار والدرجة</Button> : null}
          >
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
      {tab === 'files' && <ExamDocumentsPanel examId={examId} exam={exam} user={user} notify={notify} onChanged={load} onGoToQuestions={() => setTab('questions')} />}
      {tab === 'questions' && <QuestionsTab examId={examId} user={user} notify={notify} onChanged={load} />}
      {tab === 'enrollments' && <EnrollmentTab examId={examId} user={user} notify={notify} onChanged={load} />}
      {tab === 'sheets' && <SheetsTab examId={examId} exam={exam} user={user} notify={notify} onOpenSheet={openSheet} onChanged={load} />}
      {tab === 'results' && <ResultsTab examId={examId} user={user} notify={notify} onOpenSheet={openSheet} />}

      {editOpen && (
        <Modal title="تعديل بيانات الاختبار" subtitle="يمكنك تعديل اسم الاختبار والمادة والتاريخ والدرجة الكلية (مثل 40 أو 100)." onClose={() => setEditOpen(false)}>
          <form className="form-stack" onSubmit={saveEditExam}>
            {editError && <Alert tone="danger">{editError}</Alert>}
            <Field label="اسم الاختبار"><input required minLength="2" maxLength="200" value={editForm.title} onChange={(e) => setEditForm({ ...editForm, title: e.target.value })} /></Field>
            <Field label="المادة / اسم المقرر"><input required minLength="2" maxLength="200" value={editForm.subject_name} onChange={(e) => setEditForm({ ...editForm, subject_name: e.target.value })} /></Field>
            <div className="form-row">
              <Field label="تاريخ الاختبار"><DateSelect value={editForm.exam_date} onChange={(val) => setEditForm({ ...editForm, exam_date: val })} /></Field>
              <Field label="الدرجة الكلية"><input required type="number" min="0.01" step="any" value={editForm.total_marks} onChange={(e) => setEditForm({ ...editForm, total_marks: e.target.value })} placeholder="مثال: 40 أو 100" /></Field>
            </div>
            <div className="form-actions">
              <Button type="button" variant="secondary" onClick={() => setEditOpen(false)}>إلغاء</Button>
              <Button type="submit" disabled={savingExam}>{savingExam ? 'جارٍ الحفظ...' : '✓ حفظ التعديلات'}</Button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  )
}
