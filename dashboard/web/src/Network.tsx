import { PointerEvent, useEffect, useRef, useState } from 'react'
import { C, P, Table } from './ui'
import { Message } from './types'
export function Network({ m, sel, pick, speed }: { m: Message; sel: number; pick: (d: number) => void; speed: number }) {
  const s = m.state, svg = useRef<SVGSVGElement>(null), dots = useRef<SVGGElement>(null), drag = useRef<[number, number] | null>(null)
  const [box, setBox] = useState([0, 0, 600, 340]), [gw, setGw] = useState(false), [nd, setNd] = useState(''), [nc, setNc] = useState('')
  const pos = (i: number) => [70, (i + .5) * 340 / s.n]
  useEffect(() => {
    if (matchMedia('(prefers-reduced-motion:reduce)').matches) return
    const fly = (tag: string, attrs: Record<string, string>, from: number[], to: number[], duration: number, delay: number) => {
      const el = document.createElementNS('http://www.w3.org/2000/svg', tag)
      Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v))
      el.style.opacity = '0'; dots.current!.append(el)
      el.animate([from, to].map(([x, y]) => ({ transform: `translate(${x}px,${y}px)`, opacity: 1 })), { duration, delay }).onfinish = () => el.remove()
    }
    m.events.filter(e => e.turn && (!nd || e.device === +nd) && (!nc || e.cls === +nc)).slice(0, 30).forEach(e => {
      const a = pos(e.device - 1), end = e.status === 'lost' ? .55 : 1
      fly('circle', { r: '6', fill: C[e.cls] }, a, [a[0] + (510 - a[0]) * end, a[1] + (170 - a[1]) * end], 900 / speed, e.turn! * 60)
      if (e.status === 'acked') fly('rect', { width: '8', height: '8', fill: '#4C956C' }, [510, 170], a, 700 / speed, 900 / speed + e.turn! * 60)
    })
  }, [m.run, m.seq])
  const zoom = (f: number) => setBox(b => { const w = Math.min(1200, Math.max(150, b[2] * f)), h = w * 340 / 600; return [b[0] + (b[2] - w) / 2, b[1] + (b[3] - h) / 2, w, h] })
  const move = (e: PointerEvent) => {
    if (!drag.current) return
    const k = 1 / svg.current!.getScreenCTM()!.a, dx = (e.clientX - drag.current[0]) * k, dy = (e.clientY - drag.current[1]) * k
    drag.current = [e.clientX, e.clientY]; setBox(b => [b[0] - dx, b[1] - dy, b[2], b[3]])
  }
  return <>
    <h2>Network, latest window</h2>
    <select aria-label="Sensor traffic" value={nd} onChange={e => setNd(e.target.value)}><option value="">All sensors</option>{s.devices.map(d => <option key={d.id} value={d.id}>Sensor {d.id}</option>)}</select>{' '}
    <select aria-label="Priority traffic" value={nc} onChange={e => setNc(e.target.value)}><option value="">All priorities</option>{P.map((p, i) => <option key={p} value={i}>{p}</option>)}</select>{' '}
    <button id="zin" onClick={() => zoom(.8)}>Zoom in</button> <button onClick={() => zoom(1.25)}>Zoom out</button> <button id="zfit" onClick={() => setBox([0, 0, 600, 340])}>Fit</button>
    <p>Drag to move. Hover a node for a summary, select the gateway for details.</p>
    <svg id="net" ref={svg} viewBox={box.join(' ')} style={{ touchAction: 'none', cursor: 'grab' }} onPointerDown={e => { drag.current = [e.clientX, e.clientY] }} onPointerMove={move} onPointerUp={() => { drag.current = null }} onPointerLeave={() => { drag.current = null }}>
      {s.devices.map((d, i) => { const [x, y] = pos(i); return <g key={d.id} className="node" tabIndex={0} onClick={() => pick(d.id)} onKeyDown={e => e.key === 'Enter' && pick(d.id)}>
        <title>{`Sensor ${d.id}: sent ${d.sent}, ACKed ${d.acked}, queued ${d.queue.length}`}</title>
        <line x1={x} y1={y} x2={510} y2={170} stroke="#d9dcd6" strokeWidth={2} />
        <circle cx={x} cy={y} r={18} fill={d.id === sel ? '#287A59' : '#fff'} stroke="#287A59" strokeWidth={3} />
        <text x={x + 26} y={y - 8}>Sensor {d.id}, {d.levels.at(-1)?.toFixed(2) ?? 'N/A'} m</text></g> })}
      <g id="gw" tabIndex={0} style={{ cursor: 'pointer' }} onClick={() => setGw(!gw)} onKeyDown={e => e.key === 'Enter' && setGw(!gw)}><title>Gateway: select for details</title>
        <rect x={510} y={135} width={80} height={70} rx={6} fill="#202923" /><text x={550} y={175} textAnchor="middle" fill="#fff">Gateway</text></g>
      <g ref={dots} />
    </svg>
    <div id="gwd">{gw && <><p>Policy {s.policy}. Window {s.budget} B. Security log entries (last 30): {s.security.length}.</p>
      <Table head={['Sensor', 'Curve points held', 'Frames ACKed by sensor']} rows={s.devices.map(d => [d.id, d.points, d.acked])} /></>}</div>
  </>
}
