"""Admin-Dienste fuer Automationen und Skripte."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_register_admin_service

from .const import DOMAIN
from .deinstallation import (
    DeinstallationNichtMoeglich,
    NichtsInstalliert,
    deinstalliere_eintrag,
)
from .websocket_api import erneuern

INSTALL_SCHEMA = vol.Schema(
    {
        vol.Required("repository"): str,
        vol.Optional("version"): str,
        vol.Optional("uebernehmen", default=False): bool,
    }
)
REMOVE_SCHEMA = vol.Schema(
    {
        vol.Required("repository"): str,
        vol.Optional("dateien_deinstallieren", default=False): bool,
    }
)
CHECK_NOW_SCHEMA = vol.Schema({})


def _fehler(schluessel: str, **platzhalter: str) -> HomeAssistantError:
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key=schluessel,
        translation_placeholders=platzhalter,
    )


def _repository_finden(hass: HomeAssistant, suchwert: str):
    """Liest das Repository per stabilem Schluessel oder eindeutiger Anzeige."""
    treffer = []
    for laufzeit in hass.data.get(DOMAIN, {}).values():
        for eintrag in laufzeit.eintraege.alle():
            entity = getattr(laufzeit, "update_entities", {}).get(eintrag.storage_key)
            aliases = {
                eintrag.storage_key,
                eintrag.identitaet.full_name,
                eintrag.anzeigename,
            }
            if entity is not None and getattr(entity, "entity_id", None):
                aliases.add(entity.entity_id)
            if suchwert in aliases:
                treffer.append((laufzeit, eintrag))
    if not treffer:
        raise _fehler("repository_nicht_gefunden", repository=suchwert)
    if len(treffer) > 1:
        raise _fehler("repository_mehrdeutig", repository=suchwert)
    return treffer[0]


def async_register_services(hass: HomeAssistant) -> None:
    """Registriert die drei admin-only Dienste der Integration."""

    async def install(call: ServiceCall) -> None:
        laufzeit, eintrag = _repository_finden(hass, str(call.data["repository"]))
        entity = getattr(laufzeit, "update_entities", {}).get(eintrag.storage_key)
        if entity is None:
            raise _fehler(
                "repository_ohne_update_entity",
                repository=str(call.data["repository"]),
            )
        await entity.installiere(
            call.data.get("version") or None,
            uebernehmen=bool(call.data.get("uebernehmen", False)),
        )

    async def remove(call: ServiceCall) -> None:
        suchwert = str(call.data["repository"])
        laufzeit, eintrag = _repository_finden(hass, suchwert)
        schluessel = eintrag.storage_key
        if bool(call.data.get("dateien_deinstallieren", False)):
            try:
                await deinstalliere_eintrag(hass, laufzeit, eintrag, schluessel)
            except NichtsInstalliert:
                # Wie im Optionsdialog: ohne installierten Stand gibt es
                # nichts zu loeschen; die Beobachtung darf trotzdem weg.
                pass
            except DeinstallationNichtMoeglich as fehler:
                raise _fehler(
                    "deinstallation_fehlgeschlagen", grund=str(fehler)
                ) from fehler

        entfernt = await laufzeit.eintraege.entfernen(schluessel)
        lager = getattr(laufzeit, "lager", None)
        if lager is not None:
            await lager.zeile_weg(entfernt)

    async def check_now(call: ServiceCall) -> None:
        await erneuern(hass)

    async_register_admin_service(
        hass, DOMAIN, "install", install, schema=INSTALL_SCHEMA
    )
    async_register_admin_service(
        hass, DOMAIN, "remove", remove, schema=REMOVE_SCHEMA
    )
    async_register_admin_service(
        hass, DOMAIN, "check_now", check_now, schema=CHECK_NOW_SCHEMA
    )
