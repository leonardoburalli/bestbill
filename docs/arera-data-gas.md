# ARERA open data: gas offers and dual fuel

Companion to `docs/arera-data.md` (electricity). Findings from the
2026-12-11 files and the official specifications:

- **AU "Regole per il calcolo della spesa annua stimata" v4.2** (5 Oct 2026)
  — gas formulas pp. 31–43, codes pp. 46–47.
  <https://www.ilportaleofferte.it/portaleOfferte/resources/cms/documents/6bc502553cb0ea45958840b2de20078d.pdf>
- **SII "Funzionamento e Specifiche del Processo di Trasmissione Offerte
  Mercato Retail" v5.0** (15 Dec 2025) — XML tracciato and code tables.
  <https://siiportale.acquirenteunico.it/documents/11387888/11426817/Funzionamento+e+Specifiche+del+Processo+di+Trasmissione+Offerte+Mercato+Retail_v5.0.pdf>

`INFERRED` marks what the specifications don't state explicitly.

## Files

| File | Content |
|---|---|
| `offerteML/{yyyy_m}/PO_Offerte_G_MLIBERO_{yyyymmdd}.xml` | Mercato libero gas offers (~2,700, ~13.5 MB) |
| `offerte/{yyyy_m}/PO_Offerte_G_PLACET_{yyyymmdd}.csv` | PLACET gas offers (~1,250 rows, comma-separated) |
| `parametri/…/PO_Parametri_G_{yyyymmdd}.csv` | Regulated gas parameters (byte-identical to the `parametriML` file) |
| `indices.csv` (same file as electricity) | Monthly `PSV (€/Smc)`, `Psbil`, `CMEM`, `Pfor` next to PUN |

## Codes (mercato libero XML)

| Element | Value | Meaning |
|---|---|---|
| `TIPO_MERCATO` | 01 / **02** / 03 | electricity / **gas** / dual (03 never appears in the open data) |
| `OFFERTA_SINGOLA` | SI / NO | NO = sold only together with the other commodity |
| `TIPO_CLIENTE` | **01** / 02 / 03 | **domestico** / altri usi / condominio uso domestico (gas only). BestBill: 01 only |
| `TIPO_OFFERTA` | 01 / 02 | fisso / variabile |
| `TIPOLOGIA_FASCE` | 01 | gas is mono only |
| `IDX_PREZZO_ENERGIA` | 14 / 10 / 03 | PSV monthly / bimonthly / quarterly → `PSV` column (10 and 03 INFERRED to use monthly PSV) |
| | 15 / 11 / 04 | Psbil monthly / bimonthly / quarterly → `Psbil` column |
| | 07 | Pfor quarterly (no household offer) |
| | 06 | CMEM, tutela-linked only → excluded |
| MACROAREA/UM | 01/01 | fixed fee €/year (CCV) |
| | 02/04 | commercial quota €/Smc (added to every Smc) |
| | 04/04 | energy price €/Smc (fixed) or spread over the index (variable) |
| | 05/01, 01/05 | one-off |
| `ComponentiRegolate/CODICE` | 03 CCR, 04 CPR, 05 GRAD, 06 QTint, 07 QTpsv, 09 QVD fissa, 10 QVD variabile | regulated components the seller adds to its price |
| `CONSUMO_MIN/MAX` | Smc/year (INFERRED; the spec says kWh generically) | eligibility thresholds |
| `IntervalloPrezzi CONSUMO_DA/A` | Smc/year | marginal tiers (confirmed on Edison Dynamic Gas, see below) |

No network-loss factor applies to gas.

## PLACET gas CSV

Columns as electricity, but a single `p_vol` instead of bands:
`p_fix_f` (€/year) + `p_vol` (€/Smc) for fixed offers; `p_fix_v` (€/year) +
`alpha` (€/Smc spread over PSV) for variable offers. `tipo_cliente`:
domestico / non domestico / condominio.

## Regulated parameters

| Parameter | Use |
|---|---|
| `cpr`, `grad` | €/Smc, only for offers declaring codes 04 / 05 |
| `qvd_f_d`, `qvd_v_d` | €/year and €/Smc (domestic), only for codes 09 / 10 |
| `qt` | €/Smc transport; codes 06/07 add **nothing** to the vendita line (verified: it is billed in the network line only) |
| CCR (`ccr_gj_*`) | **missing from the file**; derived from the Portale as 0.02516 €/Smc (Dec 2026, see below) |
| `tau1_*`, `tau3_*`, `st_*`, `vr_*`, `rs`, `ug*`, `gs`, `re`, `iva_*` | network, system charges and taxes: identical for every seller, excluded |

No PCS or coefficient C conversion is needed: prices and parameters are
already €/Smc (verified, see below).

## Dual fuel

A dual offer is two offers, one in each file, with `OFFERTA_SINGOLA=NO`
(usually) and an `OffertaDual` block listing the other part's code
(`OFFERTE_CONGIUNTE_EE` in the gas file, `OFFERTE_CONGIUNTE_GAS` in the
electricity file). In the 2026-12-11 data only **4** pairs are linked, and
only one in both directions (Start Gas `026658GSVML01XX0000000STARTGAS26` +
Start Luce `026658ESVML01XX000000STARTLUCE26`). About 38 gas and 35
electricity "NO" offers point to nothing; per the SII spec they are
probably not shown on the Portale. PLACET has no dual offers.

