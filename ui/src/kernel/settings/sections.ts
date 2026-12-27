// The settings sections in reading order: what each one is called in the nav,
// its heading, and one sentence on what it controls for you. The ids are the
// `/settings/:section` param and must stay stable (the command palette links them).

export type SettingsSectionId =
  | 'readiness'
  | 'models'
  | 'connections'
  | 'documents'
  | 'appearance'
  | 'storage'

export interface SettingsSection {
  id: SettingsSectionId
  label: string
  title: string
  lede: string
}

export const SECTIONS: readonly SettingsSection[] = [
  {
    id: 'readiness',
    label: 'Readiness',
    title: 'Readiness',
    lede: 'Whether every seat can reach its model. The page repeats what each server and agent said last; check again to ask them now.',
  },
  {
    id: 'models',
    label: 'Models',
    title: 'Models',
    lede: 'Which model fills each seat, where it runs and whether it is ready. Change any seat here; the lineup file keeps the choice.',
  },
  {
    id: 'connections',
    label: 'Connections',
    title: 'Connections',
    lede: 'Where models come from: coding agents you are signed in to, and model servers on this machine, your network or at a provider.',
  },
  {
    id: 'documents',
    label: 'Documents',
    title: 'Documents',
    lede: 'How a source is read when you add it, and whether a review may look up related work.',
  },
  {
    id: 'appearance',
    label: 'Appearance',
    title: 'Appearance',
    lede: 'How the desk looks in this browser: light or dark, roomy or dense, and the size of the type.',
  },
  {
    id: 'storage',
    label: 'Storage',
    title: 'Storage and access',
    lede: 'Where your work is kept, who can reach it, and when anything leaves this machine.',
  },
]

export const SECTION_BY_ID: Readonly<Record<SettingsSectionId, SettingsSection>> = Object.fromEntries(
  SECTIONS.map((s) => [s.id, s]),
) as Record<SettingsSectionId, SettingsSection>

export function sectionPath(id: SettingsSectionId): string {
  return id === 'readiness' ? '/settings' : `/settings/${id}`
}
