import React, {useState} from 'react'
import { Heart, Plus, Triangle, MoveUpRight } from 'lucide-react'

const number = value => value.toLocaleString('en-IN')

function Figures({items}) {
  return <div className="figures">{items.map(([label, value]) =>
    <span key={label}><b>{value}</b><small>{label}</small></span>)}</div>
}

function Brands({summary, select, filter}) {
  const [hovered, hover] = useState('')
  const {brands, total, cod} = summary
  const bars = brands.slice(0,12).sort(([a],[b]) => a.localeCompare(b))
  const active = bars.find(([brand]) => brand === (hovered || filter?.brand)) || brands[0]
  return <section className="metric-paper butter">
    <Plus className="cutout" strokeWidth={7} aria-hidden="true"/>
    <h2>Open deliveries</h2>
    <Figures items={[[ 'Cases',number(total)],['Brands',brands.length],['COD',number(cod)]]}/>
    <div className="brand-plot" onMouseLeave={() => hover('')} onBlur={() => hover('')}>
      {bars.map(([brand,n]) => <button key={brand} title={brand + ' · ' + n + ' cases'} aria-label={brand + ', ' + n + ' cases'}
        aria-pressed={brand === filter?.brand} className={active[0] === brand ? 'highlight' : ''}
        onMouseEnter={() => hover(brand)} onFocus={() => hover(brand)}
        onClick={() => select({brand,label:brand})}>
        <i style={{height:Math.max(5,n/brands[0][1]*100)+'%'}}/>
      </button>)}
    </div>
    <div className="plot-caption"><span>{active?.[0] || 'No brands'}</span><b>{number(active?.[1] || 0)}</b></div>
  </section>
}

// Smooth each interval without overshooting either observed count.
function Activity({hours, select, filter}) {
  const [hover, setHover] = useState(null)
  const peak = Math.max(...hours)
  const hour = hover ?? filter?.hour ?? hours.indexOf(peak)
  const points = hours.map((n,i) => [i*16, 88 - 78*n/(peak || 1)])
  const line = points.map(([x,y],i) => i === 0 ? 'M0 ' + y :
    'C' + (x-8) + ' ' + points[i-1][1] + ' ' + (x-8) + ' ' + y + ' ' + x + ' ' + y).join(' ')
  const [x,y] = points[hour]
  const time = h => String(h).padStart(2,'0') + ':00'
  const pointerHour = event => {
    const rect = event.currentTarget.getBoundingClientRect()
    return Math.max(0, Math.min(23, Math.round((event.clientX-rect.left)/rect.width*23)))
  }
  const choose = value => select({hour:value,label:time(value) + ' IST'})
  return <section className="metric-paper rose">
    <Heart className="cutout" fill="currentColor" strokeWidth={0} aria-hidden="true"/>
    <h2>Attempt activity</h2>
    <Figures items={[[ 'Hour · IST',time(hour)],['Attempts',number(hours[hour])],['Peak hour',time(hours.indexOf(peak))]]}/>
    <div className="activity-plot" role="slider" tabIndex={0} aria-label="Hour of attempted delivery. Press Enter to filter."
      aria-valuemin={0} aria-valuemax={23} aria-valuenow={hour} aria-valuetext={time(hour) + ' IST, ' + hours[hour] + ' attempts'}
      onPointerMove={event => setHover(pointerHour(event))}
      onPointerLeave={() => setHover(null)} onBlur={() => setHover(null)}
      onClick={event => choose(pointerHour(event))}
      onKeyDown={event => {
        if (event.key === 'Enter' || event.key === ' ') {event.preventDefault(); choose(hour)}
        if (event.key === 'ArrowRight') setHover(Math.min(23, hour+1))
        if (event.key === 'ArrowLeft') setHover(Math.max(0, hour-1))
      }}>
      <svg viewBox="0 0 368 96" preserveAspectRatio="none" aria-hidden="true">
        <path d={line} opacity=".19"/>
        <path d={line} style={{clipPath:'inset(0 ' + (100-x/368*100) + '% 0 0)'}}/>
        <path d={'M'+x+' '+y+'V96'} strokeDasharray="4 4" opacity=".5"/>
      </svg>
      <i style={{left:x/368*100+'%',top:y/96*100+'%'}}/>
    </div>
    <div className="plot-caption">{[0,4,8,12,16,20,23].map(t => <span key={t}>{time(t)}</span>)}</div>
  </section>
}

export function Overview({summary, filter, select}) {
  return <>
    <div className="overview-top">
      <Brands summary={summary} select={select} filter={filter}/>
      <Activity hours={summary.hours} select={select} filter={filter}/>
    </div>
    <div className="overview-bottom">
      <section className="metric-paper olive">
        <Triangle className="cutout" strokeWidth={0} fill="currentColor" aria-hidden="true"/>
        <h2>Top issues</h2>
        <div className="figures">
          {summary.issues.slice(0,3).map(([code,label,n]) => <button key={code} aria-pressed={filter?.reason === code}
            onClick={() => select({reason:code,label})}><b>{number(n)}</b><small>{label}</small></button>)}
        </div>
      </section>
      <a className="metric-paper sky" href="#conversations" title="View conversations">
        <i className="cutout star"/><h2>Conversations <MoveUpRight size={16}/></h2>
        <Figures items={[['Started',number(summary.chats)],['At desk',number(summary.desk)],['Scheduled',number(summary.booked)]]}/>
      </a>
    </div>
  </>
}
