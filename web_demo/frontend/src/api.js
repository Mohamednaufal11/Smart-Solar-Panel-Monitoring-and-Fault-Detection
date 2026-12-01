async function request(path, options = {}) {
  const response = await fetch(path.startsWith('/api') ? path : `/api${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  })
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`
    try { message = (await response.json()).detail || message } catch { /* keep status */ }
    throw new Error(message)
  }
  return response
}

export async function get(path) { return (await request(path)).json() }
export async function post(path, body) { return (await request(path, { method: 'POST', body: JSON.stringify(body) })).json() }
export async function put(path, body) { return (await request(path, { method: 'PUT', body: JSON.stringify(body) })).json() }
export async function download(path, filename) {
  const response = await request(path)
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  URL.revokeObjectURL(url)
}

export function liveSocketUrl() {
  return `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws/live`
}
