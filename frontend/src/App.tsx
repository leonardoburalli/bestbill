/**
 * BestBill: due passi. 1) consumi  2) offerte.
 * Lo stato del modulo vive qui, così "Modifica i consumi" non perde nulla (né per la luce, né per il gas).
 * Tre modi: Luce, Gas, Luce e gas insieme. Ognuno ha il suo confronto e la sua ricerca per nome.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  useApiStatus,
  useComparison,
  useComuniSearch,
  useDebouncedValue,
  useDualComparison,
  useGasComparison,
} from './hooks'
import { parseItalianNumber } from './lib/consumption'
import { buildMonths } from './lib/months'
import type { CompareFilters, Scenario } from './types'
import ConsumptionStep from './components/ConsumptionStep'
import DualResultsStep from './components/DualResultsStep'
import Footer from './components/Footer'
import Header from './components/Header'
import type { Step } from './components/Header'
import ResultsStep from './components/ResultsStep'
import {
  buildDualReq,
  buildGasReq,
  buildRequest,
  comuneLabel,
  isInputField,
  useConsumptionForm,
} from './components/formState'
import type { Mode } from './components/formState'

export default function App() {
  const api = useApiStatus()
  const search = useComuniSearch()
  const elec = useComparison()
  const gasCmp = useGasComparison()
  const dual = useDualComparison()
  // Ricerca per nome: un secondo confronto, solo per l'elenco. Miglior offerta e grafico restano sul confronto principale.
  const elecSearch = useComparison()
  const gasSearch = useGasComparison()
  const dualSearch = useDualComparison()
  const [searchText, setSearchText] = useState('')
  const typed = searchText.trim()
  const debounced = useDebouncedValue(typed, 300)
  // Svuotare il campo vale subito, senza attendere i 300 ms.
  const searchTerm = typed === '' ? '' : debounced
  const cf = useConsumptionForm()

  const [step, setStep] = useState<Step>('input')
  /** Il modo dell'ultimo confronto inviato: i risultati restano quelli, anche se nel passo 1 si cambia scelta. */
  const [runMode, setRunMode] = useState<Mode>('electricity')
  const [scenario, setScenario] = useState<Scenario>({ kind: 'historical' })
  const [gasScenario, setGasScenario] = useState<Scenario>({ kind: 'historical' })
  const [filters, setFilters] = useState<CompareFilters>({})
  // Dopo un nuovo invio non mostriamo i risultati del confronto precedente.
  const [fresh, setFresh] = useState(false)

  const summaryRef = useRef<HTMLDivElement>(null)
  const prevStep = useRef<Step>('input')

  const { form, check, gasCheck, setAttempted, setServerErrors } = cf
  const comune = search.selected

  const cmp = runMode === 'electricity' ? elec : runMode === 'gas' ? gasCmp : dual
  const searchCmp = runMode === 'electricity' ? elecSearch : runMode === 'gas' ? gasSearch : dualSearch

  const run = (m: Mode, s: Scenario, gs: Scenario, f: CompareFilters, term: string) => {
    if (m === 'electricity') {
      elec.run(buildRequest(form, comune, s, f))
      if (term) elecSearch.run(buildRequest(form, comune, s, f, term))
    } else if (m === 'gas') {
      gasCmp.run(buildGasReq(form, comune, gs, f))
      if (term) gasSearch.run(buildGasReq(form, comune, gs, f, term))
    } else {
      dual.run(buildDualReq(form, comune))
      if (term) dualSearch.run(buildDualReq(form, comune, term))
    }
  }
  const resetSearches = () => {
    elecSearch.reset()
    gasSearch.reset()
    dualSearch.reset()
  }
  const loadMore = () => {
    const term = searchTerm || undefined
    if (runMode === 'electricity')
      (term ? elecSearch : elec).loadMore(buildRequest(form, comune, scenario, filters, term))
    else if (runMode === 'gas')
      (term ? gasSearch : gasCmp).loadMore(buildGasReq(form, comune, gasScenario, filters, term))
    else (term ? dualSearch : dual).loadMore(buildDualReq(form, comune, term))
  }

  const modeOk = form.mode === 'electricity' ? check.ok : form.mode === 'gas' ? gasCheck.ok : check.ok && gasCheck.ok

  const submit = () => {
    setAttempted(true)
    if (!modeOk) {
      requestAnimationFrame(() => summaryRef.current?.focus())
      return
    }
    const m = form.mode
    setRunMode(m)
    setFresh(true)
    setStep('results')
    resetSearches()
    run(m, scenario, gasScenario, filters, searchTerm)
  }

  const changeScenario = (s: Scenario) => {
    if (runMode === 'gas') setGasScenario(s)
    else setScenario(s)
    run(runMode, runMode === 'gas' ? scenario : s, runMode === 'gas' ? s : gasScenario, filters, searchTerm)
  }
  const changeFilters = (f: CompareFilters) => {
    setFilters(f)
    run(runMode, scenario, gasScenario, f, searchTerm)
  }

  // Cambia la ricerca (dopo i 300 ms): si riparte dalla prima pagina, con filtri e scenario attuali.
  const prevTerm = useRef('')
  useEffect(() => {
    if (prevTerm.current === searchTerm) return
    prevTerm.current = searchTerm
    if (step !== 'results') return
    if (!searchTerm) {
      searchCmp.reset()
    } else if (runMode === 'electricity') {
      elecSearch.run(buildRequest(form, comune, scenario, filters, searchTerm))
    } else if (runMode === 'gas') {
      gasSearch.run(buildGasReq(form, comune, gasScenario, filters, searchTerm))
    } else {
      dualSearch.run(buildDualReq(form, comune, searchTerm))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchTerm])

  // Errori 422 sui dati dei consumi: si torna al passo 1 con gli errori sulle righe giuste.
  const handled = useRef<unknown>(null)
  useEffect(() => {
    const err = cmp.error
    if (cmp.status !== 'error' || !err || handled.current === err) return
    handled.current = err
    if (err.status === 422) {
      const mine = err.fieldErrors.filter((e) => isInputField(e.field))
      if (mine.length > 0) {
        setServerErrors(mine)
        setAttempted(true)
        setStep('input')
        requestAnimationFrame(() => summaryRef.current?.focus())
      }
    }
  }, [cmp.status, cmp.error, setServerErrors, setAttempted])

  useEffect(() => {
    if (cmp.status === 'success' || cmp.status === 'error') setFresh(false)
  }, [cmp.status])

  // Cambio di passo: torna in alto e porta il focus sul titolo.
  useEffect(() => {
    if (prevStep.current === step) return
    prevStep.current = step
    window.scrollTo({ top: 0 })
    document.getElementById('step-heading')?.focus({ preventScroll: true })
  }, [step])

  const months = useMemo(() => buildMonths(form.start), [form.start])
  const summary = {
    start: months[0],
    end: months[11],
    totalKwh: check.totalKwh,
    totalSmc: gasCheck.totalSmc,
    residency: form.residency,
    powerKw: parseItalianNumber(form.power) ?? 3,
    comune: comune ? comuneLabel(comune) : null,
  }

  const hide = fresh && cmp.status === 'loading'
  const rerun = () => run(runMode, scenario, gasScenario, filters, searchTerm)
  const back = () => setStep('input')
  const searchProps = {
    searchText,
    searchTerm,
    onSearchText: setSearchText,
    onLoadMore: loadMore,
    onRetry: rerun,
    onBack: back,
  }

  return (
    <div className="flex min-h-dvh flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-card focus:px-4 focus:py-2 focus:shadow-lg"
      >
        Vai al contenuto
      </a>
      <Header
        step={step}
        canOpenResults={cmp.data !== null && cmp.status !== 'idle'}
        onGoInput={() => setStep('input')}
        onGoResults={() => setStep('results')}
      />
      <main id="main" className={`mx-auto w-full flex-1 px-4 py-8 sm:px-6 sm:py-12 ${step === 'results' ? 'max-w-6xl' : 'max-w-5xl'}`}>
        {step === 'input' ? (
          <ConsumptionStep cf={cf} search={search} api={api} onSubmit={submit} summaryRef={summaryRef} />
        ) : runMode === 'dual' ? (
          <DualResultsStep
            comparison={dual}
            data={hide ? null : dual.data}
            summary={summary}
            searchCmp={dualSearch}
            {...searchProps}
          />
        ) : (
          <ResultsStep
            commodity={runMode}
            comparison={runMode === 'gas' ? gasCmp : elec}
            data={hide ? null : runMode === 'gas' ? gasCmp.data : elec.data}
            summary={summary}
            scenario={runMode === 'gas' ? gasScenario : scenario}
            filters={filters}
            onScenario={changeScenario}
            onFilters={changeFilters}
            searchCmp={runMode === 'gas' ? gasSearch : elecSearch}
            {...searchProps}
          />
        )}
      </main>
      <Footer meta={api.meta} />
    </div>
  )
}
