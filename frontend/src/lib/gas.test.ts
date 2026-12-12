import type { Assumptions, GasAssumptions, GasResultItem, ResultItem, SingleSupplierItem } from '../types'
import { buildDualSingleSupplierCsv, buildGasResultsCsv } from './csv'
import { describeBreakEven } from './breakEven'
import { CCR_ESTIMATE_NOTE, formatEurPerSmc, formatGasPrice, gasPriceView, hasCcrEstimate, indexLabel } from './format'
import { gasEmptyRows, gasRowsFromApi, toGasRequestMonths, validateGasRows } from './gas'
import { buildDualRequest, buildGasRequest } from './requests'
import { describeScenario } from './scenario'
import { reanchorRows } from './consumption'

describe('gas rows', () => {
  it('empty rows are 12 consecutive months with no values', () => {
    const rows = gasEmptyRows('2025-11')
    expect(rows).toHaveLength(12)
    expect(rows[0].month).toBe('2025-11')
    expect(rows[2].month).toBe('2026-01')
    expect(rows.every((r) => r.kwh === null)).toBe(true)
  })
  it('rowsFromApi sorts and maps smc', () => {
    const { start, rows } = gasRowsFromApi([
      { month: '2025-02', smc: 20 },
      { month: '2025-01', smc: 10 },
    ])
    expect(start).toBe('2025-01')
    expect(rows.map((r) => r.kwh)).toEqual([10, 20])
  })
  it('validates required, range, allows 0', () => {
    const rows = gasEmptyRows('2025-01').map((r) => ({ ...r, kwh: 0 as number | null }))
    expect(validateGasRows(rows).ok).toBe(true)
    rows[1].kwh = null
    rows[2].kwh = 100_001
    const v = validateGasRows(rows)
    expect(v.ok).toBe(false)
    expect(v.issues.map((i) => i.index)).toEqual([1, 2])
    expect(v.issues[0].message).toBe('Inserisci gli Smc del mese.')
  })
  it('totals and request months', () => {
    const rows = gasEmptyRows('2025-01').map((r, i) => ({ ...r, kwh: i }))
    expect(validateGasRows(rows).totalSmc).toBe(66)
    expect(toGasRequestMonths(rows)[3]).toEqual({ month: '2025-04', smc: 3 })
  })
  it('reanchors with the generic helper', () => {
    const rows = reanchorRows(gasEmptyRows('2025-01').map((r) => ({ ...r, kwh: 5 })), '2025-06')
    expect(rows[0].month).toBe('2025-06')
    expect(rows[0].kwh).toBe(5)
  })
})

describe('requests', () => {
  const rows = gasEmptyRows('2025-01').map((r) => ({ ...r, kwh: 10 }))
  it('gas request: cleans filters and search', () => {
    const req = buildGasRequest({
      rows, residency: 'resident', istatComune: '015146', scenario: { kind: 'historical' },
      filters: { price_type: 'fixed', source: null, min_duration_months: 0, max_duration_months: 24 },
      search: '  eni  ',
    })
    expect(req.consumption).toHaveLength(12)
    expect(req.consumption[0]).toEqual({ month: '2025-01', smc: 10 })
    expect(req.filters).toEqual({ price_type: 'fixed', max_duration_months: 24 })
    expect(req.search).toBe('eni')
    expect(req.top_n).toBe(50)
    expect(req.istat_comune).toBe('015146')
  })
  it('gas request: no search key when blank', () => {
    const req = buildGasRequest({ rows, residency: 'non_resident', istatComune: null, scenario: { kind: 'historical' }, filters: {}, search: ' ' })
    expect('search' in req).toBe(false)
  })
  it('dual request shares residency/comune and defaults scenarios', () => {
    const req = buildDualRequest({
      electricityMonths: [{ month: '2025-01', kwh: 1 }], committedPowerKw: 4.5, gasRows: rows,
      residency: 'resident', istatComune: null,
    })
    expect(req.electricity.committed_power_kw).toBe(4.5)
    expect(req.gas.consumption).toHaveLength(12)
    expect(req.scenario_gas).toEqual({ kind: 'historical' })
    expect(req.scenario_electricity).toEqual({ kind: 'historical' })
    expect('search' in req).toBe(false)
  })
})

