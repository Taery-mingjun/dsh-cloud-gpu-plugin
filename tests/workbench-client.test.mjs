import test from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { WorkbenchClient } from '../lib/index.js'

test('redacts credential-like response fields recursively', async () => {
  const server = createServer((_request, response) => {
    response.writeHead(200, { 'content-type': 'application/json' })
    response.end(JSON.stringify({ ok: true, data: { project: 'demo', access_token: 'private', nested: { api_key: 'private', count: 2 } } }))
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  try {
    const address = server.address()
    const client = new WorkbenchClient('http://127.0.0.1:' + address.port, 2000)
    const value = await client.getJson('/api/health')
    assert.equal(value.data.access_token, '[REDACTED]')
    assert.equal(value.data.nested.api_key, '[REDACTED]')
    assert.equal(value.data.nested.count, 2)
    const leaderboard = await client.getLeaderboardStatus()
    assert.equal(leaderboard.data.data.access_token, '[REDACTED]')
  } finally {
    await new Promise(resolve => server.close(resolve))
  }
})

test('rejects non-loopback targets and non-allowlisted paths', async () => {
  assert.throws(() => new WorkbenchClient('http://192.0.2.1:8199', 2000), /Only loopback/)
  const client = new WorkbenchClient('http://127.0.0.1:8199', 2000)
  await assert.rejects(client.getJson('/api/op'), error => error.code === 'FORBIDDEN')
})

test('classifies an unavailable local service as NOT_READY', async () => {
  const probe = createServer()
  await new Promise(resolve => probe.listen(0, '127.0.0.1', resolve))
  const port = probe.address().port
  await new Promise(resolve => probe.close(resolve))
  const client = new WorkbenchClient('http://127.0.0.1:' + port, 1000)
  await assert.rejects(client.getJson('/api/health'), error => error.code === 'NOT_READY')
})

test('accepts a valid semantic version for capability package lookup', async () => {
  const server = createServer((_request, response) => {
    response.writeHead(200, { 'content-type': 'application/json' })
    response.end(JSON.stringify({ package_id: 'pkg.test', version: '1.2.3' }))
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  try {
    const address = server.address()
    const client = new WorkbenchClient('http://127.0.0.1:' + address.port, 2000)
    const result = await client.getCapabilityPackage('pkg.test', '1.2.3')
    assert.equal(result.version, '1.2.3')
  } finally {
    await new Promise(resolve => server.close(resolve))
  }
})


test('updates the client endpoint after backend port negotiation', async () => {
  const server = createServer((_request, response) => {
    response.writeHead(200, { 'content-type': 'application/json' })
    response.end(JSON.stringify({ ok: true, endpoint: 'resolved' }))
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  try {
    const address = server.address()
    const client = new WorkbenchClient('http://127.0.0.1:8199', 2000)
    client.setBaseUrl('http://127.0.0.1:' + address.port)
    const value = await client.getJson('/api/health')
    assert.equal(value.endpoint, 'resolved')
  } finally {
    await new Promise(resolve => server.close(resolve))
  }
})

test('classifies HTTP 401 as a single login-required state', async () => {
  const server = createServer((_request, response) => {
    response.writeHead(401, { 'content-type': 'application/json' })
    response.end(JSON.stringify({ error: 'login expired' }))
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  try {
    const client = new WorkbenchClient('http://127.0.0.1:' + server.address().port, 2000)
    await assert.rejects(client.getJson('/api/health'), error =>
      error.code === 'UNAUTHORIZED' && /Sign in once/.test(error.remediation))
  } finally {
    await new Promise(resolve => server.close(resolve))
  }
})

test('redacts absolute local paths from response values', async () => {
  const server = createServer((_request, response) => {
    response.writeHead(200, { 'content-type': 'application/json' })
    response.end(JSON.stringify({ unix: '/home/alice/private/file.json', windows: 'C:\\\\Users\\\\Alice\\\\secret.txt' }))
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  try {
    const client = new WorkbenchClient('http://127.0.0.1:' + server.address().port, 2000)
    const value = await client.getJson('/api/health')
    assert.equal(value.unix, '[LOCAL_PATH_REDACTED]')
    assert.equal(value.windows, '[LOCAL_PATH_REDACTED]')
  } finally {
    await new Promise(resolve => server.close(resolve))
  }
})
