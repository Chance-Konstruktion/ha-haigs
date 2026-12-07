"""ha-haigs#5: Version waehlen, uebersetzte Fehler, belegten Ordner uebernehmen.

Ein Nutzer mit eigenem Forgejo wollte aeltere Releases seiner Plugins
installieren (Fehler nachstellen) -- bisher wies HAIGS jede Version ausser
der neuesten ab. Ausserdem sah er eine deutsche Meldung in einer
franzoesischen Oberflaeche: ein Ordner, den eine Handinstallation (oder
der Marketplace) belegte, wurde abgelehnt -- richtig, aber ohne Ausweg
und ohne Uebersetzung.

Geprueft wird hier:

* ``update.install`` mit ``version`` installiert ein aelteres Release
  und verzeichnet es; die neueste bleibt als Update angeboten,
* eine Version, die es nicht gibt, wird mit Schluessel
  ``version_unbekannt`` abgewiesen,
* der belegte Ordner kommt als ``ordner_belegt`` (Schluessel, Weg) und
  laesst sich ueber ``haigs/installieren`` mit ``uebernehmen`` ersetzen.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from tests.attrappe import Aufzeichnung
from tests_ha.test_m4b import (
    SCHLUESSEL,
    STORAGE_KEY,
    beispiel_integration_zip,
    eintrag_daten,
    frage,
    herzschlag,
    mock_eintrag,
    release_objekt,
    releases,
    richten,
    speichern,
    stammdaten,
    update_entity_id,
)


def _ziel(hass: HomeAssistant, domain: str) -> Path:
    return Path(hass.config.config_dir) / "custom_components" / domain


async def test_aeltere_version_per_dienst(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    """``update.install`` mit ``version``: das aeltere Release kommt an."""
    domain = "versionswahl_alt"
    shutil.rmtree(_ziel(hass, domain), ignore_errors=True)
    speichern(hass_storage, [eintrag_daten()])
    beide = (release_objekt("v1.2.0"), release_objekt("v1.1.0"))
    sitzung_einpflanzen(
        [
            herzschlag(),
            stammdaten(),
            releases(*beide),  # der Lauf: neueste ist 1.2.0
            releases(*beide),  # die Versionswahl fragt die Liste
            # beschaffe_archiv: der Anhang des gewaehlten Releases
            releases(
                release_objekt("v1.2.0"),
                release_objekt("v1.1.0", {"paket.zip": "https://x/paket-1.1.0.zip"}),
            ),
            Aufzeichnung(rohbytes=beispiel_integration_zip(domain), kopfzeilen={}),
        ]
    )
    await richten(hass, mock_eintrag())
    entity_id = update_entity_id(hass)

    await hass.services.async_call(
        "update",
        "install",
        {"entity_id": entity_id, "version": "1.1.0"},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert (_ziel(hass, domain) / "manifest.json").exists()
    gespeichert = hass_storage[SCHLUESSEL]["data"]["stand"][STORAGE_KEY]
    assert gespeichert["installiert"] == "1.1.0"
    zustand = hass.states.get(entity_id)
    assert zustand.attributes["installed_version"] == "1.1.0"
    assert zustand.attributes["latest_version"] == "1.2.0"
    assert zustand.state == "on"  # die neueste bleibt als Update angeboten


async def test_unbekannte_version_wird_abgewiesen(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    """Eine Version, die weder als Release noch als Tag existiert."""
    speichern(hass_storage, [eintrag_daten()])
    sitzung_einpflanzen(
        [
            herzschlag(),
            stammdaten(),
            releases(release_objekt("v1.2.0")),
            releases(release_objekt("v1.2.0")),  # Versionswahl: Releases
            Aufzeichnung(text="[]", kopfzeilen={}),  # Rueckfall: Tags
        ]
    )
    await richten(hass, mock_eintrag())

    with pytest.raises(HomeAssistantError) as fehler:
        await hass.services.async_call(
            "update",
            "install",
            {"entity_id": update_entity_id(hass), "version": "9.9.9"},
            blocking=True,
        )
    assert fehler.value.translation_key == "version_unbekannt"
    assert fehler.value.translation_placeholders["version"] == "9.9.9"


async def test_belegter_ordner_und_uebernehmen(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage, hass_ws_client
) -> None:
    """Handinstallation im Ziel: erst ``ordner_belegt``, dann Uebernehmen."""
    domain = "versionswahl_fremd"
    ziel = _ziel(hass, domain)
    shutil.rmtree(ziel, ignore_errors=True)
    ziel.mkdir(parents=True)
    (ziel / "von_hand.py").write_text("# Handinstallation\n", encoding="utf-8")

    speichern(hass_storage, [eintrag_daten()])
    mit_anhang = release_objekt("v1.2.0", {"paket.zip": "https://x/paket.zip"})
    sitzung_einpflanzen(
        [
            herzschlag(),
            stammdaten(),
            releases(release_objekt("v1.2.0")),
            # erster Versuch: abgelehnt, nichts angefasst
            releases(mit_anhang),
            Aufzeichnung(rohbytes=beispiel_integration_zip(domain), kopfzeilen={}),
            # zweiter Versuch mit uebernehmen
            releases(mit_anhang),
            Aufzeichnung(rohbytes=beispiel_integration_zip(domain), kopfzeilen={}),
        ]
    )
    await richten(hass, mock_eintrag())
    client = await hass_ws_client(hass)

    antwort = await frage(client, 1, "haigs/installieren", storage_key=STORAGE_KEY)
    assert not antwort["success"], antwort
    assert antwort["error"]["code"] == "ordner_belegt"
    assert antwort["error"]["message"] == f"custom_components/{domain}"
    # Schluessel + Platzhalter reisen mit -- das Panel uebersetzt selbst.
    assert antwort["error"]["translation_key"] == "ordner_belegt"
    assert antwort["error"]["translation_domain"] == "haigs"
    assert (
        antwort["error"]["translation_placeholders"]["pfad"]
        == f"custom_components/{domain}"
    )
    assert (ziel / "von_hand.py").exists()  # abgelehnt statt ueberschrieben

    antwort = await frage(
        client, 2, "haigs/installieren", storage_key=STORAGE_KEY, uebernehmen=True
    )
    assert antwort["success"], antwort
    assert antwort["result"]["installiert"] == "1.2.0"
    await hass.async_block_till_done()

    assert (ziel / "manifest.json").exists()
    assert not (ziel / "von_hand.py").exists()
    gespeichert = hass_storage[SCHLUESSEL]["data"]["stand"][STORAGE_KEY]
    assert gespeichert["pfad"] == f"custom_components/{domain}"
    assert gespeichert["installiert"] == "1.2.0"


async def test_installieren_ohne_entity(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage, hass_ws_client
) -> None:
    """Ein Schluessel ohne update-Entity: klare Ansage, kein Absturz."""
    speichern(hass_storage, [eintrag_daten()])
    sitzung_einpflanzen([herzschlag(), stammdaten(), releases(release_objekt("v1.2.0"))])
    await richten(hass, mock_eintrag())
    client = await hass_ws_client(hass)

    antwort = await frage(client, 1, "haigs/installieren", storage_key="gitlab@example:1")
    assert not antwort["success"]
    assert antwort["error"]["code"] == "nicht_mehr_da"
