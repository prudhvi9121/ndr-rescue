// A late dashboard response from a previous role must not end a new session.
let sessionVersion = 0

export async function apiFetch(path, options = {}) {
  const version = sessionVersion
  const response = await fetch(path, {
    ...options,
    cache: 'no-store',
    headers: {...options.headers, 'X-NDR-Request': '1'},
  })
  if (response.ok && options.method === 'POST' && path.startsWith('/api/auth/')) {
    sessionVersion++
  }
  if (response.status === 401 && version === sessionVersion && path !== '/api/auth/login' && path !== '/api/auth/me') {
    window.dispatchEvent(new Event('session-ended'))
  }
  return response
}

export async function send(path, data, method = 'POST') {
  if (path === '/api/auth/logout') sessionVersion++
  const response = await apiFetch(path, {
    method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
  })
  const result = await response.json().catch(() => null)
  if (!response.ok || !result) {
    throw new Error(typeof result?.detail === 'string' ? result.detail : 'Cannot reach the operations API. Try again.')
  }
  return result
}
