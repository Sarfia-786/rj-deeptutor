'use client'

import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { requestJson, requestVoid } from '@/shared/api/client'

type Role = 'owner' | 'instructor' | 'member'
type Room = { id: string; name: string; role: Role }
type Detail = Room & {
  viewer: string
  members: { account: string; role: Role }[]
  invites: { id: string; role: Role }[]
  shares: { id: string; name: string; publisher: string }[]
  seats_used: number
  seat_limit: number
}
const root = '/api/team-workspaces'
const inputStyle = 'rounded-md border border-border bg-card px-2 py-1'
function json(method: string, data: unknown) {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }
}

function SharedDocuments({ base }: { base: string }) {
  const { t } = useTranslation()
  const [files, setFiles] = useState<string[] | null>(null)
  const [error, setError] = useState('')
  return (
    <div>
      <button
        onClick={async () => {
          try {
            setFiles(await requestJson<string[]>(base + '/documents'))
            setError('')
          } catch (e) {
            setError(e instanceof Error ? e.message : t('Unable to load documents'))
          }
        }}
      >
        {t('View documents')}
      </button>
      {files &&
        (files.length ? (
          <ul>
            {files.map(name => (
              <li key={name}>
                <a className="underline" href={base + '/file?name=' + encodeURIComponent(name)}>
                  {name}
                </a>
              </li>
            ))}
          </ul>
        ) : (
          <p>{t('No documents')}</p>
        ))}
      {error && <p role="alert">{error}</p>}
    </div>
  )
}

