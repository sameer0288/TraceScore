import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Play, Search, Upload } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useToast } from '../components/toast'
import {
  Button, Card, ChannelBadge, DataTable, Empty, ErrorBox, Field, Loading, Modal, PageHeader, Pagination, Select, inputClass,
} from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, fmtNum } from '../lib/format'
import type { Conversation, Page, User } from '../lib/types'

const LIMIT = 25
const CHANNELS = [{ value: 'chat', label: 'Chat' }, { value: 'email', label: 'Email' }, { value: 'phone', label: 'Phone' }]

interface Filters { q: string; channel: string; agent_id: string; date_from: string; date_to: string }
const NO_FILTERS: Filters = { q: '', channel: '', agent_id: '', date_from: '', date_to: '' }

export default function Conversations() {
  const { can, user } = useAuth()
  const nav = useNavigate()
  const [filters, setFilters] = useState<Filters>(NO_FILTERS)
  const [search, setSearch] = useState('') // raw input; copied into filters.q after a short pause
  const [offset, setOffset] = useState(0)
  const [modal, setModal] = useState<'upload' | 'batch' | null>(null)

  const setFilter = (k: keyof Filters, v: string) => {
    setFilters((f) => ({ ...f, [k]: v }))
    setOffset(0)
  }

  useEffect(() => {
    const t = setTimeout(() => {
      setFilters((f) => (f.q === search ? f : { ...f, q: search }))
      setOffset(0)
    }, 300)
    return () => clearTimeout(t)
  }, [search])

  const list = useQuery({
    queryKey: ['conversations', filters, offset],
    queryFn: () => api<Page<Conversation>>('/conversations', {
      query: {
        ...filters, limit: LIMIT, offset,
        date_from: filters.date_from && `${filters.date_from}T00:00:00`,
        date_to: filters.date_to && `${filters.date_to}T23:59:59`,
      },
    }),
    placeholderData: keepPreviousData,
  })
  // agents can only see their own conversations, so the agent filter is pointless for them
  const showAgentFilter = user?.role !== 'support_agent'
  const agents = useQuery({
    queryKey: ['users', 'support_agent'],
    queryFn: () => api<User[]>('/users', { query: { role: 'support_agent' } }),
    enabled: showAgentFilter && can('users.read'),
  })

  return (
    <>
      <PageHeader title="Conversations" subtitle="Imported support transcripts from chat, email and phone"
        actions={<>
          {can('conversations.write') && <Button variant="secondary" onClick={() => setModal('upload')}><Upload className="size-4" /> Upload</Button>}
          {can('evaluations.run') && <Button onClick={() => setModal('batch')}><Play className="size-4" /> Evaluate batch</Button>}
        </>} />

      <Card>
        <div className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <Field label="Search" className="sm:col-span-2 lg:col-span-1">
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-slate-400" />
              <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Subject, customer, ID…" className={`${inputClass} pl-9`} />
            </div>
          </Field>
          <Field label="Channel">
            <Select value={filters.channel} onChange={(v) => setFilter('channel', v)} options={CHANNELS} placeholder="All channels" />
          </Field>
          {showAgentFilter && (
            <Field label="Agent">
              <Select value={filters.agent_id} onChange={(v) => setFilter('agent_id', v)} placeholder="All agents"
                options={(agents.data ?? []).map((a) => ({ value: a.id, label: a.name }))} />
            </Field>
          )}
          <Field label="From">
            <input type="date" value={filters.date_from} onChange={(e) => setFilter('date_from', e.target.value)} className={inputClass} />
          </Field>
          <Field label="To">
            <input type="date" value={filters.date_to} onChange={(e) => setFilter('date_to', e.target.value)} className={inputClass} />
          </Field>
        </div>

        <ErrorBox error={list.error} />
        {list.isLoading ? <Loading /> : list.data && (
          <>
            <DataTable rows={list.data.items} rowKey={(r) => r.id} onRowClick={(r) => nav(`/conversations/${r.id}`)}
              empty={<Empty title="No conversations found" hint={can('conversations.write') ? 'Upload a JSON, CSV or TXT file to get started.' : 'Try clearing the filters.'} />}
              columns={[
                { key: 'subject', header: 'Subject', cell: (r) => (
                  <div className="min-w-0 max-w-xs">
                    <p className="truncate font-medium text-slate-900">{r.subject ?? 'Untitled conversation'}</p>
                    <p className="truncate text-xs text-slate-500">{r.external_id ?? `#${r.id}`}</p>
                  </div>
                ) },
                { key: 'customer', header: 'Customer', cell: (r) => r.customer_name ?? '—', hideOnMobile: true },
                { key: 'agent', header: 'Agent', cell: (r) => r.agent_name ?? '—', hideOnMobile: true },
                { key: 'channel', header: 'Channel', cell: (r) => <ChannelBadge channel={r.channel} /> },
                { key: 'messages', header: 'Messages', cell: (r) => <span className="tabular-nums">{fmtNum(r.message_count)}</span>, hideOnMobile: true },
                { key: 'started', header: 'Started', cell: (r) => <span className="whitespace-nowrap text-xs text-slate-500">{fmtDate(r.started_at)}</span>, hideOnMobile: true },
              ]} />
            <Pagination total={list.data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
          </>
        )}
      </Card>

      {modal === 'upload' && <UploadModal onClose={() => setModal(null)} />}
      {modal === 'batch' && <BatchModal onClose={() => setModal(null)} />}
    </>
  )
}

// ---------- upload ----------
interface UploadResult { imported: number; conversation_ids: number[]; skipped_duplicates: number; errors: { item: string; error: string }[] }

function UploadModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [file, setFile] = useState<File | null>(null)
  const upload = useMutation({
    mutationFn: (f: File) => {
      const form = new FormData()
      form.append('file', f)
      return api<UploadResult>('/conversations/upload', { method: 'POST', form })
    },
    onSuccess: (r) => {
      toast.success(`Imported ${r.imported} conversation${r.imported === 1 ? '' : 's'}`)
      qc.invalidateQueries({ queryKey: ['conversations'] })
      qc.invalidateQueries({ queryKey: ['dashboard'] })
    },
    onError: toast.error,
  })
  const r = upload.data

  return (
    <Modal open onClose={onClose} title="Upload conversations"
      footer={<>
        <Button variant="secondary" onClick={onClose}>{r ? 'Close' : 'Cancel'}</Button>
        <Button disabled={!file} loading={upload.isPending} onClick={() => file && upload.mutate(file)}><Upload className="size-4" /> Upload</Button>
      </>}>
      <div className="space-y-4">
        <Field label="Transcript file" hint="Max 5 MB. Duplicate transcripts are skipped automatically.">
          <input type="file" accept=".json,.csv,.txt" onChange={(e) => { setFile(e.target.files?.[0] ?? null); upload.reset() }}
            className="block w-full text-sm text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-brand-50 file:px-3 file:py-2 file:text-sm file:font-medium file:text-brand-700 hover:file:bg-brand-100" />
        </Field>
        <div className="rounded-lg bg-slate-50 px-3 py-2.5 text-xs text-slate-600">
          <p className="mb-1 font-medium text-slate-700">Supported formats</p>
          <ul className="list-inside list-disc space-y-0.5">
            <li><b>JSON</b>: <code>{'{ conversations: [{ channel, agent, messages: [...] }] }'}</code></li>
            <li><b>CSV</b>: one row per message (<code>conversation_id, channel, speaker_role, text</code>)</li>
            <li><b>TXT</b>: <code># header</code> lines, then <code>Agent: …</code> / <code>Customer: …</code>, conversations split by <code>===</code></li>
          </ul>
          <p className="mt-1.5">Full examples in <code>docs/conversation-formats.md</code>.</p>
        </div>
        {r && (
          <div className="space-y-2 text-sm">
            <div className="grid grid-cols-3 gap-2 text-center">
              <ResultTile label="Imported" value={r.imported} tone="text-emerald-700" />
              <ResultTile label="Duplicates skipped" value={r.skipped_duplicates} tone="text-slate-700" />
              <ResultTile label="Errors" value={r.errors.length} tone={r.errors.length ? 'text-rose-700' : 'text-slate-700'} />
            </div>
            {r.errors.length > 0 && (
              <ul className="max-h-40 space-y-1 overflow-y-auto rounded-lg border border-rose-200 bg-rose-50 p-2 text-xs text-rose-700">
                {r.errors.map((e, i) => <li key={i} className="break-words"><b>{e.item}</b>: {e.error}</li>)}
              </ul>
            )}
          </div>
        )}
      </div>
    </Modal>
  )
}

