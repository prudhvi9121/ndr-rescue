import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { PackageOpen, Search, X, ChevronRight, ChevronLeft, Database, PhoneMissed,
  MapPin, Banknote, CalendarClock, Ban, ListFilter, RefreshCw } from 'lucide-react'
import '@fontsource-variable/inter'
import './style.css'

const categories = [
  ['CUSTOMER_NOT_REACHABLE', 'Unreachable', PhoneMissed, '#365fc6'],
  ['ADDRESS_ISSUE', 'Address issue', MapPin, '#ae570d'],
  ['FUTURE_DELIVERY_REQUESTED', 'Later delivery', CalendarClock, '#7152bd'],
  ['CUSTOMER_REFUSED', 'Refused', Ban, '#be4155'],
  ['COD_NOT_READY', 'Cash unavailable', Banknote, '#08786f'],
]
const languages = { hi: 'Hindi', en: 'English', ta: 'Tamil', hinglish: 'Hinglish' }
const format = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata'
})
const time = value => format.format(new Date(value))
const count = value => value.toLocaleString('en-IN')
const pageSize = 10

function Reason({ code }) {
  const [, label, Icon, color] = categories.find(([key]) => key === code) || ['', code, ListFilter, '#566378']
  return <span className="reason" style={{color}}><Icon size={15}/>{label}</span>
}

function Details({ item, close }) {
  const dialog = useRef(null)
  useEffect(() => { dialog.current.showModal() }, [])
  return <dialog ref={dialog} onClose={close} aria-labelledby="case-title">
    <div className="flex justify-between items-center">
      <h2 id="case-title">{item.awb}</h2>
      <button aria-label="Close" onClick={() => dialog.current.close()}><X size={18}/></button>
    </div>
    <Reason code={item.reason}/>
    <dl>
      {Object.entries({
        'Report ID': item.ndr_id, Brand: item.brand, 'Attempt number': item.attempt,
        'Attempted (IST)': time(item.attempted_at), Payment: item.payment,
        'Preferred language': languages[item.language] || item.language || 'Unknown',
      }).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
    </dl>
    <p>Read-only sandbox record</p>
  </dialog>
}

function Queue({cases}) {
  const [query, setQuery] = useState('')
  const [reason, setReason] = useState('')
  const [page, setPage] = useState(0)
  const [selected, setSelected] = useState(null)
  const search = query.trim().toLowerCase()
  const filtered = cases.filter(item => (!reason || reason === item.reason)
    && [item.awb, item.brand].some(value => value.toLowerCase().includes(search)))
  const start = page * pageSize
  const end = Math.min(start + pageSize, filtered.length)
  function choose(code) {
    setReason(reason === code ? '' : code)
    setPage(0)
  }
  return <>
    <section className="categories" aria-label="Filter by failure reason">
      {categories.map(([code, label, Icon, color]) => {
        const total = cases.filter(item => item.reason === code).length
        return <button key={code} style={{'--accent': color}} aria-pressed={reason === code}
          onClick={() => choose(code)}>
          <span className="flex gap-2 items-center"><Icon size={17}/>{label}</span>
          <strong>{count(total)}</strong>
          <small>{Math.round(total / cases.length * 1000) / 10}%</small>
        </button>
      })}
    </section>
    <section className="panel">
      <div className="toolbar flex flex-wrap items-center justify-between gap-3">
        <h2>Open cases <span>{count(filtered.length)}</span></h2>
        <div className="flex items-center gap-3 flex-wrap">
          {(query || reason) && <button className="reset" onClick={() => {setQuery(''); choose('')}}>Clear filters</button>}
          <label className="search"><Search size={17}/>
            <input type="search" placeholder="Search by AWB or brand" aria-label="Search by AWB or brand"
              value={query} onChange={event => {setQuery(event.target.value); setPage(0)}}/>
          </label>
        </div>
      </div>
      <div className="overflow-x-auto">
        <table>
          <thead><tr>{['Shipment / AWB', 'Brand', 'Failure reason', 'Attempt', 'Language', 'Last attempt (IST)', ''].map(text =>
            <th key={text}>{text}</th>)}</tr></thead>
          <tbody>{filtered.slice(start, end).map(item =>
            <tr key={item.ndr_id} onClick={() => setSelected(item)}>
              <td><button>{item.awb}</button></td><td>{item.brand}</td>
              <td><Reason code={item.reason}/></td><td>#{item.attempt}</td>
              <td>{languages[item.language] || item.language || 'Unknown'}</td>
              <td>{time(item.attempted_at)}</td><td><ChevronRight size={16}/></td>
            </tr>)}</tbody>
        </table>
      </div>
      {!filtered.length && <p className="p-8 text-center">No matching cases. Try a different AWB or clear the filters.</p>}
      <footer className="flex items-center justify-between">
        <span>{filtered.length ? count(start + 1) : 0}–{count(end)} of {count(filtered.length)}</span>
        <div className="flex gap-2">
          <button aria-label="Previous page" disabled={!page} onClick={() => setPage(page - 1)}><ChevronLeft size={17}/></button>
          <button aria-label="Next page" disabled={end >= filtered.length} onClick={() => setPage(page + 1)}><ChevronRight size={17}/></button>
        </div>
      </footer>
    </section>
    {selected && <Details item={selected} close={() => setSelected(null)}/>}
  </>
}

function App() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(false)
  const [loading, setLoading] = useState(false)

  async function load() {
    setLoading(true)
    setError(false)
    try {
      const response = await fetch('/api/cases')
      if (!response.ok) throw new Error()
      setData(await response.json())
    } catch {
      setError(true)
    } finally {
      setLoading(false)
    }
  }
  useEffect(() => { load() }, [])

  return <>
    <header><div className="wrap flex justify-between items-center">
      <div className="flex items-center gap-3"><div className="logo"><PackageOpen size={22}/></div>
        <b>NDR Rescue</b><span className="hidden sm:block">/ &nbsp; Operations</span></div>
      <span className="flex items-center gap-2"><Database size={15}/> TMS sandbox</span>
    </div></header>
    <main className="wrap">
      <div className="heading flex justify-between items-center gap-3 flex-wrap">
        <div><h1>Failed deliveries</h1>
          <p>{data?.updated_at ? 'Snapshot from ' + time(data.updated_at) + ' IST' : 'Local operations queue'}</p>
        </div>
        <button className="reload" disabled={loading} onClick={load}>
          <RefreshCw size={15} className={loading ? 'animate-spin' : ''}/> Reload snapshot
        </button>
      </div>
      {error && <p role="alert">Cannot reach the API. Start FastAPI on port 8000 and reload the snapshot.</p>}
      {loading && !data && <p>Loading cases…</p>}
      {data && (data.cases.length ? <Queue cases={data.cases} key={data.updated_at}/> :
        <p>{data.updated_at ? 'No open cases.' : 'Run uv run python -m app.sync in backend, then reload the snapshot.'}</p>)}
    </main>
  </>
}

createRoot(document.getElementById('root')).render(<App/>)
