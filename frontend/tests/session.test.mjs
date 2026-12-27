import test from 'node:test'
import assert from 'node:assert/strict'

test('old evaluator links still route sign-in and dashboard data through the staff API', async t => {
  globalThis.window = {location:{search:'?demo=1'}}
  const {apiFetch, send} = await import('../src/api.js')
  const credentials = {username:'admin', password:'test-only'}
  const network = t.mock.method(globalThis, 'fetch', async (path, options) => {
    assert.equal(options.headers['X-NDR-Request'], '1')
    if (path === '/api/auth/login') {
      assert.equal(options.method, 'POST')
      assert.deepEqual(JSON.parse(options.body), credentials)
      return Response.json({role:'admin'})
    }
    assert.equal(path, '/api/cases')
    return Response.json({cases:[{awb:'from-server'}]})
  })
  assert.equal((await send('/api/auth/login', credentials)).role, 'admin')
  const data = await (await apiFetch('/api/cases')).json()
  assert.equal(data.cases[0].awb, 'from-server')
  assert.equal(network.mock.callCount(), 2)
})

test('a delayed unauthorized response cannot sign out the next role', async t => {
  globalThis.window = new EventTarget()
  const {apiFetch, send} = await import('../src/api.js')
  let ended = 0
  window.addEventListener('session-ended', () => ended++)
  const stale = Promise.withResolvers()
  t.mock.method(globalThis, 'fetch', async path => {
    if (path === '/api/cases') return stale.promise
    if (path === '/api/auth/logout') return Response.json({signed_out:true})
    if (path === '/api/auth/panel') return Response.json({role:'agent'})
    return new Response(null, {status:401})
  })
  const pending = apiFetch('/api/cases')
  await send('/api/auth/logout')
  await send('/api/auth/panel', {role:'agent'})
  stale.resolve(new Response(null, {status:401}))
  await pending
  assert.equal(ended, 0)
  await apiFetch('/api/outreach')
  assert.equal(ended, 1)
})
