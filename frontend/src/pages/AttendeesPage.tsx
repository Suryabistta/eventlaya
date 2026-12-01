import React, { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { CalendarPlus, DoorOpen, LogIn, LogOut, ScanLine, Search, UserCheck, Users, UserX } from 'lucide-react'
import { api, request, type Ticket } from '@/services/api'
import { useCurrentEvent } from '@/lib/event-context'
import { eventWhen, gatesOpenLabel } from '@/lib/event-page'
import { gatesApi } from '@/lib/gates'
import { AttendeesCard, fmtTime, GUEST_LIST_GATE } from '@/components/AttendeesCard'
import { TicketPassModal } from '@/components/TicketPassModal'
import type { GuestTicket } from '@/components/GuestTools'
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, ErrorState, PageHeader, Select, Skeleton, StatTile, useToast } from '@/components/ui'
import { cn } from '@/lib/utils'

type Tab = 'list' | 'arrivals' | 'activity'

/** One row of GET /api/events/<id>/gate/logs/ */
interface ScanLogRow {
  id: string
  ticket_id: string
  ticket_number: string
  attendee_name: string
  scan_type: 'gate_in' | 'gate_out'
  result: 'success' | 'duplicate' | 'not_in' | 'invalid'
  gate_id: string | null
  gate_name: string
  scanned_by_name: string
  scanned_at: string
}

interface ScanLogPage {
  count: number
  totals: Record<ScanLogRow['result'], number>
  results: ScanLogRow[]
}

const resultLabel: Record<ScanLogRow['result'], { label: string; tone: 'success' | 'warning' | 'danger' | 'neutral' }> = {
  success: { label: 'OK', tone: 'success' },
  duplicate: { label: 'Already inside', tone: 'danger' },
  not_in: { label: 'Was not inside', tone: 'warning' },
  invalid: { label: 'Invalid pass', tone: 'danger' },
}

