import { ReactNode, useEffect, useRef, useState } from 'react'
import { Bar, C, clock, get, Lines, P, Table, useGet } from './ui'
import { Network } from './Network'
import { Frame, Message, Wire } from './types'
const TABS = 'overview network devices transmissions gateway windows prefix security reliability experiments'.split(' ')

function useLive() {
  const [m, setM] = useState<Message | null>(null), [online, setOnline] = useState(false), last = useRef<Message | null>(null)
  useEffect(() => {
    let ws: WebSocket, stop = false
    const connect = () => {
      let fresh = true
      ws = new WebSocket(location.origin.replace('http', 'ws') + '/ws')
      ws.onmessage = e => {
        const w: Wire = JSON.parse(e.data), old = last.current
        if (!fresh && old && old.run === w.run && w.seq <= old.seq) return
        let state = w.state
        if (w.delta) {
          if (fresh || !old || old.run !== w.run || w.seq !== old.seq + 1) return ws.close()
          const { devices, windows, ...rest } = w.delta, o = old.state
          state = { ...o, ...rest, windows: [...o.windows, ...windows].slice(-60), devices: o.devices.map(d => ({ ...d, ...devices.find(x => x.id === d.id) })) }
        }
        fresh = false; last.current = { ...w, state: state! }; setM(last.current); setOnline(true)
      }
      ws.onclose = () => { setOnline(false); if (!stop) setTimeout(connect, 1000) }
    }
    connect()
    return () => { stop = true; ws.close() }
  }, [])
  return { m, online }
}

