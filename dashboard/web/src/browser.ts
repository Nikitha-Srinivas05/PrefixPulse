// Replaces the server with a worker, so the React app needs no changes.
export function install() {
  const worker = new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' })
  const waiting = new Map<number, (r: Response) => void>(), sockets = new Set<LocalSocket>()
  let next = 0, last = ''
  class LocalSocket {
    onmessage?: (e: { data: string }) => void
    onclose?: () => void
    constructor() { sockets.add(this); setTimeout(() => last && this.onmessage?.({ data: last })) }
    close() { sockets.delete(this); setTimeout(() => this.onclose?.()) }
  }
  worker.onmessage = ({ data }) => {
    if (data.error) document.getElementById('root')!.textContent = 'Could not load the simulator: ' + data.error
    else if (data.live) { last = data.live; sockets.forEach(s => s.onmessage?.({ data: last })) }
    else { waiting.get(data.id)?.(new Response(data.json, { status: data.status ?? 200 })); waiting.delete(data.id) }
  }
  worker.postMessage({ zip: new URL('sim.zip', document.baseURI).href })
  window.WebSocket = LocalSocket as any
  window.fetch = (url: any, init?: RequestInit) => new Promise(resolve => {
    waiting.set(++next, resolve)
    worker.postMessage({ id: next, url: String(url), body: init?.body })
  })
}
