"""Admin-Dienste von HAIGS fuer Automationen und Skripte."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.haigs import services as service_module
from custom_components.haigs.const import DOMAIN
from custom_components.haigs.deinstallation import (
    DeinstallationNichtMoeglich,
    NichtsInstalliert,
)
from tests_ha.test_m4b import (
    STORAGE_KEY,
    eintrag_daten,
    herzschlag,
    mock_eintrag,
    release_objekt,
    releases,
    richten,
    speichern,
    stammdaten,
)


async def _eingerichtet(hass, sitzung_einpflanzen, hass_storage):
    speichern(hass_storage, [eintrag_daten()])
    sitzung_einpflanzen(
        [herzschlag(), stammdaten(), releases(release_objekt("v1.2.0"))]
    )
    mock = mock_eintrag()
    await richten(hass, mock)
    return mock, hass.data[DOMAIN][mock.entry_id]


async def test_drei_admin_dienste_werden_registriert(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    await _eingerichtet(hass, sitzung_einpflanzen, hass_storage)

    assert hass.services.has_service(DOMAIN, "install")
    assert hass.services.has_service(DOMAIN, "remove")
    assert hass.services.has_service(DOMAIN, "check_now")


async def test_install_nutzt_die_update_entity_mit_version_und_uebernehmen(
    hass: HomeAssistant,
    sitzung_einpflanzen,
    hass_storage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, laufzeit = await _eingerichtet(hass, sitzung_einpflanzen, hass_storage)
    entity = laufzeit.update_entities[STORAGE_KEY]
    installieren = AsyncMock()
    monkeypatch.setattr(entity, "installiere", installieren)

    await hass.services.async_call(
        DOMAIN,
        "install",
        {"repository": STORAGE_KEY, "version": "v1.1.0", "uebernehmen": True},
        blocking=True,
    )

    installieren.assert_awaited_once_with("v1.1.0", uebernehmen=True)


async def test_install_ohne_version_nutzt_neueste_version(
    hass: HomeAssistant,
    sitzung_einpflanzen,
    hass_storage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, laufzeit = await _eingerichtet(hass, sitzung_einpflanzen, hass_storage)
    entity = laufzeit.update_entities[STORAGE_KEY]
    installieren = AsyncMock()
    monkeypatch.setattr(entity, "installiere", installieren)

    await hass.services.async_call(
        DOMAIN, "install", {"repository": STORAGE_KEY}, blocking=True
    )

    installieren.assert_awaited_once_with(None, uebernehmen=False)


async def test_install_unbekanntes_repository_meldet_uebersetzten_fehler(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    await _eingerichtet(hass, sitzung_einpflanzen, hass_storage)

    with pytest.raises(HomeAssistantError) as fehler:
        await hass.services.async_call(
            DOMAIN, "install", {"repository": "gitlab@example:404"}, blocking=True
        )

    assert fehler.value.translation_key == "repository_nicht_gefunden"
    assert fehler.value.translation_placeholders["repository"] == "gitlab@example:404"


async def test_remove_ohne_dateien_entfernt_nur_die_beobachtung(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    _, laufzeit = await _eingerichtet(hass, sitzung_einpflanzen, hass_storage)

    await hass.services.async_call(
        DOMAIN, "remove", {"repository": STORAGE_KEY}, blocking=True
    )

    assert not laufzeit.eintraege.vorhanden(STORAGE_KEY)


async def test_remove_mit_dateien_behandelt_nichts_installiert_wie_optionsdialog(
    hass: HomeAssistant,
    sitzung_einpflanzen,
    hass_storage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, laufzeit = await _eingerichtet(hass, sitzung_einpflanzen, hass_storage)
    deinstallieren = AsyncMock(side_effect=NichtsInstalliert("nichts installiert"))
    monkeypatch.setattr(service_module, "deinstalliere_eintrag", deinstallieren)

    await hass.services.async_call(
        DOMAIN,
        "remove",
        {"repository": STORAGE_KEY, "dateien_deinstallieren": True},
        blocking=True,
    )

    deinstallieren.assert_awaited_once()
    assert not laufzeit.eintraege.vorhanden(STORAGE_KEY)


async def test_remove_deinstallationsfehler_laesst_repository_stehen(
    hass: HomeAssistant,
    sitzung_einpflanzen,
    hass_storage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, laufzeit = await _eingerichtet(hass, sitzung_einpflanzen, hass_storage)
    deinstallieren = AsyncMock(
        side_effect=DeinstallationNichtMoeglich("Dateien konnten nicht entfernt werden")
    )
    monkeypatch.setattr(service_module, "deinstalliere_eintrag", deinstallieren)

    with pytest.raises(HomeAssistantError) as fehler:
        await hass.services.async_call(
            DOMAIN,
            "remove",
            {"repository": STORAGE_KEY, "dateien_deinstallieren": True},
            blocking=True,
        )

    assert fehler.value.translation_key == "deinstallation_fehlgeschlagen"
    assert laufzeit.eintraege.vorhanden(STORAGE_KEY)


async def test_check_now_ruft_den_gemeinsamen_frischlauf_auf(
    hass: HomeAssistant,
    sitzung_einpflanzen,
    hass_storage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _eingerichtet(hass, sitzung_einpflanzen, hass_storage)
    frischlauf = AsyncMock(return_value={})
    monkeypatch.setattr(service_module, "erneuern", frischlauf)

    await hass.services.async_call(DOMAIN, "check_now", {}, blocking=True)

    frischlauf.assert_awaited_once_with(hass)
