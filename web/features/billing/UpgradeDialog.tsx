'use client'
import dynamic from 'next/dynamic'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { observeBillingResponses, upgradeEvent, type UpgradeReason } from './events'

const Modal = dynamic(() => import('@/components/common/Modal'))
const BillingPanel = dynamic(() => import('./BillingPanel'))

export default function UpgradeDialog() {
  const { t } = useTranslation()
  // Keep listening immediately. Load the dialog on first use and leave it
  // mounted when closed so the modal can restore keyboard focus.
  const [reason, setReason] = useState<UpgradeReason | null>()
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
  if (reason === undefined) return null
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
