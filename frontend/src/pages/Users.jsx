import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api'
import { formatDate, formatNumber } from '../lib/format'
import { Alert, Button, Card, Empty, Field, Loading, PageTitle, Status } from '../components/common'

const empty = { username: '', full_name: '', password: '', role_name: 'Teacher' }

export default function Users({ user, notify }) {
  const [users, setUsers] = useState([])
  const [loading, setLoading] = useState(true)
  const [form, setForm] = useState(empty)
  const [busy, setBusy] = useState(false)
  const [updatingId, setUpdatingId] = useState(null)
  const [error, setError] = useState('')
  const [created, setCreated] = useState(null)

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const result = await api('/auth/users')
      setUsers(result.items || [])
    } catch (err) { setError(err.message) }
    finally { setLoading(false) }
  }, [])

  useEffect(() => { load() }, [load])

  const submit = async (event) => {
    event.preventDefault(); setBusy(true); setError(''); setCreated(null)
    try {
      const result = await api('/auth/users', { method: 'POST', body: form })
      setCreated(result); setForm(empty)
      notify('تم إنشاء حساب المستخدم بنجاح.', 'success')
      await load()
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }

  const updateUser = async (target, patch, successMsg) => {
    setUpdatingId(target.user_id); setError('')
    try {
      await api(`/auth/users/${target.user_id}`, { method: 'PATCH', body: patch })
      notify(successMsg, 'success')
      await load()
    } catch (err) { setError(err.message) }
    finally { setUpdatingId(null) }
  }

  return (
    <div className="page-stack">
      <PageTitle
        eyebrow="إدارة النظام"
        title="حسابات المستخدمين والصلاحيات"
        subtitle="إدارة حسابات المسؤولين والمعلمين والمراجعين وتحديد صلاحيات كل حساب."
        actions={<Button variant="secondary" onClick={load} disabled={loading}>↻ تحديث القائمة</Button>}
      />
      {error && <Alert tone="danger" onClose={() => setError('')}>{error}</Alert>}
      {created && <Alert tone="success" onClose={() => setCreated(null)}>تم إنشاء الحساب: {created.full_name} · {created.role_name} · رقم المستخدم #{created.user_id}</Alert>}

      <Card title={`المستخدمون المسجلون (${users.length})`} subtitle="يمكنك تعديل الدور أو تفعيل/تعطيل أي حساب مباشرة (مع حماية آخر مسؤول نشط).">
        {loading ? <Loading /> : users.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>المستخدم</th>
                  <th>اسم الدخول</th>
                  <th>الدور</th>
                  <th>المقررات / الاختبارات</th>
                  <th>آخر دخول</th>
                  <th>الحالة</th>
                  <th>إجراء</th>
                </tr>
              </thead>
              <tbody>
                {users.map((item) => {
                  const isSelf = Number(item.user_id) === Number(user?.user_id)
                  const isBusy = updatingId === item.user_id
                  return (
                    <tr key={item.user_id}>
                      <td><strong>{item.full_name}</strong>{isSelf && <small className="cell-sub">حسابك الحالي</small>}</td>
                      <td><span className="id-chip">@{item.username}</span></td>
                      <td>
                        <select
                          aria-label={`دور ${item.full_name}`}
                          value={item.role_name}
                          disabled={isBusy || isSelf}
                          onChange={(e) => updateUser(item, { role_name: e.target.value }, `تم تغيير دور ${item.full_name} بنجاح.`)}
                        >
                          <option value="Admin">مسؤول Admin</option>
                          <option value="Teacher">معلم Teacher</option>
                          <option value="Reviewer">مراجع Reviewer</option>
                        </select>
                      </td>
                      <td>{formatNumber(item.course_count)} مقرر · {formatNumber(item.exam_count)} اختبار</td>
                      <td>{formatDate(item.last_login_at)}</td>
                      <td><Status value={item.is_active ? 'SUCCEEDED' : 'INVALID'} /></td>
                      <td>
                        {!isSelf && (
                          <Button
                            size="sm"
                            variant={item.is_active ? 'danger-ghost' : 'secondary'}
                            disabled={isBusy}
                            onClick={() => updateUser(item, { is_active: !item.is_active }, item.is_active ? `تم تعطيل حساب ${item.full_name}.` : `تم تفعيل حساب ${item.full_name}.`)}
                          >
                            {item.is_active ? 'تعطيل' : 'تفعيل'}
                          </Button>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : <Empty title="لا يوجد مستخدمون" />}
      </Card>

      <div className="dashboard-columns">
        <Card title="إنشاء حساب جديد" subtitle="هذه العملية متاحة للمسؤول Admin فقط.">
          <form className="form-stack" onSubmit={submit}>
            <Field label="اسم المستخدم"><input required minLength="3" maxLength="80" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} autoComplete="off" /></Field>
            <Field label="الاسم الكامل"><input required minLength="2" maxLength="200" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></Field>
            <Field label="كلمة المرور" hint="12 حرفاً على الأقل. استخدم كلمة مرور قوية وفريدة."><input required type="password" minLength="12" maxLength="256" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} autoComplete="new-password" /></Field>
            <Field label="الدور"><select value={form.role_name} onChange={(e) => setForm({ ...form, role_name: e.target.value })}><option value="Teacher">معلم Teacher</option><option value="Reviewer">مراجع Reviewer</option><option value="Admin">مسؤول Admin</option></select></Field>
            <Button type="submit" disabled={busy}>{busy ? 'جارٍ إنشاء الحساب...' : 'إنشاء الحساب'}</Button>
          </form>
        </Card>
        <Card title="الأدوار والصلاحيات">
          <div className="role-list">
            <div><span className="role-icon role-admin">A</span><section><strong>Admin · مسؤول النظام</strong><p>إدارة المستخدمين، رؤية شاملة لجميع المقررات والاختبارات والطلاب، حذف السجلات، واعتماد الدرجات النهائية.</p></section></div>
            <div><span className="role-icon role-teacher">T</span><section><strong>Teacher · معلم</strong><p>مساحة عمل مستقلة لمقرراته وطلابه واختباراته فقط؛ رفع أوراق الاختبار ونموذج الإجابة، التصحيح الآلي، ومراجعة الدرجات.</p></section></div>
            <div><span className="role-icon role-reviewer">R</span><section><strong>Reviewer · مراجع</strong><p>استعراض جميع السجلات والاختبارات والتقارير وكشوف الدرجات وتصديرها للقراءة فقط دون تعديل.</p></section></div>
          </div>
          <div className="workflow-note"><span>ⓘ</span><p>كل معلم يعمل في مساحة معزولة تماماً عن المعلمين الآخرين. عند إنشاء مستخدم جديد يبدأ بمساحة نظيفة خاصة به.</p></div>
        </Card>
      </div>
    </div>
  )
}
