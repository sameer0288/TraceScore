// Versioned evaluation criteria: browse version families, edit drafts, publish / archive / fork.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Info, ListChecks, Plus, RotateCcw, Save, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { VersionActions, VersionList } from '../components/reliability/versions'
import { useToast } from '../components/toast'
import {
  Badge, Button, Card, DataTable, Empty, ErrorBox, Field, Loading, Modal, PageHeader, StatusBadge, cx, inputClass,
} from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import type { Criterion, CriteriaVersion } from '../lib/types'

const share = (weight: number, total: number) => (total > 0 ? (weight / total) * 100 : 0)

export default function Criteria() {
  const { can } = useAuth()
  const canWrite = can('criteria.write')
  const q = useQuery({ queryKey: ['criteria'], queryFn: () => api<CriteriaVersion[]>('/criteria') })
  const [selectedId, setSelectedId] = useState<number>()
  const [creating, setCreating] = useState(false)
  const selected = q.data?.find((v) => v.id === selectedId) ?? q.data?.[0]

  return (
    <>
      <PageHeader title="Evaluation criteria"
        subtitle="Versioned scoring rubrics. Drafts are editable; published versions are frozen so every evaluation is reproducible."
        actions={canWrite && <Button onClick={() => setCreating(true)}><Plus className="size-4" /> New criteria set</Button>} />
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />
      {q.data && !q.data.length && (
        <Card><Empty icon={<ListChecks className="size-5" />} title="No criteria sets yet" hint="Create a criteria set to define how conversations are scored." /></Card>
      )}
      {selected && (
        <div className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)]">
          <Card title="Versions" bodyClass="p-3 sm:p-3">
            <VersionList versions={q.data ?? []} selectedId={selected.id} onSelect={setSelectedId} />
          </Card>
          <div className="min-w-0 space-y-6">
            <Card title={`${selected.name} · v${selected.version}`} subtitle={selected.description ?? undefined} actions={<StatusBadge status={selected.status} />}>
              {canWrite && (
                <div className="mb-4 flex flex-wrap gap-2">
                  <VersionActions resource="criteria" version={selected} onSelect={setSelectedId} />
                </div>
              )}
              {selected.status === 'draft' && canWrite
                ? <CriteriaEditor key={selected.id} version={selected} />
                : <CriteriaView version={selected} />}
            </Card>
            <ScoringNote />
          </div>
        </div>
      )}
      <CreateCriteriaModal open={creating} onClose={() => setCreating(false)} onCreated={setSelectedId} />
    </>
  )
}

function CriteriaView({ version }: { version: CriteriaVersion }) {
  const total = version.criteria.reduce((s, c) => s + c.weight, 0)
  return (
    <>
      <div className="mb-4 flex flex-wrap gap-x-6 gap-y-1 text-sm text-slate-600">
        <span>Overall pass threshold: <b className="text-slate-900">{version.overall_pass_threshold}</b></span>
        <span>{version.criteria.length} criteria · weights total <b className="text-slate-900">{total}</b></span>
      </div>
      <DataTable rows={version.criteria} rowKey={(c) => c.key}
        columns={[
          { key: 'key', header: 'Key', cell: (c) => <code className="text-xs text-slate-600">{c.key}</code>, hideOnMobile: true },
          {
            key: 'name', header: 'Criterion', className: 'min-w-[14rem]', cell: (c) => (
              <div>
                <p className="font-medium text-slate-900">{c.name}</p>
                <p className="mt-0.5 whitespace-normal text-xs text-slate-500">{c.description}</p>
              </div>
            ),
          },
          {
            key: 'weight', header: 'Weight', cell: (c) => (
              <span className="whitespace-nowrap tabular-nums">{c.weight} <span className="text-xs text-slate-400">({share(c.weight, total).toFixed(0)}%)</span></span>
            ),
          },
          { key: 'threshold', header: 'Pass at', cell: (c) => <span className="tabular-nums">{c.pass_threshold}</span>, hideOnMobile: true },
          { key: 'mandatory', header: 'Mandatory', cell: (c) => (c.mandatory ? <Badge tone="red">Mandatory</Badge> : <span className="text-xs text-slate-400">—</span>) },
        ]} />
    </>
  )
}

const blankCriterion = (): Criterion => ({ key: '', name: '', description: '', weight: 10, pass_threshold: 50, mandatory: false })