/** Attendees: the guest list with check-in, who has arrived, and every scan at the gates. */
export const AttendeesPage: React.FC = () => {
  const toast = useToast()
  const { currentEvent, isLoading: eventsLoading, isError: eventsError, error, refetch } = useCurrentEvent()
  const [params, setParams] = useSearchParams()
  const [selectedTicket, setSelectedTicket] = useState<Ticket | null>(null)
  const eventId = currentEvent?.id
  const formOnly = currentEvent?.registration_mode === 'form'
  const appsOnly = Boolean(currentEvent?.applications_enabled) && currentEvent?.tickets_enabled === false
  const requested = params.get('tab') as Tab | null
  const tab: Tab = formOnly ? 'list' : requested === 'arrivals' || requested === 'activity' ? requested : 'list'
  const setTab = (t: Tab) => setParams((p) => {
    const next = new URLSearchParams(p)
    if (t === 'list') next.delete('tab')
    else next.set('tab', t)
    return next
  }, { replace: true })

  const ticketsQuery = useQuery({
    queryKey: ['tickets', eventId],
    queryFn: () => api.getEventTickets(eventId!),
    enabled: Boolean(eventId) && !appsOnly,
    refetchInterval: 10_000,
  })
  const tickets = useMemo(() => ticketsQuery.data ?? [], [ticketsQuery.data])

  const copyLink = async () => {
    if (!currentEvent) return
    try {
      await navigator.clipboard.writeText(`${window.location.origin}/e/${currentEvent.slug}`)
      toast.success('Registration link copied')
    } catch {
      toast.error('Couldn’t copy the link')
    }
  }

  const page = (body: React.ReactNode) => (
    <div className="w-full space-y-6 px-4 py-6 sm:px-6 lg:px-8 lg:py-8 2xl:px-10">{body}</div>
  )

  if (eventsError) return page(<ErrorState message={(error as Error)?.message} onRetry={() => void refetch()} />)
  if (eventsLoading) return page(<Skeleton className="h-[520px] rounded-2xl" />)
  if (!currentEvent) {
    return page(
      <>
        <PageHeader title="Attendees" />
        <Card>
          <EmptyState
            icon={<CalendarPlus className="h-6 w-6" aria-hidden />}
            title="No event yet"
            description="Create an event first. Everyone who registers shows up here, and you can check them in."
            action={<ButtonLink to="/app/events">Create an event</ButtonLink>}
          />
        </Card>
      </>,
    )
  }
  if (appsOnly) {
    return page(
      <>
        <PageHeader title="Attendees" description={currentEvent.title} />
        <Card>
          <EmptyState
            icon={<Users className="h-6 w-6" aria-hidden />}
            title="No attendees yet"
            description="This event is taking applications only. Attendees appear here once tickets or registration open."
            action={<ButtonLink to="/app/applications" variant="secondary">Go to Applications</ButtonLink>}
          />
        </Card>
      </>,
    )
  }

  const counted = tickets.filter((t) => t.status === 'valid' || t.status === 'checked_in' || t.status === 'checked_out')
  const inside = counted.filter((t) => t.status === 'checked_in').length
  const left = counted.filter((t) => t.status === 'checked_out').length
  const notArrived = counted.filter((t) => t.status === 'valid').length

  return page(
    <>
      <PageHeader
        title={formOnly ? 'Registrations' : 'Attendees'}
        description={`${currentEvent.title}, ${currentEvent.location}`}
        actions={
          !formOnly ? (
            <ButtonLink to="/app/scanner" size="sm" icon={<ScanLine className="h-4 w-4" aria-hidden />}>
              Open scanner
            </ButtonLink>
          ) : undefined
        }
      />

      {!formOnly && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatTile label="Registered" value={counted.length} icon={<Users className="h-5 w-5" aria-hidden />} />
          <StatTile label="Inside now" value={inside} tone="success" icon={<UserCheck className="h-5 w-5" aria-hidden />} />
          <StatTile label="Not arrived" value={notArrived} icon={<UserX className="h-5 w-5" aria-hidden />} />
          <StatTile label="Left" value={left} tone="warning" icon={<LogOut className="h-5 w-5" aria-hidden />} />
        </div>
      )}

      {!formOnly && (
        <div role="tablist" aria-label="Attendee views" className="inline-flex max-w-full overflow-x-auto rounded-xl bg-ink-100 p-1">
          {(
            [
              ['list', 'Guest list'],
              ['arrivals', 'Arrivals'],
              ['activity', 'Gate activity'],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              role="tab"
              type="button"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
              className={cn(
                'h-9 shrink-0 rounded-lg px-4 text-sm font-semibold transition-colors',
                tab === key ? 'bg-white text-ink-900 shadow-2xs' : 'text-ink-600 hover:text-ink-900',
              )}
            >
              {label}
            </button>
          ))}
        </div>
      )}

      {ticketsQuery.isError && tab !== 'activity' ? (
        <ErrorState message={(ticketsQuery.error as Error)?.message} onRetry={() => void ticketsQuery.refetch()} />
      ) : tab === 'list' ? (
        <AttendeesCard
          eventId={currentEvent.id}
          tickets={tickets}
          loading={ticketsQuery.isLoading}
          formOnly={formOnly}
          hasForm={Boolean(currentEvent.registration_form)}
          canMessage
          canCheckIn={!formOnly}
          ticketTypes={(currentEvent.ticket_types ?? []).map((t) => ({ id: t.id, name: t.name }))}
          onOpen={setSelectedTicket}
          onCopyLink={copyLink}
        />
      ) : tab === 'arrivals' ? (
        <ArrivalsPanel tickets={tickets} loading={ticketsQuery.isLoading} />
      ) : (
        <GateActivityPanel eventId={currentEvent.id} />
      )}

      {selectedTicket && (
        <TicketPassModal
          ticket={selectedTicket}
          eventTitle={currentEvent.title}
          eventLocation={currentEvent.location}
          eventDate={eventWhen(currentEvent).shortDate}
          gatesOpen={gatesOpenLabel(currentEvent.pass_gates_open, currentEvent.start_date)}
          credits={currentEvent.pass_credits}
          onClose={() => setSelectedTicket(null)}
        />
      )}
    </>,
  )
}

/* ------------------------------------------------------------------ */

