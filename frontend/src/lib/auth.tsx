import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, session } from './api'
import type { Org, User } from './types'

interface AuthState {
  user: User | null
  permissions: string[]
  orgs: Org[]
  orgId: number | null
  ready: boolean
  can: (perm: string) => boolean
  login: (email: string, password: string) => Promise<void>
  logout: () => void
  switchOrg: (id: number) => void
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const [user, setUser] = useState<User | null>(null)
  const [permissions, setPermissions] = useState<string[]>([])
  const [orgs, setOrgs] = useState<Org[]>([])
  const [orgId, setOrgId] = useState<number | null>(null)
  const [ready, setReady] = useState(false)

  const load = useCallback(async () => {
    if (!session.token) {
      setReady(true)
      return
    }
    try {
      const me = await api<{ user: User; permissions: string[] }>('/auth/me')
      const list = await api<Org[]>('/orgs')
      let current = me.user.org_id
      if (me.user.role === 'super_admin') {
        const saved = Number(session.orgId)
        current = list.some((o) => o.id === saved) ? saved : (list[0]?.id ?? null)
        session.set(session.token, current ? String(current) : null)
      }
      setUser(me.user)
      setPermissions(me.permissions)
      setOrgs(list)
      setOrgId(current)
    } catch {
      session.set(null, null)
      setUser(null)
    } finally {
      setReady(true)
    }
  }, [])

  useEffect(() => {
    load()
    const onLogout = () => {
      setUser(null)
      qc.clear()
    }
    window.addEventListener('ts:logout', onLogout)
    return () => window.removeEventListener('ts:logout', onLogout)
  }, [load, qc])

  const login = async (email: string, password: string) => {
    const res = await api<{ access_token: string; user: User }>('/auth/login', { body: { email, password } })
    session.set(res.access_token, null)
    qc.clear()
    await load()
  }

  const logout = () => {
    session.set(null, null)
    setUser(null)
    qc.clear()
  }

  const switchOrg = (id: number) => {
    session.set(session.token, String(id))
    setOrgId(id)
    qc.clear() // every cached query belongs to the previous org
  }

  const can = (perm: string) => permissions.includes(perm)

  return (
    <AuthContext.Provider value={{ user, permissions, orgs, orgId, ready, can, login, logout, switchOrg }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth outside AuthProvider')
  return ctx
}
