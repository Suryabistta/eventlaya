import React, { useMemo, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Armchair, ArrowRight, Download, FileText, Link2, LogIn, LogOut, MessageSquareText, Search, Send, Ticket as TicketIcon, UserCog, X } from 'lucide-react'
import { formatDate } from '@/lib/dates'
import { request, tokenStore, type Ticket } from '@/services/api'
import { AnswerValue, type Answer } from '@/components/ApplicationsCard'
import { GuestEditModal, MessageGuestsModal, type GuestTicket } from '@/components/GuestTools'
import { SeatsModal } from '@/components/SeatsModal'
import type { ComposeState } from '@/lib/announcements'
import { describeScan, postScan, type ScanType } from '@/components/GateScannerComponent'
import { useModuleEnabled } from '@/lib/modules'
import { Badge, Button, Card, CardHeader, EmptyState, Modal, Skeleton, useToast } from '@/components/ui'
import { cn } from '@/lib/utils'

export const ticketStatus: Record<Ticket['status'], { label: string; tone: 'success' | 'warning' | 'neutral' | 'danger' }> = {
  valid: { label: 'Not arrived', tone: 'neutral' },
  checked_in: { label: 'Inside', tone: 'success' },
  checked_out: { label: 'Left', tone: 'warning' },
  cancelled: { label: 'Cancelled', tone: 'danger' },
  reserved: { label: 'Awaiting payment', tone: 'warning' },
}

type StatusFilter = 'all' | Ticket['status']

export const fmtTime = (iso: string, seconds = false) =>
  new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', ...(seconds ? { second: '2-digit' } : {}) })

/** Gate name logged when someone is checked in from the guest list (no gate involved). */
export const GUEST_LIST_GATE = 'Guest list'

const filters: { key: StatusFilter; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'checked_in', label: 'Inside' },
  { key: 'valid', label: 'Not arrived' },
  { key: 'checked_out', label: 'Left' },
]

