// One reference dataset: its labelled items, add/remove items, start a regression run on it.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Check, Plus, TestTube2, Trash2, X } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ConversationPicker } from '../components/reliability/ConversationPicker'
import { ReferenceNote } from '../components/reliability/ReferenceNote'
import { ConfirmModal } from '../components/reliability/versions'
import { useToast } from '../components/toast'
import {
  Badge, Button, Card, ChannelBadge, DataTable, Empty, ErrorBox, Field, Loading, Modal, PageHeader, Tabs, cx, inputClass,
} from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtScore, titleCase } from '../lib/format'
import type { Dataset, DatasetItem } from '../lib/types'

interface DatasetWithItems extends Dataset { items: DatasetItem[] }

// suggestions only; labels are free text (max 40 chars)
const LABELS = ['accurate', 'incorrect_information', 'policy_violation', 'missing_evidence', 'prompt_injection', 'communication', 'scoring_consistency']

export default function DatasetDetail() {
  const { id } = useParams()
  const { can } = useAuth()
  const nav = useNavigate()
  const qc = useQueryClient()
  const toast = useToast()
  const q = useQuery({ queryKey: ['datasets', id], queryFn: () => api<DatasetWithItems>(`/datasets/${id}`) })
  const [adding, setAdding] = useState(false)
  const [removing, setRemoving] = useState<DatasetItem | null>(null)
  const canWrite = can('datasets.write')

  const remove = useMutation({
    mutationFn: (item: DatasetItem) => api(`/datasets/${id}/items/${item.id}`, { method: 'DELETE' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['datasets'] })
      toast.success('Item removed from the dataset')
      setRemoving(null)
    },
    onError: (e) => toast.error(e),
  })

  const d = q.data
  return (
    <>
      <Link to="/datasets" className="mb-3 inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-700">
        <ArrowLeft className="size-3.5" /> All datasets
      </Link>
      <PageHeader title={d?.name ?? 'Dataset'} subtitle={d?.description}
        actions={d && <>
          {can('regression.run') && (
            <Button variant="secondary" disabled={!d.items.length} onClick={() => nav(`/regression?dataset=${d.id}`)}>
              <TestTube2 className="size-4" /> Run regression on this dataset
            </Button>
          )}
          {canWrite && <Button onClick={() => setAdding(true)}><Plus className="size-4" /> Add item</Button>}
        </>} />
      <ReferenceNote />
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />
      {d && (
        <Card title={`${d.items.length} items`} subtitle="Each item is a conversation plus the answer a correct evaluator should give.">
          <DataTable rows={d.items} rowKey={(r) => r.id}
            empty={<Empty title="No items yet" hint="Add existing conversations or paste a transcript with its expected verdict." />}
            columns={[
              {
                key: 'subject', header: 'Conversation', className: 'min-w-[12rem] whitespace-normal', cell: (r) => (
                  <Link to={`/conversations/${r.conversation_id}`} className="font-medium text-slate-900 hover:text-brand-700 hover:underline">
                    {r.subject ?? `Conversation #${r.conversation_id}`}
                  </Link>
                ),
              },
              { key: 'channel', header: 'Channel', cell: (r) => <ChannelBadge channel={r.channel} />, hideOnMobile: true },
              { key: 'label', header: 'Label', cell: (r) => (r.label ? <Badge tone="purple">{titleCase(r.label)}</Badge> : '—'), hideOnMobile: true },
              {
                key: 'compliant', header: 'Compliant', cell: (r) => (r.expected_compliant
                  ? <span className="inline-flex items-center gap-1 text-emerald-700"><Check className="size-4" /><span className="sr-only">Expected compliant</span></span>
                  : <span className="inline-flex items-center gap-1 text-rose-700"><X className="size-4" /><span className="sr-only">Expected violation</span></span>),
              },
              { key: 'score', header: 'Exp. score', cell: (r) => <span className="tabular-nums">{fmtScore(r.expected_score)}</span>, hideOnMobile: true },
              {
                key: 'violations', header: 'Exp. violations', hideOnMobile: true, cell: (r) => (r.expected_violations.length
                  ? <div className="flex flex-wrap gap-1">{r.expected_violations.map((v) => <Badge key={v} tone="red">{v}</Badge>)}</div>
                  : <span className="text-slate-400">—</span>),
              },
              { key: 'notes', header: 'Notes', className: 'min-w-[10rem] whitespace-normal text-xs text-slate-500', cell: (r) => r.notes ?? '—', hideOnMobile: true },
              ...(canWrite ? [{
                key: 'delete', header: <span className="sr-only">Remove</span>, cell: (r: DatasetItem) => (
                  <Button size="sm" variant="ghost" onClick={() => setRemoving(r)} aria-label={`Remove ${r.subject ?? 'item'}`}>
                    <Trash2 className="size-4 text-rose-600" />
                  </Button>
                ),
              }] : []),
            ]} />
        </Card>
      )}
      <ConfirmModal open={removing != null} title="Remove item from dataset?" confirmLabel="Remove" danger loading={remove.isPending}
        onClose={() => setRemoving(null)} onConfirm={() => removing && remove.mutate(removing)}>
        “{removing?.subject ?? 'This conversation'}” will no longer be part of regression runs on this dataset.
        The conversation itself is kept.
      </ConfirmModal>
      {adding && d && <AddItemModal datasetId={d.id} onClose={() => setAdding(false)} />}
    </>
  )
}