describe('gas formatters', () => {
  it('formatEurPerSmc', () => expect(formatEurPerSmc(0.45)).toBe('0,4500 €/Smc'))
  it('indexLabel', () => {
    expect(indexLabel('psv')).toBe('PSV')
    expect(indexLabel('psbil')).toBe('Psbil')
    expect(indexLabel(null)).toBe('PSV')
    expect(indexLabel('pun')).toBe('PUN')
  })
  it('formatGasPrice', () => {
    expect(formatGasPrice({ energy_price_eur_smc: 0.45, energy_price_kind: 'fixed', index: null })).toBe('0,4500 €/Smc')
    expect(formatGasPrice({ energy_price_eur_smc: 0.05, energy_price_kind: 'index_spread', index: 'psv' })).toBe('PSV + 0,0500 €/Smc')
    expect(formatGasPrice({ energy_price_eur_smc: 0.05, energy_price_kind: 'index_spread', index: 'psbil' })).toBe('Psbil + 0,0500 €/Smc')
    expect(formatGasPrice({ energy_price_eur_smc: -0.01, energy_price_kind: 'index_spread', index: 'psv' })).toBe('PSV − 0,0100 €/Smc')
    expect(formatGasPrice({})).toBe('—')
  })
  it('gasPriceView uses after-discount price with a note', () => {
    const v = gasPriceView({
      energy_price_eur_smc: 0.5, energy_price_after_discounts_eur_smc: 0.4, energy_price_kind: 'fixed', index: null,
    })
    expect(v.main).toBe('0,4000 €/Smc')
    expect(v.note).toBe('listino 0,5000 · sconto 20% incluso')
    expect(gasPriceView({ energy_price_eur_smc: 0.5, energy_price_after_discounts_eur_smc: 0.5, energy_price_kind: 'fixed' }).note).toBeNull()
  })
  it('hasCcrEstimate', () => {
    expect(hasCcrEstimate({ estimated_components: ['ccr'] })).toBe(true)
    expect(hasCcrEstimate({})).toBe(false)
    expect(CCR_ESTIMATE_NOTE).toContain('CCR')
  })
})

describe('describeBreakEven for gas', () => {
  const g = (p: Partial<GasResultItem>) => ({ eur_per_smc_effective: 1, ...p }) as GasResultItem
  it('uses the index and €/Smc', () => {
    expect(describeBreakEven(g({ index: 'psv', break_even_status: 'cheaper_below', break_even_index_eur_smc: 0.4321 }))).toBe(
      'Conviene rispetto alla migliore fissa se il PSV medio resta sotto 0,4321 €/Smc')
    expect(describeBreakEven(g({ index: 'psbil', break_even_status: 'never_cheaper' }))).toBe(
      'Non conviene rispetto alla migliore fissa a nessun livello di Psbil')
    expect(describeBreakEven(g({ index: 'psv', break_even_status: 'always_cheaper' }))).toBe(
      'Conviene rispetto alla migliore fissa a qualsiasi livello di PSV')
    expect(describeBreakEven(g({ break_even_status: null }))).toBeNull()
  })
  it('electricity stays PUN', () =>
    expect(describeBreakEven({ break_even_status: 'always_cheaper' } as ResultItem)).toBe(
      'Conviene rispetto alla migliore fissa a qualsiasi livello di PUN'))
})

