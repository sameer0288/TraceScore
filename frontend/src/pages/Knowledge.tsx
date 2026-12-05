import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Archive, ArchiveRestore, Eye, Search, Trash2, Upload } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useToast } from '../components/toast'
import {
  Badge, Button, Card, DataTable, Empty, ErrorBox, Field, Loading, Modal, PageHeader, ScoreBar, Select, StatusBadge, inputClass, type Tone,
} from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, titleCase } from '../lib/format'
import type { KbDocument, SearchHit } from '../lib/types'

const DOC_TYPES = ['policy', 'faq', 'product', 'refund']
const typeTone: Record<string, Tone> = { policy: 'indigo', faq: 'blue', product: 'purple', refund: 'amber' }
const TypeBadge = ({ type }: { type: string }) => <Badge tone={typeTone[type] ?? 'gray'}>{titleCase(type)}</Badge>

export default function Knowledge() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()
  const [uploading, setUploading] = useState(false)
  const [viewId, setViewId] = useState<number | null>(null)
  const [toDelete, setToDelete] = useState<KbDocument | null>(null)
  const canWrite = can('kb.write')

  const docs = useQuery({ queryKey: ['kb', 'documents'], queryFn: () => api<KbDocument[]>('/kb/documents') })
  const refresh = () => qc.invalidateQueries({ queryKey: ['kb'] })

  const setStatus = useMutation({
    mutationFn: (d: KbDocument) => api<KbDocument>(`/kb/documents/${d.id}`, { method: 'PATCH', body: { status: d.status === 'active' ? 'archived' : 'active' } }),
    onSuccess: (d) => { toast.success(`“${d.title}” is now ${d.status}`); refresh() },
    onError: toast.error,
  })
  const remove = useMutation({
    mutationFn: (d: KbDocument) => api(`/kb/documents/${d.id}`, { method: 'DELETE' }),
    onSuccess: () => { toast.success('Document deleted'); setToDelete(null); refresh() },
    onError: toast.error,
  })

  return (
    <>
      <PageHeader title="Knowledge base" subtitle="Policies and FAQs the evaluator uses to fact-check agent claims"
        actions={canWrite && <Button onClick={() => setUploading(true)}><Upload className="size-4" /> Upload document</Button>} />

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-5">
        <Card title="Documents" subtitle="Archived documents are excluded from retrieval" className="min-w-0 xl:col-span-3">
          <ErrorBox error={docs.error} />
          {docs.isLoading ? <Loading /> : docs.data && (
            <DataTable rows={docs.data} rowKey={(d) => d.id}
              empty={<Empty title="No documents yet" hint={canWrite ? 'Upload a policy or FAQ (.md, .txt or .pdf).' : undefined} />}
              columns={[
                { key: 'title', header: 'Title', cell: (d) => (
                  <button onClick={() => setViewId(d.id)} className="max-w-[12rem] truncate text-left font-medium text-slate-900 hover:text-brand-700 sm:max-w-xs">{d.title}</button>
                ) },
                { key: 'type', header: 'Type', cell: (d) => <TypeBadge type={d.doc_type} /> },
                { key: 'chunks', header: 'Chunks', hideOnMobile: true, cell: (d) => <span className="tabular-nums">{d.chunk_count}</span> },
                { key: 'status', header: 'Status', hideOnMobile: true, cell: (d) => <StatusBadge status={d.status} /> },
                { key: 'created', header: 'Added', hideOnMobile: true, cell: (d) => <span className="whitespace-nowrap text-xs text-slate-500">{fmtDate(d.created_at, false)}</span> },
                { key: 'actions', header: <span className="sr-only">Actions</span>, className: 'text-right', cell: (d) => (
                  <div className="flex justify-end gap-1">
                    <Button size="sm" variant="ghost" aria-label={`View ${d.title}`} onClick={() => setViewId(d.id)}><Eye className="size-4" /></Button>
                    {canWrite && <>
                      <Button size="sm" variant="ghost" aria-label={d.status === 'active' ? `Archive ${d.title}` : `Activate ${d.title}`}
                        title={d.status === 'active' ? 'Archive' : 'Activate'}
                        loading={setStatus.isPending && setStatus.variables?.id === d.id} onClick={() => setStatus.mutate(d)}>
                        {!(setStatus.isPending && setStatus.variables?.id === d.id) && (d.status === 'active' ? <Archive className="size-4" /> : <ArchiveRestore className="size-4" />)}
                      </Button>
                      <Button size="sm" variant="ghost" aria-label={`Delete ${d.title}`} title="Delete" className="text-rose-600 hover:bg-rose-50" onClick={() => setToDelete(d)}>
                        <Trash2 className="size-4" />
                      </Button>
                    </>}
                  </div>
                ) },
              ]} />
          )}
        </Card>

        <RetrievalTester />
      </div>

      {uploading && <UploadModal onClose={() => setUploading(false)} />}
      {viewId != null && <DocumentModal id={viewId} onClose={() => setViewId(null)} />}
      <Modal open={toDelete != null} onClose={() => setToDelete(null)} title="Delete document"
        footer={<>
          <Button variant="secondary" onClick={() => setToDelete(null)}>Cancel</Button>
          <Button variant="danger" loading={remove.isPending} onClick={() => toDelete && remove.mutate(toDelete)}>Delete</Button>
        </>}>
        <p className="text-sm text-slate-600">
          Delete <b className="text-slate-900">{toDelete?.title}</b> and its {toDelete?.chunk_count} chunks? This cannot be undone.
          Archive it instead if you only want to stop using it for retrieval.
        </p>
      </Modal>
    </>
  )
}