Discounts and fixed fees appear in each part separately (each part is its
own bill); a dual offer's cost is the sum of its parts (INFERRED, to verify).

## Verified against the Portale Offerte calculator (Milano, 1,400 Smc)

| Offer | Portale "vendita gas naturale" | BestBill formula | Result |
|---|---|---|---|
| 4G DIRETTO GAS FIX M24 CASA (`023827GSFML01XX2611W4GDD24831200`) — fixed 0.835 €/Smc, CCV 144 €/yr | 1,313.00 € | 0.835 × 1,400 + 144 = 1,313.00 € | exact |
| A2A Easy Gas (`000294GSVML01XXA2AEasyG261134705`) — PSV + 0, CCV 150 €/yr | 1,387.76 € | 150 + PSV part | PSV part = **1,237.76 € (0.8841 €/Smc)** |
| ON LINE PLUS GAS V2 (`044848GSVML02XX0000ONLINEPLUSGAS`) — PSV + 0.11, CCV 102 €/yr, regulated 03 CCR + 06 QTint + 07 QTpsv | 1,528.98 € | 102 + 154 + 1,237.76 = 1,493.76 € + regulated | regulated components add **35.22 € (0.02516 €/Smc)**; full QT (0.105 €/Smc) is **not** added |
| NO SPREAD GAS VAR (`014629GSVML01XXGNSPUDVAR2610SAGN`) — PSV + 0, 228 €/yr, regulated 03 CCR only | 1,500.98 € | 228 + 1,237.76 = 1,465.76 € + CCR | **CCR = 35.22 € (0.02516 €/Smc)**: the whole regulated amount of ON LINE PLUS, so QTint/QTpsv (06/07) add nothing to the vendita line |
| ECOSPARK GAS (`000328GSVML01XX00000000000OP2030`) — PSV + 0.089, CCV 144 €/yr, regulated 06 QTint + 07 QTpsv only | 1,506.36 € | 144 + 124.60 + 1,237.76 = 1,506.36 € | exact: **QT adds nothing** (direct confirmation) |
| Edison Dynamic Gas (`000190GSVML13XXLGSPGX001X14XXXX5`) — PSV + 0.055 (0–700) / 0.11 (>700), 99 €/yr | 1,449.18 € | 99 + 38.50 + 77.00 + 1,237.76 = 1,452.26 € | marginal tiers confirmed (flat would give 1,490.76); **3.08 € gap open** |

The Portale prices variable offers with **forward** PSV quotes weighted by
a climate profile (≈0.884 €/Smc for this case), which the open data doesn't
publish. BestBill uses the historical PSV of the user's period (and
scenarios), as it does with PUN; this shifts every PSV offer by the same
amount and doesn't change their order.

Network (364.39 €), system charges (74.57 €) and taxes (224.68 €) were
identical across the offers checked, confirming they can be excluded.

## Catalogue (schema_version 4, phase 2)

`bestbill catalog fetch` downloads the gas files with the electricity ones
(same retry / D-1…D-3 fallback): `PO_Offerte_G_PLACET`, `PO_Offerte_G_MLIBERO`,
`PO_Parametri_G` and `PO_Parametri_Mercato_Libero_G` (identical today).
`catalog build` takes `--placet-gas --mlibero-gas --params-gas
[--params-ml-gas]`, all together or none.

- `offers.commodity` (`electricity` | `gas`, indexed) and `excluded.commodity`.
  Gas offers reuse the electricity fields **per Smc**: `energy_price_eur_kwh`,
  `spread_eur_kwh` and tiers are €/Smc (band `mono`), `per_kwh_extras_eur` is
  the commercial quota 02/04, `consumption_min_kwh/max_kwh` and discount
  bounds are annual Smc. `index` is `psv` | `psbil` for variable offers
  (`pun` for electricity); `regulated_components` lists the declared
  `ComponentiRegolate` codes; `CONSUMO_MAX=0` means no upper limit.
- A tiered component's extra untiered interval duplicating a tier is
  dropped (Edison Dynamic Gas; verified against the Portale), and whole-Smc
  tier boundaries (`0-700`, `701-`) are treated as contiguous.
- `indices(month, name, value)` holds the `psv` and `psbil` series; `pun`
  stays in its own table. `parameters` sources: `gas_mlibero`, `gas_placet`
  (`cpr`, `grad`, `qvd_f_d`, `qvd_v_d` only) and `gas_manual`
  (`ccr_eur_smc`, from `src/bestbill/data/gas_manual_parameters.json`, with
  its source and `as_of`; the build warns, in the log and
  `manifest.warnings`, if it is older than 90 days at the snapshot date).
- Dual fuel: `single_fuel` (False for `OFFERTA_SINGOLA=NO`) and
  `dual_partner_ids` (resolved `OffertaDual` references, both directions).
  An `OFFERTA_SINGOLA=NO` offer (either commodity) is imported only if linked
  to an imported offer of the other commodity; otherwise it is excluded with
  "offerta solo congiunta senza offerta collegata". References to offers not
  imported are dropped.
- The manifest lists the gas source files, counts by commodity
  (`counts.by_commodity`; `counts.by_source` stays electricity-only), dual
  pairs, the regulated-component combinations and the manual parameters.
- `CatalogStore` readers default to electricity; pass `commodity=Commodity.GAS`
  (or `None` for all). `/api/catalog/meta` counts remain electricity-only
  until the API phase. schema_version 3 catalogues load as electricity.
