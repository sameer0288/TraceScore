// Model configurations = model + published prompt version + published criteria version.
// Promotion to production is guarded by the regression quality gate (server-side, 409 when blocked).
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Cpu, Plus, Rocket, ShieldAlert, Star, TestTube2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ConfirmModal } from '../components/reliability/versions'
import { useToast } from '../components/toast'
import {
  Badge, Button, Card, DataTable, Empty, ErrorBox, Field, Loading, Modal, PageHeader, Select, StatusBadge, inputClass,
} from '../components/ui'
import { ApiError, api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, titleCase } from '../lib/format'
import type { CriteriaVersion, EvalConfig, ModelInfo, PromptVersion } from '../lib/types'

// shape of the 409 body from POST /configs/{id}/promote
interface GateBlock { message: string; failures: string[]; regression_run_id?: number }

const price = (n: number) => `$${n.toFixed(2)}`

export default function Configs() {
  const { can } = useAuth()
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const configs = useQuery({ queryKey: ['configs'], queryFn: () => api<EvalConfig[]>('/configs') })
  const models = useQuery({ queryKey: ['models'], queryFn: () => api<ModelInfo[]>('/models'), staleTime: Infinity })
  const [creating, setCreating] = useState(false)
  const [pending, setPending] = useState<{ kind: 'promote' | 'retire'; config: EvalConfig } | null>(null)
  const [blocked, setBlocked] = useState<GateBlock | null>(null)

  const modelById = new Map((models.data ?? []).map((m) => [m.id, m]))
  const production = configs.data?.find((c) => c.status === 'production')

  const action = useMutation({
    mutationFn: ({ kind, config }: { kind: 'promote' | 'retire'; config: EvalConfig }) =>
      api(`/configs/${config.id}/${kind}`, { method: 'POST' }),
    onSuccess: (_, { kind, config }) => {
      qc.invalidateQueries({ queryKey: ['configs'] })
      toast.success(kind === 'promote' ? `${config.name} is now in production` : `${config.name} retired`)
      setPending(null)
    },
    onError: (e) => {
      setPending(null)
      // a gate block comes back as 409 with {message, failures, regression_run_id}
      if (e instanceof ApiError && e.status === 409 && e.detail && typeof e.detail === 'object' && 'failures' in e.detail) {
        setBlocked(e.detail as GateBlock)
      } else toast.error(e)
    },
  })

  const modelCell = (id: string | null) => {
    if (!id) return <span className="text-slate-400">—</span>
    const m = modelById.get(id)
    return (
      <span className="inline-flex flex-wrap items-center gap-1.5">
        <span className="text-slate-800">{m?.label ?? id}</span>
        {m?.simulated && <Badge tone="purple">Simulated</Badge>}
      </span>
    )
  }

  return (
    <>
      <PageHeader title="Model configurations"
        subtitle="Which model, prompt version and criteria version score production conversations."
        actions={can('configs.write') && <Button onClick={() => setCreating(true)}><Plus className="size-4" /> New configuration</Button>} />
      {(configs.isLoading || models.isLoading) && <Loading />}
      <ErrorBox error={configs.error ?? models.error} />

      {configs.data && (
        <div className="space-y-6">
          {production && (
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-brand-200 bg-brand-50/70 px-4 py-3 text-sm">
              <Star className="size-4 shrink-0 fill-brand-500 text-brand-500" />
              <span className="min-w-0 flex-1 text-slate-700">
                <b className="text-slate-900">{production.name}</b> is in production · {modelById.get(production.model)?.label ?? production.model}
                {' · '}{production.prompt_label} · {production.criteria_label}
              </span>
              <span className="text-xs text-slate-500">since {fmtDate(production.promoted_at)}</span>
            </div>
          )}

          <Card title="Configurations" subtitle="Candidates must pass a regression run against the reference dataset before promotion.">
            <DataTable rows={configs.data} rowKey={(c) => c.id}
              empty={<Empty icon={<Cpu className="size-5" />} title="No configurations yet" hint="Create one from a published prompt and criteria version." />}
              columns={[
                {
                  key: 'name', header: 'Name', className: 'min-w-[10rem]', cell: (c) => (
                    <span className="inline-flex items-center gap-1.5 font-medium text-slate-900">
                      {c.status === 'production' && <Star className="size-3.5 shrink-0 fill-brand-500 text-brand-500" aria-label="Production" />}
                      {c.name}
                    </span>
                  ),
                },
                { key: 'model', header: 'Model', cell: (c) => modelCell(c.model) },
                { key: 'provider', header: 'Provider', cell: (c) => titleCase(c.provider), hideOnMobile: true },
                { key: 'prompt', header: 'Prompt', cell: (c) => c.prompt_label, hideOnMobile: true },
                { key: 'criteria', header: 'Criteria', cell: (c) => c.criteria_label, hideOnMobile: true },
                { key: 'fallback', header: 'Fallback', cell: (c) => modelCell(c.fallback_model), hideOnMobile: true },
                { key: 'effort', header: 'Effort', cell: (c) => (c.effort ? titleCase(c.effort) : <span className="text-slate-400">—</span>), hideOnMobile: true },
                { key: 'status', header: 'Status', cell: (c) => <StatusBadge status={c.status} /> },
                {
                  key: 'actions', header: <span className="sr-only">Actions</span>, cell: (c) => (
                    <div className="flex flex-wrap justify-end gap-1.5">
                      {can('regression.run') && c.status !== 'retired' && (
                        <Button size="sm" variant="secondary" onClick={() => nav(`/regression?candidate=${c.id}`)}>
                          <TestTube2 className="size-3.5" /> Run regression
                        </Button>
                      )}
                      {can('configs.promote') && c.status !== 'production' && (
                        <Button size="sm" onClick={() => setPending({ kind: 'promote', config: c })}><Rocket className="size-3.5" /> Promote</Button>
                      )}
                      {can('configs.write') && c.status === 'candidate' && (
                        <Button size="sm" variant="ghost" onClick={() => setPending({ kind: 'retire', config: c })}>Retire</Button>
                      )}
                    </div>
                  ),
                },
              ]} />
          </Card>

          {models.data && (
            <Card title="Model pricing" subtitle="USD per 1M tokens, used for cost estimates. Simulated models run offline and mirror real prices.">
              <DataTable rows={models.data} rowKey={(m) => m.id}
                columns={[
                  { key: 'label', header: 'Model', cell: (m) => modelCell(m.id) },
                  { key: 'provider', header: 'Provider', cell: (m) => titleCase(m.provider), hideOnMobile: true },
                  { key: 'in', header: 'Input', cell: (m) => <span className="tabular-nums">{price(m.input_per_m)}</span> },
                  { key: 'out', header: 'Output', cell: (m) => <span className="tabular-nums">{price(m.output_per_m)}</span> },
                ]} />
            </Card>
          )}
        </div>
      )}

      <ConfirmModal open={pending?.kind === 'promote'} title={`Promote ${pending?.config.name ?? ''}?`} confirmLabel="Promote to production"
        loading={action.isPending} onClose={() => setPending(null)} onConfirm={() => pending && action.mutate(pending)}>
        New production evaluations will use this configuration. The current production configuration becomes a candidate,
        so you can roll back. The server only allows this if the latest regression run for this configuration passed the quality gate.
      </ConfirmModal>
      <ConfirmModal open={pending?.kind === 'retire'} title={`Retire ${pending?.config.name ?? ''}?`} confirmLabel="Retire" danger
        loading={action.isPending} onClose={() => setPending(null)} onConfirm={() => pending && action.mutate(pending)}>
        Retired configurations stay attached to their past evaluations but are hidden from new regression runs.
      </ConfirmModal>

      <Modal open={blocked != null} onClose={() => setBlocked(null)} title="Promotion blocked by quality gate"
        footer={<>
          {blocked?.regression_run_id && (
            <Link to={`/regression/${blocked.regression_run_id}`} className="inline-flex items-center rounded-lg px-3.5 py-2 text-sm font-medium text-brand-700 hover:bg-brand-50">
              View regression run #{blocked.regression_run_id}
            </Link>
          )}
          <Button variant="secondary" onClick={() => setBlocked(null)}>Close</Button>
        </>}>
        <div className="flex gap-3">
          <ShieldAlert className="mt-0.5 size-5 shrink-0 text-rose-600" />
          <div className="min-w-0 text-sm">
            <p className="font-medium text-slate-900">{blocked?.message}</p>
            {blocked && blocked.failures.length > 0 && (
              <ul className="mt-2 space-y-1">
                {blocked.failures.map((f) => (
                  <li key={f} className="break-words rounded-md bg-rose-50 px-2.5 py-1.5 font-mono text-xs text-rose-700">{f}</li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </Modal>

      {creating && <CreateConfigModal models={models.data ?? []} onClose={() => setCreating(false)} />}
    </>
  )
}

function CreateConfigModal({ models, onClose }: { models: ModelInfo[]; onClose: () => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const prompts = useQuery({ queryKey: ['prompts'], queryFn: () => api<PromptVersion[]>('/prompts') })
  const criteria = useQuery({ queryKey: ['criteria'], queryFn: () => api<CriteriaVersion[]>('/criteria') })
  const [form, setForm] = useState({ name: '', model: '', fallback_model: '', effort: '', prompt_version_id: '', criteria_version_id: '' })
  const set = (p: Partial<typeof form>) => setForm({ ...form, ...p })

  const provider = models.find((m) => m.id === form.model)?.provider
  const fallbackOptions = models.filter((m) => m.provider === provider && m.id !== form.model)
  const ready = form.name.trim().length >= 2 && form.model && form.prompt_version_id && form.criteria_version_id

  const create = useMutation({
    mutationFn: () => api<EvalConfig>('/configs', {
      body: {
        name: form.name, model: form.model, fallback_model: form.fallback_model || null, effort: form.effort || null,
        prompt_version_id: Number(form.prompt_version_id), criteria_version_id: Number(form.criteria_version_id),
      },
    }),
    onSuccess: (c) => {
      qc.invalidateQueries({ queryKey: ['configs'] })
      toast.success(`Created ${c.name} as a candidate. Run a regression before promoting it.`)
      onClose()
    },
    onError: (e) => toast.error(e),
  })

  return (
    <Modal open onClose={onClose} title="New model configuration"
      footer={<>
        <Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button disabled={!ready} loading={create.isPending} onClick={() => create.mutate()}>Create</Button>
      </>}>
      <div className="space-y-3">
        <ErrorBox error={prompts.error ?? criteria.error} />
        <Field label="Name"><input className={inputClass} value={form.name} onChange={(e) => set({ name: e.target.value })} autoFocus /></Field>
        <Field label="Model">
          {/* changing the model clears the fallback, which must be from the same provider */}
          <Select value={form.model} onChange={(v) => set({ model: v, fallback_model: '' })} placeholder="Choose a model…"
            options={models.map((m) => ({ value: m.id, label: `${m.label}${m.simulated ? ' (simulated)' : ''}` }))} />
        </Field>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Fallback model (optional)" hint="Used if the main model fails. Same provider only.">
            <Select value={form.fallback_model} onChange={(v) => set({ fallback_model: v })} placeholder="None"
              options={fallbackOptions.map((m) => ({ value: m.id, label: m.label }))} />
          </Field>
          <Field label="Effort (optional)">
            <Select value={form.effort} onChange={(v) => set({ effort: v })} placeholder="Model default"
              options={['low', 'medium', 'high'].map((e) => ({ value: e, label: titleCase(e) }))} />
          </Field>
        </div>
        <Field label="Prompt version" hint="Only published versions can be used in a configuration.">
          <Select value={form.prompt_version_id} onChange={(v) => set({ prompt_version_id: v })} placeholder="Choose a prompt…"
            options={(prompts.data ?? []).filter((p) => p.status === 'published').map((p) => ({ value: p.id, label: `${p.name} v${p.version}` }))} />
        </Field>
        <Field label="Criteria version">
          <Select value={form.criteria_version_id} onChange={(v) => set({ criteria_version_id: v })} placeholder="Choose criteria…"
            options={(criteria.data ?? []).filter((c) => c.status === 'published').map((c) => ({ value: c.id, label: `${c.name} v${c.version}` }))} />
        </Field>
      </div>
    </Modal>
  )
}
