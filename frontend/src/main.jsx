import { apiFetch } from './api'
import React, { useEffect, useRef, useState, useMemo } from 'react'
import { createRoot } from 'react-dom/client'
import { Package, Search, X, ChevronRight, ChevronLeft, PhoneMissed,
  MapPin, Banknote, CalendarClock, Ban, ListFilter, RefreshCw, MessagesSquare, Layers3, Radio } from 'lucide-react'
import { BrandCell, Empty, Loading, Status } from './Interface'
import { Analytics } from './Analytics'
import { Chat, statusLabels } from './Chat'
import { Workspace } from './Workspace'
import { Dashboard } from './Dashboard'
import './style.css'
import './auth.css'
import './analytics.css'
import './archive.css'
import './dialogs.css'
import './timeline.css'
import './workspace.css'
import './board.css'
import { StaffSession, Staff } from './Auth'
import { TimelineButton } from './Timeline'
import { Conversations } from './Archive'

const categories = [
  ['CUSTOMER_NOT_REACHABLE', 'Unreachable', PhoneMissed, '#ddae22'],
  ['ADDRESS_ISSUE', 'Address issue', MapPin, '#da83b4'],
  ['FUTURE_DELIVERY_REQUESTED', 'Later delivery', CalendarClock, '#82a4dc'],
  ['CUSTOMER_REFUSED', 'Refused', Ban, '#93a551'],
  ['COD_NOT_READY', 'Cash unavailable', Banknote, '#e78f62'],
]
const languages = { hi: 'Hindi', en: 'English', ta: 'Tamil', hinglish: 'Hinglish' }
const format = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata'
})
const time = value => format.format(new Date(value))
const count = value => value.toLocaleString('en-IN')
const pageSize = 10
const noCases = []
const delivery = {
  queued: 'Verifying', retry: 'Retrying', overdue: 'Overdue', opted_out: 'Opted out',
  active: 'Existing chat', closed: 'No longer open', review: 'Needs review', manual: 'Manual chat',
}
function firstContact(item) {
  const trace = item.outreach
  if (!trace) return ''
  if (trace.result !== 'sent') return delivery[trace.result]
  const seconds = Math.max(0, Math.round(trace.opened_at - Date.parse(item.attempted_at) / 1000))
  return 'Auto · ' + (seconds < 60 ? seconds + 's' : Math.floor(seconds / 60) + 'm ' + seconds % 60 + 's')
}

function Reason({ code }) {
  const [, label, Icon, color] = categories.find(([key]) => key === code) || ['', code, ListFilter, '#566378']
  return <span className="reason" style={{'--accent':color}}><Icon size={15}/>{label}</span>
}

