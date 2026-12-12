import { useMemo } from 'react'
import type { ApiError } from '../api'
import type { useDualComparison } from '../hooks'
import { buildDualSingleSupplierCsv, downloadText } from '../lib/csv'
import { LINKED_DUAL_EXPLAINER, formatEur, formatKwh, formatSmc } from '../lib/format'
import { formatMonthShort } from '../lib/months'
import type { DualCompareResponse } from '../types'
import { DualAssumptionsStatement } from './AssumptionsStatement'
import { BestCombinationCard, PairList, rowsFromLinked, rowsFromSingle } from './DualParts'
import { PAGE_SIZE } from './formState'
import { ArrowLeftIcon, DownloadIcon, RefreshIcon } from './icons'
import SearchBox from './SearchBox'
import { errorMessage, ResultsError, ResultsSkeleton } from './ResultStates'
import { btnQuiet, btnSecondary, Notice, Spinner } from './ui'
import type { ResultsSummary } from './ResultsStep'

type Comparison = ReturnType<typeof useDualComparison>

/** Risultati di "Luce e gas insieme": migliore combinazione, un solo fornitore, offerte congiunte. */
export default function DualResultsStep({
  comparison,
  data,
  summary,
  searchCmp,
  searchText,
  searchTerm,
  onSearchText,
  onLoadMore,
  onRetry,
  onBack,
}: {
  comparison: Comparison
  data: DualCompareResponse | null
  summary: ResultsSummary
  /** Secondo confronto, usato solo con una ricerca attiva (stessa richiesta, più `search`). */
  searchCmp: Comparison
  searchText: string
  searchTerm: string
  onSearchText: (v: string) => void
  /** Pagina successiva dei fornitori (della ricerca, se attiva). */
  onLoadMore: () => void
  onRetry: () => void
  onBack: () => void
}) {
  const { status, error, slow } = comparison
  const loading = status === 'loading'
  const searching = searchTerm !== ''
  const listCmp = searching ? searchCmp : comparison
  const listPage = searching ? searchCmp.data?.single_supplier : data?.single_supplier
  const listLoading = loading || (searching && searchCmp.status === 'loading')
  const listTotal = listPage ? (searching ? (listPage.search_matching ?? listPage.results.length) : listPage.total) : 0
  const remaining = listPage ? listTotal - listPage.results.length : 0
  const supplierWord = (n: number) => `${n} ${n === 1 ? 'fornitore' : 'fornitori'}`

  const singleRows = useMemo(() => (listPage ? rowsFromSingle(listPage.results) : []), [listPage])
  const linkedRows = useMemo(() => (data ? rowsFromLinked(data.linked_dual) : []), [data])

  const exportCsv = () => {
    if (!data || !listPage) return
    downloadText(
      `bestbill-luce-gas-${data.snapshot_date}.csv`,
      buildDualSingleSupplierCsv(listPage.results, data.assumptions_electricity, data.assumptions_gas),
      'text/csv',
    )
  }

  const best = data?.best_combination ?? null
  const live = loading
    ? 'Sto aggiornando i risultati.'
    : status === 'error'
      ? 'Non è stato possibile completare il confronto.'
      : data
        ? best
          ? `La migliore combinazione di luce e gas costa ${formatEur(best.total_eur)} nei prossimi 12 mesi. Con un solo fornitore: ${supplierWord(data.single_supplier.total)}. Offerte congiunte: ${data.linked_dual.length}.`
          : 'Non abbiamo trovato offerte adatte per luce e gas insieme.'
        : ''

  return (
    <div className="animate-rise space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="max-w-2xl">
          <h1 id="step-heading" tabIndex={-1} className="focus:outline-none font-display text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">
            Quanto spenderesti nei prossimi 12 mesi con luce e gas
          </h1>
          <p className="mt-2 text-[0.95rem] leading-relaxed text-ink-soft">
            Se consumassi come tra {formatMonthShort(summary.start)} e {formatMonthShort(summary.end)} (
            {formatKwh(summary.totalKwh)} di luce e {formatSmc(summary.totalSmc)} di gas in 12 mesi),{' '}
            {summary.residency === 'resident' ? 'residente' : 'non residente'}, {summary.powerKw.toLocaleString('it-IT')} kW
            {summary.comune ? `, ${summary.comune}` : ''}.
          </p>
        </div>
        <button type="button" onClick={onBack} className={btnSecondary}>
          <ArrowLeftIcon size={18} /> Modifica i consumi
        </button>
      </div>

      <p role="status" className="sr-only">{live}</p>

      {!data && loading && <ResultsSkeleton slow={slow} />}
      {!data && status === 'error' && error && <ResultsError error={error} onRetry={onRetry} onBack={onBack} />}

      {data && (
        <div aria-busy={loading} className="space-y-8">
          {loading && (
            <div role="status" className="flex items-center gap-3 rounded-xl border border-forest-line bg-forest-soft px-4 py-3 text-[0.95rem]">
              <Spinner />
              <span>
                <strong className="font-semibold">Aggiorno i risultati…</strong>{' '}
                <span className="text-ink-soft">Intanto vedi i risultati precedenti.</span>
              </span>
            </div>
          )}
          {status === 'error' && error && <InlineError error={error} onRetry={onRetry} />}

          <div className={`space-y-8 transition-opacity duration-200 ${loading ? 'opacity-55' : ''}`}>
            <DualAssumptionsStatement
              electricity={data.assumptions_electricity}
              gas={data.assumptions_gas}
              snapshotDate={data.snapshot_date}
            />

            {/* 1. Migliore combinazione */}
            {best ? (
              <BestCombinationCard best={best} />
            ) : (
              <Notice tone="warn" title="Nessuna combinazione adatta alla tua fornitura">
                Oggi nel catalogo non risultano offerte confrontabili per la luce e per il gas insieme, per il tipo di
                utenza e il comune indicati. Prova a cambiare i dati inseriti.
              </Notice>
            )}

            {/* 2. Con un solo fornitore */}
            <section aria-labelledby="h-single" className="space-y-4">
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div className="max-w-2xl">
                  <h2 id="h-single" className="font-display text-2xl font-semibold">Con un solo fornitore</h2>
                  <p className="mt-1 text-sm leading-relaxed text-ink-soft">
                    Per ogni fornitore che vende sia luce sia gas prendiamo la sua offerta luce più economica e la sua
                    offerta gas più economica. {supplierWord(data.single_supplier.total)}, dal più conveniente. La
                    differenza è calcolata rispetto alla migliore combinazione.
                  </p>
                </div>
                <button type="button" onClick={exportCsv} disabled={!listPage || listPage.results.length === 0} className={btnSecondary}>
                  <DownloadIcon size={18} /> Scarica CSV
                </button>
              </div>

              {data.single_supplier.total === 0 ? (
                <Notice tone="info" title="Nessun fornitore con luce e gas adatti a te">
                  Nessun fornitore ha, oggi, sia un'offerta luce sia un'offerta gas confrontabili per i dati
                  inseriti. Guarda la migliore combinazione qui sopra.
                </Notice>
              ) : (
                <>
                  <SearchBox
                    value={searchText}
                    busy={searching && searchCmp.status === 'loading'}
                    onChange={onSearchText}
                    label="Cerca fornitore"
                    placeholder="Per esempio: Plenitude, Edison…"
                    help="La posizione e la differenza restano quelle dell'elenco completo."
                  />
                  {searching && listPage && listPage.results.length > 0 && (
                    <p className="text-sm text-ink-soft">
                      {supplierWord(listTotal)} per «{searchTerm}» su {data.single_supplier.total}.
                    </p>
                  )}

                  <div className={`space-y-4 transition-opacity duration-200 ${listLoading ? 'opacity-55' : ''}`} aria-busy={listLoading}>
                    {searching && searchCmp.status === 'error' && searchCmp.error && (
                      <InlineError error={searchCmp.error} onRetry={onRetry} />
                    )}
                    {searching && !listPage && searchCmp.status !== 'error' && (
                      <div role="status" className="space-y-3">
                        <span className="sr-only">Cerco «{searchTerm}»…</span>
                        {[0, 1].map((i) => (
                          <div key={i} className="h-24 animate-pulse rounded-2xl bg-paper-deep/50" />
                        ))}
                      </div>
                    )}
                    {listPage && listPage.results.length === 0 && searchCmp.status !== 'error' && (
                      <Notice
                        tone="info"
                        title={`Nessun fornitore «${searchTerm}»`}
                        action={
                          <button type="button" onClick={() => onSearchText('')} className={btnSecondary}>
                            Cancella la ricerca
                          </button>
                        }
                      >
                        Controlla come è scritto il nome oppure prova con una parte sola.
                      </Notice>
                    )}
                    {listPage && listPage.results.length > 0 && (
                      <>
                        <PairList rows={singleRows} total={data.single_supplier.total} />
                        <div className="flex flex-col items-center gap-2 pt-1">
                          <p className="text-sm text-ink-soft" aria-live="polite">
                            Mostrati {listPage.results.length} di {listTotal}
                          </p>
                          {listCmp.moreError && (
                            <p role="alert" className="text-sm text-brick">
                              {errorMessage(listCmp.moreError).title}. Riprova.
                            </p>
                          )}
                          {remaining > 0 && (
                            <button
                              type="button"
                              onClick={onLoadMore}
                              disabled={listLoading || listCmp.loadingMore}
                              className={btnSecondary}
                            >
                              {listCmp.loadingMore ? <Spinner size={16} /> : null}
                              {listCmp.loadingMore ? 'Carico…' : `Mostra altri ${Math.min(PAGE_SIZE, remaining)}`}
                            </button>
                          )}
                        </div>
                      </>
                    )}
                  </div>
                </>
              )}
            </section>

            {/* 3. Offerte congiunte */}
            <section aria-labelledby="h-linked" className="space-y-4">
              <div className="max-w-2xl">
                <h2 id="h-linked" className="font-display text-2xl font-semibold">Offerte congiunte</h2>
                <p className="mt-1 text-sm leading-relaxed text-ink-soft">
                  Sono offerte di luce e gas pensate per essere sottoscritte insieme, con un unico contratto. Il totale
                  può essere più basso o più alto di quello delle offerte separate. {LINKED_DUAL_EXPLAINER}
                </p>
              </div>
              {linkedRows.length === 0 ? (
                <Notice tone="info" title="Nessuna offerta congiunta adatta a te">
                  Oggi non ci sono offerte congiunte confrontabili per i dati inseriti.
                </Notice>
              ) : (
                <PairList rows={linkedRows} />
              )}
            </section>

            <p className="text-center text-sm text-ink-soft">
              <button type="button" onClick={onBack} className={btnQuiet}>
                <ArrowLeftIcon size={16} /> Torna a modificare i consumi
              </button>
            </p>
          </div>
        </div>
      )}
    </div>
  )
}

function InlineError({ error, onRetry }: { error: ApiError; onRetry: () => void }) {
  const { title, text } = errorMessage(error)
  return (
    <Notice
      tone="error"
      role="alert"
      title={`${title}. I risultati sotto sono quelli precedenti`}
      action={
        <button type="button" onClick={onRetry} className={btnSecondary}>
          <RefreshIcon size={18} /> Riprova
        </button>
      }
    >
      {text}
    </Notice>
  )
}
