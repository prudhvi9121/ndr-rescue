import React, {useMemo, useState} from 'react'
import { ArrowUpRight, Search, X, ChevronDown, Package } from 'lucide-react'
import { Utilities } from './Workspace'
import { Overview } from './Overview'
import { Agenda } from './Agenda'
import { statusLabels } from './Chat'
import { Empty } from './Interface'

const fields = {all:'All',awb:'AWB',brand:'Brand',ndr_id:'Report ID'}
const languages = {hi:'Hindi',ta:'Tamil',en:'English',hinglish:'Hinglish'}
// Use a single IST calendar key regardless of the operator's time zone.
const inIndia = n => new Date(n + 330*60000).toISOString()
const isDesk = item => ['human','escalated'].includes(item.chat_status)
const matches = (item,query,field) => (field === 'all' ? [item.awb,item.brand,item.ndr_id] : [item[field]])
  .some(value => value.toLowerCase().includes(query))

function model(cases, categories, clock12, statuses) {
  const clock = new Intl.DateTimeFormat('en-IN',{hour:'2-digit',minute:'2-digit',timeZone:'Asia/Kolkata',hourCycle:clock12 ? 'h12' : 'h23'})
  const brands = new Map(), days = new Map(), hours = Array(24).fill(0)
  const reasons = new Map()
  const rows = cases.map(item => {
    const stamp = Date.parse(item.attempted_at)
    const local = inIndia(stamp)
    const day = local.slice(0,10), hour = Number(local.slice(11,13))
    const index = categories.findIndex(([key]) => key === item.reason)
    const [,label,icon] = categories[index] || ['',item.reason,Package]
    days.set(day, (days.get(day) || 0)+1)
    brands.set(item.brand,(brands.get(item.brand) || 0)+1)
    reasons.set(item.reason,(reasons.get(item.reason) || 0)+1)
    hours[hour]++
    return {...item,stamp,day,hour,clock:clock.format(stamp),label,icon,tint:Math.max(0,index),desk:isDesk(item)}
  }).sort((a,b) => b.stamp-a.stamp)
  const issues = categories.map(([key,label]) => [key,label,reasons.get(key) || 0]).sort((a,b) => b[2]-a[2])
  // The conversation card includes completed chats that have left the open queue.
  const conversations = statuses ? Object.values(statuses) : rows.map(r => r.chat_status).filter(Boolean)
  return {rows,days,summary:{
    total:rows.length, brands:[...brands].sort((a,b) => b[1]-a[1]), hours, issues,
    cod:rows.filter(r => r.payment === 'COD').length,
    chats:conversations.length,
    desk:rows.filter(r => r.desk).length,
    booked:conversations.filter(status => status === 'scheduled').length
  }}
}

function Lookup({query,setQuery,field,setField,submit}) {
  return <form role="search" className="finder" onSubmit={e => {e.preventDefault(); submit()}}>
    <button type="submit" aria-label="Open first matching shipment"><Search size={20}/></button>
    <div>
      <input type="search" aria-label="Search open deliveries" placeholder={field === 'all' ? 'Search deliveries…' : 'Search ' + fields[field] + '…'}
        value={query} onChange={e => setQuery(e.target.value)}/>
      <div role="group" aria-label="Search in"><small>In:</small>
        {Object.entries(fields).map(([key,label]) => <button type="button" key={key} aria-pressed={field === key}
          onClick={() => setField(key)}>{label}</button>)}
      </div>
    </div>
  </form>
}

function DetailsCard({row,open}) {
  return <section className="preview-paper">
    <div className="paper-heading"><h2>Shipment details</h2></div>
    {row && <article>
      <div className="preview-name">
        <div><h3>{row.brand}</h3><small>{row.awb}</small></div>
        <button className="spot" aria-label={'Open ' + row.awb} onClick={() => open(row)}><ArrowUpRight size={18}/></button>
      </div>
      <div className="preview-tags"><span>{row.label}</span><span>{row.payment}</span><span>Attempt {row.attempt}</span></div>
      <dl>
        <dt>Last attempt</dt><dd>{new Date(row.stamp).toLocaleDateString('en-IN',{day:'numeric',month:'short',timeZone:'Asia/Kolkata'})} · {row.clock} IST</dd>
        <dt>Language</dt><dd>{languages[row.language] || row.language || 'Unknown'}</dd>
        <dt>Conversation</dt><dd>{statusLabels[row.chat_status] || 'Not started'}</dd>
      </dl>
      <button className="detail-link" onClick={() => open(row)}>View shipment <ArrowUpRight size={15}/></button>
    </article>}
  </section>
}

