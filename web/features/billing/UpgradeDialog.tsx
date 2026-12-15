'use client'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Modal from '@/components/common/Modal'
import BillingPanel from './BillingPanel'
import { observeBillingResponses, upgradeEvent, type UpgradeReason } from './events'

export default function UpgradeDialog() {
  const { t } = useTranslation()
  const [reason, setReason] = useState<UpgradeReason | null>(null)
  const close = useCallback(() => setReason(null), [])
  useEffect(() => {
    const handle = (e: Event) => setReason((e as CustomEvent<UpgradeReason>).detail)
    const restore = observeBillingResponses()
    window.addEventListener(upgradeEvent, handle)
    return () => {
      restore()
      window.removeEventListener(upgradeEvent, handle)
    }
  }, [])
  return (
    <Modal
      isOpen={reason !== null}
      onClose={close}
      width="lg"
      title={t(reason === 'quota_exceeded' ? 'Plan limit reached' : 'Upgrade your plan')}
    >
      {reason && <BillingPanel />}
    </Modal>
  )
}
