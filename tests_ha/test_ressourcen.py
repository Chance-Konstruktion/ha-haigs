"""Dashboard-Karten in den Lovelace-Ressourcen (Issue #40)."""

from __future__ import annotations

import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry
from homeassistant.setup import async_setup_component

from custom_components.haigs.const import DOMAIN
from custom_components.haigs.ressourcen import (
    AKTUALISIERT,
    ANGELEGT,
    KEINE_DATEI,
    KEINE_KARTE,
    UNVERAENDERT,
    YAML,
    gehoert_zur_karte,
    haupt_datei,
    karte_abmelden,
    karte_anmelden,
    ordnername,
    ressourcen_url,
)

KARTE = SimpleNamespace(anzeigename="foo/karte", storage_key="github@github.com:7")
WEG = "www/community/lovelace-karte"


def karte_ablegen(hass: HomeAssistant, *namen: str) -> Path:
    ordner = Path(hass.config.config_dir) / WEG
    # Die Tests teilen sich den Konfigurationsordner: Reste weg.
    shutil.rmtree(ordner, ignore_errors=True)
    ordner.mkdir(parents=True)
    for name in namen:
        (ordner / name).write_text("x", encoding="utf-8")
    return ordner


# -- reine Regeln -------------------------------------------------------


def test_nur_ordner_unter_www_community_sind_karten():
    assert ordnername("www/community/lovelace-karte") == "lovelace-karte"
    assert ordnername("custom_components/bar") is None
    assert ordnername("www/community") is None
    assert ordnername("www/community/a/b") is None


def test_adresse_traegt_die_version():
    assert (
        ressourcen_url("lovelace-karte", "karte.js", "v1.2")
        == "/local/community/lovelace-karte/karte.js?haigstag=v1.2"
    )


@pytest.mark.parametrize(
    ("url", "erwartet"),
    [
        ("/local/community/lovelace-karte/karte.js?haigstag=1", True),
        ("/hacsfiles/lovelace-karte/karte.js?hacstag=123", True),
        ("/local/community/lovelace-karte-zwei/x.js", False),
        ("/local/andere/karte.js", False),
        ("https://cdn.example/lovelace-karte/karte.js", False),
    ],
)
def test_nur_eigene_ressourcen_gehoeren_zur_karte(url, erwartet):
    assert gehoert_zur_karte(url, "lovelace-karte") is erwartet


def test_haupt_datei_wie_hacs(tmp_path):
    ordner = tmp_path / "lovelace-karte"
    ordner.mkdir()
    (ordner / "a.js").write_text("x")
    (ordner / "b.js").write_text("x")
    assert haupt_datei(ordner) is None  # zwei Kandidaten: nicht raten
    (ordner / "karte.js").write_text("x")
    assert haupt_datei(ordner) == "karte.js"  # Ordnername ohne lovelace-
    (ordner / "hacs.json").write_text('{"filename": "b.js"}')
    assert haupt_datei(ordner) == "b.js"  # hacs.json gewinnt
    einzel = tmp_path / "einzel"
    einzel.mkdir()
    (einzel / "irgendwas.js").write_text("x")
    (einzel / "irgendwas.js.gz").write_text("x")
    assert haupt_datei(einzel) == "irgendwas.js"


# -- mit Lovelace im Speichermodus --------------------------------------


async def ressourcen(hass: HomeAssistant) -> list[dict]:
    sammlung = hass.data[LOVELACE_DATA].resources
    await sammlung.async_get_info()
    return [dict(r) for r in sammlung.async_items()]


async def test_anlegen_nachziehen_und_entfernen(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "lovelace", {})
    sammlung = hass.data[LOVELACE_DATA].resources
    await sammlung.async_get_info()
    await sammlung.async_create_item(
        {"res_type": "module", "url": "/local/fremd/andere.js"}
    )
    # Eine von HACS uebernommene Ressource derselben Karte, doppelt.
    await sammlung.async_create_item(
        {"res_type": "module", "url": "/hacsfiles/lovelace-karte/karte.js?hacstag=1"}
    )
    await sammlung.async_create_item(
        {"res_type": "module", "url": "/hacsfiles/lovelace-karte/karte.js?hacstag=2"}
    )
    karte_ablegen(hass, "karte.js")

    assert await karte_anmelden(hass, KARTE, WEG, "v1") == AKTUALISIERT
    urls = sorted(r["url"] for r in await ressourcen(hass))
    assert urls == [
        "/local/community/lovelace-karte/karte.js?haigstag=v1",
        "/local/fremd/andere.js",
    ]
    assert await karte_anmelden(hass, KARTE, WEG, "v1") == UNVERAENDERT
    assert await karte_anmelden(hass, KARTE, WEG, "v2") == AKTUALISIERT
    assert "/local/community/lovelace-karte/karte.js?haigstag=v2" in [
        r["url"] for r in await ressourcen(hass)
    ]

    assert await karte_abmelden(hass, KARTE, WEG) == 1
    assert [r["url"] for r in await ressourcen(hass)] == ["/local/fremd/andere.js"]


async def test_neu_anlegen(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "lovelace", {})
    karte_ablegen(hass, "lovelace-karte.js")
    assert await karte_anmelden(hass, KARTE, WEG, "1.0") == ANGELEGT
    (eine,) = await ressourcen(hass)
    assert eine["url"] == "/local/community/lovelace-karte/lovelace-karte.js?haigstag=1.0"
    assert eine["type"] == "module"


async def test_ohne_eindeutige_datei_kein_eintrag(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "lovelace", {})
    karte_ablegen(hass, "a.js", "b.js")
    assert await karte_anmelden(hass, KARTE, WEG, "1.0") == KEINE_DATEI
    assert await ressourcen(hass) == []
    assert await karte_anmelden(hass, KARTE, "custom_components/x", "1") == KEINE_KARTE


async def test_yaml_modus_wird_nur_gemeldet(hass: HomeAssistant) -> None:
    assert await async_setup_component(
        hass, "lovelace", {"lovelace": {"resource_mode": "yaml"}}
    )
    karte_ablegen(hass, "karte.js")
    assert await karte_anmelden(hass, KARTE, WEG, "1.0") == YAML
    register = issue_registry.async_get(hass)
    (meldung,) = [
        i for i in register.issues.values() if i.translation_key == "ressource_yaml"
    ]
    assert meldung.domain == DOMAIN
    assert meldung.translation_placeholders["url"].endswith("karte.js?haigstag=1.0")
    await karte_abmelden(hass, KARTE, WEG)
    assert not any(
        i.translation_key == "ressource_yaml" for i in register.issues.values()
    )