/** Everyone who has come in, latest first, from the tickets' first check-in time. */
const ArrivalsPanel: React.FC<{ tickets: Ticket[]; loading: boolean }> = ({ tickets, loading }) => {
  const [search, setSearch] = useState('')
  const arrived = useMemo(() => {
    const q = search.trim().toLowerCase()
    return tickets
      .filter((t) => t.first_check_in)
      .filter((t) => !q || t.attendee_name.toLowerCase().includes(q) || t.ticket_number.toLowerCase().includes(q))
      .sort((a, b) => new Date(b.first_check_in!).getTime() - new Date(a.first_check_in!).getTime())
  }, [tickets, search])
  const total = tickets.filter((t) => t.first_check_in).length

  return (
    <Card className="overflow-hidden">
      <CardHeader
        title="Arrivals"
        description={total ? `${total} arrived so far. Latest first, updates every few seconds.` : 'Guests show up here as they are checked in.'}
        actions={<LiveDot />}
      />
      {total > 0 && (
        <div className="border-b border-ink-100 px-5 py-3">
          <SearchBox value={search} onChange={setSearch} placeholder="Name or ticket" />
        </div>
      )}
      {loading ? (
        <div className="space-y-3 p-5">
          <Skeleton className="h-10" />
          <Skeleton className="h-10" />
        </div>
      ) : total === 0 ? (
        <EmptyState icon={<DoorOpen className="h-6 w-6" />} title="No one has arrived yet" description="Check people in from the guest list or scan their pass." />
      ) : arrived.length === 0 ? (
        <EmptyState title="No one matches" description="Try a shorter search." />
      ) : (
        <ul className="max-h-[72vh] divide-y divide-ink-100 overflow-auto">
          {arrived.map((t) => {
            const tags = (t as GuestTicket).guest_tags ?? []
            return (
              <li key={t.id} className={cn('flex items-center gap-3 px-5 py-3', tags.length > 0 && 'bg-marigold-50/50')}>
                <time className="w-16 shrink-0 text-sm font-semibold tabular text-ink-900" dateTime={t.first_check_in!}>
                  {fmtTime(t.first_check_in!)}
                </time>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold text-ink-900">
                    {t.attendee_name}
                    {tags.map((g) => (
                      <Badge key={g} tone="warning" className="ml-1.5">
                        {g}
                      </Badge>
                    ))}
                  </p>
                  <p className="truncate text-xs text-ink-500">
                    {[t.ticket_type_name, t.ticket_number].filter(Boolean).join(' · ')}
                  </p>
                </div>
                <Badge tone={t.status === 'checked_in' ? 'success' : 'warning'} dot>
                  {t.status === 'checked_in' ? 'Inside' : 'Left'}
                </Badge>
              </li>
            )
          })}
        </ul>
      )}
    </Card>
  )
}

/* ------------------------------------------------------------------ */

const PAGE = 50

