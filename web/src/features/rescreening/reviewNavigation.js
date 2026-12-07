/** Locate the next row after a save refreshes a server-filtered page. */
export function nextReviewTarget(refs, previous) {
  if (previous.index < 0) return null
  const currentIndex = refs.items.findIndex((row) => row.id === previous.id)
  const nextIndex = currentIndex < 0 ? previous.index : currentIndex + 1
  const next = refs.items[nextIndex]
  if (next) return { id: next.id }
  if (refs.page < refs.pages) return { page: refs.page + 1 }
  return null
}
