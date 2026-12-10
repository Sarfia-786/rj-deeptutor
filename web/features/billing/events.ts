export const usageChangedEvent = 'deeptutor:billing-usage-changed'
export const upgradeEvent = 'deeptutor:billing-upgrade'
export type UpgradeReason = 'plan_upgrade_required' | 'quota_exceeded'

export function upgradeReason(status: number, body: unknown): UpgradeReason | null {
  if (!body || typeof body !== 'object') return null
  const data = body as { code?: unknown; detail?: { code?: unknown } }
  const code = data.code ?? data.detail?.code
  if (status === 402 && code === 'plan_upgrade_required') return code
  if ((status === 402 || status === 429) && code === 'quota_exceeded') return code
  return null
}

export function notifyUpgrade(reason: UpgradeReason) {
  if (typeof window !== 'undefined')
    window.dispatchEvent(new CustomEvent(upgradeEvent, { detail: reason }))
}

// Older feature clients also use native fetch. Inspect a copy of same-origin API
// errors so their callers can consume the original response normally.
export function observeBillingResponses() {
  const original = window.fetch
  const wrapped: typeof fetch = async (input, init) => {
    const response = await original.call(window, input, init)
    if (response.status === 402 || response.status === 429) {
      const url = new URL(input instanceof Request ? input.url : input.toString(), location.href)
      if (url.origin === location.origin && url.pathname.startsWith('/api/')) {
        void response
          .clone()
          .json()
          .then(body => {
            const reason = upgradeReason(response.status, body)
            if (reason) notifyUpgrade(reason)
          })
          .catch(() => {})
      }
    }
    return response
  }
  window.fetch = wrapped
  return () => {
    if (window.fetch === wrapped) window.fetch = original
  }
}
