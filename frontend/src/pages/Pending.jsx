import { PageHeader } from '../components/ui'

// Screens of Phase F still being built on this branch: said plainly, never faked.
export default function Pending({ title }) {
  return (
    <PageHeader eyebrow="In progress" title={title} purpose="This screen is being built in Phase F and is not available yet." />
  )
}
