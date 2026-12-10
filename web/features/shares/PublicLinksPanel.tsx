'use client'

import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { requestJson, requestVoid } from '@/shared/api/client'
import type { Share } from './types'

export default function PublicLinksPanel() {
  const { t } = useTranslation()
  const [shares, setShares] = useState<Share[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    requestJson<Share[]>('/api/share-links', { signal: controller.signal })
      .then(rows => {
        if (!controller.signal.aborted) setShares(rows)
      })
      .catch(e => {
        if (!controller.signal.aborted) setError(e.message)
      })
    return () => controller.abort()
  }, [])
  async function revoke(token: string) {
    try {
      await requestVoid('/api/share-links/' + token, { method: 'DELETE' })
      setShares(rows => rows?.filter(row => row.token !== token) ?? [])
      setError('')
    } catch (e) {
      setError(e instanceof Error ? e.message : t('Unable to revoke public link'))
    }
  }
  return (
    <section>
      <h2 className="mb-4 text-xl font-semibold">{t('Public study links')}</h2>
      {shares?.length === 0 && <p>{t('You have no public study links.')}</p>}
      <ul className="grid gap-3">
        {shares?.map(s => (
          <li key={s.token} className="flex flex-wrap justify-between gap-3">
            <a className="underline" href={'/share/' + s.token}>
              {s.title}
            </a>
            <button onClick={() => void revoke(s.token)}>{t('Revoke link')}</button>
          </li>
        ))}
      </ul>
      {error && <p role="alert">{error}</p>}
    </section>
  )
}
