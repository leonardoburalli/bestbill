import type { GasResultItem, ResultItem } from '../types'
import { indexLabel } from './format'

const num4 = (n: number) =>
  n.toLocaleString('it-IT', { minimumFractionDigits: 4, maximumFractionDigits: 4 })

/**
 * Break-even is against the cheapest eligible FIXED offer (core/models.py
 * BreakEvenStatus). Only variable offers have it. Gas items use their own index
 * (PSV / Psbil) and €/Smc; electricity strings are unchanged (PUN, €/kWh).
 */
export function describeBreakEven(item: ResultItem | GasResultItem): string | null {
  const gas = 'eur_per_smc_effective' in item || 'break_even_index_eur_smc' in item
  const label = gas ? indexLabel((item as GasResultItem).index) : 'PUN'
  const unit = gas ? '€/Smc' : '€/kWh'
  const value = gas
    ? ((item as GasResultItem).break_even_index_eur_smc ?? null)
    : (item as ResultItem).break_even_pun_eur_kwh
  switch (item.break_even_status) {
    case 'cheaper_below':
      if (value === null || value === undefined) return null
      return `Conviene rispetto alla migliore fissa se il ${label} medio resta sotto ${num4(value)} ${unit}`
    case 'never_cheaper':
      return `Non conviene rispetto alla migliore fissa a nessun livello di ${label}`
    case 'always_cheaper':
      return `Conviene rispetto alla migliore fissa a qualsiasi livello di ${label}`
    default:
      return null
  }
}