function ResultTile({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <div className="rounded-lg border border-slate-200 p-2">
      <p className={`text-lg font-semibold tabular-nums ${tone}`}>{value}</p>
      <p className="text-[11px] text-slate-500">{label}</p>
    </div>
  )
}

// ---------- batch evaluation ----------
interface BatchResult { batch_id: string; matched: number; queued: number; already_queued: number; already_evaluated: number }
interface BatchProgress { batch_id: string; total: number; finished: number; done: boolean; counts: Record<string, number> }

function BatchModal({ onClose }: { onClose: () => void }) {
  const toast = useToast()
  const [limit, setLimit] = useState(50)
  const [channel, setChannel] = useState('')
  const [onlyNew, setOnlyNew] = useState(true)
  const start = useMutation({
    mutationFn: () => api<BatchResult>('/evaluations/batch', { method: 'POST', body: { limit, channel: channel || null, only_unevaluated: onlyNew } }),
    onSuccess: (r) => toast.success(`Queued ${r.queued} evaluation${r.queued === 1 ? '' : 's'}`),
    onError: toast.error,
  })
  const r = start.data

  return (
    <Modal open onClose={onClose} title="Evaluate a batch"
      footer={r ? <Button variant="secondary" onClick={onClose}>Close</Button> : <>
        <Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button loading={start.isPending} disabled={limit < 1} onClick={() => start.mutate()}><Play className="size-4" /> Start</Button>
      </>}>
      {!r ? (
        <div className="space-y-4">
          <p className="text-sm text-slate-600">Queues evaluations with the current production model configuration. A background worker processes them.</p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Max conversations">
              <input type="number" min={1} max={1000} value={limit} onChange={(e) => setLimit(Number(e.target.value))} className={inputClass} />
            </Field>
            <Field label="Channel">
              <Select value={channel} onChange={setChannel} options={CHANNELS} placeholder="All channels" />
            </Field>
          </div>
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={onlyNew} onChange={(e) => setOnlyNew(e.target.checked)} className="size-4 rounded border-slate-300 text-brand-600" />
            Only conversations not yet evaluated
          </label>
        </div>
      ) : (
        <div className="space-y-4 text-sm">
          <p className="text-slate-600">
            Matched <b>{r.matched}</b> conversations: <b>{r.queued}</b> queued, {r.already_queued} already in the queue, {r.already_evaluated} already evaluated.
          </p>
          {r.queued > 0 ? <BatchProgressBar batchId={r.batch_id} /> : <Empty title="Nothing new to evaluate" hint="Untick “only not yet evaluated” to re-run conversations." />}
        </div>
      )}
    </Modal>
  )
}

