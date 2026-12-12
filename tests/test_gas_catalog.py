"""Gas in the catalogue: build, dual linking, store, schema compatibility."""

from __future__ import annotations

import json
import logging
import pathlib
import shutil
import sqlite3
from datetime import date

import pytest
from conftest import GAS_FIXTURE_TODAY

from bestbill.arera import policy
from bestbill.arera.gas_manual import (
    GasManualParameters,
    load_gas_manual_parameters,
    parse_gas_manual_parameters,
)
from bestbill.catalog.build import _link_dual, build_catalog
from bestbill.catalog.store import CatalogStore
from bestbill.catalog.validate import validate_catalog_dir
from bestbill.core.models import (
    BandStructure,
    Commodity,
    Offer,
    OfferSource,
    PriceType,
)

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "arera"

START_GAS = "026658GSVML01XX0000000STARTGAS26"
START_LUCE = "026658ESVML01XX000000STARTLUCE26"
COSTI_G = "000852DSVML02XXCOSTIFISSIDUAL24D"
COSTI_E = "000852DSVFL02XXCOSTIFISSIDUAL24D"
MYHOME_G = "036868DSVML01XXMYHOMESTARTGASNEW"
MYHOME_E = "036868DSVFL01XXMYHOMESTARTEE0NEW"


def _gas_build_kwargs(out, **overrides):
    kwargs = {
        "placet_path": FIXTURES / "placet.csv",
        "mlibero_path": FIXTURES / "mlibero.xml",
        "indices_path": FIXTURES / "indices.csv",
        "params_ml_path": FIXTURES / "params_ml.csv",
        "params_e_path": FIXTURES / "params_e.csv",
        "placet_gas_path": FIXTURES / "gas_placet.csv",
        "mlibero_gas_path": FIXTURES / "gas_mlibero.xml",
        "params_gas_path": FIXTURES / "gas_params.csv",
        "extra_mlibero_paths": [FIXTURES / "dual_e_mlibero.xml"],
        "operators_path": FIXTURES / "operators.xlsx",
        "out_dir": out,
        "snapshot_date": GAS_FIXTURE_TODAY,
    }
    kwargs.update(overrides)
    return kwargs


@pytest.fixture(scope="module")
def gas_store(tmp_path_factory):
    out = tmp_path_factory.mktemp("gas_store")
    result = build_catalog(**_gas_build_kwargs(out))
    with CatalogStore(result.sqlite_path) as store:
        yield store


@pytest.fixture(scope="module")
def gas_manifest(tmp_path_factory):
    out = tmp_path_factory.mktemp("gas_manifest")
    return build_catalog(**_gas_build_kwargs(out)).manifest


def _gas_by_id(store: CatalogStore) -> dict[str, Offer]:
    return {o.id: o for o in store.offers(limit=100_000, commodity=Commodity.GAS)}


def _all_by_id(store: CatalogStore) -> dict[str, Offer]:
    return {o.id: o for o in store.offers(limit=100_000, commodity=None)}


# -- commodity separation ----------------------------------------------------


def test_electricity_readers_return_electricity_only(gas_store, catalog_dir):
    electricity = gas_store.offers(limit=100_000)
    assert electricity
    assert all(o.commodity is Commodity.ELECTRICITY for o in electricity)
    eligible = gas_store.eligible_offers(istat_comune="015146")  # Milano
    assert eligible
    assert all(o.commodity is Commodity.ELECTRICITY for o in eligible)
    assert all(
        o.commodity is Commodity.ELECTRICITY for o in gas_store.eligible_offers()
    )
    assert gas_store.stats()["included"] == len(electricity)
    assert all(s in {o.supplier for o in electricity} for s in gas_store.suppliers())


def test_electricity_offers_match_an_electricity_only_build(gas_store, catalog_dir):
    """Gas must not change what /api/compare and /api/offers see (apart from
    the linked dual-fuel electricity offers that now become importable)."""
    with CatalogStore(catalog_dir / "catalog.sqlite") as plain:
        before = {o.id: o for o in plain.offers(limit=100_000)}
    after = {o.id: o for o in gas_store.offers(limit=100_000)}
    assert set(before) <= set(after)
    for offer_id, offer in before.items():
        assert after[offer_id].model_dump() == offer.model_dump()
    # fixture mlibero.xml's unlinked OFFERTA_SINGOLA=NO offer stays excluded
    assert all(after[i].single_fuel for i in set(after) & set(before))


