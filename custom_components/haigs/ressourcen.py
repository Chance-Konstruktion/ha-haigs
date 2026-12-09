"""Dashboard-Karten als Lovelace-Ressourcen (Issue #40).

HACS traegt eine installierte Karte (Kategorie ``plugin``) selbst in
die Dashboard-Ressourcen ein. HAIGS tut jetzt dasselbe: nach der
Installation oder einem Update steht die Karte unter
``/local/community/<ordner>/<datei>?haigstag=<version>`` in den
Ressourcen -- die Kennung am Ende sorgt dafuer, dass der Browser nach
einem Update die neue Datei laedt statt der alten aus dem Zwischenspeicher.
Nach der Deinstallation verschwindet die Ressource wieder.

Regeln:

* Nur im Speichermodus von Lovelace. Im YAML-Modus fasst HAIGS nichts
  an und meldet stattdessen in den Reparaturen, welche Zeile in die
  YAML-Datei gehoert.
* Nur eigene Ressourcen: eine Ressource gehoert zur Karte, wenn ihre
  Adresse unter ``/local/community/<ordner>/`` oder (von HACS
  uebernommen) unter ``/hacsfiles/<ordner>/`` liegt. Alles andere
  bleibt, wie es ist.
* Abschaltbar in den Optionen (``karten_ressourcen``). Das Entfernen
  nach einer Deinstallation geschieht immer: eine Ressource ohne Datei
  bringt nur Fehler ins Dashboard.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from homeassistant.helpers import issue_registry
from homeassistant.helpers.issue_registry import IssueSeverity

from .aktualisierer import _kennung
from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .eintraege import Eintrag

_LOGGER = logging.getLogger(__name__)

#: Wo HAIGS Karten ablegt (``www/community``) und wie der Browser sie sieht.
KARTEN_ORDNER = PurePosixPath("www/community")
URL_BASIS = "/local/community/"

#: Der Weg, unter dem HACS dieselben Ordner ausliefert -- bei einer
#: Uebernahme von HACS steht die Karte noch so in den Ressourcen.
HACS_BASIS = "/hacsfiles/"

#: Name der Versionskennung am Ende der Adresse.
KENNUNG = "haigstag"

#: Ergebnisse von :func:`karte_anmelden`.
ANGELEGT = "angelegt"
AKTUALISIERT = "aktualisiert"
UNVERAENDERT = "unveraendert"
YAML = "yaml"
KEINE_DATEI = "keine_datei"
KEIN_LOVELACE = "kein_lovelace"
KEINE_KARTE = "keine_karte"


def ordnername(pfad_relativ: str) -> str | None:
    """Der Ordner einer Karte unter ``www/community``, sonst ``None``."""
    pfad = PurePosixPath(pfad_relativ)
    if pfad.parent != KARTEN_ORDNER or pfad.name in ("", ".", ".."):
        return None
    return pfad.name


def haupt_datei(ordner: Path) -> str | None:
    """Die Datei, die ins Dashboard gehoert -- dieselbe Wahl wie bei HACS.

    1. ``filename`` aus der ``hacs.json`` im Ordner, wenn es sie gibt.
    2. ``<ordner>.js`` oder ``<ordner ohne lovelace->.js``.
    3. Die einzige ``.js``/``.mjs``-Datei im Ordner.

    Sonst ``None``: zu raten waere schlimmer als nichts einzutragen.
    Laeuft im Vorfuehrer (Dateizugriff).
    """
    if not ordner.is_dir():
        return None
    dateien = sorted(
        p.name for p in ordner.iterdir() if p.is_file() and p.suffix in (".js", ".mjs")
    )
    hacs = ordner / "hacs.json"
    if hacs.is_file():
        try:
            daten = json.loads(hacs.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            daten = {}
        name = PurePosixPath(str((daten or {}).get("filename") or "")).name
        if name in dateien:
            return name
    for wunsch in (ordner.name, ordner.name.removeprefix("lovelace-")):
        for endung in (".js", ".mjs"):
            if wunsch + endung in dateien:
                return wunsch + endung
    if len(dateien) == 1:
        return dateien[0]
    return None


def ressourcen_url(ordner: str, datei: str, version: str) -> str:
    """Die Adresse der Karte samt Versionskennung."""
    return (
        f"{URL_BASIS}{quote(ordner)}/{quote(datei)}"
        f"?{KENNUNG}={quote(version or '0', safe='')}"
    )


def gehoert_zur_karte(url: str, ordner: str) -> bool:
    """Liegt die Ressource unter dem Ordner dieser Karte?"""
    weg = str(url or "").split("?", 1)[0].split("#", 1)[0]
    return any(
        weg.startswith(basis + quote(ordner) + "/")
        or weg.startswith(basis + ordner + "/")
        for basis in (URL_BASIS, HACS_BASIS)
    )


def _sammlung(hass: HomeAssistant) -> tuple[Any, bool]:
    """(Ressourcen-Sammlung oder None, YAML-Modus?)."""
    try:
        from homeassistant.components.lovelace.const import (  # noqa: PLC0415
            LOVELACE_DATA,
            MODE_YAML,
        )
    except ImportError:  # pragma: no cover - Lovelace gibt es immer
        return None, False
    daten = hass.data.get(LOVELACE_DATA)
    if daten is None:
        return None, False
    if getattr(daten, "resource_mode", None) == MODE_YAML:
        return daten.resources, True
    return daten.resources, False


def _issue_id(eintrag: Eintrag) -> str:
    return "ressource_yaml_" + _kennung(eintrag.storage_key)


async def karte_anmelden(
    hass: HomeAssistant, eintrag: Eintrag, pfad_relativ: str, version: str
) -> str:
    """Traegt die Karte in die Dashboard-Ressourcen ein oder zieht sie nach."""
    ordner = ordnername(pfad_relativ)
    if ordner is None:
        return KEINE_KARTE
    ziel = Path(hass.config.config_dir) / pfad_relativ
    datei = await hass.async_add_executor_job(haupt_datei, ziel)
    if datei is None:
        _LOGGER.warning(
            "%s: keine eindeutige JavaScript-Datei in %s -- die Karte "
            "bitte von Hand in die Dashboard-Ressourcen eintragen",
            eintrag.anzeigename,
            pfad_relativ,
        )
        return KEINE_DATEI
    url = ressourcen_url(ordner, datei, version)
    sammlung, yaml_modus = _sammlung(hass)
    if sammlung is None:
        return KEIN_LOVELACE
    if yaml_modus:
        issue_registry.async_create_issue(
            hass,
            DOMAIN,
            _issue_id(eintrag),
            is_fixable=False,
            severity=IssueSeverity.WARNING,
            translation_key="ressource_yaml",
            translation_placeholders={"name": eintrag.anzeigename, "url": url},
        )
        return YAML

    # Laedt die Sammlung, falls noch nicht geschehen.
    await sammlung.async_get_info()
    eigene = [
        r for r in sammlung.async_items() if gehoert_zur_karte(r.get("url", ""), ordner)
    ]
    if not eigene:
        await sammlung.async_create_item({"res_type": "module", "url": url})
        _LOGGER.info("%s: Dashboard-Ressource angelegt: %s", eintrag.anzeigename, url)
        return ANGELEGT
    erste, *doppelte = eigene
    for doppelt in doppelte:
        # Dieselbe Karte zweimal geladen bricht das Dashboard.
        await sammlung.async_delete_item(doppelt["id"])
    if erste.get("url") == url and not doppelte:
        return UNVERAENDERT
    await sammlung.async_update_item(erste["id"], {"res_type": "module", "url": url})
    _LOGGER.info("%s: Dashboard-Ressource nachgezogen: %s", eintrag.anzeigename, url)
    return AKTUALISIERT


async def karte_abmelden(hass: HomeAssistant, eintrag: Eintrag, pfad_relativ: str) -> int:
    """Nimmt die Ressourcen dieser Karte heraus; zurueck kommt die Anzahl."""
    issue_registry.async_delete_issue(hass, DOMAIN, _issue_id(eintrag))
    ordner = ordnername(pfad_relativ)
    if ordner is None:
        return 0
    sammlung, yaml_modus = _sammlung(hass)
    if sammlung is None or yaml_modus:
        return 0
    await sammlung.async_get_info()
    weg = [
        r for r in sammlung.async_items() if gehoert_zur_karte(r.get("url", ""), ordner)
    ]
    for ressource in weg:
        await sammlung.async_delete_item(ressource["id"])
    if weg:
        _LOGGER.info(
            "%s: %d Dashboard-Ressource(n) entfernt", eintrag.anzeigename, len(weg)
        )
    return len(weg)
