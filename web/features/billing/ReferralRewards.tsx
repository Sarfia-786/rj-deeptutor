'use client'

import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useAuthStatus } from '@/hooks/useAuthStatus'
import { requestJson } from '@/shared/api/client'
import { usageChangedEvent } from './events'

type Receipt = { reward_turns: number; reset_at: string }
type Summary = {
  code: string
  reward_turns: number
  successful_referrals: number
  can_redeem: boolean
  redemption: Receipt | null
}
const endpoint = '/api/billing/referral'

export function ReferralRewards() {
  const auth = useAuthStatus()
  return auth.enabled && auth.authenticated ? <ReferralForm key={auth.userId} /> : null
}

function ReferralForm() {
  const { t, i18n } = useTranslation()
  const [summary, setSummary] = useState<Summary | null>(null)
  const [code, setCode] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, refresh] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    requestJson<Summary>(endpoint, { signal: controller.signal })
      .then(data => {
        if (!controller.signal.aborted) {
          setSummary(data)
          setError('')
        }
      })
      .catch(e => {
        if (!controller.signal.aborted) setError(e.message)
      })
    return () => controller.abort()
  }, [revision])
  useEffect(() => {
    const onFocus = () => refresh(n => n + 1)
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [])

  async function redeem() {
    setBusy(true)
    setError('')
    try {
      const receipt = await requestJson<Receipt>(endpoint + '/redeem', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: code.trim() }),
      })
      setSummary(s => s && { ...s, can_redeem: false, redemption: receipt })
      setCode('')
      window.dispatchEvent(new Event(usageChangedEvent))
      refresh(n => n + 1)
    } catch (e) {
      setError(e instanceof Error ? e.message : t('Unable to redeem referral code'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="grid gap-3">
      <h3 className="font-semibold">{t('Referral rewards')}</h3>
      {summary && (
        <>
          <p>
            {t(
              'Share your code with a new learner. When they redeem it, both accounts receive {{count}} extra tutor turns until midnight UTC.',
              { count: summary.reward_turns }
            )}
          </p>
          <label>
            {t('Your referral code')}{' '}
            <input
              className="rounded-md border border-border bg-card px-2 py-1 font-mono"
              readOnly
              value={summary.code}
              onFocus={e => e.target.select()}
            />
          </label>
          <p>
            {t('Successful referrals')}: {summary.successful_referrals}
          </p>
          {summary.can_redeem && (
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={e => {
                e.preventDefault()
                void redeem()
              }}
            >
              <label>
                {t('Referral code from a friend')}{' '}
                <input
                  className="rounded-md border border-border bg-card px-2 py-1"
                  maxLength={64}
                  value={code}
                  onChange={e => setCode(e.target.value)}
                />
              </label>
              <button
                className="rounded-md border border-border px-3 py-1"
                disabled={!code.trim() || busy}
              >
                {t('Redeem code')}
              </button>
            </form>
          )}
          {summary.redemption && (
            <p role="status">
              {t(
                'Referral redeemed. Your {{count}} extra tutor turns were awarded for the period ending {{end}}.',
                {
                  count: summary.redemption.reward_turns,
                  end: new Date(summary.redemption.reset_at).toLocaleString(i18n.language),
                }
              )}
            </p>
          )}
        </>
      )}
      {error && (
        <p role="alert">
          {error}{' '}
          <button className="underline" onClick={() => refresh(n => n + 1)}>
            {t('Retry')}
          </button>
        </p>
      )}
    </section>
  )
}
