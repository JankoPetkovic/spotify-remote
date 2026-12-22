import { useCallback, useEffect, useRef, useState } from 'react'

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  if (!res.ok) {
    let detail = res.statusText
    try { detail = (await res.json()).detail ?? detail } catch { }
    const err = new Error(detail)
    err.status = res.status
    throw err
  }
  return res.json()
}

function uptime(startedAt) {
  const s = Math.floor(Date.now() / 1000 - startedAt)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  return h > 0 ? `${h}h ${m}min` : `${m}min`
}

const MODES = {
  normal:  { icon: '➡',  label: 'Po redu' },
  shuffle: { icon: '🔀', label: 'Nasumično' },
  reverse: { icon: '⏪', label: 'Od najnovije' },
}
const NEXT_MODE = { normal: 'shuffle', shuffle: 'reverse', reverse: 'normal' }

function NowPlaying({ now }) {
  return (
    <section className="card">
      <h2>Trenutno svira</h2>
      <div className="np">
        <div className={`np-state ${now.playing ? 'playing' : 'paused'}`}>
          {now.playing ? '▶' : '⏸'}
        </div>
        <div className="np-meta">
          <div className="np-title">{now.title}</div>
          <div className="np-artist">{now.artist}</div>
        </div>
        <div className="np-volume">
          <div className="vol-bar"><div style={{ width: `${now.volume}%` }} /></div>
          <span>{now.volume}%</span>
        </div>
      </div>
    </section>
  )
}

function Playlists({ playlists, refresh, notify }) {
  const [link, setLink] = useState('')
  const [busy, setBusy] = useState(false)
  const [needName, setNeedName] = useState(false)
  const [manualName, setManualName] = useState('')

  const add = async (e) => {
    e.preventDefault()
    if (!link.trim()) return
    if (needName && !manualName.trim()) { notify('Unesi naziv plejliste', true); return }
    setBusy(true)
    try {
      const body = needName ? { link, name: manualName } : { link }
      const r = await api('/playlists', { method: 'POST', body: JSON.stringify(body) })
      notify(`Dodato: ${r.name}`)
      setLink('')
      setNeedName(false)
      setManualName('')
      refresh()
    } catch (err) {
      if (err.status === 422) {
        setNeedName(true)
        notify(err.message, true)
      } else {
        notify(err.message, true)
      }
    } finally { setBusy(false) }
  }

  const remove = async (i, name) => {
    if (!confirm(`Obrisati "${name}"?`)) return
    try {
      await api(`/playlists/${i}`, { method: 'DELETE' })
      refresh()
    } catch (err) { notify(err.message, true) }
  }

  const move = async (i, dir) => {
    const order = playlists.map((_, idx) => idx)
    const j = i + dir
    if (j < 0 || j >= order.length) return
    ;[order[i], order[j]] = [order[j], order[i]]
    try {
      await api('/playlists/reorder', { method: 'POST', body: JSON.stringify({ order }) })
      refresh()
    } catch (err) { notify(err.message, true) }
  }

  return (
    <section className="card">
      <h2>Plejliste <span className="count">{playlists.length}</span></h2>
      <p className="hint">Redosled ovde = redosled u meniju na uređaju.</p>
      <ul className="list">
        {playlists.map((p, i) => (
          <li key={p.uri}>
            <span className="name">{p.name}</span>
            <span className="actions">
              <button onClick={() => move(i, -1)} disabled={i === 0} title="Gore">↑</button>
              <button onClick={() => move(i, +1)} disabled={i === playlists.length - 1} title="Dole">↓</button>
              <button className="danger" onClick={() => remove(i, p.name)} title="Obriši">✕</button>
            </span>
          </li>
        ))}
        {playlists.length === 0 && <li className="empty">Nema plejlisti — nalepi link ispod.</li>}
      </ul>
      <form onSubmit={add} className="learn-form">
        <div className="row">
          <input
            value={link}
            onChange={(e) => { setLink(e.target.value); setNeedName(false) }}
            placeholder="https://open.spotify.com/playlist/..."
          />
          <button type="submit" disabled={busy}>{busy ? '...' : 'Dodaj'}</button>
        </div>
        {needName && (
          <div className="row">
            <input
              value={manualName}
              onChange={(e) => setManualName(e.target.value)}
              placeholder="Naziv plejliste (npr. This is Blondie)"
              autoFocus
            />
          </div>
        )}
      </form>
    </section>
  )
}