/** Every scan at the gates (and check-ins from the guest list), with who did it and anything that went wrong. */
const GateActivityPanel: React.FC<{ eventId: string }> = ({ eventId }) => {
  const [result, setResult] = useState<'' | 'problem'>('')
  const [gate, setGate] = useState('')
  const [search, setSearch] = useState('')
  const [limit, setLimit] = useState(PAGE)
  const q = search.trim()

  const gatesQuery = useQuery({ queryKey: ['gates', eventId], queryFn: () => gatesApi.list(eventId) })
  const logsQuery = useQuery({
    queryKey: ['gateLogs', eventId, result, gate, q, limit],
    queryFn: () => {
      const p = new URLSearchParams({ limit: String(limit) })
      if (result) p.set('result', result)
      if (gate) p.set('gate', gate)
      if (q) p.set('search', q)
      return request<ScanLogPage>(`/events/${eventId}/gate/logs/?${p}`)
    },
    refetchInterval: 8000,
    placeholderData: (prev) => prev,
  })
  const data = logsQuery.data
  const problems = data ? data.totals.duplicate + data.totals.not_in + data.totals.invalid : 0
  const gates = gatesQuery.data ?? []

  return (
    <Card className="overflow-hidden">
      <CardHeader
        title="Gate activity"
        description="Every scan and check-in, newest first. Updates every few seconds."
        actions={<LiveDot />}
      />
      <div className="flex flex-col gap-3 border-b border-ink-100 px-5 py-3 lg:flex-row lg:items-center">
        <div role="radiogroup" aria-label="Show" className="flex gap-1">
          {(
            [
              ['', 'All scans', data?.count ?? 0],
              ['problem', 'Problems', problems],
            ] as const
          ).map(([key, label, n]) => (
            <button
              key={key || 'all'}
              role="radio"
              aria-checked={result === key}
              onClick={() => {
                setResult(key)
                setLimit(PAGE)
              }}
              className={cn(
                'inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-3 text-sm font-medium transition-colors',
                result === key ? 'bg-brand-600 text-white' : 'text-ink-600 hover:bg-ink-100',
              )}
            >
              {label}
              {(key === 'problem' || result === '') && (
                <span className={cn('rounded-md px-1.5 text-xs tabular', result === key ? 'bg-white/15' : 'bg-ink-100 text-ink-600')}>{n}</span>
              )}
            </button>
          ))}
        </div>
        <div className="flex flex-1 flex-col gap-3 sm:flex-row lg:justify-end">
          {gates.length > 0 && (
            <Select
              label="Gate"
              value={gate}
              onChange={(e) => {
                setGate(e.target.value)
                setLimit(PAGE)
              }}
              containerClassName="sm:w-52 [&_label]:sr-only"
            >
              <option value="">All gates</option>
              {gates.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
              <option value="none">No gate ({GUEST_LIST_GATE.toLowerCase()}, main entrance)</option>
            </Select>
          )}
          <SearchBox value={search} onChange={(v) => { setSearch(v); setLimit(PAGE) }} placeholder="Name or ticket" />
        </div>
      </div>

      {logsQuery.isError ? (
        <ErrorState message={(logsQuery.error as Error)?.message} onRetry={() => void logsQuery.refetch()} />
      ) : logsQuery.isLoading ? (
        <div className="space-y-3 p-5">
          <Skeleton className="h-10" />
          <Skeleton className="h-10" />
          <Skeleton className="h-10" />
        </div>
      ) : !data || data.results.length === 0 ? (
        <EmptyState
          icon={<ScanLine className="h-6 w-6" />}
          title={result || gate || q ? 'Nothing matches' : 'No scans yet'}
          description={result || gate || q ? 'Try another filter.' : 'Check-ins and exits appear here as passes are scanned.'}
        />
      ) : (
        <>
          <div className="max-h-[72vh] overflow-auto">
            <table className="w-full text-left text-sm">
              <thead className="sticky top-0 z-[1] bg-ink-50 text-xs text-ink-500">
                <tr>
                  <th scope="col" className="px-5 py-2.5 font-medium">Time</th>
                  <th scope="col" className="px-4 py-2.5 font-medium">Attendee</th>
                  <th scope="col" className="px-4 py-2.5 font-medium">Scan</th>
                  <th scope="col" className="hidden px-4 py-2.5 font-medium md:table-cell">Gate</th>
                  <th scope="col" className="hidden px-4 py-2.5 font-medium lg:table-cell">By</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-100">
                {data.results.map((r) => {
                  const res = resultLabel[r.result] ?? { label: r.result, tone: 'neutral' as const }
                  return (
                    <tr key={r.id} className={cn(r.result !== 'success' && 'bg-red-50/40')}>
                      <td className="whitespace-nowrap px-5 py-3 tabular text-ink-700">
                        <time dateTime={r.scanned_at}>{fmtTime(r.scanned_at, true)}</time>
                        <span className="block text-xs text-ink-400">{new Date(r.scanned_at).toLocaleDateString([], { day: 'numeric', month: 'short' })}</span>
                      </td>
                      <td className="max-w-[260px] px-4 py-3">
                        <p className="truncate font-semibold text-ink-900">{r.attendee_name}</p>
                        <p className="truncate font-mono text-xs text-ink-500">{r.ticket_number}</p>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={cn(
                              'inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-bold',
                              r.scan_type === 'gate_in' ? 'bg-emerald-50 text-emerald-700' : 'bg-marigold-50 text-marigold-800',
                            )}
                          >
                            {r.scan_type === 'gate_in' ? <LogIn className="h-3 w-3" aria-hidden /> : <LogOut className="h-3 w-3" aria-hidden />}
                            {r.scan_type === 'gate_in' ? 'In' : 'Out'}
                          </span>
                          {r.result !== 'success' && <Badge tone={res.tone}>{res.label}</Badge>}
                        </div>
                        <p className="mt-0.5 truncate text-xs text-ink-500 md:hidden">{r.gate_name}</p>
                      </td>
                      <td className="hidden max-w-[200px] truncate px-4 py-3 text-ink-700 md:table-cell">{r.gate_name}</td>
                      <td className="hidden max-w-[200px] truncate px-4 py-3 text-ink-700 lg:table-cell">{r.scanned_by_name || '–'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {data.count > data.results.length && (
            <div className="border-t border-ink-100 px-5 py-3 text-center">
              <Button variant="secondary" size="sm" loading={logsQuery.isFetching} onClick={() => setLimit((l) => l + PAGE)}>
                Show more ({data.count - data.results.length} older)
              </Button>
            </div>
          )}
        </>
      )}
    </Card>
  )
}

const LiveDot: React.FC = () => (
  <span className="relative flex h-2.5 w-2.5" aria-hidden>
    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
    <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-emerald-500" />
  </span>
)

const SearchBox: React.FC<{ value: string; onChange: (v: string) => void; placeholder: string }> = ({ value, onChange, placeholder }) => (
  <label className="relative block sm:w-64">
    <span className="sr-only">Search</span>
    <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400" aria-hidden />
    <input
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      className="h-9 w-full rounded-[10px] border border-ink-200 bg-ink-50 pl-9 pr-3 text-sm placeholder:text-ink-400 focus:border-brand-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-brand-500/20"
    />
  </label>
)
