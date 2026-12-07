"""Umzug von HACS (Issue #41): die HACS-Daten werden nur gelesen."""

import json

from haigs.hacs_umzug import (
    BEREIT,
    HACS_DATEI,
    HACS_SELBST_ZUSTAND,
    KATEGORIE_FEHLT,
    SCHON_DA,
    lies_hacs,
    zustand,
)

DATEN = {
    "version": 6,
    "key": "hacs.repositories",
    "data": {
        "172733314": {
            "full_name": "hacs/integration",
            "category": "integration",
            "installed": True,
            "version_installed": "2.0.5",
        },
        "734825457": {
            "full_name": "nathan-gs/ha-map-card",
            "category": "plugin",
            "installed": True,
            "version_installed": "v1.16.0",
            "repository_manifest": {"name": "map-card"},
        },
        "1178083474": {
            "full_name": "FaserF/ha-openwrt",
            "category": "integration",
            "installed": True,
            "installed_commit": "4115bc9",
            "manifest_name": "OpenWrt",
        },
        "555": {"full_name": "nicht/installiert", "category": "integration"},
        "777": {
            "full_name": "jemand/script",
            "category": "python_script_neu",
            "installed": True,
        },
        "kaputt": {"full_name": "ohne/zahl", "installed": True},
    },
}


def ablegen(tmp_path, inhalt):
    datei = tmp_path / HACS_DATEI
    datei.parent.mkdir(parents=True)
    datei.write_text(inhalt if isinstance(inhalt, str) else json.dumps(inhalt))
    return datei


def test_ohne_hacs_gibt_es_nichts(tmp_path):
    assert lies_hacs(tmp_path) is None


def test_nur_installierte_mit_id_und_version(tmp_path):
    datei = ablegen(tmp_path, DATEN)
    vorher = datei.read_bytes()
    repos = lies_hacs(tmp_path)
    assert [r.full_name for r in repos] == [
        "FaserF/ha-openwrt",
        "hacs/integration",
        "jemand/script",
        "nathan-gs/ha-map-card",
    ]
    nach_name = {r.full_name: r for r in repos}
    karte = nach_name["nathan-gs/ha-map-card"]
    assert karte.anbieter_id == "734825457"
    assert karte.kategorie == "plugin"
    assert karte.version == "v1.16.0"
    assert karte.name == "map-card"
    # Ohne Release zaehlt der Commit, den HACS installiert hat.
    assert nach_name["FaserF/ha-openwrt"].version == "4115bc9"
    # HACS' Datei bleibt Byte fuer Byte, wie sie war.
    assert datei.read_bytes() == vorher


def test_unlesbare_datei_ist_eine_leere_liste(tmp_path):
    ablegen(tmp_path, "{kein json")
    assert lies_hacs(tmp_path) == []


def test_zustaende(tmp_path):
    ablegen(tmp_path, DATEN)
    nach_name = {r.full_name: r for r in lies_hacs(tmp_path)}
    assert zustand(nach_name["hacs/integration"], set()) == HACS_SELBST_ZUSTAND
    assert zustand(nach_name["jemand/script"], set()) == KATEGORIE_FEHLT
    karte = nach_name["nathan-gs/ha-map-card"]
    assert zustand(karte, set()) == BEREIT
    assert zustand(karte, {"734825457"}) == SCHON_DA
