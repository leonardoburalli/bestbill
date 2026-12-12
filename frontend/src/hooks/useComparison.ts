import { api } from '../api'
import type {
  CompareRequest,
  CompareResponse,
  DualCompareRequest,
  DualCompareResponse,
  GasCompareRequest,
  GasCompareResponse,
} from '../types'
import { usePagedComparison, type PagedConfig } from './usePagedComparison'

export { SLOW_AFTER_MS, type ComparisonStatus } from './usePagedComparison'

const electricity: PagedConfig<CompareRequest, CompareResponse> = {
  fetchPage: (req, signal) => api.compare(req, signal),
  count: (d) => d.results.length,
  withOffset: (req, offset) => ({ ...req, offset }),
  merge: (base, next) => {
    const seen = new Set(base.results.map((r) => r.offer_id))
    return { ...next, results: [...base.results, ...next.results.filter((r) => !seen.has(r.offer_id))] }
  },
}

const gas: PagedConfig<GasCompareRequest, GasCompareResponse> = {
  fetchPage: (req, signal) => api.compareGas(req, signal),
  count: (d) => d.results.length,
  withOffset: (req, offset) => ({ ...req, offset }),
  merge: (base, next) => {
    const seen = new Set(base.results.map((r) => r.offer_id))
    return { ...next, results: [...base.results, ...next.results.filter((r) => !seen.has(r.offer_id))] }
  },
}

/** Pagination applies to `single_supplier`; best combination and linked offers come from the first page. */
const dual: PagedConfig<DualCompareRequest, DualCompareResponse> = {
  fetchPage: (req, signal) => api.compareDual(req, signal),
  count: (d) => d.single_supplier.results.length,
  withOffset: (req, offset) => ({ ...req, offset }),
  merge: (base, next) => {
    const seen = new Set(base.single_supplier.results.map((r) => r.supplier))
    return {
      ...base,
      single_supplier: {
        ...next.single_supplier,
        results: [
          ...base.single_supplier.results,
          ...next.single_supplier.results.filter((r) => !seen.has(r.supplier)),
        ],
      },
    }
  },
}

/** Electricity comparison (unchanged behaviour). */
export const useComparison = () => usePagedComparison(electricity)
/** Gas comparison: same abort/stale/paging semantics. */
export const useGasComparison = () => usePagedComparison(gas)
/** Dual comparison: `loadMore` pages `single_supplier`. */
export const useDualComparison = () => usePagedComparison(dual)