export function App() {
  const { m, online } = useLive()
  const [cfg, setCfg] = useState({ n: 3, policy: 'priority', budget: 100, seed: 0, speed: 1 })
  const hash = () => TABS.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'overview'
  const [tab, setTab] = useState(hash), [open, setOpen] = useState(false), [sel, setSel] = useState(1)
  useEffect(() => { const f = () => { setTab(hash()); setOpen(false) }; addEventListener('hashchange', f); return () => removeEventListener('hashchange', f) }, [])
  if (!m) return <p>Connecting to the simulation…</p>
  const post = (action: string, extra = {}) => fetch('/api/control', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ action, ...cfg, device: sel, ...extra }) })
    .then(r => { if (!r.ok) alert('Check the settings: window 40–1000 B, seed 0 or more.') })
  const s = m.state, device = s.devices[sel - 1] ?? s.devices[0]
  const Section = ({ t, children }: { t: string; children: ReactNode }) => <section data-t={t} hidden={!t.split(' ').includes(tab)}>{children}</section>
  const select = (key: 'n' | 'policy' | 'speed', values: (string | number)[]) => <select aria-label={key} value={cfg[key]} onChange={e => {
    const v = key === 'policy' ? e.target.value : +e.target.value
    setCfg({ ...cfg, [key]: v }); if (key === 'speed') post('speed', { speed: v })
  }}>{values.map(v => <option key={v}>{v}</option>)}</select>
  return <>
    <header><h1>PrefixPulse <small>{online ? 'connected' : 'reconnecting'}</small></h1>
      {['start', 'pause', 'step'].map(a => <button key={a} data-a={a} onClick={() => post(a)}>{a[0].toUpperCase() + a.slice(1)}</button>)}
      <label>Speed {select('speed', [.5, 1, 2, 4])}</label><label>Sensors {select('n', [1, 3, 5, 8])}</label>{select('policy', ['priority', 'round_robin', 'own_turn'])}
      {(['budget', 'seed'] as const).map(k => <label key={k}>{k === 'budget' ? 'Window B' : 'Seed'} <input type="number" value={cfg[k]} onChange={e => setCfg({ ...cfg, [k]: +e.target.value })} /></label>)}
      <button onClick={() => post('reset')}>Reset with these settings</button>
      <button onClick={() => confirm('Stop and discard this run?') && post('reset')}>Stop</button></header>
    <button id="menu" aria-expanded={open} onClick={() => setOpen(!open)}>Menu</button>
    <nav id="nav" className={open ? 'open' : ''}>{TABS.map(t => <button key={t} className={t === tab ? 'on' : ''} onClick={() => { location.hash = t; setOpen(false) }}>{t[0].toUpperCase() + t.slice(1)}</button>)}</nav>
    <main>{pages()}</main>
  </>

  function pages() {
    const sum = (k: 'sent' | 'acked' | 'lost' | 'retries' | 'deferred') => s.devices.reduce((a, d) => a + d[k], 0)
    const w = s.windows.at(-1), most = Math.max(1, ...s.windows.map(x => x.items), ...s.windows.map(x => x.sent))
    const queued = s.devices.flatMap(d => d.queue)
    // Called as plain functions so React keeps child state between live updates.
    return <>
      {Section({ t: 'network', children: <Network m={m!} sel={device.id} pick={setSel} speed={cfg.speed} /> })}
      {Section({ t: 'overview', children: <><h2>Overview</h2><Table head={['Measure', 'Value']} rows={[['Run', s.done ? 'Finished' : m!.playing ? 'Running' : 'Paused'], ['Sensors', s.n], ['Sensors with a granted frame in the latest window', s.devices.filter(d => d.queue.some(i => i.turn)).length], ['Gateway link', s.outage ? 'Interrupted (experiment)' : 'Up'], ['Security log entries, last 30', s.security.length], ['Policy', s.policy], ['Frames sent', sum('sent')], ['Frames ACKed', sum('acked')], ['Lost in channel', sum('lost')], ['Retransmissions', sum('retries')], ['Deferrals', sum('deferred')], ['Items planned', s.items], ['Items acknowledged', s.delivered], ['Acknowledged share of planned items', s.items ? Math.round(100 * s.delivered / s.items) + '%' : null], ['Median first planned to ACK, simulated min', s.ack_minutes], ['Last window used', w ? Math.round(100 * (w.frames + w.requests) / w.capacity) + '%' : null], ['Jain, bytes granted', s.jain_bytes]]} />
        <h2>Frames sent (teal) and ACKed (green)</h2><Lines max={most} series={[[s.windows.map(x => x.sent), '#3C8C87'], [s.windows.map(x => x.acked), '#4C956C']]} />
        <h2>Items planned (grey) and acknowledged (green), scale 0 to {most}</h2><Lines max={most} series={[[s.windows.map(x => x.items), '#8B948D'], [s.windows.map(x => x.delivered), '#4C956C']]} />
        <h2>Frames sent per sensor</h2>{s.devices.map(d => <Bar key={d.id} label={`Sensor ${d.id}`} value={d.sent} max={Math.max(1, ...s.devices.map(x => x.sent))} color="#3C8C87" />)}
        <h2>Window used, %</h2><Lines max={100} series={[[s.windows.map(x => 100 * (x.frames + x.requests) / x.capacity), '#287A59']]} /></> })}
      {Section({ t: 'devices', children: <Devices m={m!} sel={device.id} /> })}
      {Section({ t: 'devices prefix', children: <Prefix m={m!} sel={device.id} pick={setSel} /> })}
      {Section({ t: 'transmissions reliability', children: <Transmissions m={m!} /> })}
      {Section({ t: 'gateway', children: <><h2>Scheduler decisions, latest window</h2><Table head={['Frame', 'Priority', 'Result', 'Reason']} rows={[...queued].sort((a, b) => (a.turn ?? 999) - (b.turn ?? 999)).map(i => [i.id, P[i.cls], i.status, i.reason])} /></> })}
      {Section({ t: 'windows gateway', children: <><h2>Communication windows (bytes)</h2><Table head={['Window', 'At', 'Capacity', 'Frames', 'Requests', 'Unused']} rows={s.windows.slice(-8).reverse().map(x => [x.index, clock(x.t), x.capacity, x.frames, x.requests, Math.max(0, x.capacity - x.frames - x.requests)])} /></> })}
      {Section({ t: 'security', children: <><h2>Security</h2><button onClick={() => post('replay')}>Replay selected sensor’s last frame</button> <button onClick={() => post('tamper')}>Tamper with it</button>
        <p>Selected: sensor {device.id}. Counter and tag bytes on granted frames: {s.security_bytes} B (12 B each).</p>
        <Table head={['At', 'Sensor', 'Gateway log']} rows={s.security.slice(-8).reverse().map(e => [clock(e.t), e.device, e.reason])} /></> })}
      {Section({ t: 'security', children: <Attacks /> })}
      {Section({ t: 'reliability', children: <><h2>Per-sensor reliability</h2><p>Outage: every frame in the next 5 windows is lost.</p><button onClick={() => post('outage')}>Interrupt the link for 5 windows</button>
        <p>{s.outage ? `Link down for ${s.outage} more window(s). Press Step or Start.` : 'Link not interrupted.'}</p>
        <Table head={['Sensor', 'Sent', 'ACKed', 'Lost', 'Retries', 'Deferrals', 'Last ACK']} rows={s.devices.map(d => [d.id, d.sent, d.acked, d.lost, d.retries, d.deferred, clock(d.last_ack)])} /></> })}
      {Section({ t: 'experiments', children: <Experiments budget={cfg.budget} /> })}
    </>
  }
}