function BatchProgressBar({ batchId }: { batchId: string }) {
  const qc = useQueryClient()
  const progress = useQuery({
    queryKey: ['batch', batchId],
    queryFn: () => api<BatchProgress>(`/jobs/batches/${batchId}`),
    refetchInterval: (q) => (q.state.data?.done ? false : 2000),
  })
  const done = progress.data?.done
  useEffect(() => {
    if (!done) return
    qc.invalidateQueries({ queryKey: ['evaluations'] })
    qc.invalidateQueries({ queryKey: ['dashboard'] })
  }, [done, qc])

  if (progress.error) return <ErrorBox error={progress.error} />
  const p = progress.data
  if (!p) return <Loading label="Waiting for the worker…" />
  const pct = p.total ? Math.round((p.finished / p.total) * 100) : 0
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-slate-600">
        <span>{p.done ? 'Batch finished' : 'Evaluating…'}</span>
        <span className="tabular-nums">{p.finished} / {p.total} ({pct}%)</span>
      </div>
      <div className="h-2.5 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div className={`h-full rounded-full transition-all ${p.done ? 'bg-emerald-500' : 'bg-brand-500'}`} style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-2 text-xs text-slate-500">
        {Object.entries(p.counts).map(([s, n]) => `${n} ${s}`).join(' · ')}
      </p>
    </div>
  )
}
