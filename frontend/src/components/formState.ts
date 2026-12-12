/**
 * Stato del modulo "consumi" e regole di controllo lato browser.
 * I numeri restano testo finché non vengono inviati: così si può scrivere "1.234,5"
 * senza che il campo si "corregga" da solo mentre si digita.
 */
import { useCallback, useMemo, useRef, useState } from 'react'
import type { FieldError } from '../api'
import { POWER_MAX, parseItalianNumber, toRequestMonths, validateRows } from '../lib/consumption'
import type { MonthRow } from '../lib/consumption'
import { buildMonths, endFromStart, formatMonthLong, lastCompleteMonth, startFromEnd } from '../lib/months'
import {
  PortaleConsumiError,
  applyImport,
  mergePortaleFiles,
  readPortaleFile,
  suggestEndMonth,
} from '../lib/portaleConsumi'
import type { ImportedMonth, MergedImport, PortaleFile } from '../lib/portaleConsumi'
import { validateGasRows } from '../lib/gas'
import type { GasMonthRow } from '../lib/gas'
import { buildDualRequest, buildGasRequest } from '../lib/requests'
import type {
  CompareFilters,
  CompareRequest,
  Comune,
  DualCompareRequest,
  GasCompareRequest,
  Residency,
  Scenario,
} from '../types'

/** Cosa si sta confrontando. Tutti e tre i moduli restano nello stato: cambiare scelta non cancella nulla. */
export type Mode = 'electricity' | 'gas' | 'dual'

export type Cell = { kwh: string; f1: string; f2: string; f3: string }
export type CellField = keyof Cell

export interface FormState {
  mode: Mode
  /** Primo mese (YYYY-MM) dei 12 mesi di riferimento. L'ultimo è sempre start + 11. */
  start: string
  cells: Cell[]
  /** Valori dei mesi usciti dal periodo: tornano se si riporta il periodo indietro. */
  stash: Record<string, Cell>
  /** Mesi letti da Portale Consumi (tutti, anche fuori dai 12 mostrati). */
  imported: ImportedMonth[] | null
  useBands: boolean
  residency: Residency
  power: string
  /** Smc dei 12 mesi (testo, come per la luce). Stesso periodo `start`. */
  gas: string[]
  /** Smc dei mesi usciti dal periodo. */
  gasStash: Record<string, string>
}

const emptyCell = (): Cell => ({ kwh: '', f1: '', f2: '', f3: '' })
const isEmptyCell = (c: Cell) => !c.kwh.trim() && !c.f1.trim() && !c.f2.trim() && !c.f3.trim()
const cellFromRow = (r: MonthRow): Cell => ({
  kwh: numToText(r.kwh),
  f1: numToText(r.f1),
  f2: numToText(r.f2),
  f3: numToText(r.f3),
})

/** Un file scelto dall'utente: letto bene (`parsed`) oppure con il motivo per cui non si può usare (`error`). */
export interface LoadedFile {
  id: string
  name: string
  parsed: PortaleFile | null
  error: string | null
}

/** Riepilogo dell'importazione da Portale Consumi (tutti i file insieme), mostrato sopra la tabella. */
export interface ImportReport {
  files: MergedImport['files']
  /** Mesi distinti presenti nei file, uniti. */
  totalMonths: number
  filled: number
  /** Mesi (YYYY-MM) dei 12 scelti che non sono nei file. */
  missing: string[]
  warnings: string[]
  first: string
  last: string
  /** Anni di calendario per cui almeno un file ha dei mesi. */
  years: number[]
}

export function initialForm(): FormState {
  return {
    mode: 'electricity',
    gas: Array.from({ length: 12 }, () => ''),
    gasStash: {},
    start: startFromEnd(lastCompleteMonth()),
    cells: Array.from({ length: 12 }, emptyCell),
    stash: {},
    imported: null,
    useBands: false,
    residency: 'resident',
    power: '3',
  }
}

/** "2025-09" → "set 2025" */
export const monthAbbrYear = (ym: string) => `${formatMonthLong(ym).slice(0, 3)} ${ym.slice(0, 4)}`

/** Numero → testo con virgola decimale, senza separatore delle migliaia. */
export function numToText(n: number | null): string {
  if (n === null || Number.isNaN(n)) return ''
  return String(Math.round(n * 100) / 100).replace('.', ',')
}

