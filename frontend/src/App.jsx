import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, setToken, getToken } from './lib/api'
import { Alert, Button, Field, Loading } from './components/common'
import Dashboard from './pages/Dashboard'
import Students from './pages/Students'
import Courses from './pages/Courses'
import Exams from './pages/Exams'
import ExamWorkspace from './pages/ExamWorkspace'
import Users from './pages/Users'
import Reports from './pages/Reports'
import './App.css'

const navigation = [
  { id: 'dashboard', label: 'لوحة المعلومات', icon: '◫', roles: ['Admin', 'Teacher', 'Reviewer'] },
  { id: 'courses', label: 'المقررات', icon: '▦', roles: ['Admin', 'Teacher', 'Reviewer'] },
  { id: 'students', label: 'الطلاب', icon: '♙', roles: ['Admin', 'Teacher', 'Reviewer'] },
  { id: 'exams', label: 'الاختبارات', icon: '▤', roles: ['Admin', 'Teacher', 'Reviewer'] },
  { id: 'reports', label: 'التقارير', icon: '▥', roles: ['Admin', 'Teacher', 'Reviewer'] },
  { id: 'users', label: 'المستخدمون', icon: '♧', roles: ['Admin'] },
]

const roleLabels = { Admin: 'مسؤول النظام', Teacher: 'معلم', Reviewer: 'مراجع' }
const rolePillClasses = { Admin: 'role-pill-admin', Teacher: 'role-pill-teacher', Reviewer: 'role-pill-reviewer' }

