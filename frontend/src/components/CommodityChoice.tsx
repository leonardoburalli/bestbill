import { useId } from 'react'
import type { ReactNode } from 'react'
import { BoltIcon, CheckIcon, FlameIcon } from './icons'
import type { Mode } from './formState'

const OPTIONS: { value: Mode; label: string; hint: string; icon: ReactNode }[] = [
  { value: 'electricity', label: 'Luce', hint: 'Offerte di energia elettrica', icon: <BoltIcon size={26} /> },
  { value: 'gas', label: 'Gas', hint: 'Offerte di gas naturale', icon: <FlameIcon size={26} /> },
  {
    value: 'dual',
    label: 'Luce e gas insieme',
    hint: 'Anche con un solo fornitore per tutti e due',
    icon: (
      <span className="flex items-center">
        <BoltIcon size={24} />
        <FlameIcon size={24} className="-ml-1" />
      </span>
    ),
  },
]

/** Primo passo: cosa vuoi confrontare. Veri radio button, quindi si usa anche con la tastiera. */
export default function CommodityChoice({
  mode,
  onChange,
  gasDisabled,
}: {
  mode: Mode
  onChange: (m: Mode) => void
  /** Il catalogo non ha offerte gas: Gas e Luce e gas insieme non si possono scegliere. */
  gasDisabled: boolean
}) {
  const reasonId = useId()
  return (
    <fieldset>
      <legend className="font-display text-2xl font-semibold tracking-tight text-ink">Cosa vuoi confrontare?</legend>
      <div className="mt-4 grid gap-3 sm:grid-cols-3">
        {OPTIONS.map((o) => {
          const disabled = gasDisabled && o.value !== 'electricity'
          const selected = mode === o.value
          return (
            <label
              key={o.value}
              className={`relative flex items-start gap-3 rounded-2xl border-2 px-4 py-4 transition-colors has-[:focus-visible]:outline has-[:focus-visible]:outline-[3px] has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-focus ${
                disabled
                  ? 'cursor-not-allowed border-line bg-paper-deep/50 text-ink-soft'
                  : selected
                    ? 'cursor-pointer border-forest bg-forest-soft shadow-[0_10px_24px_-18px_rgb(29_90_68/0.7)]'
                    : 'cursor-pointer border-line bg-card hover:border-field hover:bg-paper'
              }`}
            >
              <input
                type="radio"
                name="commodity"
                value={o.value}
                checked={selected}
                disabled={disabled}
                onChange={() => onChange(o.value)}
                aria-describedby={disabled ? reasonId : undefined}
                className="peer sr-only"
              />
              <span className={`mt-0.5 shrink-0 ${selected && !disabled ? 'text-forest' : 'text-ink-soft'}`}>{o.icon}</span>
              <span className="min-w-0 flex-1 pr-4">
                <span className="block text-lg font-semibold leading-tight text-ink">{o.label}</span>
                <span className="mt-0.5 block text-sm leading-snug text-ink-soft">{o.hint}</span>
              </span>
              {selected && !disabled && (
                <span className="absolute right-3 top-3 grid size-5 place-items-center rounded-full bg-forest text-white" aria-hidden="true">
                  <CheckIcon size={13} />
                </span>
              )}
            </label>
          )
        })}
      </div>
      {gasDisabled && (
        <p id={reasonId} className="mt-2 text-sm text-ink-soft">
          Gas e «Luce e gas insieme» non sono disponibili ora: il catalogo delle offerte gas non è ancora stato caricato.
        </p>
      )}
    </fieldset>
  )
}
