import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { useToast } from '../components/toast'
import { Badge, Button, Card, DataTable, ErrorBox, Field, Loading, Modal, PageHeader, Select, Tabs, inputClass } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, titleCase } from '../lib/format'
import type { Dataset, Org, User } from '../lib/types'

const ROLES = ['org_admin', 'quality_manager', 'reviewer', 'support_agent']
const GATE_LABELS: Record<string, string> = {
  min_violation_recall: 'Min violation recall (0–1)', min_violation_precision: 'Min violation precision (0–1)',
  min_accuracy: 'Min accuracy (0–1)', max_score_mae: 'Max score error (points)', max_failure_rate: 'Max failure rate (0–1)',
  max_recall_drop_vs_baseline: 'Max recall drop vs production (0–1)',
}

function Users() {
  const qc = useQueryClient()
  const toast = useToast()
  const { user: me } = useAuth()
  const users = useQuery({ queryKey: ['users'], queryFn: () => api<User[]>('/users') })
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({ name: '', email: '', role: 'reviewer', password: '' })
  const create = useMutation({
    mutationFn: () => api('/users', { body: form }),
    onSuccess: () => { toast.success('User created'); setOpen(false); setForm({ name: '', email: '', role: 'reviewer', password: '' }); qc.invalidateQueries({ queryKey: ['users'] }) },
    onError: toast.error,
  })
  const patch = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<User> }) => api(`/users/${id}`, { method: 'PATCH', body }),
    onSuccess: () => { toast.success('User updated'); qc.invalidateQueries({ queryKey: ['users'] }) },
    onError: toast.error,
  })
  const submit = (e: FormEvent) => { e.preventDefault(); create.mutate() }

  return (
    <Card title="Users" subtitle="People in this organization and their roles"
      actions={<Button size="sm" onClick={() => setOpen(true)}><Plus className="size-4" />Add user</Button>}>
      {users.isLoading ? <Loading /> : (
        <DataTable rows={users.data ?? []} rowKey={(u) => u.id}
          columns={[
            { key: 'n', header: 'Name', cell: (u) => <div><p className="font-medium text-slate-900">{u.name}</p><p className="text-xs text-slate-500">{u.email}</p></div> },
            { key: 'r', header: 'Role', cell: (u) => u.id === me?.id ? <Badge tone="indigo">{titleCase(u.role)}</Badge> : (
              <Select className="w-44 py-1.5" value={u.role} onChange={(role) => patch.mutate({ id: u.id, body: { role: role as User['role'] } })}
                options={ROLES.map((r) => ({ value: r, label: titleCase(r) }))} />) },
            { key: 's', header: 'Status', cell: (u) => u.is_active ? <Badge tone="green">Active</Badge> : <Badge>Disabled</Badge> },
            { key: 'a', header: '', cell: (u) => u.id !== me?.id && (
              <Button size="sm" variant="ghost" onClick={() => patch.mutate({ id: u.id, body: { is_active: !u.is_active } })}>
                {u.is_active ? 'Deactivate' : 'Activate'}
              </Button>) },
          ]} />
      )}
      <Modal open={open} onClose={() => setOpen(false)} title="Add user"
        footer={<><Button variant="secondary" onClick={() => setOpen(false)}>Cancel</Button><Button type="submit" form="new-user" loading={create.isPending}>Create user</Button></>}>
        <form id="new-user" onSubmit={submit} className="grid gap-3">
          <Field label="Full name"><input className={inputClass} required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          <Field label="Email"><input className={inputClass} type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
          <Field label="Role"><Select value={form.role} onChange={(role) => setForm({ ...form, role })} options={ROLES.map((r) => ({ value: r, label: titleCase(r) }))} /></Field>
          <Field label="Temporary password" hint="At least 8 characters"><input className={inputClass} type="password" minLength={8} required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
          <ErrorBox error={create.error} />
        </form>
      </Modal>
    </Card>
  )
}

