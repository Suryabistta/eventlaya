import React, { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BookmarkPlus, CalendarDays, Mail, MessageSquareText, Send } from 'lucide-react'
import { Button, Input, Modal, Select, Textarea, useToast } from '@/components/ui'
import { announcementsApi, FILL_INS, isUnicode, type Announcement, type AnnouncementQuote, type AnnouncementTo } from '@/lib/announcements'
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

export interface ComposerProps {
  eventId: string
  /** For the SMS preview; defaults to the current event's title */
  eventTitle?: string
  /** Who it goes to. With `ids` the people are fixed (picked rows, one person). */
  to?: AnnouncementTo
  audience?: string
  ids?: string[]
  /** "Hari Rai" or "3 attendees": shown instead of the audience picker when `ids` are given */
  pickedLabel?: string
  /** Start with SMS only (the "Send SMS" row action) */
  smsOnly?: boolean
  /** Event takes applications (applicants can be picked as the audience) */
  applicationsOn?: boolean
  /** Event has guests (attendees can be picked as the audience) */
  guestsOn?: boolean
  tags?: string[]
  ticketTypes?: { id: string; name: string }[]
  onClose: () => void
  onSent?: (a: Announcement) => void
}

/** Write an announcement: who gets it, email and/or SMS, what it costs, then send. Module `sms`. */
export const AnnouncementComposer: React.FC<ComposerProps> = ({
  eventId, eventTitle: titleProp, to: initialTo, audience: initialAudience, ids, pickedLabel, smsOnly, applicationsOn, guestsOn = true, tags = [], ticketTypes = [], onClose, onSent,
}) => {
  const toast = useToast()
  const qc = useQueryClient()
  const { currentEvent } = useCurrentEvent()
  const eventTitle = titleProp ?? (currentEvent?.id === eventId ? currentEvent.title : '')
  const appsModule = useModuleEnabled('applications')
  const canApplicants = Boolean(applicationsOn) && appsModule
  const [to, setTo] = useState<AnnouncementTo>(initialTo ?? (guestsOn ? 'guests' : 'applicants'))
  const [audience, setAudience] = useState(initialAudience ?? 'all')
  const [email, setEmail] = useState(!smsOnly)
  const [sms, setSms] = useState(Boolean(smsOnly))
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [quote, setQuote] = useState<AnnouncementQuote | null>(null)
  const [quoteError, setQuoteError] = useState('')
  const [templateName, setTemplateName] = useState<string | null>(null)
  const bodyRef = useRef<HTMLTextAreaElement>(null)
  const picked = Boolean(ids?.length)
  const { data: saved = [] } = useQuery({ queryKey: ['announcement-templates'], queryFn: announcementsApi.templates })

  const draft = { to, audience, ids, subject: subject.trim(), body: body.trim(), email, sms }
  // Who it reaches and what the SMS costs (waits for typing to pause: the cost depends on the length)
  useEffect(() => {
    let live = true
    setQuote(null)
    setQuoteError('')
    if (!email && !sms) return
    const timer = setTimeout(() => {
      announcementsApi
        .quote(eventId, { ...draft, body: draft.body || 'x' })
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
  }, [eventId, to, audience, ids?.join(','), email, sms, subject, body])

  const typed = `${eventTitle}: ${subject.trim() ? `${subject.trim()}. ` : ''}${body.trim()}`.replace(/\n/g, ' ').slice(0, 450)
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
    mutationFn: () => announcementsApi.send(eventId, draft),
    onSuccess: (a) => {
      void qc.invalidateQueries({ queryKey: ['announcements', eventId] })
      void qc.invalidateQueries({ queryKey: ['guest-messages', eventId] })
      void qc.invalidateQueries({ queryKey: ['mySms'] })
      const parts = [a.by_email && `${a.recipients} by email`, a.sms_recipients && `${a.sms_recipients} by SMS`].filter(Boolean)
      toast.success('Announcement sent', `${parts.join(' and ')}. See who got it in Announcements.`)
      onSent?.(a)
      onClose()
    },
    onError: (e: Error) => toast.error('Couldn’t send', e.message),
  })

  const templates = to === 'applicants' ? APPLICANT_TEMPLATES : GUEST_TEMPLATES
  const mine = saved.filter((t) => t.kind === 'any' || t.kind === to)
  const n = (x: number) => x.toLocaleString('en-IN')

  return (
    <Modal
      open
      onClose={onClose}
      size="lg"
      title={picked ? `Message ${pickedLabel ?? `${ids!.length} people`}` : 'New announcement'}
      description="By email (with an app notification), by SMS on your credits, or both."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button icon={<Send className="h-4 w-4" />} loading={send.isPending} disabled={!canSend} onClick={() => send.mutate()}>
            {quote && reach ? `Send to ${n(reach)}` : 'Send'}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {/* Which event this goes out for: organizers with several events see it at a glance */}
        {eventTitle && (
          <div className="flex items-center gap-3 rounded-xl border border-brand-200 bg-brand-50 px-3 py-2.5">
            <CalendarDays className="h-5 w-5 shrink-0 text-brand-700" aria-hidden />
            <div className="min-w-0">
              <p className="text-xs font-medium text-ink-500">Event</p>
              <p className="truncate text-sm font-semibold text-ink-900">{eventTitle}</p>
            </div>
          </div>
        )}
        {!picked && (
          <div className="grid gap-4 sm:grid-cols-2">
            {guestsOn && canApplicants ? (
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
            ) : null}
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
          rows={sms && !email ? 3 : 5}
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
          <span className="ml-auto">
            {templateName === null ? (
              <button
                type="button"
                disabled={!body.trim()}
                onClick={() => setTemplateName(subject.trim() || '')}
                className="inline-flex items-center gap-1 text-xs font-semibold text-brand-700 hover:underline disabled:text-ink-300 disabled:no-underline"
              >
                <BookmarkPlus className="h-3.5 w-3.5" aria-hidden />
                Save as template
              </button>
            ) : null}
          </span>
        </div>
        {templateName !== null && (
          <div className="flex items-end gap-2 rounded-xl border border-ink-200 p-3">
            <Input label="Template name" className="flex-1" maxLength={80} autoFocus value={templateName} onChange={(e) => setTemplateName(e.target.value)} />
            <Button variant="secondary" onClick={() => setTemplateName(null)}>
              Cancel
            </Button>
            <Button loading={saveTemplate.isPending} disabled={!templateName.trim()} onClick={() => saveTemplate.mutate()}>
              Save
            </Button>
          </div>
        )}
        {quoteError && <p className="text-sm text-red-700">{quoteError}</p>}

        {sms && (
          <div className="rounded-xl border border-ink-200 bg-ink-50 p-3 text-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-ink-500">SMS preview</p>
            <p className="mt-1 whitespace-pre-line break-words text-ink-900">{body.trim() ? smsText : <span className="text-ink-400">Your message appears here.</span>}</p>
            <p className="mt-2 text-xs text-ink-500">
              {smsText.length} characters
              {quote?.sms_segments ? ` · ${quote.sms_segments} SMS each` : ''}
              {isUnicode(smsText) && ' · Nepali text fits 70 characters per SMS, so it uses about twice the credits'}
              {hasFillIns && ' · Shown for one person; names make each one a little different'}
            </p>
            <p className="mt-2 border-t border-ink-200 pt-2 text-xs text-ink-600">
              Please don’t add links to SMS. Our SMS provider has to verify each link first, and that takes time, so SMS with links can’t be sent for now. Share links by email instead.
            </p>
          </div>
        )}

        {!quoteError && <Summary quote={quote} email={email} sms={sms} />}
      </div>
    </Modal>
  )
}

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
  const n = (x: number) => x.toLocaleString('en-IN')
  if (!email && !sms) return <p className="text-sm text-red-700">Choose email, SMS or both.</p>
  if (!quote) return <p className="text-sm text-ink-500">Counting…</p>
  if (!quote.people) return <p className="text-sm text-ink-600">No one matches who you chose.</p>
  const short = sms && (quote.sms_credits ?? 0) > (quote.sms_balance ?? 0)
  return (
    <div className={cn('rounded-xl border p-3 text-sm', short || (sms && quote.sms_ready === false) ? 'border-red-200 bg-red-50' : 'border-ink-200')}>
      <ul className="space-y-1 text-ink-800">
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
