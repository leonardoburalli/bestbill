import type { RefObject } from 'react'
import type { useApiStatus, useComuniSearch } from '../hooks'
import { formatDate } from '../lib/format'
import { buildMonths, formatMonthLong } from '../lib/months'
import CommodityChoice from './CommodityChoice'
import DataShortcuts from './DataShortcuts'
import HouseholdFields from './HouseholdFields'
import ImportReport from './ImportReport'
import MonthGrid, { ElectricityGrid, GasGrid, PeriodSelector } from './MonthGrid'
import StatusBanner from './StatusBanner'
import { ArrowRightIcon } from './icons'
import { btnPrimary, Notice, SectionCard } from './ui'
import type { ConsumptionForm, Mode } from './formState'

type ApiStatusValue = ReturnType<typeof useApiStatus>

const TITLE: Record<Mode, string> = {
  electricity: 'Quanto spenderesti nei prossimi 12 mesi con ciascuna offerta luce?',
  gas: 'Quanto spenderesti nei prossimi 12 mesi con ciascuna offerta gas?',
  dual: 'Quanto spenderesti nei prossimi 12 mesi con luce e gas?',
}

const INTRO: Record<Mode, string> = {
  electricity:
    'Indica quanta energia elettrica hai consumato in un anno. Calcoliamo quanto spenderesti nei prossimi 12 mesi con ciascuna offerta disponibile oggi, se consumassi allo stesso modo. Gratuito, senza registrazione.',
  gas:
    'Indica quanto gas hai consumato in un anno, in Smc (standard metri cubi, li trovi in bolletta). Calcoliamo quanto spenderesti nei prossimi 12 mesi con ciascuna offerta gas disponibile oggi, se consumassi allo stesso modo. Gratuito, senza registrazione.',
  dual:
    'Indica i consumi di luce e di gas di un anno. Calcoliamo quanto spenderesti nei prossimi 12 mesi con la migliore combinazione di offerte, con un solo fornitore per tutti e due e con le offerte congiunte, se consumassi allo stesso modo. Gratuito, senza registrazione.',
}

