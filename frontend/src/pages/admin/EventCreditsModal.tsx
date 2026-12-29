import React, { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button, ImageUpload, Input, Modal, useToast } from '@/components/ui'
import { platformApi, type EventCredits, type FeaturedEventRow } from './api'
import { Switch } from './shared'

const ORGANIZER_LABELS = ['Organised by', 'Presented by', 'Hosted by', 'An event by']
const PARTNER_LABELS = ['Managed by', 'Co-organized by', 'In partnership with', 'Supported by', 'Sponsored by', 'Powered by']

/** Superadmin only: the line under the event title ("Organised by ... | Managed by ...") on any organizer's event page. */
export const EventCreditsModal: React.FC<{ event: FeaturedEventRow; onClose: () => void }> = ({ event, onClose }) => {
  const toast = useToast()
  const qc = useQueryClient()
  const [d, setD] = useState<EventCredits>({
    hide_organizer: event.hide_organizer,
    organizer_label: event.organizer_label,
    show_managed_by: event.show_managed_by,
    managed_by_label: event.managed_by_label,
    managed_by: event.managed_by,
    managed_by_logo: event.managed_by_logo,
  })
  const set = <K extends keyof EventCredits>(k: K, v: EventCredits[K]) => setD((x) => ({ ...x, [k]: v }))
  const partner = d.show_managed_by ? d.managed_by.trim() : ''

  const save = useMutation({
    mutationFn: () => platformApi.eventCredits(event.id, { ...d, organizer_label: d.organizer_label.trim(), managed_by_label: d.managed_by_label.trim(), managed_by: d.managed_by.trim() }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['admin-featured-events'] })
      void qc.invalidateQueries({ queryKey: ['publicEvent'] })
      toast.success(`Credits saved for ${event.title}`)
      onClose()
    },
    onError: (err: Error) => toast.error('Couldn’t save the credits', err.message),
  })

  return (
    <Modal
      open
      onClose={onClose}
      title="Credits on the event page"
      description={event.title}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={save.isPending} disabled={d.show_managed_by && !d.managed_by.trim()} onClick={() => save.mutate()}>Save</Button>
        </>
      }
    >
      <div className="space-y-5">
        <div className="rounded-xl border border-ink-200 bg-ink-50 px-4 py-3">
          <p className="text-xs font-medium text-ink-500">Preview</p>
          <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-ink-600">
            {!d.hide_organizer && <span>{d.organizer_label.trim() || 'Organised by'} <span className="font-semibold text-ink-900">{event.organizer_credit}</span></span>}
            {partner && (
              <span className="flex items-center gap-1.5">
                {d.managed_by_logo && <img src={d.managed_by_logo} alt="" className="h-5 w-5 rounded border border-ink-200 bg-white object-contain" />}
                <span>{d.managed_by_label.trim() || 'Managed by'} <span className="font-semibold text-ink-900">{partner}</span></span>
              </span>
            )}
            {d.hide_organizer && !partner && 'Nothing shows under the title.'}
          </p>
        </div>

        <section className="space-y-3">
          <Row title="Organizer" hint="Only the superadmin can change this." label="Show the organizer" checked={!d.hide_organizer} onChange={(v) => set('hide_organizer', !v)} />
          {!d.hide_organizer && (
            <>
              <Input label="Label" list="organizer-labels" maxLength={40} placeholder="Organised by" hint="Pick one or type your own. Empty = “Organised by”." value={d.organizer_label} onChange={(e) => set('organizer_label', e.target.value)} />
              <datalist id="organizer-labels">{ORGANIZER_LABELS.map((t) => <option key={t} value={t} />)}</datalist>
            </>
          )}
        </section>

        <section className="space-y-3 border-t border-ink-100 pt-5">
          <Row title="Partner credit" hint="A second name next to the organizer. The organizer can edit this too." label="Show the partner credit" checked={d.show_managed_by} onChange={(v) => set('show_managed_by', v)} />
          {d.show_managed_by && (
            <>
              <div className="grid gap-3 sm:grid-cols-2">
                <Input label="Label" list="partner-labels" maxLength={40} placeholder="Managed by" value={d.managed_by_label} onChange={(e) => set('managed_by_label', e.target.value)} />
                <Input label="Name" required maxLength={120} value={d.managed_by} onChange={(e) => set('managed_by', e.target.value)} />
              </div>
              <datalist id="partner-labels">{PARTNER_LABELS.map((t) => <option key={t} value={t} />)}</datalist>
              <ImageUpload label="Logo" kind="logo" shape="square" hint="Optional" value={d.managed_by_logo || null} onChange={(url) => set('managed_by_logo', url ?? '')} />
            </>
          )}
        </section>
      </div>
    </Modal>
  )
}

const Row: React.FC<{ title: string; hint: string; label: string; checked: boolean; onChange: (v: boolean) => void }> = ({ title, hint, label, checked, onChange }) => (
  <div className="flex items-start justify-between gap-4">
    <div>
      <p className="font-semibold text-ink-900">{title}</p>
      <p className="text-sm text-ink-500">{hint}</p>
    </div>
    <Switch checked={checked} onChange={onChange} label={label} />
  </div>
)