/** The event's guest list: search, status filters, passes, form answers, guest notes and (optionally) check-in. */
export const AttendeesCard: React.FC<{
  className?: string
  eventId: string
  tickets: Ticket[]
  loading: boolean
  /** Registration-only event: no passes or check-in, so no pass column or arrival statuses */
  formOnly?: boolean
  /** The event has a registration form: each attendee's answers can be opened */
  hasForm?: boolean
  /** Organizer (not gate staff): may message guests */
  canMessage?: boolean
  ticketTypes?: { id: string; name: string }[]
  onOpen: (t: Ticket) => void
  onCopyLink: () => void
  /** Show Check in / Check out on each row (events with passes) */
  canCheckIn?: boolean
  /** Preview: show only this many rows, with a link to the full list */
  limit?: number
  seeAllHref?: string
}> = ({ className, eventId, tickets, loading, formOnly, hasForm, canMessage, ticketTypes = [], onOpen, onCopyLink, canCheckIn, limit, seeAllHref }) => {
  const guestsOn = useModuleEnabled('guest_management')
  const [editing, setEditing] = useState<GuestTicket | null>(null)
  const [messaging, setMessaging] = useState(false)
  // Announcements (module sms): pick rows, or one person, and message them by email and/or SMS
  const announceOn = useModuleEnabled('sms') && Boolean(canMessage)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  // Announcements open on their own page, with the people picked here already chosen
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const setComposer = (c: { ids?: string[]; label?: string; smsOnly?: boolean }) =>
    navigate('/app/announcements/new', {
      state: {
        eventId, to: 'guests', ids: c.ids, pickedLabel: c.label, smsOnly: c.smsOnly, tags: allTags,
        from: { href: pathname, label: pathname.startsWith('/app/attendees') ? 'Attendees' : 'Dashboard' },
      } satisfies ComposeState,
    })
  const togglePick = (id: string) => setPicked((cur) => {
    const next = new Set(cur)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })
  const allTags = useMemo(() => [...new Set((tickets as GuestTicket[]).flatMap((t) => t.guest_tags ?? []))], [tickets])
  // Registration form answers per ticket (only the buyer's ticket carries them)
  const { data: responses = [] } = useQuery({
    queryKey: ['registration-answers', eventId],
    queryFn: () => request<{ ticket: string | null; answers: Answer[] }[]>(`/forms/events/${eventId}/submissions/`),
    enabled: Boolean(hasForm),
  })
  const answersByTicket = useMemo(() => new Map(responses.filter((r) => r.ticket).map((r) => [r.ticket!, r.answers])), [responses])
  const [answersOf, setAnswersOf] = useState<Ticket | null>(null)
  const toast = useToast()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState<StatusFilter>('all')
  const [exporting, setExporting] = useState(false)
  const [seatsOpen, setSeatsOpen] = useState(false)
  const seatsOn = useModuleEnabled('seat_numbers')
  const hasSeats = seatsOn && tickets.some((t) => t.seat_number)

  const qc = useQueryClient()
  const checkIn = useMutation({
    mutationFn: ({ ticket, scan_type }: { ticket: Ticket; scan_type: ScanType }) =>
      postScan(eventId, { qr_token: ticket.qr_token, scan_type, gate_name: GUEST_LIST_GATE }),
    onSuccess: (res, { ticket, scan_type }) => {
      const d = describeScan(res, scan_type)
      if (d.tone === 'success') toast.success(scan_type === 'gate_in' ? `${ticket.attendee_name} checked in` : `${ticket.attendee_name} checked out`)
      else toast.error(`${ticket.attendee_name}: ${d.title.toLowerCase()}`, d.detail)
      for (const key of ['tickets', 'gateStats', 'gateLogs', 'arrivals']) void qc.invalidateQueries({ queryKey: [key, eventId] })
    },
    onError: (err: Error, { ticket }) => toast.error(`Couldn't update ${ticket.attendee_name}`, err.message),
  })
  const showCheckIn = Boolean(canCheckIn) && !formOnly

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    return tickets.filter(
      (t) =>
        (status === 'all' || t.status === status) &&
        (!q || t.attendee_name.toLowerCase().includes(q) || t.attendee_email.toLowerCase().includes(q) || (t.contact_phone || t.attendee_phone || '').includes(q) || t.ticket_number.toLowerCase().includes(q)),
    )
  }, [tickets, search, status])
  const shown = limit ? filtered.slice(0, limit) : filtered

  const exportCsv = async () => {
    setExporting(true)
    try {
      const token = tokenStore.access
      const res = await fetch(`/api/events/${eventId}/export-attendees/`, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
      if (!res.ok) throw new Error(`Export failed (${res.status})`)
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = res.headers.get('Content-Disposition')?.match(/filename="(.+)"/)?.[1] ?? 'attendees.csv'
      a.click()
      URL.revokeObjectURL(url)
      toast.success('Attendee list downloaded')
    } catch (e) {
      toast.error('Couldn’t export attendees', (e as Error).message)
    } finally {
      setExporting(false)
    }
  }

  return (
    <Card className={cn('overflow-hidden', className)}>
      <CardHeader
        title={formOnly ? 'Registrations' : 'Attendees'}
        description={formOnly ? `${tickets.length} registered.` : `${tickets.length} registered. Open a pass to view or print it.`}
        actions={
          <div className="flex gap-2">
            {seatsOn && tickets.length > 0 && (
              <Button variant="secondary" size="sm" icon={<Armchair className="h-4 w-4" />} onClick={() => setSeatsOpen(true)}>
                Seats
              </Button>
            )}
            {(announceOn || (guestsOn && canMessage)) && tickets.length > 0 && (
              <Button variant="secondary" size="sm" icon={<Send className="h-4 w-4" />} onClick={() => (announceOn ? setComposer({}) : setMessaging(true))}>
                Message guests
              </Button>
            )}
            <Button variant="secondary" size="sm" loading={exporting} icon={<Download className="h-4 w-4" />} onClick={exportCsv}>
              Export CSV
            </Button>
          </div>
        }
      />
      {seatsOpen && <SeatsModal open onClose={() => setSeatsOpen(false)} eventId={eventId} tickets={tickets} />}
      {tickets.length > 0 && (
        <div className="flex flex-col gap-3 border-b border-ink-100 px-5 py-3 md:flex-row md:items-center md:justify-between">
          {!formOnly && (
          <div role="radiogroup" aria-label="Filter by status" className="-mx-1 flex gap-1 overflow-x-auto px-1">
            {filters.map((f) => {
              const count = f.key === 'all' ? tickets.length : tickets.filter((t) => t.status === f.key).length
              return (
                <button
                  key={f.key}
                  role="radio"
                  aria-checked={status === f.key}
                  onClick={() => setStatus(f.key)}
                  className={cn(
                    'inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-3 text-sm font-medium transition-colors',
                    status === f.key ? 'bg-brand-600 text-white' : 'text-ink-600 hover:bg-ink-100',
                  )}
                >
                  {f.label}
                  <span className={cn('rounded-md px-1.5 text-xs tabular', status === f.key ? 'bg-white/15' : 'bg-ink-100 text-ink-600')}>{count}</span>
                </button>
              )
            })}
          </div>
          )}
          <label className="relative block md:w-72">
            <span className="sr-only">Search attendees</span>
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400" aria-hidden />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={formOnly ? 'Name, email, phone or registration no.' : 'Name, email, phone or ticket'}
              className="h-9 w-full rounded-[10px] border border-ink-200 bg-ink-50 pl-9 pr-3 text-sm placeholder:text-ink-400 focus:border-brand-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-brand-500/20"
            />
          </label>
        </div>
      )}

      {announceOn && picked.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 border-b border-brand-100 bg-brand-50 px-5 py-2.5 text-sm">
          <span className="font-semibold text-ink-900">{picked.size} selected</span>
          <Button size="sm" icon={<Send className="h-4 w-4" />} onClick={() => setComposer({ ids: [...picked], label: `${picked.size} ${picked.size === 1 ? 'attendee' : 'attendees'}` })}>
            Message
          </Button>
          <Button size="sm" variant="ghost" icon={<X className="h-4 w-4" />} onClick={() => setPicked(new Set())}>
            Clear
          </Button>
        </div>
      )}
      {loading ? (
        <div className="space-y-3 p-5">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-10" />
          ))}
        </div>
      ) : tickets.length === 0 ? (
        <EmptyState
          icon={<TicketIcon className="h-6 w-6" />}
          title="No one has registered yet"
          description={formOnly ? 'Share the registration link. Each person who registers shows up here.' : 'Share the registration link. Each person who signs up gets a QR pass straight away and shows up here.'}
          action={<Button variant="secondary" icon={<Link2 className="h-4 w-4" />} onClick={onCopyLink}>Copy registration link</Button>}
        />
      ) : filtered.length === 0 ? (
        <EmptyState title="No attendees match" description="Try another status or a shorter search." />
      ) : (
        <div className={cn("overflow-auto", limit ? "max-h-[560px]" : "max-h-[72vh]")}>
          <table className="w-full text-left text-sm">
            <thead className="sticky top-0 z-[1] bg-ink-50 text-xs text-ink-500">
              <tr>
                {announceOn && (
                  <th scope="col" className="w-10 pl-5 pr-1 py-2.5">
                    <input
                      type="checkbox"
                      aria-label="Select all shown"
                      checked={shown.length > 0 && shown.every((t) => picked.has(t.id))}
                      onChange={(e) => setPicked(e.target.checked ? new Set([...picked, ...shown.map((t) => t.id)]) : new Set([...picked].filter((id) => !shown.some((t) => t.id === id))))}
                      className="h-4 w-4 rounded border-ink-300 text-brand-600"
                    />
                  </th>
                )}
                <th scope="col" className="px-5 py-2.5 font-medium">Attendee</th>
                <th scope="col" className="hidden px-4 py-2.5 font-medium 2xl:table-cell">{formOnly ? 'Registration no.' : 'Ticket'}</th>
                {hasSeats && <th scope="col" className="px-4 py-2.5 font-medium">Seat</th>}
                <th scope="col" className="px-4 py-2.5 font-medium">Status</th>
                {!formOnly && <th scope="col" className="hidden whitespace-nowrap px-4 py-2.5 font-medium sm:table-cell">First in</th>}
                <th scope="col" className="hidden px-4 py-2.5 font-medium md:table-cell">Registered</th>
                <th scope="col" className="px-2 py-2.5 text-right font-medium">
                  <span className="sr-only">Answers</span>
                </th>
                {showCheckIn && (
                  <th scope="col" className="px-2 py-2.5 text-right font-medium">
                    <span className="sr-only">Check-in</span>
                  </th>
                )}
                {!formOnly && (
                  <th scope="col" className="px-5 py-2.5 text-right font-medium">
                    <span className="sr-only">Pass</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-ink-100">
              {shown.map((t) => {
                const s = formOnly && t.status !== 'cancelled' ? { label: 'Registered', tone: 'success' as const } : ticketStatus[t.status]
                return (
                  <tr key={t.id} className={cn('hover:bg-ink-50/70', picked.has(t.id) && 'bg-brand-50/50')}>
                    {announceOn && (
                      <td className="w-10 pl-5 pr-1 py-3">
                        <input type="checkbox" aria-label={`Select ${t.attendee_name}`} checked={picked.has(t.id)} onChange={() => togglePick(t.id)} className="h-4 w-4 rounded border-ink-300 text-brand-600" />
                      </td>
                    )}
                    <td className="max-w-[280px] px-5 py-3">
                      <div className="flex items-center gap-3">
                        <span className="hidden h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-50 text-xs font-bold text-brand-700 sm:flex" aria-hidden>
                          {t.attendee_name
                            .split(/\s+/)
                            .slice(0, 2)
                            .map((w) => w[0])
                            .join('')
                            .toUpperCase()}
                        </span>
                        <div className="min-w-0">
                          <p className="truncate font-semibold text-ink-900">{t.attendee_name}</p>
                          <p className="truncate text-xs text-ink-500">
                            {t.guest_number ? <span className="font-medium text-ink-700">Guest of </span> : null}
                            {t.attendee_email}
                          </p>
                          {(t.contact_phone || t.attendee_phone) && (
                            <a href={`tel:${t.contact_phone || t.attendee_phone}`} className="block truncate text-xs text-ink-500 hover:text-brand-700">
                              {t.contact_phone || t.attendee_phone}
                            </a>
                          )}
                          {guestsOn && ((t as GuestTicket).guest_tags?.length || (t as GuestTicket).host_note) ? (
                            <p className="mt-0.5 flex flex-wrap items-center gap-1 text-xs text-ink-600">
                              {(t as GuestTicket).guest_tags?.map((g) => (
                                <Badge key={g} tone="warning">
                                  {g}
                                </Badge>
                              ))}
                              {(t as GuestTicket).host_note && <span className="truncate">{(t as GuestTicket).host_note}</span>}
                            </p>
                          ) : null}
                        </div>
                      </div>
                    </td>
                    <td className="hidden whitespace-nowrap px-4 py-3 font-mono text-xs text-ink-600 2xl:table-cell">
                      {t.ticket_number}
                      {t.bib_number ? <span className="ml-2 font-sans font-semibold text-ink-900">Bib {t.bib_number}</span> : null}
                    </td>
                    {hasSeats && <td className="whitespace-nowrap px-4 py-3 font-semibold text-ink-800">{t.seat_number || '–'}</td>}
                    <td className="px-4 py-3">
                      <Badge tone={s.tone} dot>
                        {s.label}
                      </Badge>
                    </td>
                    {!formOnly && <td className="hidden whitespace-nowrap px-4 py-3 tabular text-ink-600 sm:table-cell">{t.first_check_in ? fmtTime(t.first_check_in) : '–'}</td>}
                    <td className="hidden whitespace-nowrap px-4 py-3 tabular text-ink-600 md:table-cell">
                      {formatDate(new Date(t.created_at), 'short')}
                    </td>
                    <td className="whitespace-nowrap px-2 py-3 text-right">
                      {announceOn && (t.contact_phone || t.attendee_phone) && (
                        <Button variant="ghost" size="sm" onClick={() => setComposer({ ids: [t.id], label: t.attendee_name, smsOnly: true })} aria-label={`Send an SMS to ${t.attendee_name}`}>
                          <MessageSquareText className="h-4 w-4 text-ink-500" aria-hidden />
                          <span className="hidden xl:inline">SMS</span>
                        </Button>
                      )}
                      {guestsOn && (
                        <Button variant="ghost" size="sm" onClick={() => setEditing(t as GuestTicket)} aria-label={`Tags and note for ${t.attendee_name}`}>
                          <UserCog className="h-4 w-4 text-ink-500" aria-hidden />
                          <span className="hidden xl:inline">Guest</span>
                        </Button>
                      )}
                      {answersByTicket.get(t.id) && (
                        <Button variant="ghost" size="sm" onClick={() => setAnswersOf(t)} aria-label={`Form answers from ${t.attendee_name}`}>
                          <FileText className="h-4 w-4 text-ink-500" aria-hidden />
                          <span className="hidden sm:inline">Answers</span>
                        </Button>
                      )}
                    </td>
                    {showCheckIn && (
                      <td className="whitespace-nowrap px-2 py-3 text-right">
                        {(t.status === 'valid' || t.status === 'checked_in' || t.status === 'checked_out') &&
                          (() => {
                            const inside = t.status === 'checked_in'
                            const pending = checkIn.isPending && checkIn.variables?.ticket.id === t.id
                            return (
                              <Button
                                variant={inside ? 'secondary' : 'primary'}
                                size="sm"
                                loading={pending}
                                disabled={checkIn.isPending && !pending}
                                icon={inside ? <LogOut className="h-4 w-4" aria-hidden /> : <LogIn className="h-4 w-4" aria-hidden />}
                                onClick={() => checkIn.mutate({ ticket: t, scan_type: inside ? 'gate_out' : 'gate_in' })}
                                aria-label={`${inside ? 'Check out' : 'Check in'} ${t.attendee_name}`}
                              >
                                <span className="hidden sm:inline">{inside ? 'Check out' : 'Check in'}</span>
                              </Button>
                            )
                          })()}
                      </td>
                    )}
                    {!formOnly && (
                      <td className="whitespace-nowrap px-5 py-3 text-right">
                        <Button variant="ghost" size="sm" onClick={() => onOpen(t)} aria-label={`View pass for ${t.attendee_name}`}>
                          <TicketIcon className="h-4 w-4 text-brand-600" aria-hidden />
                          <span className="hidden sm:inline">View pass</span>
                        </Button>
                      </td>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      {limit && seeAllHref && filtered.length > 0 && (
        <div className="border-t border-ink-100 px-5 py-3 text-right">
          <Link to={seeAllHref} className="inline-flex items-center gap-1 text-sm font-semibold text-brand-700 hover:text-brand-800">
            {filtered.length > limit ? `See all ${filtered.length} attendees` : 'Open attendees'}
            <ArrowRight className="h-4 w-4" aria-hidden />
          </Link>
        </div>
      )}
      {editing && <GuestEditModal eventId={eventId} ticket={editing} onClose={() => setEditing(null)} />}
      {messaging && <MessageGuestsModal eventId={eventId} tags={allTags} ticketTypes={ticketTypes} onClose={() => setMessaging(false)} />}
      {answersOf && (
        <Modal open onClose={() => setAnswersOf(null)} size="lg" title={answersOf.attendee_name} description={`${answersOf.attendee_email} · ${answersOf.ticket_number}`}>
          <dl className="divide-y divide-ink-100 rounded-xl border border-ink-200">
            {(answersByTicket.get(answersOf.id) ?? []).map((a) => (
              <div key={a.id} className="grid gap-1 p-4 sm:grid-cols-[180px_minmax(0,1fr)]">
                <dt className="text-sm text-ink-500">{a.field_label}</dt>
                <dd className="text-sm text-ink-900">
                  <AnswerValue value={a.value} />
                </dd>
              </div>
            ))}
          </dl>
        </Modal>
      )}
    </Card>
  )
}

