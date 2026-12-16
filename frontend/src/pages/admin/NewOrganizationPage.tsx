import React, { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { ApiError } from '@/services/api'
import { useCities } from '@/lib/cities'
import { Button, ButtonLink, Card, CardHeader, Input, PageHeader, Select, useToast } from '@/components/ui'
import { platformApi, type NewOrganization } from './api'
import { LinkFallback } from './OrganizationActions'
import { PAGE, Switch } from './shared'

/**
 * Superadmin → Organizations → Add organization / Add vendor (`?type=vendor`).
 * The organization sets its own password from the welcome email. Starts on the Free plan.
 */
export const NewOrganizationPage: React.FC = () => {
  const [params] = useSearchParams()
  const cities = useCities()
  const toast = useToast()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [form, setForm] = useState<NewOrganization>(() => ({
    organization_name: '',
    email: '',
    role: params.get('type') === 'vendor' ? 'vendor' : 'organizer',
    phone: '',
    city: '',
    is_verified: false,
  }))
  const [errors, setErrors] = useState<Partial<Record<keyof NewOrganization, string>>>({})
  // The welcome email failed: show the set-password link to pass on by hand
  const [fallback, setFallback] = useState<{ id: string; name: string; link: string } | null>(null)
  const set = <K extends keyof NewOrganization>(k: K, v: NewOrganization[K]) => setForm((f) => ({ ...f, [k]: v }))
  const isVendor = form.role === 'vendor'

  const create = useMutation({
    mutationFn: () => platformApi.createOrganization({ ...form, organization_name: form.organization_name.trim(), email: form.email.trim() }),
    onSuccess: (res) => {
      void qc.invalidateQueries({ queryKey: ['platform', 'organizations'] })
      if (res.set_password_link) {
        setFallback({ id: res.id, name: res.name, link: res.set_password_link })
        return
      }
      toast.success(`${res.name} added`, `Welcome email sent to ${res.email}`)
      navigate(`/admin/organizations/${res.id}`)
    },
    onError: (err: Error) => {
      const data = err instanceof ApiError ? (err.data as Record<string, string[] | undefined>) : {}
      const fieldErrors = { organization_name: data?.organization_name?.[0], email: data?.email?.[0], role: data?.role?.[0], phone: data?.phone?.[0] }
      setErrors(fieldErrors)
      if (!Object.values(fieldErrors).some(Boolean)) toast.error(`Couldn’t add the ${isVendor ? 'vendor' : 'organization'}`, err.message)
    },
  })

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const errs: typeof errors = {}
    if (!form.organization_name.trim()) errs.organization_name = `Enter the ${isVendor ? 'business' : 'organization'} name.`
    if (!/^\S+@\S+\.\S+$/.test(form.email.trim())) errs.email = 'Enter a valid email address.'
    const digits = (form.phone ?? '').replace(/\D/g, '').length
    if (digits < 7 || digits > 15) errs.phone = 'Enter a valid mobile number.'
    setErrors(errs)
    if (!Object.keys(errs).length) create.mutate()
  }

  const back = (
    <Link to="/admin/organizations" className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-600 hover:text-ink-900">
      <ArrowLeft className="h-4 w-4" aria-hidden /> All organizations
    </Link>
  )

  if (fallback)
    return (
      <div className={PAGE}>
        {back}
        <PageHeader title={`${fallback.name} added`} />
        <Card className="max-w-2xl">
          <div className="space-y-5 p-5">
            <LinkFallback link={fallback.link} />
            <div className="flex justify-end">
              <ButtonLink to={`/admin/organizations/${fallback.id}`}>Open {isVendor ? 'vendor' : 'organization'}</ButtonLink>
            </div>
          </div>
        </Card>
      </div>
    )

  return (
    <div className={PAGE}>
      {back}
      <PageHeader
        title={isVendor ? 'Add vendor' : 'Add organization'}
        description="They get an email with a link to set their password. Starts on the Free plan."
      />
      <form noValidate onSubmit={submit} className="max-w-2xl space-y-6">
        <Card>
          <CardHeader title="Account" description="Who they are and how they sign in." />
          <div className="space-y-4 p-5">
            <Input
              label={isVendor ? 'Business name' : 'Organization name'}
              required
              autoFocus
              value={form.organization_name}
              error={errors.organization_name}
              onChange={(e) => set('organization_name', e.target.value)}
            />
            <div className="grid gap-4 sm:grid-cols-2">
              <Input label="Email" type="email" required value={form.email} error={errors.email} onChange={(e) => set('email', e.target.value)} hint="They sign in with this" />
              <Input label="Mobile number" type="tel" required placeholder="98XXXXXXXX" value={form.phone} error={errors.phone} onChange={(e) => set('phone', e.target.value)} />
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <Select label="Type" value={form.role} error={errors.role} onChange={(e) => set('role', e.target.value as NewOrganization['role'])}>
                <option value="organizer">Event company</option>
                <option value="vendor">Vendor / venue</option>
              </Select>
              <Select label="City" value={form.city} onChange={(e) => set('city', e.target.value)}>
                <option value="">Not set</option>
                {cities.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </Select>
            </div>
            <label className="flex items-center justify-between gap-4 rounded-[10px] border border-ink-200 p-3">
              <span className="text-sm">
                <span className="block font-medium text-ink-900">Verified</span>
                <span className="text-ink-500">Shows the blue tick next to their name</span>
              </span>
              <Switch checked={!!form.is_verified} label="Verified" onChange={(v) => set('is_verified', v)} />
            </label>
          </div>
        </Card>
        <div className="flex flex-wrap justify-end gap-2">
          <ButtonLink to="/admin/organizations" variant="secondary">
            Cancel
          </ButtonLink>
          <Button type="submit" loading={create.isPending}>
            Add and send email
          </Button>
        </div>
      </form>
    </div>
  )
}
