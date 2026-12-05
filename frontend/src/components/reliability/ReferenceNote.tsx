import { Info } from 'lucide-react'

export function ReferenceNote() {
  return (
    <div className="mb-6 flex gap-3 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs leading-relaxed text-slate-600">
      <Info className="mt-0.5 size-4 shrink-0 text-slate-400" />
      <p>
        Reference data is kept separate from production. Transcripts pasted here are stored as reference-only conversations,
        and regression evaluations are tagged <code className="rounded bg-white px-1">purpose=regression</code>, so neither counts
        in production dashboards or analytics; reference conversations are also hidden from the Conversations list by default.
      </p>
    </div>
  )
}
