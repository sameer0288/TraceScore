// Searchable conversation picker (GET /conversations?q=&limit=20). Used by the playground and datasets.
import { useQuery } from '@tanstack/react-query'
import { Check, Search } from 'lucide-react'
import { useEffect, useId, useState } from 'react'
import { api } from '../../lib/api'
import { fmtDate } from '../../lib/format'
import type { Conversation, Page } from '../../lib/types'
import { Badge, ChannelBadge, ErrorBox, Spinner, cx, inputClass } from '../ui'

export function ConversationPicker({ value, onChange }: { value: number | null; onChange: (id: number) => void }) {
  const [text, setText] = useState('')
  const [q, setQ] = useState('')
  const [includeReference, setIncludeReference] = useState(false)
  const inputId = useId()

  // wait for a pause in typing before hitting the API
  useEffect(() => {
    const t = setTimeout(() => setQ(text.trim()), 300)
    return () => clearTimeout(t)
  }, [text])

  const list = useQuery({
    queryKey: ['conversations', 'picker', q, includeReference],
    queryFn: () => api<Page<Conversation>>('/conversations', { query: { q, limit: 20, include_reference: includeReference } }),
  })
  // the selected conversation may not be in the current search results (e.g. preselected from the URL)
  const selected = useQuery({
    queryKey: ['conversations', 'picker-selected', value],
    queryFn: () => api<Conversation>(`/conversations/${value}`),
    enabled: value != null,
  })

  return (
    <div className="space-y-2">
      {value != null && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-brand-200 bg-brand-50/60 px-3 py-2 text-sm">
          <Check className="size-4 shrink-0 text-brand-600" />
          <span className="min-w-0 flex-1 break-words font-medium text-slate-900">
            #{value} {selected.data?.subject ?? (selected.isLoading ? '…' : '')}
          </span>
          {selected.data && <ChannelBadge channel={selected.data.channel} />}
          {selected.data?.is_reference && <Badge tone="purple">Reference</Badge>}
        </div>
      )}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <div className="relative flex-1">
          <label htmlFor={inputId} className="sr-only">Search conversations</label>
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
          <input id={inputId} value={text} onChange={(e) => setText(e.target.value)} placeholder="Search subject, customer, agent…"
            className={cx(inputClass, 'pl-9')} />
        </div>
        <label className="flex shrink-0 items-center gap-2 text-xs text-slate-600">
          <input type="checkbox" checked={includeReference} onChange={(e) => setIncludeReference(e.target.checked)}
            className="size-4 rounded border-slate-300 text-brand-600" />
          Include reference conversations
        </label>
      </div>
      <ErrorBox error={list.error} />
      <ul role="listbox" aria-label="Conversations" className="max-h-60 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200">
        {list.isLoading && <li className="flex justify-center py-4"><Spinner /></li>}
        {list.data?.items.map((c) => (
          <li key={c.id} role="option" aria-selected={c.id === value}>
            <button type="button" onClick={() => onChange(c.id)}
              className={cx('flex w-full items-center gap-2 px-3 py-2 text-left text-sm',
                c.id === value ? 'bg-brand-50' : 'hover:bg-slate-50')}>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium text-slate-800">{c.subject ?? `Conversation #${c.id}`}</span>
                <span className="block truncate text-xs text-slate-500">
                  #{c.id} · {c.customer_name ?? 'Unknown customer'} · {c.agent_name ?? 'no agent'} · {fmtDate(c.started_at)}
                </span>
              </span>
              {c.is_reference && <Badge tone="purple">Ref</Badge>}
              <ChannelBadge channel={c.channel} />
            </button>
          </li>
        ))}
        {list.data && !list.data.items.length && <li className="px-3 py-4 text-center text-xs text-slate-500">No conversations match.</li>}
      </ul>
    </div>
  )
}
