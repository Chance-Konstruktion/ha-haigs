"""Wie viele Installationen gleichzeitig laufen (Issue #44).

Option "Installationen" je Eintrag: der Reihe nach (Voreinstellung)
oder parallel mit hoechstens N gleichzeitig. Wer warten muss, wird
eingereiht, nicht abgewiesen -- das gilt fuer jeden Weg, der
installiert: update.install (auch fuer viele Entities auf einmal), das
Panel, die Uebernahme von HACS und "Alle aktualisieren".
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .const import (
    CONF_INSTALLATION,
    CONF_PARALLEL_MAX,
    INSTALLATION_PARALLEL,
    PARALLEL_GRENZEN,
    STANDARD_PARALLEL_MAX,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

#: Ablage der Schranken in hass.data: entry_id -> (Grenze, Semaphore).
_SCHLUESSEL = "haigs_schranken"


def grenze(optionen: Mapping[str, Any]) -> int:
    """1 fuer "der Reihe nach", sonst die erlaubte Zahl gleichzeitiger Laeufe."""
    if optionen.get(CONF_INSTALLATION) != INSTALLATION_PARALLEL:
        return 1
    try:
        zahl = int(optionen.get(CONF_PARALLEL_MAX, STANDARD_PARALLEL_MAX))
    except (TypeError, ValueError):
        zahl = STANDARD_PARALLEL_MAX
    unten, oben = PARALLEL_GRENZEN
    return max(unten, min(oben, zahl))


def schranke(
    hass: HomeAssistant, entry_id: str, optionen: Mapping[str, Any]
) -> asyncio.Semaphore:
    """Die Schranke des Eintrags -- neu, sobald sich die Grenze aendert.

    Laeufe, die schon an der alten Schranke warten, laufen unter ihr zu
    Ende; neue Auftraege kommen an die neue.
    """
    speicher: dict[str, tuple[int, asyncio.Semaphore]] = hass.data.setdefault(
        _SCHLUESSEL, {}
    )
    zahl = grenze(optionen)
    vorhanden = speicher.get(entry_id)
    if vorhanden is None or vorhanden[0] != zahl:
        vorhanden = (zahl, asyncio.Semaphore(zahl))
        speicher[entry_id] = vorhanden
    return vorhanden[1]
