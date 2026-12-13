import React, { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BookmarkPlus, Mail, Megaphone, MessageSquareText, Plus, RotateCw, Trash2 } from 'lucide-react'
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, Modal, PageHeader, Skeleton, useToast } from '@/components/ui'
import { AnnouncementComposer } from '@/components/AnnouncementComposer'
import { announcementsApi, audienceLabel, DELIVERY, isInFlight, RESENDABLE, type Announcement, type DeliveryStatus } from '@/lib/announcements'
import { useCurrentEvent } from '@/lib/event-context'
import { useModuleEnabled } from '@/lib/modules'
import { fmtCredits, smsApi } from '@/lib/sms'
import { cn } from '@/lib/utils'

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })

/** Announcements (module `sms`): everything sent to attendees and applicants, who each SMS reached, resend the failed. */
export const AnnouncementsPage: React.FC = () => {
  const { currentEvent: ev } = useCurrentEvent()
  const [composing, setComposing] = useState(false)
  const [openId, setOpenId] = useState<string | null>(null)
  const appsModule = useModuleEnabled('applications')
  const { data: sms } = useQuery({ queryKey: ['mySms'], queryFn: smsApi.mine })
  const { data = [], isLoading, isError, refetch } = useQuery({
    queryKey: ['announcements', ev?.id],
    queryFn: () => announcementsApi.list(ev!.id),
    enabled: Boolean(ev),
    // Keep the counts moving while texts are still going out
    refetchInterval: (q) => ((q.state.data ?? []).some((m) => isInFlight(m.sms)) ? 4000 : false),
  })
  const guestsOn = Boolean(ev) && !(ev!.applications_enabled && ev!.tickets_enabled === false)
  const types = (ev?.ticket_types ?? []).map((t) => ({ id: t.id, name: t.name }))
  const open = data.find((m) => m.id === openId)

  return (
    <div className="w-full space-y-6 px-4 py-6 sm:px-6 lg:px-8 lg:py-8 2xl:px-10">
      <PageHeader
        title="Announcements"
        description={ev ? `Email and SMS to everyone at ${ev.title}, and who each one reached.` : undefined}
        actions={
          ev ? (
            <div className="flex flex-wrap items-center gap-2">
              {sms && (
                <Link to="/app/billing" className="rounded-lg border border-ink-200 px-3 py-1.5 text-sm text-ink-700 hover:bg-ink-50">
                  <span className="font-semibold tabular text-ink-900">{fmtCredits(sms.balance)}</span> SMS credits
                </Link>
              )}
              <Button icon={<Plus className="h-4 w-4" />} onClick={() => setComposing(true)}>
                New announcement
              </Button>
            </div>
          ) : undefined
        }
      />

      {!ev ? (
        <Card>
          <EmptyState icon={<Megaphone className="h-6 w-6" />} title="No event selected" description="Pick an event at the top to send announcements to its attendees or applicants." />
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <CardHeader title="Sent" description="Open one to see who got the SMS, why some failed, and to send those again." />
          {isLoading ? (
            <div className="space-y-3 p-5">
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-12" />
              ))}
            </div>
          ) : isError ? (
            <ErrorState message="Couldn’t load announcements." onRetry={() => refetch()} />
          ) : data.length === 0 ? (
            <EmptyState
              icon={<Megaphone className="h-6 w-6" />}
              title="Nothing sent yet"
              description="Tell attendees about a change, remind them to come, or let accepted applicants know what’s next."
              action={<Button onClick={() => setComposing(true)}>New announcement</Button>}
            />
          ) : (
            <ul className="divide-y divide-ink-100">
              {data.map((m) => (
                <li key={m.id}>
                  <button type="button" onClick={() => setOpenId(m.id)} className="flex w-full flex-col gap-2 px-5 py-3 text-left hover:bg-ink-50/70 md:flex-row md:items-center">
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-semibold text-ink-900">{m.subject || m.body}</p>
                      <p className="truncate text-xs text-ink-500">
                        {audienceLabel(m.kind, m.audience, types)} · {when(m.created_at)}
                        {m.automatic ? ' · Automatic reminder' : m.sent_by ? ` · ${m.sent_by}` : ''}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {m.by_email && (
                        <Badge tone="neutral">
                          <Mail className="mr-1 inline h-3 w-3" aria-hidden />
                          {m.recipients} email
                        </Badge>
                      )}
                      <SmsCounts m={m} />
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {ev && <TemplatesCard />}

      {composing && ev && (
        <AnnouncementComposer
          eventId={ev.id}
          eventTitle={ev.title}
          guestsOn={guestsOn}
          applicationsOn={Boolean(ev.applications_enabled) && appsModule}
          ticketTypes={types}
          onClose={() => setComposing(false)}
          onSent={(a) => a.sms_recipients > 0 && setOpenId(a.id)}
        />
      )}
      {open && ev && <DeliveriesModal eventId={ev.id} message={open} onClose={() => setOpenId(null)} />}
    </div>
  )
}

/** The organizer's saved announcements (for all their events). Saved from the "New announcement" form. */
const TemplatesCard: React.FC = () => {
  const toast = useToast()
  const qc = useQueryClient()
  const { data = [] } = useQuery({ queryKey: ['announcement-templates'], queryFn: announcementsApi.templates })
  const remove = useMutation({
    mutationFn: (id: string) => announcementsApi.deleteTemplate(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['announcement-templates'] })
      toast.success('Template deleted')
    },
    onError: (e: Error) => toast.error('Couldn’t delete it', e.message),
  })
  const forWho = { any: 'Anyone', guests: 'Attendees', applicants: 'Applicants' } as const
  return (
    <Card className="overflow-hidden">
      <CardHeader title="Your templates" description="Messages you saved to send again, for any of your events. Save one from the New announcement form." />
      {data.length === 0 ? (
        <EmptyState icon={<BookmarkPlus className="h-6 w-6" />} title="No templates yet" description="Write an announcement, then choose “Save as template”. Fill-ins like {name} and {pass_link} are kept." />
      ) : (
        <ul className="divide-y divide-ink-100">
          {data.map((t) => (
            <li key={t.id} className="flex items-start gap-3 px-5 py-3">
              <div className="min-w-0 flex-1">
                <p className="truncate font-semibold text-ink-900">
                  {t.name} <span className="ml-1 text-xs font-normal text-ink-500">{forWho[t.kind]}</span>
                </p>
                <p className="line-clamp-2 text-sm text-ink-600">{t.subject ? `${t.subject}. ` : ''}{t.body}</p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Delete ${t.name}`}
                loading={remove.isPending && remove.variables === t.id}
                onClick={() => window.confirm(`Delete the template “${t.name}”?`) && remove.mutate(t.id)}
              >
                <Trash2 className="h-4 w-4 text-ink-500" aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

/** "SMS: 118 sent · 4 failed · 12 no number" chips. */
const SmsCounts: React.FC<{ m: Announcement }> = ({ m }) => {
  if (!m.sms_text) return null
  const order: DeliveryStatus[] = ['sent', 'queued', 'sending', 'failed', 'no_credits', 'no_number']
  return (
    <>
      {order
        .filter((s) => m.sms[s])
        .map((s) => (
          <Badge key={s} tone={DELIVERY[s].tone} dot>
            {s === 'sent' && <MessageSquareText className="mr-1 inline h-3 w-3" aria-hidden />}
            {m.sms[s]} {DELIVERY[s].label.toLowerCase()}
          </Badge>
        ))}
    </>
  )
}

/** One announcement: its text, and each person's SMS result. Tick failed ones (or all of them) to send again. */
const DeliveriesModal: React.FC<{ eventId: string; message: Announcement; onClose: () => void }> = ({ eventId, message: m, onClose }) => {
  const toast = useToast()
  const qc = useQueryClient()
  const [tab, setTab] = useState<'all' | DeliveryStatus>(m.sms.failed || m.sms.no_credits ? 'failed' : 'all')
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const { data, isLoading } = useQuery({
    queryKey: ['announcement-deliveries', m.id],
    queryFn: () => announcementsApi.deliveries(eventId, m.id),
    enabled: Boolean(m.sms_text),
    refetchInterval: (q) => (q.state.data && isInFlight(q.state.data.counts) ? 3000 : false),
  })
  const rows = useMemo(() => {
    const all = data?.results ?? []
    if (tab === 'all') return all
    if (tab === 'failed') return all.filter((d) => RESENDABLE.includes(d.status))
    return all.filter((d) => d.status === tab)
  }, [data, tab])
  const resendable = (data?.results ?? []).filter((d) => RESENDABLE.includes(d.status))
  const ids = picked.size ? [...picked] : undefined
  const count = picked.size || resendable.length

  const { data: cost } = useQuery({
    queryKey: ['resend-quote', m.id, ids?.join(','), resendable.length],
    queryFn: () => announcementsApi.resendQuote(eventId, m.id, ids),
    enabled: resendable.length > 0,
  })
  const resend = useMutation({
    mutationFn: () => announcementsApi.resend(eventId, m.id, ids),
    onSuccess: (r) => {
      setPicked(new Set())
      setTab('all')
      void qc.invalidateQueries({ queryKey: ['announcement-deliveries', m.id] })
      void qc.invalidateQueries({ queryKey: ['announcements', eventId] })
      void qc.invalidateQueries({ queryKey: ['mySms'] })
      toast.success(`Sending ${r.queued} SMS again`, 'Only the ones that go through use credits.')
    },
    onError: (e: Error) => toast.error('Couldn’t resend', e.message),
  })
  const short = Boolean(cost) && cost!.sms_credits > cost!.sms_balance
  const toggle = (id: string) => setPicked((cur) => {
    const next = new Set(cur)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })
  const tabs: { key: 'all' | DeliveryStatus; label: string; n: number }[] = data
    ? [
        { key: 'all', label: 'Everyone', n: data.results.length },
        { key: 'sent', label: 'Sent', n: data.counts.sent },
        { key: 'failed', label: 'Failed', n: data.counts.failed + data.counts.no_credits },
        { key: 'no_number', label: 'No number', n: data.counts.no_number },
        ...(isInFlight(data.counts) ? [{ key: 'queued' as const, label: 'Waiting', n: data.counts.queued + data.counts.sending }] : []),
      ]
    : []

  return (
    <Modal
      open
      onClose={onClose}
      size="xl"
      title={m.subject || 'Announcement'}
      description={`${audienceLabel(m.kind, m.audience)} · ${when(m.created_at)}${m.automatic ? ' · Automatic reminder' : m.sent_by ? ` · ${m.sent_by}` : ''}`}
      footer={
        <>
          {resendable.length > 0 && (
            <p className={cn('mr-auto self-center text-sm', short ? 'text-red-700' : 'text-ink-600')}>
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
          )}
          <Button variant="secondary" onClick={onClose}>
            Close
          </Button>
          {resendable.length > 0 && (
            <Button icon={<RotateCw className="h-4 w-4" />} loading={resend.isPending} disabled={short} onClick={() => resend.mutate()}>
              {picked.size ? `Resend to ${picked.size} selected` : `Resend to ${count} failed`}
            </Button>
          )}
        </>
      }
    >
      <div className="space-y-4">
        <div className="rounded-xl border border-ink-200 bg-ink-50 p-3 text-sm text-ink-800">
          {m.sms_text ? (
            <>
              <p className="text-xs font-semibold uppercase tracking-wide text-ink-500">SMS</p>
              <p className="mt-1 whitespace-pre-line break-words">{m.sms_text}</p>
            </>
          ) : (
            <p className="whitespace-pre-line break-words">{m.body}</p>
          )}
          {m.by_email && <p className="mt-2 text-xs text-ink-500">Also emailed to {m.recipients} {m.recipients === 1 ? 'person' : 'people'}.</p>}
        </div>

        {!m.sms_text ? (
          <p className="text-sm text-ink-600">This one went by email only.</p>
        ) : isLoading || !data ? (
          <Skeleton className="h-40" />
        ) : (
          <>
            <div role="radiogroup" aria-label="Filter by result" className="-mx-1 flex gap-1 overflow-x-auto px-1">
              {tabs.map((t) => (
                <button
                  key={t.key}
                  role="radio"
                  aria-checked={tab === t.key}
                  onClick={() => setTab(t.key)}
                  className={cn('inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg px-3 text-sm font-medium', tab === t.key ? 'bg-brand-600 text-white' : 'text-ink-600 hover:bg-ink-100')}
                >
                  {t.label}
                  <span className={cn('rounded-md px-1.5 text-xs tabular', tab === t.key ? 'bg-white/15' : 'bg-ink-100 text-ink-600')}>{t.n}</span>
                </button>
              ))}
            </div>
            {rows.length === 0 ? (
              <p className="py-6 text-center text-sm text-ink-500">No one here.</p>
            ) : (
              <div className="max-h-[50vh] overflow-auto rounded-xl border border-ink-200">
                <table className="w-full text-left text-sm">
                  <thead className="sticky top-0 bg-ink-50 text-xs text-ink-500">
                    <tr>
                      <th scope="col" className="w-10 px-3 py-2">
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
                        <td className="px-3 py-2">
                          {RESENDABLE.includes(d.status) && (
                            <input type="checkbox" aria-label={`Select ${d.name}`} checked={picked.has(d.id)} onChange={() => toggle(d.id)} className="h-4 w-4 rounded border-ink-300 text-brand-600" />
                          )}
                        </td>
                        <td className="max-w-[220px] px-3 py-2">
                          <p className="truncate font-medium text-ink-900">{d.name || '–'}</p>
                          <p className="truncate text-xs text-ink-500">{d.email}</p>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 tabular text-ink-700">{d.phone || '–'}</td>
                        <td className="px-3 py-2">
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
          </>
        )}
      </div>
    </Modal>
  )
}

export default AnnouncementsPage
