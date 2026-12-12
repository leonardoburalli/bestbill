import { Fragment, useState } from 'react'
import { formatEur } from '../lib/format'
import type { BestCombination, GasResultItem, LinkedDualItem, ResultItem, SingleSupplierItem } from '../types'
import { ChevronDownIcon, TrophyIcon } from './icons'
import { OfferBadges, OfferDetails, OfferDuration, OfferFlags, OfferLink } from './OfferParts'
import { useIsWide } from './useIsWide'

type Part = 'luce' | 'gas'

/** "+12,30 € rispetto alla migliore combinazione" / "12,30 € in meno rispetto alla migliore combinazione". */
export function deltaPhrase(delta: number): string {
  if (delta > 0.005) return `+${formatEur(delta)} rispetto alla migliore combinazione`
  if (delta < -0.005) return `${formatEur(Math.abs(delta))} in meno rispetto alla migliore combinazione`
  return 'Come la migliore combinazione'
}

/** Colore del confronto: più economico = verde, più caro = neutro. */
const deltaTone = (delta: number) => (delta < -0.005 ? 'font-semibold text-forest-dark' : 'text-ink-soft')

/* ── Migliore combinazione ───────────────────────────────────────────── */

function PartPanel({ part, item }: { part: Part; item: ResultItem | GasResultItem }) {
  return (
    <div className="rounded-xl border border-forest/30 bg-card/80 p-4">
      <div className="flex items-start justify-between gap-3">
        <p className="text-xs font-semibold uppercase tracking-wide text-forest-dark">
          {part === 'luce' ? 'Offerta luce' : 'Offerta gas'}
        </p>
        <p className="text-right">
          <span className="font-display text-2xl font-semibold tabular">{formatEur(item.cost_eur)}</span>
          <span className="block text-xs text-ink-soft">in 12 mesi</span>
        </p>
      </div>
      <p className="mt-1 font-display text-xl font-semibold leading-snug">{item.name}</p>
      <p className="text-ink-soft">{item.supplier}</p>
      <div className="mt-2.5"><OfferBadges item={item} /></div>
      <OfferDuration item={item} className="mt-2" />
      <OfferFlags item={item} />
      <div className="mt-3"><OfferLink item={item} what={part} /></div>
    </div>
  )
}

export function BestCombinationCard({ best }: { best: BestCombination }) {
  const same = best.electricity.supplier.trim().toLowerCase() === best.gas.supplier.trim().toLowerCase()
  return (
    <section
      aria-labelledby="h-best"
      className="relative overflow-hidden rounded-2xl border-2 border-forest bg-forest-soft p-5 shadow-[0_18px_40px_-24px_rgb(29_90_68/0.6)] sm:p-7"
    >
      <div aria-hidden="true" className="pointer-events-none absolute -right-16 -top-16 size-56 rounded-full bg-forest/10" />
      <div className="relative flex flex-wrap items-end justify-between gap-x-8 gap-y-3">
        <div className="min-w-0">
          <p className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-forest-dark">
            <TrophyIcon size={18} />
            <span id="h-best">Migliore combinazione</span>
          </p>
          <p className="mt-2 max-w-xl leading-relaxed text-ink-soft">
            L'offerta luce più economica e l'offerta gas più economica, anche di fornitori diversi.{' '}
            {same ? 'Qui sono dello stesso fornitore.' : 'Qui sono di due fornitori diversi, quindi servono due contratti.'}
          </p>
        </div>
        <div className="sm:text-right">
          <p className="font-display text-4xl font-semibold tabular sm:text-5xl">{formatEur(best.total_eur)}</p>
          <p className="mt-1 text-sm text-ink-soft">totale nei prossimi 12 mesi, IVA esclusa</p>
          <p className="text-sm tabular text-ink-soft">
            luce {formatEur(best.electricity.cost_eur)} + gas {formatEur(best.gas.cost_eur)}
          </p>
        </div>
      </div>
      <div className="relative mt-5 grid gap-4 md:grid-cols-2">
        <PartPanel part="luce" item={best.electricity} />
        <PartPanel part="gas" item={best.gas} />
      </div>
    </section>
  )
}

/* ── Elenchi di coppie (un solo fornitore, offerte congiunte) ───────── */