def test_gas_reads(gas_store):
    gas = gas_store.offers(limit=100_000, commodity=Commodity.GAS)
    assert gas
    assert all(o.commodity is Commodity.GAS for o in gas)
    assert {o.source for o in gas} == {OfferSource.MLIBERO, OfferSource.PLACET}
    eligible = gas_store.eligible_offers(commodity=Commodity.GAS)
    assert eligible
    assert all(o.commodity is Commodity.GAS and o.geo is None for o in eligible)
    stats = gas_store.stats(Commodity.GAS)
    assert stats["included"] == len(gas)
    assert stats["included_by_source"]["placet"] > 0
    assert gas_store.suppliers(Commodity.GAS)
    ids = [START_GAS, START_LUCE]
    assert {o.id for o in gas_store.offers_by_ids(ids)} == set(ids)


def test_gas_geo_offers_follow_comune(gas_store):
    geo_offer = _gas_by_id(gas_store)["000446GSFML06XXXXXGMMIAFISSA36AG"]
    assert geo_offer.geo is not None
    comune = sorted(geo_offer.geo.comuni)[0]
    national = gas_store.eligible_offers(commodity=Commodity.GAS)
    assert geo_offer.id not in {o.id for o in national}
    local = gas_store.eligible_offers(commodity=Commodity.GAS, istat_comune=comune)
    assert geo_offer.id in {o.id for o in local}
    assert all(o.commodity is Commodity.GAS for o in local)
    # the electricity default never returns it, whatever the comune
    electricity = gas_store.eligible_offers(istat_comune=comune)
    assert all(o.commodity is Commodity.ELECTRICITY for o in electricity)


def test_commodity_column_and_index(gas_manifest, tmp_path):
    result = build_catalog(**_gas_build_kwargs(tmp_path / "c"))
    conn = sqlite3.connect(result.sqlite_path)
    try:
        counts = dict(
            conn.execute("SELECT commodity, COUNT(*) FROM offers GROUP BY commodity")
        )
        assert counts["gas"] > 0 and counts["electricity"] > 0
        indexes = {r[1] for r in conn.execute("PRAGMA index_list(offers)")}
        assert "idx_offers_commodity" in indexes
        excluded = dict(
            conn.execute("SELECT commodity, COUNT(*) FROM excluded GROUP BY commodity")
        )
        assert excluded["gas"] > 0 and excluded["electricity"] > 0
    finally:
        conn.close()


# -- exclusions --------------------------------------------------------------


def test_gas_exclusion_reasons_recorded(gas_store):
    rows = gas_store._conn.execute(  # noqa: SLF001
        "SELECT offer_id, reason FROM excluded WHERE commodity = 'gas'"
    ).fetchall()
    reasons = {r["offer_id"]: r["reason"] for r in rows}
    assert "non domestica" in reasons["030367GSVML01XXORANG000000000804"]
    assert "condominio" in reasons["030231GSVML01XX999CONDOMINIXDOMX"]
    assert reasons["027069GSVML01XX0000000MTGC202612"] == policy.GAS_TUTELA_REASON
    assert reasons["027850GSVML00XXMYZEUSGASXDUALWEB"] == policy.DUAL_UNLINKED_REASON
    assert reasons["000852DSVML02XXFUTURADUALGASDO02"] == policy.DUAL_UNLINKED_REASON
    assert (
        policy.DUAL_UNLINKED_REASON == "offerta solo congiunta senza offerta collegata"
    )


# -- dual fuel -----------------------------------------------------------------


def test_dual_both_directions_pair(gas_store):
    offers = _all_by_id(gas_store)
    assert offers[START_GAS].dual_partner_ids == [START_LUCE]
    assert offers[START_LUCE].dual_partner_ids == [START_GAS]
    assert offers[START_GAS].commodity is Commodity.GAS
    assert offers[START_LUCE].commodity is Commodity.ELECTRICITY
    # sold alone too (OFFERTA_SINGOLA=SI)
    assert offers[START_GAS].single_fuel and offers[START_LUCE].single_fuel


def test_dual_gas_to_electricity_only_is_recorded_both_ways(gas_store):
    offers = _all_by_id(gas_store)
    # the electricity XML does not reference the gas offer back
    assert offers[COSTI_G].dual_partner_ids == [COSTI_E]
    assert offers[COSTI_E].dual_partner_ids == [COSTI_G]
    assert not offers[COSTI_G].single_fuel
    assert not offers[COSTI_E].single_fuel
    assert offers[COSTI_E].commodity is Commodity.ELECTRICITY