function AuthScreen({ onAuthenticated }) {
  const [mode, setMode] = useState('login')
  const [adminLogin, setAdminLogin] = useState({ username: '', password: '' })
  const [userLogin, setUserLogin] = useState({ username: '', password: '' })
  const [registration, setRegistration] = useState({ username: '', full_name: '', password: '' })
  const [admin, setAdmin] = useState({ username: '', full_name: '', password: '' })
  const [bootstrapRequired, setBootstrapRequired] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    api('/auth/bootstrap-status')
      .then((result) => setBootstrapRequired(Boolean(result.required)))
      .catch(() => setBootstrapRequired(false))
  }, [])

  const activeForm = mode === 'admin-login' ? adminLogin : mode === 'login' ? userLogin : mode === 'register' ? registration : admin
  const setActiveForm = mode === 'admin-login' ? setAdminLogin : mode === 'login' ? setUserLogin : mode === 'register' ? setRegistration : setAdmin

  const submit = async (event) => {
    event.preventDefault(); setBusy(true); setError('')
    try {
      // Clear any previous user's token before authenticating a new session.
      setToken(null)
      const endpoint = ['login', 'admin-login'].includes(mode) ? '/auth/login' : mode === 'register' ? '/auth/register' : '/auth/bootstrap-admin'
      const result = await api(endpoint, { method: 'POST', body: activeForm })
      if (mode === 'admin-login' && result.user?.role_name !== 'Admin') {
        throw new Error('هذا الحساب ليس حساب مسؤول النظام. استخدم تبويب «مستخدم سابق» للدخول كمعلم أو مراجع.')
      }
      setToken(result.access_token)
      onAuthenticated(result.user)
    } catch (err) {
      setToken(null)
      setError(err.message)
    }
    finally { setBusy(false) }
  }

  const title = mode === 'admin-login' ? 'دخول مسؤول النظام' : mode === 'login' ? 'تسجيل دخول المعلم / المراجع' : mode === 'register' ? 'إنشاء حساب معلم جديد' : 'إنشاء المسؤول الأول'
  const description = mode === 'admin-login'
    ? 'دخول خاص بمسؤول النظام لإدارة المستخدمين، مراجعة جميع الاختبارات، واعتماد الدرجات النهائية.'
    : mode === 'login'
      ? 'أدخل بياناتك للوصول إلى مساحة عملك الخاصة (المعلم يرى مقرراته واختباراته فقط، والمراجع بوضع القراءة).'
      : mode === 'register'
        ? 'أنشئ حساب معلم جديد بمساحة عمل مستقلة لإدارة مقرراتك وطلابك وتصحيح اختباراتك.'
        : 'تُستخدم هذه الخطوة مرة واحدة فقط عند إعداد قاعدة بيانات جديدة.'

  return (
    <div className="auth-screen" dir="rtl">
      <div className="auth-backdrop" />
      <div className="auth-layout">
        <section className="auth-brand-panel">
          <div className="brand-lockup"><span className="brand-mark">م</span><div><strong>مَدار</strong><small>SMART ARABIC GRADER</small></div></div>
          <div className="auth-brand-copy">
            <span className="eyebrow">منظومة التصحيح الذكي</span>
            <h1>من ورقة الإجابة<br />إلى نتيجة موثوقة.</h1>
            <p>منصة موحدة لإدارة الاختبارات، استخراج الأسئلة ومفاتيح الإجابة، قراءة الإجابات العربية، والتصحيح الآلي والمراجعة.</p>
          </div>
          <div className="auth-feature-list">
            <div><span>01</span><strong>صلاحيات مستقلة لكل دور ومساحة عمل خاصة لكل معلم</strong></div>
            <div><span>02</span><strong>استخراج الأسئلة من ورقة الاختبار ونموذج الإجابة</strong></div>
            <div><span>03</span><strong>تصحيح آلي فوري ومراجعة بشرية واعتماد آمن</strong></div>
          </div>
          <div className="auth-brand-footer">MADAR · LOCAL-FIRST ACADEMIC PLATFORM</div>
        </section>

        <section className="auth-form-panel">
          <div className="auth-mobile-brand"><span className="brand-mark">م</span><strong>مَدار</strong></div>
          <div className="auth-form-heading">
            <span className="eyebrow">{mode === 'admin-login' ? 'دخول مسؤول النظام' : mode === 'login' ? 'مرحباً بعودتك' : mode === 'register' ? 'حساب معلم مستقل' : 'التهيئة الأولية'}</span>
            <h2>{title}</h2><p>{description}</p>
          </div>
          <div className="auth-mode-switch">
            <button type="button" className={mode === 'admin-login' ? 'active' : ''} onClick={() => { setMode('admin-login'); setError('') }}>مسؤول النظام</button>
            <button type="button" className={mode === 'login' ? 'active' : ''} onClick={() => { setMode('login'); setError('') }}>مستخدم سابق</button>
            <button type="button" className={mode === 'register' ? 'active' : ''} onClick={() => { setMode('register'); setError('') }}>مستخدم جديد</button>
            {bootstrapRequired && <button type="button" className={mode === 'bootstrap' ? 'active' : ''} onClick={() => { setMode('bootstrap'); setError('') }}>إعداد أول مسؤول</button>}
          </div>
          {error && <Alert tone="danger">{error}</Alert>}
          <form className="form-stack auth-form" onSubmit={submit} key={mode}>
            {['register', 'bootstrap'].includes(mode) && <Field label="الاسم الكامل"><input required minLength="2" maxLength="200" value={activeForm.full_name} onChange={(e) => setActiveForm({ ...activeForm, full_name: e.target.value })} autoComplete="off" /></Field>}
            <Field label="اسم المستخدم"><input required minLength={['login', 'admin-login'].includes(mode) ? 1 : 3} maxLength="80" type="text" value={activeForm.username} onChange={(e) => setActiveForm({ ...activeForm, username: e.target.value })} autoComplete="off" autoCapitalize="none" spellCheck={false} /></Field>
            <Field label="كلمة المرور" hint={['login', 'admin-login'].includes(mode) ? undefined : '12 حرفاً على الأقل.'}><input required type="password" minLength={['login', 'admin-login'].includes(mode) ? 1 : 12} maxLength="256" value={activeForm.password} onChange={(e) => setActiveForm({ ...activeForm, password: e.target.value })} autoComplete={['login', 'admin-login'].includes(mode) ? 'current-password' : 'new-password'} /></Field>
            <Button type="submit" block disabled={busy}>{busy ? 'جارٍ التحقق...' : mode === 'admin-login' ? 'دخول المسؤول ←' : mode === 'login' ? 'دخول إلى مدار ←' : mode === 'register' ? 'إنشاء حساب معلم ←' : 'إنشاء حساب المسؤول ←'}</Button>
          </form>
          <div className="auth-security"><span>◈</span><p>اتصال محلي آمن · صلاحيات حسب الدور · عزل بيانات المعلمين · قاعدة بيانات SQLite</p></div>
        </section>
      </div>
    </div>
  )
}

