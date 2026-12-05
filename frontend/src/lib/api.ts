// Thin fetch wrapper: adds the bearer token and the selected org (super admins), parses errors.
export const API_URL = (import.meta.env.VITE_API_URL as string | undefined) ?? 'http://localhost:8000'

const TOKEN_KEY = 'ts_token'
const ORG_KEY = 'ts_org'

export const session = {
  get token() {
    return localStorage.getItem(TOKEN_KEY)
  },
  get orgId() {
    return localStorage.getItem(ORG_KEY)
  },
  set(token: string | null, orgId?: string | null) {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
    if (orgId) localStorage.setItem(ORG_KEY, orgId)
    else if (orgId === null) localStorage.removeItem(ORG_KEY)
  },
}

export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(status: number, message: string, detail: unknown) {
    super(message)
    this.status = status
    this.detail = detail
  }
}

type Query = Record<string, string | number | boolean | null | undefined>

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  form?: FormData
  query?: Query
}

function messageFrom(detail: unknown, status: number): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((d) => d?.msg ?? String(d)).join('; ')
  if (detail && typeof detail === 'object' && 'message' in detail) return String((detail as { message: string }).message)
  return `Request failed (${status})`
}

export async function api<T = unknown>(path: string, opts: RequestOptions = {}): Promise<T> {
  const url = new URL(API_URL + path)
  for (const [k, v] of Object.entries(opts.query ?? {})) {
    if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, String(v))
  }
  const headers: Record<string, string> = {}
  if (session.token) headers.Authorization = `Bearer ${session.token}`
  if (session.orgId) headers['X-Org-Id'] = session.orgId
  let body: BodyInit | undefined
  if (opts.form) body = opts.form
  else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.body)
  }
  const res = await fetch(url, { method: opts.method ?? (body ? 'POST' : 'GET'), headers, body })
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const detail = data?.detail ?? data
    if (res.status === 401 && path !== '/auth/login') {
      session.set(null, null)
      window.dispatchEvent(new Event('ts:logout'))
    }
    throw new ApiError(res.status, messageFrom(detail, res.status), detail)
  }
  return data as T
}
