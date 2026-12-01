import React, { useState } from 'react'
import { formatDate, formatDateTime } from '@/lib/dates'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Line } from 'react-chartjs-2'
import type { ChartOptions } from 'chart.js'
import {
  Users,
  DoorOpen,
  ScanLine,
  Link2,
  CalendarDays,
  MapPin,
  UserCheck,
  Wallet,
  ListChecks,
  QrCode,
} from 'lucide-react'
import { api, type Event, type Ticket } from '@/services/api'
import { eventPhase, startsInText } from '@/lib/phase'
import { useAuth } from '@/lib/auth'
import { useCurrentEvent } from '@/lib/event-context'
import { eventWhen, gatesOpenLabel } from '@/lib/event-page'
import { TicketPassModal } from '@/components/TicketPassModal'
import { RegistrationQrModal } from '@/components/RegistrationQrModal'
import { ApplicationsSummary, PageChecklist } from '@/components/EventNextSteps'
import { EventControls } from '@/components/EventControls'
import { EventJourney } from '@/components/EventJourney'
import { ArrivalsCard } from '@/components/GuestTools'
import { AttendeesCard, fmtTime } from '@/components/AttendeesCard'
import { useModuleEnabled } from '@/lib/modules'
import { Badge, Button, ButtonLink, Card, CardHeader, EmptyState, ErrorState, Skeleton, useToast } from '@/components/ui'
import { chartColors } from '@/pages/analytics/charts'
import { cn } from '@/lib/utils'

/* ------------------------------------------------------------------ */
/* Helpers                                                              */

const pct = (part: number, whole: number) => (whole ? Math.round((part / whole) * 100) : 0)

function greeting() {
  const h = new Date().getHours()
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'
}

/** "Starts in 3 days", "Happening now", "Ended 2 days ago" */
/** Phase badge for the header, from the server's phase (dates as a fallback). */
function eventTiming(e: Event) {
  const phase = eventPhase(e)
  if (phase === 'live') return { label: 'Happening now', tone: 'success' as const }
  // Date to be announced: no countdown (start_date only holds the applications deadline then)
  if (phase === 'upcoming' && e.date_tba) return { label: 'Date to be announced', tone: 'neutral' as const }
  if (phase === 'upcoming') return { label: startsInText(e), tone: 'brand' as const }
  if (phase === 'cancelled') return { label: 'Cancelled', tone: 'danger' as const }
  if (phase === 'draft') return { label: 'Draft', tone: 'neutral' as const }
  const end = new Date(`${e.end_date || e.start_date}T23:59`)
  const ago = Math.floor((Date.now() - end.getTime()) / 86_400_000)
  return { label: ago < 1 ? 'Ended today' : `Ended ${ago} day${ago === 1 ? '' : 's'} ago`, tone: 'neutral' as const }
}

const sparkOptions: ChartOptions<'line'> = {
  responsive: true,
  maintainAspectRatio: false,
  plugins: { legend: { display: false }, tooltip: { enabled: false } },
  elements: { point: { radius: 0 }, line: { borderWidth: 2, cubicInterpolationMode: 'monotone' } },
  scales: { x: { display: false }, y: { display: false, beginAtZero: true } },
}


/* ------------------------------------------------------------------ */

