import { describeScenario } from '../lib/scenario'
import { CCR_ESTIMATE_NOTE, formatDate } from '../lib/format'
import { formatMonthLong } from '../lib/months'
import type { Assumptions, GasAssumptions } from '../types'
import { isGasAssumptions } from './commodity'
import type { AnyAssumptions } from './commodity'
import { InfoIcon } from './icons'

const ymOf = (s: string) => s.slice(0, 7)

/** Le ipotesi di un calcolo (luce o gas): frase, importi e riepilogo. */
function Block({ a, snapshotDate, heading }: { a: AnyAssumptions; snapshotDate: string; heading?: string }) {
  const gas = isGasAssumptions(a)
  const indexName = gas ? 'PSV' : 'PUN'
  const substituted: string[] = gas
    ? [...new Set(Object.values(a.substituted_index_months).flat())].sort()
    : (a as Assumptions).substituted_pun_months
  return (
    <div className="min-w-0">
      {heading && <h3 className="font-display text-lg font-semibold">{heading}</h3>}
      <p className={`${heading ? 'mt-1.5' : 'mt-2'} leading-relaxed`}>{a.statement}</p>
      <p className="mt-2 leading-relaxed">
        <strong className="font-semibold">Importi: {a.cost_label}.</strong>{' '}
        <span className="text-ink-soft">
          Non comprendono IVA, costi di rete{gas ? '' : ' e gestione del contatore'}, oneri di sistema e imposte. È una
          simulazione dei prossimi 12 mesi, non una previsione di quanto pagherai davvero.
        </span>
      </p>

      <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 text-sm">
        <div>
          <dt className="text-ink-soft">Periodo di riferimento (consumi e {indexName})</dt>
          <dd className="font-medium">
            {formatMonthLong(ymOf(a.period_start))} – {formatMonthLong(ymOf(a.period_end))}
          </dd>
        </div>
        <div>
          <dt className="text-ink-soft">Scenario del {indexName}</dt>
          <dd className="font-medium">{describeScenario(a.scenario, gas ? 'psv' : 'pun')}</dd>
        </div>
        {!gas && (
          <div>
            <dt className="text-ink-soft">Fasce F1/F2/F3</dt>
            <dd className="font-medium">
              {(a as Assumptions).band_split_source === 'user' ? 'Indicate da te' : 'Ripartizione standard'}
            </dd>
          </div>
        )}
        <div>
          <dt className="text-ink-soft">Fornitura</dt>
          <dd className="font-medium">
            {a.residency === 'resident' ? 'Residente' : 'Non residente'}
            {gas ? '' : `, ${(a as Assumptions).committed_power_kw.toLocaleString('it-IT')} kW`}
          </dd>
        </div>
        <div>
          <dt className="text-ink-soft">Offerte aggiornate al</dt>
          <dd className="font-medium">{formatDate(snapshotDate)}</dd>
        </div>
      </dl>

      {substituted.length > 0 && (
        <p className="mt-3 rounded-lg border border-amber-line bg-amber-soft px-3 py-2 text-sm leading-relaxed">
          Nel periodo di riferimento, per {substituted.map((m) => formatMonthLong(ymOf(m))).join(', ')} il {indexName}{' '}
          definitivo non era ancora disponibile: abbiamo usato un valore sostitutivo.
        </p>
      )}

      {gas && (a as GasAssumptions).estimated_components?.includes('ccr') && (
        <p className="mt-3 rounded-lg border border-amber-line bg-amber-soft px-3 py-2 text-sm leading-relaxed">
          {CCR_ESTIMATE_NOTE} Il valore non è tra i dati pubblici delle offerte: usiamo una stima che aggiorniamo noi.
        </p>
      )}
    </div>
  )
}

