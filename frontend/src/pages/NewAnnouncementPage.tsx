import React, { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, BookmarkPlus, CalendarDays, Mail, Megaphone, MessageSquareText, Send, Users } from 'lucide-react'
import { Button, Card, EmptyState, Input, Modal, Select, Textarea, useToast } from '@/components/ui'
import { announcementsApi, FILL_INS, isUnicode, type AnnouncementQuote, type AnnouncementTo, type ComposeState } from '@/lib/announcements'
import { useCurrentEvent } from '@/lib/event-context'
import { useModuleEnabled } from '@/lib/modules'
import { cn } from '@/lib/utils'

const GUEST_TEMPLATES = [
  { label: 'Reminder', subject: 'See you soon', body: 'A quick reminder: the event is coming up. Keep your pass ready on your phone, and arrive a little early to skip the queue.' },
  { label: 'Venue or time change', subject: 'Important change', body: 'Please note a change: [write the new venue or time here]. Everything else stays the same. Sorry for any trouble.' },
  { label: 'Doors open', subject: 'Doors are open', body: 'The doors are open! Have your QR pass ready at the gate.' },
  { label: 'Thank you', subject: 'Thank you for coming', body: 'Thank you for joining us. We hope you enjoyed it. See you at the next one!' },
]
const APPLICANT_TEMPLATES = [
  { label: 'Shortlisted: next steps', subject: 'Next steps', body: 'Congratulations on being selected. Here is what happens next: [write the date, place and what to bring].' },
  { label: 'Results are out', subject: 'Results are out', body: 'The results of the selection are out. Please check your email for your result.' },
  { label: 'Reminder', subject: 'A reminder', body: 'A quick reminder: [write the reminder here].' },
]

const n = (x: number) => x.toLocaleString('en-IN')

/** /app/announcements/new: write an announcement (module sms). The form on the left; on wide screens the SMS
 *  preview, who it reaches and the cost stay beside it. Shortcuts from Attendees / Applications pass the people
 *  they picked in the router state (ComposeState). After sending: that announcement's page. */
