export type Snapshot = {
  kind: 'Notebook' | 'Study guide'
  title: string
  description: string
  sections: { heading: string; body: string }[]
}
export type Share = { token: string; title: string; created_at: number }
