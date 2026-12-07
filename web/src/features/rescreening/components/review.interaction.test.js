import { describe, expect, it, vi } from 'vitest'
import { createRenderer, nextTick, reactive, ssrContextKey } from 'vue'
import RescreenReview from './RescreenReview.vue'
import { emptyPage } from '../state'

// Exercise the real component setup against the project's SSR-compiled SFC.
// Rendering is checked separately in render.test.js.
function mountReview() {
  const renderer = createRenderer({
    createComment: () => ({}),
    insert: () => {},
    remove: () => {},
    parentNode: () => null,
    nextSibling: () => null,
  })
  const detail = {
    id: 1,
    title: '文献一',
    bibliography: {},
    fulltext_status: 'missing',
    review_version: 0,
    input_version: 1,
  }
  const ws = {
    state: reactive({
      projectId: 9,
      step: 5,
      working: false,
      filters: { q: '', status: '' },
      detail,
      aiDetail: null,
      models: [],
      refs: { ...emptyPage(), items: [{ id: 1 }, { id: 2 }], total: 2 },
      history: emptyPage(),
      info: {
        busy: false,
        counts: { total: 2, finalized: 0 },
        configuration: { criteria: [{ id: 'C1', text: '研究设计不符' }] },
      },
    }),
    api: {
      saveReview: vi.fn(async (_id, payload) => ({
        ...detail,
        review: payload,
      })),
    },
    action: vi.fn(async (callback) => callback()),
    read: vi.fn(async (callback) => callback()),
    selectReference: vi.fn(async () => {}),
    clearReference: vi.fn(),
  }
  const app = renderer.createApp({
    setup: RescreenReview.setup,
    render: () => null,
  })
  app.provide(ssrContextKey, {})
  app.provide('rescreen', ws)
  app.mount({})
  return { ws, vm: app._instance.setupState, unmount: () => app.unmount() }
}

describe('explicit human review save', () => {
  it('choosing a decision never writes until the user saves', async () => {
    const view = mountReview()
    view.vm.chooseDecision('included')
    await nextTick()
    expect(view.ws.api.saveReview).not.toHaveBeenCalled()
    expect(view.vm.decision).toBe('included')
    await view.vm.save()
    expect(view.ws.api.saveReview).toHaveBeenCalledWith(
      1,
      expect.objectContaining({ decision: 'included', note: '' }),
    )
    view.unmount()
  })
  it('requires a nonempty exclusion reason and sends the chosen reason', async () => {
    const view = mountReview()
    view.vm.chooseDecision('excluded')
    await nextTick()
    await view.vm.save()
    expect(view.ws.api.saveReview).not.toHaveBeenCalled()
    view.vm.reason = '研究设计不符'
    await nextTick()
    await view.vm.save()
    expect(view.ws.api.saveReview).toHaveBeenCalledWith(
      1,
      expect.objectContaining({
        decision: 'excluded',
        exclusion_reason: '研究设计不符',
      }),
    )
    view.unmount()
  })
  it('does not advance or discard the local decision when saving fails', async () => {
    const view = mountReview()
    view.ws.action.mockResolvedValue(null)
    view.vm.chooseDecision('pending')
    await nextTick()
    await view.vm.saveAndNext()
    expect(view.ws.selectReference).not.toHaveBeenCalled()
    expect(view.ws.state.detail.id).toBe(1)
    expect(view.ws.state.reviewDirty).toBe(true)
    view.unmount()
  })
  it('advances only after a successful save', async () => {
    const view = mountReview()
    view.vm.chooseDecision('pending')
    await nextTick()
    await view.vm.saveAndNext()
    expect(view.ws.api.saveReview).toHaveBeenCalledOnce()
    expect(view.ws.selectReference).toHaveBeenCalledWith(2)
    view.unmount()
  })
})