export default function ClassroomsPanel() {
  const { t } = useTranslation()
  const [rooms, setRooms] = useState<Room[]>([])
  const [selected, select] = useState('')
  const [room, setRoom] = useState<Detail | null>(null)
  const [name, setName] = useState('')
  const [kb, setKB] = useState('')
  const [role, setRole] = useState('member')
  const [link, setLink] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [rev, refresh] = useState(0)
  const base = root + '/' + selected
  useEffect(() => {
    const controller = new AbortController()
    requestJson<Room[]>(root, { signal: controller.signal })
      .then(rows => {
        if (!controller.signal.aborted) {
          setRooms(rows)
          select(id => (rows.some(r => r.id === id) ? id : (rows[0]?.id ?? '')))
        }
      })
      .catch(e => {
        if (!controller.signal.aborted) setError(e.message)
      })
    return () => controller.abort()
  }, [rev])
  useEffect(() => {
    const controller = new AbortController()
    setRoom(null)
    if (selected)
      requestJson<Detail>(base, { signal: controller.signal })
        .then(data => {
          if (!controller.signal.aborted) setRoom(data)
        })
        .catch(e => {
          if (!controller.signal.aborted) setError(e.message)
        })
    return () => controller.abort()
  }, [base, selected, rev])
  useEffect(() => {
    setLink('')
    setKB('')
    setRole('member')
  }, [selected])
  async function act(task: () => Promise<void>) {
    setBusy(true)
    setError('')
    try {
      await task()
      refresh(n => n + 1)
    } catch (e) {
      setError(e instanceof Error ? e.message : t('Unable to update classroom'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="grid gap-5">
      <h2 className="text-xl font-semibold">{t('Classrooms')}</h2>
      <form
        onSubmit={e => {
          e.preventDefault()
          void act(async () => {
            const created = await requestJson<Room>(root, json('POST', { name }))
            setName('')
            select(created.id)
          })
        }}
        className="flex flex-wrap gap-2"
      >
        <input
          className={inputStyle}
          aria-label={t('New classroom name')}
          placeholder={t('New classroom name')}
          value={name}
          maxLength={160}
          onChange={e => setName(e.target.value)}
        />
        <button disabled={busy || !name.trim()}>{t('Create classroom')}</button>
      </form>
      {rooms.length > 0 && (
        <select
          className={inputStyle}
          aria-label={t('Classroom')}
          value={selected}
          onChange={e => select(e.target.value)}
        >
          {rooms.map(r => (
            <option key={r.id} value={r.id}>
              {r.name}
            </option>
          ))}
        </select>
      )}
      {room && (
        <div className="grid gap-4">
          <p>
            {t('Seats used')}{' '}
            <strong>
              {room.seats_used} / {room.seat_limit}
            </strong>
          </p>
          {room.role === 'owner' && (
            <form
              key={room.name}
              className="flex flex-wrap gap-2"
              onSubmit={e => {
                e.preventDefault()
                const value = new FormData(e.currentTarget).get('name')
                void act(() => requestVoid(base, json('PATCH', { name: value })))
              }}
            >
              <input
                name="name"
                defaultValue={room.name}
                className={inputStyle}
                aria-label={t('Classroom name')}
                required
                maxLength={160}
              />
              <button disabled={busy}>{t('Rename classroom')}</button>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  if (window.confirm(t('Delete this classroom and revoke access for all members?')))
                    void act(async () => {
                      await requestVoid(base, { method: 'DELETE' })
                      select('')
                    })
                }}
              >
                {t('Delete classroom')}
              </button>
            </form>
          )}
          <h3 className="font-semibold">{t('Members')}</h3>
          <ul>
            {room.members.map(m => (
              <li key={m.account}>
                {m.account} · {t(m.role)}
                {room.role === 'owner' && m.role !== 'owner' && (
                  <button
                    className="ml-3 underline"
                    disabled={busy}
                    onClick={() =>
                      void act(() =>
                        requestVoid(
                          base + '/members/' + encodeURIComponent(m.account),
                          json('PATCH', { role: m.role === 'member' ? 'instructor' : 'member' })
                        )
                      )
                    }
                  >
                    {m.role === 'member' ? t('Make instructor') : t('Make member')}
                  </button>
                )}
                {m.role !== 'owner' &&
                  (m.account === room.viewer ||
                    room.role === 'owner' ||
                    (room.role === 'instructor' && m.role === 'member')) && (
                    <button
                      className="ml-3 underline"
                      disabled={busy}
                      onClick={() => {
                        if (window.confirm(t('Remove this membership?')))
                          void act(async () => {
                            await requestVoid(base + '/members/' + encodeURIComponent(m.account), {
                              method: 'DELETE',
                            })
                            if (m.account === room.viewer) select('')
                          })
                      }}
                    >
                      {m.account === room.viewer ? t('Leave classroom') : t('Remove member')}
                    </button>
                  )}
              </li>
            ))}
          </ul>
          {room.role !== 'member' && (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label={t('Invitation role')}
                  className={inputStyle}
                  value={role}
                  onChange={e => setRole(e.target.value)}
                >
                  <option value="member">{t('Member')}</option>
                  {room.role === 'owner' && <option value="instructor">{t('Instructor')}</option>}
                </select>
                <button
                  disabled={busy}
                  onClick={() =>
                    void act(async () => {
                      const result = await requestJson<{ invite_url: string }>(
                        base + '/invites',
                        json('POST', { role })
                      )
                      setLink(new URL(result.invite_url, location.origin).href)
                    })
                  }
                >
                  {t('Create invitation')}
                </button>
              </div>
              {link && (
                <label>
                  {t('Copy invitation link')}{' '}
                  <input
                    readOnly
                    className={inputStyle}
                    value={link}
                    onFocus={e => e.target.select()}
                  />
                </label>
              )}
              <ul>
                {room.invites
                  .filter(i => room.role === 'owner' || i.role === 'member')
                  .map(i => (
                    <li key={i.id}>
                      {t(i.role)} · {i.id.slice(0, 8)}{' '}
                      <button
                        disabled={busy}
                        onClick={() =>
                          void act(async () => {
                            await requestVoid(base + '/invites/' + i.id, { method: 'DELETE' })
                            setLink('')
                          })
                        }
                      >
                        {t('Revoke invitation')}
                      </button>
                    </li>
                  ))}
              </ul>
            </>
          )}
          <h3 className="font-semibold">{t('Shared knowledge bases')}</h3>
          {room.role !== 'member' && (
            <form
              className="flex flex-wrap gap-2"
              onSubmit={e => {
                e.preventDefault()
                void act(async () => {
                  await requestJson(base + '/shares', json('POST', { name: kb }))
                  setKB('')
                })
              }}
            >
              <input
                className={inputStyle}
                value={kb}
                onChange={e => setKB(e.target.value)}
                aria-label={t('Knowledge base name')}
                placeholder={t('Knowledge base name')}
              />
              <button disabled={busy || !kb.trim()}>{t('Share read-only')}</button>
            </form>
          )}
          <ul>
            {room.shares.map(s => (
              <li key={s.id}>
                <strong>{s.name}</strong>
                {(room.role === 'owner' || s.publisher === room.viewer) && (
                  <button
                    className="ml-2 underline"
                    disabled={busy}
                    onClick={() =>
                      void act(() => requestVoid(base + '/shares/' + s.id, { method: 'DELETE' }))
                    }
                  >
                    {t('Stop sharing')}
                  </button>
                )}
                <SharedDocuments base={base + '/shares/' + s.id} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  )
}
