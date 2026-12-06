import { formatNumber } from '../lib/format'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, apiBlob } from '../lib/api'
import { Alert, Button, Card, Empty, Field, Loading, Modal, Status } from '../components/common'

function clamp(value, min = 0, max = 1) {
  return Math.min(max, Math.max(min, value))
}

function RegionModal({ answer, pages, existing, onClose, onSaved }) {
  const [pageId, setPageId] = useState(pages[0]?.PageId ? String(pages[0].PageId) : '')
  const [imageUrl, setImageUrl] = useState('')
  const [imageBusy, setImageBusy] = useState(false)
  const [selection, setSelection] = useState(null)
  const [dragging, setDragging] = useState(false)
  const start = useRef(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let active = true
    let objectUrl = ''
    if (!pageId) { setImageUrl(''); return undefined }
    setImageBusy(true); setError('')
    apiBlob(`/uploads/pages/${pageId}/image?variant=original`)
      .then((blob) => {
        if (!active) return
        objectUrl = URL.createObjectURL(blob)
        setImageUrl(objectUrl)
      })
      .catch((err) => { if (active) setError(err.message) })
      .finally(() => { if (active) setImageBusy(false) })
    return () => {
      active = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [pageId])

  const point = (event) => {
    const rect = event.currentTarget.getBoundingClientRect()
    return {
      x: clamp((event.clientX - rect.left) / rect.width),
      y: clamp((event.clientY - rect.top) / rect.height),
    }
  }
  const begin = (event) => {
    if (!imageUrl) return
    event.preventDefault()
    event.currentTarget.setPointerCapture?.(event.pointerId)
    const p = point(event)
    start.current = p
    setSelection({ x: p.x, y: p.y, width: 0, height: 0 })
    setDragging(true)
  }
  const move = (event) => {
    if (!dragging || !start.current) return
    const p = point(event)
    const x = Math.min(start.current.x, p.x)
    const y = Math.min(start.current.y, p.y)
    setSelection({
      x, y,
      width: Math.abs(p.x - start.current.x),
      height: Math.abs(p.y - start.current.y),
    })
  }
  const end = () => setDragging(false)

  const saveRegion = async (fullPage = false) => {
    if (!pageId) return
    if (!fullPage && (!selection || selection.width < 0.01 || selection.height < 0.01)) {
      setError('حدد مساحة الإجابة بالسحب على الصورة، أو اختر ربط الصفحة كاملة.')
      return
    }
    setSaving(true); setError('')
    const nextOrder = Math.max(0, ...existing.map((item) => Number(item.SegmentOrder) || 0)) + 1
    const body = {
      page_id: Number(pageId),
      segment_order: nextOrder,
      region_x: fullPage ? null : Number(selection.x.toFixed(6)),
      region_y: fullPage ? null : Number(selection.y.toFixed(6)),
      region_width: fullPage ? null : Number(selection.width.toFixed(6)),
      region_height: fullPage ? null : Number(selection.height.toFixed(6)),
    }
    try {
      await api(`/answers/${answer.AnswerId}/regions`, { method: 'POST', body })
      await onSaved()
      onClose()
    } catch (err) { setError(err.message) }
    finally { setSaving(false) }
  }

  return (
    <Modal title={`ربط منطقة الإجابة · السؤال ${answer.QuestionNumber}`} subtitle="اختر صفحة الطالب واسحب لتحديد منطقة الإجابة فقط. الإحداثيات تحفظ كنسب من أبعاد الصورة." onClose={onClose} wide>
      <div className="form-stack">
        {error && <Alert tone="danger">{error}</Alert>}
        <Field label="صفحة الإجابة">
          <select value={pageId} onChange={(e) => { setPageId(e.target.value); setSelection(null) }}>
            {pages.map((page) => <option key={page.PageId} value={page.PageId}>الصفحة {page.PageNumber} · #{page.PageId}</option>)}
          </select>
        </Field>
        <div className="crop-instructions">اسحب بالماوس أو اللمس حول إجابة السؤال. يمكنك ربط أكثر من منطقة إذا كانت الإجابة موزعة على صفحات متعددة.</div>
        <div className="region-canvas-wrap">
          {imageBusy ? <Loading label="جارٍ تحميل صورة الصفحة..." /> : imageUrl ? (
            <div
              className="region-image-wrap"
              onPointerDown={begin}
              onPointerMove={move}
              onPointerUp={end}
              onPointerCancel={end}
              style={{ touchAction: 'none' }}
            >
              <img src={imageUrl} alt={`صفحة الإجابة ${pageId}`} draggable="false" />
              {selection && <div className="selection-box" style={{
                left: `${selection.x * 100}%`, top: `${selection.y * 100}%`,
                width: `${selection.width * 100}%`, height: `${selection.height * 100}%`,
              }} />}
            </div>
          ) : <Empty title="تعذر عرض الصورة" detail={error || 'لا توجد صورة أصلية لهذه الصفحة.'} />}
        </div>
        <div className="form-actions split-actions">
          <Button variant="secondary" onClick={onClose}>إلغاء</Button>
          <div className="inline-actions">
            <Button variant="secondary" disabled={saving || !pageId} onClick={() => saveRegion(true)}>ربط الصفحة كاملة</Button>
            <Button disabled={saving || !pageId} onClick={() => saveRegion(false)}>{saving ? 'جارٍ الحفظ...' : 'حفظ المنطقة المحددة'}</Button>
          </div>
        </div>
      </div>
    </Modal>
  )
}

function modelKeySummary(answer, question) {
  if (['MULTIPLE_CHOICE', 'TRUE_FALSE'].includes(answer.QuestionType)) {
    const correct = (question?.choices || []).find((c) => Boolean(c.IsCorrect))
    return correct ? `الإجابة الصحيحة: ${correct.ChoiceLabel} — ${correct.ChoiceText}` : null
  }
  if (question?.accepted_answers?.length) {
    return `الإجابات المقبولة: ${question.accepted_answers.map((a) => a.AnswerText).join(' / ')}`
  }
  if (answer.ModelAnswer || question?.ModelAnswer) {
    return `الإجابة النموذجية: ${answer.ModelAnswer || question.ModelAnswer}`
  }
  return null
}

function AnswerCard({ answer, question, pages, user, notify, refresh }) {
  const [text, setText] = useState(answer.EditedText ?? answer.ExtractedText ?? '')
  const [choiceId, setChoiceId] = useState(answer.SelectedChoiceId ? String(answer.SelectedChoiceId) : '')
  const [isEmpty, setIsEmpty] = useState(Boolean(answer.IsEmptyAnswer))
  const [regions, setRegions] = useState([])
  const [regionOpen, setRegionOpen] = useState(false)
  const [busy, setBusy] = useState('')
  const [savedFeedback, setSavedFeedback] = useState(null)
  const [adjustOpen, setAdjustOpen] = useState(false)
  const [score, setScore] = useState(answer.AdjustedScore ?? answer.SuggestedScore ?? '')
  const [justification, setJustification] = useState(answer.TeacherJustification || 'تعديل الدرجة بعد مراجعة المعلم')
  const [notes, setNotes] = useState(answer.TeacherNotes || '')
  const [approvalOpen, setApprovalOpen] = useState(false)
  const [approvalScore, setApprovalScore] = useState(answer.AdjustedScore ?? answer.SuggestedScore ?? '')
  const [approvalNote, setApprovalNote] = useState('تمت المراجعة والاعتماد النهائي')
  const [error, setError] = useState('')
  const savedTimerRef = useRef(null)

  const objective = ['MULTIPLE_CHOICE', 'TRUE_FALSE'].includes(answer.QuestionType)
  const approved = Boolean(answer.IsApproved)
  const canEdit = ['Admin', 'Teacher'].includes(user.role_name) && !approved
  const canAdjust = user.role_name === 'Teacher' && !approved
  const canApprove = user.role_name === 'Admin' && !approved

  const savedText = answer.EditedText ?? answer.ExtractedText ?? ''
  const savedChoiceId = answer.SelectedChoiceId ? String(answer.SelectedChoiceId) : ''
  const isResponseDirty = (
    Boolean(isEmpty) !== Boolean(answer.IsEmptyAnswer)
    || (objective ? choiceId !== savedChoiceId : text !== savedText)
  )

  const flashSaved = (key, message) => {
    setSavedFeedback({ key, message })
    if (savedTimerRef.current) window.clearTimeout(savedTimerRef.current)
    savedTimerRef.current = window.setTimeout(() => setSavedFeedback(null), 4000)
  }

  useEffect(() => () => {
    if (savedTimerRef.current) window.clearTimeout(savedTimerRef.current)
  }, [])

  const loadRegions = useCallback(async () => {
    try {
      const result = await api(`/answers/${answer.AnswerId}/regions`)
      setRegions(result.regions || [])
    } catch (err) { setError(err.message) }
  }, [answer.AnswerId])

  useEffect(() => {
    setText(answer.EditedText ?? answer.ExtractedText ?? '')
    setChoiceId(answer.SelectedChoiceId ? String(answer.SelectedChoiceId) : '')
    setIsEmpty(Boolean(answer.IsEmptyAnswer))
    setScore(answer.AdjustedScore ?? answer.SuggestedScore ?? '')
    setJustification(answer.TeacherJustification || 'تعديل الدرجة بعد مراجعة المعلم')
    setNotes(answer.TeacherNotes || '')
    setApprovalScore(answer.AdjustedScore ?? answer.SuggestedScore ?? '')
  }, [answer])

  useEffect(() => { loadRegions() }, [loadRegions])

  const run = async (key, operation, successText) => {
    setBusy(key); setError('')
    try {
      await operation()
      if (successText) {
        notify(successText, 'success')
        flashSaved(key, successText)
      }
      await refresh()
    } catch (err) { setError(err.message) }
    finally { setBusy('') }
  }

  const removeRegion = async (segmentId) => {
    setError('')
    try {
      await api(`/answers/${answer.AnswerId}/regions/${segmentId}`, { method: 'DELETE' })
      await loadRegions()
    } catch (err) { setError(err.message) }
  }

  const saveResponse = () => run('save', async () => {
    const body = { is_empty_answer: isEmpty }
    if (objective) body.selected_choice_id = isEmpty || !choiceId ? null : Number(choiceId)
    else body.edited_text = isEmpty ? null : text
    await api(`/academic/answers/${answer.AnswerId}/response`, { method: 'PATCH', body })
  }, '✓ تم حفظ الإجابة. اضغط «⚡ تصحيح الإجابة» لإعادة احتساب الدرجة.')

  const recognize = () => run('ocr', async () => {
    if (!regions.length) throw new Error('اربط صفحة أو منطقة الإجابة أولاً قبل تشغيل التعرف على الكتابة.')
    await api(`/ai/answers/${answer.AnswerId}/recognize`, { method: 'POST' })
  }, '✓ انتهى التعرف على الكتابة. راجع النص المستخرج.')

  const evaluate = () => run('grade', async () => {
    await api(`/grading/answers/${answer.AnswerId}/evaluate`, { method: 'POST' })
  }, '✓ تم تصحيح الإجابة وتحديث الدرجة المقترحة.')

  const adjust = (event) => {
    event.preventDefault()
    const numericScore = Number(score)
    if (score === '' || Number.isNaN(numericScore) || numericScore < 0 || numericScore > Number(answer.MaxMarks)) {
      setError(`يرجى إدخال درجة صحيحة بين 0 و ${formatNumber(answer.MaxMarks)}.`)
      return
    }
    const cleanReason = (justification || '').trim() || 'تعديل الدرجة بعد مراجعة المعلم'
    run('adjust', async () => {
      await api(`/academic/answers/${answer.AnswerId}/grade`, {
        method: 'PATCH',
        body: { adjusted_score: numericScore, teacher_justification: cleanReason, teacher_notes: notes || null },
      })
      setAdjustOpen(false)
    }, `✓ تم حفظ تعديل الدرجة بنجاح: ${formatNumber(numericScore)} / ${formatNumber(answer.MaxMarks)}`)
  }

  const approve = (event) => {
    event.preventDefault()
    const hasScore = approvalScore !== '' && approvalScore !== null && approvalScore !== undefined
    const numericScore = hasScore ? Number(approvalScore) : null
    if (hasScore && (Number.isNaN(numericScore) || numericScore < 0 || numericScore > Number(answer.MaxMarks))) {
      setError(`يرجى إدخال درجة معتمدة صحيحة بين 0 و ${formatNumber(answer.MaxMarks)}.`)
      return
    }
    const cleanNote = (approvalNote || '').trim() || 'تمت المراجعة والاعتماد النهائي'
    run('approve', async () => {
      await api(`/academic/answers/${answer.AnswerId}/approve`, {
        method: 'POST',
        body: { approved_score: numericScore, approval_note: cleanNote },
      })
      setApprovalOpen(false)
    }, `✓ تم حفظ واعتماد الدرجة النهائية بنجاح${numericScore !== null ? `: ${formatNumber(numericScore)} / ${formatNumber(answer.MaxMarks)}` : '.'}`)
  }

  const openAdjustForm = () => {
    setError('')
    setScore(answer.AdjustedScore ?? answer.SuggestedScore ?? '')
    setJustification(answer.TeacherJustification || 'تعديل الدرجة بعد مراجعة المعلم')
    setNotes(answer.TeacherNotes || '')
    setAdjustOpen((prev) => !prev)
  }

  const openApproveForm = () => {
    setError('')
    setApprovalScore(answer.AdjustedScore ?? answer.SuggestedScore ?? '')
    setApprovalNote('تمت المراجعة والاعتماد النهائي')
    setApprovalOpen((prev) => !prev)
  }

  const modelRef = modelKeySummary(answer, question)
  const teacherReviewed = !approved && answer.AdjustedScore !== null && answer.AdjustedScore !== undefined
  const cardStatus = approved
    ? 'FINAL_APPROVED'
    : teacherReviewed
      ? 'TEACHER_REVIEWED'
      : answer.NeedsOcrReview
        ? 'REQUIRES_REVIEW'
        : answer.NeedsGradingReview
          ? 'PENDING_REVIEW'
          : (answer.SuggestedScore !== null && answer.SuggestedScore !== undefined)
            ? 'PROCESSED'
            : 'NOT_PROCESSED'

  return (
    <article className={`answer-card ${approved ? 'answer-approved' : teacherReviewed ? 'answer-reviewed' : ''}`}>
      <div className="answer-card-head">
        <div>
          <div className="answer-kicker">السؤال {answer.QuestionNumber} · {answer.QuestionType.replaceAll('_', ' ')}</div>
          <h3>{answer.QuestionText}</h3>
          <small>الدرجة القصوى: {formatNumber(answer.MaxMarks)}</small>
        </div>
        <div className="answer-head-status">
          <Status value={cardStatus} />
          <span className="answer-id">#{answer.AnswerId}</span>
        </div>
      </div>

      {modelRef && <div className="model-answer-ref">{modelRef}</div>}
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      {savedFeedback && <div className="inline-saved-banner">{savedFeedback.message}</div>}

      {objective ? (
        <Field label="إجابة الطالب المحددة">
          <select disabled={!canEdit} value={choiceId} onChange={(e) => setChoiceId(e.target.value)}>
            <option value="">لم يتم تحديد إجابة</option>
            {(question?.choices || []).map((choice) => (
              <option key={choice.ChoiceId} value={choice.ChoiceId}>{choice.ChoiceLabel} — {choice.ChoiceText}</option>
            ))}
          </select>
        </Field>
      ) : (
        <div className="answer-text-grid">
          <div className="recognized-text">
            <div className="small-label">النص المستخرج من إجابة الطالب</div>
            <p>{answer.ExtractedText || 'لم يتم استخراج نص بعد.'}</p>
            {answer.OcrConfidence !== null && answer.OcrConfidence !== undefined && <small>ثقة التعرف: {formatNumber(answer.OcrConfidence)}%</small>}
          </div>
          <Field label="نص إجابة الطالب (يمكن تعديله قبل التصحيح)">
            <textarea rows="4" disabled={!canEdit} value={text} onChange={(e) => setText(e.target.value)} placeholder="راجع النص المستخرج وعدّله أو اكتب إجابة الطالب هنا..." />
          </Field>
        </div>
      )}

      <div className="answer-controls">
        <label className="check-line"><input type="checkbox" checked={isEmpty} disabled={!canEdit} onChange={(e) => setIsEmpty(e.target.checked)} /> إجابة فارغة / غير مقروءة</label>
        <div className="inline-actions">
          {isResponseDirty && canEdit && <span className="dirty-badge">تعديلات غير محفوظة</span>}
          <span className="region-count">
            المناطق: {regions.length ? regions.map((region) => {
              const page = pages.find((item) => Number(item.PageId) === Number(region.PageId))
              const label = page ? `ص${page.PageNumber}` : `#${region.PageId}`
              return (
                <span className="region-chip" key={region.AnswerPageSegmentId}>
                  {label}
                  {canEdit && <button type="button" aria-label="حذف المنطقة" onClick={() => removeRegion(region.AnswerPageSegmentId)}>×</button>}
                </span>
              )
            }) : 'تلقائي'}
          </span>
          {canEdit && pages.length > 0 && <Button size="sm" variant="secondary" onClick={() => setRegionOpen(true)}>＋ ربط منطقة</Button>}
          {canEdit && (
            <Button
              size="sm"
              variant={savedFeedback?.key === 'save' ? 'success' : isResponseDirty ? 'primary' : 'secondary'}
              onClick={saveResponse}
              disabled={busy !== ''}
            >
              {busy === 'save' ? 'جارٍ الحفظ...' : savedFeedback?.key === 'save' ? '✓ تم الحفظ' : 'حفظ الإجابة'}
            </Button>
          )}
        </div>
      </div>

      <div className="score-summary">
        <div><span>اقتراح التصحيح الآلي</span><strong>{answer.SuggestedScore === null ? '—' : `${formatNumber(answer.SuggestedScore)} / ${formatNumber(answer.MaxMarks)}`}</strong></div>
        <div><span>درجة المعلم</span><strong className={answer.AdjustedScore !== null ? 'text-success' : ''}>{answer.AdjustedScore === null ? '—' : `${formatNumber(answer.AdjustedScore)} / ${formatNumber(answer.MaxMarks)}`}</strong></div>
        <div><span>الدرجة المعتمدة</span><strong className={approved ? 'text-success' : ''}>{answer.ApprovedScore === null ? '—' : `${formatNumber(answer.ApprovedScore)} / ${formatNumber(answer.MaxMarks)}`}</strong></div>
      </div>
      {answer.SuggestedJustification && <div className="evaluation-note"><strong>تفسير التصحيح:</strong> {answer.SuggestedJustification}</div>}
      {answer.TeacherJustification && <div className="evaluation-note"><strong>مبرر مراجعة المعلم:</strong> {answer.TeacherJustification}</div>}
      {canApprove && Boolean(answer.NeedsGradingReview) && answer.AdjustedScore === null && <div className="evaluation-note">يمكنك تعديل الدرجة مباشرة في نموذج «تعديل واعتماد الدرجة» أدناه، أو انتظار مراجعة المعلم أولاً.</div>}

      {!approved && (
        <div className="answer-actions">
          {canEdit && pages.length > 0 && <Button size="sm" variant="secondary" onClick={() => setRegionOpen(true)}>تحديد المنطقة</Button>}
          {canEdit && pages.length > 0 && <Button size="sm" variant="secondary" onClick={recognize} disabled={busy !== '' || !regions.length}>{busy === 'ocr' ? 'جارٍ التعرف...' : 'تشغيل HTR'}</Button>}
          {canEdit && <Button size="sm" variant="secondary" onClick={evaluate} disabled={busy !== ''}>{busy === 'grade' ? 'جارٍ التصحيح...' : '⚡ تصحيح الإجابة'}</Button>}
          {canAdjust && <Button size="sm" variant={savedFeedback?.key === 'adjust' ? 'success' : 'primary'} onClick={openAdjustForm}>{savedFeedback?.key === 'adjust' ? '✓ تم حفظ الدرجة' : '✎ تعديل الدرجة'}</Button>}
          {canApprove && <Button size="sm" variant="success" onClick={openApproveForm}>✎ تعديل واعتماد الدرجة</Button>}
        </div>
      )}

      {adjustOpen && canAdjust && (
        <form className="inline-review-form" onSubmit={adjust}>
          <h4>تعديل وحفظ الدرجة بواسطة المعلم</h4>
          <div className="form-row">
            <Field label={`الدرجة الجديدة (من 0 إلى ${formatNumber(answer.MaxMarks)})`}>
              <input required type="number" min="0" max={answer.MaxMarks} step="any" value={score} onChange={(e) => setScore(e.target.value)} placeholder="أدخل الدرجة..." />
            </Field>
            <Field label="مبرر التعديل / المراجعة">
              <input required minLength="3" value={justification} onChange={(e) => setJustification(e.target.value)} placeholder="سبب اعتماد أو تعديل الدرجة..." />
            </Field>
          </div>
          <Field label="ملاحظات إضافية"><textarea rows="2" value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
          <div className="form-actions">
            <Button type="button" variant="secondary" onClick={() => setAdjustOpen(false)}>إلغاء</Button>
            <Button type="submit" disabled={busy !== ''}>{busy === 'adjust' ? 'جارٍ حفظ الدرجة...' : '✓ حفظ تعديل الدرجة'}</Button>
          </div>
        </form>
      )}

      {approvalOpen && canApprove && (
        <form className="inline-review-form approval-form" onSubmit={approve}>
          <h4>تعديل واعتماد الدرجة النهائية بواسطة المسؤول</h4>
          <p>عدّل الدرجة أدناه إذا رغبت، ثم اضغط «تأكيد وحفظ الاعتماد» لحفظها كدرجة نهائية معتمدة.</p>
          <div className="form-row">
            <Field label={`الدرجة المعتمدة (من 0 إلى ${formatNumber(answer.MaxMarks)})`}>
              <input type="number" min="0" max={answer.MaxMarks} step="any" value={approvalScore} onChange={(e) => setApprovalScore(e.target.value)} placeholder="أدخل الدرجة المعتمدة" />
            </Field>
            <Field label="ملاحظة الاعتماد">
              <input required minLength="3" value={approvalNote} onChange={(e) => setApprovalNote(e.target.value)} placeholder="ملاحظة الاعتماد..." />
            </Field>
          </div>
          <div className="form-actions">
            <Button type="button" variant="secondary" onClick={() => setApprovalOpen(false)}>إلغاء</Button>
            <Button type="submit" variant="success" disabled={busy !== ''}>{busy === 'approve' ? 'جارٍ الاعتماد والحفظ...' : '✓ تأكيد وحفظ الاعتماد'}</Button>
          </div>
        </form>
      )}

      {regionOpen && (
        <RegionModal answer={answer} pages={pages} existing={regions} onClose={() => setRegionOpen(false)} onSaved={loadRegions} />
      )}
    </article>
  )
}

export default function SheetReview({ sheetId, user, onBack, notify }) {
  const [sheet, setSheet] = useState(null)
  const [pages, setPages] = useState([])
  const [answers, setAnswers] = useState([])
  const [questions, setQuestions] = useState({})
  const [loading, setLoading] = useState(true)
  const [batchBusy, setBatchBusy] = useState('')
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const [sheetData, pageData, answerData] = await Promise.all([
        api(`/academic/answer-sheets/${sheetId}`),
        api(`/academic/answer-sheets/${sheetId}/pages`),
        api(`/academic/answer-sheets/${sheetId}/answers`),
      ])
      setSheet(sheetData)
      setPages(pageData.items || [])
      setAnswers(answerData || [])
      const uniqueIds = [...new Set((answerData || []).map((item) => item.QuestionId))]
      const questionData = await Promise.all(uniqueIds.map((id) => api(`/academic/questions/${id}`)))
      setQuestions(Object.fromEntries(questionData.map((item) => [item.QuestionId, item])))
    } catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [sheetId])

  useEffect(() => { refresh() }, [refresh])

  const approvedCount = useMemo(() => answers.filter((answer) => Boolean(answer.IsApproved)).length, [answers])
  const reviewedCount = useMemo(
    () => answers.filter((answer) => Boolean(answer.IsApproved) || (answer.AdjustedScore !== null && answer.AdjustedScore !== undefined)).length,
    [answers],
  )
  const provisionalTotal = useMemo(
    () => answers.reduce((sum, ans) => sum + Number(ans.ApprovedScore ?? ans.AdjustedScore ?? ans.SuggestedScore ?? 0), 0),
    [answers],
  )
  const maxTotal = useMemo(
    () => answers.reduce((sum, ans) => sum + Number(ans.MaxMarks || 0), 0),
    [answers],
  )
  const allApproved = answers.length > 0 && approvedCount === answers.length
  const allTeacherReviewed = answers.length > 0 && reviewedCount === answers.length

  const gradeWholeSheet = async () => {
    setBatchBusy('grade'); setError('')
    try {
      const res = await api(`/grading/answer-sheets/${sheetId}/grade`, { method: 'POST' })
      notify(`اكتمل التصحيح الآلي للورقة: ${formatNumber(res.total_suggested_score)} / ${formatNumber(res.max_marks)} (${formatNumber(res.percentage)}%)`, 'success')
      await refresh()
    } catch (err) { setError(err.message) }
    finally { setBatchBusy('') }
  }

  const teacherConfirmAll = async () => {
    const justification = window.prompt('أدخل مبرر تأكيد ومراجعة جميع درجات الورقة (3 أحرف على الأقل):', 'تمت مراجعة جميع الإجابات والدرجات المقترحة وتأكيدها')
    if (!justification || justification.trim().length < 3) return
    setBatchBusy('review'); setError('')
    try {
      const hasUngraded = answers.some((a) => !a.IsApproved && a.AdjustedScore == null && a.SuggestedScore == null)
      if (hasUngraded) {
        try {
          await api(`/grading/answer-sheets/${sheetId}/grade`, { method: 'POST' })
        } catch {
          // Proceed to confirm whatever answers have scores and report skipped questions clearly
        }
      }
      const res = await api(`/academic/answer-sheets/${sheetId}/teacher-review-all`, {
        method: 'POST',
        body: { teacher_justification: justification.trim() },
      })
      if (res.skipped_count > 0) {
        const skippedList = (res.skipped_question_numbers || []).map((n) => `س${n}`).join('، ')
        notify(
          `تم تأكيد ${res.reviewed_count} سؤال، وتبقّى ${res.skipped_count} سؤال بدون درجة (${skippedList || '—'}). أدخل درجتها أو شغّل التصحيح ثم أعد التأكيد.`,
          'warning',
        )
      } else {
        notify(`✓ تمت مراجعة وتأكيد جميع درجات الورقة (${res.reviewed_count} سؤال) وانتقلت إلى حالة «تمت مراجعة المعلم».`, 'success')
      }
      await refresh()
    } catch (err) { setError(err.message) }
    finally { setBatchBusy('') }
  }

  const adminApproveAll = async () => {
    const note = window.prompt('أدخل ملاحظة الاعتماد النهائي لجميع درجات الورقة (3 أحرف على الأقل):', 'تمت المراجعة والاعتماد النهائي لورقة الإجابة')
    if (!note || note.trim().length < 3) return
    setBatchBusy('approve'); setError('')
    try {
      const hasUngraded = answers.some((a) => !a.IsApproved && a.AdjustedScore == null && a.SuggestedScore == null)
      if (hasUngraded) {
        try {
          await api(`/grading/answer-sheets/${sheetId}/grade`, { method: 'POST' })
        } catch {
          // Continue and report any ungraded questions
        }
      }
      const res = await api(`/academic/answer-sheets/${sheetId}/approve-all`, {
        method: 'POST',
        body: { approval_note: note.trim() },
      })
      notify(
        res.ungraded_count
          ? `تم اعتماد ${res.approved_count} سؤال نهائياً (تبقّى ${res.ungraded_count} سؤال بدون درجة).`
          : `✓ تم اعتماد الورقة بالكامل نهائياً (${res.approved_count} سؤال) وانتقلت إلى «معتمد نهائياً».`,
        res.approved_count > 0 && !res.ungraded_count ? 'success' : 'warning',
      )
      await refresh()
    } catch (err) { setError(err.message) }
    finally { setBatchBusy('') }
  }

  if (loading && !sheet) return <Loading label="جارٍ تحميل ورقة الإجابة..." />

  return (
    <div className="page-stack">
      <div className="back-row"><Button variant="ghost" onClick={onBack}>→ العودة إلى أوراق الإجابة</Button><span>مراجعة وتصحيح ورقة الإجابة</span></div>
      <div className="sheet-hero">
        <div><div className="eyebrow">ورقة إجابة · #{sheet?.AnswerSheetId}</div><h1>{sheet?.FullName || 'الطالب'} <small>{sheet?.AcademicId}</small></h1><p>{sheet?.ExamTitle} · اختبار #{sheet?.ExamId}</p></div>
        <div className="sheet-hero-meta">
          <Status value={sheet?.ProcessingStatus} />
          <strong>{formatNumber(provisionalTotal)} / {formatNumber(maxTotal)} درجة</strong>
          <Button variant="secondary" size="sm" onClick={refresh}>↻ تحديث</Button>
        </div>
      </div>

      {allTeacherReviewed && !allApproved && user.role_name === 'Teacher' && (
        <Alert tone="success">
          ✓ تمت مراجعة وتأكيد جميع أسئلة هذه الورقة ({reviewedCount}/{answers.length}) وانتقلت إلى حالة «تمت مراجعة المعلم». للاعتماد الإداري النهائي وإدراج الدرجة في التقارير، يُسجَّل الدخول بحساب «مسؤول النظام».
        </Alert>
      )}

      {!allApproved && user.role_name !== 'Reviewer' && (
        <div className="grading-banner">
          <div>
            <strong>إجراءات التصحيح السريعة للورقة</strong>
            <p>شغّل التصحيح الآلي لجميع الأسئلة دفعة واحدة، ثم أكّد المراجعة (للمعلم) أو اعتمد الدرجات نهائياً (للمسؤول).</p>
          </div>
          <div className="inline-actions">
            <Button onClick={gradeWholeSheet} disabled={batchBusy !== ''}>
              {batchBusy === 'grade' ? 'جارٍ التصحيح...' : '⚡ تصحيح الورقة بالكامل'}
            </Button>
            {user.role_name === 'Teacher' && (
              <Button variant={allTeacherReviewed ? 'ghost' : 'secondary'} onClick={teacherConfirmAll} disabled={batchBusy !== '' || !answers.length}>
                {batchBusy === 'review' ? 'جارٍ الحفظ...' : allTeacherReviewed ? '✓ أُكّدت المراجعة (إعادة تأكيد)' : '✓ تأكيد مراجعة جميع الدرجات'}
              </Button>
            )}
            {user.role_name === 'Admin' && (
              <Button variant="success" onClick={adminApproveAll} disabled={batchBusy !== '' || !answers.length}>
                {batchBusy === 'approve' ? 'جارٍ الاعتماد...' : '✓ اعتماد الورقة نهائياً'}
              </Button>
            )}
          </div>
        </div>
      )}

      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      <div className="stats-grid stats-grid-compact">
        <div className="mini-stat"><span>الصفحات</span><strong>{pages.length}</strong></div>
        <div className="mini-stat"><span>راجعها المعلم</span><strong className="text-info">{reviewedCount} / {answers.length}</strong></div>
        <div className="mini-stat"><span>مجموع الدرجات الحالي</span><strong>{formatNumber(provisionalTotal)} / {formatNumber(maxTotal)}</strong></div>
        <div className="mini-stat"><span>المعتمدة نهائياً</span><strong className="text-success">{approvedCount} / {answers.length}</strong></div>
      </div>

      {pages.length > 0 && (
        <Card title="صفحات إجابة الطالب الممسوحة" subtitle="تُحمّل الصور من التخزين المحلي عبر نقطة API محمية.">
          <div className="page-thumb-grid">
            {pages.map((page) => <PageThumb key={page.PageId} page={page} />)}
          </div>
        </Card>
      )}

      <div className="section-heading"><div><h2>تفاصيل الإجابات والتصحيح</h2><p>تحقق من نص إجابة الطالب أو الخيار المحدد، ثم شغّل التصحيح الآلي أو راجع الدرجة لكل سؤال.</p></div></div>
      {answers.length ? answers.map((answer) => (
        <AnswerCard key={answer.AnswerId} answer={answer} question={questions[answer.QuestionId]} pages={pages} user={user} notify={notify} refresh={refresh} />
      )) : <Card><Empty title="لا توجد سجلات إجابات بعد" detail="اضغط «⚡ تصحيح الورقة بالكامل» لاستخراج الأسئلة تلقائياً من ملفات الاختبار المرفوعة، أو أضف الأسئلة من تبويب «الأسئلة»." /></Card>}
    </div>
  )
}

function PageThumb({ page }) {
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    let objectUrl = ''
    apiBlob(`/uploads/pages/${page.PageId}/image?variant=original`)
      .then((blob) => { if (active) { objectUrl = URL.createObjectURL(blob); setUrl(objectUrl) } })
      .catch((err) => { if (active) setError(err.message) })
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [page.PageId])
  return (
    <div className="page-thumb">
      {url ? <img src={url} alt={`صفحة ${page.PageNumber}`} /> : <div className="thumb-placeholder">{error ? 'تعذر العرض' : 'تحميل...'}</div>}
      <div><strong>الصفحة {page.PageNumber}</strong><Status value={page.ImageQualityStatus} /></div>
      <small>{page.ImageWidth} × {page.ImageHeight} px</small>
    </div>
  )
}