function Details({ item, close, onStatus }) {
  const [chat, setChat] = useState(false)
  const dialog = useRef(null)
  useEffect(() => { dialog.current.showModal() }, [])
  const eligible = ['CUSTOMER_NOT_REACHABLE', 'FUTURE_DELIVERY_REQUESTED', 'ADDRESS_ISSUE', 'CUSTOMER_REFUSED'].includes(item.reason)
    || (item.reason === 'COD_NOT_READY' && (item.payment === 'COD' || item.chat_status))
  const waiting = item.outreach && !item.chat_status && item.outreach.result !== 'overdue'
  return <dialog ref={dialog} onClose={close} className={chat ? 'conversation' : 'case-detail'} aria-labelledby="case-title">
    {chat ? <Chat item={item} close={() => dialog.current.close()} onStatus={onStatus}/> : <>
    <div className="flex justify-between items-center">
      <div className="case-title"><i className="tile"><Package size={22}/></i><div><p>Shipment details</p><h2 id="case-title">{item.awb}</h2></div></div>
      <button aria-label="Close" onClick={() => dialog.current.close()}><X size={18}/></button>
    </div>
    <Reason code={item.reason}/>
    <dl>
      {Object.entries({
        'Report ID': item.ndr_id, Brand: item.brand, 'Attempt number': item.attempt,
        'Attempted (IST)': time(item.attempted_at),
        'Payment mode': item.chat_status === 'prepaid_pending' ? 'Prepaid · awaiting payment'
          : item.reason === 'COD_NOT_READY' && ['review', 'pending'].includes(item.chat_status) ? 'Unverified'
          : item.chat_status === 'prepaid' ? 'Prepaid · payment unverified' : item.payment,
        'Preferred language': languages[item.language] || item.language || 'Unknown',
        ...(item.outreach && {
          'Detected (IST)': time(item.outreach.detected_at * 1000),
          'First contact': firstContact(item),
          '30-minute target': item.outreach.opened_at
            ? (item.outreach.opened_at <= item.outreach.deadline ? 'Met' : 'Late')
            : time(item.outreach.deadline * 1000) + ' IST',
        }),
      }).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
    </dl>
    <TimelineButton awb={item.awb}/>
    {waiting ? <p>Automatic outreach · {firstContact(item)}</p> : eligible ? <button className="begin" onClick={() => setChat(true)}>
      <MessagesSquare size={17}/>{item.chat_status ? 'View conversation' : 'Start customer chat'}
    </button> : <p>This report is not eligible for an automated conversation.</p>}
    </>}
  </dialog>
}

function useChatStatus(cases, enabled) {
  const [updates, setUpdates] = useState(null)
  const [offline, setOffline] = useState(false)
  useEffect(() => {
    if (!enabled) return
    let active = true
    const refresh = async () => {
      try {
        const response = await apiFetch('/api/conversations')
        if (!response.ok) throw new Error()
        const current = await response.json()
        if (active) {
          setUpdates(previous => JSON.stringify(previous) === JSON.stringify(current) ? previous : current)
          setOffline(false)
        }
      } catch { if (active) setOffline(true) }
    }
    refresh()
    const timer = setInterval(refresh, 5000)
    return () => { active = false; clearInterval(timer) }
  }, [enabled])
  const change = (id,value) => setUpdates(prev => ({...prev,[id]:value}))
  const rows = useMemo(() => cases.map(item => updates?.[item.ndr_id] ?
    {...item, chat_status:updates[item.ndr_id]} : item),[cases,updates])
  return {rows,offline,change,statuses:updates}
}

function Queue({cases,desk,offline,open}) {
  const [query, setQuery] = useState('')
  const [reason, setReason] = useState('')
  const [page, setPage] = useState(0)
  const [deskOnly, setDeskOnly] = useState(desk)
  const [detectedOnly, setDetectedOnly] = useState(false)
  const status = item => item.chat_status
  const atDesk = item => ['escalated', 'human'].includes(status(item))
  const search = query.trim().toLowerCase()
  const filtered = cases.filter(item => (!deskOnly || atDesk(item)) && (!detectedOnly || item.outreach) && (!reason || reason === item.reason)
    && [item.awb, item.brand].some(value => value.toLowerCase().includes(search)))
  useEffect(() => {
    if (page && page * pageSize >= filtered.length) setPage(0)
  }, [page, filtered.length])
  const start = page * pageSize
  const end = Math.min(start + pageSize, filtered.length)
  function choose(code) {
    setReason(reason === code ? '' : code)
    setPage(0)
  }
  function changeScope(scope) {
    setDeskOnly(scope === 'desk')
    setDetectedOnly(scope === 'detected')
    setPage(0)
  }
  function clearFilters() {
    changeScope('all')
    setQuery('')
    setReason('')
  }
  return <>
    <section className="categories" aria-label="Filter by failure reason">
      {categories.map(([code, label, Icon, color]) => {
        const total = cases.filter(item => item.reason === code).length
        const share = Math.round(total / cases.length * 1000) / 10
        return <button key={code} style={{'--accent': color}} aria-pressed={reason === code}
          onClick={() => choose(code)}>
          <span className="metric-label"><i className="tile"><Icon size={18}/></i>{label}</span>
          <span className="category-total"><strong>{count(total)}</strong><small>{share}%</small></span>
          <span className="scale" aria-hidden="true"><i style={{width: share+'%'}}/></span>
        </button>
      })}
    </section>
    <section className="panel delivery-panel" aria-label="Delivery cases">
      <div className="toolbar">
        <div className="scope" role="group" aria-label="Case source">
          <button aria-pressed={!deskOnly && !detectedOnly} onClick={() => changeScope('all')}>
            <Layers3 size={15}/>All cases <span>{count(cases.length)}</span>
          </button>
          <button aria-pressed={detectedOnly} onClick={() => changeScope(detectedOnly ? 'all' : 'detected')}>
            <Radio size={15}/>Auto-detected <span>{count(cases.filter(item => item.outreach).length)}</span>
          </button>
          <button aria-pressed={deskOnly} onClick={() => changeScope(deskOnly ? 'all' : 'desk')}>
            <MessagesSquare size={15}/>Operations desk <span>{count(cases.filter(atDesk).length)}</span>
          </button>
        </div>
        <label className="search"><Search size={17}/>
          <input type="search" placeholder="Search by AWB or brand" aria-label="Search by AWB or brand"
            value={query} onChange={event => {setQuery(event.target.value); setPage(0)}}/>
        </label>
      </div>
      {offline && <p role="status" className="filter-summary">Chat updates paused</p>}
      {(query || reason || deskOnly || detectedOnly) && <div className="filter-summary">
        {reason && <Reason code={reason}/>}
        <span aria-live="polite">{count(filtered.length)} {filtered.length === 1 ? 'case' : 'cases'}</span>
        <button className="reset" onClick={clearFilters}>Clear filters <X size={14}/></button>
      </div>}
      <div className="overflow-x-auto">
        <table className="case-table">
          <thead><tr>{['Shipment / AWB', 'Brand', 'Failure reason', 'Attempt', 'Language', 'Last attempt (IST)', 'Chat', ''].map(text =>
            <th key={text}>{text}</th>)}</tr></thead>
          <tbody>{filtered.slice(start, end).map(item =>
            <tr key={item.ndr_id} onClick={() => open(item)}>
              <td><button>{item.awb}</button></td><td><BrandCell name={item.brand}/></td>
              <td><Reason code={item.reason}/></td><td><span className="phone-label">Attempt </span>#{item.attempt}</td>
              <td>{languages[item.language] || item.language || 'Unknown'}</td>
              <td>{time(item.attempted_at)}</td>
              <td>{(status(item) || !item.outreach) && <Status status={status(item)}>{statusLabels[status(item)]}</Status>}
                {item.outreach && <small className={'first-contact ' + item.outreach.result}>{firstContact(item)}</small>}</td>
              <td><ChevronRight size={16}/></td>
            </tr>)}</tbody>
        </table>
      </div>
      {!filtered.length && (deskOnly && !search && !reason
        ? <Empty title="No cases at the operations desk"><p>Cases appear here when a chat needs human assistance.</p></Empty>
        : detectedOnly && !search && !reason
          ? <Empty title="No auto-detected cases"><p>New reports appear here when automatic outreach detects them.</p></Empty>
          : <Empty title="No matching cases"><p>Try a different AWB or clear the filters.</p></Empty>)}
      <footer className="flex items-center justify-between">
        <span>{filtered.length ? count(start + 1) : 0}–{count(end)} of {count(filtered.length)}</span>
        <div className="flex gap-2">
          <button aria-label="Previous page" disabled={!page} onClick={() => setPage(page - 1)}><ChevronLeft size={17}/></button>
          <button aria-label="Next page" disabled={end >= filtered.length} onClick={() => setPage(page + 1)}><ChevronRight size={17}/></button>
        </div>
      </footer>
    </section>

  </>
}

function App({user, account, openSecurity}) {
  const [page, setPage] = useState(location.hash || '#dashboard')
  const [selected, setSelected] = useState(null)
  const [date,setDate] = useState('')
  const [activityScope,setActivityScope] = useState('All')
  const [prefs,setPrefs] = useState({sunday:false,clock12:false})
  const board = page === '#dashboard' || page === '#calendar'
  const queue = page === '#queue' || page === '#desk'
  useEffect(() => { window.scrollTo(0, 0) }, [page])
  const canAnalyze = user.permissions.includes('analytics')
  const canManage = user.permissions.includes('users')
  const analytics = canAnalyze && page === '#analytics'
  const staff = canManage && page === '#staff'
  const conversations = page === '#conversations'
  useEffect(() => {
    const change = () => {setSelected(null); setPage(location.hash || '#dashboard')}
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])
  useEffect(() => {
    if (!staff && !analytics && !conversations && !queue && !board) location.replace('#dashboard')
  }, [page, staff, analytics, conversations, queue, board])
  useEffect(() => {
    const name = board ? (page === '#calendar' ? 'Calendar' : 'Dashboard') : staff ? 'Staff' : analytics ? 'Analytics' : conversations ? 'Conversations' : 'Failed deliveries'
    document.title = name + ' · NDR Rescue'
  }, [staff, analytics, conversations, board, page])

  const [data, setData] = useState(null)
  const [error, setError] = useState(false)
  const [loading, setLoading] = useState(false)
  const [monitor, setMonitor] = useState(null)

  async function load() {
    setLoading(true)
    setError(false)
    try {
      const response = await apiFetch('/api/cases')
      if (!response.ok) throw new Error()
      setData(await response.json())
      return true
    } catch {
      setError(true)
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => {
    let active = true
    let version
    const refresh = async () => {
      try {
        const response = await apiFetch('/api/outreach')
        if (!response.ok) throw new Error()
        const next = await response.json()
        if (!active) return
        setMonitor(next)
        const key = JSON.stringify([next.snapshot, next.counts])
        if (version !== key && await load()) version = key
      } catch {
        if (active) {
          setMonitor({error: 'Cannot check the NDR feed'})
          if (!version) await load()
        }
      }
    }
    refresh()
    const timer = setInterval(refresh, 5000)
    return () => { active = false; clearInterval(timer) }
  }, [])

  const {rows,offline,change,statuses} = useChatStatus(data?.cases || noCases, board || queue)
  const current = selected && (rows.find(r => r.ndr_id === selected.ndr_id) || selected)
  return <Workspace page={page} user={user} account={account}>
    {board ? <>
      {error && <p role="alert">Cannot refresh deliveries. Check the operations API.</p>}
      {data ? <Dashboard cases={rows} statuses={statuses} categories={categories} user={user} monitor={monitor}
        reload={load} loading={loading} open={setSelected} calendar={page === '#calendar'}
        date={date} setDate={setDate} activityScope={activityScope} setActivityScope={setActivityScope}
        prefs={prefs} setPrefs={setPrefs} offline={offline}/> :
        error ? <button className="reload" onClick={load}>Retry</button> : <Loading>Loading dashboard…</Loading>}
    </> : staff ? <Staff user={user} openSecurity={openSecurity}/> : conversations ? <Conversations/> : analytics ? <Analytics categories={categories}/> : <main className="wrap deliveries">
      <div className="heading">
        <div><div className="page-title"><h1>Failed deliveries</h1>
          {monitor && <div className={'feed-health ' + (monitor.error || !monitor.enabled ? 'paused' : '')}>
            {monitor.error || (!monitor.enabled ? 'Automatic outreach paused' : monitor.checked_at
              ? 'Monitoring TMS'
              : 'Checking TMS…')}
            {monitor.counts?.overdue > 0 && <strong> · {monitor.counts.overdue} overdue</strong>}
          </div>}
          </div>
          <p>{data?.updated_at ? 'Last import ' + time(data.updated_at) + ' IST' : 'Local operations queue'}
            {monitor?.checked_at && <> · Last check {time(monitor.checked_at * 1000)} IST</>}</p>
        </div>
        <div className="heading-actions">
          <TimelineButton/>
          <button className="reload primary" disabled={loading} onClick={load}>
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''}/> Reload snapshot
          </button>
        </div>
      </div>
      {error && <p role="alert">Cannot reach the API. Start FastAPI on port 8000 and reload the snapshot.</p>}
      {loading && !data && <Loading>Loading cases…</Loading>}
      {data && (data.cases.length ? <Queue key={page} cases={rows} offline={offline} desk={page === '#desk'} open={setSelected}/> :
        <div className="panel"><Empty icon={Package} title={data.updated_at ? 'No open cases' : 'No snapshot yet'}>
          {!data.updated_at && <p>Run <code>uv run python -m app.sync</code> in backend, then reload the snapshot.</p>}
        </Empty></div>)}
    </main>}
    {current && <Details item={current} close={() => setSelected(null)}
      onStatus={value => change(current.ndr_id, value)}/>}
  </Workspace>
}

createRoot(document.getElementById('root')).render(<StaffSession dashboard={App}/>)
