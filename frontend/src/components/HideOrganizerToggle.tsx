import React from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Eye, EyeOff } from 'lucide-react'
import { Button, useToast } from '@/components/ui'
import { isSuperadmin, useAuth } from '@/lib/auth'
import { platformApi } from '@/pages/admin/api'

/** Superadmin only: hide or show "Organised by" on any organizer's event page. Hidden for everyone else. */
export const HideOrganizerToggle: React.FC<{ id: string; hidden: boolean; className?: string }> = ({ id, hidden, className }) => {
  const { user } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()

  const toggle = useMutation({
    mutationFn: (next: boolean) => platformApi.hideOrganizer(id, next),
    onSuccess: async (_, next) => {
      toast.success(next ? '“Organised by” is hidden on this event page' : '“Organised by” shows on this event page again')
      // Keep the button busy until the page shows the new state
      await qc.invalidateQueries({ queryKey: ['publicEvent'] })
    },
    onError: (err: Error) => toast.error('Couldn’t update “Organised by”', err.message),
  })

  if (!isSuperadmin(user)) return null
  return (
    <Button
      variant="secondary"
      size="sm"
      className={className}
      icon={hidden ? <Eye className="h-4 w-4" aria-hidden /> : <EyeOff className="h-4 w-4" aria-hidden />}
      loading={toggle.isPending}
      onClick={() => toggle.mutate(!hidden)}
    >
      {hidden ? 'Show “Organised by”' : 'Hide “Organised by”'}
    </Button>
  )
}
