// Regression runs: score a candidate configuration and a baseline on a reference dataset,
// then apply the org's quality gate. Lists past runs and starts new ones.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Play, ShieldCheck, ShieldX, TestTube2 } from 'lucide-react'
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useToast } from '../components/toast'
import { Badge, Button, Card, DataTable, Empty, ErrorBox, Field, Loading, PageHeader, Select, StatusBadge } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtAgo, fmtMoney, fmtRatio } from '../lib/format'
import type { Dataset, EvalConfig, RegressionRun } from '../lib/types'

const isActive = (r: RegressionRun) => r.status === 'queued' || r.status === 'running'

function GateBadge({ run }: { run: RegressionRun }) {
  if (!run.gate) return <span className="text-xs text-slate-400">—</span>
  return run.gate.passed
    ? <Badge tone="green"><ShieldCheck className="size-3" /> Passed</Badge>
    : <Badge tone="red"><ShieldX className="size-3" /> Blocked</Badge>
}

// "candidate vs baseline" in one cell, e.g. "0% vs 100%"
function Versus({ a, b }: { a: string; b: string | null }) {
  return (
    <span className="whitespace-nowrap tabular-nums">
      <span className="font-medium text-slate-900">{a}</span>
      {b != null && <span className="text-slate-400"> vs {b}</span>}
    </span>
  )
}

export default function Regression() {
  const { can } = useAuth()
  const nav = useNavigate()
  const runs = useQuery({
    queryKey: ['regression-runs'],
    queryFn: () => api<RegressionRun[]>('/regression/runs'),
    refetchInterval: (query) => (query.state.data?.some(isActive) ? 3000 : false),
  })

  return (
    <>
      <PageHeader title="Regression testing"
        subtitle="Before a configuration reaches production it is scored on a labelled dataset next to the current production config. Missing violations blocks promotion." />
      <div className="space-y-6">
        {can('regression.run') && <NewRunForm />}
        <Card title="Runs" subtitle="Refreshes automatically while runs are in progress.">
          {runs.isLoading && <Loading />}
          <ErrorBox error={runs.error} />
          {runs.data && (
            <DataTable rows={runs.data} rowKey={(r) => r.id} onRowClick={(r) => nav(`/regression/${r.id}`)}
              empty={<Empty icon={<TestTube2 className="size-5" />} title="No regression runs yet" hint="Start one above, or from a configuration or dataset page." />}
              columns={[
                { key: 'id', header: 'Run', cell: (r) => <span className="font-medium text-slate-900">#{r.id}</span> },
                { key: 'dataset', header: 'Dataset', cell: (r) => r.dataset_name, hideOnMobile: true },
                { key: 'candidate', header: 'Candidate', className: 'min-w-[8rem]', cell: (r) => <span className="font-medium text-slate-800">{r.candidate_name}</span> },
                { key: 'baseline', header: 'Baseline', cell: (r) => r.baseline_name ?? <span className="text-slate-400">none</span>, hideOnMobile: true },
                { key: 'status', header: 'Status', cell: (r) => <StatusBadge status={r.status} />, hideOnMobile: true },
                { key: 'gate', header: 'Gate', cell: (r) => (isActive(r) ? <StatusBadge status={r.status} /> : <GateBadge run={r} />) },
                {
                  key: 'recall', header: 'Violation recall', hideOnMobile: true, cell: (r) => r.metrics
                    ? <Versus a={fmtRatio(r.metrics.candidate.violation_recall)} b={r.metrics.baseline ? fmtRatio(r.metrics.baseline.violation_recall) : null} />
                    : '—',
                },
                {
                  key: 'cost', header: 'Cost', hideOnMobile: true, cell: (r) => r.metrics
                    ? <Versus a={fmtMoney(r.metrics.candidate.total_cost_usd)} b={r.metrics.baseline ? fmtMoney(r.metrics.baseline.total_cost_usd) : null} />
                    : '—',
                },
                { key: 'created', header: 'Created', cell: (r) => <span className="text-xs text-slate-500">{fmtAgo(r.created_at)}</span>, hideOnMobile: true },
              ]} />
          )}
        </Card>
      </div>
    </>
  )
}

function NewRunForm() {
  const { can } = useAuth()
  const [params] = useSearchParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: () => api<Dataset[]>('/datasets') })
  const configs = useQuery({ queryKey: ['configs'], queryFn: () => api<EvalConfig[]>('/configs') })
  // preselect from ?candidate= (configs page) and ?dataset= (dataset page)
  const [form, setForm] = useState({
    dataset_id: params.get('dataset') ?? '', candidate_config_id: params.get('candidate') ?? '', baseline_config_id: '', auto_promote: false,
  })
  const set = (p: Partial<typeof form>) => setForm({ ...form, ...p })

  // the backend picks the current production config when no baseline is given
  const production = configs.data?.find((c) => c.status === 'production')
  const active = (configs.data ?? []).filter((c) => c.status !== 'retired')
  const defaultDataset = form.dataset_id || (datasets.data?.length === 1 ? String(datasets.data[0].id) : '')

  const start = useMutation({
    mutationFn: () => api<RegressionRun>('/regression/runs', {
      body: {
        dataset_id: Number(defaultDataset),
        candidate_config_id: Number(form.candidate_config_id),
        baseline_config_id: form.baseline_config_id ? Number(form.baseline_config_id) : null,
        auto_promote: form.auto_promote,
      },
    }),
    onSuccess: (run) => {
      qc.invalidateQueries({ queryKey: ['regression-runs'] })
      toast.success(`Regression run #${run.id} queued`)
      nav(`/regression/${run.id}`)
    },
    onError: (e) => toast.error(e),
  })

  return (
    <Card title="New regression run">
      <ErrorBox error={datasets.error ?? configs.error} />
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Dataset">
          <Select value={defaultDataset} onChange={(v) => set({ dataset_id: v })} placeholder="Choose a dataset…"
            options={(datasets.data ?? []).map((d) => ({ value: d.id, label: `${d.name} (${d.item_count} items)` }))} />
        </Field>
        <Field label="Candidate configuration">
          <Select value={form.candidate_config_id} onChange={(v) => set({ candidate_config_id: v })} placeholder="Choose a candidate…"
            options={active.map((c) => ({ value: c.id, label: `${c.name}${c.status === 'production' ? ' (production)' : ''}` }))} />
        </Field>
        <Field label="Baseline configuration">
          <Select value={form.baseline_config_id} onChange={(v) => set({ baseline_config_id: v })}
            placeholder={production ? `Current production (${production.name})` : 'None (no production config)'}
            options={active.filter((c) => String(c.id) !== form.candidate_config_id).map((c) => ({ value: c.id, label: c.name }))} />
        </Field>
      </div>
      <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        {can('configs.promote') ? (
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={form.auto_promote} onChange={(e) => set({ auto_promote: e.target.checked })}
              className="mt-0.5 size-4 rounded border-slate-300 text-brand-600" />
            <span>Promote automatically if the quality gate passes</span>
          </label>
        ) : <span />}
        <Button disabled={!defaultDataset || !form.candidate_config_id} loading={start.isPending} onClick={() => start.mutate()}>
          <Play className="size-4" /> Start run
        </Button>
      </div>
    </Card>
  )
}
