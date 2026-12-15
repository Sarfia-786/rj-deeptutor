'use client'

import { PublishStudyLink } from "@/features/shares/PublishStudyLink"
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { requestBlob } from '@/shared/api/client'

const formats = {
  csv: 'Anki CSV',
  tsv: 'Anki TSV',
  apkg: 'Anki deck',
  docx: 'Word document',
  pdf: 'PDF study guide',
}
type Format = keyof typeof formats
type Source = 'notebooks' | 'question-banks' | 'mastery-paths'

export function StudyExport({
  source,
  sourceId,
  title,
}: {
  source: Source
  sourceId: string
  title: string
}) {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function download(format: Format) {
    setBusy(true)
    setError('')
    try {
      const data = await requestBlob(
        `/api/exports/${source}/${encodeURIComponent(sourceId)}?format=${format}`
      )
      const url = URL.createObjectURL(data)
      const a = document.createElement('a')
      a.href = url
      a.download = (title || 'Study guide').replace(/[/\\:*?"<>|]/g, '-') + '.' + format
      a.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t('Unable to export study guide'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div>
      <select
        aria-label={t('Export study material')}
        disabled={busy}
        value=""
        onChange={e => void download(e.target.value as Format)}
        className="rounded-md border border-border bg-card px-2 py-1 text-sm"
      >
        <option value="" disabled>
          {busy ? t('Exporting…') : t('Export study material')}
        </option>
        {Object.entries(formats).map(([id, label]) => (
          <option value={id} key={id}>
            {t(label)}
          </option>
        ))}
      </select>
      <PublishStudyLink key={source + ":" + sourceId} source={source} sourceId={sourceId} />
      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}
    </div>
  )
}
