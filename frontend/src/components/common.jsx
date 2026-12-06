import { useEffect } from 'react'

export function Button({ children, variant = 'primary', size = 'md', className = '', block = false, ...props }) {
  return <button className={`btn btn-${variant} btn-${size} ${block ? 'btn-block' : ''} ${className}`} {...props}>{children}</button>
}

export function Field({ label, hint, children, className = '' }) {
  return (
    <label className={`field ${className}`}>
      {label && <span className="field-label">{label}</span>}
      {children}
      {hint && <small className="field-hint">{hint}</small>}
    </label>
  )
}

export function PageTitle({ eyebrow, title, subtitle, actions }) {
  return (
    <div className="page-title">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {actions && <div className="page-title-actions">{actions}</div>}
    </div>
  )
}

export function Card({ title, subtitle, action, children, className = '' }) {
  return (
    <section className={`card ${className}`}>
      {(title || subtitle || action) && (
        <div className="card-heading">
          <div>
            {title && <h2>{title}</h2>}
            {subtitle && <p>{subtitle}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </section>
  )
}

export function Stat({ label, value, note, icon = '◈', tone = 'blue' }) {
  return (
    <div className={`stat-card stat-${tone}`}>
      <div className="stat-top">
        <span>{label}</span>
        <span className="stat-icon" aria-hidden="true">{icon}</span>
      </div>
      <strong>{value ?? '—'}</strong>
      {note && <small>{note}</small>}
    </div>
  )
}

export function Status({ value }) {
  const raw = String(value || '—')
  const tone = raw.includes('FINAL') || raw === 'FINALLY_APPROVED' || raw === 'SUCCEEDED' || raw === 'VALID'
    ? 'success'
    : raw === 'REVIEWED' || raw === 'TEACHER_REVIEWED' || raw === 'PROCESSED'
      ? 'info'
      : raw.includes('PENDING') || raw.includes('REVIEW') || raw === 'REQUIRES_REVIEW'
        ? 'warning'
        : raw === 'FAILED' || raw === 'INVALID'
          ? 'danger'
          : 'neutral'
  const labels = {
    NOT_PROCESSED: 'لم تبدأ المعالجة',
    PROCESSED: 'تم التصحيح الآلي',
    PENDING_REVIEW: 'بانتظار المراجعة',
    REVIEWED: 'تمت مراجعة المعلم',
    FINALLY_APPROVED: 'معتمد نهائياً',
    SUCCEEDED: 'ناجح',
    REQUIRES_REVIEW: 'يتطلب مراجعة',
    FAILED: 'فشل',
    VALID: 'صورة صالحة',
    LOW_QUALITY: 'جودة منخفضة',
    INVALID: 'غير صالحة',
    NO_ANSWER_SHEET: 'لا توجد ورقة',
    FINAL: 'معتمد نهائياً',
    FINAL_APPROVED: 'معتمد نهائياً',
    TEACHER_REVIEWED: 'راجعها المعلم',
  }
  return <span className={`status status-${tone}`}>{labels[raw] || raw.replaceAll('_', ' ')}</span>
}

export function Empty({ title = 'لا توجد بيانات بعد', detail = 'ستظهر البيانات هنا عند إضافتها إلى النظام.' }) {
  return <div className="empty-state"><span>◇</span><strong>{title}</strong><p>{detail}</p></div>
}

export function Loading({ label = 'جارٍ تحميل البيانات...' }) {
  return <div className="loading-state"><span className="spinner" />{label}</div>
}

export function Modal({ title, subtitle, onClose, children, wide = false }) {
  useEffect(() => {
    const onKey = (event) => event.key === 'Escape' && onClose?.()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose?.()}>
      <section className={`modal ${wide ? 'modal-wide' : ''}`} role="dialog" aria-modal="true" aria-label={title}>
        <header className="modal-header">
          <div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>
          <button className="icon-button" onClick={onClose} aria-label="إغلاق">×</button>
        </header>
        <div className="modal-content">{children}</div>
      </section>
    </div>
  )
}

export function Alert({ tone = 'info', children, onClose }) {
  return (
    <div className={`alert alert-${tone}`} role="status">
      <span>{children}</span>
      {onClose && <button className="alert-close" onClick={onClose} aria-label="إغلاق">×</button>}
    </div>
  )
}

const ARABIC_MONTHS = [
  ['01', '01 - يناير'],
  ['02', '02 - فبراير'],
  ['03', '03 - مارس'],
  ['04', '04 - أبريل'],
  ['05', '05 - مايو'],
  ['06', '06 - يونيو'],
  ['07', '07 - يوليو'],
  ['08', '08 - أغسطس'],
  ['09', '09 - سبتمبر'],
  ['10', '10 - أكتوبر'],
  ['11', '11 - نوفمبر'],
  ['12', '12 - ديسمبر'],
]

export function DateSelect({ value = '', onChange, startYear = 2024, endYear = 2031 }) {
  const parts = String(value || '').match(/^(\d{4})-(\d{2})-(\d{2})$/)
  const year = parts ? parts[1] : ''
  const month = parts ? parts[2] : ''
  const day = parts ? parts[3] : ''

  const years = []
  for (let y = startYear; y <= endYear; y += 1) years.push(String(y))
  if (year && !years.includes(year)) years.unshift(year)

  const daysInMonth = (y, m) => {
    const yy = Number(y) || 2026
    const mm = Number(m) || 1
    return new Date(yy, mm, 0).getDate()
  }
  const maxDay = daysInMonth(year, month)
  const days = Array.from({ length: maxDay }, (_, i) => String(i + 1).padStart(2, '0'))

  const emit = (nextY, nextM, nextD) => {
    if (!nextY && !nextM && !nextD) {
      onChange?.('')
      return
    }
    const today = new Date()
    const y = nextY || String(today.getFullYear())
    const m = nextM || String(today.getMonth() + 1).padStart(2, '0')
    const maxD = daysInMonth(y, m)
    const rawD = Number(nextD || String(today.getDate()).padStart(2, '0'))
    const d = String(Math.min(Math.max(1, rawD), maxD)).padStart(2, '0')
    onChange?.(`${y}-${m}-${d}`)
  }

  const pickToday = () => {
    const now = new Date()
    const y = String(now.getFullYear())
    const m = String(now.getMonth() + 1).padStart(2, '0')
    const d = String(now.getDate()).padStart(2, '0')
    onChange?.(`${y}-${m}-${d}`)
  }

  return (
    <div className="date-select-group">
      <select aria-label="اليوم" value={day} onChange={(e) => emit(year, month, e.target.value)}>
        <option value="">اليوم</option>
        {days.map((d) => <option key={d} value={d}>{Number(d)}</option>)}
      </select>
      <select aria-label="الشهر" value={month} onChange={(e) => emit(year, e.target.value, day)}>
        <option value="">الشهر</option>
        {ARABIC_MONTHS.map(([val, label]) => <option key={val} value={val}>{label}</option>)}
      </select>
      <select aria-label="السنة" value={year} onChange={(e) => emit(e.target.value, month, day)}>
        <option value="">السنة</option>
        {years.map((y) => <option key={y} value={y}>{y}</option>)}
      </select>
      <button type="button" className="date-quick-btn" onClick={pickToday} title="تعيين تاريخ اليوم">اليوم</button>
    </div>
  )
}