export function rowsOf(form: FormState): MonthRow[] {
  const months = buildMonths(form.start)
  return form.cells.map((c, i) => ({
    month: months[i],
    kwh: parseItalianNumber(c.kwh),
    f1: parseItalianNumber(c.f1),
    f2: parseItalianNumber(c.f2),
    f3: parseItalianNumber(c.f3),
  }))
}

export function gasRowsOf(form: FormState): GasMonthRow[] {
  const months = buildMonths(form.start)
  return form.gas.map((g, i) => ({ month: months[i], kwh: parseItalianNumber(g), f1: null, f2: null, f3: null }))
}

/** Sposta i valori del gas sul nuovo periodo, per mese di calendario (come per la luce). */
function shiftGas(f: FormState, start: string): Pick<FormState, 'gas' | 'gasStash'> {
  if (start === f.start) return { gas: f.gas, gasStash: f.gasStash }
  const kept: Record<string, string> = { ...f.gasStash }
  buildMonths(f.start).forEach((m, i) => {
    if (f.gas[i].trim()) kept[m] = f.gas[i]
    else delete kept[m]
  })
  const months = buildMonths(start)
  const gas = months.map((m) => kept[m] ?? '')
  const gasStash = { ...kept }
  months.forEach((m) => delete gasStash[m])
  return { gas, gasStash }
}

/** Sposta i valori della luce sul nuovo periodo. I mesi che restano conservano ciò che c'è scritto, quelli nuovi si
 *  riempiono dal file importato (se c'è) oppure restano vuoti. I mesi che escono vengono messi da parte. */
function shiftElectricity(f: FormState, start: string): Pick<FormState, 'cells' | 'stash'> {
  if (start === f.start) return { cells: f.cells, stash: f.stash }
  const kept: Record<string, Cell> = { ...f.stash }
  buildMonths(f.start).forEach((m, i) => {
    if (!isEmptyCell(f.cells[i])) kept[m] = f.cells[i]
    else delete kept[m]
  })
  const fromFile = f.imported ? applyImport(f.imported, endFromStart(start), f.useBands).rows : []
  const byMonth = new Map(fromFile.map((r) => [r.month, r]))
  const months = buildMonths(start)
  const cells = months.map((m) => {
    if (kept[m]) return kept[m]
    const r = byMonth.get(m)
    return r && r.kwh !== null ? cellFromRow(r) : emptyCell()
  })
  const stash = { ...kept }
  months.forEach((m) => delete stash[m])
  return { cells, stash }
}

export interface GasRowFeedback {
  smc?: string
  touched: boolean
}

export interface GasCheck {
  ok: boolean
  rows: GasRowFeedback[]
  totalSmc: number
  filled: number
}

const GAS_NOT_A_NUMBER = 'Scrivi un numero, per esempio 90 oppure 90,5.'

export function checkGas(form: FormState): GasCheck {
  const rows = gasRowsOf(form)
  const v = validateGasRows(rows)
  const fb: GasRowFeedback[] = form.gas.map((g, i) => {
    const bad = g.trim() !== '' && rows[i].kwh === null
    return {
      smc: bad ? GAS_NOT_A_NUMBER : v.issues.find((x) => x.index === i)?.message,
      touched: g.trim() !== '',
    }
  })
  return {
    ok: fb.every((f) => !f.smc),
    rows: fb,
    totalSmc: v.totalSmc,
    filled: rows.filter((r) => r.kwh !== null).length,
  }
}

export interface RowFeedback {
  kwh?: string
  bands?: string
  /** Somma F1+F2+F3 quando tutte e tre sono leggibili. */
  bandSum: number | null
  bandsOk: boolean
  kwhTouched: boolean
  bandsTouched: boolean
}

export interface FormCheck {
  ok: boolean
  rows: RowFeedback[]
  totalKwh: number
  filled: number
  power?: string
}

const NOT_A_NUMBER = 'Scrivi un numero, per esempio 180 oppure 180,5.'

