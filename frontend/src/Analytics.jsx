import { apiFetch } from './api'
import { Transcript } from './Archive'
import React, { useEffect, useRef, useState } from 'react'
import { ClipboardList, MessagesSquare, CircleCheck, PackageCheck, RefreshCw,
  Calculator, ChevronDown, Check, Clock3, CircleAlert, Database, ArrowUpRight, ChartNoAxesColumn, Target, ChartPie } from 'lucide-react'
import { BrandCell, Loading, Empty } from './Interface'

const count = n => n.toLocaleString('en-IN')
const time = n => new Date(n * 1000).toLocaleString('en-IN', {
  timeZone: 'Asia/Kolkata', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'
})
const pct = ratio => ratio.percent == null ? '—' : ratio.percent + '%'
const formatINR = n => '₹' + n.toLocaleString('en-IN', {maximumFractionDigits: 2})
function duration(seconds) {
  if (seconds == null) return '—'
  const n = Math.round(seconds)
  if (n < 60) return n + 's'
  if (n < 3600) return Math.floor(n / 60) + 'm ' + n % 60 + 's'
  return Math.floor(n / 3600) + 'h ' + Math.floor(n % 3600 / 60) + 'm'
}
const outcomes = {
  booked: ['Reattempt booked', '#99a75c'], chat: ['In conversation', '#c26498'],
  address: ['Address updated', '#ab77c4'], payment: ['Payment link sent', '#dc993f'],
  return: ['RTO confirmed', '#bf5563'], desk: ['With operations', '#7c9aca'],
  delivered: ['Delivered', '#2a9c57'], returned: ['Returned', '#923449'], closed: ['Closed', '#8695ad'],
}
function Summary({data: d}) {
  const cards = [
    ['Failure reports', d.reports, ClipboardList, 'By failed attempt date'],
    ['Contacted', d.contacted, MessagesSquare, count(d.replies) + (d.replies === 1 ? ' chat with a reply' : ' chats with replies')],
    ['Resolved', d.resolved, CircleCheck, count(d.bookings) + ' booked · ' + count(d.rto_confirmed) + ' RTO confirmed'],
    ['Rescued so far', pct(d.rescue_rate), PackageCheck,
      count(d.rescued) + ' of ' + count(d.tracked) + ' contacted shipments · ' + count(d.pending_final) + ' pending'],
  ]
  return <section className="kpi-cards" aria-label="Report totals">
    {cards.map(([label, value, Icon, note]) =>
      <div key={label} className="panel kpi-card">
        <div>{label}<i><Icon size={18}/></i></div>
        <strong>{typeof value === 'number' ? count(value) : value}</strong><p>{note}</p>
      </div>)}
  </section>
}