def test_dual_electricity_to_gas_only_and_broken_reference_dropped(gas_store):
    offers = _all_by_id(gas_store)
    # the gas offer's own reference (…MYHOME0NEW0LUCE0D) resolves to nothing;
    # only the electricity offer's reference to it links the pair.
    assert offers[MYHOME_G].dual_partner_ids == [MYHOME_E]
    assert offers[MYHOME_E].dual_partner_ids == [MYHOME_G]
    assert "036868DSVFL01XXMYHOME0NEW0LUCE0D" not in offers


def test_unlinked_single_fuel_no_offers_excluded(gas_store):
    offers = _all_by_id(gas_store)
    assert "027850GSVML00XXMYZEUSGASXDUALWEB" not in offers
    assert "000852DSVML02XXFUTURADUALGASDO02" not in offers  # partner not imported
    assert "000852DSVFL01XXFUTURADUALEEAUS01" not in offers  # business


def test_dual_electricity_unlinked_no_offer_excluded(gas_store):
    rows = gas_store._conn.execute(  # noqa: SLF001
        "SELECT reason FROM excluded WHERE commodity = 'electricity'"
    ).fetchall()
    assert policy.DUAL_UNLINKED_REASON in {r["reason"] for r in rows}


def test_dual_without_the_electricity_side_excludes_the_no_offers(tmp_path):
    result = build_catalog(**_gas_build_kwargs(tmp_path / "c", extra_mlibero_paths=[]))
    with CatalogStore(result.sqlite_path) as store:
        offers = _all_by_id(store)
    assert COSTI_G not in offers and MYHOME_G not in offers
    # SI offers keep being imported; their dangling reference is dropped
    assert offers[START_GAS].dual_partner_ids == []
    assert result.manifest["dual"]["pairs"] == 0


def test_link_dual_unit():
    def offer(offer_id, commodity, refs=(), single=True):
        return Offer(
            id=offer_id,
            commodity=commodity,
            supplier="s",
            name="n",
            source=OfferSource.MLIBERO,
            price_type=PriceType.VARIABLE,
            band_structure=BandStructure.MONO,
            spread_eur_kwh={"mono": 0.0},
            fixed_fee_eur_year=0.0,
            index="psv" if commodity is Commodity.GAS else "pun",
            single_fuel=single,
            dual_partner_ids=list(refs),
        )

    g, e = Commodity.GAS, Commodity.ELECTRICITY
    linked, pairs = _link_dual(
        [
            offer("g1", g, ["e1", "missing"]),
            offer("e1", e),
            offer("g2", g, ["g3"]),  # same commodity: ignored
            offer("g3", g),
        ]
    )
    by_id = {o.id: o for o in linked}
    assert by_id["g1"].dual_partner_ids == ["e1"]
    assert by_id["e1"].dual_partner_ids == ["g1"]
    assert by_id["g2"].dual_partner_ids == []
    assert pairs == [("e1", "g1")]


def test_manifest_dual_counts(gas_manifest):
    dual = gas_manifest["dual"]
    assert dual["pairs"] == 3
    assert dual["linked_offers"] == 6
    assert dual["single_fuel_false_included"] == 4


# -- regulated components & parameters ------------------------------------------


def test_regulated_components_stored(gas_store):
    gas = _gas_by_id(gas_store)
    assert gas["044848GSVML02XX0000ONLINEPLUSGAS"].regulated_components == [
        "03",
        "06",
        "07",
    ]
    assert gas["000328GSVML01XX00000000000OP2030"].regulated_components == ["06", "07"]
    assert gas["014629GSVML01XXGNSPUDVAR2610SAGN"].regulated_components == ["03"]


def test_regulated_combo_counts_in_manifest(gas_manifest):
    combos = gas_manifest["gas_regulated_components"]
    assert combos["none"] > 0
    assert combos["03+06+07"] >= 1
    assert combos["06+07"] >= 1
    assert combos["03"] >= 1


def test_gas_parameters_stored_with_distinct_sources(gas_store):
    for source in ("gas_mlibero", "gas_placet"):
        params = gas_store.parameters(source)
        assert set(params) == {"cpr", "grad", "qvd_f_d", "qvd_v_d"}
        assert params["qvd_f_d"] == pytest.approx(55.39)
        assert params["qvd_v_d"] == pytest.approx(0.007946)
    # electricity parameter sources untouched
    assert "dispbt_d" in gas_store.parameters("placet")
    assert "qvd_f_d" not in gas_store.parameters("placet")


