'use client'

import { usePathname } from 'next/navigation'
import { isPublicStudyPage } from '@/lib/proxy-policy'
import UpgradeDialog from '@/features/billing/UpgradeDialog'
import ToastViewport from '@/components/common/ToastViewport'
import MotionProvider from '@/components/common/MotionProvider'
import SettingsReturnTracker from '@/components/settings/SettingsReturnTracker'
import { WorkspaceNavigation } from '@/components/workspaces/WorkspaceNavigation'
import { AppShellProvider } from '@/context/AppShellContext'
import { I18nClientBridge } from '@/i18n/I18nClientBridge'

export function AppFrame({ children }: { children: React.ReactNode }) {
  const pathname = usePathname()
  if (isPublicStudyPage(pathname)) return children
  return (
    <AppShellProvider>
      <SettingsReturnTracker />
      <WorkspaceNavigation />
      <MotionProvider>
        <I18nClientBridge>{children}</I18nClientBridge>
      </MotionProvider>
      <UpgradeDialog />
      <ToastViewport />
    </AppShellProvider>
  )
}
