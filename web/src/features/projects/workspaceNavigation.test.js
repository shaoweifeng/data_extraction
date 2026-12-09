import { describe, expect, it } from 'vitest'
import { inferQualityMaxStep, isQualityNextDisabled, qualityFooterTip, canVisitWorkflowStep, STEP_NAVIGATION_RESTRICTIONS } from './workspaceNavigation'

describe('workspace navigation', () => {
  it('allows preview navigation and can restore each workflow restriction independently', () => {
    for (const stage of ['SCREEN_2', 'QUALITY']) {
      expect(canVisitWorkflowStep(stage, 6, 6, false)).toBe(true)
      expect(canVisitWorkflowStep(stage, 7, 6, true)).toBe(false)
      expect(canVisitWorkflowStep(stage, 1.5, 6, true)).toBe(false)
      STEP_NAVIGATION_RESTRICTIONS[stage] = true
      try {
        expect(canVisitWorkflowStep(stage, 6, 6, false)).toBe(false)
        expect(canVisitWorkflowStep(stage, 2, 6, true)).toBe(true)
        const other = stage === 'QUALITY' ? 'SCREEN_2' : 'QUALITY'
        expect(canVisitWorkflowStep(other, 6, 6, false)).toBe(true)
      } finally {
        STEP_NAVIGATION_RESTRICTIONS[stage] = false
      }
    }
  })

  it('infers the unlocked quality step from project-scoped references', () => {
    expect(inferQualityMaxStep([])).toBe(1)
    expect(inferQualityMaxStep([{ quality_method: 'ROB2' }])).toBe(3)
    expect(inferQualityMaxStep([{ quality_method: 'ROB2', ai_eval_status: 'completed', review_status: 'partial' }])).toBe(5)
    expect(inferQualityMaxStep([], [{ step_key: 'qa_export', status: 'completed' }])).toBe(6)
    expect(inferQualityMaxStep([], [{ step_key: 'qa_export', status: 'pending' }])).toBe(1)
  })

  it('keeps navigation guards and footer summaries deterministic', () => {
    const refs = [{ quality_method: 'ROB2', review_status: 'confirmed' }, { quality_method: null }]
    expect(isQualityNextDisabled(2, refs)).toBe(false)
    expect(isQualityNextDisabled(3, refs, false)).toBe(true)
    expect(isQualityNextDisabled(4, refs)).toBe(false)
    expect(qualityFooterTip(4, refs)).toBe('1 / 2 篇已确认')
  })
})
