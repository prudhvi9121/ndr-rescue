import React, { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Bot, CircleUserRound, Headphones, History, Package, RefreshCw, Search, Truck, X } from 'lucide-react'
import { apiFetch } from './api'

const sources = {
  report: ['Delivery report', Package], tms: ['TMS', Truck], system: ['System', Package],
  agent: ['Assistant', Bot], desk: ['Desk', Headphones], customer: ['Customer', CircleUserRound],
}
const labels = {
  DELIVERY_FAILED: 'Delivery attempt failed', REATTEMPT_SCHEDULED: 'Reattempt scheduled',
  ADDRESS_UPDATED: 'Address updated', PAYMENT_LINK_SENT: 'Payment link sent', RTO_CONFIRMED: 'Return to origin confirmed',
  OTHER: 'Additional TMS event', detected: 'Failure detected by monitor', greeting: 'First message sent',
  automatic_greeting: 'Automatic greeting sent', reminder: 'Reminder sent', escalated: 'No reply · escalated to desk',
  takeover: 'Desk took over · assistant paused', desk_ack: 'Acknowledgement sent', desk_time: 'Asked for a delivery time',
  closed: 'Conversation closed', stop: 'STOP received · messaging paused', opt_out_verified: 'Opt-out verified in TMS',
  address_start: 'Requested a corrected address', address_details: 'Replied about the address · details hidden',
  line1: 'Requested house number and street', landmark: 'Requested a landmark',
  city: 'Requested city', pincode: 'Requested a valid pincode', unserved: 'Pincode outside service area',
  unavailable: 'Coverage check unavailable', coverage_verified: 'Pincode serviceability verified',
  address_confirm: 'Requested address confirmation', address_edit: 'Requested revised address details',
  confirmed_address: 'Confirmed address change', updated: 'Confirmed address update with customer',
  choose_delivery: 'Requested a slot for the new address', review: 'Address needs desk review',
  date: 'Requested delivery day', slot: 'Requested delivery window', confirm: 'Proposed a delivery slot',
  invalid: 'Requested a permitted delivery date', clarify: 'Asked for clarification',
  confirmed_reattempt: 'Confirmed delivery slot', scheduled: 'Confirmed booking with customer',
  payment_start: 'Offered prepaid delivery', payment_confirm: 'Requested prepaid confirmation',
  confirmed_payment: 'Approved switch to prepaid', payment_keep: 'Kept cash on delivery',
  payment_private: 'Asked customer to withhold payment details', link_sent: 'Shared payment link status',
  payment_wait: 'Awaiting payment link verification', prepaid: 'Prepaid status verified',
  payment_review: 'Payment needs desk review', payment_unchanged: 'Payment checked · no change',
  payment_unverified: 'Payment check unavailable', keep_order: 'Asked whether to keep the order',
  refusal_start: 'Asked about the refused delivery', return_confirm: 'Requested return confirmation',
  confirmed_rto: 'Approved return to origin', return_review: 'Return needs desk review',
  return_requested: 'Requested a return', order_disputed: 'Disputed the order', keep_order_requested: 'Chose to keep the order',
  pricing_question: 'Asked about pricing', payment_requested: 'Requested online payment',
  keep_cod: 'Chose cash on delivery', abuse: 'Abusive reply hidden',
  rto: 'Confirmed return with customer', policy: 'Explained delivery policy',
  payment_policy: 'Explained payment policy', return_policy: 'Explained return policy',
  sync_pending: 'Update awaiting TMS verification', sync_retry: 'Rechecking pending update',
  sync_unverified: 'TMS update unverified · retry available', followup_deferred: 'Follow-up postponed · TMS unavailable',
  outreach_retry: 'First contact postponed · retry queued', outreach_overdue: 'First contact deadline missed',
  outreach_active: 'Outreach skipped · existing conversation', outreach_opted_out: 'Outreach blocked by opt-out',
  outreach_closed: 'Report closed before outreach', outreach_review: 'Outreach needs desk review',
}
const date = new Intl.DateTimeFormat('en-IN', {dateStyle:'medium', timeZone:'Asia/Kolkata'})
const time = new Intl.DateTimeFormat('en-IN', {timeStyle:'medium', hour12:false, timeZone:'Asia/Kolkata'})
const day = at => at == null ? 'Time unavailable' : date.format(at * 1000)
const clock = at => time.format(at * 1000)
const readable = key => key[0] + key.slice(1).toLowerCase().replaceAll('_', ' ')

