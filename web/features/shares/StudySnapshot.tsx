import type { Snapshot } from './types'

export function StudySnapshot({ snapshot }: { snapshot: Snapshot }) {
  return (
    <article className="min-w-0 break-words">
      <header className="border-b border-border pb-5">
        <p className="mb-2 text-sm text-muted-foreground">{snapshot.kind}</p>
        <h1 className="text-3xl font-semibold">{snapshot.title}</h1>
        {snapshot.description && <p className="mt-3 whitespace-pre-wrap">{snapshot.description}</p>}
      </header>
      {snapshot.sections.map((section, i) => (
        <section key={i} className="mt-6">
          <h2 className="whitespace-pre-wrap text-xl font-medium">{section.heading}</h2>
          <p className="mt-2 whitespace-pre-wrap">{section.body}</p>
        </section>
      ))}
    </article>
  )
}