export default function ConsumptionStep({
  cf,
  search,
  api,
  onSubmit,
  summaryRef,
}: {
  cf: ConsumptionForm
  search: ReturnType<typeof useComuniSearch>
  api: ApiStatusValue
  onSubmit: () => void
  summaryRef: RefObject<HTMLDivElement | null>
}) {
  const { check, gasCheck, mapped, attempted, note, report } = cf
  const mode = cf.form.mode
  const withElectricity = mode !== 'gas'
  const withGas = mode !== 'electricity'
  const ready = api.status === 'ready'
  // Gas disabilitato solo quando sappiamo che il catalogo non ha il gas (non mentre ci colleghiamo).
  const gasDisabled = api.health !== null && !api.gasAvailable
  const months = buildMonths(cf.form.start)
  // Mesi dei 12 scelti che non sono nel file, e tra questi quelli ancora da compilare a mano.
  const imported = cf.form.imported ? new Set(cf.form.imported.map((m) => m.month)) : null
  const absent = imported ? months.filter((m) => !imported.has(m)) : []
  const pending = absent.filter((m) => !cf.form.cells[months.indexOf(m)].kwh.trim())

  // Elenco dei problemi da mostrare in cima dopo un tentativo di invio
  const problems: { href: string; text: string }[] = []
  if (attempted) {
    const prefix = (what: string) => (mode === 'dual' ? `${what}, ` : '')
    if (withElectricity) {
      check.rows.forEach((r, i) => {
        const m = mapped.rows[i]
        const label = formatMonthLong(months[i])
        if (m?.kwh ?? r.kwh) problems.push({ href: `#kwh-${i}`, text: `${prefix('Luce')}${label}: ${m?.kwh ?? r.kwh}` })
        const b = m?.bands ?? m?.general ?? (cf.form.useBands ? r.bands : undefined)
        if (b) problems.push({ href: `#f1-${i}`, text: `${prefix('Luce')}${label}: ${b}` })
      })
      if (check.power || mapped.power) problems.push({ href: '#', text: `Potenza: ${mapped.power ?? check.power}` })
    }
    if (withGas) {
      gasCheck.rows.forEach((r, i) => {
        const msg = mapped.gasRows[i] ?? r.smc
        if (msg) problems.push({ href: `#smc-${i}`, text: `${prefix('Gas')}${formatMonthLong(months[i])}: ${msg}` })
      })
    }
    if (mapped.comune) problems.push({ href: '#', text: `Comune: ${mapped.comune}` })
    mapped.general.forEach((g) => problems.push({ href: '#', text: g }))
  }
  const uniqueProblems = problems.filter((p, i) => problems.findIndex((q) => q.text === p.text) === i)

  const noteBox = note && (
    <Notice tone="ok" role="status" className="mt-4">
      {note}
    </Notice>
  )

  return (
    <div className="animate-rise space-y-6">
      <div className="max-w-2xl">
        <h1 id="step-heading" tabIndex={-1} className="focus:outline-none font-display text-4xl font-semibold leading-[1.1] tracking-tight sm:text-5xl">
          {TITLE[mode]}
        </h1>
        <p className="mt-4 text-lg leading-relaxed text-ink-soft">{INTRO[mode]}</p>
        {api.status === 'ready' && api.meta && (
          <p className="mt-3 text-sm text-ink-soft">
            Catalogo aggiornato al <strong className="text-ink">{formatDate(api.meta.snapshot_date)}</strong>:{' '}
            {mode === 'electricity' && <>{api.meta.counts.included.toLocaleString('it-IT')} offerte confrontate.</>}
            {mode === 'gas' && <>{(api.meta.counts_by_commodity?.gas.included ?? 0).toLocaleString('it-IT')} offerte gas confrontate.</>}
            {mode === 'dual' && (
              <>
                {api.meta.counts.included.toLocaleString('it-IT')} offerte luce e{' '}
                {(api.meta.counts_by_commodity?.gas.included ?? 0).toLocaleString('it-IT')} offerte gas confrontate.
              </>
            )}
          </p>
        )}
      </div>

      <StatusBanner api={api} />

      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          onSubmit()
        }}
        className="space-y-6"
      >
        <section className="rounded-2xl border border-line bg-card p-5 shadow-[0_1px_0_rgb(24_37_31/0.04),0_8px_24px_-16px_rgb(24_37_31/0.25)] sm:p-7">
          <CommodityChoice mode={mode} onChange={cf.setMode} gasDisabled={gasDisabled} />
        </section>

        {mode === 'electricity' && (
          <SectionCard
            headingId="h-consumi"
            title="I tuoi consumi di riferimento"
            description="Ti servono i kWh consumati mese per mese in 12 mesi già passati. Li importi da Portale Consumi oppure li copi dalle bollette o dall'area clienti del tuo fornitore."
          >
            <DataShortcuts cf={cf} />
            {report && <ImportReport report={report} absent={absent} pending={pending} />}
            {noteBox}
            <div className="my-6 perforation" aria-hidden="true" />
            <MonthGrid cf={cf} />
          </SectionCard>
        )}

        {mode === 'gas' && (
          <SectionCard
            headingId="h-consumi"
            title="I tuoi consumi di gas"
            description="Ti servono gli Smc consumati mese per mese in 12 mesi già passati. Li copi dalle bollette o dall'area clienti del tuo fornitore."
          >
            <DataShortcuts cf={cf} target="gas" />
            <p className="mt-3 text-sm text-ink-soft">
              Per il gas inserisci i consumi a mano: l'importazione da Portale Consumi vale solo per la luce.
            </p>
            {noteBox}
            <div className="my-6 perforation" aria-hidden="true" />
            <PeriodSelector cf={cf} />
            <div className="mt-5"><GasGrid cf={cf} /></div>
          </SectionCard>
        )}

        {mode === 'dual' && (
          <SectionCard
            headingId="h-consumi"
            title="I tuoi consumi di luce e di gas"
            description="Ti servono i kWh di luce e gli Smc di gas consumati mese per mese negli stessi 12 mesi già passati. Li copi dalle bollette o dall'area clienti del tuo fornitore; per la luce puoi anche importarli da Portale Consumi."
          >
            <DataShortcuts cf={cf} kinds={['sample']} bothSamples />
            {noteBox}
            <div className="my-6 perforation" aria-hidden="true" />
            <PeriodSelector cf={cf} shared />

            <div className="mt-8">
              <h3 className="font-display text-xl font-semibold">Luce</h3>
              <div className="mt-3">
                <DataShortcuts cf={cf} kinds={['portale', 'paste']} />
              </div>
              {report && <ImportReport report={report} absent={absent} pending={pending} />}
              <div className="mt-5"><ElectricityGrid cf={cf} /></div>
            </div>

            <div className="my-8 perforation" aria-hidden="true" />

            <div>
              <h3 className="font-display text-xl font-semibold">Gas</h3>
              <div className="mt-3">
                <DataShortcuts cf={cf} target="gas" kinds={['paste']} />
              </div>
              <p className="mt-3 text-sm text-ink-soft">
                Per il gas inserisci i consumi a mano: l'importazione da Portale Consumi vale solo per la luce.
              </p>
              <div className="mt-5"><GasGrid cf={cf} /></div>
            </div>
          </SectionCard>
        )}

        <SectionCard
          headingId="h-casa"
          title="La tua fornitura"
          description={
            withElectricity
              ? 'Servono per escludere le offerte che non potresti sottoscrivere e per calcolare la quota potenza.'
              : 'Servono per escludere le offerte che non potresti sottoscrivere.'
          }
        >
          <HouseholdFields cf={cf} search={search} showPower={withElectricity} />
        </SectionCard>

        {uniqueProblems.length > 0 && (
          <div
            ref={summaryRef}
            tabIndex={-1}
            role="alert"
            className="rounded-xl border-2 border-brick bg-brick-soft px-5 py-4"
          >
            <p className="font-semibold text-brick">
              {uniqueProblems.length === 1 ? 'C\'è un dato da correggere' : `Ci sono ${uniqueProblems.length} dati da correggere`}
            </p>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-[0.95rem]">
              {uniqueProblems.slice(0, 6).map((p) => (
                <li key={p.text}>
                  {p.href !== '#' ? (
                    <a href={p.href} className="underline underline-offset-2" onClick={(e) => {
                      e.preventDefault()
                      document.querySelector<HTMLElement>(p.href)?.focus()
                    }}>
                      {p.text}
                    </a>
                  ) : (
                    p.text
                  )}
                </li>
              ))}
              {uniqueProblems.length > 6 && <li>…e altri {uniqueProblems.length - 6}.</li>}
            </ul>
          </div>
        )}

        <div className="flex flex-col items-start gap-3 rounded-2xl border border-forest-line bg-forest-soft p-5 sm:flex-row sm:items-center sm:justify-between sm:p-6">
          <p className="max-w-md text-sm leading-relaxed text-ink-soft">
            Il confronto riguarda solo il costo della{' '}
            <strong className="text-ink">{mode === 'electricity' ? 'materia energia' : mode === 'gas' ? 'materia gas' : 'materia energia e della materia gas'}</strong>,
            IVA esclusa. Non comprende costi di rete, oneri di sistema e imposte. È una simulazione: ipotizza che nei
            prossimi 12 mesi tu consumi come nel periodo indicato e, per le offerte a prezzo variabile, che{' '}
            {mode === 'electricity' ? 'il PUN ripeta' : mode === 'gas' ? 'il PSV ripeta' : 'il PUN e il PSV ripetano'} lo
            stesso andamento. Non è una previsione.
          </p>
          <div className="w-full sm:w-auto">
            <button type="submit" disabled={!ready} className={`${btnPrimary} w-full sm:w-auto`}>
              Confronta le offerte <ArrowRightIcon size={18} />
            </button>
            {!ready && (
              <p className="mt-1.5 text-center text-xs text-ink-soft sm:text-right">
                {api.status === 'unreachable' || api.status === 'no-catalog'
                  ? 'Servizio non disponibile al momento.'
                  : 'Attendo che il servizio sia pronto…'}
              </p>
            )}
          </div>
        </div>
      </form>
    </div>
  )
}
