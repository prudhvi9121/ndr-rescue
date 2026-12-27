import React, { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, MessagesSquare, Search, X } from 'lucide-react'
import { apiFetch } from './api'
import { Chat, statusLabels } from './Chat'
import { TimelineButton } from './Timeline'
import { BrandCell, Status, Loading, Empty } from './Interface'

const endpoint = '/api/history/conversations'
const limit = 20
const languages = {hi: 'Hindi', ta: 'Tamil', en: 'English', hinglish: 'Hinglish'}
const senders = {customer: 'Customer', agent: 'Delivery assistant', desk: 'Operations desk'}
const liveStates = new Set(['collecting', 'reminded', 'confirming', 'awaiting_delivery', 'escalated', 'human',
  'pending', 'prepaid_pending', 'review'])
const format = new Intl.DateTimeFormat('en-IN', {day:'numeric', month:'short', year:'numeric',
  hour:'2-digit', minute:'2-digit', timeZone:'Asia/Kolkata'})
const dateTime = value => value && Number.isFinite(Date.parse(value)) ? format.format(new Date(value)) : '—'

function useHistory(path) {
  const [result, setResult] = useState({})
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    let timer
    async function read() {
      try {
        const response = await apiFetch(path, {signal:controller.signal})
        if (!response.ok) throw new Error()
        const data = await response.json()
        if (!controller.signal.aborted) setResult({path, data})
      } catch {
        if (!controller.signal.aborted) setResult(prev => ({path, error:true, data:prev.path === path ? prev.data : null}))
      }
      if (!controller.signal.aborted) timer = setTimeout(read, 10000)
    }
    timer = setTimeout(read, 150)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [path])
  return result.path === path ? result : {}
}

export function Transcript({ndr, close}) {
  const dialog = useRef(null)
  const [live, setLive] = useState(null)
  const {data, error} = useHistory(live ? null : endpoint + '/' + encodeURIComponent(ndr))
  useEffect(() => { dialog.current.showModal() }, [])
  return <dialog ref={dialog} className={live ? 'conversation' : 'saved-chat'} onClose={close}
    aria-labelledby={live ? 'case-title' : 'transcript-title'}>
    {live ? <Chat existingOnly item={live} close={() => dialog.current.close()}/> : <>
      <div className="saved-head">
        <div><h2 id="transcript-title">{data?.awb || 'Saved conversation'}</h2>
          <p>{ndr}{data?.brand && ' · ' + data.brand}</p></div>
        <button aria-label="Close transcript" onClick={() => dialog.current.close()}><X size={18}/></button>
      </div>
      {error && <p role="alert" className="p-4">Could not refresh this conversation. Retrying…</p>}
      {!data && !error && <Loading>Loading conversation…</Loading>}
      {data && <>
        <div className="saved-info">
          <b>{data.in_queue ? 'In queue' : 'Archived'} · {statusLabels[data.chat_status] || data.chat_status}</b>
          <p>{data.attempt && 'Attempt ' + data.attempt + ' · '}{languages[data.language] || data.language} · {dateTime(data.attempted_at)} IST</p>
          <p>Read-only · {data.messages.length} {data.messages.length === 1 ? 'message' : 'messages'} · Times shown where recorded</p>
        </div>
        <div className="transcript" role="region" tabIndex={0} aria-label="Saved messages">
          {data.messages.map((message, i) => <div className={'bubble ' + message.sender} key={i}>
            <b>{senders[message.sender]}{message.staff && ' · ' + message.staff}</b>
            {message.text}
            {message.at != null && <time>{format.format(new Date(message.at * 1000))} IST</time>}
          </div>)}
          {!data.messages.length && <p>No messages recorded.</p>}
        </div>
        <div className="saved-actions">
          <TimelineButton awb={data.awb}/>
          {!error && data.in_queue && liveStates.has(data.chat_status) &&
            <button className="begin" onClick={() => setLive(data)}><MessagesSquare size={15}/>Open live chat</button>}
        </div>
      </>}
    </>}
  </dialog>
}

export function Conversations() {
  const [query, setQuery] = useState('')
  const [scope, setScope] = useState('all')
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState(null)
  const {data, error} = useHistory(endpoint + '?' + new URLSearchParams({q:query.trim(), scope, offset, limit}))
  useEffect(() => {
    if (data && offset && offset >= data.total) setOffset(0)
  }, [data, offset])
  return <main className="wrap archive">
    <div className="heading">
      <h1>Conversations</h1>
      <p>Review customer messages and staff replies, including archived delivery attempts.</p>
    </div>
    <section className="panel">
      <div className="toolbar">
        <div className="scope" role="group" aria-label="Queue membership">
          {[['all','All chats'],['queue','In queue'],['archived','Archived']].map(([key,label]) =>
            <button key={key} aria-pressed={scope === key} onClick={() => {setScope(key);setOffset(0)}}>{label}</button>)}
        </div>
        <label className="search flex items-center gap-2"><Search size={16}/>
          <input type="search" placeholder="AWB, report ID or brand" aria-label="Search conversations"
            maxLength={120} value={query} onChange={e => {setQuery(e.target.value);setOffset(0)}}/>
        </label>
      </div>
      {error && <p role="alert" className="p-4">Could not refresh conversations. Retrying…</p>}
      {!data && !error && <Loading>Loading conversations…</Loading>}
      {data && (data.items.length ? <>
        <div className="overflow-x-auto"><table>
          <thead><tr>{['Shipment / Report ID','Brand','Failed attempt (IST)','Language','Chat status','Queue',''].map(h =>
            <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{data.items.map(row => <tr key={row.ndr_id} onClick={() => setSelected(row.ndr_id)}>
            <td><button aria-label={'View conversation ' + row.ndr_id}>{row.awb}</button><small>{row.ndr_id}</small></td>
            <td><BrandCell name={row.brand}/></td>
            <td>{dateTime(row.attempted_at)}{row.attempt && <small>Attempt {row.attempt}</small>}</td>
            <td>{languages[row.language] || row.language || '—'}</td>
            <td><Status status={row.chat_status}>{statusLabels[row.chat_status] || row.chat_status}</Status></td>
            <td>{row.in_queue ? 'In queue' : 'Archived'}</td><td><ChevronRight size={16}/></td>
          </tr>)}</tbody>
        </table></div>
        <footer className="flex items-center justify-between">
          <span>{offset+1}–{offset+data.items.length} of {data.total}</span>
          <div className="flex gap-2">
            <button aria-label="Previous page" disabled={!offset} onClick={() => setOffset(offset-limit)}><ChevronLeft size={16}/></button>
            <button aria-label="Next page" disabled={offset+limit>=data.total} onClick={() => setOffset(offset+limit)}><ChevronRight size={16}/></button>
          </div>
        </footer>
      </> : <Empty title={query ? 'No matching conversations' : scope === 'archived' ? 'No archived conversations yet' : 'No saved chats here yet'}>
        {(scope !== 'all' || query) && <button className="reset mt-3" onClick={() => {setScope('all');setQuery('');setOffset(0)}}>Show all conversations</button>}
      </Empty>)}
    </section>
    {selected && <Transcript ndr={selected} close={() => setSelected(null)}/>}
  </main>
}
