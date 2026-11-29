import { request } from '@/services/api'

export interface TeamAssignment {
  id: string
  event_id: string
  event_title: string
  gate_id: string | null
  gate_name: string
  is_active: boolean
}

/** 'team' = long-term member until removed; 'temporary' = sign-in stops at access_until (module temp_staff) */
export type StaffAccess = 'team' | 'temporary'

export interface TeamMember {
  id: string
  name: string
  first_name: string
  last_name: string
  /** Blank for staff added by mobile number only */
  email: string
  phone: string
  /** What they type to sign in: their email, else their mobile number */
  sign_in_id: string
  access: StaffAccess
  access_until: string | null
  access_ended: boolean
  is_active: boolean
  date_joined: string
  last_login: string | null
  assignments: TeamAssignment[]
}

export interface NewTeamMember {
  /** Email or mobile number (at least one) */
  email?: string
  phone?: string
  first_name?: string
  last_name?: string
  /** Leave out to have the server generate a temporary password. */
  password?: string
  access?: StaffAccess
  /** Temporary only; leave out for "12 hours after the event ends" */
  access_until?: string
  /** The event they help with (also puts them on it); needed for temporary without access_until */
  event_id?: string
}

export interface TeamMemberUpdate {
  first_name?: string
  last_name?: string
  phone?: string
  is_active?: boolean
  reset_password?: true
  access?: StaffAccess
  access_until?: string
}

export const TEAM_KEY = ['team'] as const

export const teamApi = {
  list: () => request<TeamMember[]>('/auth/team/'),
  create: (body: NewTeamMember) =>
    request<TeamMember & { message: string; temporary_password: string | null; created: boolean; sms_sent: boolean }>('/auth/team/', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  update: (id: string, body: TeamMemberUpdate) =>
    request<TeamMember & { temporary_password: string | null; sms_sent: boolean }>(`/auth/team/${id}/`, { method: 'PATCH', body: JSON.stringify(body) }),
  remove: (id: string) => request<{ message: string }>(`/auth/team/${id}/`, { method: 'DELETE' }),
}

/** Temporary staff keep access this long after their event ends (matches the API default). */
export const ACCESS_GRACE_HOURS = 12

/** When an event ends, like the API: end date + end time, or the start of the day after its last day. */
export function eventEndsAt(e: { start_date: string; end_date?: string | null; end_time?: string | null }): Date {
  const last = e.end_date || e.start_date
  if (e.end_time) return new Date(`${last}T${e.end_time.slice(0, 5)}`)
  const d = new Date(`${last}T00:00`)
  d.setDate(d.getDate() + 1)
  return d
}

export const defaultAccessUntil = (e: Parameters<typeof eventEndsAt>[0]) =>
  new Date(eventEndsAt(e).getTime() + ACCESS_GRACE_HOURS * 3_600_000)

/** Date → value for <input type="datetime-local"> in the browser's time zone */
export function toLocalInput(d: Date | string | null | undefined) {
  if (!d) return ''
  const date = typeof d === 'string' ? new Date(d) : d
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** "12 Dec, 6:00 pm" */
export const fmtAccessUntil = (iso: string) =>
  new Date(iso).toLocaleString([], { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
