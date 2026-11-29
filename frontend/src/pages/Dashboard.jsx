import { formatDate, formatNumber } from '../lib/format'
import { useCallback, useEffect, useState } from 'react'
import { api, healthCheck } from '../lib/api'
import { Alert, Button, Card, Empty, Loading, PageTitle, Stat } from '../components/common'

export default function Dashboard({ user, onOpenExam, onNavigate }) {
  const [data, setData] = useState(null)
  const [health, setHealth] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setBusy(true)
    setError('')
    try {
      const [overview, status] = await Promise.all([
        api('/reports/overview'),
        healthCheck().catch(() => null),
      ])
      setData(overview)
      setHealth(status)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  if (busy && !data) return <Loading label="جارٍ تحميل لوحة المعلومات..." />

  const role = user?.role_name || 'Teacher'
  const summary = data?.summary || {}
  const metrics = role === 'Teacher'
    ? [
        ['مقرراتي', summary.Courses, '▦', 'blue'],
        ['طلابي', summary.Students, '♙', 'teal'],
        ['اختباراتي', summary.Exams, '▤', 'violet'],
        ['التسجيلات', summary.Enrollments, '◎', 'amber'],
        ['أوراق الإجابة', summary.AnswerSheets, '▧', 'blue'],
        ['الصفحات المرفوعة', summary.AnswerPages, '▤', 'violet'],
        ['إجابات معتمدة', summary.ApprovedAnswers, '✓', 'teal'],
        ['بانتظار مراجعة التصحيح', summary.PendingGradingReview, '⌕', 'amber'],
      ]
    : [
        ['المقررات', summary.Courses, '▦', 'blue'],
        ['الطلاب', summary.Students, '♙', 'teal'],
        ['الاختبارات', summary.Exams, '▤', 'violet'],
        ['المعلمون النشطون', summary.ActiveTeachers, '♧', 'teal'],
        ['التسجيلات', summary.Enrollments, '◎', 'amber'],
        ['أوراق الإجابة', summary.AnswerSheets, '▧', 'blue'],
        ['الصفحات المرفوعة', summary.AnswerPages, '▤', 'violet'],
        ['إجابات معتمدة', summary.ApprovedAnswers, '✓', 'teal'],
        ['بانتظار مراجعة OCR', summary.PendingOcrReview, '⌕', 'amber'],
      ]

  const roleBanner = role === 'Admin'
    ? { tone: 'admin', title: 'وضع مسؤول النظام (Admin)', text: 'لديك صلاحية شاملة لإدارة المستخدمين، استعراض جميع المقررات والاختبارات، حذف السجلات، واعتماد الدرجات النهائية.' }
    : role === 'Teacher'
      ? { tone: 'teacher', title: 'مساحة عمل المعلم المستقلة (Teacher)', text: 'تعرض هذه المساحة مقرراتك واختباراتك وطلابك فقط. يمكنك رفع الاختبار ونموذج الإجابة وتشغيل التصحيح الآلي ومراجعة الدرجات.' }
      : { tone: 'reviewer', title: 'وضع المراجع — قراءة فقط (Reviewer)', text: 'يمكنك الاطلاع على جميع الاختبارات والأوراق وكشوف الدرجات وتصدير التقارير دون تعديل أو حذف البيانات.' }

  return (
    <div className="page-stack">
      <PageTitle
        eyebrow={role === 'Teacher' ? 'مساحة عملي' : 'نظرة عامة شاملة'}
        title={role === 'Teacher' ? `مرحباً ${user?.full_name || user?.username}` : 'لوحة مدار'}
        subtitle={role === 'Teacher'
          ? 'متابعة مقرراتك واختباراتك وعملية التصحيح من مكان واحد.'
          : 'متابعة الاختبارات والإجابات والمعالجة والتصحيح على مستوى النظام.'}
        actions={
          <div className="inline-actions">
            {role === 'Admin' && onNavigate && <Button variant="secondary" onClick={() => onNavigate('users')}>♧ إدارة المستخدمين</Button>}
            {role !== 'Reviewer' && onNavigate && <Button onClick={() => onNavigate('exams')}>＋ الاختبارات والتصحيح</Button>}
            <Button variant="secondary" onClick={load} disabled={busy}>↻ تحديث البيانات</Button>
          </div>
        }
      />
      {error && <Alert tone="danger">{error}</Alert>}
      <div className={`role-banner role-banner-${roleBanner.tone}`}>
        <strong>{roleBanner.title}</strong>
        <span>{roleBanner.text}</span>
      </div>
      {health && (
        <div className="connection-strip">
          <span className="connection-dot" />
          <strong>قاعدة البيانات متصلة</strong>
          <span>SQLite · API يعمل</span>
          <span className="connection-path" title={health.database_path}>{health.database_path}</span>
        </div>
      )}
      {!health && data && (
        <div className="connection-strip connection-muted">
          <span className="connection-dot" />
          <strong>تم تحميل بيانات التقارير</strong>
          <span>حالة فحص الاتصال غير متاحة حالياً</span>
        </div>
      )}
      <div className="stats-grid">
        {metrics.map(([label, value, icon, tone]) => (
          <Stat key={label} label={label} value={formatNumber(value)} icon={icon} tone={tone} />
        ))}
      </div>
      <div className="dashboard-columns">
        <Card title={role === 'Teacher' ? 'أحدث اختباراتي' : 'أحدث الاختبارات في النظام'} subtitle={role === 'Teacher' ? 'الاختبارات المرتبطة بحسابك فقط' : 'آخر الاختبارات المسجلة في قاعدة البيانات'}>
          {data?.recent_exams?.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>الاختبار</th>
                    <th>المادة</th>
                    {role !== 'Teacher' && <th>المنشئ</th>}
                    <th>التاريخ</th>
                    <th>الطلاب</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {data.recent_exams.map((exam) => (
                    <tr key={exam.ExamId}>
                      <td><strong>{exam.Title}</strong><small className="cell-sub">#{exam.ExamId}</small></td>
                      <td>{exam.CourseName || exam.SubjectName}</td>
                      {role !== 'Teacher' && <td>{exam.CreatedByFullName || '—'}</td>}
                      <td>{formatDate(exam.ExamDate)}</td>
                      <td>{formatNumber(exam.EnrolledCount)}</td>
                      <td><Button size="sm" variant="ghost" onClick={() => onOpenExam(exam.ExamId)}>فتح الاختبار ←</Button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <Empty title="لا توجد اختبارات بعد" detail={role === 'Teacher' ? 'أنشئ أول اختبار في مساحة عملك لتبدأ رفع نموذج الإجابة وتصحيح أوراق طلابك.' : 'أنشئ أول اختبار لتبدأ إدارة عملية التصحيح.'} />}
        </Card>
        <Card title="مؤشرات المعالجة" subtitle="حالة سير العمل في النظام">
          <div className="process-list">
            <div><span>سجلات الإجابات</span><strong>{formatNumber(summary.AnswerRecords)}</strong></div>
            <div><span>الأوراق المعتمدة بالكامل</span><strong>{formatNumber(summary.FullyApprovedSheets)}</strong></div>
            <div><span>بانتظار مراجعة التصحيح</span><strong>{formatNumber(summary.PendingGradingReview)}</strong></div>
            <div><span>عمليات الذكاء الاصطناعي الفاشلة</span><strong className={summary.FailedAiRuns ? 'text-danger' : ''}>{formatNumber(summary.FailedAiRuns)}</strong></div>
          </div>
          <div className="workflow-note">
            <span>ⓘ</span>
            <p>الدرجات النهائية تُعتمد بواسطة مسؤول النظام بعد التصحيح الآلي ومراجعة المعلم. اقتراحات الذكاء الاصطناعي لا تُعتمد تلقائياً.</p>
          </div>
        </Card>
      </div>
    </div>
  )
}
