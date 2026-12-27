import { apiFetch } from './api'
import { TimelineButton } from './Timeline'
import React, { useEffect, useRef, useState } from 'react'
import { Bot, CheckCircle2, ChevronRight, Send, X } from 'lucide-react'

export const statusLabels = {
  collecting: 'In chat', confirming: 'Confirming', pending: 'Pending TMS',
  awaiting_delivery: 'Awaiting slot', review: 'Needs review',
  prepaid_pending: 'Awaiting payment', prepaid: 'Prepaid mode', kept_cod: 'Kept COD',
  scheduled: 'Scheduled', rto: 'RTO registered', closed: 'Closed', opted_out: 'Opted out',
  reminded: 'Reminder sent', escalated: 'Needs human', human: 'With desk',
}
const clock = seconds => new Date(seconds * 1000).toLocaleTimeString('en-IN', {
  hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone: 'Asia/Kolkata'
})
const refusalOptions = {
  en: ['Keep order', 'Return to seller', 'Confirm return'],
  hinglish: ['Dobara delivery', 'Wapas bhejo', 'Haan wapas bhejo'],
  hi: ['दोबारा डिलीवरी', 'वापस भेजें', 'वापसी की पुष्टि करें'],
  ta: ['மீண்டும் டெலிவரி', 'திருப்பி அனுப்புங்கள்', 'திருப்பி அனுப்ப உறுதி'],
}
const paymentOptions = {
  en: ['Pay online', 'Yes', 'Keep COD'],
  hinglish: ['Online pay karna hai', 'Haan', 'COD hi rakho'],
  hi: ['ऑनलाइन भुगतान', 'हाँ', 'नकद रखना है'],
  ta: ['ஆன்லைனில்', 'ஆம்', 'பணம் தருகிறேன்'],
}
const options = {
  en: ['Morning', 'Afternoon', 'Evening', 'Yes', 'Change'],
  hinglish: ['Subah', 'Dopahar', 'Shaam', 'Haan', 'Nahi'],
  hi: ['सुबह', 'दोपहर', 'शाम', 'हाँ', 'बदलें'],
  ta: ['காலை', 'மதியம்', 'மாலை', 'ஆம்', 'மாற்று'],
}
const dayFormat = new Intl.DateTimeFormat('en-IN', {
  weekday: 'short', day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata',
})

function AddressForm({address, submit, cancel, busy}) {
  return <form className="address-form" autoComplete="off" onSubmit={event => {
    event.preventDefault()
    if (!busy) submit('/address', undefined, Object.fromEntries(new FormData(event.currentTarget)))
  }}>
    <h2>Delivery address</h2>
    <label>Flat or house number and street
      <input name="line1" defaultValue={address.line1} maxLength={180} placeholder="Flat 302, Example Apartments" required/>
    </label>
    <label>Nearby landmark
      <input name="landmark" defaultValue={address.landmark} maxLength={100} placeholder="Central Library" required/>
    </label>
    <div className="address-row">
      <label>City<input name="city" defaultValue={address.city} maxLength={100} required/></label>
      <label>Pincode<input name="pincode" defaultValue={address.pincode} inputMode="numeric"
        maxLength={6} placeholder="6 digits" required/></label>
    </div>
    <div className="address-row">
      <button type="button" className="cancel-edit" onClick={cancel} disabled={busy}>Cancel</button>
      <button type="submit" disabled={busy}>{busy ? 'Checking…' : 'Check delivery coverage'}</button>
    </div>
  </form>
}

