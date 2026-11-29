import { request } from '@/services/api'

export type GateKind = 'entry' | 'exit' | 'both'
export type ScanMode = 'gate_in' | 'gate_out'

export interface GateStaff {
  id: string
  staff_id: string
  staff_name: string
  /** Blank for staff added by mobile number only */
  staff_email: string
  staff_phone: string
  /** Temporary staff: when their sign-in stops (null = long-term team member) */
  staff_access_until: string | null
  staff_access_ended: boolean
  gate_id: string | null
  gate_name: string
  is_active: boolean
}

export interface EventGate {
  id: string
  event: string
  name: string
  kind: GateKind
  is_vip: boolean
  is_active: boolean
  order: number
  scans_in_today: number
  scans_out_today: number
  /** Only returned to the event organizer */
  staff?: GateStaff[]
}

export interface MyAssignment {
  id: string
  gate_name: string
  gate: EventGate | null
  event: { id: string; title: string; slug: string; date: string; venue: string }
}

export const gateKindLabel: Record<GateKind, string> = {
  both: 'Entry and exit',
  entry: 'Entry only',
  exit: 'Exit only',
}

export const gateAllows = (kind: GateKind, mode: ScanMode) => kind === 'both' || (kind === 'entry' ? mode === 'gate_in' : mode === 'gate_out')

export const gatesApi = {
  list: (eventId: string) => request<EventGate[]>(`/events/${eventId}/gates/`),
  create: (eventId: string, body: Partial<Pick<EventGate, 'name' | 'kind' | 'is_vip' | 'is_active' | 'order'>>) =>
    request<EventGate>(`/events/${eventId}/gates/`, { method: 'POST', body: JSON.stringify(body) }),
  update: (eventId: string, gateId: string, body: Partial<Pick<EventGate, 'name' | 'kind' | 'is_vip' | 'is_active' | 'order'>>) =>
    request<EventGate>(`/events/${eventId}/gates/${gateId}/`, { method: 'PATCH', body: JSON.stringify(body) }),
  remove: (eventId: string, gateId: string) =>
    request<{ deleted: boolean; deactivated: boolean; message: string }>(`/events/${eventId}/gates/${gateId}/`, { method: 'DELETE' }),
  assignments: (eventId: string) => request<GateStaff[]>(`/events/staff-assign/?event_id=${eventId}`),
  /** [who] is an email or a mobile number. For new people: their name, and 'temporary' = only for this event. */
  assign: (eventId: string, gateId: string, who: string, extra: { staff_name?: string; access?: 'team' | 'temporary' } = {}) =>
    request<GateStaff & { message: string; staff_created: boolean; temporary_password: string | null; sms_sent: boolean; sign_in_id: string }>(
      '/events/staff-assign/',
      { method: 'POST', body: JSON.stringify({ event_id: eventId, gate_id: gateId, staff_email: who, ...extra }) },
    ),
  unassign: (assignmentId: string) =>
    request<{ message: string }>('/events/staff-assign/', { method: 'DELETE', body: JSON.stringify({ assignment_id: assignmentId }) }),
  myAssignment: (eventId?: string) => request<MyAssignment>(`/events/my-assignment/${eventId ? `?event_id=${eventId}` : ''}`),
}

/** How to refer to a staff member in the API and lists: their email, or their mobile number */
export const staffKey = (a: Pick<GateStaff, 'staff_email' | 'staff_phone'>) => a.staff_email || a.staff_phone

/** Nepali mobile (98/97 + 8 digits, optional +977) */
export const isMobileNumber = (v: string) => /^(\+?977)?9[78]\d{8}$/.test(v.replace(/[\s-]/g, ''))
export const isEmail = (v: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)
