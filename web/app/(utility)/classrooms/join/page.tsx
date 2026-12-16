'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { requestJson } from '@/shared/api/client'
import { browserStorage } from '@/shared/storage'

const inviteKey = 'deeptutor:classroom-invitation'

export default function JoinClassroom() {
  const { t } = useTranslation()
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [joined, setJoined] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    const incoming = window.location.hash.slice(1)
    if (incoming && browserStorage.writeRaw('session', inviteKey, incoming)) {
      window.history.replaceState(null, '', window.location.pathname)
    }
    setToken(incoming || browserStorage.readRaw('session', inviteKey) || '')
  }, [])
  async function join() {
    setBusy(true)
    setError('')
    try {
      await requestJson('/api/team-workspaces/join', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token }),
      })
      window.history.replaceState(null, '', window.location.pathname)
      browserStorage.removeRaw('session', inviteKey)
      setToken('')
      setJoined(true)
    } catch (e) {
      setError(e instanceof Error ? e.message : t('Unable to join classroom'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <main className="mx-auto grid max-w-lg gap-4 p-8">
      <h1 className="text-xl font-semibold">{t('Classroom invitation')}</h1>
      {joined ? (
        <Link href="/settings/classrooms">{t('Open classrooms')}</Link>
      ) : token ? (
        <button disabled={busy} onClick={() => void join()}>
          {t('Accept invitation')}
        </button>
      ) : (
        <p>{t('Open the full invitation link from your instructor.')}</p>
      )}
      {error && <p role="alert">{error}</p>}
    </main>
  )
}