function Devices({ m, sel }: { m: Message; sel: number }) {
  const d = m.state.devices[sel - 1], hi = Math.max(5, ...d.levels)
  const tl = useGet<{ t: number; what: string; detail: string }[]>(`/api/device/${sel}`, m, [])
  return <><h2>Sensor {sel}</h2><p>Level over the last {d.levels.length} readings, 0 to {hi.toFixed(1)} m</p>
    <svg viewBox="0 0 120 50"><polyline fill="none" stroke="#3C8C87" points={d.levels.map((v, i) => `${i * 2},${50 - v / hi * 50}`).join(' ')} /></svg>
    <p>Sent {d.sent}, ACKed {d.acked}, retries {d.retries}. Last ACK {clock(d.last_ack)}.</p>
    <Table head={['Event', 'State', 'Severity']} rows={d.events.map(e => [e.id, e.status, e.severity])} />
    <h2>Sensor timeline, newest 40 entries</h2><div id="devtl"><Table head={['At', 'What', 'Detail']} rows={tl.map(x => [clock(x.t), x.what, x.detail])} /></div></>
}

type Ev = { event: number; stage: string; bound_m: number | null; missing: string[]; sensed: [number, number][]; rebuilt: [number, number][] }
function Prefix({ m, sel, pick }: { m: Message; sel: number; pick: (d: number) => void }) {
  const events = useGet<Ev[]>(`/api/prefix/${sel}`, m, [])
  return <><h2>Prefix reconstruction</h2><label>Sensor <select value={sel} onChange={e => pick(+e.target.value)}>{m.state.devices.map(d => <option key={d.id}>{d.id}</option>)}</select></label>
    <p>{events.length ? 'Grey: sensed. Red: rebuilt by the gateway.' : 'No event detected yet.'}</p>
    {events.map(e => {
      const all = [...e.sensed, ...e.rebuilt], a = Math.min(...all.map(p => p[0])), b = Math.max(...all.map(p => p[0])), h = Math.max(5, ...all.map(p => p[1]))
      const x = (p: number[]) => (p[0] - a) / (b - a || 1) * 300, y = (p: number[]) => 80 - p[1] / h * 75
      return <div key={e.event}><p>Event {e.event}: {e.stage}. Error bound {e.bound_m ?? 'N/A'} m. Missing: {e.missing.join(', ') || 'nothing'}.</p>
        <svg viewBox="0 0 300 80">{[[e.sensed, '#8B948D'], [e.rebuilt, '#D65B4A']].map(([pts, c]) => <polyline key={c as string} fill="none" stroke={c as string} points={(pts as number[][]).map(p => `${x(p)},${y(p)}`).join(' ')} />)}
          {e.rebuilt.map((p, i) => <circle key={i} r={2} fill="#D65B4A" cx={x(p)} cy={y(p)} />)}</svg></div>
    })}</>
}

type Step = { window: number; windows: number; t: number; frame: string; state: string; retry: boolean; reason: string }
function Transmissions({ m }: { m: Message }) {
  const [f, setF] = useState({ status: '', cls: '', dev: '', kind: '', from: '', to: '' }), [shown, setShown] = useState('')
  const log = useGet<Frame[]>('/api/history', m, []), life = useGet<Step[]>(`/api/lifecycle/${shown || 'none'}`, m, [])
  useEffect(() => setShown(''), [m.run])
  const rows = [...[...log].reverse(), ...m.state.devices.flatMap(d => d.queue).filter(i => i.status === 'deferred')]
    .filter(i => (!f.status || i.status === f.status) && (!f.cls || i.cls === +f.cls) && (!f.dev || i.device === +f.dev) && (!f.kind || i.kind === f.kind) && i.t >= 3600 * +f.from && (!f.to || i.t <= 3600 * +f.to))
  const granted = rows.filter(i => i.turn), count = (c: number) => granted.filter(i => i.cls === c).length
  return <><h2>Transmissions</h2>
    <select aria-label="Status" value={f.status} onChange={e => setF({ ...f, status: e.target.value })}><option value="">All statuses</option>{['acked', 'received', 'lost', 'deferred', 'rejected'].map(x => <option key={x}>{x}</option>)}</select>{' '}
    <select aria-label="Priority" value={f.cls} onChange={e => setF({ ...f, cls: e.target.value })}><option value="">All priorities</option>{P.map((p, i) => <option key={p} value={i}>{p}</option>)}</select>{' '}
    <select aria-label="Device" value={f.dev} onChange={e => setF({ ...f, dev: e.target.value })}><option value="">All sensors</option>{m.state.devices.map(d => <option key={d.id} value={d.id}>Sensor {d.id}</option>)}</select>{' '}
    <select aria-label="Item type" value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}><option value="">All types</option>{['alert', 'curve', 'status', 'background'].map(x => <option key={x}>{x}</option>)}</select>{' '}
    {(['from', 'to'] as const).map(k => <label key={k}>{k} hour <input id={k} type="number" min={0} value={f[k]} onChange={e => setF({ ...f, [k]: e.target.value })} /></label>)}
    <h2>Granted frames by priority</h2>{P.map((p, c) => <Bar key={p} label={p} value={count(c)} max={Math.max(1, ...P.map((_, i) => count(i)))} color={C[c]} />)}
    <p>Select a frame ID to see its lifecycle.</p>
    <div id="life">{shown && <><h2>Lifecycle of the content in frame {shown}</h2><Table head={['Window', 'At', 'Frame', 'State', 'Retry', 'Why']} rows={life.map(x => [x.windows > 1 ? `${x.window} (+${x.windows - 1} more)` : x.window, clock(x.t), x.frame, x.state === 'received' ? 'received, ACK not yet at sensor' : x.state, x.retry ? 'yes' : 'no', x.reason])} /></>}</div>
    <div id="tx"><Table head={['Frame', 'Sensor', 'Priority', 'Type', 'Event', 'Bytes', 'Seq', 'Retry', 'Grant order', 'Result', 'Window', 'At', 'ACK at sensor']} rows={rows.map(i => [<button onClick={() => setShown(i.id)}>{i.id}</button>, i.device, P[i.cls], i.kind, i.event, i.bytes, i.seq, i.retry ? 'yes' : 'no', i.turn ?? 'not granted', i.status, i.window, clock(i.t), i.status === 'acked' ? 'yes' : 'not in this window'])} /></div></>
}

