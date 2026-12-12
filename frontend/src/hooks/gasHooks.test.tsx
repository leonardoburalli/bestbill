import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import { ApiError } from '../api'
import type { DualCompareResponse, GasCompareResponse, Health } from '../types'
import { useApiStatus } from './useApiStatus'
import { useDualComparison, useGasComparison } from './useComparison'

const mocked = vi.hoisted(() => ({
  health: vi.fn(),
  catalogMeta: vi.fn(),
  compareGas: vi.fn(),
  compareDual: vi.fn(),
}))
vi.mock('/src/api.ts', async (orig) => ({
  ...(await orig<typeof import('../api')>()),
  api: mocked,
}))

beforeEach(() => {
  vi.useFakeTimers()
  vi.resetAllMocks()
})
afterEach(() => vi.useRealTimers())

const gasPage = (ids: string[]) =>
  ({ results: ids.map((id) => ({ offer_id: id })), total_matching: 10 }) as unknown as GasCompareResponse
const dualPage = (suppliers: string[]) =>
  ({
    best_combination: { total_eur: 1 },
    linked_dual: [],
    single_supplier: { total: 9, results: suppliers.map((supplier) => ({ supplier })) },
  }) as unknown as DualCompareResponse

describe('useGasComparison', () => {
  it('run then loadMore appends with offset and dedupes', async () => {
    mocked.compareGas.mockResolvedValueOnce(gasPage(['a', 'b']))
    const { result } = renderHook(() => useGasComparison())
    await act(async () => result.current.run({ consumption: [], residency: 'resident' }))
    expect(result.current.status).toBe('success')
    mocked.compareGas.mockResolvedValueOnce(gasPage(['b', 'c']))
    await act(async () => result.current.loadMore({ consumption: [], residency: 'resident' }))
    expect(mocked.compareGas.mock.calls[1][0].offset).toBe(2)
    expect(result.current.data?.results.map((r) => r.offer_id)).toEqual(['a', 'b', 'c'])
  })
  it('drops a stale page after a newer run, reports error', async () => {
    mocked.compareGas.mockResolvedValueOnce(gasPage(['a']))
    const { result } = renderHook(() => useGasComparison())
    await act(async () => result.current.run({} as never))
    let resolveMore!: (r: GasCompareResponse) => void
    mocked.compareGas.mockImplementationOnce(() => new Promise<GasCompareResponse>((r) => (resolveMore = r)))
    act(() => result.current.loadMore({} as never))
    mocked.compareGas.mockResolvedValueOnce(gasPage(['x']))
    await act(async () => result.current.run({} as never))
    await act(async () => resolveMore(gasPage(['late'])))
    expect(result.current.data?.results.map((r) => r.offer_id)).toEqual(['x'])

    mocked.compareGas.mockRejectedValueOnce(new ApiError('boom', 500))
    await act(async () => result.current.run({} as never))
    expect(result.current.status).toBe('error')
    expect(result.current.error?.status).toBe(500)
  })
})

describe('useDualComparison', () => {
  it('pages single_supplier and keeps best combination', async () => {
    mocked.compareDual.mockResolvedValueOnce(dualPage(['A', 'B']))
    const { result } = renderHook(() => useDualComparison())
    await act(async () => result.current.run({} as never))
    mocked.compareDual.mockResolvedValueOnce(dualPage(['B', 'C']))
    await act(async () => result.current.loadMore({} as never))
    expect(mocked.compareDual.mock.calls[1][0].offset).toBe(2)
    expect(result.current.data?.single_supplier.results.map((r) => r.supplier)).toEqual(['A', 'B', 'C'])
    expect(result.current.data?.best_combination?.total_eur).toBe(1)
  })
  it('failed page keeps rows and sets moreError', async () => {
    mocked.compareDual.mockResolvedValueOnce(dualPage(['A']))
    const { result } = renderHook(() => useDualComparison())
    await act(async () => result.current.run({} as never))
    mocked.compareDual.mockRejectedValueOnce(new ApiError('down', 0))
    await act(async () => result.current.loadMore({} as never))
    expect(result.current.status).toBe('success')
    expect(result.current.moreError?.status).toBe(0)
    expect(result.current.data?.single_supplier.results).toHaveLength(1)
  })
})

describe('useApiStatus gasAvailable', () => {
  const ok: Health = { status: 'ok', catalog_loaded: true, snapshot_date: null, catalog_age_days: null }
  it.each([[true, true], [false, false], [undefined, false], [null, false]])('gas_loaded %s → %s', async (loaded, expected) => {
    mocked.health.mockResolvedValue({ ...ok, gas_loaded: loaded })
    mocked.catalogMeta.mockResolvedValue({ attribution: 'x' })
    const { result } = renderHook(() => useApiStatus())
    await act(() => vi.advanceTimersByTimeAsync(0))
    expect(result.current.gasAvailable).toBe(expected)
  })
})
