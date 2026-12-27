import React, { useEffect, useRef, useState } from 'react'
import { Package, Truck, MapPin, Navigation, ArrowRight, Eye, EyeOff, LogOut, UserRound, UserPlus, X, LockKeyhole, KeyRound, LoaderCircle, PencilLine, ShieldCheck, ChartNoAxesCombined, Headset } from 'lucide-react'
import { apiFetch, send } from './api'
import { Avatar, Brand, Loading } from './Interface'

const roles = {
  agent: 'Handle deliveries and take over conversations.',
  supervisor: 'Agent access plus analytics and TMS refresh.',
  admin: 'Supervisor access plus staff account management.',
}

function Password({label = 'Password', name = 'password', login = false, optional = false, disabled = false, visibility}) {
  const localVisibility = useState(false)
  const [visible, setVisible] = visibility ?? localVisibility
  const Icon = visible ? EyeOff : Eye
  return <div>
    <label htmlFor={name}>{label}</label>
    <div className="field-control password-field">
      <LockKeyhole size={17} aria-hidden="true"/>
      <input id={name} name={name} disabled={disabled} required={!optional} type={visible ? 'text' : 'password'}
        placeholder={login ? 'Enter your password' : 'At least 15 characters'}
        minLength={login ? 1 : 15} maxLength={128} autoComplete={login ? 'current-password' : 'new-password'}/>
      <button type="button" disabled={disabled} aria-label={(visible ? 'Hide ' : 'Show ') + label.toLowerCase()}
        onClick={() => setVisible(!visible)}><Icon size={17}/></button>
    </div>
    {!login && name !== 'confirm' && <p>Use 15 to 128 characters.{optional && ' Leave blank to keep the current password.'}</p>}
  </div>
}

function Username({disabled = false}) {
  return <label>Username
    <span className="field-control">
      <UserRound size={17} aria-hidden="true"/>
      <input id="username" name="username" disabled={disabled} placeholder="Enter your username" required autoComplete="username" autoCapitalize="none" spellCheck="false"
      pattern="[a-zA-Z0-9][a-zA-Z0-9._\-]{2,47}"
      title="Use 3–48 letters, numbers, dots, hyphens or underscores. Start with a letter or number."/>
    </span>
  </label>
}