export const NewAnnouncementPage: React.FC = () => {
  const { currentEvent: ev } = useCurrentEvent()
  const state = (useLocation().state ?? {}) as ComposeState
  const navigate = useNavigate()
  const toast = useToast()
  const qc = useQueryClient()
  const appsModule = useModuleEnabled('applications')
  const ids = state.ids?.length && state.eventId === ev?.id ? state.ids : undefined
  const picked = Boolean(ids)
  const guestsOn = Boolean(ev) && !(ev!.applications_enabled && ev!.tickets_enabled === false)
  const canApplicants = Boolean(ev?.applications_enabled) && appsModule
  const back = state.from ?? { href: '/app/announcements', label: 'Announcements' }

  const [to, setTo] = useState<AnnouncementTo>(state.to ?? (guestsOn ? 'guests' : 'applicants'))
  const [audience, setAudience] = useState(state.audience ?? 'all')
  const [email, setEmail] = useState(!state.smsOnly)
  const [sms, setSms] = useState(Boolean(state.smsOnly))
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [quote, setQuote] = useState<AnnouncementQuote | null>(null)
  const [quoteError, setQuoteError] = useState('')
  const [templateName, setTemplateName] = useState<string | null>(null)
  const [leaving, setLeaving] = useState(false)
  const bodyRef = useRef<HTMLTextAreaElement>(null)
  const sentRef = useRef(false)
  const { data: saved = [] } = useQuery({ queryKey: ['announcement-templates'], queryFn: announcementsApi.templates })
  const dirty = Boolean(subject.trim() || body.trim())

  // Closing the tab or reloading with a half-written message asks first
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => {
      if (sentRef.current) return
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const draft = { to, audience, ids, subject: subject.trim(), body: body.trim(), email, sms }
  // Who it reaches and what the SMS costs (waits for typing to pause: the cost depends on the length)
  useEffect(() => {
    let live = true
    setQuote(null)
    setQuoteError('')
    if (!ev || (!email && !sms)) return
    const timer = setTimeout(() => {
      announcementsApi
        .quote(ev.id, { ...draft, body: draft.body || 'x' })
        .then((q) => live && setQuote(q))
        .catch((e: Error) => {
          if (!live) return
          setQuote({ people: 0, recipients: 0, sms_recipients: 0 })
          setQuoteError(e.message)
        })
    }, 400)
    return () => {
      live = false
      clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ev?.id, to, audience, ids?.join(','), email, sms, subject, body])

  const typed = `${ev?.title ?? ''}: ${subject.trim() ? `${subject.trim()}. ` : ''}${body.trim()}`.replace(/\n/g, ' ').slice(0, 450)
  // With fill-ins, show one real person's SMS (from the quote) so the length and cost are true
  const smsText = body.trim() && quote?.sms_sample ? quote.sms_sample : typed
  const hasFillIns = FILL_INS.some((f) => `${subject}${body}`.includes(f.key))
  const smsShort = sms && !!quote && (quote.sms_ready === false || (quote.sms_credits ?? 0) > (quote.sms_balance ?? 0))
  const reach = quote ? Math.max(email ? quote.recipients : 0, sms ? quote.sms_recipients : 0) : 0
  const canSend = (email || sms) && body.trim() && (!email || subject.trim()) && !!quote && reach > 0 && !smsShort && !quoteError

  const insert = (key: string) => {
    const el = bodyRef.current
    const at = el ? el.selectionStart : body.length
    setBody((b) => b.slice(0, at) + key + b.slice(at))
    requestAnimationFrame(() => {
      el?.focus()
      el?.setSelectionRange(at + key.length, at + key.length)
    })
  }
  const saveTemplate = useMutation({
    mutationFn: () => announcementsApi.saveTemplate({ name: templateName!.trim(), kind: to, subject: subject.trim(), body: body.trim() }),
    onSuccess: (t) => {
      void qc.invalidateQueries({ queryKey: ['announcement-templates'] })
      setTemplateName(null)
      toast.success(`Saved “${t.name}”`, 'Find it under “Start from” next time.')
    },
    onError: (e: Error) => toast.error('Couldn’t save the template', e.message),
  })
  const send = useMutation({
    mutationFn: () => announcementsApi.send(ev!.id, draft),
    onSuccess: (a) => {
      sentRef.current = true
      void qc.invalidateQueries({ queryKey: ['announcements', ev!.id] })
      void qc.invalidateQueries({ queryKey: ['guest-messages', ev!.id] })
      void qc.invalidateQueries({ queryKey: ['mySms'] })
      const parts = [a.by_email && `${a.recipients} by email`, a.sms_recipients && `${a.sms_recipients} by SMS`].filter(Boolean)
      toast.success('Announcement sent', `${parts.join(' and ')}.`)
      navigate(`/app/announcements/${a.id}`, { replace: true })
    },
    onError: (e: Error) => toast.error('Couldn’t send', e.message),
  })

  const goBack = () => (dirty ? setLeaving(true) : navigate(back.href))

  if (!ev) {
    return (
      <div className="w-full px-4 py-6 sm:px-6 lg:px-8 lg:py-8 2xl:px-10">
        <Card>
          <EmptyState icon={<Megaphone className="h-6 w-6" />} title="No event selected" description="Pick an event at the top first." />
        </Card>
      </div>
    )
  }

  const templates = to === 'applicants' ? APPLICANT_TEMPLATES : GUEST_TEMPLATES
  const mine = saved.filter((t) => t.kind === 'any' || t.kind === to)
  const ticketTypes = (ev.ticket_types ?? []).map((t) => ({ id: t.id, name: t.name }))
  const tags = state.tags ?? []

  return (
    <div className="w-full px-4 py-6 sm:px-6 lg:px-8 lg:py-8 2xl:px-10">
      <button type="button" onClick={goBack} className="inline-flex items-center gap-1.5 text-sm font-semibold text-ink-600 hover:text-brand-700">
        <ArrowLeft className="h-4 w-4" aria-hidden />
        {back.label}
      </button>
      <h1 className="mt-3 font-display text-2xl font-bold text-ink-900 sm:text-3xl">{picked ? `Message ${state.pickedLabel ?? `${ids!.length} people`}` : 'New announcement'}</h1>
      <p className="mt-1 text-sm text-ink-600">By email (with an app notification), by SMS on your credits, or both.</p>

      <div className="mt-6 grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
        {/* The message */}
        <div className="space-y-5">
          <Card className="space-y-4 p-5">
            <div className="flex items-center gap-3 rounded-xl border border-brand-200 bg-brand-50 px-3 py-2.5">
              <CalendarDays className="h-5 w-5 shrink-0 text-brand-700" aria-hidden />
              <div className="min-w-0">
                <p className="text-xs font-medium text-ink-500">Event</p>
                <p className="truncate text-sm font-semibold text-ink-900">{ev.title}</p>
              </div>
            </div>
            {picked ? (
              <div className="flex items-center gap-3 rounded-xl border border-ink-200 px-3 py-2.5">
                <Users className="h-5 w-5 shrink-0 text-ink-500" aria-hidden />
                <div className="min-w-0">
                  <p className="text-xs font-medium text-ink-500">To</p>
                  <p className="truncate text-sm font-semibold text-ink-900">{state.pickedLabel ?? `${ids!.length} people`}</p>
                </div>
              </div>
            ) : (
              <div className="grid gap-4 sm:grid-cols-2">
                {guestsOn && canApplicants && (
                  <Select
                    label="Send to"
                    value={to}
                    onChange={(e) => {
                      setTo(e.target.value as AnnouncementTo)
                      setAudience('all')
                    }}
                  >
                    <option value="guests">Attendees</option>
                    <option value="applicants">Applicants</option>
                  </Select>
                )}
                <Select label="Who" value={audience} onChange={(e) => setAudience(e.target.value)}>
                  {to === 'applicants' ? (
                    <>
                      <option value="all">All applicants</option>
                      <option value="pending">To review</option>
                      <option value="accepted">Accepted</option>
                      <option value="rejected">Not selected</option>
                    </>
                  ) : (
                    <>
                      <option value="all">Everyone registered</option>
                      <option value="not_arrived">Not arrived yet</option>
                      <option value="inside">Inside now</option>
                      {tags.map((t) => (
                        <option key={t} value={`tag:${t}`}>
                          Tagged {t}
                        </option>
                      ))}
                      {ticketTypes.map((t) => (
                        <option key={t.id} value={`type:${t.id}`}>
                          {t.name} ticket holders
                        </option>
                      ))}
                    </>
                  )}
                </Select>
              </div>
            )}
            <fieldset>
              <legend className="text-sm font-medium text-ink-800">Send by</legend>
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                <Channel icon={<Mail className="h-4 w-4" />} label="Email" hint="Free · plus an app notification" checked={email} onChange={setEmail} />
                <Channel icon={<MessageSquareText className="h-4 w-4" />} label="SMS" hint="Uses your SMS credits" checked={sms} onChange={setSms} />
              </div>
            </fieldset>
          </Card>

          <Card className="space-y-4 p-5">
            <Select
              label="Start from"
              value=""
              onChange={(e) => {
                const v = e.target.value
                const t = v.startsWith('mine:') ? mine.find((x) => x.id === v.slice(5)) : templates.find((x) => x.label === v)
                if (t) {
                  setSubject(t.subject)
                  setBody(t.body)
                }
              }}
            >
              <option value="">Write my own</option>
              {mine.length > 0 && (
                <optgroup label="Your templates">
                  {mine.map((t) => (
                    <option key={t.id} value={`mine:${t.id}`}>
                      {t.name}
                    </option>
                  ))}
                </optgroup>
              )}
              <optgroup label="Examples">
                {templates.map((t) => (
                  <option key={t.label} value={t.label}>
                    {t.label}
                  </option>
                ))}
              </optgroup>
            </Select>
            {email && <Input label="Subject" required maxLength={150} value={subject} onChange={(e) => setSubject(e.target.value)} />}
            <Textarea
              ref={bodyRef}
              label="Message"
              required
              rows={sms && !email ? 4 : 8}
              maxLength={sms && !email ? 400 : 3000}
              value={body}
              onChange={(e) => setBody(e.target.value)}
              hint={email ? 'Emails start with “Namaste <name>,” and end with the event link.' : undefined}
            />
            <div className="-mt-2 flex flex-wrap items-center gap-1.5">
              <span className="text-xs text-ink-500">Add for each person:</span>
              {/* No links in SMS: they must be verified with the SMS provider first, so the pass link is email-only */}
              {FILL_INS.filter((f) => (f.for === 'any' || f.for === to) && !(sms && f.key === '{pass_link}')).map((f) => (
                <button
                  key={f.key}
                  type="button"
                  onClick={() => insert(f.key)}
                  className="rounded-full border border-ink-200 px-2.5 py-0.5 text-xs font-medium text-ink-700 hover:border-brand-400 hover:text-brand-700"
                  title={`Adds ${f.key}`}
                >
                  + {f.label}
                </button>
              ))}
              <button
                type="button"
                disabled={!body.trim()}
                onClick={() => setTemplateName(subject.trim() || '')}
                className="ml-auto inline-flex items-center gap-1 text-xs font-semibold text-brand-700 hover:underline disabled:text-ink-300 disabled:no-underline"
              >
                <BookmarkPlus className="h-3.5 w-3.5" aria-hidden />
                Save as template
              </button>
            </div>
            {quoteError && <p className="text-sm text-red-700">{quoteError}</p>}
          </Card>
        </div>

        {/* Preview, who it reaches, cost, Send: stays in view on wide screens */}
        <div className="space-y-4 lg:sticky lg:top-20">
          {sms && (
            <Card className="p-4 text-sm">
              <p className="text-xs font-semibold uppercase tracking-wide text-ink-500">SMS preview</p>
              <div className="mt-2 rounded-2xl rounded-tl-sm bg-ink-100 px-3 py-2.5">
                <p className="whitespace-pre-line break-words text-ink-900">{body.trim() ? smsText : <span className="text-ink-400">Your message appears here.</span>}</p>
              </div>
              <p className="mt-2 text-xs text-ink-500">
                {smsText.length} characters
                {quote?.sms_segments ? ` · ${quote.sms_segments} SMS each` : ''}
                {isUnicode(smsText) && ' · Nepali text fits 70 characters per SMS, so it uses about twice the credits'}
                {hasFillIns && ' · Shown for one person; names make each one a little different'}
              </p>
              <p className="mt-3 border-t border-ink-200 pt-3 text-xs text-ink-600">
                Please don’t add links to SMS. Our SMS provider has to verify each link first, and that takes time, so SMS with links can’t be sent for now. Share links by email instead.
              </p>
            </Card>
          )}
          <Card className="space-y-3 p-4">
            {!quoteError && <Summary quote={quote} email={email} sms={sms} />}
            <Button className="w-full" icon={<Send className="h-4 w-4" />} loading={send.isPending} disabled={!canSend} onClick={() => send.mutate()}>
              {quote && reach ? `Send to ${n(reach)}` : 'Send'}
            </Button>
            <Button className="w-full" variant="ghost" onClick={goBack}>
              Cancel
            </Button>
          </Card>
        </div>
      </div>

      {templateName !== null && (
        <Modal
          open
          onClose={() => setTemplateName(null)}
          title="Save as template"
          description="Use it again for any of your events. Fill-ins like {name} are kept."
          footer={
            <>
              <Button variant="secondary" onClick={() => setTemplateName(null)}>
                Cancel
              </Button>
              <Button loading={saveTemplate.isPending} disabled={!templateName.trim()} onClick={() => saveTemplate.mutate()}>
                Save
              </Button>
            </>
          }
        >
          <Input label="Template name" maxLength={80} autoFocus value={templateName} onChange={(e) => setTemplateName(e.target.value)} />
        </Modal>
      )}
      {leaving && (
        <Modal
          open
          onClose={() => setLeaving(false)}
          title="Leave without sending?"
          description="Your message isn’t sent and will be lost."
          footer={
            <>
              <Button variant="secondary" onClick={() => setLeaving(false)}>
                Keep writing
              </Button>
              <Button variant="danger" onClick={() => navigate(back.href)}>
                Leave
              </Button>
            </>
          }
        >
          <p className="text-sm text-ink-600">Tip: “Save as template” keeps it for next time.</p>
        </Modal>
      )}
    </div>
  )
}

export default NewAnnouncementPage

const Channel: React.FC<{ icon: React.ReactNode; label: string; hint: string; checked: boolean; onChange: (v: boolean) => void }> = ({ icon, label, hint, checked, onChange }) => (
  <label className={cn('flex cursor-pointer items-start gap-3 rounded-xl border p-3', checked ? 'border-brand-500 bg-brand-50/60' : 'border-ink-200 hover:bg-ink-50')}>
    <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-0.5 h-4 w-4 shrink-0 rounded border-ink-300 text-brand-600 focus:ring-brand-500/30" />
    <span>
      <span className="flex items-center gap-1.5 text-sm font-medium text-ink-900">
        {icon}
        {label}
      </span>
      <span className="mt-0.5 block text-xs text-ink-500">{hint}</span>
    </span>
  </label>
)

/** Who it reaches, and whether the credits are enough. */
const Summary: React.FC<{ quote: AnnouncementQuote | null; email: boolean; sms: boolean }> = ({ quote, email, sms }) => {
  if (!email && !sms) return <p className="text-sm text-red-700">Choose email, SMS or both.</p>
  if (!quote) return <p className="text-sm text-ink-500">Counting…</p>
  if (!quote.people) return <p className="text-sm text-ink-600">No one matches who you chose.</p>
  const short = sms && (quote.sms_credits ?? 0) > (quote.sms_balance ?? 0)
  return (
    <div className={cn('rounded-xl border p-3 text-sm', short || (sms && quote.sms_ready === false) ? 'border-red-200 bg-red-50' : 'border-transparent bg-ink-50')}>
      <p className="text-xs font-semibold uppercase tracking-wide text-ink-500">Who gets it</p>
      <ul className="mt-1 space-y-1 text-ink-800">
        {email && <li>{n(quote.recipients)} {quote.recipients === 1 ? 'person' : 'people'} by email</li>}
        {sms && (
          <li>
            {n(quote.sms_recipients)} by SMS
            {quote.sms_no_number ? <span className="text-ink-500"> · {n(quote.sms_no_number)} without a Nepali mobile number won’t get it</span> : null}
          </li>
        )}
      </ul>
      {sms && quote.sms_ready === false && <p className="mt-2 text-red-700">SMS sending isn’t connected yet. Send by email for now.</p>}
      {sms && quote.sms_ready !== false && (
        <p className={cn('mt-2', short ? 'text-red-700' : 'text-ink-600')}>
          Uses {n(quote.sms_credits ?? 0)} of your {n(quote.sms_balance ?? 0)} SMS credits.
          {short && (
            <>
              {' '}
              Not enough:{' '}
              <Link to="/app/billing" className="font-semibold underline">
                get more credits
              </Link>
              .
            </>
          )}
        </p>
      )}
    </div>
  )
}
