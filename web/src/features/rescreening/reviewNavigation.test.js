import { describe, expect, it } from 'vitest'
import { nextReviewTarget } from './reviewNavigation'

describe('review continuation after a filtered save', () => {
  const previous = { id: 2, index: 1 }
  it('advances after the saved record when it remains in the list', () => {
    expect(
      nextReviewTarget(
        { items: [{ id: 1 }, { id: 2 }, { id: 3 }], page: 1, pages: 1 },
        previous,
      ),
    ).toEqual({ id: 3 })
  })
  it('does not skip the row pulled forward when the saved record leaves its filter', () => {
    expect(
      nextReviewTarget(
        { items: [{ id: 1 }, { id: 3 }, { id: 4 }], page: 1, pages: 2 },
        previous,
      ),
    ).toEqual({ id: 3 })
  })
  it('loads the following page when the saved record is at the page boundary', () => {
    expect(
      nextReviewTarget(
        { items: [{ id: 1 }, { id: 2 }], page: 1, pages: 2 },
        previous,
      ),
    ).toEqual({ page: 2 })
  })
  it('stops at the end of the filtered queue', () => {
    expect(
      nextReviewTarget({ items: [{ id: 1 }], page: 1, pages: 1 }, previous),
    ).toBeNull()
  })
  it('never advances from a detail outside the current filtered list', () => {
    expect(
      nextReviewTarget(
        { items: [{ id: 1 }], page: 1, pages: 1 },
        { id: 2, index: -1 },
      ),
    ).toBeNull()
  })
})
