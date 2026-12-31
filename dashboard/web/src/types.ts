export type Frame = { id: string; device: number; cls: number; status: string; turn?: number; seq: number; bytes: number; event: number; kind: string; retry: boolean; reason: string; t: number; window: number }
export type Device = { id: number; sent: number; acked: number; lost: number; deferred: number; retries: number; last_ack: number | null; levels: number[]; queue: Frame[]; points: number; events: { id: number; status: string; severity: number }[] }
export type Win = { index: number; t: number; capacity: number; frames: number; requests: number; sent: number; acked: number; items: number; delivered: number }
export type State = { n: number; policy: string; budget: number; done: boolean; outage: number; security_bytes: number; items: number; delivered: number; ack_minutes: number | null; jain_bytes: number; devices: Device[]; windows: Win[]; security: { t: number; device: number; reason: string }[] }
export type Message = { run: string; seq: number; playing: boolean; events: Frame[]; state: State }
export type Wire = Omit<Message, 'state'> & { state?: State; delta?: Partial<Omit<State, 'devices'>> & { windows: Win[]; devices: (Partial<Device> & { id: number })[] } }
