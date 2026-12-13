import React, { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Mail, Megaphone, RotateCw } from 'lucide-react'
import { Badge, Button, Card, EmptyState, ErrorState, Skeleton, useToast } from '@/components/ui'
import { announcementsApi, audienceLabel, DELIVERY, isInFlight, RESENDABLE, type DeliveryStatus } from '@/lib/announcements'
import { useCurrentEvent } from '@/lib/event-context'
import { fmtCredits } from '@/lib/sms'
import { cn } from '@/lib/utils'

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' })

const BackLink: React.FC = () => (
  <Link to="/app/announcements" className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-600 hover:text-brand-700">
    <ArrowLeft className="h-4 w-4" aria-hidden />
    Announcements
  </Link>
)

/** /app/announcements/:id: one announcement, what it said, and each person's SMS result.
 *  Tick failed ones (or none, for all failed) to send them again. */
export const AnnouncementDetailPage: React.FC = () => {
  const { id = '' } = useParams()
  const { currentEvent: ev } = useCurrentEvent()
  const toast = useToast()
  const qc = useQueryClient()
  const [tab, setTab] = useState<'all' | DeliveryStatus | null>(null)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['announcement-deliveries', id],
    queryFn: () => announcementsApi.deliveries(ev!.id, id),
    enabled: Boolean(ev && id),
    retry: false,
    refetchInterval: (q) => (q.state.data && isInFlight(q.state.data.counts) ? 3000 : false),
  })
  const m = data?.message
  // Opens on the failed ones when there are any
  const shown = tab ?? (data && (data.counts.failed || data.counts.no_credits) ? 'failed' : 'all')
  const rows = useMemo(() => {
    const all = data?.results ?? []
    if (shown === 'all') return all
    if (shown === 'failed') return all.filter((d) => RESENDABLE.includes(d.status))
    if (shown === 'queued') return all.filter((d) => d.status === 'queued' || d.status === 'sending')
    return all.filter((d) => d.status === shown)
  }, [data, shown])
  const resendable = (data?.results ?? []).filter((d) => RESENDABLE.includes(d.status))
  const ids = picked.size ? [...picked] : undefined
  const count = picked.size || resendable.length

  const { data: cost } = useQuery({
    queryKey: ['resend-quote', id, ids?.join(','), resendable.length],
    queryFn: () => announcementsApi.resendQuote(ev!.id, id, ids),
    enabled: Boolean(ev) && resendable.length > 0,
  })
  const resend = useMutation({
    mutationFn: () => announcementsApi.resend(ev!.id, id, ids),
    onSuccess: (r) => {
      setPicked(new Set())
      setTab('all')
      void qc.invalidateQueries({ queryKey: ['announcement-deliveries', id] })
      void qc.invalidateQueries({ queryKey: ['announcements', ev!.id] })
      void qc.invalidateQueries({ queryKey: ['mySms'] })
      toast.success(`Sending ${r.queued} SMS again`, 'Only the ones that go through use credits.')
    },
    onError: (e: Error) => toast.error('Couldn’t resend', e.message),
  })
  const short = Boolean(cost) && cost!.sms_credits > cost!.sms_balance
  const toggle = (rowId: string) =>
    setPicked((cur) => {
      const next = new Set(cur)
      if (next.has(rowId)) next.delete(rowId)
      else next.add(rowId)
      return next
    })

  const page = (children: React.ReactNode) => <div className="w-full space-y-6 px-4 py-6 sm:px-6 lg:px-8 lg:py-8 2xl:px-10">{children}</div>

  if (!ev) {
    return page(
      <Card>
        <EmptyState icon={<Megaphone className="h-6 w-6" />} title="No event selected" description="Pick an event at the top first." />
      </Card>,
    )
  }
  if (isLoading) {
    return page(
      <>
        <BackLink />
        <Skeleton className="h-10 w-2/3" />
        <Skeleton className="h-32" />
        <Skeleton className="h-64" />
      </>,
    )
  }
  if (isError || !data || !m) {
    const notFound = (error as { status?: number } | null)?.status === 404
    return page(
      <>
        <BackLink />
        <Card>
          {notFound ? (
            <EmptyState
              icon={<Megaphone className="h-6 w-6" />}
              title="Announcement not found"
              description={`It isn’t one of ${ev.title}’s announcements. If it was sent for another event, pick that event at the top.`}
              action={
                <Link to="/app/announcements" className="font-semibold text-brand-700 hover:underline">
                  See this event’s announcements
                </Link>
              }
            />
          ) : (
            <ErrorState message="Couldn’t load this announcement." onRetry={() => refetch()} />
          )}
        </Card>
      </>,
    )
  }

  const tabs: { key: 'all' | DeliveryStatus; label: string; n: number }[] = [
    { key: 'all', label: 'Everyone', n: data.results.length },
    { key: 'sent', label: 'Sent', n: data.counts.sent },
    { key: 'failed', label: 'Failed', n: data.counts.failed + data.counts.no_credits },
    { key: 'no_number', label: 'No number', n: data.counts.no_number },
    ...(isInFlight(data.counts) ? [{ key: 'queued' as const, label: 'Waiting', n: data.counts.queued + data.counts.sending }] : []),
  ]
  const types = (ev.ticket_types ?? []).map((t) => ({ id: t.id, name: t.name }))

  return page(
    <>
      <div>
        <BackLink />
        <h1 className="mt-3 break-words font-display text-2xl font-bold text-ink-900 sm:text-3xl">{m.subject || 'Announcement'}</h1>
        <p className="mt-1 text-sm text-ink-600">
          {ev.title} · {audienceLabel(m.kind, m.audience, types)} · {when(m.created_at)}
          {m.automatic ? ' · Automatic reminder' : m.sent_by ? ` · by ${m.sent_by}` : ''}
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        {m.sms_text && (
          <Card className="p-5 text-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-ink-500">SMS</p>
            <div className="mt-2 rounded-2xl rounded-tl-sm bg-ink-100 px-3 py-2.5">
              <p className="whitespace-pre-line break-words text-ink-900">{m.sms_text}</p>
            </div>
          </Card>
        )}
        {m.by_email && (
          <Card className="p-5 text-sm">
            <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-ink-500">
              <Mail className="h-3.5 w-3.5" aria-hidden />
              Email · {m.recipients} {m.recipients === 1 ? 'person' : 'people'}
            </p>
            <p className="mt-2 whitespace-pre-line break-words text-ink-800">{m.body}</p>
          </Card>
        )}
      </div>

      {!m.sms_text ? (
        <p className="text-sm text-ink-600">This one went by email only, with an app notification.</p>
      ) : (
        <Card className="overflow-hidden">
          <div className="flex flex-col gap-3 border-b border-ink-100 px-5 py-4 md:flex-row md:items-center">
            <div className="min-w-0 flex-1">
              <h2 className="font-semibold text-ink-900">Who got the SMS</h2>
              <p className="text-sm text-ink-600">Tick failed ones to send just those again, or resend to all failed.</p>
            </div>
            {resendable.length > 0 && (
              <div className="flex flex-col items-stretch gap-1 md:items-end">
                <Button icon={<RotateCw className="h-4 w-4" />} loading={resend.isPending} disabled={short} onClick={() => resend.mutate()}>
                  {picked.size ? `Resend to ${picked.size} selected` : `Resend to ${count} failed`}
                </Button>
                <p className={cn('text-xs', short ? 'text-red-700' : 'text-ink-500')}>
                  {cost ? `Uses up to ${fmtCredits(cost.sms_credits)} of your ${fmtCredits(cost.sms_balance)} credits` : ''}
                  {short && (
                    <>
                      {' · '}
                      <Link to="/app/billing" className="font-semibold underline">
                        get more credits
                      </Link>
                    </>
                  )}
                </p>
              </div>
            )}
          </div>
          <div role="radiogroup" aria-label="Filter by result" className="flex gap-1 overflow-x-auto px-5 py-3">
            {tabs.map((t) => (
              <button
                key={t.key}
                type="button"
                role="radio"
                aria-checked={shown === t.key}
                onClick={() => setTab(t.key)}
                className={cn('inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-3 text-sm font-medium', shown === t.key ? 'bg-brand-600 text-white' : 'text-ink-600 hover:bg-ink-100')}
              >
                {t.label}
                <span className={cn('rounded-md px-1.5 text-xs tabular', shown === t.key ? 'bg-white/15' : 'bg-ink-100 text-ink-600')}>{t.n}</span>
              </button>
            ))}
          </div>
          {rows.length === 0 ? (
            <p className="px-5 pb-8 pt-4 text-center text-sm text-ink-500">No one here.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-y border-ink-100 bg-ink-50 text-xs text-ink-500">
                  <tr>
                    <th scope="col" className="w-10 px-5 py-2">
                      {rows.some((d) => RESENDABLE.includes(d.status)) && (
                        <input
                          type="checkbox"
                          aria-label="Select all failed"
                          checked={rows.filter((d) => RESENDABLE.includes(d.status)).every((d) => picked.has(d.id))}
                          onChange={(e) => setPicked(e.target.checked ? new Set(rows.filter((d) => RESENDABLE.includes(d.status)).map((d) => d.id)) : new Set())}
                          className="h-4 w-4 rounded border-ink-300 text-brand-600"
                        />
                      )}
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">Person</th>
                    <th scope="col" className="px-3 py-2 font-medium">Mobile</th>
                    <th scope="col" className="px-3 py-2 font-medium">Result</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink-100">
                  {rows.map((d) => (
                    <tr key={d.id}>
                      <td className="px-5 py-2.5">
                        {RESENDABLE.includes(d.status) && (
                          <input type="checkbox" aria-label={`Select ${d.name}`} checked={picked.has(d.id)} onChange={() => toggle(d.id)} className="h-4 w-4 rounded border-ink-300 text-brand-600" />
                        )}
                      </td>
                      <td className="max-w-[260px] px-3 py-2.5">
                        <p className="truncate font-medium text-ink-900">{d.name || '–'}</p>
                        <p className="truncate text-xs text-ink-500">{d.email}</p>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 tabular text-ink-700">{d.phone || '–'}</td>
                      <td className="px-3 py-2.5">
                        <Badge tone={DELIVERY[d.status].tone} dot>
                          {DELIVERY[d.status].label}
                        </Badge>
                        {d.reason && d.status !== 'no_number' && <p className="mt-0.5 text-xs text-ink-500">{d.reason}</p>}
                        {d.attempts > 1 && <p className="mt-0.5 text-xs text-ink-400">Tried {d.attempts} times</p>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}
    </>,
  )
}

export default AnnouncementDetailPage
