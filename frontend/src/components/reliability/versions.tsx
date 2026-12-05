// Shared building blocks for versioned resources (criteria sets and prompts):
// a family-grouped version list, a confirm dialog and the lifecycle action buttons.
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Archive, CopyPlus, Send } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { api } from '../../lib/api'
import { fmtDate } from '../../lib/format'
import { useToast } from '../toast'
import { Button, Modal, StatusBadge, cx } from '../ui'

export interface VersionLike {
  id: number
  name: string
  version: number
  status: string
  created_at: string
  published_at: string | null
}

// The API returns rows sorted by name, newest version first, so a Map keeps that order.
function groupByName<T extends VersionLike>(rows: T[]): [string, T[]][] {
  const groups = new Map<string, T[]>()
  for (const r of rows) groups.set(r.name, [...(groups.get(r.name) ?? []), r])
  return [...groups]
}

export function VersionList({ versions, selectedId, onSelect }:
  { versions: VersionLike[]; selectedId: number | undefined; onSelect: (id: number) => void }) {
  return (
    <nav aria-label="Versions" className="space-y-5">
      {groupByName(versions).map(([name, list]) => (
        <div key={name}>
          <p className="mb-1.5 break-words text-xs font-semibold uppercase tracking-wide text-slate-500">{name}</p>
          <ul className="space-y-1">
            {list.map((v) => (
              <li key={v.id}>
                <button type="button" onClick={() => onSelect(v.id)} aria-current={v.id === selectedId}
                  className={cx('flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-sm transition-colors',
                    v.id === selectedId ? 'bg-brand-50 ring-1 ring-brand-200' : 'hover:bg-slate-50')}>
                  <span className="min-w-0">
                    <span className="font-medium text-slate-900">v{v.version}</span>
                    <span className="block text-xs text-slate-500">
                      {v.published_at ? `Published ${fmtDate(v.published_at)}` : `Created ${fmtDate(v.created_at)}`}
                    </span>
                  </span>
                  <StatusBadge status={v.status} />
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  )
}

export function ConfirmModal({ open, title, children, confirmLabel, danger, loading, onConfirm, onClose }: {
  open: boolean; title: string; children: ReactNode; confirmLabel: string; danger?: boolean; loading?: boolean
  onConfirm: () => void; onClose: () => void
}) {
  return (
    <Modal open={open} onClose={onClose} title={title}
      footer={<>
        <Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button variant={danger ? 'danger' : 'primary'} loading={loading} onClick={onConfirm}>{confirmLabel}</Button>
      </>}>
      <div className="text-sm text-slate-600">{children}</div>
    </Modal>
  )
}

type Action = 'new-version' | 'publish' | 'archive'

// Lifecycle buttons: draft -> published -> archived, plus "fork into a new draft".
// The caller only renders this for users with the matching *.write permission.
export function VersionActions({ resource, version, onSelect }:
  { resource: 'criteria' | 'prompts'; version: VersionLike; onSelect: (id: number) => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [confirm, setConfirm] = useState<'publish' | 'archive' | null>(null)
  const action = useMutation({
    mutationFn: (kind: Action) => api<VersionLike>(`/${resource}/${version.id}/${kind}`, { method: 'POST' }),
    onSuccess: (res, kind) => {
      qc.invalidateQueries({ queryKey: [resource] })
      setConfirm(null)
      if (kind === 'new-version') {
        onSelect(res.id)
        toast.success(`Draft v${res.version} created`)
      } else toast.success(`v${res.version} ${kind === 'publish' ? 'published' : 'archived'}`)
    },
    onError: (e) => {
      setConfirm(null)
      toast.error(e) // e.g. 409 "Version 2 is published and immutable"
    },
  })

  return (
    <>
      <Button size="sm" variant="secondary" onClick={() => action.mutate('new-version')} loading={action.isPending && action.variables === 'new-version'}>
        <CopyPlus className="size-3.5" /> New version from this
      </Button>
      {version.status === 'draft' && (
        <Button size="sm" onClick={() => setConfirm('publish')}><Send className="size-3.5" /> Publish</Button>
      )}
      {version.status !== 'archived' && (
        <Button size="sm" variant="ghost" onClick={() => setConfirm('archive')}><Archive className="size-3.5" /> Archive</Button>
      )}
      <ConfirmModal open={confirm === 'publish'} title={`Publish ${version.name} v${version.version}?`} confirmLabel="Publish"
        loading={action.isPending} onConfirm={() => action.mutate('publish')} onClose={() => setConfirm(null)}>
        Published versions are immutable. Evaluations record exactly which version they used, so later changes
        must go into a new version.
      </ConfirmModal>
      <ConfirmModal open={confirm === 'archive'} title={`Archive ${version.name} v${version.version}?`} confirmLabel="Archive" danger
        loading={action.isPending} onConfirm={() => action.mutate('archive')} onClose={() => setConfirm(null)}>
        Archived versions stay visible for audit and past evaluations keep pointing at them, but they can no longer be
        used in new model configurations.
      </ConfirmModal>
    </>
  )
}