export function checkForm(form: FormState): FormCheck {
  const rows = rowsOf(form)
  const v = validateRows(rows, form.useBands)
  const fb: RowFeedback[] = form.cells.map((c, i) => {
    const r = rows[i]
    const kwhBad = c.kwh.trim() !== '' && r.kwh === null
    const bandBad = (['f1', 'f2', 'f3'] as const).some((k) => c[k].trim() !== '' && r[k] === null)
    const issue = (f: 'kwh' | 'bands') => v.issues.find((x) => x.index === i && x.field === f)?.message
    const bandSum =
      r.f1 !== null && r.f2 !== null && r.f3 !== null ? r.f1 + r.f2 + r.f3 : null
    const bands = form.useBands ? (bandBad ? NOT_A_NUMBER : issue('bands')) : undefined
    return {
      kwh: kwhBad ? NOT_A_NUMBER : issue('kwh'),
      bands,
      bandSum,
      bandsOk: form.useBands && bandSum !== null && !bands && !bandBad,
      kwhTouched: c.kwh.trim() !== '',
      bandsTouched: c.f1.trim() !== '' || c.f2.trim() !== '' || c.f3.trim() !== '',
    }
  })
  const p = parseItalianNumber(form.power)
  let power: string | undefined
  if (p === null) power = 'Indica la potenza in kW, per esempio 3 oppure 4,5.'
  else if (p <= 0 || p > POWER_MAX) power = `La potenza deve essere maggiore di 0 e al massimo ${POWER_MAX} kW.`
  const ok = fb.every((f) => !f.kwh && !f.bands) && !power
  return {
    ok,
    rows: fb,
    totalKwh: v.totalKwh,
    filled: rows.filter((r) => r.kwh !== null).length,
    power,
  }
}

export function comuneLabel(c: Comune): string {
  return `${c.nome} (${c.sigla_provincia})`
}

/** Offers per page: first load and every "Mostra altre". */
export const PAGE_SIZE = 50

export function buildRequest(
  form: FormState,
  comune: Comune | null,
  scenario: Scenario,
  filters: CompareFilters,
  search?: string,
): CompareRequest {
  const f: CompareFilters = {}
  if (filters.price_type) f.price_type = filters.price_type
  if (filters.source) f.source = filters.source
  if (typeof filters.min_duration_months === 'number' && filters.min_duration_months > 0)
    f.min_duration_months = filters.min_duration_months
  if (typeof filters.max_duration_months === 'number' && filters.max_duration_months > 0)
    f.max_duration_months = filters.max_duration_months
  return {
    consumption: toRequestMonths(rowsOf(form), form.useBands),
    residency: form.residency,
    istat_comune: comune?.codice ?? null,
    committed_power_kw: parseItalianNumber(form.power) ?? 3,
    scenario,
    filters: f,
    top_n: PAGE_SIZE,
    ...(search?.trim() ? { search: search.trim().slice(0, 100) } : {}),
  }
}

export function buildGasReq(
  form: FormState,
  comune: Comune | null,
  scenario: Scenario,
  filters: CompareFilters,
  search?: string,
): GasCompareRequest {
  return buildGasRequest({
    rows: gasRowsOf(form),
    residency: form.residency,
    istatComune: comune?.codice ?? null,
    scenario,
    filters,
    search,
    topN: PAGE_SIZE,
  })
}

export function buildDualReq(form: FormState, comune: Comune | null, search?: string): DualCompareRequest {
  return buildDualRequest({
    electricityMonths: toRequestMonths(rowsOf(form), form.useBands),
    committedPowerKw: parseItalianNumber(form.power) ?? 3,
    gasRows: gasRowsOf(form),
    residency: form.residency,
    istatComune: comune?.codice ?? null,
    search,
    topN: PAGE_SIZE,
  })
}

/* ── Errori 422 del server, riportati sui campi giusti ─────────────────── */

export interface ServerErrorMap {
  rows: Record<number, { kwh?: string; bands?: string; general?: string }>
  gasRows: Record<number, string>
  comune?: string
  power?: string
  general: string[]
}

const ROW_RE = /^(?:(electricity|gas)\.)?consumption\[(\d+)\](?:\.(\w+))?$/

export function mapServerErrors(errors: FieldError[]): ServerErrorMap {
  const out: ServerErrorMap = { rows: {}, gasRows: {}, general: [] }
  for (const e of errors) {
    const m = ROW_RE.exec(e.field)
    if (m) {
      const i = Number(m[2])
      if (m[1] === 'gas' || m[3] === 'smc') {
        out.gasRows[i] = e.message
        continue
      }
      const row = (out.rows[i] ??= {})
      if (m[3] === 'kwh') row.kwh = e.message
      else if (m[3] === 'f1' || m[3] === 'f2' || m[3] === 'f3') row.bands = e.message
      else row.general = e.message
    } else if (e.field === 'istat_comune') out.comune = e.message
    else if (e.field === 'committed_power_kw' || e.field === 'electricity.committed_power_kw') out.power = e.message
    else out.general.push(e.message)
  }
  return out
}

/** Campi del server che richiedono di tornare al passo 1. */
export const isInputField = (field: string) =>
  field.startsWith('consumption') ||
  field.startsWith('electricity.') ||
  field.startsWith('gas.') ||
  field === 'istat_comune' ||
  field === 'committed_power_kw' ||
  field === 'residency'

