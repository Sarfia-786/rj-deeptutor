import { expect, it, vi } from 'vitest'
import { upgradeEvent } from '@/features/billing/events'
import { TurnRuntimeClient } from '@/features/chat/transport/TurnRuntimeClient'

it.each(['plan_upgrade_required', 'quota_exceeded', 'subscription_failed'])(
  'reports the right upgrade prompt for %s',
  code => {
    let deliver = (_event: { data: unknown }) => {}
    const onEvent = vi.fn()
    const handler = vi.fn()
    const client = new TurnRuntimeClient({
      onEvent,
      socketFactory: () => ({
        readyState: 1, close: vi.fn(), send: vi.fn(),
        addEventListener(type, listener) {
          if (type === 'message') deliver = listener
        },
      }),
    })
    window.addEventListener(upgradeEvent, handler)
    try {
      client.connect()
      deliver({ data: JSON.stringify({
        type: 'protocol_error', protocol_version: '2.0', error_code: code,
        message: 'Rejected', retryable: false, session_id: 'study', turn_id: '',
      }) })
      expect(onEvent).toHaveBeenCalledWith(expect.objectContaining({ error_code: code }))
      if (code === 'subscription_failed') {
        expect(handler).not.toHaveBeenCalled()
      } else {
        expect(handler).toHaveBeenCalledTimes(1)
        expect(handler.mock.calls[0][0].detail).toBe(code)
      }
    } finally {
      client.stop()
      window.removeEventListener(upgradeEvent, handler)
    }
  }
)