function Targets({data: d}) {
  const [costs, setCosts] = useState(['','',''])
  const valid = costs.every(s => s !== '' && Number.isFinite(Number(s)) && Number(s) >= 0)
  const total = valid ? costs.reduce((sum, s) => sum + Number(s), 0) : null
  const cost = valid && d.rescued ? total / d.rescued : null
  const contact = d.contact_sla, success = d.reattempt_success, rto = d.rto_rate
  const metrics = [
    ['Contact in 30 min', '100%', pct(contact), contact.total ? contact.count + ' of ' + contact.total + ' measured' : 'No measured reports',
      contact.total ? contact.count === contact.total : null],
    ['Median resolution', '< 2h', duration(d.median_seconds), count(d.resolved) + ' verified decisions',
      d.median_seconds == null ? null : d.median_seconds < 7200],
    ['Reattempt success', '> 70%', pct(success), success.count + ' of ' + success.total + ' completed',
      success.total ? success.count > .7 * success.total : null],
    ['RTO rate', '< 24%', pct(rto), rto.count + ' of ' + rto.total + ' final outcomes',
      rto.total ? rto.count < .24 * rto.total : null],
    ['Cost per rescue', '≤ ₹10', cost == null ? '—' : formatINR(cost),
      !d.rescued ? 'No verified rescues' : valid ? 'Estimated' : 'Enter costs below', cost == null ? null : cost <= 10],
  ]
  return <section className="panel report-box targets">
    <h2><Target size={18}/>Pilot targets</h2>
    <div className="target-line target-head"><span>Metric</span><span>Target</span><span>Actual</span><span>Status</span></div>
    {metrics.map(([label, goal, result, note, good]) =>
      <div key={label} className="target-line">
        <div>{label}<small>{note}</small></div><span>{goal}</span><b>{result}</b>
        {good == null ? <span className="verdict"><Clock3/>Pending</span> :
          good ? <span className="verdict met"><Check/>Met</span> :
            <span className="verdict missed"><CircleAlert/>Missed</span>}
      </div>)}
    <details className="calculator">
      <summary><Calculator size={16}/>Estimate operating cost<ChevronDown size={15}/></summary>
      <p>Enter total spend in rupees for this selection. Values stay in this view and reset when filters change.</p>
      <div>{['Messaging', 'AI usage', 'Staff time'].map((label, i) => <label key={label}>{label}
        <input type="number" min="0" step="0.01" placeholder="₹" value={costs[i]}
          onChange={e => setCosts(costs.map((v, j) => i === j ? e.target.value : v))}/>
      </label>)}</div>
      <p>{valid ? 'Total ' + formatINR(total) + ' · ' + d.rescued + ' verified rescues' : 'Enter all three amounts, including any zeros.'}</p>
    </details>
  </section>
}

function Reasons({data: d, categories}) {
  const [highlight, setHighlight] = useState(null)
  const entries = Object.entries(d.reasons).sort((a,b) => b[1]-a[1])
  let cursor = 0
  const segments = entries.map(([reason, n]) => {
    const [,label,,color] = categories.find(([key]) => key === reason) || ['',reason,null,'#546582']
    const share = 100 * n / d.reports
    const offset = cursor
    cursor += share
    return {reason, label, color, n, share, offset}
  })
  const selected = segments.find(s => s.reason === highlight)
  return <section className="panel report-box reasons">
    <h2><ChartPie size={18}/>Failure reasons</h2>
    <p>Share of failed delivery attempts</p>
    <div className="distribution">
      <div className="reason-chart" aria-hidden="true">
        <svg viewBox="0 0 120 120" onMouseLeave={() => setHighlight(null)}>
          {segments.map(({reason, color, share, offset}) => {
            const gap = segments.length > 1 ? Math.min(share / 4, .62) : 0
            return <circle key={reason} cx="60" cy="60" r="50" pathLength="100" fill="none"
              onMouseEnter={() => setHighlight(reason)} stroke={color} strokeWidth={highlight === reason ? 17 : 13}
              strokeDasharray={(share - gap) + ' 100'} strokeDashoffset={-offset}
              opacity={selected && highlight !== reason ? .35 : 1}/>
          })}
        </svg>
        <div><strong>{count(selected ? selected.n : d.reports)}</strong>
          <span>{selected ? selected.label : 'Total reports'}</span></div>
      </div>
      <ul className="reason-key" onMouseLeave={() => setHighlight(null)}>
        {segments.map(({reason, label, color, n, share}) =>
          <li key={reason} onMouseEnter={() => setHighlight(reason)}>
            <i style={{backgroundColor:color}}/>{label}<b>{count(n)}</b><span>{share.toFixed(1)}%</span>
          </li>)}
      </ul>
    </div>
  </section>
}

