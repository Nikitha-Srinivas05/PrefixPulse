// Runs the Python simulator off the main thread (GitHub Pages build only).
const PY = 'https://cdn.jsdelivr.net/pyodide/v0.26.4/full/'
let timer: number | undefined, api: any
const send = (m: object) => (self as any).postMessage(m)

async function boot(zip: string) {
  const { loadPyodide } = await import(/* @vite-ignore */ PY + 'pyodide.mjs')
  const py = await loadPyodide({ indexURL: PY })
  await py.loadPackage(['numpy', 'cryptography'])
  const r = await fetch(zip)
  if (!r.ok) throw new Error('sim.zip missing')
  py.unpackArchive(await r.arrayBuffer(), 'zip')
  api = py.pyimport('dashboard.browser')
  send({ live: api.publish() })
}

function play() {
  clearTimeout(timer)
  const s = JSON.parse(api.get('/api/snapshot'))
  if (!s.playing) return
  timer = setTimeout(() => { send({ live: api.tick() }); play() }, 1500 / api.S.get('speed'))
}

let ready: Promise<void>
self.onmessage = async (e: MessageEvent) => {
  const { id, url, body, zip } = e.data
  if (zip) { ready = boot(zip).catch(x => send({ error: String(x) })) as Promise<void>; return }
  await ready
  try {
    if (body === undefined) return send({ id, json: api.get(url) })
    const json = api.control(body)
    if (!json) return send({ id, status: 422, json: '{}' })
    send({ live: json })
    send({ id, json })
    if (JSON.parse(body).action !== 'speed') play()
  } catch (x) { send({ id, status: 500, json: JSON.stringify(String(x)) }) }
}