def test_ccr_manual_parameter_stored_and_in_manifest(gas_store, gas_manifest):
    assert gas_store.parameters("gas_manual") == {
        "ccr_eur_smc": pytest.approx(0.025157)
    }
    manual = gas_manifest["gas_manual_parameters"]
    assert manual["ccr_eur_smc"] == pytest.approx(0.025157)
    assert manual["as_of"] == "2026-12-12"
    assert manual["age_days"] == 0
    assert manual["stale"] is False
    assert not gas_manifest["warnings"]


def test_committed_manual_parameters_file():
    manual = load_gas_manual_parameters()
    assert manual.ccr_eur_smc == 0.025157
    assert manual.as_of == date(2026, 12, 12)
    assert "NO SPREAD GAS VAR" in manual.source


def test_stale_manual_parameters_warn(tmp_path, caplog):
    stale = GasManualParameters(
        ccr_eur_smc=0.025157, source="test", as_of=date(2026, 6, 1)
    )
    with caplog.at_level(logging.WARNING):
        result = build_catalog(**_gas_build_kwargs(tmp_path / "c", gas_manual=stale))
    manifest = result.manifest
    assert manifest["gas_manual_parameters"]["stale"] is True
    assert manifest["gas_manual_parameters"]["age_days"] == 194
    assert any("gas manual parameters" in w for w in manifest["warnings"])
    assert any("gas manual parameters" in r.message for r in caplog.records)


def test_staleness_boundary():
    manual = parse_gas_manual_parameters(
        '{"ccr_eur_smc": 0.02, "source": "x", "as_of": "2026-09-13"}'
    )
    assert manual.staleness_warning(date(2026, 12, 12)) is None  # 90 days
    assert manual.staleness_warning(date(2026, 12, 13)) is not None


# -- indices ---------------------------------------------------------------------


def test_index_series_stored(gas_store):
    psv = gas_store.index_series("psv")
    psbil = gas_store.index_series("psbil")
    assert psv.get(date(2026, 6, 1)) == pytest.approx(0.504194)
    assert psbil.get(date(2026, 6, 1)) == pytest.approx(0.504790)
    assert gas_store.index_series("pun").get(date(2026, 6, 1)) == pytest.approx(
        0.132505
    )
    assert (
        gas_store.pun_series().latest_month
        == gas_store.index_series("pun").latest_month
    )


# -- manifest -----------------------------------------------------------------------


def test_manifest_counts_by_commodity_and_files(gas_manifest, tmp_path):
    counts = gas_manifest["counts"]
    by = counts["by_commodity"]
    assert by["gas"]["included"] > 0 and by["electricity"]["included"] > 0
    assert counts["included"] == by["gas"]["included"] + by["electricity"]["included"]
    assert counts["excluded"] == by["gas"]["excluded"] + by["electricity"]["excluded"]
    assert by["gas"]["by_source"]["placet"]["included"] > 0
    assert by["gas"]["by_source"]["mlibero"]["included"] > 0
    assert policy.DUAL_UNLINKED_REASON in by["gas"]["excluded_by_reason"]
    # electricity-only ``by_source`` stays as it was
    assert counts["by_source"] == by["electricity"]["by_source"]
    files = gas_manifest["source_files"]
    assert files["placet_gas"]["path"].endswith("gas_placet.csv")
    assert files["mlibero_gas"]["path"].endswith("gas_mlibero.xml")
    assert files["parametri_gas"]["path"].endswith("gas_params.csv")
    assert gas_manifest["schema_version"] == 4
    assert gas_manifest["index_months"]["psv"] >= 12
    assert any("gas" in s["name"].lower() for s in gas_manifest["sources"])


def test_gas_is_optional_and_all_or_nothing(tmp_path):
    result = build_catalog(
        **_gas_build_kwargs(
            tmp_path / "c",
            placet_gas_path=None,
            mlibero_gas_path=None,
            params_gas_path=None,
            extra_mlibero_paths=[],
        )
    )
    counts = result.manifest["counts"]
    assert set(counts["by_commodity"]) == {"electricity"}
    assert result.manifest["gas_manual_parameters"] is None
    with CatalogStore(result.sqlite_path) as store:
        assert not store.offers(limit=10, commodity=Commodity.GAS)
        assert store.index_series("psv").values == {}  # stored with gas only
    with pytest.raises(ValueError, match="together"):
        build_catalog(**_gas_build_kwargs(tmp_path / "d", mlibero_gas_path=None))


