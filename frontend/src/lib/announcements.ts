import { request } from '@/services/api'

/** Announcements (module `sms`, backend apps/events/announcements.py): email and/or SMS to attendees or applicants. */
export type AnnouncementTo = 'guests' | 'applicants'
export type DeliveryStatus = 'queued' | 'sending' | 'sent' | 'failed' | 'no_credits' | 'no_number'

export interface Announcement {
  id: string
  kind: AnnouncementTo
  audience: string
  subject: string
  body: string
  by_email: boolean
  recipients: number
  sms_recipients: number
  sms_text: string
  sms: Record<DeliveryStatus, number>
  sent_by: string
  created_at: string
}

export interface Delivery {
  id: string
  name: string
  email: string
  phone: string
  status: DeliveryStatus
  status_display: string
  reason: string
  credits: number
  attempts: number
  sent_at: string | null
  ticket_id: string | null
  response_id: string | null
}

export interface AnnouncementDraft {
  to: AnnouncementTo
  audience: string
  ids?: string[]
  subject: string
  body: string
  email: boolean
  sms: boolean
}

export interface AnnouncementQuote {
  people: number
  recipients: number
  sms_recipients: number
  sms_segments?: number
  sms_credits?: number
  sms_balance?: number
  sms_ready?: boolean
  sms_no_number?: number
}

const post = <T,>(url: string, body: unknown) => request<T>(url, { method: 'POST', body: JSON.stringify(body) })

export const announcementsApi = {
  list: (eventId: string) => request<Announcement[]>(`/events/${eventId}/announcements/`),
  quote: (eventId: string, d: AnnouncementDraft) => post<AnnouncementQuote>(`/events/${eventId}/announcements/`, { ...d, dry_run: true }),
  send: (eventId: string, d: AnnouncementDraft) => post<Announcement>(`/events/${eventId}/announcements/`, d),
  deliveries: (eventId: string, id: string) => request<{ counts: Record<DeliveryStatus, number>; results: Delivery[] }>(`/events/${eventId}/announcements/${id}/deliveries/`),
  resendQuote: (eventId: string, id: string, ids?: string[]) =>
    post<{ count: number; sms_credits: number; sms_balance: number }>(`/events/${eventId}/announcements/${id}/resend/`, { ids, dry_run: true }),
  resend: (eventId: string, id: string, ids?: string[]) => post<{ queued: number; sms_credits: number }>(`/events/${eventId}/announcements/${id}/resend/`, { ids }),
}

export const DELIVERY: Record<DeliveryStatus, { label: string; tone: 'neutral' | 'success' | 'warning' | 'danger' | 'info' }> = {
  queued: { label: 'Waiting', tone: 'info' },
  sending: { label: 'Sending', tone: 'info' },
  sent: { label: 'Sent', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
  no_credits: { label: 'Not enough credits', tone: 'warning' },
  no_number: { label: 'No mobile number', tone: 'neutral' },
}

export const RESENDABLE: DeliveryStatus[] = ['failed', 'no_credits']

export const isInFlight = (c: Record<DeliveryStatus, number>) => (c.queued ?? 0) + (c.sending ?? 0) > 0

export function audienceLabel(kind: AnnouncementTo, a: string, ticketTypes: { id: string; name: string }[] = []): string {
  if (a === 'selected') return kind === 'applicants' ? 'Picked applicants' : 'Picked attendees'
  if (kind === 'applicants') {
    return { all: 'All applicants', pending: 'Applicants to review', accepted: 'Accepted applicants', rejected: 'Applicants not selected' }[a] ?? a
  }
  if (a === 'all') return 'All attendees'
  if (a === 'not_arrived') return 'Attendees not arrived yet'
  if (a === 'inside') return 'Attendees inside now'
  if (a.startsWith('tag:')) return `Attendees tagged ${a.slice(4)}`
  if (a.startsWith('type:')) return `${ticketTypes.find((t) => t.id === a.slice(5))?.name ?? 'One ticket type'} holders`
  return a
}

/** Nepali (Unicode) text fits 70 characters per SMS instead of 160, so it uses about twice the credits. */
export const isUnicode = (text: string) => [...text].some((c) => c.charCodeAt(0) > 127)
