import { ReactNode, useEffect, useState } from 'react'
export const P = ['Alert', 'Coarse', 'Fine', 'Background'], C = ['#D65B4A', '#D69A35', '#3C8C87', '#8B948D']
export const clock = (t: number | null | undefined) => t == null ? 'N/A' : (t / 3600).toFixed(1) + ' h'
export const get = <T,>(u: string): Promise<T> => fetch(u).then(r => { if (!r.ok) throw new Error(u); return r.json() })
export function useGet<T>(url: string, dep: unknown, start: T) {
  const [v, set] = useState<T>(start)
  useEffect(() => { let live = true; get<T>(url).then(x => live && set(x)).catch(() => {}); return () => { live = false } }, [url, dep])
  return v
}
export function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  if (!rows.length) return <p>Nothing yet. Press Start or Step.</p>
  return <table><tbody><tr>{head.map(h => <th key={h}>{h}</th>)}</tr>
    {rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} data-l={head[j]}>{v ?? 'N/A'}</td>)}</tr>)}</tbody></table>
}
export const Bar = ({ label, value, max, color }: { label: string; value: number | null; max: number; color: string }) =>
  <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}><span style={{ width: 90 }}>{label}</span>
    <span style={{ flex: 1, background: '#eee' }}><span style={{ display: 'block', height: 12, width: `${100 * (value ?? 0) / max}%`, background: color }} /></span>
    <span style={{ width: 52 }}>{value ?? 'N/A'}</span></div>
export const Lines = ({ series, max }: { series: [number[], string][]; max: number }) =>
  <svg viewBox="0 0 300 80" role="img">{series.map(([v, c]) => <polyline key={c} fill="none" stroke={c} strokeWidth={1.5} points={v.map((y, i) => `${i * 5},${80 - y / max * 75}`).join(' ')} />)}</svg>