def test_validate_passes_and_gate_is_per_commodity(gas_manifest, tmp_path):
    out = tmp_path / "c"
    result = build_catalog(**_gas_build_kwargs(out))
    assert validate_catalog_dir(out).ok
    # previous snapshot without gas: only electricity is compared
    previous = json.loads(json.dumps(result.manifest))
    del previous["counts"]["by_commodity"]["gas"]
    previous["counts"]["included"] = previous["counts"]["by_commodity"]["electricity"][
        "included"
    ]
    prev_path = tmp_path / "previous.json"
    prev_path.write_text(json.dumps(previous), encoding="utf-8")
    assert validate_catalog_dir(out, previous_manifest_path=prev_path).ok
    # both have gas: a gas count far from the previous one fails
    previous = json.loads(json.dumps(result.manifest))
    previous["counts"]["by_commodity"]["gas"]["included"] *= 10
    prev_path.write_text(json.dumps(previous), encoding="utf-8")
    verdict = validate_catalog_dir(out, previous_manifest_path=prev_path)
    assert not verdict.ok
    assert any("(gas)" in e for e in verdict.errors)


# -- schema 3 compatibility -----------------------------------------------------------


def _downgrade_to_schema3(src: pathlib.Path, dest: pathlib.Path) -> pathlib.Path:
    """Rebuild a schema-3 style catalogue: no commodity columns, no indices."""
    shutil.copy(src, dest)
    conn = sqlite3.connect(dest)
    try:
        conn.executescript(
            """
            DELETE FROM offers WHERE commodity <> 'electricity';
            DROP INDEX idx_offers_commodity;
            ALTER TABLE offers DROP COLUMN commodity;
            DROP TABLE indices;
            DELETE FROM excluded WHERE commodity <> 'electricity';
            ALTER TABLE excluded DROP COLUMN commodity;
            UPDATE meta SET value = '3' WHERE key = 'schema_version';
            """
        )
        conn.commit()
    finally:
        conn.close()
    return dest


def test_schema_3_catalogue_still_loads(catalog_dir, tmp_path):
    old = _downgrade_to_schema3(catalog_dir / "catalog.sqlite", tmp_path / "old.sqlite")
    with CatalogStore(old) as store:
        assert store.meta()["schema_version"] == "3"
        offers = store.offers(limit=100_000)
        assert offers and all(o.commodity is Commodity.ELECTRICITY for o in offers)
        assert store.eligible_offers(istat_comune="015146")
        assert store.stats()["included"] == len(offers)
        assert store.suppliers()
        assert store.pun_series().values
        # gas reads are simply empty on an electricity-only catalogue
        assert store.offers(commodity=Commodity.GAS) == []
        assert store.eligible_offers(commodity=Commodity.GAS) == []
        assert store.stats(Commodity.GAS)["included"] == 0
        assert store.index_series("psv").values == {}
        assert store.parameters("gas_manual") == {}
        assert len(store.offers(limit=100_000, commodity=None)) == len(offers)


def test_schema_3_offer_json_without_gas_keys_loads(catalog_dir, tmp_path):
    old = _downgrade_to_schema3(catalog_dir / "catalog.sqlite", tmp_path / "old.sqlite")
    conn = sqlite3.connect(old)
    try:
        rows = conn.execute("SELECT id, data FROM offers").fetchall()
        for offer_id, data in rows:
            raw = json.loads(data)
            for key in (
                "commodity",
                "index",
                "regulated_components",
                "single_fuel",
                "dual_partner_ids",
            ):
                raw.pop(key, None)
            conn.execute(
                "UPDATE offers SET data = ? WHERE id = ?", (json.dumps(raw), offer_id)
            )
        conn.commit()
    finally:
        conn.close()
    with CatalogStore(old) as store:
        offers = store.offers(limit=100_000)
    assert offers
    assert all(o.commodity is Commodity.ELECTRICITY and o.single_fuel for o in offers)


def test_api_provider_loads_gas_catalogue_electricity_only(gas_catalog_dir):
    from bestbill.api.catalog_source import load_snapshot

    snapshot = load_snapshot(
        gas_catalog_dir / "catalog.sqlite", gas_catalog_dir / "manifest.json"
    )
    assert snapshot.offers
    assert all(o.commodity is Commodity.ELECTRICITY for o in snapshot.offers)
    assert snapshot.stats["included"] == len(snapshot.offers)