// ---------- hybrid search demo ----------
function RetrievalTester() {
  const [input, setInput] = useState('')
  const [query, setQuery] = useState('')
  const hits = useQuery({
    queryKey: ['kb', 'search', query],
    queryFn: () => api<SearchHit[]>('/kb/search', { query: { q: query } }),
    enabled: query.length >= 2,
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setQuery(input.trim())
  }

  return (
    <Card title="Retrieval tester" subtitle="Hybrid search: vector similarity + keyword rank, fused (RRF)" className="min-w-0 self-start xl:col-span-2">
      <form onSubmit={submit} className="flex gap-2">
        <label className="min-w-0 flex-1">
          <span className="sr-only">Search query</span>
          <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="e.g. refund after 30 days" className={inputClass} />
        </label>
        <Button type="submit" disabled={input.trim().length < 2} loading={hits.isFetching}><Search className="size-4" /> Search</Button>
      </form>
      <div className="mt-4">
        <ErrorBox error={hits.error} />
        {!query ? <p className="text-center text-xs text-slate-500">Type a question a customer might ask to see which chunks the evaluator would retrieve.</p>
          : hits.data && !hits.data.length ? <Empty title="No matching chunks" />
          : (
            <ol className="space-y-3">
              {hits.data?.map((h, i) => (
                <li key={h.chunk_id} className="rounded-lg border border-slate-200 p-3">
                  <div className="flex items-start justify-between gap-2">
                    <p className="min-w-0 break-words text-xs font-medium text-slate-900">
                      <span className="mr-1.5 text-slate-400">{i + 1}.</span>{h.document_title}{h.section && <span className="text-slate-500"> › {h.section}</span>}
                    </p>
                    <TypeBadge type={h.doc_type} />
                  </div>
                  <p className="mt-1.5 line-clamp-3 break-words text-xs text-slate-600">{h.text}</p>
                  <div className="mt-2 grid grid-cols-3 gap-2 text-[11px] text-slate-500">
                    <div>
                      <span>Similarity <b className="tabular-nums text-slate-700">{(h.similarity * 100).toFixed(0)}%</b></span>
                      <div className="mt-1"><ScoreBar value={h.similarity} max={1} /></div>
                    </div>
                    <span>Keyword <b className="tabular-nums text-slate-700">{h.keyword_rank.toFixed(3)}</b></span>
                    <span>Fused <b className="tabular-nums text-slate-700">{h.score.toFixed(4)}</b></span>
                  </div>
                </li>
              ))}
            </ol>
          )}
      </div>
    </Card>
  )
}

// ---------- upload ----------
function UploadModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [title, setTitle] = useState('')
  const [docType, setDocType] = useState('policy')
  const [file, setFile] = useState<File | null>(null)
  const upload = useMutation({
    mutationFn: () => {
      const form = new FormData()
      form.append('title', title.trim())
      form.append('doc_type', docType)
      form.append('file', file as File)
      return api<KbDocument>('/kb/documents', { method: 'POST', form })
    },
    onSuccess: (d) => {
      toast.success(`Indexed “${d.title}” into ${d.chunk_count} chunks`)
      qc.invalidateQueries({ queryKey: ['kb'] })
      onClose()
    },
    onError: toast.error,
  })
  const pickFile = (f: File | null) => {
    setFile(f)
    if (f && !title) setTitle(f.name.replace(/\.[^.]+$/, '').replace(/[-_]/g, ' '))
  }

  return (
    <Modal open onClose={onClose} title="Upload document"
      footer={<>
        <Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button disabled={!file || !title.trim()} loading={upload.isPending} onClick={() => upload.mutate()}><Upload className="size-4" /> Upload</Button>
      </>}>
      <div className="space-y-4">
        <Field label="File" hint=".md, .txt or .pdf, max 10 MB. Markdown headings become section names.">
          <input type="file" accept=".md,.txt,.pdf" onChange={(e) => pickFile(e.target.files?.[0] ?? null)}
            className="block w-full text-sm text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-brand-50 file:px-3 file:py-2 file:text-sm file:font-medium file:text-brand-700 hover:file:bg-brand-100" />
        </Field>
        <Field label="Title">
          <input value={title} onChange={(e) => setTitle(e.target.value)} className={inputClass} placeholder="Refund policy" />
        </Field>
        <Field label="Type">
          <Select value={docType} onChange={setDocType} options={DOC_TYPES.map((t) => ({ value: t, label: titleCase(t) }))} />
        </Field>
      </div>
    </Modal>
  )
}

// ---------- viewer ----------
function DocumentModal({ id, onClose }: { id: number; onClose: () => void }) {
  const doc = useQuery({ queryKey: ['kb', 'documents', id], queryFn: () => api<KbDocument>(`/kb/documents/${id}`) })
  const d = doc.data
  return (
    <Modal open onClose={onClose} title={d?.title ?? 'Document'} wide>
      {doc.isLoading ? <Loading /> : <ErrorBox error={doc.error} />}
      {d && (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2 text-xs text-slate-500">
            <TypeBadge type={d.doc_type} /> <StatusBadge status={d.status} />
            <span>{d.chunk_count} chunks</span>{d.filename && <span className="break-all">· {d.filename}</span>}
          </div>
          <ol className="space-y-3">
            {d.chunks?.map((c) => (
              <li key={c.id} className="rounded-lg border border-slate-200 p-3">
                <p className="mb-1 flex items-center gap-2 text-xs font-semibold text-slate-700">
                  <span className="font-mono text-slate-400">#{c.chunk_index}</span>{c.section ?? 'No section'}
                </p>
                <p className="whitespace-pre-wrap break-words text-sm text-slate-600">{c.text}</p>
              </li>
            ))}
          </ol>
        </>
      )}
    </Modal>
  )
}
