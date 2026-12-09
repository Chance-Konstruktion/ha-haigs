"""Umzug von HACS mit einem Klick (Issue #41).

HACS fuehrt seine Repositories in ``.storage/hacs.repositories``: je
Repository die GitHub-ID als Schluessel, dazu Name, Kategorie, ob es
installiert ist und welche Version. Dieses Modul LIEST diese Datei --
es schreibt nie hinein und loescht dort nichts. HACS bleibt, wie es ist.

Uebernommen wird ueber den GitHub-Eintrag von HAIGS (der HACS-Katalog
samt eigenen GitHub-Repos, Issue #38): fuer jedes gewaehlte Repository
wird ein Eintrag angelegt und die Version, die HACS installiert hatte,
mit ``uebernehmen`` installiert. Der Ordner liegt an derselben Stelle
(``custom_components/<domain>``, ``www/community/<repo>`` usw.) -- die
Funktion "Belegten Ordner uebernehmen" aus 0.8.0 ersetzt ihn, danach
gehoert er HAIGS.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .core.validierung import KATEGORIEN

#: Wo HACS seine Repository-Liste speichert (relativ zur Konfiguration).
HACS_DATEI = Path(".storage") / "hacs.repositories"

#: HACS selbst: das uebernimmt man nicht, man ersetzt es.
HACS_SELBST = "hacs/integration"

#: Zustand je Repository in der Liste.
BEREIT = "bereit"
SCHON_DA = "schon_da"
HACS_SELBST_ZUSTAND = "hacs_selbst"
KATEGORIE_FEHLT = "kategorie_fehlt"


@dataclass(frozen=True)
class HacsRepo:
    """Ein in HACS installiertes Repository."""

    anbieter_id: str
    full_name: str
    kategorie: str
    version: str
    name: str = ""

    def als_dict(self) -> dict[str, Any]:
        return asdict(self)


def _version(roh: dict[str, Any]) -> str:
    """Die installierte Version: Release-Tag, sonst Commit, sonst leer."""
    for feld in ("version_installed", "installed_commit"):
        wert = str(roh.get(feld) or "").strip()
        if wert:
            return wert
    return ""


def lies_hacs(konfiguration: Path) -> list[HacsRepo] | None:
    """Die installierten HACS-Repositories, nach Namen sortiert.

    ``None``, wenn es keine HACS-Daten gibt (HACS nie installiert).
    Eine unlesbare Datei ist eine leere Liste mit Protokolleintrag beim
    Aufrufer -- HAIGS raet nicht. Laeuft im Vorfuehrer (Dateizugriff).
    """
    datei = konfiguration / HACS_DATEI
    if not datei.is_file():
        return None
    try:
        roh = json.loads(datei.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    daten = roh.get("data") if isinstance(roh, dict) else None
    if not isinstance(daten, dict):
        return []
    ergebnis: list[HacsRepo] = []
    for schluessel, eintrag in daten.items():
        if not isinstance(eintrag, dict) or not eintrag.get("installed"):
            continue
        voll = str(eintrag.get("full_name") or "")
        anbieter_id = str(eintrag.get("id") or schluessel or "")
        if "/" not in voll or not anbieter_id.isdigit():
            continue
        manifest = eintrag.get("repository_manifest")
        name = str(
            eintrag.get("manifest_name")
            or (manifest.get("name") if isinstance(manifest, dict) else "")
            or ""
        )
        ergebnis.append(
            HacsRepo(
                anbieter_id=anbieter_id,
                full_name=voll,
                kategorie=str(eintrag.get("category") or ""),
                version=_version(eintrag),
                name=name,
            )
        )
    return sorted(ergebnis, key=lambda r: r.full_name.lower())


def zustand(repo: HacsRepo, vorhandene_ids: set[str]) -> str:
    """Kann HAIGS dieses Repository uebernehmen?"""
    if repo.full_name.lower() == HACS_SELBST:
        return HACS_SELBST_ZUSTAND
    if repo.kategorie not in KATEGORIEN:
        return KATEGORIE_FEHLT
    if repo.anbieter_id in vorhandene_ids:
        return SCHON_DA
    return BEREIT