function Cards({ cards, playlists, learn, learnRemaining, lastScanned, refresh, notify }) {
  const [selUri, setSelUri] = useState('')
  const [link, setLink] = useState('')
  const [mode, setMode] = useState('normal')
  const [busy, setBusy] = useState(false)
  const learnStartRef = useRef(0)

  const scannedUid =
    learn && lastScanned && lastScanned.ts * 1000 >= learnStartRef.current
      ? lastScanned.uid : null

  const startLearn = async () => {
    try {
      learnStartRef.current = Date.now()
      await api('/cards/learn', { method: 'POST' })
      refresh()
    } catch (err) { notify(err.message, true) }
  }

  const saveCard = async (e) => {
    e.preventDefault()
    if (!scannedUid) return
    if (!selUri && !link.trim()) { notify('Izaberi plejlistu ili nalepi link', true); return }
    setBusy(true)
    try {
      const body = selUri
        ? { uid: scannedUid, uri: selUri, mode }
        : { uid: scannedUid, link, mode }
      const r = await api('/cards', { method: 'POST', body: JSON.stringify(body) })
      notify(`Kartica ${r.uid} → ${r.name}`)
      setSelUri('')
      setLink('')
      setMode('normal')
      refresh()
    } catch (err) { notify(err.message, true) }
    finally { setBusy(false) }
  }

  const remove = async (uid, name) => {
    if (!confirm(`Obrisati karticu za "${name}"?`)) return
    try {
      await api(`/cards/${uid}`, { method: 'DELETE' })
      refresh()
    } catch (err) { notify(err.message, true) }
  }

  const toggleMode = async (uid, current) => {
    const next = NEXT_MODE[current] ?? 'normal'
    try {
      await api(`/cards/${uid}`, { method: 'PATCH', body: JSON.stringify({ mode: next }) })
      notify(`${MODES[next].label} ${MODES[next].icon}`)
      refresh()
    } catch (err) { notify(err.message, true) }
  }

  const entries = Object.entries(cards)

  return (
    <section className="card">
      <h2>RFID kartice <span className="count">{entries.length}</span></h2>
      <ul className="list">
        {entries.map(([uid, c]) => {
          const m = MODES[c.mode] ?? MODES.normal
          return (
            <li key={uid}>
              <span className="name">{c.name} <span className="uid">{uid}</span></span>
              <span className="actions">
                <button
                  onClick={() => toggleMode(uid, c.mode ?? 'normal')}
                  title={`${m.label} — klikni za sledeći režim`}
                >
                  {m.icon}
                </button>
                <button className="danger" onClick={() => remove(uid, c.name)} title="Obriši">✕</button>
              </span>
            </li>
          )
        })}
        {entries.length === 0 && <li className="empty">Nema mapiranih kartica.</li>}
      </ul>

      {!learn && (
        <button onClick={startLearn}>Dodaj karticu</button>
      )}
      {learn && !scannedUid && (
        <div className="learn-wait">
          <span className="pulse" /> Prisloni karticu na čitač... ({learnRemaining}s)
        </div>
      )}
      {learn && scannedUid && (
        <form onSubmit={saveCard} className="learn-form">
          <div>Skenirano: <b className="uid">{scannedUid}</b></div>
          <select value={selUri} onChange={(e) => setSelUri(e.target.value)}>
            <option value="">— izaberi dodatu plejlistu —</option>
            {playlists.map((p) => (
              <option key={p.uri} value={p.uri}>{p.name}</option>
            ))}
          </select>
          {!selUri && (
            <input
              value={link}
              onChange={(e) => setLink(e.target.value)}
              placeholder="...ili nalepi Spotify link (pesma/album)"
            />
          )}
          <label className="mode-pick">
            Redosled puštanja:
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              {Object.entries(MODES).map(([k, v]) => (
                <option key={k} value={k}>{v.label} {v.icon}</option>
              ))}
            </select>
          </label>
          <div className="row">
            <button type="submit" disabled={busy}>{busy ? '...' : 'Sačuvaj karticu'}</button>
          </div>
        </form>
      )}
    </section>
  )
}

function TopList({ title, items, render }) {
  return (
    <div className="top-list">
      <h3>{title}</h3>
      {items.length === 0 && <div className="empty-small">još nema podataka</div>}
      <ol>
        {items.map((it, i) => (
          <li key={i}>
            <span className="top-name">{render(it)}</span>
            <span className="top-count">{it.count}</span>
          </li>
        ))}
      </ol>
    </div>
  )
}

function Stats({ live }) {
  const [db, setDb] = useState(null)

  useEffect(() => {
    let alive = true
    const load = async () => {
      try {
        const d = await api('/api/stats')
        if (alive) setDb(d)
      } catch { }
    }
    load()
    const t = setInterval(load, 15000)
    return () => { alive = false; clearInterval(t) }
  }, [])

  return (
    <section className="card stats">
      <h2>Statistika</h2>
      <div className="stat-row">
        <div><b>{uptime(live.started_at)}</b><span>uptime</span></div>
        <div><b>{live.commands}</b><span>komandi</span></div>
        <div><b>{db ? db.totals.plays : '—'}</b><span>puštanja (ukupno)</span></div>
        <div><b>{db ? db.totals.unique_tracks : '—'}</b><span>različitih pesama</span></div>
      </div>
      {db && (
        <div className="top-grid">
          <TopList title="Top pesme" items={db.top_tracks}
                   render={(t) => <>{t.title} <span className="dim">— {t.artist}</span></>} />
          <TopList title="Top izvođači" items={db.top_artists} render={(a) => a.name} />
          <TopList title="Top žanrovi" items={db.top_genres} render={(g) => g.name} />
        </div>
      )}
    </section>
  )
}

export default function App() {
  const [state, setState] = useState(null)
  const [error, setError] = useState(null)
  const [toast, setToast] = useState(null)

  const refresh = useCallback(async () => {
    try {
      setState(await api('/api/state'))
      setError(null)
    } catch (err) {
      setError(err.message)
    }
  }, [])

  useEffect(() => {
    refresh()
    const t = setInterval(refresh, 2000)
    return () => clearInterval(t)
  }, [refresh])

  const notify = useCallback((msg, isError = false) => {
    setToast({ msg, isError })
    setTimeout(() => setToast(null), 3500)
  }, [])

  if (!state) {
    return <main className="loading">{error ? `Server nedostupan: ${error}` : 'Učitavanje...'}</main>
  }

  return (
    <main>
      <header>
        <h1>Spotify Daljinski</h1>
        {error && <span className="offline">veza prekinuta</span>}
      </header>
      <NowPlaying now={state.now} />
      <Playlists playlists={state.playlists} refresh={refresh} notify={notify} />
      <Cards
        cards={state.cards}
        playlists={state.playlists}
        learn={state.learn}
        learnRemaining={state.learn_remaining}
        lastScanned={state.last_scanned}
        refresh={refresh}
        notify={notify}
      />
      <Stats live={state.stats} />
      {toast && <div className={`toast ${toast.isError ? 'error' : ''}`}>{toast.msg}</div>}
    </main>
  )
}
