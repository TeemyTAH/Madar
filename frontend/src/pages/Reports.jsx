import { formatDate, formatNumber } from '../lib/format'
import { useCallback, useEffect, useState } from 'react'
import { api, downloadFile } from '../lib/api'
import { Alert, Button, Card, Empty, Loading, PageTitle, Status } from '../components/common'

const difficultyLabels = {
  EASY: { label: 'سهل', tone: 'ready' },
  MODERATE: { label: 'متوسط', tone: 'warn' },
  HARD: { label: 'صعب', tone: 'danger' },
  NO_APPROVED_ANSWERS: { label: 'بانتظار الاعتماد', tone: 'muted' },
}

const questionTypeLabels = {
  MCQ: 'اختيار من متعدد',
  TRUE_FALSE: 'صح / خطأ',
  SHORT_ANSWER: 'إجابة قصيرة',
  ESSAY: 'مقالي',
}

export default function Reports({ onOpenExam }) {
  const [view, setView] = useState('exams')
  const [overview, setOverview] = useState(null)
  const [exams, setExams] = useState([])
  const [students, setStudents] = useState([])
  const [examSearch, setExamSearch] = useState('')
  const [studentSearch, setStudentSearch] = useState('')
  const [selectedExamId, setSelectedExamId] = useState('')
  const [examAnalytics, setExamAnalytics] = useState(null)
  const [examLoading, setExamLoading] = useState(false)
  const [selectedStudentId, setSelectedStudentId] = useState('')
  const [studentReport, setStudentReport] = useState(null)
  const [studentLoading, setStudentLoading] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const openExamReport = useCallback(async (id) => {
    setSelectedExamId(String(id)); setExamLoading(true); setError('')
    try { setExamAnalytics(await api(`/reports/exams/${id}/analytics`)) }
    catch (err) { setError(err.message); setExamAnalytics(null) }
    finally { setExamLoading(false) }
  }, [])

  const openStudentReport = useCallback(async (id) => {
    setSelectedStudentId(String(id)); setStudentLoading(true); setError('')
    try { setStudentReport(await api(`/reports/students/${id}`)) }
    catch (err) { setError(err.message); setStudentReport(null) }
    finally { setStudentLoading(false) }
  }, [])

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const [summary, examData, studentData] = await Promise.all([
        api('/reports/overview'),
        api('/academic/exams?limit=100'),
        api('/academic/students?limit=200'),
      ])
      const examItems = examData.items || []
      setOverview(summary)
      setExams(examItems)
      setStudents(studentData.items || [])
      if (examItems.length) {
        openExamReport(examItems[0].ExamId)
      }
    } catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [openExamReport])

  useEffect(() => { load() }, [load])

  const exportExam = async (format) => {
    if (!selectedExamId) return
    try {
      await downloadFile(
        `/reports/exams/${selectedExamId}/export?format=${format}`,
        `exam-${selectedExamId}-results.${format === 'xlsx' ? 'xlsx' : 'csv'}`
      )
    } catch (err) {
      setError(err.message)
    }
  }

  const filteredExams = exams.filter((exam) => `${exam.Title} ${exam.SubjectName} ${exam.CourseName || ''}`.toLowerCase().includes(examSearch.toLowerCase()))
  const filteredStudents = students.filter((student) => `${student.FullName} ${student.AcademicId}`.toLowerCase().includes(studentSearch.toLowerCase()))

  if (loading) return <Loading label="جارٍ تحميل التقارير والتحليلات..." />

  const summary = examAnalytics?.summary
  const distribution = examAnalytics?.score_distribution || []
  const questionAnalysis = examAnalytics?.question_analysis || []
  const maxDistCount = Math.max(1, ...distribution.map((item) => item.count || 0))

  return (
    <div className="page-stack">
      <PageTitle
        eyebrow="التقارير والتحليلات"
        title="التقارير"
        subtitle="استعرض تحليلات الاختبارات وتوزيع الدرجات أو السجل الأكاديمي لكل طالب بشكل مرتب وواضح."
        actions={(
          <div className="segmented-tabs">
            <button type="button" className={view === 'exams' ? 'active' : ''} onClick={() => setView('exams')}>
              تقارير الاختبارات ({exams.length})
            </button>
            <button type="button" className={view === 'students' ? 'active' : ''} onClick={() => setView('students')}>
              تقارير الطلاب ({students.length})
            </button>
          </div>
        )}
      />

      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}

      <div className="stats-grid stats-grid-compact">
        <div className="mini-stat"><span>الاختبارات</span><strong>{formatNumber(overview?.summary?.Exams)}</strong></div>
        <div className="mini-stat"><span>إجمالي الطلاب</span><strong>{formatNumber(overview?.summary?.Students)}</strong></div>
        <div className="mini-stat"><span>الصفحات المرفوعة</span><strong>{formatNumber(overview?.summary?.AnswerPages)}</strong></div>
        <div className="mini-stat"><span>الدرجات المعتمدة</span><strong className="text-success">{formatNumber(overview?.summary?.ApprovedAnswers)}</strong></div>
      </div>

      {view === 'exams' ? (
        <div className="report-columns">
          <Card title="اختيار الاختبار" subtitle="اختر اختباراً لعرض ملخص الدرجات وتحليل الأسئلة.">
            <div className="search-field search-field-full">
              <span>⌕</span>
              <input value={examSearch} onChange={(e) => setExamSearch(e.target.value)} placeholder="ابحث باسم الاختبار أو المادة..." />
            </div>
            <div className="student-picker">
              {filteredExams.map((exam) => (
                <button
                  key={exam.ExamId}
                  className={`student-picker-item ${String(exam.ExamId) === selectedExamId ? 'selected' : ''}`}
                  onClick={() => openExamReport(exam.ExamId)}
                >
                  <span className="avatar-small">▤</span>
                  <span>
                    <strong>{exam.Title}</strong>
                    <small>{exam.CourseName || exam.SubjectName} · {formatDate(exam.ExamDate)}</small>
                  </span>
                  <b>←</b>
                </button>
              ))}
              {!filteredExams.length && <Empty title="لا توجد اختبارات مطابقة" />}
            </div>
          </Card>

          <div className="report-detail">
            {examLoading ? <Loading label="جارٍ تحميل تحليل الاختبار..." /> : examAnalytics ? (
              <>
                <div className="report-student-head report-exam-head">
                  <div>
                    <div className="eyebrow">تقرير الاختبار</div>
                    <h2>{examAnalytics.exam.Title}</h2>
                    <p>{examAnalytics.exam.SubjectName} · {formatDate(examAnalytics.exam.ExamDate)} · الدرجة الكلية {formatNumber(examAnalytics.exam.TotalMarks)}</p>
                  </div>
                  <div className="inline-actions">
                    <Button size="sm" variant="secondary" onClick={() => exportExam('xlsx')}>⬇ Excel</Button>
                    <Button size="sm" variant="secondary" onClick={() => exportExam('csv')}>⬇ CSV</Button>
                    {onOpenExam && (
                      <Button size="sm" onClick={() => onOpenExam(examAnalytics.exam.ExamId)}>فتح الاختبار ←</Button>
                    )}
                  </div>
                </div>

                <div className="stats-grid stats-grid-five">
                  <div className="mini-stat">
                    <span>النتائج المعتمدة</span>
                    <strong>{formatNumber(summary.final_results_count)} / {formatNumber(summary.enrolled_students)}</strong>
                  </div>
                  <div className="mini-stat">
                    <span>المتوسط العام</span>
                    <strong>{summary.average_final_percent == null ? '—' : `${formatNumber(summary.average_final_percent)}%`}</strong>
                  </div>
                  <div className="mini-stat">
                    <span>نسبة النجاح</span>
                    <strong className="text-success">{summary.pass_rate_percent == null ? '—' : `${formatNumber(summary.pass_rate_percent)}%`}</strong>
                  </div>
                  <div className="mini-stat">
                    <span>الناجحون / الراسبون</span>
                    <strong>
                      <span className="text-success">{formatNumber(summary.passed_count)}</span>
                      {' / '}
                      <span className="text-danger">{formatNumber(summary.failed_count)}</span>
                    </strong>
                  </div>
                  <div className="mini-stat">
                    <span>أعلى / أدنى درجة</span>
                    <strong>
                      {summary.highest_final_score == null ? '—' : `${formatNumber(summary.highest_final_score)} / ${formatNumber(summary.lowest_final_score)}`}
                    </strong>
                  </div>
                </div>

                <Card title="توزيع الدرجات" subtitle="توزيع الطلاب ذوي النتائج النهائية المعتمدة حسب الفئة المئوية.">
                  {summary.final_results_count > 0 ? (
                    <div className="dist-bars">
                      {distribution.map((band) => (
                        <div className="dist-row" key={band.band}>
                          <span className="dist-label">{band.band}</span>
                          <div className="dist-track">
                            <i style={{ width: `${Math.round(((band.count || 0) / maxDistCount) * 100)}%` }} />
                          </div>
                          <strong className="dist-val">{formatNumber(band.count)} ({formatNumber(band.percent_of_final_results)}%)</strong>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <Empty title="لا توجد نتائج معتمدة بعد" detail="اعتمد درجات الطلاب في الاختبار ليظهر توزيع الدرجات تلقائياً." />
                  )}
                </Card>

                <Card title="تحليل أداء الأسئلة" subtitle="متوسط الدرجات ومستوى الصعوبة لكل سؤال بناءً على الإجابات المعتمدة.">
                  {questionAnalysis.length ? (
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>#</th>
                            <th>السؤال</th>
                            <th>النوع</th>
                            <th>الدرجة</th>
                            <th>المتوسط</th>
                            <th>درجة كاملة</th>
                            <th>الصعوبة</th>
                          </tr>
                        </thead>
                        <tbody>
                          {questionAnalysis.map((q) => {
                            const diff = difficultyLabels[q.difficulty_status] || difficultyLabels.NO_APPROVED_ANSWERS
                            return (
                              <tr key={q.question_id}>
                                <td><strong>س{q.question_number}</strong></td>
                                <td className="question-text-cell">{q.question_text}</td>
                                <td>{questionTypeLabels[q.question_type] || q.question_type}</td>
                                <td>{formatNumber(q.max_marks)}</td>
                                <td><strong>{q.average_percent == null ? '—' : `${formatNumber(q.average_percent)}%`}</strong></td>
                                <td>{formatNumber(q.full_mark_count)}</td>
                                <td><span className={`exam-status-chip exam-status-${diff.tone}`}>{diff.label}</span></td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                    </div>
                  ) : <Empty title="لا توجد أسئلة لهذا الاختبار بعد" />}
                </Card>

                <div className="policy-note">تُحتسب التحليلات والإحصاءات من الدرجات المعتمدة فقط؛ الدرجات المقترحة قبل الاعتماد لا تؤثر على المتوسط أو نسب النجاح.</div>
              </>
            ) : (
              <Card><Empty title="اختر اختباراً لعرض تقريره" detail="ستظهر هنا مؤشرات الأداء، توزيع الدرجات، وتحليل كل سؤال." /></Card>
            )}
          </div>
        </div>
      ) : (
        <div className="report-columns">
          <Card title="اختيار الطالب" subtitle="ابحث بالاسم أو الرقم الأكاديمي لعرض السجل.">
            <div className="search-field search-field-full">
              <span>⌕</span>
              <input value={studentSearch} onChange={(e) => setStudentSearch(e.target.value)} placeholder="ابحث باسم الطالب أو رقمه..." />
            </div>
            <div className="student-picker">
              {filteredStudents.map((student) => (
                <button
                  key={student.StudentId}
                  className={`student-picker-item ${String(student.StudentId) === selectedStudentId ? 'selected' : ''}`}
                  onClick={() => openStudentReport(student.StudentId)}
                >
                  <span className="avatar-small">{student.FullName?.trim()?.charAt(0) || 'ط'}</span>
                  <span><strong>{student.FullName}</strong><small>{student.AcademicId}</small></span>
                  <b>←</b>
                </button>
              ))}
              {!filteredStudents.length && <Empty title="لا يوجد طلاب مطابقون" />}
            </div>
          </Card>

          <div className="report-detail">
            {studentLoading ? <Loading label="جارٍ تحميل سجل الطالب..." /> : studentReport ? (
              <>
                <div className="report-student-head">
                  <div>
                    <div className="eyebrow">السجل الأكاديمي</div>
                    <h2>{studentReport.student.FullName}</h2>
                    <p>{studentReport.student.AcademicId} · رقم الطالب #{studentReport.student.StudentId}</p>
                  </div>
                </div>
                <div className="stats-grid stats-grid-compact">
                  <div className="mini-stat"><span>اختبارات مسجل بها</span><strong>{formatNumber(studentReport.summary.enrolled_exams)}</strong></div>
                  <div className="mini-stat"><span>نتائج نهائية</span><strong>{formatNumber(studentReport.summary.final_results_count)}</strong></div>
                  <div className="mini-stat"><span>بانتظار الاعتماد</span><strong>{formatNumber((studentReport.summary.enrolled_exams || 0) - (studentReport.summary.final_results_count || 0))}</strong></div>
                  <div className="mini-stat"><span>متوسط النتائج</span><strong className="text-success">{studentReport.summary.average_final_percent == null ? '—' : `${formatNumber(studentReport.summary.average_final_percent)}%`}</strong></div>
                </div>
                <Card title="نتائج الاختبارات">
                  {studentReport.exams.length ? (
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>الاختبار</th>
                            <th>المادة</th>
                            <th>التاريخ</th>
                            <th>الحالة</th>
                            <th>النتيجة</th>
                            {onOpenExam && <th></th>}
                          </tr>
                        </thead>
                        <tbody>
                          {studentReport.exams.map((exam) => (
                            <tr key={exam.ExamId}>
                              <td><strong>{exam.Title}</strong></td>
                              <td>{exam.SubjectName}</td>
                              <td>{formatDate(exam.ExamDate)}</td>
                              <td><Status value={exam.result_status} /></td>
                              <td>
                                <strong>
                                  {exam.final_score == null
                                    ? 'بانتظار الاعتماد'
                                    : `${formatNumber(exam.final_score)} / ${formatNumber(exam.TotalMarks)} (${formatNumber(exam.percentage)}%)`}
                                </strong>
                              </td>
                              {onOpenExam && (
                                <td className="action-cell">
                                  <Button size="sm" variant="ghost" onClick={() => onOpenExam(exam.ExamId)}>فتح الاختبار</Button>
                                </td>
                              )}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : <Empty title="لا توجد اختبارات لهذا الطالب" />}
                </Card>
                <div className="policy-note">تُعرض النتائج النهائية فقط بعد اعتماد جميع أسئلة الاختبار. الدرجات المقترحة أو غير المعتمدة لا تدخل في المتوسط.</div>
              </>
            ) : <Card><Empty title="اختر طالباً لعرض تقريره" detail="سيظهر هنا ملخص الأداء والاختبارات والنتائج النهائية." /></Card>}
          </div>
        </div>
      )}
    </div>
  )
}
