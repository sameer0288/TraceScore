import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Play } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Transcript } from '../components/eval/Transcript'
import { useToast } from '../components/toast'
import { Badge, Button, Card, ChannelBadge, Empty, ErrorBox, Loading, PassBadge, PageHeader, ScoreBadge, StatusBadge } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtAgo, fmtDate, titleCase } from '../lib/format'
import type { Conversation, Evaluation, Page } from '../lib/types'

const isActive = (e: Evaluation) => e.status === 'queued' || e.status === 'running'

export default function ConversationDetail() {
  const id = Number(useParams().id)
  const { can } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()

  const conv = useQuery({ queryKey: ['conversation', id], queryFn: () => api<Conversation>(`/conversations/${id}`) })
  const evals = useQuery({
    queryKey: ['evaluations', { conversation_id: id }],
    queryFn: () => api<Page<Evaluation>>('/evaluations', { query: { conversation_id: id, purpose: 'all', limit: 50 } }),
    // keep polling while the worker still has something to do for this conversation
    refetchInterval: (q) => (q.state.data?.items.some(isActive) ? 2000 : false),
  })
  const run = useMutation({
    mutationFn: () => api<{ status: string; evaluation_id: number | null }>('/evaluations', { method: 'POST', body: { conversation_id: id, force: true } }),
    onSuccess: (r) => {
      toast.success(r.status === 'already_queued' ? 'An evaluation is already queued' : 'Evaluation queued')
      qc.invalidateQueries({ queryKey: ['evaluations'] })
    },
    onError: toast.error,
  })

  if (conv.isLoading) return <Loading />
  if (conv.error || !conv.data) return <ErrorBox error={conv.error ?? 'Conversation not found'} />
  const c = conv.data

  return (
    <>
      <Link to="/conversations" className="mb-3 inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-700">
        <ArrowLeft className="size-3.5" /> Conversations
      </Link>
      <PageHeader title={c.subject ?? 'Untitled conversation'} subtitle={c.external_id ?? `Conversation #${c.id}`}
        actions={can('evaluations.run') && (
          <Button loading={run.isPending} onClick={() => run.mutate()}><Play className="size-4" /> Run evaluation</Button>
        )} />

      <dl className="mb-6 grid grid-cols-2 gap-3 rounded-xl border border-slate-200 bg-white p-4 text-sm shadow-sm sm:grid-cols-3 lg:grid-cols-6">
        <Meta label="Channel"><ChannelBadge channel={c.channel} /></Meta>
        <Meta label="Agent">{c.agent_name ?? '—'}</Meta>
        <Meta label="Customer">{c.customer_name ?? '—'}</Meta>
        <Meta label="Started">{fmtDate(c.started_at)}</Meta>
        <Meta label="Messages">{c.message_count}</Meta>
        <Meta label="Source">{c.source_format.toUpperCase()}{c.is_reference && <Badge tone="purple" className="ml-1">Reference</Badge>}</Meta>
      </dl>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card title="Transcript" subtitle="#n is the message index evaluations refer to" className="min-w-0 lg:col-span-2" bodyClass="bg-slate-50/60 rounded-b-xl">
          <Transcript messages={c.messages ?? []} />
        </Card>

        <Card title="Evaluations" subtitle="All runs for this conversation" className="min-w-0 self-start">
          <ErrorBox error={evals.error} />
          {evals.isLoading ? <Loading /> : !evals.data?.items.length ? (
            <Empty title="Not evaluated yet" hint={can('evaluations.run') ? 'Click “Run evaluation” to score this conversation.' : undefined} />
          ) : (
            <ul className="-my-2 divide-y divide-slate-100">
              {evals.data.items.map((e) => (
                <li key={e.id}>
                  <Link to={`/evaluations/${e.id}`} className="-mx-2 block rounded-lg px-2 py-2.5 hover:bg-slate-50">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <ScoreBadge score={e.overall_score} />
                        {e.status === 'completed' && <PassBadge passed={e.passed} />}
                        {e.has_violation && <Badge tone="red">Violation</Badge>}
                      </div>
                      <StatusBadge status={e.status} />
                    </div>
                    <p className="mt-1 truncate text-xs text-slate-500">
                      {e.model} · {titleCase(e.purpose)} · {fmtAgo(e.created_at)}
                    </p>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  )
}

function Meta({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="mt-0.5 truncate font-medium text-slate-900">{children}</dd>
    </div>
  )
}