export const DashboardPage: React.FC = () => {
  const [qrOpen, setQrOpen] = useState(false)
  const toast = useToast()
  const { user } = useAuth()
  const { currentEvent, isLoading: eventsLoading, isError: eventsError, error, refetch } = useCurrentEvent()
  const [selectedTicket, setSelectedTicket] = useState<Ticket | null>(null)
  const isOrganizer = user?.role === 'organizer' || user?.role === 'superadmin'
  const formOnly = currentEvent?.registration_mode === 'form'
  // Pageants and open calls before tickets: applications, not guests
  const appsOnly = Boolean(currentEvent?.applications_enabled) && currentEvent?.tickets_enabled === false
  const guestsOn = useModuleEnabled('guest_management')

  const eventId = currentEvent?.id
  const { data: gateStats } = useQuery({
    queryKey: ['gateStats', eventId],
    queryFn: () => api.getGateStats(eventId!),
    enabled: Boolean(eventId),
    refetchInterval: 5000,
  })
  const { data: analytics } = useQuery({
    queryKey: ['analytics', eventId],
    queryFn: () => api.getEventAnalytics(eventId!),
    enabled: Boolean(eventId) && isOrganizer,
    refetchInterval: 30000,
  })
  const { data: tasks = [] } = useQuery({
    queryKey: ['eventTasks', eventId],
    queryFn: () => api.getEventTasks(eventId!),
    enabled: Boolean(eventId) && isOrganizer,
  })
  const { data: tickets = [], isLoading: ticketsLoading } = useQuery({
    queryKey: ['tickets', eventId],
    queryFn: () => api.getEventTickets(eventId!),
    enabled: Boolean(eventId),
    refetchInterval: 10000,
  })

  if (eventsError) {
    return (
      <Page>
        <ErrorState message={error?.message} onRetry={refetch} />
      </Page>
    )
  }

  if (eventsLoading) {
    return (
      <Page>
        <Skeleton className="h-14 w-96 max-w-full" />
        <Skeleton className="h-32 rounded-2xl" />
        <div className="grid gap-6 xl:grid-cols-12">
          <Skeleton className="h-80 rounded-2xl xl:col-span-8" />
          <Skeleton className="h-80 rounded-2xl xl:col-span-4" />
        </div>
      </Page>
    )
  }

  if (!currentEvent) {
    return (
      <Page>
        <Card>
          <EmptyState
            icon={<CalendarDays className="h-6 w-6" />}
            title="Create your first event"
            description="Add the date, venue and capacity. You'll get a registration link to share right away."
            action={<ButtonLink to="/app/events/new">Create an event</ButtonLink>}
          />
        </Card>
      </Page>
    )
  }

  const att = analytics?.attendance
  const registered = gateStats?.total_registered ?? att?.total_registered ?? currentEvent.registered_count
  const inside = gateStats?.currently_inside ?? att?.currently_inside ?? currentEvent.checked_in_count
  const left = gateStats?.total_checked_out ?? att?.checked_out ?? 0
  const checkedIn = att?.checked_in ?? inside + left
  const capacity = currentEvent.capacity
  const timing = eventTiming(currentEvent)
  const publicUrl = `${window.location.origin}/e/${currentEvent.slug}`
  const name = user?.organization_name || user?.username || ''

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(publicUrl)
      toast.success('Registration link copied', publicUrl)
    } catch {
      toast.error('Couldn’t copy the link', publicUrl)
    }
  }

  const growth = analytics?.registration_growth_chart
  const regToday = growth?.counts.at(-1) ?? 0

  return (
    <Page>
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          {name && (
            <p className="text-sm text-ink-500">
              {greeting()}, {name}
            </p>
          )}
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-2">
            <h1 className="text-2xl font-bold text-ink-900 sm:text-[30px] sm:leading-tight">{currentEvent.title}</h1>
            <Badge tone={timing.tone} dot>
              {timing.label}
            </Badge>
          </div>
          <p className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-ink-600">
            <span className="inline-flex items-center gap-1.5">
              <CalendarDays className="h-4 w-4 text-ink-400" aria-hidden />
              {currentEvent.date_tba
                ? currentEvent.applications_close ? `Applications close ${formatDateTime(currentEvent.applications_close, 'weekday')}` : 'Date to be announced'
                : <>{formatDate(new Date(currentEvent.start_date), 'weekday')}{currentEvent.start_time && `, ${currentEvent.start_time.slice(0, 5)}`}</>}
            </span>
            {!currentEvent.date_tba && (
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <MapPin className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
                <span className="truncate">{currentEvent.location}</span>
              </span>
            )}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" icon={<Link2 className="h-4 w-4" />} onClick={copyLink}>
            Copy event link
          </Button>
          <Button variant="secondary" icon={<QrCode className="h-4 w-4" />} onClick={() => setQrOpen(true)}>
            Event QR
          </Button>
          <RegistrationQrModal
            open={qrOpen}
            onClose={() => setQrOpen(false)}
            path={`/e/${currentEvent.slug}`}
            title={currentEvent.title}
            heading="Share your event"
            description="Copy the link or download the QR for posters, flyers and social media."
            scanText={currentEvent.applications_enabled && currentEvent.tickets_enabled === false ? 'Scan to apply' : currentEvent.registration_mode === 'form' ? 'Scan to sign up' : 'Scan to get tickets'}
          />
          {!formOnly && !appsOnly && (
            <ButtonLink to="/app/scanner" icon={<ScanLine className="h-4 w-4" />}>
              Open gate scanner
            </ButtonLink>
          )}
        </div>
      </div>

      {/* KPI band (registration-only events have no check-in, so no arrival figures) */}
      {!appsOnly && (
      <Card className="grid grid-cols-2 divide-ink-100 overflow-hidden md:grid-cols-3 xl:grid-cols-5 xl:divide-x [&>*]:border-ink-100 max-xl:[&>*]:border-b max-md:[&>*:last-child:nth-child(odd)]:col-span-2">
        <Kpi
          icon={<Users className="h-4 w-4" />}
          tone="brand"
          label="Registered"
          value={registered}
          sub={
            regToday > 0 ? (
              <span className="font-semibold text-emerald-700">+{regToday} latest day</span>
            ) : capacity ? (
              `${Math.max(capacity - registered, 0)} spots left`
            ) : (
              'No capacity limit'
            )
          }
          spark={growth && growth.counts.length > 1 ? cumulative(growth.counts) : undefined}
        />
        {!formOnly && (
        <Kpi
          icon={<UserCheck className="h-4 w-4" />}
          tone="success"
          label="Check-in rate"
          value={`${att ? Math.round(att.checkin_rate_pct) : pct(checkedIn, registered)}%`}
          sub={`${checkedIn} of ${registered} arrived`}
          meter={{ value: att ? att.checkin_rate_pct : pct(checkedIn, registered), color: 'bg-emerald-500' }}
        />
        )}
        {!formOnly && (
        <Kpi
          icon={<DoorOpen className="h-4 w-4" />}
          tone="success"
          label="Inside now"
          value={inside}
          sub={capacity ? `${pct(inside, capacity)}% of ${capacity} capacity` : `${left} have left`}
          meter={capacity ? { value: pct(inside, capacity), color: pct(inside, capacity) >= 90 ? 'bg-red-500' : 'bg-emerald-500' } : undefined}
          live
        />
        )}
        {isOrganizer && (
          <Kpi
            icon={<Wallet className="h-4 w-4" />}
            tone="warning"
            label="Budget balance"
            value={analytics ? compactMoney(analytics.funding.net_balance) : '–'}
            sub={
              analytics?.funding.target_budget
                ? `${pct(analytics.funding.total_funding, analytics.funding.target_budget)}% of ${compactMoney(analytics.funding.target_budget)} raised`
                : 'Set a budget in Analytics'
            }
            href="/app/analytics?tab=budget"
          />
        )}
        {isOrganizer && (
          <Kpi
            icon={<ListChecks className="h-4 w-4" />}
            tone="neutral"
            label="Open crew tasks"
            value={tasks.filter((t) => t.status !== 'completed').length}
            sub={
              tasks.some((t) => t.priority === 'urgent' && t.status !== 'completed') ? (
                <span className="font-semibold text-red-700">{tasks.filter((t) => t.priority === 'urgent' && t.status !== 'completed').length} urgent</span>
              ) : (
                `${tasks.filter((t) => t.status === 'completed').length} of ${tasks.length} done`
              )
            }
            href="/app/tasks"
          />
        )}
      </Card>
      )}

      {currentEvent.hidden_by_admin && (
        <div role="alert" className="rounded-2xl border border-red-200 bg-red-50 px-5 py-4 text-red-900">
          <p className="font-semibold">Eventlaya has hidden this event from the public</p>
          <p className="mt-1 text-sm">{currentEvent.hidden_reason || 'Contact Eventlaya support for details.'} Nobody can see it or sign up until it’s shown again; contact support once it’s fixed.</p>
        </div>
      )}

      {isOrganizer && <EventJourney event={currentEvent} onShare={() => setQrOpen(true)} />}

      {isOrganizer && <PageChecklist event={currentEvent} />}

      {isOrganizer && <EventControls event={currentEvent} />}

      {/* Applications: a short summary here; reviewing happens on the Applications page */}
      {currentEvent.applications_enabled && <ApplicationsSummary eventId={currentEvent.id} />}

      {/* Guests + gate activity (an applications-only event has no guests yet) */}
      {!appsOnly && (
      <div className="grid gap-6 xl:grid-cols-12">
        <AttendeesCard
          className={formOnly ? 'xl:col-span-12' : 'xl:col-span-8'}
          eventId={currentEvent.id}
          tickets={tickets}
          loading={ticketsLoading}
          formOnly={formOnly}
          hasForm={Boolean(currentEvent.registration_form)}
          canMessage={isOrganizer}
          ticketTypes={(currentEvent.ticket_types ?? []).map((t) => ({ id: t.id, name: t.name }))}
          onOpen={setSelectedTicket}
          onCopyLink={copyLink}
          canCheckIn={!formOnly}
          limit={6}
          seeAllHref="/app/attendees"
        />

        {!formOnly && (
        <div className="space-y-6 xl:col-span-4">
          {guestsOn && !formOnly && <ArrivalsCard eventId={currentEvent.id} />}

          {!formOnly && (
          <Card className="flex flex-col overflow-hidden">
            <CardHeader
              title="Gate activity"
              description="Updates every few seconds"
              actions={
                <span className="relative flex h-2.5 w-2.5" aria-hidden>
                  <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
                  <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-emerald-500" />
                </span>
              }
            />
            <div className="max-h-[360px] overflow-y-auto">
              {gateStats?.recent_scans?.length ? (
                <ul className="divide-y divide-ink-100">
                  {gateStats.recent_scans.map((scan) => (
                    <li key={scan.id} className="flex items-start gap-3 px-5 py-3">
                      <span
                        className={cn(
                          'mt-0.5 rounded-md px-1.5 py-0.5 text-xs font-bold',
                          scan.scan_type === 'gate_in' ? 'bg-emerald-50 text-emerald-700' : 'bg-marigold-50 text-marigold-800',
                        )}
                      >
                        {scan.scan_type === 'gate_in' ? 'In' : 'Out'}
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold text-ink-900">{scan.attendee_name}</p>
                        <p className="truncate text-xs text-ink-500">{scan.gate_name}</p>
                      </div>
                      <time className="shrink-0 text-xs tabular text-ink-500" dateTime={scan.scanned_at}>
                        {fmtTime(scan.scanned_at)}
                      </time>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState icon={<ScanLine className="h-6 w-6" />} title="No scans yet" description="Check-ins and exits appear here as your crew scans passes." />
              )}
            </div>
          </Card>
          )}
        </div>
        )}
      </div>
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
    </Page>
  )
}

/* ------------------------------------------------------------------ */
/* Pieces                                                               */

const Page: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="w-full space-y-6 px-4 py-6 sm:px-6 lg:px-8 lg:py-8 2xl:px-10">{children}</div>
)

const cumulative = (counts: number[]) => counts.reduce<number[]>((acc, n) => [...acc, (acc.at(-1) ?? 0) + n], [])

const compactMoney = (n: number) => {
  const abs = Math.abs(n)
  const sign = n < 0 ? '−' : ''
  if (abs >= 100000) return `${sign}Rs ${(abs / 100000).toLocaleString(undefined, { maximumFractionDigits: 2 })}L`
  if (abs >= 1000) return `${sign}Rs ${(abs / 1000).toLocaleString(undefined, { maximumFractionDigits: 1 })}k`
  return `${sign}Rs ${abs.toLocaleString()}`
}

const kpiTones = {
  brand: 'bg-brand-50 text-brand-600',
  success: 'bg-emerald-50 text-emerald-700',
  warning: 'bg-marigold-50 text-marigold-700',
  neutral: 'bg-ink-100 text-ink-600',
}

interface KpiProps {
  icon: React.ReactNode
  tone: keyof typeof kpiTones
  label: string
  value: React.ReactNode
  sub?: React.ReactNode
  spark?: number[]
  meter?: { value: number; color: string }
  live?: boolean
  href?: string
}

const Kpi: React.FC<KpiProps> = ({ icon, tone, label, value, sub, spark, meter, live, href }) => {
  const body = (
    <>
      <div className="flex items-center gap-2">
        <span className={cn('flex h-7 w-7 items-center justify-center rounded-lg', kpiTones[tone])}>{icon}</span>
        <span className="text-sm font-medium text-ink-600">{label}</span>
        {live && <span className="ml-auto h-2 w-2 rounded-full bg-emerald-500" title="Live" aria-hidden />}
      </div>
      <div className="mt-3 flex items-end justify-between gap-3">
        <p className="font-display text-[28px] font-bold leading-none tabular text-ink-900">{value}</p>
        {spark && (
          <div className="h-9 w-20" aria-hidden>
            <Line options={sparkOptions} data={{ labels: spark.map((_, i) => i), datasets: [{ data: spark, borderColor: chartColors.brand }] }} />
          </div>
        )}
      </div>
      {meter && (
        <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-ink-100" aria-hidden>
          <div className={cn('h-full rounded-full transition-[width] duration-500', meter.color)} style={{ width: `${Math.max(Math.min(meter.value, 100), 2)}%` }} />
        </div>
      )}
      {sub && <p className="mt-2 text-xs text-ink-500">{sub}</p>}
    </>
  )
  const cls = 'block min-w-0 p-4 sm:p-5'
  return href ? (
    <Link to={href} className={cn(cls, 'transition-colors hover:bg-ink-50')}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  )
}