function Work({data: d}) {
  const groups = Object.entries(d.stages).sort((a,b) => b[1]-a[1])
  return <section className="panel report-box workload">
    <h2><MessagesSquare size={18}/>Conversation outcomes</h2>
    {groups.length ? <>
      <div className="split-bar">{groups.map(([key,n]) => <span key={key} style={{flex:n,background:outcomes[key][1]}}/>)}</div>
      <div className="outcome-key">{groups.map(([key,n]) =>
        <span key={key}><i style={{background:outcomes[key][1]}}/>{outcomes[key][0]}<b>{count(n)}</b></span>)}</div>
    </> : <p>No conversations for these reports yet. Outcomes appear when a chat starts.</p>}
    <div className="workflow-totals">{[
      ['Escalation rate', pct(d.escalation_rate)], ['Reminders', d.reminded], ['Desk / review', d.attention],
      ['Overdue outreach', d.overdue], ['Address updates', d.address_updates], ['Oldest unresolved', duration(d.oldest_seconds)],
    ].map(([label,value]) => <div key={label}><b>{value}</b>{label}</div>)}</div>
  </section>
}

function Trend({daily}) {
  const dates = Object.keys(daily)
  const bars = []
  for (let day = Date.parse(dates[0]); day <= Date.parse(dates.at(-1)); day += 86400000) {
    const key = new Date(day).toISOString().slice(0,10)
    bars.push([new Date(day).toLocaleDateString('en-IN',{day:'numeric',month:'short',timeZone:'UTC'}), daily[key] || 0])
  }
  const max = Math.max(...Object.values(daily))
  return <section className="panel report-box trend">
    <h2><ChartNoAxesColumn size={18}/>Daily failures</h2>
    <p>Reports by attempt date · IST</p>
    <div className="daily" role="region" aria-label="Reports by day" tabIndex={0}>{bars.map(([label,n],i) => <div key={i}>
      <b>{count(n)}</b><div style={{height: n ? Math.max(3, n/max*132) : 0}}/><small>{label}</small>
    </div>)}</div>
  </section>
}

function Evidence({data: d}) {
  const [selected, setSelected] = useState(null)
  return <section className="panel evidence">
    <div className="toolbar"><div><h2>Contacted reports</h2>
      <p>Latest {d.recent.length} by failure date · {d.checked} of {d.tracked} shipments checked with TMS</p></div>
      <a className="reset" href="#conversations">Browse all conversations <ArrowUpRight size={15}/></a></div>
    <div className="overflow-x-auto"><table>
      <thead><tr>{['Shipment / AWB','Brand','Failure (IST)','First contact','Resolution','Outcome','TMS check (IST)'].map(name => <th key={name}>{name}</th>)}</tr></thead>
      <tbody>{d.recent.map(row => <tr key={row.ndr_id}>
        <td><button onClick={() => setSelected(row.ndr_id)} aria-label={'View conversation ' + row.ndr_id}>{row.awb}</button></td>
        <td><BrandCell name={row.brand}/></td><td>{time(row.at)}</td>
        <td>{duration(row.contact_seconds)}</td><td>{duration(row.resolution_seconds)}</td>
        <td><i style={{background:outcomes[row.stage][1]}}/>{outcomes[row.stage][0]}</td>
        <td>{row.checked_at ? time(row.checked_at) : 'Pending'}</td>
      </tr>)}</tbody>
    </table></div>
    {selected && <Transcript ndr={selected} close={() => setSelected(null)}/>}
  </section>
}