export function Dashboard({cases,statuses,categories,user,monitor,reload,loading,open,calendar,date,setDate,
  activityScope,setActivityScope,prefs,setPrefs,offline}) {
  const [query,setQuery] = useState('')
  const [field,setField] = useState('all')
  const [filter,setFilter] = useState(null)
  const [scope,setScope] = useState('All')
  const [picked,pick] = useState('')
  const [limit,setLimit] = useState(24)
  const {rows,days,summary} = useMemo(() => model(cases,categories,prefs.clock12,statuses),[cases,categories,prefs.clock12,statuses])
  const now = inIndia(Date.now())
  const hour = Number(now.slice(11,13))
  const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening'
  const name = user.username[0].toUpperCase() + user.username.slice(1)
  const clean = query.trim().toLowerCase()
  const searching = clean || filter || scope !== 'All'
  const results = !searching ? rows : rows.filter(row => (!clean || matches(row,clean,field))
    && (!filter || (filter.brand ? row.brand === filter.brand : filter.reason ? row.reason === filter.reason : row.hour === filter.hour))
    && (scope === 'All' || (scope === 'Desk' ? row.desk : scope === 'Today' ? row.day === now.slice(0,10) : !row.chat_status)))
  const active = results.find(r => r.ndr_id === picked) || results[0]
  const clear = () => {setQuery('');setFilter(null);setScope('All');pick('');setLimit(24)}
  const agenda = <Agenda rows={rows} days={days} today={now.slice(0,10)} date={date} setDate={setDate}
    scope={activityScope} setScope={setActivityScope}
    prefs={prefs} reload={reload} loading={loading} open={open} full={calendar}/>
  const tools = <Utilities user={user} monitor={monitor} prefs={prefs} setPrefs={setPrefs} desk={summary.desk}/>
  if (calendar) return <main className="calendar-page">
    <div className="heading"><div><h1>Delivery calendar</h1><p>Open cases by failed attempt date · IST</p></div>{tools}</div>
    {agenda}
  </main>
  return <main className="board">
    <Lookup query={query} setQuery={v => {setQuery(v);pick('')}} field={field} setField={setField}
      submit={() => {if (active && clean) open(active)}}/>
    {tools}
    <div className={clean ? "board-content is-searching" : "board-content"}>
      <div className="greeting">
        <h1>{greeting}, {name}</h1>
        <p>{summary.total.toLocaleString('en-IN')} open {summary.total === 1 ? 'delivery' : 'deliveries'} across {summary.brands.length} {summary.brands.length === 1 ? 'brand' : 'brands'}.
          {summary.desk > 0 ? ' ' + summary.desk + (summary.desk === 1 ? ' needs' : ' need') + ' attention at the operations desk.' : ' No cases are waiting at the operations desk.'}</p>
        {offline && <p role="status">Chat updates paused</p>}
        {monitor?.error && <p role="alert">{monitor.error}</p>}
      </div>
      <div className="show-all"><a href="#queue">Show all <ArrowUpRight size={14}/></a></div>
      <Overview summary={summary} filter={filter} select={value => {
        setFilter(filter?.label === value.label ? null : value);pick('');setLimit(24)
      }}/>
      <div className="paper-pair">
        <section className="case-picker">
          <div className="paper-heading">
            <h2>{clean ? 'Search results' : 'Delivery list'}</h2>
            <label className="black-select"><select aria-label="Filter delivery list" value={scope}
              onChange={e => {setScope(e.target.value);pick('')}}>
              <option>All</option><option>Today</option><option>Desk</option><option>Unstarted</option>
            </select><ChevronDown size={13}/></label>
          </div>
          {searching && <button aria-live="polite" className="clear-selection" onClick={clear}>
            {filter && filter.label + ' · '}{results.length} {results.length === 1 ? 'match' : 'matches'} · Clear <X size={13}/></button>}
          <div className="pick-list" key={field+query+scope+filter?.label}>
            {results.slice(0,limit).map(row =>
              <button key={row.ndr_id} aria-pressed={row === active} onClick={() => pick(row.ndr_id)}>
                <i className={'spot tint-'+row.tint}><row.icon size={18}/></i>
                <span><b>{row.brand}</b><small>{row.awb}</small></span>
                <time className={'tint-'+row.tint}>{row.clock}</time>
              </button>)}
            {results.length > limit && <button className="more-rows" onClick={() => setLimit(limit+24)}>Show more</button>}
          </div>
        </section>
        {active ? <DetailsCard row={active} open={open}/> :
          <Empty title="No matching deliveries">{searching && <button className="reset" onClick={clear}>Clear filters</button>}</Empty>}
      </div>
    </div>
    {agenda}
  </main>
}