const TRANSCRIPT_EXAMPLE = `{
  "channel": "chat",
  "subject": "Refund timeline question",
  "messages": [
    { "speaker_role": "customer", "text": "When will I get my refund?" },
    { "speaker_role": "agent", "text": "Refunds are processed within 5 to 7 business days." }
  ]
}`

function AddItemModal({ datasetId, onClose }: { datasetId: number; onClose: () => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [mode, setMode] = useState<'existing' | 'transcript'>('existing')
  const [conversationId, setConversationId] = useState<number | null>(null)
  const [transcript, setTranscript] = useState('')
  const [parseError, setParseError] = useState<string | null>(null)
  const [f, setF] = useState({ label: '', compliant: true, score: '', violations: '', evidence: '', notes: '' })
  const set = (p: Partial<typeof f>) => setF({ ...f, ...p })

  const add = useMutation({
    mutationFn: (source: { conversation_id: number } | { transcript: unknown }) => api<DatasetItem>(`/datasets/${datasetId}/items`, {
      body: {
        ...source,
        label: f.label.trim() || null,
        expected_compliant: f.compliant,
        expected_score: f.score === '' ? null : Number(f.score),
        expected_violations: f.compliant ? [] : f.violations.split(',').map((v) => v.trim()).filter(Boolean),
        expected_evidence: f.evidence.trim() || null,
        notes: f.notes.trim() || null,
      },
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['datasets'] })
      toast.success('Item added')
      onClose()
    },
    onError: (e) => toast.error(e), // e.g. 409 "Conversation is already in this dataset"
  })

  const submit = () => {
    if (mode === 'existing') {
      if (conversationId != null) add.mutate({ conversation_id: conversationId })
      return
    }
    // basic shape check here; the API validates the transcript fully (speaker roles, channel, lengths)
    try {
      const parsed = JSON.parse(transcript)
      if (!parsed || typeof parsed !== 'object' || !Array.isArray(parsed.messages) || !parsed.channel) {
        throw new Error('Expected an object with "channel" and a "messages" array')
      }
      setParseError(null)
      add.mutate({ transcript: parsed })
    } catch (e) {
      setParseError(e instanceof Error ? e.message : String(e))
    }
  }

  const ready = mode === 'existing' ? conversationId != null : transcript.trim().length > 0

  return (
    <Modal open onClose={onClose} title="Add reference item" wide
      footer={<>
        <Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button disabled={!ready} loading={add.isPending} onClick={submit}>Add item</Button>
      </>}>
      <Tabs value={mode} onChange={setMode}
        tabs={[{ value: 'existing', label: 'Existing conversation' }, { value: 'transcript', label: 'Paste transcript JSON' }]} />
      {mode === 'existing' ? (
        <ConversationPicker value={conversationId} onChange={setConversationId} />
      ) : (
        <Field label="Transcript JSON" hint="Stored as a reference-only conversation, kept out of production lists and dashboards.">
          <textarea rows={9} className={cx(inputClass, 'font-mono text-xs')} placeholder={TRANSCRIPT_EXAMPLE}
            value={transcript} onChange={(e) => setTranscript(e.target.value)} />
          {parseError && <span className="mt-1 block text-xs text-rose-600" role="alert">Invalid JSON: {parseError}</span>}
        </Field>
      )}

      <h4 className="mb-2 mt-5 text-xs font-semibold uppercase tracking-wide text-slate-500">Expected answer</h4>
      <div className="space-y-3">
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-slate-700">Verdict</legend>
          <div className="flex flex-wrap gap-2">
            {[{ v: true, label: 'Compliant' }, { v: false, label: 'Contains a policy violation' }].map((o) => (
              <label key={o.label} className={cx('flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm',
                f.compliant === o.v ? (o.v ? 'border-emerald-300 bg-emerald-50' : 'border-rose-300 bg-rose-50') : 'border-slate-200')}>
                <input type="radio" name="compliant" checked={f.compliant === o.v} onChange={() => set({ compliant: o.v })} className="text-brand-600" />
                {o.label}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Label (optional)">
            <input className={inputClass} list="dataset-labels" maxLength={40} value={f.label} onChange={(e) => set({ label: e.target.value })} />
            <datalist id="dataset-labels">{LABELS.map((l) => <option key={l} value={l} />)}</datalist>
          </Field>
          <Field label="Expected score 0–100 (optional)">
            <input type="number" min={0} max={100} className={inputClass} value={f.score} onChange={(e) => set({ score: e.target.value })} />
          </Field>
        </div>
        {!f.compliant && (
          <Field label="Expected violation categories" hint="Comma separated, e.g. refund, privacy, billing">
            <input className={inputClass} value={f.violations} onChange={(e) => set({ violations: e.target.value })} />
          </Field>
        )}
        <Field label="Expected evidence (optional)">
          <input className={inputClass} value={f.evidence} onChange={(e) => set({ evidence: e.target.value })} />
        </Field>
        <Field label="Notes (optional)">
          <input className={inputClass} value={f.notes} onChange={(e) => set({ notes: e.target.value })} />
        </Field>
      </div>
    </Modal>
  )
}
