import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
const api = vi.hoisted(() => ({ fetchChartInfo: vi.fn() }))
vi.mock('../api', () => api)
import { createChartCapability } from './chart'

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('sessionStorage', {
    getItem: vi.fn(() => JSON.stringify({ traffic_light_image: '/media/private.png' })),
    removeItem: vi.fn(),
  })
})
afterEach(() => vi.unstubAllGlobals())
describe('chart file link refresh', () => {
  it('always reauthorizes cached charts and replaces legacy links with server URLs', async () => {
    const chart = createChartCapability()
    chart.chartData.value = { quality_method: 'QUADAS2', traffic_light: [{ study: 'kept' }], traffic_light_image: '/media/old.png' }
    api.fetchChartInfo.mockResolvedValue({ data: { data: { quality_method: 'QUADAS2', traffic_light_image: '/api/files/3/preview/' } } })
    await chart.fetchChartInfo(1, 'QUADAS2')
    expect(api.fetchChartInfo).toHaveBeenCalledWith(1, 'QUADAS2')
    expect(sessionStorage.getItem).not.toHaveBeenCalled()
    expect(sessionStorage.removeItem).toHaveBeenCalledWith('qa_chart_1_QUADAS2')
    expect(chart.chartData.value.traffic_light_image).toBe('/api/files/3/preview/')
    expect(chart.chartData.value.traffic_light).toEqual([{ study: 'kept' }])
  })
  it('clears old chart state when server access is denied', async () => {
    const chart = createChartCapability()
    chart.chartData.value = { traffic_light_image: '/media/secret.png' }
    api.fetchChartInfo.mockRejectedValue(new Error('denied'))
    await expect(chart.fetchChartInfo(1)).rejects.toThrow('denied')
    expect(chart.chartData.value).toBeNull()
  })
})
