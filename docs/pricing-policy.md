# Pricing policy v1 (decided 2026-09-28; source: Regole calcolo spesa annua stimata v4.0)

Scope: commodity / retailer-dependent costs only, before VAT. Never include network, system charges, excise or VAT.

## Energy
- Fixed offers (PLACET and mercato libero): Σ_band price_b × kWh_b. NO losses (published prices already include them).
- Mercato libero variable, IDX 12 or 01 (both treated as monthly PUN): Σ_months Σ_bands [PUN_m × 1.10 + spread_b] × kWh. Losses apply to the INDEX ONLY (§3.3.1.5).
- PLACET variable: Σ 1.10 × (PUN_m + α) × kWh (§3.1.1.3).
- Other IDX codes (08, 05, …) → exclude and count. TIPOLOGIA_FASCE 07 → exclude and count.
- Monthly single-rate PUN is applied to every band (the band-specific index isn't available). Documented as an assumption.

## Maggior Tutela (user decision: exclude)
Maggior Tutela is closed to new customers, so any offer referencing it is excluded with reason "riferita a Maggior Tutela":
- IDX_PREZZO_ENERGIA 05 (PE Maggior Tutela)
- TIPO_DISPACCIAMENTO 02 (PD_MT) or 10 (capacity MT)
- Sconto TIPOLOGIA 04 (discount on Maggior Tutela)
- also skip MT-only parameters (e.g. cpty_mrkt_mt).

## Other supplier components (ComponenteImpresa)
- MACROAREA 01, UM 01 (€/year) → fixed fee. UM 05 (€) → one-off, added to the 12-month total.
- MACROAREA 02, UM 03 → €/kWh on total kWh (no losses).
- MACROAREA 04, UM 03 → energy price or spread per band. UM 02 → €/kW/year × committed power (default 3 kW).
- MACROAREA 05, UM 05 → one-off, added.
- MACROAREA 06, UM 01 → €/year. UM 03 → €/kWh (no losses).
- Any other combination → exclude and count.
- ComponentiRegolate (CRPPE/CRPCV) → ignore.

## Dispatching (per offer; values from PO_Parametri_Mercato_Libero_E_{date}.csv for mercato libero, PO_Parametri_E_{date}.csv for PLACET; VERIFIED §3.1.3, §3.3.3)
Codes declared by one offer are additive (no overlap by construction). Unit €/kWh × total kWh unless noted.
| code | formula | losses ×1.10 |
|---|---|---|
| 14 | cdispd (bundles 01 + 09; never combined with them) | no |
| 01 | Cdisp = msd+modeol+uniess+terna+capprod+interr | yes |
| 03/04/05/06/07/08 | msd / modeol / uniess / terna / capprod / interr | yes |
| 09 | mean(cpty_mrkt_1, cpty_mrkt_2, cpty_mrkt_3), applied to all 12 months (flag "approximate: current quarter") | no |
| 13 | dispbt_d, €/year fixed | no |
| 99 | VALORE_DISP from the XML | no |
| 11 / 12 | rst / rstg (non-domestic only; if they appear on a domestic offer, exclude) | no |
| 02 / 10 | Maggior Tutela → exclude the offer | – |
| missing parameter or unknown code | exclude with a reason | – |
- Ignore csed and cpstgd (Servizio a Tutele Graduali only).
- PLACET domestic (fixed and variable): dispbt_d €/year + cdispd × kWh, no losses.
- Sanity invariant, logged in the manifest: Cdisp + mean(cpty_mrkt_1..3) ≈ cdispd (±1e-6); warn if not.

## Discounts
- Include only CONDIZIONE_APPLICAZIONE 00 with VALIDITA 01 or 02.
- IVA_SCONTO 01: subtract the nominal amount. IVA_SCONTO 02: subtract nominal ÷ 1.10 (flat 10% household VAT).
- TIPOLOGIA 01 (UM 01 €/year or UM 05 €): fixed amount. TIPOLOGIA 03 (UM 03 €/kWh): × kWh. UM 06 (%): applied to the energy base (fixed: Σ MACROAREA 04 energy; variable: PUN×1.10 + spread).
- Conditional discounts: kept for display only, with their description.
- **Consumption-tiered €/kWh discounts** (PrezziSconto VALIDO_DA/VALIDO_FINO,
  observed on the real "ATENA SECONDA CASA LUCE" offer and others): the
  discount only applies to the annual kWh inside `[VALIDO_DA, VALIDO_FINO)`,
  not the whole annual consumption (bug fixed 2026-09-28 -- see
  `docs/arera-data.md` "Consumption-tiered prices and discounts"). Multiple
  PrezziSconto tiers on the same Sconto are additive over their ranges.
- **Month-limited €/kWh discounts** (Sconto/PeriodoValidita/DURATA, only
  ever observed on €/kWh discounts): apply only to the kWh consumed in the
  first `DURATA` months of the 12-month estimate (capped at 12). Any other
  PeriodoValidita form (VALIDO_FINO, MESE_VALIDITA) on a discount that
  would otherwise be priced excludes the whole offer (ambiguous mapping
  onto the rolling 12-month window).
- Sconto/CODICE_COMPONENTE_FASCIA (per-band discount targeting) isn't
  implemented; a priced Sconto carrying it excludes the whole offer.

## Bonuses paid in instalments
Some bonuses are declared by ARERA as one-off (`UNITA_MISURA 05`, `VALIDITA 02`,
no `DURATA`) while the description says they are paid in instalments over the
whole contract (e.g. Agesp "Mia Fissa 36": 150 € = "4,17 euro/mese per un
totale di 36 mesi"). Crediting the full total to the 12-month estimate overstates
the saving.
- Importer (`policy.parse_instalments` / `resolve_instalments`): for
  unconditional, priced `eur_one_off` and `eur_year` discounts, the Italian
  description is parsed for explicit plans: "X euro/mese (per un totale di|per)
  N mesi", "bonus mensile di X € per (i primi) N mesi", "in quote mensili da X €
  per (i primi) N mesi", "in N rate mensili da X €", "suddiviso in N bonus da X €"
  **only with an explicit cadence** (mensile/annuale/ogni N mesi).
- Conservative: no plan is stored unless it runs past 12 months and
  `instalment × count` matches the declared total (within max(1 €, 3 %)).
  Anything ambiguous ("entro sei mesi", "12% per i primi 6 mesi", "suddiviso in
  3 bonus" with no cadence) is NOT spread.
- Stored on `Discount`: `instalment_months` (total), `instalment_amount_eur`
  (same VAT treatment as `amount`), `instalment_every_months` (default 1);
  `amount` stays the declared total. Old catalogues without these keys load.
- Calculator: instalment `k` is paid at month `k × every`, so
  `12 // every` instalments fall in the first 12 months; the estimate credits
  `min(n × instalment_amount, declared total)` (Mia Fissa 36: 12 × 4,17 =
  50,04 €). `eur_year`, percent and €/kWh logic is unchanged otherwise.
- API: `applied_discounts` on each result lists the unconditional discounts
  counted in `breakdown.discounts` (`amount_in_estimate_eur`,
  `declared_amount_eur`, `unit`, instalment fields); the amounts sum to it.
- `bestbill catalog build` also writes `discount-review.csv` (local only, never
  published) listing every unconditional fixed-€ discount on offers longer than
  12 months or with instalment info, for manual review.

## After-discount energy price (display field)
`energy_price_after_discounts_eur_kwh` = listed `energy_price_eur_kwh` minus the
per-kWh value of the **unconditional, priced** discounts that act on the energy
price: percent (UM 06) and €/kWh (UM 03). Values come from
`policy.discount_annual_value_eur` (bands, `DURATA` proration over the 12
months), so it matches the cost calculation. Fixed €/year, one-off and
conditional discounts are excluded (not a unit price). Percent base = the
listed energy amount; for variable offers that is the **spread only** (never
the PUN, even though the calculator's percent base includes PUN×1.10).
Clamped at 0. `energy_discount_pct` = (1 − after/listed)×100, 1 decimal, null
when after ≥ listed.

## Ranking within filters, search and pagination
`/api/compare`: `rank` is the 1-based position in the *filtered* list
(price_type/source/duration filters) and `delta_vs_best_eur` is the cost minus
the first filtered offer's cost. `search` (case- and accent-insensitive
substring on supplier or offer name) is applied afterwards and never changes
rank/delta; `total_matching` ignores it, `search_matching` counts the hits.
`offset`/`top_n` page over the filtered list (or the search hits, in rank order).

## Offer duration

Each offer exposes `duration_months` (months the economic conditions are
guaranteed) and `duration_open_ended`. Duration is informational: it never
affects the cost.

- Mercato libero: `DettaglioOfferta/DURATA`. `-1` and `99` are open-ended
  (`OPEN_ENDED_DURATA` in `arera/policy.py`; **pending confirmation against
  ARERA spec**). Missing/invalid values are unknown (`null` + `false`).
- PLACET: no column; ARERA regulation fixes PLACET conditions at 12 months.
- Filter `min_duration_months` keeps offers with `duration_months >= value`;
  open-ended and unknown offers are excluded.
- Old catalogues without these keys still load (unknown), so no schema bump.

## Consumption-tiered component prices (ComponenteImpresa CONSUMO_DA/CONSUMO_A)
- The price applies to the portion of the offer's own band annual
  consumption inside `[CONSUMO_DA, CONSUMO_A]`, additive/marginal like a
  tax bracket (confirmed by the 000190* sample offer's own description);
  *inferred*, see `docs/arera-data.md`.
- Only supported on MACROAREA 04/06 (energy price for fixed offers,
  spread for variable offers); MACROAREA 02 (per-kWh extras, not banded in
  the model) and any fixed/power/one-off fee with CONSUMO_DA/CONSUMO_A
  excludes the offer with "prezzi a scaglioni non supportati" rather than
  guess.
- Overlapping/inconsistent tier rows also exclude the offer with the same
  reason.

## Guardrail: unhandled price-affecting elements
Any child element inside IntervalloPrezzi, PrezziSconto or a *priced*
Sconto that isn't in this document's known list excludes the whole offer
with reason "elemento di prezzo non gestito: <path>/<TAG>" -- see
`docs/arera-data.md` for the full scan of the real catalogue and which
tags this currently affects (IntervalloPrezzi/PeriodoValidita, Sconto/
CODICE_COMPONENTE_FASCIA).

## RiferimentiPrezzoEnergia/COEFFICIENTE
Only COEFFICIENTE == "1" (a no-op) is accepted; any other value, or more
than one RiferimentiPrezzoEnergia on the same offer, excludes the offer
rather than guess at combining multiple indices (verified against the
real catalogue: every domestic offer transmits COEFFICIENTE "1" with a
single index).

## Result breakdown per offer
energy, fixed fees, other €/kWh, power fee, dispatching, one-off, discounts, total. Label: "costo materia energia (IVA esclusa)".

## Break-even PUN edge cases (Phase 2, decided 2026-09-28)
A variable offer's annual cost is linear in the flat average PUN `P`:
`cost_var(P) = k*P + rest`, with `k = total_kwh * index_multiplier` always
positive when there's consumption to price (the loss multiplier is 1.0 or
`1 + LOSSES`, never zero/negative). Against the cheapest eligible fixed
offer's constant cost `C`, `cost_var(P) < C` exactly for `P < break_even =
(C - rest) / k`. Three cases, `BreakEvenStatus`:
- `cheaper_below` (normal): `break_even > 0` — cheaper below that PUN, more
  expensive above it. `break_even_pun_eur_kwh` is set.
- `never_cheaper`: `break_even <= 0` — the variable offer costs at least as
  much as the best fixed offer at every non-negative PUN, so there's no
  informative number to show; `break_even_pun_eur_kwh` is `None`.
  Observed on the real catalogue: ATENA PLACET VARIABILE (`break_even =
  -0.0155`).
- `always_cheaper`: defensive branch for `k <= 0` (unreachable in practice
  given the `total_kwh > 0` gate and the always-positive loss multiplier;
  kept so the calculator never divides by zero/a negative slope).

## Supplier name resolution (Phase 2, decided 2026-09-28)
The mercato libero XML only publishes `PIVA_UTENTE` (a VAT number); PLACET
publishes `denominazione` (a name) directly. Resolution order for a
supplier's display name, `SupplierNameSource`:
1. **arera**: the ARERA "Ricerca operatori" export (RAGIONE SOCIALE),
   matched by VAT — see `bestbill.arera.operators`.
2. **placet**: a PLACET row's own `denominazione` for the same VAT (PLACET
   offers always resolve here trivially, since it's their own dataset).
3. **domain**: the retailer's own website (`URL_SITO_VENDITORE`), domain
   only (scheme/`www.`/path stripped).
4. **vat**: last resort, `"P.IVA <vat>"`.

Only `RAGIONE SOCIALE`, `PARTITA IVA` and `SITO WEB` are read from the
ARERA export; addresses and contact details are never stored (licence and
data-minimisation decision, see PROVENANCE.md). On the real catalogue: 318
of 319 mercato libero retailers resolve via **arera**; the remaining one
(VAT `03882060712`) falls back to **domain** (`rubinoenergas.it`).

## Gas (v1.2.0, decided 2026-12-12; see docs/arera-data-gas.md)
Cost compared: "vendita gas naturale" (materia gas + commercialisation),
before VAT. Network, system charges and taxes are identical for every
seller and excluded, as for electricity.
- Households only: mercato libero `TIPO_CLIENTE` 01, PLACET `domestico`.
  Condominium (03) and altri usi (02) excluded.
- Fixed: Σ energy price × Smc + commercial quota (02/04) × Smc + fixed fees
  (01/01) + one-off + regulated components declared by the offer −
  unconditional discounts. Verified exact on 4G DIRETTO GAS FIX M24 CASA.
- Variable: as fixed, with (index + spread) per month: IDX 14/10/03 → PSV,
  15/11/04 → Psbil, from `indices.csv`, month by month over the user's
  period (historical scenario; scaled and flat scenarios as for PUN). No
  losses factor. IDX 06 (CMEM, tutela-linked) and 07 (Pfor) excluded.
- Consumption tiers (CONSUMO_DA/A) are marginal, on annual Smc (verified on
  Edison Dynamic Gas within 0.2%). CONSUMO_MIN/MAX are eligibility limits on
  annual Smc.
- Regulated components (`ComponentiRegolate`): CPR (04), GRAD (05) and QVD
  (09/10) priced from `PO_Parametri_G`. QT (06/07) adds nothing to the
  compared cost (verified: billed in the network line only). CCR (03) is
  not in the open data: priced with a manually maintained value
  (`ccr_eur_smc`, 0.02516 €/Smc derived from the Portale in Dec 2026),
  committed with its source and date, and flagged on the result as an
  estimate.
- Discounts, instalment bonuses, durations, geo limits, break-even (against
  PSV) and the after-discount price work as for electricity.
- Fixed offers carrying an IDX code are excluded as inconsistent.

## Dual fuel (v1.2.0, decided 2026-12-12)
The open data links very few dual offers (4 pairs on 2026-12-11), so the
"Luce e gas insieme" comparison shows, for the user's electricity and gas
consumption:
1. **Migliore combinazione**: cheapest single-fuel electricity offer + cheapest
   single-fuel gas offer, any suppliers.
2. **Migliore con un solo fornitore**: cheapest pair of single-fuel offers
   from the same supplier (matched by P.IVA).
3. **Offerte congiunte**: explicitly linked dual pairs (`OffertaDual`,
   either direction, both parts present and eligible); cost = sum of the two
   parts, each with its own fees and discounts. Unlinked `OFFERTA_SINGOLA=NO`
   offers stay excluded.

### Gas engine: as implemented (phase 3, `bestbill.core.gas`)
`compare_gas(offers, GasConsumptionProfile, indices, params, scenario, …)`
returns a `GasComparison` (`GasOfferResult` list, `GasAssumptions`, excluded).
Electricity `compare()` and all its models are unchanged (OpenAPI unchanged).
- **Inputs**: 12 consecutive months of Smc; `indices` = `{"psv": …, "psbil": …}`
  monthly €/Smc series (`CatalogStore.index_series`); `GasRegulatedParameters`
  (cpr, grad, qvd_f_d, qvd_v_d from `gas_mlibero`/`gas_placet`, `ccr_eur_smc`
  from `gas_manual`; `from_mapping` merges the store dicts).
- **Eligibility**: as electricity (domestic, residency, geo, validity window via
  `bestbill.clock`, CONSUMO_MIN/MAX on annual Smc; `0` = no upper limit), plus:
  non-gas offers excluded; `single_fuel=False` offers excluded ("offerta
  disponibile solo in abbinamento luce+gas") unless `include_dual_only`
  (used internally by the dual comparison). The same dual-only exclusion now
  applies to electricity `compare()` (new `include_dual_only=False` argument);
  no existing electricity offer is affected since none had `single_fuel=False`
  before phase 2. An offer declaring CCR/CPR/GRAD/QVD whose parameter is
  missing is excluded ("parametro regolato mancante: …"). A variable offer
  whose index series is empty is excluded ("PSV/Psbil non disponibile …").
- **Cost** = energy + `per_kwh_extras` (commercial quota 02/04 × Smc) + fixed
  fee + regulated components + one-off − unconditional discounts. Energy: fixed
  = price × Smc with marginal tiers on annual Smc; variable = Σ Smc_m ×
  (index_m) + spread (tiers on annual Smc). No losses.
- **Breakdown mapping** (`CostBreakdown` reused): `energy`; `fixed_fees` = €/yr
  fee; `per_kwh_extras` = commercial quota (per Smc); `power_fee` = 0;
  **`dispatching` = regulated components** (CPR, GRAD, QVD fissa/variabile, CCR:
  the gas analogue of a regulated pass-through; `regulated_components_eur`
  gives the detail by key `ccr|cpr|grad|qvd_f|qvd_v`; QT 06/07 add 0);
  `one_off`; `discounts`; `total`. Front ends should label `dispatching` as
  "componenti regolate" for gas.
- **estimated_components**: `["ccr"]` on each result declaring code 03 (and
  on `GasAssumptions.estimated_components` as the union) because CCR is a
  manual value, not open data.
- **Discounts**: percent applies to the whole energy amount of the cost (price,
  or index + spread for variable, as electricity); the *display* after-discount
  price uses the listed price/spread only. €/Smc discounts reuse the €/kWh
  logic (bands, `DURATA`); €/yr and one-off with instalments as electricity;
  €/kW-year and €/kWh units are not gas units and stay display-only.
  Conditional discounts are listed, not counted; `applied_discounts` as electricity.
- **Display fields**: `energy_price_eur_smc` (listed: price, or spread),
  `energy_price_after_discounts_eur_smc`, `energy_discount_pct`,
  `energy_price_kind` = `fixed` | `index_spread`, `index` = `psv` | `psbil`
  (`None` for fixed), `eur_per_smc_effective`.
- **Scenarios**: Historical / Scaled / Flat apply to the gas index; a Flat value
  applies to PSV and Psbil alike. Missing months are substituted like PUN
  (latest earlier month, else latest) and reported per index in
  `GasAssumptions.substituted_index_months`.
- **Statement** (Italian): "…se consumassi come in {period} e, per le offerte a
  prezzo variabile, il PSV ripetesse l'andamento di quel periodo…" (Scaled:
  "con una variazione del +N%", Flat: "restasse costante a 0,884 €/Smc");
  cost label `GAS_COST_LABEL` = "costo vendita gas (IVA esclusa)".
- **Break-even**: `break_even_index_eur_smc` + `break_even_status` (same three
  statuses and semantics as the PUN break-even) against the cheapest eligible
  fixed gas offer; k = total Smc (no losses); for a Psbil offer the number is a
  Psbil value.
- **Golden test**: `tests/test_gas_calculator.py::test_golden_portale_gas`
  (Flat scenario 0.884114 €/Smc, 1,400 Smc, Milano, today pinned to 2026-12-12).

### Dual-fuel engine: as implemented
`compare_dual(offers, electricity_profile, gas_profile, pun, indices, params,
electricity_scenario, gas_scenario, …)` takes a mixed offer list and returns a
`DualComparison`; pure, one electricity pass + one gas pass.
- `best_combination` (`DualPair`): cheapest eligible single-fuel electricity +
  cheapest eligible single-fuel gas, any suppliers (`None` if either is empty).
- `single_supplier`: per supplier (matched by `supplier_vat`; offers without
  VAT take the VAT of an offer with the same accent/case/punctuation-folded
  name, else the folded name) the cheapest single-fuel electricity + cheapest
  single-fuel gas; ranked by total.
- `linked_dual`: `dual_partner_ids` pairs (either direction, both parts eligible
  on their own; parts may be single-fuel or dual-only); total = sum of the
  parts, each with its own fees and discounts; a pair with an ineligible part is
  dropped; ranked by total.
- `delta_vs_best_combination_eur` = pair total − best combination total (negative
  if a pair beats it). The result also carries both assumptions
  (`electricity_assumptions`, `gas_assumptions`) and both excluded lists.

### API: gas and dual fuel
- `POST /api/compare/gas` mirrors `/api/compare`: ranks (`rank`,
  `delta_vs_best_eur`) are computed within the `filters`, `search` keeps those
  ranks and sets `search_matching`, pagination via `top_n`/`offset`. Items are
  `GasResultItem` (`commodity: "gas"`, `energy_price_eur_smc`,
  `eur_per_smc_effective`, `index` psv|psbil, `energy_price_kind`
  fixed|index_spread, `break_even_index_eur_smc`, `regulated_components_eur`,
  `estimated_components`, CCV in `breakdown.fixed_fees`). The `scenario` applies
  to PSV and Psbil (`flat.value` in EUR/Smc). Assumptions are `GasAssumptions`.
- `POST /api/compare/dual`: `residency` and `istat_comune` are shared;
  scenarios are per commodity. `best_combination`/`single_supplier`/
  `linked_dual` are the `compare_dual` results with the result items of both
  commodities; `single_supplier` is paginated (`top_n`, `offset`) and `search`
  matches the supplier name (ranks unchanged); `linked_dual` is capped at
  `top_n`. v1 has no per-commodity filters.
- Gas data come from the catalogue (offers, PSV/Psbil, CPR/GRAD/QVD, and the
  manual CCR in `gas_manual`, flagged `stale` after 90 days). A schema-3
  catalogue has none: the gas endpoints answer 503.
- Backward compatibility: electricity requests/responses are unchanged;
  `/api/health` adds `gas_loaded` and `/api/offers` adds `commodity`,
  `single_fuel`, `dual_partner_ids` to items only when `commodity` is passed.
