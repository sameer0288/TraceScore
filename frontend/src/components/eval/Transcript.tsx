// Chat-style transcript shared by ConversationDetail and EvaluationDetail.
// Each bubble shows its message index (#seq) because evaluations cite messages by that index.
import { fmtDate } from '../../lib/format'
import type { Message } from '../../lib/types'
import { cx, Empty } from '../ui'

export const messageAnchor = (seq: number) => `msg-${seq}`

export function Transcript({ messages, highlight }: { messages: Message[]; highlight?: Set<number> }) {
  if (!messages.length) return <Empty title="No messages in this conversation" />
  return (
    <ol className="space-y-3">
      {messages.map((m) => <Bubble key={m.id} m={m} highlighted={highlight?.has(m.seq) ?? false} />)}
    </ol>
  )
}

function Bubble({ m, highlighted }: { m: Message; highlighted: boolean }) {
  const meta = (
    <span className="flex flex-wrap items-center gap-x-2 text-[11px]">
      <span className="font-medium">{m.speaker_name ?? m.speaker_role}</span>
      {m.ts && <span className="opacity-70">{fmtDate(m.ts)}</span>}
      <span className="font-mono opacity-70">#{m.seq}</span>
    </span>
  )
  if (m.speaker_role === 'system') {
    return (
      <li id={messageAnchor(m.seq)} className="flex justify-center scroll-mt-24">
        <div className={cx('max-w-[90%] rounded-lg bg-slate-100 px-3 py-2 text-center text-xs text-slate-600',
          highlighted && 'ring-2 ring-amber-400')}>
          <div className="mb-0.5 flex justify-center text-slate-500">{meta}</div>
          <p className="whitespace-pre-wrap break-words">{m.text}</p>
        </div>
      </li>
    )
  }
  const agent = m.speaker_role === 'agent'
  return (
    <li id={messageAnchor(m.seq)} className={cx('flex scroll-mt-24', agent ? 'justify-end' : 'justify-start')}>
      <div className={cx('min-w-0 max-w-[85%] rounded-2xl px-3.5 py-2.5 text-sm shadow-sm sm:max-w-[75%]',
        agent ? 'rounded-br-sm bg-brand-600 text-white' : 'rounded-bl-sm border border-slate-200 bg-white text-slate-800',
        highlighted && 'ring-2 ring-amber-400 ring-offset-2')}>
        <div className={cx('mb-1', agent ? 'text-brand-100' : 'text-slate-500')}>{meta}</div>
        <p className="whitespace-pre-wrap break-words">{m.text}</p>
      </div>
    </li>
  )
}