function PasswordTools({user, back, completed}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const required = user.must_change
  async function submit(event) {
    event.preventDefault()
    const {confirm, ...data} = Object.fromEntries(new FormData(event.currentTarget))
    if (confirm !== data.new_password) return setError('The new passwords do not match.')
    setBusy(true)
    setError('')
    try {
      await send('/api/auth/change-password', data)
      completed()
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  return <main className="signin security-page">
    <section className="login-card">
      <Brand/>
      <h1>{required ? 'Set your password' : 'Change password'}</h1>
      <strong className="security-name">{user.username}</strong>
      <p>{required ? 'Enter the temporary password you just used, then choose a private password to unlock your workspace.'
        : 'Changing your password signs you out on all devices.'}</p>
      <form className="staff-form" onSubmit={submit}>
        <Password login name="current_password" label={required ? 'Temporary password' : 'Current password'}/>
        <Password name="new_password" label="New password"/>
        <Password name="confirm" label="Confirm new password"/>
        {error && <p role="alert">{error}</p>}
        <button className="staff-action" disabled={busy}>{busy ? 'Saving…' : 'Save password'}</button>
      </form>
      <button className="auth-link" disabled={busy} onClick={back}>
        {required ? 'Sign out' : 'Back to workspace'}
      </button>
    </section>
  </main>
}

function SignInForm({busy, error, onSubmit}) {
  const form = useRef(null)
  const [choosing, setChoosing] = useState(false)
  const visibility = useState(false)
  const [hint, setHint] = useState('')
  const canChoose = window.isSecureContext && window.PasswordCredential && window.navigator.credentials?.get

  async function autofill() {
    setChoosing(true)
    setHint('')
    // Only ask for credentials saved for this site after an explicit user action.
    // Mask the password even if the user previously revealed a typed value.
    visibility[1](false)
    const fields = form.current.elements
    try {
      const login = await window.navigator.credentials.get({password:true, mediation:'required'})
      if (!form.current) return
      if (login?.type !== 'password' || !login.id || !login.password) {
        setHint('No login selected. Choose a saved username or enter your details.')
        return
      }
      fields.username.value = login.id
      fields.password.value = login.password
      setHint('Login filled. Select Sign in to continue.')
    } catch {
      setHint('Select a saved login in the username field or enter your details.')
    } finally {
      setChoosing(false)
    }
  }

  return <form ref={form} className="staff-form" method="post" autoComplete="on" onSubmit={onSubmit}
    onInput={() => setHint('')}>
    <Username disabled={choosing}/>
    <Password login disabled={choosing} visibility={visibility}/>
    {canChoose && <button className="saved-login" type="button" disabled={busy || choosing} onClick={autofill}>
      <KeyRound size={16}/>{choosing ? 'Choosing login…' : 'Use saved login'}
    </button>}
    {hint && <p role="status">{hint}</p>}
    {error && <p role="alert">{error}</p>}
    <button className="staff-action" disabled={busy || choosing}>{busy ? <><LoaderCircle size={18} className="animate-spin"/>Signing in…</> : <>Sign in<ArrowRight size={18}/></>}</button>
  </form>
}

const panelRoles = [
  ['admin', 'Admin', 'Manage staff, analytics and deliveries', ShieldCheck, 'rose'],
  ['supervisor', 'Supervisor', 'Review analytics and oversee deliveries', ChartNoAxesCombined, 'butter'],
  ['agent', 'Agent', 'Handle failed deliveries and chats', Headset, 'sky'],
]

function RolePicker({enter, busy, error}) {
  const [selected, setSelected] = useState('')
  return <div className="role-picker">
    {panelRoles.map(([role, name, description, Icon, color]) =>
      <button key={role} type="button" disabled={busy} aria-label={'Continue as ' + name}
        onClick={event => { setSelected(role); enter(event, role) }}>
        <span className={color}><Icon size={23}/></span>
        <span><strong>{name}</strong><small>{description}</small></span>
        {busy && selected === role ? <LoaderCircle className="animate-spin" size={18}/> : <ArrowRight size={18}/>}
      </button>)}
    {error && <p role="alert">{error}</p>}
  </div>
}

export function StaffSession({dashboard: Dashboard}) {
  const [user, setUser] = useState(undefined)
  const [panel, setPanel] = useState(false)
  const [personal, setPersonal] = useState(false)
  const [security, setSecurity] = useState(false)
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const channel = useRef(null)
  useEffect(() => {
    function ended() {
      setSecurity(false)
      setUser(null)
      setError('Your session has ended. Choose a role or sign in again.')
    }
    window.addEventListener('session-ended', ended)
    // A new identity in another tab must also clear the previous user's case data.
    if ('BroadcastChannel' in window) {
      channel.current = new BroadcastChannel('ndr-staff')
      channel.current.onmessage = () => location.reload()
    }
    async function restore() {
      try {
        const [response, options] = await Promise.all([apiFetch('/api/auth/me'), apiFetch('/api/auth/panel')])
        if (options.ok) setPanel((await options.json()).enabled)
        if (response.status === 401) { setError(''); setUser(null); return }
        if (!response.ok) throw new Error()
        setUser(await response.json())
      } catch {
        setError('Cannot connect to the operations API. Check that FastAPI is running.')
        setUser(null)
      }
    }
    restore()
    return () => {
      window.removeEventListener('session-ended', ended)
      channel.current?.close()
    }
  }, [])

  async function changeSession(event, role) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setNotice('')
    try {
      if (user) {
        await send('/api/auth/logout')
        location.hash = 'dashboard'
        setError('')
        setPersonal(false)
        setUser(null)
      } else if (role) {
        const member = await send('/api/auth/panel', {role})
        location.hash = 'dashboard'
        setError('')
        setUser(member)
      } else {
        const credentials = Object.fromEntries(new FormData(event.currentTarget))
        const staff = await send('/api/auth/login', credentials)
        if (!location.hash) location.hash = 'dashboard'
        setUser(staff)
      }
      channel.current?.postMessage('changed')
    } catch (err) {
      setError(err.message || 'Could not reach the API. Try again.')
    } finally { setBusy(false) }
  }

  if (user === undefined) return <main className="session-loading"><Brand/><Loading>Checking your session…</Loading></main>
  if (user && (security || user.must_change)) return <>
    {error && <p role="alert">{error}</p>}
    <PasswordTools user={user} back={user?.must_change ? changeSession : () => setSecurity(false)}
      completed={() => {
        setSecurity(false)
        setUser(null)
        setPersonal(true)
        setError('')
        setNotice('Password saved. Sign in again with your new password.')
        channel.current?.postMessage('changed')
      }}/>
  </>
  if (user) return <>
    {error && <p role="alert" className="text-center p-2">Sign out failed. {error}</p>}
    <Dashboard user={user} openSecurity={() => setSecurity(true)} account={<div className="account">
      <Avatar name={user.username}/>
      <span className="profile" title={user.username}><strong>{user.username}</strong>{user.role}</span>
      {!user.panel && <button className="exit" title="Change password" aria-label="Change password" onClick={() => setSecurity(true)}><KeyRound size={17}/><span>Change password</span></button>}
      <button className="exit" title={user.panel ? 'Switch role' : 'Sign out'} aria-label={user.panel ? 'Switch role' : 'Sign out'} disabled={busy} onClick={changeSession}>
        <LogOut size={17}/><span>{user.panel ? 'Switch role' : 'Sign out'}</span>
      </button>
    </div>}/>
  </>
  const picking = panel && !personal
  return <main className="signin">
    <div className="sign-art" aria-hidden="true">
      <div className="butter"><Truck/></div><div className="rose"><Package/></div>
      <div className="olive"><MapPin/></div><div className="sky"><i className="star cutout"/><Navigation/></div>
    </div>
    <section className="login-card" aria-label={picking ? 'Choose a role' : 'Staff sign in'}>
      <Brand/>
      <h1>{picking ? 'Choose your role' : 'Welcome back'}</h1>
      <p>{picking ? 'Open the live TMS sandbox. Changes affect shared shipments.' : 'Sign in to your delivery operations workspace.'}</p>
      {notice && <p role="status" className="auth-notice">{notice}</p>}
      {picking ? <RolePicker enter={changeSession} busy={busy} error={error}/> :
        <SignInForm busy={busy} error={error} onSubmit={changeSession}/>}
      {panel && <button type="button" className="auth-link" disabled={busy}
        onClick={() => {setError(''); setNotice(''); setPersonal(!personal)}}>
        {picking ? 'Staff sign-in' : 'Back to role selection'}
      </button>}
    </section>
  </main>
}

function AccountEditor({item, self, close, onSave}) {
  const dialog = useRef(null)
  const [role, setRole] = useState(item.role || 'agent')
  const [enabled, setEnabled] = useState(item.enabled ?? true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => { dialog.current.showModal() }, [])
  async function save(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const data = {}
    if (form.get('password')) data.password = form.get('password')
    if (!item.id) data.username = form.get('username')
    if (role !== item.role) data.role = role
    if (item.id && enabled !== item.enabled) data.enabled = enabled
    setBusy(true)
    try {
      const path = '/api/admin/users' + (item.id ? '/' + item.id : '')
      onSave(await send(path, data, item.id ? 'PATCH' : 'POST'))
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  return <dialog ref={dialog} className="staff-editor" onClose={close} aria-labelledby="edit-title">
    <div className="flex justify-between items-center gap-3">
      <h2 id="edit-title">{item.id ? 'Edit ' + item.username : 'Add staff member'}</h2>
      <button type="button" onClick={close} aria-label="Close"><X size={16}/></button>
    </div>
    <form className="staff-form" onSubmit={save}>
      {!item.id && <Username/>}
      {!self && <label>Role
        <select value={role} onChange={e => setRole(e.target.value)}>
          {Object.keys(roles).map(key => <option key={key} value={key}>{key}</option>)}
        </select>
        <p>{roles[role]}</p>
      </label>}
      {item.id && !self && <label>Access
        <select value={String(enabled)} onChange={e => setEnabled(e.target.value === 'true')}>
          <option value="true">Enabled</option><option value="false">Disabled</option>
        </select>
      </label>}
      <Password label="Temporary password" optional={!!item.id}/>
      <p>Staff must replace a temporary password at their next sign-in.</p>
      {item.id && <p>Saving changes signs {self ? 'you' : 'this staff member'} out of all sessions.</p>}
      {error && <p role="alert">{error}</p>}
      <button className="staff-action" disabled={busy}>{item.id ? 'Save changes' : 'Create account'}</button>
    </form>
  </dialog>
}

export function Staff({user, openSecurity}) {
  const [users, setUsers] = useState(null)
  const [editing, setEditing] = useState(null)
  const [notice, setNotice] = useState('')
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    apiFetch('/api/admin/users').then(response => {
      if (!response.ok) throw new Error()
      return response.json()
    }).then(setUsers).catch(() => setFailed(true))
  }, [])
  function saved(item) {
    if (item.id === user.id) { location.reload(); return }
    setNotice(item.username + (editing.id ? ' updated. Previous sessions ended.' : ' can now sign in.'))
    setUsers([...users.filter(row => row.id !== item.id), item].sort((a,b) => a.username.localeCompare(b.username)))
    setEditing(null)
  }
  return <main className="wrap staff">
    <div className="heading flex justify-between items-center flex-wrap gap-3">
      <div><h1>Staff accounts</h1><p>Manage roles and access to the delivery desk.</p></div>
      <button className="staff-action" disabled={!users} onClick={() => setEditing({})}><UserPlus size={16}/>Add staff</button>
    </div>
    {failed ? <p role="alert">Cannot load staff accounts. Reload to retry.</p> : !users ? <Loading>Loading accounts…</Loading> : <>
      {notice && <p className="mb-4" role="status">{notice}</p>}
      <section className="panel directory">
        <div className="toolbar"><h2>Team members <span>{users.length}</span></h2></div>
        <table>
          <thead><tr><th>Username</th><th>Role</th><th>Access</th><th>Account</th></tr></thead>
          <tbody>{users.map(row => <tr key={row.id}>
            <td><span className="member"><Avatar name={row.username}/><strong>{row.username}</strong>{row.id === user.id && <small>You</small>}</span></td>
            <td className="capitalize">{row.role}</td>
            <td><span className={'chat-state ' + (row.enabled ? 'scheduled' : 'idle')}>{row.enabled ? 'Enabled' : 'Disabled'}</span></td>
            <td><button onClick={() => row.id === user.id ? openSecurity() : setEditing(row)} aria-label={row.id === user.id ? 'Change password' : 'Edit ' + row.username}>
              {row.id === user.id ? <><KeyRound size={15}/>Change password</> : <><PencilLine size={15}/>Edit</>}</button></td>
          </tr>)}</tbody>
        </table>
      </section>
      <div className="role-guide">
        {Object.entries(roles).map(([role, text]) => <article key={role}>
          <h3><ShieldCheck size={17}/>{role}</h3><p>{text}</p>
        </article>)}
      </div>
    </>}
    {editing && <AccountEditor item={editing} self={user.id === editing.id} close={() => setEditing(null)} onSave={saved}/>}
  </main>
}