/* ── Hook con lo stato del modulo (vive in App, così "Modifica" conserva tutto) ── */

export function useConsumptionForm() {
  const [form, setForm] = useState<FormState>(initialForm)
  const [serverErrors, setServerErrors] = useState<FieldError[]>([])
  const [attempted, setAttempted] = useState(false)
  const [note, setNoteRaw] = useState<string | null>(null)
  const [report, setReport] = useState<ImportReport | null>(null)
  const [portaleFiles, setPortaleFiles] = useState<LoadedFile[]>([])
  const [portaleProblem, setPortaleProblem] = useState<string | null>(null)
  // Copia sempre aggiornata dell'elenco: serve perché più letture di file possono finire in momenti diversi.
  const filesRef = useRef<LoadedFile[]>([])
  const hadImportRef = useRef(false)
  const nextId = useRef(0)

  /** Un solo messaggio alla volta sopra la tabella. */
  const setNote = useCallback((n: string | null) => {
    setNoteRaw(n)
    if (n) setReport(null)
  }, [])

  const patch = useCallback((p: Partial<FormState>) => {
    setForm((f) => ({ ...f, ...p }))
    setServerErrors([])
  }, [])

  const setCells = useCallback((fn: (cells: Cell[]) => Cell[]) => {
    setForm((f) => ({ ...f, cells: fn(f.cells) }))
    setServerErrors([])
  }, [])

  const setCell = useCallback(
    (i: number, field: CellField, value: string) =>
      setCells((cells) => cells.map((c, j) => (j === i ? { ...c, [field]: value } : c))),
    [setCells],
  )

  /**
   * Sposta il periodo. I valori si tengono per mese di calendario: i mesi che restano nel
   * periodo conservano ciò che c'è scritto, i mesi nuovi si riempiono dal file importato (se c'è)
   * oppure restano vuoti. I mesi che escono vengono messi da parte e tornano se si torna indietro.
   */
  const setPeriod = useCallback((start: string) => {
    setForm((f) => (start === f.start ? f : { ...f, ...shiftElectricity(f, start), ...shiftGas(f, start), start }))
    setServerErrors([])
  }, [])

  /** Carica 12 mesi provenienti dall'esempio. */
  const applyRows = useCallback(
    (data: { start: string; rows: MonthRow[]; hasBands: boolean }, why: string) => {
      setForm((f) => ({
        ...f,
        ...shiftGas(f, data.start || f.start),
        start: data.start || f.start,
        useBands: data.hasBands,
        stash: {},
        imported: null,
        cells: Array.from({ length: 12 }, (_, i) => {
          const r = data.rows[i]
          return r ? cellFromRow(r) : emptyCell()
        }),
      }))
      setServerErrors([])
      filesRef.current = []
      hadImportRef.current = false
      setPortaleFiles([])
      setPortaleProblem(null)
      setNote(why)
    },
    [setNote],
  )

  const setMode = useCallback((mode: Mode) => {
    setForm((f) => (f.mode === mode ? f : { ...f, mode }))
    setServerErrors([])
    setAttempted(false)
    setNoteRaw(null)
  }, [])

  const setGasCells = useCallback((fn: (cells: string[]) => string[]) => {
    setForm((f) => ({ ...f, gas: fn(f.gas) }))
    setServerErrors([])
  }, [])

  const setGasCell = useCallback(
    (i: number, value: string) => setGasCells((cells) => cells.map((c, j) => (j === i ? value : c))),
    [setGasCells],
  )

  /** Carica 12 mesi di gas da un esempio. `why` = null lascia il messaggio com'è (esempio "luce e gas": un messaggio solo). */
  const applyGasRows = useCallback(
    (data: { start: string; rows: GasMonthRow[] }, why: string | null) => {
      setForm((f) => ({
        ...f,
        start: data.start || f.start,
        gasStash: {},
        gas: Array.from({ length: 12 }, (_, i) => numToText(data.rows[i]?.kwh ?? null)),
        // se il periodo cambia, i valori della luce seguono i mesi di calendario
        ...(data.start && data.start !== f.start ? shiftElectricity(f, data.start) : {}),
      }))
      setServerErrors([])
      if (why) setNote(why)
    },
    [setNote],
  )

  /** Dopo un incolla: i valori sono a mano, non più quelli dei file. */
  const forgetImport = useCallback(() => {
    setForm((f) => ({ ...f, imported: null, stash: {} }))
    setReport(null)
    setPortaleProblem(null)
    hadImportRef.current = false
    filesRef.current = []
    setPortaleFiles([])
  }, [])

  /** Unisce i file letti bene, sceglie il periodo e riempie tabella, fasce e riepilogo. */
  const recompute = useCallback((files: LoadedFile[]) => {
    const good = files.flatMap((f) => (f.parsed ? [f.parsed] : []))
    const clear = () => {
      setForm((f) => ({ ...f, imported: null, stash: {} }))
      setReport(null)
      if (hadImportRef.current) {
        setNoteRaw('Ho tolto i file importati. I valori restano nella tabella: controllali o cambiali.')
      }
      hadImportRef.current = false
    }
    if (good.length === 0) {
      setPortaleProblem(null)
      clear()
      return
    }
    const merged = mergePortaleFiles(good)
    const end = suggestEndMonth(merged.months)
    if (!end) {
      setPortaleProblem('Nei file ci sono solo mesi non ancora conclusi. Servono consumi di mesi già passati.')
      clear()
      return
    }
    setPortaleProblem(null)
    const res = applyImport(merged.months, end, merged.hasBands)
    setForm((f) => ({
      ...f,
      ...shiftGas(f, startFromEnd(end)),
      start: startFromEnd(end),
      useBands: merged.hasBands,
      stash: {},
      imported: merged.months,
      cells: res.rows.map((r) => (r.kwh !== null ? cellFromRow(r) : emptyCell())),
    }))
    setServerErrors([])
    setNoteRaw(null)
    hadImportRef.current = true
    setReport({
      files: merged.files,
      totalMonths: merged.months.length,
      filled: res.filled,
      missing: res.missing,
      warnings: merged.warnings,
      first: merged.months[0].month,
      last: merged.months[merged.months.length - 1].month,
      years: [...new Set(merged.months.map((m) => Number(m.month.slice(0, 4))))].sort((x, y) => x - y),
    })
  }, [])

  const commitFiles = useCallback(
    (next: LoadedFile[]) => {
      filesRef.current = next
      setPortaleFiles(next)
      recompute(next)
    },
    [recompute],
  )

  /** Aggiunge uno o più file CSV di Portale Consumi a quelli già caricati (lo stesso file caricato di nuovo sostituisce il precedente). */
  const addPortaleFiles = useCallback(
    async (list: File[]) => {
      if (list.length === 0) return
      const read = await Promise.all(
        list.map(async (file): Promise<Omit<LoadedFile, 'id'>> => {
          try {
            return { name: file.name, parsed: await readPortaleFile(file), error: null }
          } catch (e) {
            return {
              name: file.name,
              parsed: null,
              error:
                e instanceof PortaleConsumiError
                  ? e.message
                  : 'Non sono riuscito a leggere il file. Controlla che sia il CSV scaricato da Portale Consumi.',
            }
          }
        }),
      )
      // A file replaces an earlier one only when it is the same export again
      // (same name AND same months): two different years can both be called
      // "Consumi.csv" if downloaded to different folders.
      const span = (p: LoadedFile['parsed']) =>
        p && p.months.length > 0 ? `${p.months[0].month}..${p.months[p.months.length - 1].month}` : ''
      const incoming = new Set(read.map((r) => `${r.name}|${span(r.parsed)}`))
      const kept = filesRef.current.filter((f) => !incoming.has(`${f.name}|${span(f.parsed)}`))
      commitFiles([...kept, ...read.map((r) => ({ ...r, id: `pf-${nextId.current++}` }))])
    },
    [commitFiles],
  )

  const removePortaleFile = useCallback(
    (id: string) => commitFiles(filesRef.current.filter((f) => f.id !== id)),
    [commitFiles],
  )

  const check = useMemo(() => checkForm(form), [form])
  const gasCheck = useMemo(() => checkGas(form), [form])
  const mapped = useMemo(() => mapServerErrors(serverErrors), [serverErrors])

  return {
    form,
    patch,
    setCell,
    setCells,
    setPeriod,
    setMode,
    setGasCell,
    setGasCells,
    applyGasRows,
    applyRows,
    addPortaleFiles,
    removePortaleFile,
    portaleFiles,
    portaleProblem,
    forgetImport,
    report,
    check,
    gasCheck,
    serverErrors,
    setServerErrors,
    mapped,
    attempted,
    setAttempted,
    note,
    setNote,
  }
}

export type ConsumptionForm = ReturnType<typeof useConsumptionForm>
