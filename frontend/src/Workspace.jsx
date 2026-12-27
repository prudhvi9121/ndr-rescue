import React, { useState, useRef, useEffect } from 'react'
import { LayoutGrid, Truck, MessagesSquare, ChartNoAxesCombined, UsersRound, CalendarDays, ChevronLeft, ChevronRight, Menu, X, Bell, Settings, UserRound, Headset } from 'lucide-react'
import { Brand } from './Interface'
import { TimelineButton } from './Timeline'

export function Workspace({page, user, account, children}) {
  const [slim, setSlim] = useState(false)
  const drawer = useRef(null)
  useEffect(() => {
    // A modal left open on rotation would block the newly visible sidebar.
    const compact = window.matchMedia('(max-width: 900px)')
    const closeDrawer = () => {
      if (!compact.matches && drawer.current.open) drawer.current.close()
    }
    compact.addEventListener('change', closeDrawer)
    return () => compact.removeEventListener('change', closeDrawer)
  }, [])
  const link = (target, label, Icon) =>
    <a href={target} title={label} aria-label={label} aria-current={page === target ? 'page' : undefined}
      onClick={() => drawer.current.close()}><Icon size={18}/><span>{label}</span></a>
  const navigation = <>
    <a className="wordmark" href="#dashboard" aria-label="NDR Rescue home" onClick={() => drawer.current.close()}><Brand/></a>
    <nav aria-label="Operations">
      <small>General</small>
      {link('#dashboard','Dashboard',LayoutGrid)}
      {link('#queue','Deliveries',Truck)}
      {link('#calendar','Calendar',CalendarDays)}
      {link('#conversations','Conversations',MessagesSquare)}
      {user.permissions.includes('analytics') && link('#analytics','Analytics',ChartNoAxesCombined)}
      <small>Tools</small>
      {link('#desk','Operations desk',Headset)}
      <TimelineButton/>
      {user.permissions.includes('users') && link('#staff','Staff accounts',UsersRound)}
    </nav>
    {account}
  </>
  return <div className={'workspace' + (slim ? ' slim' : '')}>
    <aside className="rail">
      <button className="collapse-rail" aria-label={slim ? 'Expand navigation' : 'Collapse navigation'}
        aria-expanded={!slim} onClick={() => setSlim(!slim)}>{slim ? <ChevronRight size={15}/> : <ChevronLeft size={15}/>}</button>
      {navigation}
    </aside>
    <div className="phone-nav">
      <a href="#dashboard"><Brand/></a>
      <button aria-label="Open navigation" onClick={() => drawer.current.showModal()}><Menu size={21}/></button>
    </div>
    <dialog ref={drawer} className="rail drawer" aria-label="Navigation">
      <button className="close-drawer" aria-label="Close navigation" onClick={() => drawer.current.close()}><X size={17}/></button>
      {navigation}
    </dialog>
    {children}
  </div>
}

export function Utilities({user, desk, monitor, prefs, setPrefs}) {
  const [panel, setPanel] = useState('')
  const tools = useRef(null)
  useEffect(() => {
    if (!panel) return
    const outside = e => { if (!tools.current.contains(e.target)) setPanel('') }
    const escape = e => { if (e.key === 'Escape') setPanel('') }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [panel])
  return <div className="utilities" ref={tools} onBlur={e => {if (!e.currentTarget.contains(e.relatedTarget)) setPanel('')}}>
    {[['Account',UserRound],['Alerts',Bell],['Preferences',Settings]].map(([name,Icon]) =>
      <button key={name} title={name} aria-label={name} aria-expanded={name === panel}
        onClick={() => setPanel(name === panel ? '' : name)}>
        <Icon size={18}/>{name === 'Alerts' && (desk > 0 || monitor?.counts?.overdue > 0) && <i/>}
      </button>)}
    {panel && <section className="tool-popover" aria-label={panel}>
      <h2>{panel}</h2>
      {panel === 'Account' && <><b>{user.username}</b><p className="capitalize">{user.role}</p>
        {user.permissions.includes('users') && <a href="#staff">Manage staff accounts ↗</a>}</>}
      {panel === 'Alerts' && <>
        <p>{monitor?.error || (!monitor ? 'Checking TMS…' : monitor.enabled ? 'Monitoring TMS' : 'Outreach paused')}</p>
        {monitor?.counts && <p>{monitor.counts.overdue || 0} overdue outreach cases</p>}
        <a href="#desk">{desk} cases at the operations desk ↗</a></>}
      {panel === 'Preferences' && <>
        {Object.entries({sunday:'Start week on Sunday',clock12:'Use a 12-hour clock'}).map(([key,label]) =>
          <label key={key}><input type="checkbox" checked={prefs[key]} onChange={e => setPrefs({...prefs,[key]:e.target.checked})}/>{label}</label>)}
        <p>Dashboard times are in IST.</p>
      </>}
    </section>}
  </div>
}
