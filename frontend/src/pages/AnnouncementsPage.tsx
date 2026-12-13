import React from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BookmarkPlus, Mail, Megaphone, MessageSquareText, Plus, Trash2 } from 'lucide-react'
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, PageHeader, Skeleton, useToast } from '@/components/ui'
import { announcementsApi, audienceLabel, DELIVERY, isInFlight, type Announcement, type DeliveryStatus } from '@/lib/announcements'
import { useCurrentEvent } from '@/lib/event-context'
import { fmtCredits, smsApi } from '@/lib/sms'

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })

/** Announcements (module `sms`): everything sent to attendees and applicants, who each SMS reached, resend the failed. */
export const AnnouncementsPage: React.FC = () => {
  const { currentEvent: ev } = useCurrentEvent()
  const navigate = useNavigate()
  const compose = () => navigate('/app/announcements/new')
  const { data: sms } = useQuery({ queryKey: ['mySms'], queryFn: smsApi.mine })
  const { data = [], isLoading, isError, refetch } = useQuery({
    queryKey: ['announcements', ev?.id],
    queryFn: () => announcementsApi.list(ev!.id),
    enabled: Boolean(ev),
    // Keep the counts moving while texts are still going out
    refetchInterval: (q) => ((q.state.data ?? []).some((m) => isInFlight(m.sms)) ? 4000 : false),
  })
  const types = (ev?.ticket_types ?? []).map((t) => ({ id: t.id, name: t.name }))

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
              <Button icon={<Plus className="h-4 w-4" />} onClick={compose}>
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
              action={<Button onClick={compose}>New announcement</Button>}
            />
          ) : (
            <ul className="divide-y divide-ink-100">
              {data.map((m) => (
                <li key={m.id}>
                  <Link to={`/app/announcements/${m.id}`} className="flex w-full flex-col gap-2 px-5 py-3 text-left hover:bg-ink-50/70 md:flex-row md:items-center">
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
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {ev && <TemplatesCard />}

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

export default AnnouncementsPage
