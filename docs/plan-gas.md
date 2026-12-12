# BestBill — Gas + dual-fuel plan (v1.2.0)

Decisions (user, 2026-12-12):
- Add gas offers; same analysis as electricity.
- Dual-fuel ("Luce + Gas") offers included, chosen as an option at the start: **Luce / Gas / Luce + Gas**.
- Households only (gas TIPO_CLIENTE 01; verify code meaning).
- Gas consumption: manual input only for now (12 months of Smc; paste 12 values; sample household). No Portale Consumi gas import yet.

## Product behaviour
- Step 1 starts with "Cosa vuoi confrontare?": Luce / Gas / Luce e gas insieme.
  - Luce: as today.
  - Gas: 12 months of Smc (no bands, no power), residency, comune (geo limits), PSV scenarios.
  - Luce e gas: both inputs (electricity as today + gas Smc). Results rank, by combined 12-month cost:
    - dual-fuel offers (one supplier, joint contract: electricity part + gas part + dual-only discounts), and
    - a benchmark row/box "Migliore combinazione di offerte separate" (best single-fuel electricity + best single-fuel gas, possibly different suppliers), so users see whether bundling is worth it.
- Same features for gas as electricity: CCV/€-year, energy price after discounts ("PSV + 0,05 €/Smc" or "0,45 €/Smc"), all-in €/Smc, duration, "Sconti inclusi", break-even PSV, filters, search, load more, CSV.

## Phases (one PR each)
1. Data rules (docs + fixtures, no runtime change): docs/arera-data-gas.md, pricing-policy gas + dual sections, trimmed fixtures, golden expected values.
2. Importer + catalogue: commodity field, gas PLACET/ML parsing, dual pairing, schema_version bump, old catalogues load as electricity.
3. Engine: gas calculator (PSV), dual totals, scenarios, break-even PSV, separate-combo benchmark.
4. API: commodity in compare/offers/sample/meta (default electricity, backward compatible).
5. Front end: commodity choice, Smc inputs, dual view.
6. Release v1.2.0, catalogue rebuild, memory check on Render free plan.