export interface PairRow {
  key: string
  rank: number
  /** Nome da mostrare: il fornitore, oppure i due fornitori se sono diversi. */
  supplier: string
  /** True quando luce e gas sono di fornitori diversi: allora ogni offerta mostra il suo fornitore. */
  mixed: boolean
  electricity: ResultItem
  gas: GasResultItem
  total: number
  delta: number
}

export const rowsFromSingle = (items: SingleSupplierItem[]): PairRow[] =>
  items.map((i) => ({
    key: `s-${i.supplier_vat ?? i.supplier}`,
    rank: i.rank,
    supplier: i.supplier,
    mixed: false,
    electricity: i.electricity,
    gas: i.gas,
    total: i.total_eur,
    delta: i.delta_vs_best_combination_eur,
  }))

export const rowsFromLinked = (items: LinkedDualItem[]): PairRow[] =>
  items.map((i) => ({
    key: `l-${i.electricity.offer_id}-${i.gas.offer_id}`,
    rank: i.rank,
    supplier:
      i.electricity.supplier === i.gas.supplier ? i.electricity.supplier : `${i.electricity.supplier} · ${i.gas.supplier}`,
    mixed: i.electricity.supplier !== i.gas.supplier,
    electricity: i.electricity,
    gas: i.gas,
    total: i.total_eur,
    delta: i.delta_vs_best_combination_eur,
  }))

function PairDetails({ row, id }: { row: PairRow; id: string }) {
  return (
    <div id={id} className="grid gap-8 xl:grid-cols-2">
      <div>
        <h4 className="mb-2 font-display text-lg font-semibold">Luce: {row.electricity.name}</h4>
        <OfferDetails item={row.electricity} id={`${id}-e`} />
      </div>
      <div>
        <h4 className="mb-2 font-display text-lg font-semibold">Gas: {row.gas.name}</h4>
        <OfferDetails item={row.gas} id={`${id}-g`} />
      </div>
    </div>
  )
}

function PartCell({ item, part, showSupplier }: { item: ResultItem | GasResultItem; part: Part; showSupplier: boolean }) {
  return (
    <>
      <p className="font-semibold leading-snug">{item.name}</p>
      {showSupplier && <p className="text-sm text-ink-soft">{item.supplier}</p>}
      <div className="mt-1.5"><OfferBadges item={item} /></div>
      <p className="mt-1.5 text-sm tabular">
        <span className="font-semibold">{formatEur(item.cost_eur)}</span>
        <span className="text-ink-soft"> in 12 mesi</span>
      </p>
      <div className="mt-1.5"><OfferLink item={item} what={part} className="text-sm" /></div>
    </>
  )
}

