import type { GasMonthInput, SampleGasMonth } from '../types'
import { KWH_MAX, KWH_MIN, type MonthRow } from './consumption'
import { buildMonths } from './months'

/**
 * Gas rows reuse `MonthRow` (same Da/A period, paste, parsing and reanchoring helpers from consumption.ts):
 * the monthly volume in Smc is stored in `kwh` (unit-agnostic), f1..f3 stay null.
 */
export type GasMonthRow = MonthRow

/** Mirrors schemas.py Smc: 0 <= smc <= 100_000. */
export const SMC_MIN = KWH_MIN
export const SMC_MAX = KWH_MAX

export const gasEmptyRows = (start: string): GasMonthRow[] =>
  buildMonths(start).map((month) => ({ month, kwh: null, f1: null, f2: null, f3: null }))

export function gasRowsFromApi(months: SampleGasMonth[] | GasMonthInput[]): { start: string; rows: GasMonthRow[] } {
  const sorted = [...(months as GasMonthInput[])].sort((a, b) => a.month.localeCompare(b.month))
  const rows: GasMonthRow[] = sorted.map((m) => ({ month: m.month, kwh: m.smc, f1: null, f2: null, f3: null }))
  return { start: rows[0]?.month ?? '', rows }
}

export type GasRowIssue = { index: number; field: 'kwh'; message: string }

export function validateGasRows(rows: GasMonthRow[]): { ok: boolean; issues: GasRowIssue[]; totalSmc: number } {
  const issues: GasRowIssue[] = []
  let totalSmc = 0
  rows.forEach((r, index) => {
    if (r.kwh === null || Number.isNaN(r.kwh)) {
      issues.push({ index, field: 'kwh', message: 'Inserisci gli Smc del mese.' })
    } else if (r.kwh < SMC_MIN || r.kwh > SMC_MAX) {
      issues.push({ index, field: 'kwh', message: `Gli Smc devono essere tra 0 e ${SMC_MAX.toLocaleString('it-IT')}.` })
    } else {
      totalSmc += r.kwh
    }
  })
  return { ok: issues.length === 0, issues, totalSmc }
}

export const toGasRequestMonths = (rows: GasMonthRow[]): GasMonthInput[] =>
  rows.map((r) => ({ month: r.month, smc: r.kwh ?? 0 }))
