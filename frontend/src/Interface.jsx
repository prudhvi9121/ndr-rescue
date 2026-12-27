import React from 'react'
import { SearchX } from 'lucide-react'

export function Brand() {
  return <div className="identity">
    <img src="/mark.svg" width="38" height="38" alt=""/>
    <span>NDR Rescue</span>
  </div>
}

export function Avatar({name}) {
  return <span className="avatar" aria-hidden="true">{name.slice(0, 2).toUpperCase()}</span>
}

export function Loading({children}) {
  return <div className="loading" role="status">
    <span className="sr-only">{children}</span>
    <div aria-hidden="true"><i/><i/><i/></div>
  </div>
}

export function Empty({title, children, icon: Icon = SearchX}) {
  return <div className="empty">
    <Icon size={26} aria-hidden="true"/>
    <h3>{title}</h3>
    {children}
  </div>
}

// Used in both current and historical case tables.
export function BrandCell({name}) {
  if (!name) return '—'
  const tone = name.charCodeAt(0) % 5
  return <span className="merchant">
    <span aria-hidden="true" data-tone={tone}>{name[0].toUpperCase()}</span>{name}
  </span>
}

export function Status({status, children}) {
  return <span className={'chat-state ' + (status || 'idle')}>{children || 'Not started'}</span>
}