function CriteriaEditor({ version }: { version: CriteriaVersion }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [rows, setRows] = useState<Criterion[]>(version.criteria)
  const [threshold, setThreshold] = useState(version.overall_pass_threshold)
  const [description, setDescription] = useState(version.description ?? '')

  const total = rows.reduce((s, c) => s + (c.weight || 0), 0)
  const dirty = JSON.stringify(rows) !== JSON.stringify(version.criteria) || threshold !== version.overall_pass_threshold
    || description !== (version.description ?? '')
  const patch = (i: number, p: Partial<Criterion>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...p } : r)))

  const save = useMutation({
    mutationFn: () => api<CriteriaVersion>(`/criteria/${version.id}`, {
      method: 'PUT',
      body: { name: version.name, description: description || null, criteria: rows, overall_pass_threshold: threshold },
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['criteria'] })
      toast.success(`Saved ${version.name} v${version.version}`)
    },
    onError: (e) => toast.error(e),
  })

  const reset = () => {
    setRows(version.criteria)
    setThreshold(version.overall_pass_threshold)
    setDescription(version.description ?? '')
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-[1fr_12rem]">
        <Field label="Description"><input className={inputClass} value={description} onChange={(e) => setDescription(e.target.value)} /></Field>
        <Field label="Overall pass threshold (0–100)">
          <input type="number" min={0} max={100} className={inputClass} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} />
        </Field>
      </div>

      {/* live weights indicator: weights are normalized, so the total does not have to be 100 */}
      <div className="rounded-lg bg-slate-50 p-3">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="font-medium text-slate-700">Weights total: <span className="tabular-nums">{total}</span></span>
          <span className="text-slate-500">Each weight counts as its share of the total.</span>
        </div>
        <div className="flex h-2 overflow-hidden rounded-full bg-slate-200" aria-hidden>
          {rows.map((r, i) => (
            <div key={i} style={{ width: `${share(r.weight || 0, total)}%` }}
              className={cx('h-full border-r border-white last:border-0', i % 2 ? 'bg-brand-400' : 'bg-brand-600')} />
          ))}
        </div>
      </div>

      <ul className="space-y-3">
        {rows.map((c, i) => (
          <li key={i} className="rounded-lg border border-slate-200 p-3">
            <div className="grid gap-3 sm:grid-cols-6">
              <Field label="Key" className="sm:col-span-2" hint="lowercase, e.g. empathy">
                <input className={cx(inputClass, 'font-mono')} value={c.key} onChange={(e) => patch(i, { key: e.target.value })} />
              </Field>
              <Field label="Name" className="sm:col-span-4">
                <input className={inputClass} value={c.name} onChange={(e) => patch(i, { name: e.target.value })} />
              </Field>
              <Field label="Description (what the model checks)" className="sm:col-span-6">
                <textarea rows={2} className={inputClass} value={c.description} onChange={(e) => patch(i, { description: e.target.value })} />
              </Field>
              <Field label="Weight" className="sm:col-span-2" hint={`${share(c.weight || 0, total).toFixed(0)}% of total`}>
                <input type="number" min={0} max={100} step="any" className={inputClass} value={c.weight} onChange={(e) => patch(i, { weight: Number(e.target.value) })} />
              </Field>
              <Field label="Pass threshold (0–100)" className="sm:col-span-2">
                <input type="number" min={0} max={100} className={inputClass} value={c.pass_threshold} onChange={(e) => patch(i, { pass_threshold: Number(e.target.value) })} />
              </Field>
              <div className="flex items-end justify-between gap-2 sm:col-span-2">
                <label className="flex items-center gap-2 pb-2 text-sm text-slate-700">
                  <input type="checkbox" checked={c.mandatory} onChange={(e) => patch(i, { mandatory: e.target.checked })}
                    className="size-4 rounded border-slate-300 text-brand-600" />
                  Mandatory
                </label>
                <Button size="sm" variant="ghost" disabled={rows.length === 1} onClick={() => setRows(rows.filter((_, j) => j !== i))} aria-label={`Remove criterion ${c.name || i + 1}`}>
                  <Trash2 className="size-4 text-rose-600" />
                </Button>
              </div>
            </div>
          </li>
        ))}
      </ul>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button variant="secondary" size="sm" disabled={rows.length >= 15} onClick={() => setRows([...rows, blankCriterion()])}>
          <Plus className="size-3.5" /> Add criterion
        </Button>
        <div className="flex gap-2">
          {dirty && <span className="self-center text-xs text-amber-700">Unsaved changes</span>}
          <Button variant="ghost" size="sm" disabled={!dirty} onClick={reset}><RotateCcw className="size-3.5" /> Reset</Button>
          <Button size="sm" disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()}><Save className="size-3.5" /> Save draft</Button>
        </div>
      </div>

    </div>
  )
}

function CreateCriteriaModal({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (id: number) => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const create = useMutation({
    // the API needs at least one criterion; the user edits the starter row in the draft editor
    mutationFn: () => api<CriteriaVersion>('/criteria', {
      body: {
        name, description: description || null, overall_pass_threshold: 70,
        criteria: [{ key: 'greeting', name: 'Greeting', description: 'Agent greets the customer and introduces themselves.', weight: 10, pass_threshold: 50, mandatory: false }],
      },
    }),
    onSuccess: (cv) => {
      qc.invalidateQueries({ queryKey: ['criteria'] })
      toast.success(`Created ${cv.name} v${cv.version} as a draft`)
      onCreated(cv.id)
      setName('')
      setDescription('')
      onClose()
    },
    onError: (e) => toast.error(e),
  })
  return (
    <Modal open={open} onClose={onClose} title="New criteria set"
      footer={<>
        <Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button loading={create.isPending} disabled={name.trim().length < 2} onClick={() => create.mutate()}>Create draft</Button>
      </>}>
      <div className="space-y-3">
        <Field label="Name" hint="Versions of the same name form one family (v1, v2, …).">
          <input className={inputClass} value={name} onChange={(e) => setName(e.target.value)} autoFocus />
        </Field>
        <Field label="Description (optional)">
          <input className={inputClass} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
      </div>
    </Modal>
  )
}

function ScoringNote() {
  return (
    <div className="flex gap-3 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs leading-relaxed text-slate-600">
      <Info className="mt-0.5 size-4 shrink-0 text-slate-400" />
      <p>
        <b className="text-slate-700">How the score is computed.</b> The model gives each criterion a 1–5 score, converted to
        a percent as <code className="rounded bg-white px-1">(score − 1) × 25</code> (1 → 0, 3 → 50, 5 → 100). The overall score is the
        weighted average of those percents. A conversation passes only if the overall score meets the overall threshold, every
        mandatory criterion meets its own threshold, and no policy violation was found; a violation forces a fail whatever the score.
        This is plain code, identical for every model.
      </p>
    </div>
  )
}
