import React, {useState} from 'react'
import { ArrowLeft, ArrowRight, CalendarCheck, RefreshCw, ChevronDown } from 'lucide-react'
import { TimelineButton } from './Timeline'

const monthName = new Intl.DateTimeFormat('en-US',{month:'long',year:'numeric',timeZone:'UTC'})
const shortDate = new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',timeZone:'UTC'})
const calendarDate = (year, month, day) => new Date(Date.UTC(year, month, day)).toISOString().slice(0,10)
const dateLabel = d => shortDate.format(new Date(d))

function Month({date, today, days, choose, sunday}) {
  const [browsing, setBrowsing] = useState(null)
  const month = browsing || date || today
  const [year, m] = month.split('-').map(Number)
  const start = new Date(Date.UTC(year,m-1,1))
  const offset = (start.getUTCDay() + (sunday ? 0 : 6)) % 7
  const length = new Date(Date.UTC(year,m,0)).getUTCDate()
  const weekdays = ['MO','TU','WE','TH','FR','SA','SU']
  if (sunday) weekdays.unshift(weekdays.pop())
  return <section className="month-picker" aria-label="Attempt calendar">
    <div className="month-title">
      <button aria-label="Previous month" onClick={() => setBrowsing(calendarDate(year,m-2,1))}><ArrowLeft size={21}/></button>
      <button title="Go to today" onClick={() => {setBrowsing(null);choose(today)}}>{monthName.format(start)}</button>
      <button aria-label="Next month" onClick={() => setBrowsing(calendarDate(year,m,1))}><ArrowRight size={21}/></button>
    </div>
    <div className="date-grid">
      {weekdays.map(day => <span key={day}>{day}</span>)}
      {Array.from({length}, (_,i) => {
        const key = calendarDate(year,m-1,i+1)
        const n = days.get(key) || 0
        return <button key={key} style={i === 0 ? {gridColumnStart:offset+1} : undefined}
          aria-label={dateLabel(key) + ', ' + n + ' attempts'} title={n + ' attempts'}
          aria-current={today === key ? 'date' : undefined} aria-pressed={key === date}
          className={n ? 'has-events' : ''} onClick={() => {setBrowsing(null);choose(key === date ? '' : key)}}>{i+1}</button>
      })}
    </div>
  </section>
}

export function Agenda({rows, days, today, date, setDate, scope, setScope, prefs, reload, loading, open, full}) {
  const [limit, setLimit] = useState(40)
  const latest = rows[0]?.day || today
  const shown = rows.filter(r => (!date || r.day === date) && (scope === 'All' || (scope === 'Desk' ? r.desk : r.payment === scope)))
  return <aside className="agenda" aria-label="Delivery activity">
    <Month key={date} date={date} today={today} choose={setDate} days={days} sunday={prefs.sunday}/>
    <div className="agenda-actions">
      <TimelineButton/>
      <button title="Reload snapshot" aria-label="Reload snapshot" onClick={reload} disabled={loading}>
        <RefreshCw size={17} className={loading ? 'animate-spin' : ''}/>
      </button>
      <button title={date ? 'Show all dates' : 'Show today'} aria-label={date ? 'Show all dates' : 'Show today'}
        onClick={() => setDate(date ? '' : today)}><CalendarCheck size={17}/></button>
    </div>
    <div className="agenda-title">
      <h2>{date ? dateLabel(date) : 'Recent activity'}</h2>
      {date && <button onClick={() => setDate('')}>All dates</button>}
    </div>
    <div className="timeline-key">
      <span>Time</span><span>Failed attempts · IST</span>
      <label className="black-select">
        <select aria-label="Filter activity" value={scope} onChange={e => setScope(e.target.value)}>
          <option>All</option><option>COD</option><option value="PREPAID">Prepaid</option><option>Desk</option>
        </select><ChevronDown size={13}/>
      </label>
    </div>
    <div className="agenda-events" key={date + scope}>
      {shown.slice(0,full ? limit : 6).map(row => <button key={row.ndr_id} onClick={() => open(row)}>
        <time dateTime={row.attempted_at}>{!date && <small>{dateLabel(row.day)}</small>}{row.clock}</time>
        <span className="event-paper">
          <i className={'spot tint-' + row.tint}><row.icon size={17}/></i>
          <span><b>{row.label}</b><small>{row.brand}</small><small>{row.awb}</small></span>
        </span>
      </button>)}
      {full && shown.length > limit && <button className="more-rows" onClick={() => setLimit(limit+40)}>Show more attempts</button>}
      {!shown.length && <div className="quiet-day">
        <p>No matching attempts{date ? ' on ' + dateLabel(date) : ''}.</p>
        {rows.length > 0 && <button onClick={() => {setScope('All'); setDate(latest)}}>Jump to {dateLabel(latest)}</button>}
      </div>}
    </div>
    {!full && <a href="#calendar" className="ink-button">View full calendar</a>}
  </aside>
}