export function PairList({ rows, total }: { rows: PairRow[]; total?: number }) {
  const wide = useIsWide()
  const [open, setOpen] = useState<Set<string>>(new Set())
  const toggle = (k: string) =>
    setOpen((s) => {
      const n = new Set(s)
      if (n.has(k)) n.delete(k)
      else n.add(k)
      return n
    })

  if (wide) {
    return (
      <div className="overflow-hidden rounded-2xl border border-line bg-card">
        <table className="w-full border-collapse text-left">
          <caption className="sr-only">
            Coppie di offerte luce e gas, ordinate per totale stimato nei prossimi 12 mesi, dalla più economica. IVA esclusa.
          </caption>
          <thead>
            <tr className="border-b border-line bg-paper text-xs uppercase tracking-wide text-ink-soft">
              <th scope="col" className="w-20 px-4 py-3 font-semibold">Pos.</th>
              <th scope="col" className="px-3 py-3 font-semibold">Fornitore</th>
              <th scope="col" className="px-3 py-3 font-semibold">Offerta luce</th>
              <th scope="col" className="px-3 py-3 font-semibold">Offerta gas</th>
              <th scope="col" className="px-3 py-3 text-right font-semibold">
                Totale
                <span className="block text-[0.7rem] font-normal normal-case tracking-normal">nei prossimi 12 mesi</span>
              </th>
              <th scope="col" className="px-3 py-3 text-right font-semibold"><span className="sr-only">Dettagli</span></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const isOpen = open.has(r.key)
              const detailId = `pair-detail-${r.key}`
              return (
                <Fragment key={r.key}>
                  <tr className={`align-top border-b border-line/70 ${isOpen ? 'bg-paper/70' : 'hover:bg-paper/50'}`}>
                    <td className="px-4 py-4 font-display text-lg font-semibold tabular text-ink-soft">
                      {r.rank}
                      {total ? <span className="block font-sans text-[0.7rem] font-normal">di {total}</span> : null}
                    </td>
                    <td className="max-w-[12rem] px-3 py-4 font-semibold leading-snug">{r.supplier}</td>
                    <td className="max-w-[16rem] px-3 py-4"><PartCell item={r.electricity} part="luce" showSupplier={r.mixed} /></td>
                    <td className="max-w-[16rem] px-3 py-4"><PartCell item={r.gas} part="gas" showSupplier={r.mixed} /></td>
                    <td className="px-3 py-4 text-right">
                      <span className="font-display text-xl font-semibold tabular">{formatEur(r.total)}</span>
                      <span className={`mt-1 block max-w-[11rem] text-xs leading-snug tabular ml-auto ${deltaTone(r.delta)}`}>
                        {deltaPhrase(r.delta)}
                      </span>
                    </td>
                    <td className="px-3 py-4 text-right">
                      <button
                        type="button"
                        aria-expanded={isOpen}
                        aria-controls={detailId}
                        onClick={() => toggle(r.key)}
                        className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-sm font-medium text-forest hover:bg-forest-soft"
                      >
                        {isOpen ? 'Nascondi' : 'Dettagli'}
                        <ChevronDownIcon size={16} className={`transition-transform ${isOpen ? 'rotate-180' : ''}`} />
                        <span className="sr-only"> di {r.supplier}</span>
                      </button>
                    </td>
                  </tr>
                  {isOpen && (
                    <tr className="border-b border-line/70 bg-paper/70">
                      <td />
                      <td colSpan={5} className="px-3 pb-6 pt-1">
                        <PairDetails row={r} id={detailId} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>
    )
  }

  return (
    <ol className="space-y-3">
      {rows.map((r) => {
        const isOpen = open.has(r.key)
        const detailId = `pair-detail-${r.key}`
        return (
          <li key={r.key} className="rounded-2xl border border-line bg-card p-4">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-xs font-semibold uppercase tracking-wide text-ink-soft">
                  Posizione {r.rank}{total ? ` di ${total}` : ''}
                </p>
                <p className="mt-0.5 font-semibold leading-snug">{r.supplier}</p>
              </div>
              <div className="shrink-0 text-right">
                <p className="font-display text-xl font-semibold tabular">{formatEur(r.total)}</p>
                <p className="text-xs text-ink-soft">totale in 12 mesi</p>
              </div>
            </div>
            <p className={`mt-1 text-sm tabular ${deltaTone(r.delta)}`}>{deltaPhrase(r.delta)}</p>

            <div className="mt-3 grid gap-3 border-t border-dashed border-line pt-3">
              {(['luce', 'gas'] as const).map((part) => {
                const it = part === 'luce' ? r.electricity : r.gas
                return (
                  <div key={part} className="rounded-xl bg-paper px-3.5 py-3">
                    <p className="text-xs font-semibold uppercase tracking-wide text-forest-dark">
                      {part === 'luce' ? 'Offerta luce' : 'Offerta gas'}
                    </p>
                    <p className="mt-0.5 font-semibold leading-snug">{it.name}</p>
                    {r.mixed && <p className="text-sm text-ink-soft">{it.supplier}</p>}
                    <div className="mt-1.5"><OfferBadges item={it} /></div>
                    <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                      <p className="text-sm tabular">
                        <span className="font-semibold">{formatEur(it.cost_eur)}</span>
                        <span className="text-ink-soft"> in 12 mesi</span>
                      </p>
                      <OfferLink item={it} what={part} className="text-sm" />
                    </div>
                  </div>
                )
              })}
            </div>

            <button
              type="button"
              aria-expanded={isOpen}
              aria-controls={detailId}
              onClick={() => toggle(r.key)}
              className="mt-3 inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-sm font-medium text-forest hover:bg-forest-soft"
            >
              {isOpen ? 'Nascondi i dettagli' : 'Vedi i dettagli'}
              <ChevronDownIcon size={16} className={`transition-transform ${isOpen ? 'rotate-180' : ''}`} />
              <span className="sr-only"> di {r.supplier}</span>
            </button>
            {isOpen && (
              <div className="mt-3 border-t border-line pt-4">
                <PairDetails row={r} id={detailId} />
              </div>
            )}
          </li>
        )
      })}
    </ol>
  )
}