function Attacks() {
  const [r, setR] = useState<{ tried: Record<string, number>; blocked: Record<string, number>; identical: boolean }>(), [busy, setBusy] = useState(false)
  return <><h2>Hostile-run experiment</h2><p>Separate single-sensor simulation (seed 3, 150 B), not the live network.</p>
    <button disabled={busy} onClick={async () => { setBusy(true); setR(await get('/api/attacks')); setBusy(false) }}>{busy ? 'Running…' : 'Run attack experiment'}</button>
    {r && <><Table head={['Attack', 'Tried', 'Blocked']} rows={Object.keys(r.tried).map(k => [k, r.tried[k], r.blocked[k]])} /><p>Gateway data identical to the clean run: {r.identical ? 'yes' : 'no'}</p></>}</>
}

type Result = { policy: string; sensors: number; budget_B: number; critical_pct: number; worst_sensor_pct: number; delay_median_min: number | null; fairness: number; per_sensor: { id: number; critical_pct: number | null; longest_wait: number; starved: number }[] }
const METRICS = [['critical_pct', 'Critical events delivered, % (higher is better)', 100], ['worst_sensor_pct', 'Worst sensor, % (higher is better)', 100], ['delay_median_min', 'Median delay, minutes (lower is better)', 0], ['fairness', 'Jain index, points received (1 is equal)', 1]] as const
const HUE: Record<string, string> = { own_turn: '#8B948D', round_robin: '#3C8C87', priority: '#287A59' }
function Experiments({ budget }: { budget: number }) {
  const [all, setR] = useState<Result[]>([]), [busy, setBusy] = useState(false), [pol, setPol] = useState(''), [num, setNum] = useState('')
  const r = all.filter(x => (!pol || x.policy === pol) && (!num || x.sensors === +num))
  return <><h2>Policy comparison</h2><button disabled={busy} onClick={async () => { setBusy(true); setR(await get(`/api/experiments?budget=${budget}`)); setBusy(false) }}>{busy ? 'Running…' : 'Run 1, 3 and 5 sensors (3 seeds)'}</button>{' '}
    <select aria-label="Show policy" value={pol} onChange={e => setPol(e.target.value)}><option value="">All policies</option>{Object.keys(HUE).map(x => <option key={x}>{x}</option>)}</select>{' '}
    <select aria-label="Show sensor count" value={num} onChange={e => setNum(e.target.value)}><option value="">All sensor counts</option>{[1, 3, 5].map(x => <option key={x}>{x}</option>)}</select>
    {r.length > 0 && <>{METRICS.map(([k, title, max]) => <div key={k}><h2>{title}</h2>{r.map(x => <Bar key={x.policy + x.sensors} label={`${x.sensors}: ${x.policy}`} value={x[k]} max={max || Math.max(1, ...r.map(y => y[k] ?? 0))} color={HUE[x.policy]} />)}</div>)}
      <h2>Exact values</h2><Table head={['Policy', 'Sensors', 'Window B', 'Critical %', 'Worst sensor %', 'Delay, min', 'Jain']} rows={r.map(x => [x.policy, x.sensors, x.budget_B, x.critical_pct, x.worst_sensor_pct, x.delay_median_min, x.fairness])} />
      <h2>Per sensor</h2><Table head={['Policy', 'Sensors', 'Sensor', 'Critical %', 'Longest wait, windows', 'Waits of 3+ windows']} rows={r.flatMap(x => x.per_sensor.map(p => [x.policy, x.sensors, p.id, p.critical_pct, p.longest_wait, p.starved]))} /></>}</>
}
