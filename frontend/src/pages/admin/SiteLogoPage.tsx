import React, { useEffect, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button, Card, ErrorState, ImageUpload, PageHeader, Skeleton, useToast } from '@/components/ui'
import { Logo } from '@/components/ui/Logo'
import { siteBrandingApi, useSiteBranding, type SiteBranding } from '@/lib/site-branding'
import { PAGE } from './shared'

/** Superadmin → Site logo: the Eventlaya logo on the website, the browser icon and the mobile app logo. */
export const SiteLogoPage: React.FC = () => {
  const toast = useToast()
  const qc = useQueryClient()
  const { data, isLoading, isError, refetch } = useSiteBranding()
  const [form, setForm] = useState<SiteBranding>({ logo: '', logo_white: '', icon: '', app_logo: '' })
  useEffect(() => {
    if (data) setForm({ logo: data.logo, logo_white: data.logo_white, icon: data.icon ?? '', app_logo: data.app_logo ?? '' })
  }, [data])

  const save = useMutation({
    mutationFn: (b: SiteBranding) => siteBrandingApi.save(b),
    onSuccess: (b) => {
      qc.setQueryData(['site-branding'], b)
      toast.success('Logo saved')
    },
    onError: (err: Error) => toast.error('Couldn’t save the logo', err.message),
  })

  return (
    <div className={PAGE}>
      <PageHeader title="Site logo" description="The Eventlaya logo on the website, the browser icon and the logo inside the mobile app. Leave empty to use the built-in ones." />
      {isLoading ? (
        <Skeleton className="h-64" />
      ) : isError ? (
        <ErrorState onRetry={() => refetch()} />
      ) : (
        <Card className="max-w-2xl space-y-5 p-5">
          <h2 className="text-sm font-semibold uppercase text-ink-500">Website</h2>
          <ImageUpload label="Logo" kind="logo" value={form.logo} onChange={(url) => setForm((f) => ({ ...f, logo: url ?? '' }))} hint="Wide logo, transparent PNG works best. Shown about 36 px tall." />
          <ImageUpload label="Logo on dark backgrounds" kind="logo" value={form.logo_white} onChange={(url) => setForm((f) => ({ ...f, logo_white: url ?? '' }))} hint="Optional light version for the dark footer. Without it the main logo is used." />
          <ImageUpload
            label="Browser icon"
            kind="logo"
            value={form.icon ?? ''}
            onChange={(url) => setForm((f) => ({ ...f, icon: url ?? '' }))}
            hint="The small icon in the browser tab and on phone home screens. A square PNG, at least 512 × 512, with the mark filling most of it. Empty uses the built-in icon."
          />
          <h2 className="border-t border-ink-200 pt-5 text-sm font-semibold uppercase text-ink-500">Mobile app</h2>
          <ImageUpload
            label="Mobile app logo"
            kind="logo"
            value={form.app_logo ?? ''}
            onChange={(url) => setForm((f) => ({ ...f, app_logo: url ?? '' }))}
            hint="Shown in the Eventlaya app on the opening screen and the sign-in page. Wide, transparent PNG works best. The app picks it up the next time it is opened. Empty uses the logo built into the app. The app icon on the phone's home screen comes with each app release and can't be changed here."
          />
          <div className="flex flex-wrap items-center gap-6 rounded-xl border border-ink-200 p-4">
            <span className="text-xs font-semibold uppercase text-ink-500">Now live</span>
            <Logo />
            <span className="rounded-lg bg-ink-900 p-2">
              <Logo inverted />
            </span>
            <img src={data?.icon || '/icon-192.png'} alt="Browser icon" className="h-8 w-8 rounded-md" />
            <span className="flex items-center gap-2 text-xs text-ink-500">
              App:
              {data?.app_logo ? <img src={data.app_logo} alt="Mobile app logo" className="h-8 w-auto" /> : <span>built-in logo</span>}
            </span>
          </div>
          <div className="flex justify-end gap-2">
            {(data?.logo || data?.logo_white || data?.icon || data?.app_logo) && (
              <Button variant="secondary" loading={save.isPending} onClick={() => save.mutate({ logo: '', logo_white: '', icon: '', app_logo: '' })}>
                Use built-in logos
              </Button>
            )}
            <Button loading={save.isPending} onClick={() => save.mutate(form)}>
              Save
            </Button>
          </div>
        </Card>
      )}
    </div>
  )
}
