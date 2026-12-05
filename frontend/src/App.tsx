import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import { ToastProvider } from './components/toast'
import { Loading } from './components/ui'
import { AuthProvider, useAuth } from './lib/auth'
import Admin from './pages/Admin'
import Analytics from './pages/Analytics'
import Configs from './pages/Configs'
import ConversationDetail from './pages/ConversationDetail'
import Conversations from './pages/Conversations'
import Criteria from './pages/Criteria'
import Dashboard from './pages/Dashboard'
import DatasetDetail from './pages/DatasetDetail'
import Datasets from './pages/Datasets'
import EvaluationDetail from './pages/EvaluationDetail'
import Evaluations from './pages/Evaluations'
import Jobs from './pages/Jobs'
import Knowledge from './pages/Knowledge'
import Login from './pages/Login'
import Observability from './pages/Observability'
import Playground from './pages/Playground'
import Prompts from './pages/Prompts'
import Regression from './pages/Regression'
import RegressionDetail from './pages/RegressionDetail'
import ReviewQueue from './pages/ReviewQueue'

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false, staleTime: 10_000 } },
})

function Protected({ children }: { children: ReactNode }) {
  const { user, ready } = useAuth()
  if (!ready) return <Loading />
  if (!user) return <Navigate to="/login" replace />
  return <>{children}</>
}

function Guard({ perm, children }: { perm: string; children: ReactNode }) {
  const { can } = useAuth()
  return can(perm) ? <>{children}</> : <Navigate to="/" replace />
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <BrowserRouter>
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route element={<Protected><Layout /></Protected>}>
                <Route index element={<Dashboard />} />
                <Route path="analytics" element={<Guard perm="analytics.read"><Analytics /></Guard>} />
                <Route path="conversations" element={<Conversations />} />
                <Route path="conversations/:id" element={<ConversationDetail />} />
                <Route path="evaluations" element={<Evaluations />} />
                <Route path="evaluations/:id" element={<EvaluationDetail />} />
                <Route path="reviews" element={<Guard perm="reviews.write"><ReviewQueue /></Guard>} />
                <Route path="knowledge" element={<Guard perm="kb.read"><Knowledge /></Guard>} />
                <Route path="criteria" element={<Guard perm="criteria.read"><Criteria /></Guard>} />
                <Route path="prompts" element={<Guard perm="prompts.read"><Prompts /></Guard>} />
                <Route path="configs" element={<Guard perm="configs.read"><Configs /></Guard>} />
                <Route path="playground" element={<Guard perm="playground.run"><Playground /></Guard>} />
                <Route path="datasets" element={<Guard perm="datasets.read"><Datasets /></Guard>} />
                <Route path="datasets/:id" element={<Guard perm="datasets.read"><DatasetDetail /></Guard>} />
                <Route path="regression" element={<Guard perm="datasets.read"><Regression /></Guard>} />
                <Route path="regression/:id" element={<Guard perm="datasets.read"><RegressionDetail /></Guard>} />
                <Route path="observability" element={<Guard perm="observability.read"><Observability /></Guard>} />
                <Route path="jobs" element={<Guard perm="jobs.manage"><Jobs /></Guard>} />
                <Route path="admin" element={<Guard perm="users.manage"><Admin /></Guard>} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Route>
            </Routes>
          </BrowserRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  )
}
