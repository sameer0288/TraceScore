import { CheckCircle2, ShieldCheck } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Navigate, useNavigate } from 'react-router-dom'
import { Button, ErrorBox, Field, inputClass } from '../components/ui'
import { useAuth } from '../lib/auth'

// seeded demo accounts (password Demo@12345), see README
const DEMO = [
  { email: 'root@tracescore.test', role: 'Super Admin', org: 'All organizations' },
  { email: 'helen@telvana.test', role: 'Org Admin', org: 'Telvana Broadband' },
  { email: 'ravi@telvana.test', role: 'Quality Manager', org: 'Telvana Broadband' },
  { email: 'sofia@telvana.test', role: 'Reviewer', org: 'Telvana Broadband' },
  { email: 'priya@telvana.test', role: 'Support Agent', org: 'Telvana Broadband' },
  { email: 'grace@cartwell.test', role: 'Org Admin', org: 'Cartwell Home Goods' },
]

export default function Login() {
  const { user, login } = useAuth()
  const nav = useNavigate()
  const [email, setEmail] = useState('ravi@telvana.test')
  const [password, setPassword] = useState('Demo@12345')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  if (user) return <Navigate to="/" replace />

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await login(email, password)
      nav('/')
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid min-h-full lg:grid-cols-2">
      <div className="relative hidden overflow-hidden bg-gradient-to-br from-brand-700 via-brand-600 to-indigo-500 p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div className="flex items-center gap-2.5">
          <span className="grid size-9 place-items-center rounded-lg bg-white/15"><ShieldCheck className="size-5" /></span>
          <span className="text-lg font-semibold">TraceScore</span>
        </div>
        <div>
          <h1 className="max-w-md text-3xl font-semibold leading-tight">Every support conversation, scored with evidence you can trace.</h1>
          <ul className="mt-8 space-y-3 text-sm text-indigo-100">
            {['AI scores backed by transcript quotes and policy citations',
              'Agent claims verified against your own documentation',
              'Human review with the original AI result preserved',
              'Regression gates that stop a cheaper model from slipping through'].map((t) => (
              <li key={t} className="flex items-start gap-2"><CheckCircle2 className="mt-0.5 size-4 shrink-0 text-indigo-200" />{t}</li>
            ))}
          </ul>
        </div>
        <p className="text-xs text-indigo-200">Demo build. All organizations, people and policies are fictional.</p>
      </div>

      <div className="flex items-center justify-center px-4 py-10 sm:px-8">
        <div className="w-full max-w-sm">
          <div className="mb-8 lg:hidden">
            <div className="flex items-center gap-2.5">
              <span className="grid size-9 place-items-center rounded-lg bg-brand-600 text-white"><ShieldCheck className="size-5" /></span>
              <span className="text-lg font-semibold text-slate-900">TraceScore</span>
            </div>
          </div>
          <h2 className="text-2xl font-semibold tracking-tight text-slate-900">Sign in</h2>
          <p className="mt-1 text-sm text-slate-500">Use a demo account below or your own credentials.</p>
          <form onSubmit={submit} className="mt-6 space-y-4">
            <Field label="Email">
              <input className={inputClass} type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
            </Field>
            <Field label="Password">
              <input className={inputClass} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </Field>
            <ErrorBox error={error} />
            <Button type="submit" loading={busy} className="w-full">Sign in</Button>
          </form>

          <div className="mt-8">
            <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">Demo accounts · password Demo@12345</p>
            <div className="grid gap-1.5">
              {DEMO.map((d) => (
                <button key={d.email} type="button" onClick={() => { setEmail(d.email); setPassword('Demo@12345') }}
                  className={`flex items-center justify-between rounded-lg border px-3 py-2 text-left text-sm transition-colors ${email === d.email ? 'border-brand-500 bg-brand-50' : 'border-slate-200 hover:bg-slate-50'}`}>
                  <span>
                    <span className="block font-medium text-slate-800">{d.role}</span>
                    <span className="block text-xs text-slate-500">{d.org}</span>
                  </span>
                  <span className="text-xs text-slate-400">{d.email}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
