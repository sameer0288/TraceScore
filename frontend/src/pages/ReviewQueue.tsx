import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ClipboardCheck } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Badge, Card, ChannelBadge, DataTable, Empty, ErrorBox, Loading, PageHeader, Pagination, ScoreBadge } from '../components/ui'
import { api } from '../lib/api'
import { fmtAgo } from '../lib/format'
import type { Evaluation, Page } from '../lib/types'

const LIMIT = 25

// Why an evaluation is in the queue. The list API has no result payload, so an item without
// any risk flag is shown as "Sampled" (random QA sample of passing evaluations).
function ReasonBadges({ e }: { e: Evaluation }) {
  const flags = [
    e.has_violation && <Badge key="v" tone="red">Violation</Badge>,
    e.injection_detected && <Badge key="i" tone="purple">Injection</Badge>,
    e.passed === false && <Badge key="s" tone="amber">Low score</Badge>,
    e.evidence_status && e.evidence_status !== 'sufficient' && <Badge key="e" tone="gray">{e.evidence_status === 'none' ? 'No evidence' : 'Weak evidence'}</Badge>,
  ].filter(Boolean)
  return <div className="flex flex-wrap gap-1">{flags.length ? flags : <Badge tone="blue">Sampled</Badge>}</div>
}

export default function ReviewQueue() {
  const nav = useNavigate()
  const [offset, setOffset] = useState(0)
  const q = useQuery({
    queryKey: ['reviews', 'queue', offset],
    queryFn: () => api<Page<Evaluation>>('/reviews/queue', { query: { limit: LIMIT, offset } }),
    placeholderData: keepPreviousData,
  })

  return (
    <>
      <PageHeader title="Review queue" subtitle={q.data ? `${q.data.total} evaluation${q.data.total === 1 ? '' : 's'} waiting for a human check — riskiest first` : 'Evaluations waiting for a human check'} />
      <Card>
        <ErrorBox error={q.error} />
        {q.isLoading ? <Loading /> : q.data && (
          <>
            <DataTable rows={q.data.items} rowKey={(r) => r.id} onRowClick={(r) => nav(`/evaluations/${r.id}`)}
              empty={<Empty title="Queue is clear" hint="New risky or sampled evaluations will appear here." icon={<ClipboardCheck className="size-5" />} />}
              columns={[
                { key: 'subject', header: 'Conversation', cell: (r) => (
                  <div className="min-w-0 max-w-[14rem] sm:max-w-xs">
                    <p className="truncate font-medium text-slate-900">{r.conversation_subject ?? `Conversation #${r.conversation_id}`}</p>
                    <p className="truncate text-xs text-slate-500">{r.agent_name ?? '—'}</p>
                  </div>
                ) },
                { key: 'score', header: 'Score', cell: (r) => <ScoreBadge score={r.overall_score} /> },
                { key: 'why', header: 'Why', cell: (r) => <ReasonBadges e={r} /> },
                { key: 'channel', header: 'Channel', hideOnMobile: true, cell: (r) => <ChannelBadge channel={r.channel} /> },
                { key: 'when', header: 'Evaluated', hideOnMobile: true, cell: (r) => <span className="whitespace-nowrap text-xs text-slate-500">{fmtAgo(r.completed_at ?? r.created_at)}</span> },
              ]} />
            <Pagination total={q.data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
          </>
        )}
      </Card>
    </>
  )
}
