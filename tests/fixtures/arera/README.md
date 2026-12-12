# ARERA fixtures

Trimmed samples from the ARERA *Portale Offerte* open data (`e_placet.csv`,
`e_ml.xml`, indices CSV), downloaded 2026-09-28, used by the parser and
catalogue tests in `tests/test_arera_*.py` and `tests/test_catalog_*.py`.

- `placet.csv`: 20 rows from `PO_Offerte_E_PLACET_*.csv` (mono and F1/F23,
  fixed and variable, domestic and non-domestic, one geo-restricted row).
- `mlibero.xml`: 13 `<offerta>` elements from `PO_Offerte_E_MLIBERO_*.xml`,
  covering mono/F1F2F3/F1F23, fixed/variable, with/without `Sconto`
  (conditional and unconditional), with/without `ZoneOfferta` (regione,
  provincia, comune), domestic and non-domestic, dual-fuel
  (`OFFERTA_SINGOLA=NO`), and unsupported `IDX_PREZZO_ENERGIA` /
  `TIPOLOGIA_FASCE` codes.
- `indices.csv`: the full historical PUN, PSV and Psbil monthly series
  (small, kept whole).

Gas, from the 2026-12-11 files (`PO_Offerte_G_MLIBERO`, `PO_Offerte_G_PLACET`,
`PO_Parametri_G`) and the electricity side of the dual pairs:

- `gas_mlibero.xml`: ~50 `<offerta>` elements: the 6 golden Portale offers
  (`tests/fixtures/golden/gas_portale.yaml`), one offer per
  `ComponentiRegolate` combination, PSV (IDX 14/10/03) and Psbil (IDX 15),
  tiered offers (supported and unsupported), geo-restricted offers,
  business (`TIPO_CLIENTE=02`) and condominium (`03`) offers, CMEM
  (tutela), fixed-with-IDX, `Dispacciamento`, `PeriodoValidita`, €/Smc,
  percent and one-off discounts, consumption limits, the Start Gas
  (`OFFERTA_SINGOLA=SI`) and `COSTIFISSIDUAL24D` / `MYHOMESTARTGASNEW`
  `OFFERTA_SINGOLA=NO` offers with their `OffertaDual` references, and unlinked
  `NO` offers.
- `dual_e_mlibero.xml`: the electricity counterparts (Start Luce,
  `COSTIFISSIDUAL24D`, `MYHOMESTARTEE0NEW`, and a business offer), kept apart
  from `mlibero.xml` so the electricity expectations don't change; builds
  take it through `extra_mlibero_paths`.
- `gas_placet.csv`: 13 rows (fixed/variable, domestic, non-domestic,
  condominium, geo-restricted, a duplicated `cod_offerta`).
- `gas_params.csv`: the regulated parameters plus a few network/tax rows that
  the importer ignores.

Gas fixtures are dated around 2026-12-12 (`GAS_FIXTURE_TODAY` in
`tests/conftest.py`); importer tests don't depend on offer validity.

## Licence

Dati elaborati a partire dagli Open Data pubblicati su "Portale Offerte"
(www.ilportaleofferte.it), gestito da Acquirente Unico S.p.A. su
disposizioni di ARERA. Licenza CC-BY 4.0.

See `docs/arera-data.md` and `PROVENANCE.md` for the full source, licence
and attribution details.