function Settings() {
  const qc = useQueryClient()
  const toast = useToast()
  const { orgs, orgId } = useAuth()
  const orgQ = useQuery({ queryKey: ['orgs'], queryFn: () => api<Org[]>('/orgs') })
  const org = (orgQ.data ?? orgs).find((o) => o.id === orgId)
  const [gate, setGate] = useState<Record<string, number>>({})
  const [sample, setSample] = useState(0.1)
  useEffect(() => {
    if (org) { setGate(org.settings.gate); setSample(org.settings.review_sample_rate) }
  }, [org])
  const save = useMutation({
    mutationFn: () => api('/org/settings', { method: 'PATCH', body: { gate, review_sample_rate: sample } }),
    onSuccess: () => { toast.success('Settings saved'); qc.invalidateQueries({ queryKey: ['orgs'] }) },
    onError: toast.error,
  })
  if (!org) return <Loading />
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Card title="Regression quality gate" subtitle="A model configuration can only be promoted when its latest regression run meets all of these">
        <div className="grid gap-3 sm:grid-cols-2">
          {Object.keys(GATE_LABELS).map((k) => (
            <Field key={k} label={GATE_LABELS[k]}>
              <input className={inputClass} type="number" step="0.01" value={gate[k] ?? ''} onChange={(e) => setGate({ ...gate, [k]: Number(e.target.value) })} />
            </Field>
          ))}
        </div>
      </Card>
      <Card title="Human review sampling" subtitle="Share of passing evaluations still sent to reviewers, to keep measuring AI accuracy">
        <Field label={`Sample rate: ${(sample * 100).toFixed(0)}%`}>
          <input type="range" min={0} max={0.5} step={0.01} value={sample} onChange={(e) => setSample(Number(e.target.value))} className="w-full accent-brand-600" />
        </Field>
        <p className="mt-3 text-xs text-slate-500">Failing evaluations, policy violations, injection attempts, validation issues and weak evidence always go to review regardless of this rate.</p>
        <div className="mt-6 flex justify-end"><Button onClick={() => save.mutate()} loading={save.isPending}>Save settings</Button></div>
      </Card>
      <ScheduleCard />
    </div>
  )
}

function ScheduleCard() {
  const { orgs, orgId } = useAuth()
  const toast = useToast()
  const qc = useQueryClient()
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: () => api<Dataset[]>('/datasets') })
  const current = orgs.find((o) => o.id === orgId)?.settings.regression_schedule
  const [ds, setDs] = useState(String(current?.dataset_id ?? ''))
  const [hours, setHours] = useState(current?.interval_hours ?? 24)
  const save = useMutation({
    mutationFn: () => api('/org/settings', { method: 'PATCH', body: { regression_schedule: ds ? { dataset_id: Number(ds), interval_hours: hours } : null } }),
    onSuccess: () => { toast.success('Schedule saved'); qc.invalidateQueries({ queryKey: ['orgs'] }) },
    onError: toast.error,
  })
  return (
    <Card title="Scheduled regression testing" subtitle="Re-test the production configuration on a fixed cadence and alert on failures">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Reference dataset">
          <Select value={ds} onChange={setDs} placeholder="Disabled" options={(datasets.data ?? []).map((d) => ({ value: d.id, label: d.name }))} />
        </Field>
        <Field label="Every (hours)"><input className={inputClass} type="number" min={1} value={hours} onChange={(e) => setHours(Number(e.target.value))} /></Field>
      </div>
      <div className="mt-4 flex justify-end"><Button variant="secondary" onClick={() => save.mutate()} loading={save.isPending}>Save schedule</Button></div>
    </Card>
  )
}

function Organizations() {
  const qc = useQueryClient()
  const toast = useToast()
  const orgs = useQuery({ queryKey: ['orgs'], queryFn: () => api<Org[]>('/orgs') })
  const [name, setName] = useState('')
  const [industry, setIndustry] = useState('')
  const create = useMutation({
    mutationFn: () => api('/orgs', { body: { name, industry: industry || null } }),
    onSuccess: () => { toast.success('Organization created'); setName(''); setIndustry(''); qc.invalidateQueries({ queryKey: ['orgs'] }) },
    onError: toast.error,
  })
  return (
    <Card title="Organizations" subtitle="Tenants on this platform. Data never crosses between them.">
      <form onSubmit={(e) => { e.preventDefault(); create.mutate() }} className="mb-4 grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
        <Field label="Name"><input className={inputClass} required minLength={2} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Industry"><input className={inputClass} value={industry} onChange={(e) => setIndustry(e.target.value)} /></Field>
        <Button type="submit" loading={create.isPending}><Plus className="size-4" />Create</Button>
      </form>
      <DataTable rows={orgs.data ?? []} rowKey={(o) => o.id}
        columns={[
          { key: 'n', header: 'Organization', cell: (o) => <span className="font-medium text-slate-900">{o.name}</span> },
          { key: 's', header: 'Slug', cell: (o) => <span className="font-mono text-xs">{o.slug}</span>, hideOnMobile: true },
          { key: 'i', header: 'Industry', cell: (o) => o.industry ?? '—' },
          { key: 'c', header: 'Created', cell: (o) => fmtDate(o.created_at, false), hideOnMobile: true },
        ]} />
    </Card>
  )
}

export default function Admin() {
  const { user } = useAuth()
  const [tab, setTab] = useState<'users' | 'settings' | 'orgs'>('users')
  const tabs = [{ value: 'users' as const, label: 'Users' }, { value: 'settings' as const, label: 'Quality settings' },
    ...(user?.role === 'super_admin' ? [{ value: 'orgs' as const, label: 'Organizations' }] : [])]
  return (
    <>
      <PageHeader title="Users & settings" subtitle="Manage access, quality gates and review sampling for this organization" />
      <Tabs tabs={tabs} value={tab} onChange={setTab} />
      {tab === 'users' && <Users />}
      {tab === 'settings' && <Settings />}
      {tab === 'orgs' && <Organizations />}
    </>
  )
}
