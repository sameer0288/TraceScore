// Reference datasets: labelled conversations with the expected answer, used by regression runs.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Database, Plus } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ReferenceNote } from '../components/reliability/ReferenceNote'
import { useToast } from '../components/toast'
import { Button, Card, DataTable, Empty, ErrorBox, Field, Loading, Modal, PageHeader, inputClass } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, fmtNum } from '../lib/format'
import type { Dataset } from '../lib/types'

export default function Datasets() {
  const { can } = useAuth()
  const nav = useNavigate()
  const q = useQuery({ queryKey: ['datasets'], queryFn: () => api<Dataset[]>('/datasets') })
  const [creating, setCreating] = useState(false)

  return (
    <>
      <PageHeader title="Reference datasets"
        subtitle="Conversations with a known correct answer. Regression runs score a configuration against them before it may reach production."
        actions={can('datasets.write') && <Button onClick={() => setCreating(true)}><Plus className="size-4" /> New dataset</Button>} />
      <ReferenceNote />
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />
      {q.data && (
        <Card>
          <DataTable rows={q.data} rowKey={(d) => d.id} onRowClick={(d) => nav(`/datasets/${d.id}`)}
            empty={<Empty icon={<Database className="size-5" />} title="No datasets yet" hint="Create a dataset and add labelled conversations to it." />}
            columns={[
              { key: 'name', header: 'Name', cell: (d) => <span className="font-medium text-slate-900">{d.name}</span> },
              { key: 'description', header: 'Description', className: 'min-w-[14rem] whitespace-normal', cell: (d) => <span className="text-slate-600">{d.description ?? '—'}</span>, hideOnMobile: true },
              { key: 'items', header: 'Items', cell: (d) => <span className="tabular-nums">{fmtNum(d.item_count)}</span> },
              { key: 'created', header: 'Created', cell: (d) => <span className="text-xs text-slate-500">{fmtDate(d.created_at, false)}</span>, hideOnMobile: true },
            ]} />
        </Card>
      )}
      <CreateDatasetModal open={creating} onClose={() => setCreating(false)} onCreated={(id) => nav(`/datasets/${id}`)} />
    </>
  )
}

function CreateDatasetModal({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (id: number) => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const create = useMutation({
    mutationFn: () => api<Dataset>('/datasets', { body: { name, description: description || null } }),
    onSuccess: (d) => {
      qc.invalidateQueries({ queryKey: ['datasets'] })
      toast.success(`Created dataset ${d.name}`)
      setName('')
      setDescription('')
      onClose()
      onCreated(d.id)
    },
    onError: (e) => toast.error(e),
  })
  return (
    <Modal open={open} onClose={onClose} title="New dataset"
      footer={<>
        <Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button disabled={name.trim().length < 2} loading={create.isPending} onClick={() => create.mutate()}>Create</Button>
      </>}>
      <div className="space-y-3">
        <Field label="Name"><input className={inputClass} value={name} onChange={(e) => setName(e.target.value)} autoFocus /></Field>
        <Field label="Description (optional)">
          <textarea rows={3} className={inputClass} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
      </div>
    </Modal>
  )
}
