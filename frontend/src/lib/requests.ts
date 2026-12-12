import type {
  CompareFilters,
  DualCompareRequest,
  GasCompareRequest,
  MonthInput,
  Residency,
  Scenario,
} from '../types'
import type { GasMonthRow } from './gas'
import { toGasRequestMonths } from './gas'

export const GAS_PAGE_SIZE = 50

/** Keeps only meaningful filters (same rules as the electricity request). */
export function cleanFilters(filters: CompareFilters): CompareFilters {
  const f: CompareFilters = {}
  if (filters.price_type) f.price_type = filters.price_type
  if (filters.source) f.source = filters.source
  if (typeof filters.min_duration_months === 'number' && filters.min_duration_months > 0)
    f.min_duration_months = filters.min_duration_months
  if (typeof filters.max_duration_months === 'number' && filters.max_duration_months > 0)
    f.max_duration_months = filters.max_duration_months
  return f
}

const cleanSearch = (search?: string) => (search?.trim() ? { search: search.trim().slice(0, 100) } : {})

export interface GasRequestInput {
  rows: GasMonthRow[]
  residency: Residency
  /** ISTAT code or null. */
  istatComune: string | null
  scenario: Scenario
  filters: CompareFilters
  search?: string
  topN?: number
}

export function buildGasRequest(i: GasRequestInput): GasCompareRequest {
  return {
    consumption: toGasRequestMonths(i.rows),
    residency: i.residency,
    istat_comune: i.istatComune,
    scenario: i.scenario,
    filters: cleanFilters(i.filters),
    top_n: i.topN ?? GAS_PAGE_SIZE,
    ...cleanSearch(i.search),
  }
}

export interface DualRequestInput {
  /** Already converted with toRequestMonths(rows, useBands). */
  electricityMonths: MonthInput[]
  committedPowerKw: number
  gasRows: GasMonthRow[]
  residency: Residency
  istatComune: string | null
  scenarioElectricity?: Scenario
  scenarioGas?: Scenario
  search?: string
  topN?: number
}

export function buildDualRequest(i: DualRequestInput): DualCompareRequest {
  return {
    electricity: { consumption: i.electricityMonths, committed_power_kw: i.committedPowerKw },
    gas: { consumption: toGasRequestMonths(i.gasRows) },
    residency: i.residency,
    istat_comune: i.istatComune,
    scenario_electricity: i.scenarioElectricity ?? { kind: 'historical' },
    scenario_gas: i.scenarioGas ?? { kind: 'historical' },
    top_n: i.topN ?? GAS_PAGE_SIZE,
    ...cleanSearch(i.search),
  }
}