export function Analytics({categories}) {
  const [loaded, setLoaded] = useState(null)
  const [brand, setBrand] = useState('')
  const [days, setDays] = useState('0')
  const [message, setMessage] = useState('')
  const [offline, setOffline] = useState(false)
  const [busy, setBusy] = useState(false)
  const [tick, setTick] = useState(0)
  const filters = new URLSearchParams({days, brand}).toString()
  const data = loaded?.filters === filters ? loaded.data : null
  const active = useRef(null)
  useEffect(() => {
    const controller = new AbortController()
    active.current = controller
    const read = async () => {
      try {
        const response = await apiFetch('/api/analytics?' + filters, {signal:controller.signal})
        if (!response.ok) throw new Error()
        const next = await response.json()
        if (active.current === controller) { setLoaded({data: next, filters}); setOffline(false) }
      } catch { if (!controller.signal.aborted) setOffline(true) }
    }
    read()
    const interval = setInterval(read, 15000)
    return () => { controller.abort(); clearInterval(interval) }
  }, [filters, tick])
  async function refresh() {
    setBusy(true)
    setMessage('Checking shipment timelines across all brands. This can take a minute.')
    try {
      const response = await apiFetch('/api/analytics/refresh', {method:'POST'})
      if (response.status === 409) return setMessage('A check is already running. This page updates automatically.')
      if (!response.ok) throw new Error()
      const {verified, failed, tracked} = await response.json()
      setMessage(tracked === 0
        ? 'TMS totals refreshed. There are no shipments with chats to check yet.'
        : verified + ' of ' + tracked + ' tracked shipments checked this run · ' + failed + ' failed')
    } catch { setMessage('TMS check failed. Previous results are still shown.') }
    finally { setBusy(false); setTick(n => n+1) }
  }
  return <main className="wrap analytics">
    <div className="heading">
      <div><h1>Operations analytics</h1><p>Delivery performance by failure date and brand · IST</p></div>
      <div className="filters">
        <select aria-label="Brand" value={brand} onChange={e => setBrand(e.target.value)}>
          <option value="">All brands</option>{loaded?.data.brands.map(v => <option key={v}>{v}</option>)}
        </select>
        <select aria-label="Failure period" value={days} onChange={e => setDays(e.target.value)}>
          <option value="0">All dates</option><option value="1">Today</option>
          <option value="7">Last 7 days</option><option value="30">Last 30 days</option>
        </select>
        <button className="reload primary" onClick={refresh} disabled={busy}>
          <RefreshCw size={15} className={busy ? 'animate-spin' : ''}/>{busy ? 'Checking…' : 'Check TMS'}
        </button>
      </div>
    </div>
    {offline && <p role="alert">Analytics unavailable. Check the API connection or retry.</p>}
    {message && <p role="status">{message}</p>}
    {!data && !offline && <Loading>Loading analytics…</Loading>}
    {data && <>
      <div className="tms-note"><Database size={15}/><b>TMS sandbox</b><span>All reports</span>
        {data.tms ? <><span>{count(data.tms.open)} open</span><span>{count(data.tms.closed)} closed</span>
          <span>Checked {time(data.tms.checked_at)} IST</span></> : <span>Use Check TMS to verify outcomes.</span>}
      </div>
      {data.reports === 0 ? <div className="panel"><Empty title="No reports for this selection">
        <button className="reset" onClick={() => {setDays('0'); setBrand('')}}>Show all dates and brands</button></Empty></div> : <>
        <Summary data={data}/>
        <div className="report-grid"><Reasons data={data} categories={categories}/><Targets data={data} key={filters}/>
          <Trend daily={data.daily}/><Work data={data}/></div>
        {!!data.contacted && <Evidence data={data}/>}
        <details className="panel report-box definitions">
          <summary>How the KPIs are calculated<ChevronDown size={16}/></summary>
          <p>Contacted counts local web chats. Replies count reports with at least one customer message. The 30-minute target covers eligible monitored reports with a first contact or an elapsed deadline. {data.pending_contact} are still within their window. Legacy chats without a recorded start time show a dash.</p>
          <p>Rescued so far divides verified rescues by unique contacted shipments in this selection, including pending shipments. Each AWB counts once. A rescue requires a confirmed delivery after rebooking, an address update or completed payment in the same attempt.</p>
          <p>Resolution measures time from failure to a verified booking or return decision. The RTO rate uses completed returns and deliveries for tracked shipments. The reattempt rate uses completed attempts only.</p>
          <p>Escalation rate counts chats handed to operations for silence. Actions can overlap. Each report has one displayed outcome. A dash means evidence is missing. Check TMS updates all-brand totals and up to 12 least recently checked chat shipments per run.</p>
        </details>
      </>}
    </>}
  </main>
}