function HowWeCalculate({ gas, electricity }: { gas: boolean; electricity: boolean }) {
  return (
    <details className="group mt-4">
      <summary className="cursor-pointer select-none rounded-md py-1 text-[0.95rem] font-medium text-forest underline decoration-forest-line decoration-2 underline-offset-4">
        Come calcoliamo
      </summary>
      <div className="mt-2 space-y-2 text-sm leading-relaxed text-ink-soft">
        <p>
          Prendiamo i tuoi 12 mesi di consumi e calcoliamo quanto spenderesti nei prossimi 12 mesi con ciascuna offerta
          attiva oggi, se consumassi allo stesso modo, con le regole pubblicate da ARERA.
          {electricity && (
            <>
              {' '}Per le offerte{gas ? ' luce' : ''} a prezzo variabile ipotizziamo che il PUN (il prezzo all'ingrosso dell'energia)
              ripeta, mese per mese, lo stesso andamento del periodo di riferimento{gas ? '.' : ''}
            </>
          )}
          {gas && (
            <>
              {' '}Per le offerte{electricity ? ' gas' : ''} a prezzo variabile ipotizziamo che il PSV (il prezzo all'ingrosso del gas) o il
              Psbil ripetano, mese per mese, lo stesso andamento del periodo di riferimento{electricity ? '.' : ''}
            </>
          )}
          {!(electricity && gas) && ', oppure usiamo lo scenario che scegli sotto.'}
        </p>
        <p>
          <strong className="text-ink">Incluso:</strong>{' '}
          {gas && !electricity
            ? 'prezzo del gas, quote fisse del fornitore, costi per Smc del fornitore, componenti regolate (come CPR, GRAD e QVD), costi una tantum e sconti sempre applicati.'
            : electricity && !gas
              ? "prezzo dell'energia, quote fisse del fornitore, costi al kWh del fornitore, quota potenza, dispacciamento, costi una tantum e sconti sempre applicati."
              : 'per ciascuna offerta, il prezzo della materia prima, le quote fisse del fornitore, i costi una tantum e gli sconti sempre applicati.'}
        </p>
        <p>
          <strong className="text-ink">Non incluso:</strong> IVA, trasporto e gestione del contatore, oneri di sistema,
          accise e imposte, che sono uguali per tutte le offerte. Gli sconti che dipendono da condizioni (per esempio la
          domiciliazione) sono elencati a parte e non sono sottratti.
        </p>
        <p>
          È una simulazione, non una previsione: consumi e prezzi dei prossimi mesi potranno essere diversi. Le offerte a
          prezzo fisso non dipendono dall'andamento {electricity && gas ? 'dei prezzi all\'ingrosso' : gas ? 'del PSV' : 'del PUN'}.
        </p>
      </div>
    </details>
  )
}

const shell =
  'rounded-2xl border border-forest-line border-l-[6px] border-l-forest bg-card p-5 sm:p-6'

/** Sempre visibile sopra i risultati: cosa stiamo davvero stimando (luce o gas). */
export default function AssumptionsStatement({ a, snapshotDate }: { a: AnyAssumptions; snapshotDate: string }) {
  const gas = isGasAssumptions(a)
  return (
    <section aria-labelledby="h-ipotesi" className={shell}>
      <div className="flex items-start gap-3">
        <span className="mt-1 text-forest"><InfoIcon size={22} /></span>
        <div className="min-w-0">
          <h2 id="h-ipotesi" className="font-display text-xl font-semibold">
            Cosa stiamo stimando
          </h2>
          <Block a={a} snapshotDate={snapshotDate} />
          <HowWeCalculate gas={gas} electricity={!gas} />
        </div>
      </div>
    </section>
  )
}

/** "Luce e gas insieme": le ipotesi di tutte e due le parti, una accanto all'altra su schermi larghi. */
export function DualAssumptionsStatement({
  electricity,
  gas,
  snapshotDate,
}: {
  electricity: Assumptions
  gas: GasAssumptions
  snapshotDate: string
}) {
  return (
    <section aria-labelledby="h-ipotesi" className={shell}>
      <div className="flex items-start gap-3">
        <span className="mt-1 text-forest"><InfoIcon size={22} /></span>
        <div className="min-w-0 flex-1">
          <h2 id="h-ipotesi" className="font-display text-xl font-semibold">
            Cosa stiamo stimando
          </h2>
          <div className="mt-2 grid gap-x-10 gap-y-6 lg:grid-cols-2">
            <Block a={electricity} snapshotDate={snapshotDate} heading="Luce" />
            <div className="border-t border-dashed border-line pt-6 lg:border-l lg:border-t-0 lg:pl-10 lg:pt-0">
              <Block a={gas} snapshotDate={snapshotDate} heading="Gas" />
            </div>
          </div>
          <HowWeCalculate gas electricity />
        </div>
      </div>
    </section>
  )
}
