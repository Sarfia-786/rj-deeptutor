'use client'

import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useAuthStatus } from '@/hooks/useAuthStatus'
import { requestJson, requestVoid } from '@/shared/api/client'

type Provider = {
  provider: string
  model: string
  economy_model: string | null
  key_count: number
}
type Inventory = { supported: string[]; providers: Provider[] }
const endpoint = '/api/settings/byok'

export function PersonalProviders() {
  const auth = useAuthStatus()
  return auth.enabled && auth.authenticated ? <ProviderForm key={auth.userId} /> : null
}

function ProviderForm() {
  const { t } = useTranslation()
  const [inventory, setInventory] = useState<Inventory | null>(null)
  const [provider, setProvider] = useState('')
  const [model, setModel] = useState('')
  const [economy, setEconomy] = useState('')
  const [keys, setKeys] = useState([''])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, refresh] = useState(0)
  const loadError = t('Unable to load billing details.')
  const existing = inventory?.providers.find(row => row.provider === provider)

  function select(name: string, data: Inventory) {
    const current = data.providers.find(row => row.provider === name)
    setProvider(name)
    setModel(current?.model ?? '')
    setEconomy(current?.economy_model ?? '')
    setKeys([''])
    setError('')
  }

  useEffect(() => {
    const controller = new AbortController()
    requestJson<Inventory>(endpoint, { signal: controller.signal })
      .then(data => {
        if (controller.signal.aborted) return
        if (!Array.isArray(data?.providers) || !Array.isArray(data.supported) || !data.supported.length) {
          throw new Error(loadError)
        }
        setInventory(data)
        select(data.providers[0]?.provider ?? data.supported[0], data)
      })
      .catch(e => {
        if (!controller.signal.aborted) setError(e.message)
      })
    return () => controller.abort()
  }, [revision, loadError])

  async function save(remove: boolean) {
    setBusy(true)
    setError('')
    try {
      const path = endpoint + '/' + encodeURIComponent(provider)
      let providers = (inventory?.providers ?? []).filter(row => row.provider !== provider)
      if (remove) {
        await requestVoid(path, { method: 'DELETE' })
      } else {
        const submitted = keys.map(key => key.trim()).filter(Boolean)
        const row = await requestJson<Provider>(path, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            model: model.trim(),
            economy_model: economy.trim() || null,
            ...(submitted.length ? { keys: submitted } : {}),
          }),
        })
        providers = [...providers, row]
      }
      if (inventory) {
        const data = { ...inventory, providers }
        setInventory(data)
        select(provider, data)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : t('Unable to update personal provider'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="grid gap-3">
      <h3 className="font-semibold">{t('Personal model providers')}</h3>
      {inventory && (
        <form
          onSubmit={e => {
            e.preventDefault()
            void save(false)
          }}
        >
          <fieldset disabled={busy} className="grid gap-2">
            <label>
              {t('Provider')}{' '}
              <select value={provider} onChange={e => select(e.target.value, inventory)}>
                {inventory.supported.map(name => (
                  <option key={name}>{name}</option>
                ))}
              </select>
            </label>
            <label>
              {t('Primary chat model')}{' '}
              <input
                required
                maxLength={200}
                value={model}
                onChange={e => setModel(e.target.value)}
              />
            </label>
            <label>
              {t('Economy model for background tasks (Pro or Team)')}{' '}
              <input maxLength={200} value={economy} onChange={e => setEconomy(e.target.value)} />
            </label>
            {keys.map((key, i) => (
              <label key={i}>
                {t('API key')} {i + 1}{' '}
                <input
                  type="password"
                  autoComplete="new-password"
                  maxLength={4096}
                  value={key}
                  onChange={e =>
                    setKeys(keys.map((value, j) => (j === i ? e.target.value : value)))
                  }
                />
              </label>
            ))}
            <button
              type="button"
              disabled={keys.length >= 32}
              onClick={() => setKeys([...keys, ''])}
            >
              {t('Add another API key')}
            </button>
            {existing && (
              <p>
                {t('Saved keys')}: {existing.key_count}. {t('Leave blank to keep them.')}
              </p>
            )}
            <div className="flex gap-3">
              <button disabled={!model.trim() || (!keys.some(key => key.trim()) && !existing)}>
                {t('Save provider')}
              </button>
              {existing && (
                <button type="button" onClick={() => void save(true)}>
                  {t('Remove provider')}
                </button>
              )}
            </div>
          </fieldset>
        </form>
      )}
      {error && (
        <p role="alert">
          {error} {!inventory && <button onClick={() => refresh(n => n + 1)}>{t('Retry')}</button>}
        </p>
      )}
    </section>
  )
}