function Events({events}) {
  return <ol className="event-list">
    {events.map((event, i) => {
      const [source, Icon] = sources[event.source]
      const label = event.kind === 'reply' ? (event.source === 'customer' ? 'Customer replied' : 'Reply sent')
        : labels[event.kind] || readable(event.kind)
      const title = day(event.at)
      return <li key={i}>
        {(!i || title !== day(events[i-1].at)) && <h3>{title}
          {event.at == null && <small>Older messages shown in conversation order</small>}
        </h3>}
        <div className={'shipment-event ' + event.source}>
          <span className="event-icon"><Icon size={16}/></span>
          <div><strong>{label}</strong>
            {event.reason && <p>{readable(event.reason)}</p>}
            {event.slot && <p>{event.slot}</p>}
            <p className="event-meta">{source}{event.staff && ' · ' + event.staff}
              {event.ndr_id && ' · Attempt ' + event.attempt + ' · ' + event.ndr_id}</p>
          </div>
          {event.at != null && <time dateTime={new Date(event.at * 1000).toISOString()}>{clock(event.at)}</time>}
        </div>
      </li>
    })}
  </ol>
}

function HistoryView({awb}) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [refreshError, setRefreshError] = useState('')
  const [busy, setBusy] = useState(false)
  const [tmsOnly, setTmsOnly] = useState(false)
  const path = '/api/shipments/' + encodeURIComponent(awb) + '/timeline'
  const pending = useRef(null)

  async function load(refresh = false) {
    if (pending.current) return
    const request = new AbortController()
    pending.current = request
    setBusy(refresh)
    try {
      const response = await apiFetch(path + (refresh ? '/refresh' : ''), {
        method: refresh ? 'POST' : 'GET', signal: request.signal,
      })
      if (response.status === 404) { setError('No local history for this AWB. Check the tracking number.'); return }
      if (!response.ok) throw new Error()
      setData(await response.json())
      setError('')
      if (refresh) setRefreshError('')
    } catch {
      if (request.signal.aborted) return
      if (refresh) setRefreshError('TMS unavailable. Showing saved events. Try Check TMS again.')
      else setError('Cannot load shipment history. Close and reopen the timeline to retry.')
    } finally {
      pending.current = null
      setBusy(false)
    }
  }
  useEffect(() => {
    load()
    // Local polling only. TMS requests always require an explicit click.
    const timer = setInterval(() => load(), 5000)
    return () => { clearInterval(timer); pending.current?.abort() }
  }, [awb])

  if (!data) return <p className="history-empty" role="status">{error || 'Loading history…'}</p>
  const items = tmsOnly ? data.events.filter(e => e.source === 'tms') : data.events
  return <>
    <div className="history-summary">
      <div><strong>{data.awb}</strong><p>{data.brand} · {data.reports} {data.reports === 1 ? 'report' : 'reports'}</p></div>
      <button type="button" disabled={busy} onClick={() => load(true)}>
        <RefreshCw size={14} className={busy ? 'animate-spin' : ''}/>{busy ? 'Checking…' : 'Check TMS'}
      </button>
    </div>
    <p className="history-checked" role="status">{data.checked_at
      ? 'TMS checked ' + day(data.checked_at) + ' · ' + clock(data.checked_at) + ' IST'
      : 'Local records only. Check TMS to load courier events.'}</p>
    {(error || refreshError) && <p className="history-error" role="alert">{error || refreshError}</p>}
    <div className="history-tabs">
      <button aria-pressed={!tmsOnly} onClick={() => setTmsOnly(false)}>All activity</button>
      <button aria-pressed={tmsOnly} onClick={() => setTmsOnly(true)}>TMS only</button>
      <span>{items.length} {items.length === 1 ? 'event' : 'events'} · IST</span>
    </div>
    <div className="history-scroll" key={String(tmsOnly)} tabIndex={0} aria-label="Shipment history">
      {items.length ? <Events events={items}/> : <p className="history-empty">No saved courier events. Select Check TMS.</p>}
    </div>
  </>
}

function TimelineDialog({initial, close}) {
  const [awb, setAwb] = useState(initial)
  const dialog = useRef(null)
  useEffect(() => { dialog.current.showModal() }, [])
  return <dialog ref={dialog} className="history-dialog" onClose={event => { event.stopPropagation(); close() }} aria-labelledby="history-title">
    <div className="history-heading">
      <h2 id="history-title"><History size={20}/>Shipment timeline</h2>
      <button onClick={() => dialog.current.close()} aria-label="Close timeline"><X size={17}/></button>
    </div>
    {!initial && <form className="history-form" onSubmit={event => {
      event.preventDefault()
      setAwb(event.currentTarget.awb.value.trim().toUpperCase())
    }}>
      <input name="awb" aria-label="Tracking number" placeholder="Enter tracking number (AWB)" maxLength={80} required/>
      <button type="submit"><Search size={15}/>Find</button>
    </form>}
    {awb ? <HistoryView key={awb} awb={awb}/> :
      <p className="history-empty">Look up a shipment across all attempts, including reports that have left the queue.</p>}
  </dialog>
}

export function TimelineButton({awb, compact = false}) {
  const [open, setOpen] = useState(false)
  return <>
    <button className={'reload history-button' + (compact ? ' compact' : '')} aria-label="Shipment timeline"
      title="Shipment timeline" onClick={() => setOpen(true)}><History size={compact ? 19 : 16}/>{!compact && 'Shipment timeline'}</button>
    {open && createPortal(<TimelineDialog initial={awb} close={() => setOpen(false)}/>, document.body)}
  </>
}
