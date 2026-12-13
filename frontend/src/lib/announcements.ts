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
  /** An event reminder Eventlaya sent by itself */
  automatic: boolean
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
  /** One person's SMS with the fill-ins done, as an example */
  sms_sample?: string
  sms_sample_length?: number
}

export interface MessageTemplate {
  id: string
  name: string
  kind: 'any' | AnnouncementTo
  subject: string
  body: string
  updated_at: string
}

/** Fill-ins: each person gets their own. Some only make sense for attendees or for applicants. */
export const FILL_INS: { key: string; label: string; for: 'any' | AnnouncementTo }[] = [
  { key: '{name}', label: 'First name', for: 'any' },
  { key: '{event}', label: 'Event', for: 'any' },
  { key: '{pass_link}', label: 'Pass link', for: 'guests' }, // email only: SMS carry no links
  { key: '{ticket_no}', label: 'Ticket no.', for: 'guests' },
  { key: '{app_no}', label: 'Application no.', for: 'applicants' },
]

const post = <T,>(url: string, body: unknown) => request<T>(url, { method: 'POST', body: JSON.stringify(body) })

export const announcementsApi = {
  list: (eventId: string) => request<Announcement[]>(`/events/${eventId}/announcements/`),
  quote: (eventId: string, d: AnnouncementDraft) => post<AnnouncementQuote>(`/events/${eventId}/announcements/`, { ...d, dry_run: true }),
  send: (eventId: string, d: AnnouncementDraft) => post<Announcement>(`/events/${eventId}/announcements/`, d),
  deliveries: (eventId: string, id: string) =>
    request<{ message: Announcement; counts: Record<DeliveryStatus, number>; results: Delivery[] }>(`/events/${eventId}/announcements/${id}/deliveries/`),
  resendQuote: (eventId: string, id: string, ids?: string[]) =>
    post<{ count: number; sms_credits: number; sms_balance: number }>(`/events/${eventId}/announcements/${id}/resend/`, { ids, dry_run: true }),
  templates: () => request<MessageTemplate[]>('/events/announcement-templates/'),
  saveTemplate: (t: Pick<MessageTemplate, 'name' | 'kind' | 'subject' | 'body'>) => post<MessageTemplate>('/events/announcement-templates/', t),
  deleteTemplate: (id: string) => request<void>(`/events/announcement-templates/${id}/`, { method: 'DELETE' }),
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

/** What the Attendees / Applications shortcuts pass to /app/announcements/new (router state, so long lists of ids
 *  stay out of the address). */
export interface ComposeState {
  /** The event the people were picked in: picked ids only apply to that event */
  eventId?: string
  to?: AnnouncementTo
  audience?: string
  ids?: string[]
  /** "Hari Rai" or "3 attendees" */
  pickedLabel?: string
  /** Start with SMS only (the "Send SMS" row action) */
  smsOnly?: boolean
  /** Guest tags from the Attendees list, for the "Who" choices */
  tags?: string[]
  /** Where the organizer came from, for the back link */
  from?: { href: string; label: string }
}