export default function App() {
  const [user, setUser] = useState(null)
  const [authLoading, setAuthLoading] = useState(Boolean(getToken()))
  const [activePage, setActivePage] = useState('dashboard')
  const [selectedExamId, setSelectedExamId] = useState(null)
  const [notice, setNotice] = useState(null)
  const [sidebarOpen, setSidebarOpen] = useState(false)

  const notify = useCallback((message, tone = 'info') => {
    setNotice({ message, tone })
    window.clearTimeout(window.__madarToastTimer)
    window.__madarToastTimer = window.setTimeout(() => setNotice(null), 5000)
  }, [])

  useEffect(() => {
    const unauthorized = () => {
      setUser(null)
      setToken(null)
      setSelectedExamId(null)
      setActivePage('dashboard')
      notify('انتهت الجلسة أو لم يعد رمز الدخول صالحاً. سجّل الدخول مرة أخرى.', 'warning')
    }
    window.addEventListener('madar:unauthorized', unauthorized)
    return () => window.removeEventListener('madar:unauthorized', unauthorized)
  }, [notify])

  useEffect(() => {
    const token = getToken()
    if (!token) return
    api('/auth/me')
      .then(setUser)
      .catch(() => setToken(null))
      .finally(() => setAuthLoading(false))
  }, [])

  const handleAuthenticated = (authenticatedUser) => {
    setSelectedExamId(null)
    setActivePage('dashboard')
    setUser(authenticatedUser)
    const roleText = roleLabels[authenticatedUser.role_name] || authenticatedUser.role_name
    notify(`مرحباً ${authenticatedUser.full_name || authenticatedUser.username} (${roleText})`, 'success')
  }

  const logout = () => {
    setToken(null); setUser(null); setSelectedExamId(null); setActivePage('dashboard')
    notify('تم تسجيل الخروج بنجاح.', 'info')
  }

  const openExam = (examId) => {
    setSelectedExamId(examId)
    setActivePage('exam-workspace')
  }

  const navItems = useMemo(() => navigation.filter((item) => item.roles.includes(user?.role_name)), [user])
  const currentTitle = activePage === 'exam-workspace' ? 'مساحة الاختبار' : navigation.find((item) => item.id === activePage)?.label || 'مدار'

  if (authLoading) return <div className="app-loading"><Loading label="جارٍ التحقق من الجلسة..." /></div>
  if (!user) return <AuthScreen onAuthenticated={handleAuthenticated} />

  return (
    <div className="app-shell" dir="rtl" key={user.user_id}>
      {sidebarOpen && <button className="mobile-scrim" aria-label="إغلاق القائمة" onClick={() => setSidebarOpen(false)} />}
      <aside className={`sidebar ${sidebarOpen ? 'sidebar-open' : ''}`}>
        <div className="sidebar-brand">
          <span className="brand-mark">م</span>
          <div><strong>مَدار</strong><small>SMART GRADER</small></div>
          <button className="sidebar-close" onClick={() => setSidebarOpen(false)} aria-label="إغلاق القائمة">×</button>
        </div>
        <div className="sidebar-section-label">القائمة الرئيسية</div>
        <nav className="side-nav">
          {navItems.map((item) => (
            <button key={item.id} className={`nav-item ${(activePage === item.id || (activePage === 'exam-workspace' && item.id === 'exams')) ? 'active' : ''}`} onClick={() => { setActivePage(item.id); setSidebarOpen(false) }}>
              <span className="nav-icon">{item.icon}</span><span>{item.label}</span>
              {(activePage === item.id) && <i />}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-status"><span className="connection-dot" /><div><strong>النظام المحلي</strong><small>{user.role_name === 'Admin' ? 'صلاحيات شاملة' : user.role_name === 'Teacher' ? 'مساحة عمل مستقلة' : 'وضع قراءة فقط'}</small></div></div>
          <div className="sidebar-user">
            <span className="user-avatar">{(user.full_name || user.username || 'م').charAt(0)}</span>
            <div className="user-meta"><strong>{user.full_name || user.username}</strong><small>@{user.username} · {roleLabels[user.role_name] || user.role_name}</small></div>
            <button className="logout-button" onClick={logout} title="تسجيل الخروج">⇥</button>
          </div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="topbar-start">
            <button className="menu-toggle" onClick={() => setSidebarOpen(true)} aria-label="فتح القائمة">☰</button>
            <div><span className="topbar-kicker">منظومة مدار</span><strong>{currentTitle}</strong></div>
          </div>
          <div className="topbar-end">
            <span className="topbar-date">{new Intl.DateTimeFormat('ar', { dateStyle: 'full' }).format(new Date())}</span>
            <span className={`role-pill ${rolePillClasses[user.role_name] || ''}`}>{roleLabels[user.role_name] || user.role_name}</span>
            <div className="topbar-user"><span className="user-avatar">{(user.full_name || 'م').charAt(0)}</span><div><strong>{user.full_name || user.username}</strong><small>@{user.username}</small></div></div>
          </div>
        </header>

        <div className="content-area">
          {notice && <div className="toast-wrap"><Alert tone={notice.tone} onClose={() => setNotice(null)}>{notice.message}</Alert></div>}
          {activePage === 'dashboard' && <Dashboard user={user} onOpenExam={openExam} onNavigate={setActivePage} />}
          {activePage === 'courses' && <Courses user={user} notify={notify} onOpenExam={openExam} />}
          {activePage === 'students' && <Students user={user} notify={notify} />}
          {activePage === 'exams' && <Exams user={user} onOpenExam={openExam} notify={notify} />}
          {activePage === 'exam-workspace' && selectedExamId && <ExamWorkspace examId={selectedExamId} user={user} onBack={() => setActivePage('exams')} notify={notify} />}
          {activePage === 'users' && user.role_name === 'Admin' && <Users user={user} notify={notify} />}
          {activePage === 'reports' && <Reports user={user} onOpenExam={openExam} />}
          {activePage === 'exam-workspace' && !selectedExamId && <Exams user={user} onOpenExam={openExam} notify={notify} />}
        </div>
        <footer className="app-footer"><span>مَدار · نظام التصحيح الذكي</span><span>Smart Arabic Grader · Role-Isolated Workspace</span></footer>
      </main>
    </div>
  )
}