describe('describeScenario with index', () => {
  it('gas wording', () => {
    expect(describeScenario({ kind: 'historical' }, 'psv')).toBe('PSV uguale a quello del periodo, mese per mese')
    expect(describeScenario({ kind: 'flat', value: 0.4 }, 'psbil')).toBe('Psbil costante a 0,4000 €/Smc')
    expect(describeScenario({ kind: 'scaled', factor: 1.2 }, 'psv')).toBe('PSV del periodo +20% (×1,2)')
  })
  it('electricity default unchanged', () =>
    expect(describeScenario({ kind: 'flat', value: 0.12 })).toBe('PUN costante a 0,1200 €/kWh'))
})

const gasItem = (p: Partial<GasResultItem> = {}): GasResultItem => ({
  commodity: 'gas', offer_id: 'g1', rank: 1, supplier: 'Gas; Co', name: 'Gas uno', price_type: 'variable', source: 'placet',
  cost_eur: 800.5, delta_vs_best_eur: 0, eur_per_smc_effective: 0.9, energy_price_eur_smc: 0.05,
  energy_price_after_discounts_eur_smc: 0.04, energy_price_kind: 'index_spread', index: 'psv',
  breakdown: { fixed_fees: 90 } as GasResultItem['breakdown'], valid_to: '2026-12-31', url: 'https://g.it',
  break_even_index_eur_smc: 0.3, ...p,
}) as GasResultItem

describe('gas CSV', () => {
  const ga = { cost_label: 'costo gas (IVA esclusa)', period_start: '2025-01-01', period_end: '2025-12-01', statement: 'Gas ipotesi.' } as GasAssumptions
  const csv = buildGasResultsCsv([gasItem(), gasItem({ rank: 2, energy_price_kind: 'fixed', index: null, energy_price_eur_smc: 0.45, energy_price_after_discounts_eur_smc: 0.45 })], ga)
  const lines = csv.split('\r\n')
  it('header and BOM', () => {
    expect(csv.charCodeAt(0)).toBe(0xfeff)
    expect(lines[0]).toContain('Prezzo gas (€/Smc)')
    expect(lines[0]).toContain('Costo medio tutto incluso (€/Smc)')
  })
  it('index spread as text, fixed as number', () => {
    expect(lines[1]).toContain('"Gas; Co"')
    expect(lines[1]).toContain(';PSV + 0,0500;PSV + 0,0400;0,9000;0,3000;')
    expect(lines[2]).toContain(';0,4500;0,4500;')
    expect(lines[1]).toContain(';800,50;')
  })
  it('footer', () => {
    expect(csv).toContain('Nota;Importi: costo gas (IVA esclusa)')
    expect(csv).toContain('Ipotesi;Gas ipotesi.')
  })
})

describe('dual CSV', () => {
  const ea = { cost_label: 'luce lbl', period_start: '2025-01-01', period_end: '2025-12-01', statement: 'Luce ipotesi.' } as Assumptions
  const ga = { cost_label: 'gas lbl', period_start: '2025-01-01', period_end: '2025-12-01', statement: 'Gas ipotesi.' } as GasAssumptions
  const item: SingleSupplierItem = {
    rank: 1, supplier: 'Acme', supplier_vat: null,
    electricity: { name: 'Luce 1', cost_eur: 600, url: 'https://e.it' } as ResultItem,
    gas: gasItem({ name: 'Gas 1', cost_eur: 700 }),
    total_eur: 1300, delta_vs_best_combination_eur: 25.5,
  }
  const csv = buildDualSingleSupplierCsv([item], ea, ga)
  const lines = csv.split('\r\n')
  it('rows', () => {
    expect(lines[0].slice(1)).toContain('Totale 12 mesi (EUR)')
    expect(lines[1]).toBe('1;Acme;Luce 1;600,00;https://e.it;Gas 1;700,00;https://g.it;1300,00;25,50')
  })
  it('both assumptions', () => {
    expect(csv).toContain('Ipotesi luce;Luce ipotesi.')
    expect(csv).toContain('Ipotesi gas;Gas ipotesi.')
  })
})
