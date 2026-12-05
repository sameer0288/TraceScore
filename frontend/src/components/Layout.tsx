import {
  Activity, BarChart3, BookOpen, Boxes, ClipboardCheck, Cpu, Database, FileText, FlaskConical, GitCompareArrows,
  LayoutDashboard, ListChecks, LogOut, Menu, MessagesSquare, Settings2, ShieldCheck, Users, X,
} from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import { titleCase } from '../lib/format'
import { cx } from './ui'

interface NavItem { to: string; label: string; icon: ReactNode; perm: string }
const sections: { title: string; items: NavItem[] }[] = [
  { title: 'Overview', items: [
    { to: '/', label: 'Dashboard', icon: <LayoutDashboard />, perm: 'dashboard.read' },
    { to: '/analytics', label: 'Analytics', icon: <BarChart3 />, perm: 'analytics.read' },
  ] },
  { title: 'Quality', items: [
    { to: '/conversations', label: 'Conversations', icon: <MessagesSquare />, perm: 'conversations.read' },
    { to: '/evaluations', label: 'Evaluations', icon: <ClipboardCheck />, perm: 'evaluations.read' },
    { to: '/reviews', label: 'Review queue', icon: <ListChecks />, perm: 'reviews.write' },
    { to: '/knowledge', label: 'Knowledge base', icon: <BookOpen />, perm: 'kb.read' },
  ] },
  { title: 'AI configuration', items: [
    { to: '/criteria', label: 'Criteria', icon: <ShieldCheck />, perm: 'criteria.read' },
    { to: '/prompts', label: 'Prompts', icon: <FileText />, perm: 'prompts.read' },
    { to: '/configs', label: 'Model configs', icon: <Cpu />, perm: 'configs.read' },
  ] },
  { title: 'AI reliability', items: [
    { to: '/playground', label: 'Playground', icon: <GitCompareArrows />, perm: 'playground.run' },
    { to: '/datasets', label: 'Datasets', icon: <Database />, perm: 'datasets.read' },
    { to: '/regression', label: 'Regression tests', icon: <FlaskConical />, perm: 'datasets.read' },
    { to: '/observability', label: 'Observability', icon: <Activity />, perm: 'observability.read' },
    { to: '/jobs', label: 'Jobs', icon: <Boxes />, perm: 'jobs.manage' },
  ] },
  { title: 'Admin', items: [
    { to: '/admin', label: 'Users & settings', icon: <Users />, perm: 'users.manage' },
  ] },
]

function Logo() {
  return (
    <div className="flex items-center gap-2.5">
      <span className="grid size-8 place-items-center rounded-lg bg-brand-600 text-white shadow-sm">
        <Settings2 className="size-4" />
      </span>
      <div className="leading-tight">
        <p className="text-sm font-semibold text-slate-900">TraceScore</p>
        <p className="text-[11px] text-slate-500">Support QA & Compliance</p>
      </div>
    </div>
  )
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { can } = useAuth()
  return (
    <nav className="flex-1 space-y-5 overflow-y-auto px-3 py-4">
      {sections.map((s) => {
        const items = s.items.filter((i) => can(i.perm))
        if (!items.length) return null
        return (
          <div key={s.title}>
            <p className="px-2 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">{s.title}</p>
            <ul className="space-y-0.5">
              {items.map((i) => (
                <li key={i.to}>
                  <NavLink to={i.to} end={i.to === '/'} onClick={onNavigate}
                    className={({ isActive }) => cx('flex items-center gap-2.5 rounded-lg px-2 py-1.5 text-sm font-medium transition-colors [&_svg]:size-4',
                      isActive ? 'bg-brand-50 text-brand-700' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900')}>
                    {i.icon}
                    {i.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        )
      })}
    </nav>
  )
}

function OrgAndUser() {
  const { user, orgs, orgId, switchOrg, logout } = useAuth()
  const org = orgs.find((o) => o.id === orgId)
  return (
    <div className="border-t border-slate-200 p-3">
      {user?.role === 'super_admin' ? (
        <label className="mb-3 block">
          <span className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-slate-400">Organization</span>
          <select value={orgId ?? ''} onChange={(e) => switchOrg(Number(e.target.value))}
            className="w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm">
            {orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
        </label>
      ) : (
        <p className="mb-3 truncate px-1 text-xs text-slate-500">{org?.name}</p>
      )}
      <div className="flex items-center gap-2.5">
        <span className="grid size-8 shrink-0 place-items-center rounded-full bg-slate-200 text-xs font-semibold text-slate-700">
          {user?.name.split(' ').map((p) => p[0]).slice(0, 2).join('')}
        </span>
        <div className="min-w-0 flex-1 leading-tight">
          <p className="truncate text-sm font-medium text-slate-800">{user?.name}</p>
          <p className="truncate text-xs text-slate-500">{titleCase(user?.role)}</p>
        </div>
        <button onClick={logout} className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700" title="Sign out" aria-label="Sign out">
          <LogOut className="size-4" />
        </button>
      </div>
    </div>
  )
}

export default function Layout() {
  const [open, setOpen] = useState(false)
  const { pathname } = useLocation()
  useEffect(() => setOpen(false), [pathname])

  return (
    <div className="flex h-full">
      {/* desktop sidebar */}
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-200 bg-white lg:flex">
        <div className="border-b border-slate-200 px-4 py-4"><Logo /></div>
        <Sidebar />
        <OrgAndUser />
      </aside>

      {/* mobile drawer */}
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-slate-900/40" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 flex w-72 max-w-[85%] flex-col bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 px-4 py-4">
              <Logo />
              <button onClick={() => setOpen(false)} className="rounded-md p-1 text-slate-500 hover:bg-slate-100" aria-label="Close menu"><X className="size-5" /></button>
            </div>
            <Sidebar onNavigate={() => setOpen(false)} />
            <OrgAndUser />
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-slate-200 bg-white/90 px-4 py-3 backdrop-blur lg:hidden">
          <button onClick={() => setOpen(true)} className="rounded-md p-1.5 text-slate-600 hover:bg-slate-100" aria-label="Open menu"><Menu className="size-5" /></button>
          <Logo />
        </header>
        <main className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}
