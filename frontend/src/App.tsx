import { useCallback, useEffect, useState } from 'react'
import { Activity, BookOpen, FileSearch, ShieldCheck, Wand2 } from 'lucide-react'
import { api, getApiBaseLabel } from './api'
import { ClaimInspectorView } from './components/ClaimInspectorView'
import { EngineMonitorView } from './components/EngineMonitorView'
import { PolicyRagView } from './components/PolicyRagView'
import { RuleStudioView } from './components/RuleStudioView'
import type { EngineStatusResponse } from './types'

type TabKey = 'monitor' | 'inspector' | 'studio' | 'rag'

const TABS: Array<{ key: TabKey; label: string; icon: React.ReactNode }> = [
  { key: 'monitor', label: 'Engine Monitor', icon: <Activity className="h-4 w-4" /> },
  { key: 'inspector', label: 'Claim Auditor', icon: <FileSearch className="h-4 w-4" /> },
  { key: 'studio', label: 'Smart Rule Studio', icon: <Wand2 className="h-4 w-4" /> },
  { key: 'rag', label: 'Policy RAG & Analytics', icon: <BookOpen className="h-4 w-4" /> },
]

export default function App() {
  const [activeTab, setActiveTab] = useState<TabKey>('monitor')
  const [status, setStatus] = useState<EngineStatusResponse | null>(null)
  const [loadingStatus, setLoadingStatus] = useState(false)
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null)

  const refreshStatus = useCallback(async () => {
    setLoadingStatus(true)
    try {
      const data = await api.getStatus()
      setStatus(data)
      setBackendOnline(true)
    } catch {
      setBackendOnline(false)
    } finally {
      setLoadingStatus(false)
    }
  }, [])

  useEffect(() => {
    void refreshStatus()
  }, [refreshStatus])

  const loadedQuarters = (status?.active_quarters ?? status?.loaded_quarters ?? []) as string[]
  const snapshotVersion = status?.snapshot_version ?? null

  return (
    <div className="min-h-screen text-slate-100">
      <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-slate-950/80 backdrop-blur-xl">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-500 to-indigo-600 shadow-lg shadow-cyan-500/20">
              <ShieldCheck className="h-5 w-5 text-white" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-sm font-bold tracking-tight text-white">NCCI Pulse</span>
                <span className="rounded bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-cyan-300">
                  EXL × IITM
                </span>
              </div>
              <p className="text-[11px] text-slate-400">
                High-Throughput Clinical Claim Auditing Engine
              </p>
            </div>
          </div>

          <nav className="flex items-center gap-1 rounded-xl border border-slate-800 bg-slate-900/80 p-1">
            {TABS.map((tab) => {
              const active = activeTab === tab.key
              return (
                <button
                  key={tab.key}
                  onClick={() => setActiveTab(tab.key)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    active
                      ? 'bg-slate-800 text-white shadow-sm ring-1 ring-slate-700'
                      : 'text-slate-400 hover:bg-slate-800/50 hover:text-slate-200'
                  }`}
                >
                  {tab.icon}
                  <span className="hidden sm:inline">{tab.label}</span>
                </button>
              )
            })}
          </nav>

          <div className="flex items-center gap-2.5 text-xs">
            {loadedQuarters.length > 0 && (
              <span className="hidden rounded-lg border border-slate-800 bg-slate-900/80 px-2.5 py-1 font-mono text-[11px] text-slate-300 md:inline-block">
                {loadedQuarters.join(' · ')}
                {snapshotVersion != null ? ` (v${snapshotVersion})` : ''}
              </span>
            )}
            <div
              className="flex items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900/90 px-2.5 py-1"
              title={`API: ${getApiBaseLabel()}`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  backendOnline === true
                    ? 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.8)]'
                    : backendOnline === false
                      ? 'bg-amber-400'
                      : 'bg-slate-500 animate-pulse'
                }`}
              />
              <span className="text-[11px] font-medium text-slate-300">
                {backendOnline === true
                  ? 'API Connected'
                  : backendOnline === false
                    ? 'API Offline'
                    : 'Connecting'}
              </span>
            </div>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {activeTab === 'monitor' && (
          <EngineMonitorView
            status={status}
            onRefreshStatus={refreshStatus}
            loadingStatus={loadingStatus}
          />
        )}
        {activeTab === 'inspector' && <ClaimInspectorView />}
        {activeTab === 'studio' && <RuleStudioView onRulesChanged={refreshStatus} />}
        {activeTab === 'rag' && <PolicyRagView />}
      </main>

      <footer className="mx-auto max-w-7xl px-4 pb-8 pt-4 text-center text-[11px] text-slate-600 sm:px-6">
        API endpoint: <code className="text-slate-500">{getApiBaseLabel()}</code>
      </footer>
    </div>
  )
}
