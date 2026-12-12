/**
 * Luce e gas hanno la stessa struttura di risultato ma unità e parole diverse.
 * Qui si decide, in un solo posto, come leggere un'offerta (kWh o Smc) così i componenti restano uguali.
 */
import {
  ALL_IN_HINT,
  GAS_ALL_IN_HINT,
  GAS_REGULATED_LABEL,
  energyPriceView,
  formatEurPerKwh,
  formatEurPerSmc,
  gasPriceView,
} from '../lib/format'
import type { EnergyPriceView } from '../lib/format'
import type { Assumptions, CompareResponse, GasAssumptions, GasCompareResponse, GasResultItem, ResultItem } from '../types'

export type ResultLike = ResultItem | GasResultItem
export type AnyAssumptions = Assumptions | GasAssumptions
export type AnyResponse = CompareResponse | GasCompareResponse

/** Il gas ha `eur_per_smc_effective`, la luce no (la risposta della luce non è cambiata). */
export const isGasItem = (item: ResultLike): item is GasResultItem => 'eur_per_smc_effective' in item
export const isGasAssumptions = (a: AnyAssumptions): a is GasAssumptions => 'index_months_used' in a

export interface ItemView {
  gas: boolean
  /** "kWh" | "Smc" */
  unit: string
  /** "Prezzo energia" | "Prezzo gas" */
  priceLabel: string
  price: EnergyPriceView
  /** "0,2345 €/kWh" / "0,5384 €/Smc" */
  effective: string
  allInHint: string
  /** "PUN" | "PSV" | "Psbil" */
  index: string
}

export function itemView(item: ResultLike): ItemView {
  if (isGasItem(item)) {
    return {
      gas: true,
      unit: 'Smc',
      priceLabel: 'Prezzo gas',
      price: gasPriceView(item),
      effective: formatEurPerSmc(item.eur_per_smc_effective),
      allInHint: GAS_ALL_IN_HINT,
      index: item.index === 'psbil' ? 'Psbil' : 'PSV',
    }
  }
  return {
    gas: false,
    unit: 'kWh',
    priceLabel: 'Prezzo energia',
    price: energyPriceView(item),
    effective: formatEurPerKwh(item.eur_per_kwh_effective),
    allInHint: ALL_IN_HINT,
    index: 'PUN',
  }
}

/** Etichette delle voci di costo, per luce e per gas. */
export function breakdownLabels(gas: boolean) {
  return gas
    ? {
        energy: 'Gas',
        per_kwh_extras: 'Altri costi per Smc',
        dispatching: GAS_REGULATED_LABEL,
      }
    : {
        energy: 'Energia',
        per_kwh_extras: 'Altri costi al kWh',
        dispatching: 'Dispacciamento',
      }
}

/** Unità di uno sconto, in parole leggibili. */
export const DISCOUNT_UNIT: Record<string, string> = {
  eur_year: '€/anno',
  eur_kw_year: '€/kW all\'anno',
  eur_kwh: '€/kWh',
  eur_smc: '€/Smc',
  eur_one_off: '€ una tantum',
  percent: '%',
}