export function Chat({item, close, onStatus, existingOnly = false}) {
  const [chat, setChat] = useState(null)
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [checked, setChecked] = useState(false)
  const [editing, setEditing] = useState(false)
  const log = useRef(null)
  const input = useRef(null)

  async function submit(path = '', text, fields = {}) {
    setBusy(true)
    setError('')
    setChecked(false)
    try {
      const response = await apiFetch('/api/conversations/' + encodeURIComponent(item.ndr_id) + path, {
        method: !path && existingOnly ? 'GET' : 'POST',
        headers: {'Content-Type': 'application/json'},
        body: path ? JSON.stringify({revision: chat.revision, text, ...fields}) : undefined,
      })
      if (!response.ok) {
        if (!path && !existingOnly && item.reason === 'COD_NOT_READY') {
          setError(response.status === 409 ? 'The shipment is no longer eligible for a COD switch.'
            : 'Could not verify the current COD amount. Please retry.')
          return
        }
        throw new Error()
      }
      const next = await response.json()
      setChecked(path === '/payment-status')
      setChat(next)
      setEditing(false)
      onStatus?.(next.queue_status)
      setDraft('')
    } catch {
      setEditing(false)
      setError('Could not verify the latest messages. Reload the chat before replying.')
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => { submit() }, [])
  useEffect(() => {
    if (!chat || busy || !['collecting', 'confirming', 'escalated', 'human'].includes(chat.status)) return
    let active = true
    const timer = setInterval(async () => {
      try {
        const response = await apiFetch('/api/conversations/' + encodeURIComponent(item.ndr_id))
        if (!response.ok) return
        const latest = await response.json()
        if (active && latest.revision > chat.revision) {
          setChat(latest)
          onStatus?.(latest.queue_status)
          if (latest.flow !== 'address' || latest.status !== 'collecting') setEditing(false)
        }
      } catch { /* Keep the draft while the backend reconnects. */ }
    }, 3000)
    return () => { active = false; clearInterval(timer) }
  }, [chat, busy, item.ndr_id])
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
    if (!busy) input.current?.focus()
  }, [chat, busy, editing])
  const send = text => submit('/messages', text)
  const deskAction = action => submit('/desk', undefined, {action})
  const timer = chat?.followup
  const atDesk = ['escalated', 'human'].includes(chat?.status)
  const active = chat && ['collecting', 'confirming', 'kept_cod'].includes(chat.status)
  const pending = chat?.status === 'pending' || (chat?.status === 'opted_out' && !chat.synced)
  const confirm = chat?.status === 'confirming'
  const address = chat?.flow === 'address'
  const payment = chat?.flow === 'payment'
  const returning = chat?.flow === 'rto'
  const refusal = chat?.flow === 'refusal' || returning
  const returnLabels = refusalOptions[chat?.language] || refusalOptions.en
  const combined = item.reason === 'ADDRESS_ISSUE' && !refusal
  const labels = options[chat?.language] || options.en
  const pay = paymentOptions[chat?.language] || paymentOptions.en
  const choices = refusal ? [returnLabels[0], returnLabels[returning ? 2 : 1]]
    : payment ? [pay[confirm ? 1 : 0], pay[2]]
    : confirm ? labels.slice(3) : address ? [] : chat?.date ? labels.slice(0, 3) : chat?.days || []
  return <>
    <div className="chat-head">
      <Bot size={23}/>
      <div><h2 id="case-title">{atDesk ? 'Operations desk' : 'Delivery assistant'}</h2><small>{item.brand} · {item.awb}</small></div>
      <TimelineButton awb={item.awb} compact/>
      <button aria-label="Close chat" onClick={close}><X size={18}/></button>
    </div>
    {combined && chat && !atDesk && !['closed', 'opted_out'].includes(chat.status) && <div className="delivery-steps" aria-label="Delivery progress">
      <span className={chat.address_verified ? 'done' : 'current'}>
        {chat.address_verified ? <CheckCircle2 size={15}/> : '1. '}
        {chat.status === 'review' ? 'Check address' : chat.address_verified ? 'Address verified' : 'Correct address'}
      </span>
      <ChevronRight size={14}/>
      <span className={chat.status === 'scheduled' ? 'done' : chat.address_verified ? 'current' : ''}>
        {chat.status === 'scheduled' ? <CheckCircle2 size={15}/> : '2. '}
        {chat.status === 'scheduled' ? 'Scheduled' : 'Delivery time'}
      </span>
    </div>}
    <div className="chat-note">{atDesk
      ? 'Automatic replies are paused. Customer replies go to the desk. Send STOP to opt out.'
      : refusal || item.reason === 'CUSTOMER_REFUSED'
      ? 'Sandbox · A confirmed return stops further delivery attempts. Send STOP to opt out.'
      : item.reason === 'COD_NOT_READY'
      ? 'Sandbox · No money is collected here. Never enter card details, PINs or OTPs. Send STOP to opt out.'
      : combined
      ? 'Sandbox · Address and delivery time need separate confirmations. Send STOP to opt out.'
      : 'Customer view · Confirming a date or sending STOP updates the TMS sandbox. Unknown words are masked.'}</div>
    {editing ? <AddressForm address={chat.address} submit={submit} cancel={() => setEditing(false)} busy={busy}/> : <>
    <div className="transcript" role="log" aria-label="Conversation" ref={log}>
      {chat?.messages.map((message, index) =>
        <div className={'bubble ' + message.sender} key={index}>
          <b>{message.sender === 'agent' ? 'Delivery assistant' : message.sender === 'desk' ? 'Operations desk' : 'Customer'}</b>{message.text}
        </div>)}
      {address && confirm && <div className="address-preview">
        <strong>Delivery available</strong>
        <div>{chat.address.line1}</div><div>Near {chat.address.landmark}</div>
        <div>{chat.address.city} · {chat.address.pincode}</div>
      </div>}
      {payment && confirm && <div className="address-preview">
        <strong>Review payment mode</strong>
        <div>Cash on delivery → Prepaid · ₹{chat.amount}</div>
        <div>Choose Yes to change the sandbox shipment.</div>
      </div>}
      {returning && confirm && <div className="address-preview return-preview">
        <strong>Return to seller</strong>
        <div>{item.brand} · {item.awb}</div>
      </div>}
      {busy && <p role="status">Processing…</p>}
    </div>
    <div className="chat-controls">
      {error ? <><p role="alert">{error}</p><button onClick={() => submit()}>Reload chat</button></> :
        chat && <>
          <div className="chat-info">
            <strong>{statusLabels[chat.queue_status]}</strong>
            {['collecting', 'confirming', 'escalated'].includes(chat.status)
              ? <button disabled={busy} onClick={() => deskAction('takeover')}>Take over</button>
              : <span>{atDesk ? 'Manual replies only' : refusal ? 'Delivery decision' : payment ? 'Payment mode' : address ? 'Address correction' : chat.source === 'model' ? 'Local AI · IST' : 'IST'}</span>}
          </div>
          {(timer?.due_at || atDesk) && <div className="timer-info">
            {timer?.reminded_at && <span>Reminder sent at {clock(timer.reminded_at)} IST</span>}
            {timer?.due_at && <span>{timer.reminded_at ? 'Escalate' : 'Remind'} at {clock(timer.due_at)} IST if no reply</span>}
            {timer?.escalated_at && <span>No reply · Escalated at {clock(timer.escalated_at)} IST</span>}
            {timer?.taken_at && <span>Desk took over at {clock(timer.taken_at)} IST</span>}
          </div>}
          {chat.status === 'human' && <div className="quick" aria-label="Operations desk actions">
            <button disabled={busy} onClick={() => deskAction('desk_ack')}>Send acknowledgement</button>
            <button disabled={busy} onClick={() => deskAction('desk_time')}>Ask delivery time</button>
            <button disabled={busy} onClick={() => deskAction('close')}>End desk chat</button>
          </div>}
          {chat.status === 'prepaid_pending' && <p className="mt-2">
            {chat.link_sent ? 'Link sent by TMS' : 'Link delivery unverified'} · Sandbox only
          </p>}
          {payment && ['pending', 'review', 'prepaid_pending'].includes(chat.status) &&
            <div className="quick">
              <button disabled={busy} onClick={() => submit('/payment-status')}>Check payment status</button>
              {checked && <span role="status">Checked with TMS</span>}
            </div>}
          {chat.status === 'prepaid' && <p className="mt-2">
            {chat.link_generated ? 'Payment link generated by the TMS. ' : ''}Payment unverified.
          </p>}
          {pending && <div className="retry">
            <p>{chat.status === 'opted_out' ? 'Messaging stopped locally. TMS opt-out pending.' :
              returning ? 'Return unverified. Check and retry the same request.' :
              payment ? 'Payment mode unverified. Check and retry the same request.' :
              address ? 'Address change unverified. Check and retry the same request.' :
                'Booking unverified. Check and retry the same request.'}</p>
            <button disabled={busy} onClick={() => submit('/retry')}>Check &amp; retry</button>
          </div>}
          {active && <>
            <div className="quick">
              {address && <button disabled={busy} onClick={() => setEditing(true)}>
                {chat.revision ? 'Edit address' : 'Use address form'}
              </button>}
              {address && chat.issue === 'unavailable' && <button disabled={busy}
                onClick={() => submit('/address', undefined, chat.address)}>Check again</button>}
              {choices.map((value, index) => <button key={value} className={refusal && index === 1 ? 'return-choice' : undefined} disabled={busy} onClick={() => send(value)}>
                {chat.days.includes(value) ? dayFormat.format(new Date(value)) : value}
              </button>)}
              {!refusal &&
                <button className="return-choice" disabled={busy} onClick={() => send(returnLabels[1])}>{returnLabels[1]}</button>}
            </div>
          </>}
          {(active || atDesk) &&
            <form onSubmit={event => {event.preventDefault(); if (draft.trim() && !busy) send(draft)}}>
              <input ref={input} disabled={busy} autoComplete="off" aria-label="Customer reply" placeholder={atDesk ? 'Simulate customer reply…' : 'Type a reply…'} maxLength={500}
                value={draft} onChange={event => setDraft(event.target.value)}/>
              <button type="submit" aria-label="Send reply" disabled={!draft.trim() || busy}><Send size={17}/></button>
            </form>}
        </>}
    </div>
    </>}
  </>
}
