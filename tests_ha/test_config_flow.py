"""Der Einrichtungsdialog auf der Attrappe -- der echte Weg, ohne Netz."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
import voluptuous as vol
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.haigs.aktualisierer import _kennung
from custom_components.haigs.const import (
    CONF_ABSTAND_MINUTEN,
    CONF_HOST,
    CONF_PROVIDER,
    CONF_TOKEN,
    DOMAIN,
    HERZSCHLAG_VERSATZ_SEK,
)
from custom_components.haigs.eintraege import (
    CONF_ADRESSE,
    CONF_DATEIEN_DEINSTALLIEREN,
    CONF_ENTFERNEN,
    CONF_KATEGORIE,
)
from tests.attrappe import Aufzeichnung, projekt

#: Ein gespeicherter Eintrag, wie ihn Stufe M3 ablegt.
EINTRAG = {
    "provider": "gitlab",
    "host": "gitlab.example.net",
    "provider_id": "789012",
    "full_name": "foo/bar",
    "kategorie": "integration",
    "hinzugefuegt_am": "2026-09-03T20:00:00+00:00",
}


def antwort(anzahl: int = 1) -> Aufzeichnung:
    """Eine Topic-Suche, die ``anzahl`` Projekte meldet."""
    return Aufzeichnung(
        text=json.dumps([projekt() for _ in range(anzahl)]), kopfzeilen={}
    )


def forgejo_antwort(anzahl: int = 1) -> Aufzeichnung:
    """Eine Familien-Suche (API v1), die ``anzahl`` Projekte meldet.

    Gitea wie Forgejo antworten auf ``/repos/search`` mit einem Mantel
    um die Treffer (``data``) -- nicht mit der nackten Liste wie GitLab.
    """
    treffer = {
        "id": 4711,
        "full_name": "foo/bar",
        "description": "ein Testprojekt",
        "default_branch": "main",
        "topics": ["hacs"],
        "stars_count": 7,
        "open_issues_count": 2,
        "archived": False,
        "html_url": "https://gitea.example/foo/bar",
        "avatar_url": "",
    }
    return Aufzeichnung(
        text=json.dumps({"ok": True, "data": [treffer for _ in range(anzahl)]}),
        kopfzeilen={},
    )


async def test_dialog_erscheint(hass: HomeAssistant) -> None:
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "user"
    assert ergebnis["errors"] == {}


async def test_dialog_zeigt_den_zertifikats_schalter(
    hass: HomeAssistant,
) -> None:
    """#26: der Schalter steht im Dialog und ist standardmaessig AN."""
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    schema: vol.Schema = ergebnis["data_schema"]
    felder = {
        naehe.key if hasattr(naehe, "key") else naehe: naehe for naehe in schema.schema
    }
    assert "verify_ssl" in felder
    # Standardmaessig an: ein unangetasteter Dialog prueft das Zertifikat.
    schluessel = felder["verify_ssl"]
    assert schluessel.default() is True


async def test_verbindung_gelingt(hass: HomeAssistant, sitzung_einpflanzen) -> None:
    # Zwei Antworten: eine fuer die Pruefung im Dialog, eine fuer den
    # ersten Herzschlag -- Home Assistant richtet den Eintrag nach dem
    # Dialog sofort ein.
    attrappe = sitzung_einpflanzen([antwort(), antwort()])

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert ergebnis["title"] == "gitlab.example.net"
    assert ergebnis["data"] == {
        CONF_HOST: "gitlab.example.net",
        CONF_PROVIDER: "gitlab",
        CONF_TOKEN: "",
        "schema": "https",
        "verify_ssl": True,
        "sprache": "de",
    }
    assert len(attrappe.abrufe) == 2
    assert attrappe.abrufe[0][0].startswith("https://gitlab.example.net/api/v4/projects")
    # Ohne Token reist keine Berechtigungskopfzeile.
    assert "Authorization" not in (attrappe.abrufe[0][2] or {})
    # Ohne Umschalten bleibt der Zertifikats-Weg der gepruefte (#26).
    assert attrappe.sitzungs_wahl == [True, True]
    # Der Eintrag steht: Dialog und erster Herzschlag sind beide durch.
    eintraege = hass.config_entries.async_entries(DOMAIN)
    assert len(eintraege) == 1
    assert eintraege[0].state is ConfigEntryState.LOADED


async def test_verbindung_ueber_http(hass: HomeAssistant, sitzung_einpflanzen) -> None:
    """GitHub #1: ein ausdrueckliches http:// bleibt http -- Dialog und Herzschlag."""
    attrappe = sitzung_einpflanzen([antwort(), antwort()])
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "http://gitlab.lan:8080", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert ergebnis["title"] == "gitlab.lan:8080"
    assert ergebnis["data"]["host"] == "gitlab.lan:8080"
    assert ergebnis["data"]["schema"] == "http"
    assert len(attrappe.abrufe) == 2
    for url, *_ in attrappe.abrufe:
        assert url.startswith("http://gitlab.lan:8080/api/v4/")


async def test_http_forge_bekommt_das_token(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Codex C03, Befund 5: die http-Forge mit Token — der schemalose
    Speicher-Host galt im Klienten still als https (Port 443), die echte
    URL traegt Port 80, und das Authorization-Kopf fehlte still. Der
    token_host reist jetzt mit dem Schema des Eintrags."""
    attrappe = sitzung_einpflanzen([antwort(0), antwort(0)])

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {
            CONF_HOST: "http://gitlab.lan:8080",
            CONF_PROVIDER: "gitlab",
            CONF_TOKEN: "geheimes-ding",
        },
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert ergebnis["data"]["schema"] == "http"
    assert attrappe.abrufe, "die Probe hat nie gefragt"
    # DAS GESETZ: jeder Abruf zum eigenen http-Host traegt das Token —
    # wie viele es sind (Probe, Version, ...) entscheidet der Ablauf,
    # nicht der Test.
    for url, _, kopfzeilen in attrappe.abrufe:
        assert url.startswith("http://gitlab.lan:8080/api/v4/")
        assert (kopfzeilen or {}).get("Authorization") == "Bearer geheimes-ding"


async def test_selbstsignierte_instanz(hass: HomeAssistant, sitzung_einpflanzen) -> None:
    """#26: der Schalter aus -- Probe im Dialog UND Eintrag ohne Pruefung.

    Der Dialog koennte die Verbindung an der geprueften Sitzung messen
    und eine real stehende selbstsignierte Instanz verneinen -- genau
    das fiel Chance-konstruktion/ha-haigs#1 auf. Deshalb nehmen die
    Probe und der gerichtete Eintrag denselben ungeprueften Weg.
    """
    attrappe = sitzung_einpflanzen([antwort(), antwort()])
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {
            CONF_HOST: "gitlab.example.net",
            CONF_PROVIDER: "gitlab",
            CONF_TOKEN: "",
            "verify_ssl": False,
        },
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert ergebnis["data"]["verify_ssl"] is False
    # Beide Sitzungs-Griffe -- Probe im Dialog, Richten des Eintrags --
    # gingen den ungeprueften Weg: GEMESSEN, nicht behauptet.
    assert attrappe.sitzungs_wahl == [False, False]
    # Der Eintrag steht trotzdem: Herzschlag durch die Attrappe.
    eintraege = hass.config_entries.async_entries(DOMAIN)
    assert eintraege[0].state is ConfigEntryState.LOADED


async def test_http_ohne_tls_kennt_keine_ungepruefte_sitzung(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """#26: ueber http:// gibt es kein Zertifikat -- der Schalter bleibt ohne Wirkung.

    Ein http-Eintrag mit abgeschalteter Pruefung darf nicht etwa die
    ungepruefte Sitzung oeffnen: dort laeuft nichts zu verifizieren,
    und die gemeinsame gepruefte Sitzung bleibt der ehrliche Weg.
    """
    attrappe = sitzung_einpflanzen([antwort(), antwort()])
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {
            CONF_HOST: "http://gitlab.lan:8080",
            CONF_PROVIDER: "gitlab",
            CONF_TOKEN: "",
            "verify_ssl": False,
        },
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert ergebnis["data"]["verify_ssl"] is False
    # Weder die Probe noch der Eintrag nehmen die ungepruefte Sitzung.
    assert attrappe.sitzungs_wahl == [True, True]


async def test_probe_holt_hoechstens_eine_seite(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Der Dialog beweist die Verbindung -- er inventarisiert sie nicht.

    Vorher rief die Pruefung ``suche_nach_topic()`` ohne Grenze auf:
    ``per_page=100``, und der HTTP-Zugang verfolgte ``X-Next-Page`` bis
    zu 200 Seiten weiter. Gegen eine grosse Instanz -- gitlab.com steht
    als Vorgabe im Formular -- holte ein Klick auf "Absenden" im
    schlimmsten Fall zwanzigtausend Projekte, bevor der Dialog
    antwortete (Issue #11, Befund b).

    Geprueft wird deshalb beides: die kleine Seite UND dass keine
    Folgeseite geholt wird, obwohl der Anbieter eine anbietet.
    """
    attrappe = sitzung_einpflanzen(
        [
            Aufzeichnung(
                text=json.dumps([projekt() for _ in range(1)]),
                kopfzeilen={"X-Next-Page": "2"},
            ),
            antwort(),  # fuer den ersten Herzschlag nach dem Dialog
        ]
    )

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    url, params, _ = attrappe.abrufe[0]
    assert params["per_page"] == "1", "die Probe darf nur einen Eintrag anfordern"
    # Zwei Abrufe insgesamt: Dialog und Herzschlag. Waere die Folgeseite
    # geholt worden, stuenden hier drei.
    assert len(attrappe.abrufe) == 2


async def test_token_reist_als_kopfzeile(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    attrappe = sitzung_einpflanzen([antwort(0)])

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {
            CONF_HOST: "gitlab.example.net",
            CONF_PROVIDER: "gitlab",
            CONF_TOKEN: "geheimes-ding",
        },
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert attrappe.abrufe[0][2]["Authorization"] == "Bearer geheimes-ding"


async def test_eingefuegter_link_wird_zum_host(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    sitzung_einpflanzen([antwort()])

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {
            CONF_HOST: "https://GitLab.Example.Net/gruppe/projekt",
            CONF_PROVIDER: "gitlab",
            CONF_TOKEN: "",
        },
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert ergebnis["data"][CONF_HOST] == "gitlab.example.net"


async def test_token_fehlt_gibt_verstaendliche_meldung(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    sitzung_einpflanzen(
        [
            Aufzeichnung(
                status=401,
                text=json.dumps({"message": "401 Unauthorized"}),
                kopfzeilen={},
            )
        ]
    )

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["errors"] == {"base": "token_reicht_nicht"}


async def test_anderer_fehler_gibt_verstaendliche_meldung(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    sitzung_einpflanzen([Aufzeichnung(status=500, text="kaputt", kopfzeilen={})])

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["errors"] == {"base": "verbindung_fehlgeschlagen"}


async def test_toter_host_gibt_verstaendliche_meldung(
    hass: HomeAssistant, tote_sitzung
) -> None:
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["errors"] == {"base": "host_nicht_erreichbar"}


async def test_derselbe_host_nur_einmal(hass: HomeAssistant, sitzung_einpflanzen) -> None:
    sitzung_einpflanzen([antwort()])
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY

    sitzung_einpflanzen([antwort()])
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.ABORT
    assert ergebnis["reason"] == "already_configured"


async def dialog_und_eintrag(
    hass: HomeAssistant, sitzung_einpflanzen, aufzeichnungen: list[Aufzeichnung]
):
    """Richtet den Eintrag per Dialog und liefert ihn mit der Attrappe.

    Alle Aufzeichnungen gehoeren in EINEN Aufruf: der Forge der Laufzeit
    behaelt die Attrappe, die ihm beim Richten gereicht wurde.
    """
    attrappe = sitzung_einpflanzen(aufzeichnungen)
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()
    mock = hass.config_entries.async_entries(DOMAIN)[0]
    assert mock.state is ConfigEntryState.LOADED
    return mock, attrappe


async def menue_waehlen(hass: HomeAssistant, mock, wahl: str):
    """Startet den Optionsfluss und waehlt einen Menuepunkt."""
    ergebnis = await hass.config_entries.options.async_init(mock.entry_id)
    assert ergebnis["type"] is FlowResultType.MENU
    return await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {"next_step_id": wahl}
    )


def projekt_als_antwort(**felder) -> Aufzeichnung:
    """Ein einzelnes Projekt, wie es die Projects-API liefert."""
    return Aufzeichnung(text=json.dumps(projekt(**felder)), kopfzeilen={})


# -- Nachschau zu #13: Leerpruefung VOR dem Verbindungsversuch ---------


async def test_leerer_host_ohne_verbindung(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    attrappe = sitzung_einpflanzen([])

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"], {CONF_HOST: "", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""}
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["errors"] == {"base": "host_leer"}
    # Wichtig ist das NICHT-Geschehene: keine einzige Anfrage.
    assert attrappe.abrufe == []


# -- Die Schmiede im Dialog --------------------------------------------


def version_frage(antwort_text: str) -> Aufzeichnung:
    """Die Antwort auf eine Versionfrage (``/api/v*/version``)."""
    return Aufzeichnung(text=json.dumps({"version": antwort_text}), kopfzeilen={})


def weg_404() -> Aufzeichnung:
    """Ein 404, wie jede Forge es auf einen Pfad ohne Tor meldet."""
    return Aufzeichnung(
        status=404, text=json.dumps({"message": "404 Not Found"}), kopfzeilen={}
    )


async def test_auto_erkent_gitlab(hass: HomeAssistant, sitzung_einpflanzen) -> None:
    """auto fragt zuerst die GitLab-Versionfrage -- das offene Tor nennt den Namen."""
    attrappe = sitzung_einpflanzen(
        [version_frage("17.9.0"), antwort(), antwort()]  # Erkennung, Probe, Herzschlag
    )

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "auto", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert ergebnis["data"][CONF_PROVIDER] == "gitlab"
    assert attrappe.abrufe[0][0] == "https://gitlab.example.net/api/v4/version"
    assert len(attrappe.abrufe) == 3


async def test_erkennung_ohne_token_probe_mit_token(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Ticket #20: waehrend der Erkennung reist KEIN Token — der Host ist
    noch nicht als Forge bestaetigt, und 401/403 ist selbst eine Antwort.
    Erst die Probe danach (und spaeter der Eintrag) traegt es — und nur
    zum eigenen Host."""
    attrappe = sitzung_einpflanzen(
        [version_frage("17.9.0"), antwort(), antwort()]  # Erkennung, Probe, Herzschlag
    )

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {
            CONF_HOST: "gitlab.example.net",
            CONF_PROVIDER: "auto",
            CONF_TOKEN: "geheimer-lese-token",
        },
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    # Die Erkennung (Abruf 0) fragt ohne Token.
    assert "Authorization" not in (attrappe.abrufe[0][2] or {})
    # Probe und erster Herzschlag tragen es — jeder Abruf zum eigenen Host.
    assert len(attrappe.abrufe) == 3
    for url, _, kopfzeilen in attrappe.abrufe[1:]:
        assert url.startswith("https://gitlab.example.net/")
        assert (kopfzeilen or {}).get("Authorization") == ("Bearer geheimer-lese-token")


async def test_auto_erkent_forgejo(hass: HomeAssistant, sitzung_einpflanzen) -> None:
    """Forgejo nennt die eigene Nummer (ab v7, 2024) -- die reicht."""
    attrappe = sitzung_einpflanzen(
        [
            weg_404(),
            version_frage("13.0.1+gitea-1.22.0"),
            forgejo_antwort(),
            forgejo_antwort(),
        ]
    )

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "forgejo.example.net", CONF_PROVIDER: "auto", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert ergebnis["data"][CONF_PROVIDER] == "forgejo"
    # Die Erkennung: Versionfrage GitLab (404), dann Familie (Nummer 13).
    assert attrappe.abrufe[0][0].endswith("/api/v4/version")
    assert attrappe.abrufe[1][0] == "https://forgejo.example.net/api/v1/version"
    # Die Probe lief durch die Forgejo-Schmiede: das Familien-Tor.
    assert attrappe.abrufe[2][0] == "https://forgejo.example.net/api/v1/repos/search"


async def test_auto_erkent_gitea(hass: HomeAssistant, sitzung_einpflanzen) -> None:
    """Giteas 1.x trennt nichts -- die Startseite nennt den Namen."""
    attrappe = sitzung_einpflanzen(
        [
            weg_404(),
            version_frage("1.23.8"),
            Aufzeichnung(
                rohbytes=b"<html><footer>Powered by Gitea</footer></html>",
                kopfzeilen={},
            ),
            forgejo_antwort(),
            forgejo_antwort(),
        ]
    )

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitea.example.net", CONF_PROVIDER: "auto", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert ergebnis["data"][CONF_PROVIDER] == "gitea"
    # Das Plaedoyer der Startseite stand zwischen Familie und Probe.
    assert attrappe.abrufe[2][0] == "https://gitea.example.net/"
    # Und die Probe lief durch die Gitea-Tochter: sie allein schickt topic=true.
    url, parameter, _ = attrappe.abrufe[3]
    assert url == "https://gitea.example.net/api/v1/repos/search"
    assert parameter.get("topic") == "true"


async def test_auto_ohne_anbieter_bittet_um_die_hand(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Antwortet dort niemand: der ehrliche Fehler, kein geratenes GitLab."""
    sitzung_einpflanzen([weg_404(), weg_404()])

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gibts.net.example", CONF_PROVIDER: "auto", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["errors"] == {"base": "anbieter_unerkannt"}


async def test_unbekannter_anbieter_ist_ein_formfehler(
    hass: HomeAssistant,
) -> None:
    """Ein erfundener Name kommt gar nicht erst in den Schritt.

    Das Formular selbst weisst ihn zurueck (vol.In): die Schmiede
    sieht ihn nie, das Netz erst recht nicht. Das hier haelt die
    Auswahl fest, die das Formular anbietet -- auto und die drei
    Schmieden, und nichts sonst.
    """
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert ergebnis["type"] is FlowResultType.FORM
    schema = ergebnis["data_schema"]

    with pytest.raises(vol.Invalid):
        schema({"host": "gitea.example.net", "provider": "hub", "token": ""})

    for name in ("auto", "gitlab", "forgejo", "gitea"):
        gereinigt = schema({"host": "x.example", "provider": name, "token": ""})
        assert gereinigt["provider"] == name


# -- Optionsmenue ------------------------------------------------------


async def test_options_menue_erscheint(hass: HomeAssistant, sitzung_einpflanzen) -> None:
    mock, _ = await dialog_und_eintrag(hass, sitzung_einpflanzen, [antwort(), antwort()])

    ergebnis = await hass.config_entries.options.async_init(mock.entry_id)

    assert ergebnis["type"] is FlowResultType.MENU
    assert ergebnis["step_id"] == "init"
    assert set(ergebnis["menu_options"]) == {
        "abstand",
        "entwickler",
        "repository",
        "eintraege",
        "katalog",
        "karten",
        "installation",
        "sprache",
    }


async def test_abstand_ueber_das_menue(hass: HomeAssistant, sitzung_einpflanzen) -> None:
    # Dritte Antwort fuer den Fall, dass der Eintrag neu gerichtet wird.
    mock, _ = await dialog_und_eintrag(
        hass, sitzung_einpflanzen, [antwort(), antwort(), antwort()]
    )

    ergebnis = await menue_waehlen(hass, mock, "abstand")
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "abstand"

    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {CONF_ABSTAND_MINUTEN: 30}
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    koordinator = hass.data[DOMAIN][mock.entry_id].koordinator
    assert koordinator.update_interval == timedelta(
        minutes=30, seconds=HERZSCHLAG_VERSATZ_SEK
    )


async def test_entwicklermodus_ueber_das_menue(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Der Schalter steht im Menue und laesst den Abstand stehen."""
    mock, _ = await dialog_und_eintrag(
        hass, sitzung_einpflanzen, [antwort(), antwort(), antwort(), antwort()]
    )
    hass.config_entries.async_update_entry(mock, options={CONF_ABSTAND_MINUTEN: 30})
    await hass.async_block_till_done()

    ergebnis = await menue_waehlen(hass, mock, "entwickler")
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "entwickler"

    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {"entwicklermodus": True}
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert mock.options["entwicklermodus"] is True
    assert mock.options[CONF_ABSTAND_MINUTEN] == 30


async def test_sprache_ueber_das_menue(hass: HomeAssistant, sitzung_einpflanzen) -> None:
    """Issue #34: Deutsch ist voreingestellt, English laesst sich waehlen."""
    mock, _ = await dialog_und_eintrag(
        hass, sitzung_einpflanzen, [antwort(), antwort(), antwort(), antwort()]
    )
    hass.config_entries.async_update_entry(mock, options={CONF_ABSTAND_MINUTEN: 30})
    await hass.async_block_till_done()

    ergebnis = await menue_waehlen(hass, mock, "sprache")
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "sprache"

    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {"sprache": "en"}
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert mock.options["sprache"] == "en"
    assert mock.options[CONF_ABSTAND_MINUTEN] == 30


# -- Offizielle HACS-Repos als Quelle -------------------------------------


def katalog_einpflanzen(attrappe) -> None:
    """Die Sitzung antwortet auf die Katalog-Adressen nach Adresse.

    Alles andere laeuft wie bisher aus den aufgezeichneten Antworten
    (und danach mit einer leeren Suche) -- so ist es egal, wie viele
    Laeufe die Optionsaenderung des anderen Eintrags auslost.
    """
    zeilen = {
        "integration": {
            "101": {
                "full_name": "foo/ha-bar",
                "description": "Eine Integration",
                "domain": "bar",
                "stargazers_count": 5,
                "downloads": 1234,
                "last_version": "1.2.3",
                "last_updated": "2026-09-01T10:00:00Z",
                "topics": [],
            }
        },
        "plugin": {},
        "theme": {},
    }
    original = attrappe.get

    async def get(url, params=None, headers=None):
        for kategorie, inhalt in zeilen.items():
            if f"data-v2.hacs.xyz/{kategorie}/" in url:
                attrappe.abrufe.append((url, params, headers))
                return Aufzeichnung(text=json.dumps(inhalt), kopfzeilen={})
        if not attrappe.aufzeichnungen:
            attrappe.aufzeichnungen.append(antwort())
        return await original(url, params, headers)

    attrappe.get = get


async def test_katalog_ein_und_ausschalten(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Der Schalter legt den Katalog-Eintrag an und entfernt ihn wieder."""
    mock, attrappe = await dialog_und_eintrag(
        hass, sitzung_einpflanzen, [antwort(), antwort()]
    )
    katalog_einpflanzen(attrappe)
    hass.config_entries.async_update_entry(mock, options={CONF_ABSTAND_MINUTEN: 30})
    await hass.async_block_till_done()

    ergebnis = await menue_waehlen(hass, mock, "katalog")
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "katalog"
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {"katalog_anzeigen": True}
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    # Die anderen Optionen bleiben stehen.
    assert mock.options[CONF_ABSTAND_MINUTEN] == 30
    katalog = [
        e
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.entry_id != mock.entry_id
    ]
    assert len(katalog) == 1
    assert katalog[0].data[CONF_HOST] == "github.com"
    assert katalog[0].data[CONF_PROVIDER] == "github"
    assert katalog[0].state is ConfigEntryState.LOADED
    assert hass.data[DOMAIN][katalog[0].entry_id].forge.provider == "github"

    # Zweiter Durchgang: der Schalter steht auf "an", ausschalten entfernt.
    ergebnis = await menue_waehlen(hass, mock, "katalog")
    assert ergebnis["data_schema"]({})["katalog_anzeigen"] is True
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {"katalog_anzeigen": False}
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert [e.entry_id for e in hass.config_entries.async_entries(DOMAIN)] == [
        mock.entry_id
    ]


async def test_katalog_eintrag_hat_ein_eigenes_menue(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Kein Entwicklermodus, aber eigene GitHub-Adressen und ein Token (#38)."""
    katalog_einpflanzen(sitzung_einpflanzen([]))
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "import"}, data={}
    )
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    eintrag = hass.config_entries.async_entries(DOMAIN)[0]

    menue = await hass.config_entries.options.async_init(eintrag.entry_id)
    assert set(menue["menu_options"]) == {
        "abstand",
        "repository",
        "github_token",
        "katalog",
        "eintraege",
        "karten",
        "installation",
        "sprache",
    }

    # Ein zweiter Import legt keinen zweiten Eintrag an.
    nochmal = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "import"}, data={}
    )
    assert nochmal["type"] is FlowResultType.ABORT


# -- Eigene GitHub-Repositories (Issue #38) ------------------------------

GITHUB_REPO = {
    "id": 555,
    "full_name": "Eigen/ha-neu",
    "description": "Nicht im Katalog",
    "default_branch": "main",
    "topics": ["hacs-plugin"],
    "html_url": "https://github.com/Eigen/ha-neu",
}


def github_api_einpflanzen(attrappe, antworten: dict[str, Aufzeichnung]) -> None:
    """Die Sitzung beantwortet Adressen der GitHub-API nach Teilstueck."""
    original = attrappe.get

    async def get(url, params=None, headers=None):
        for stueck, aufzeichnung in antworten.items():
            if url.startswith("https://api.github.com") and stueck in url:
                attrappe.abrufe.append((url, params, headers))
                return aufzeichnung
        return await original(url, params, headers)

    attrappe.get = get


async def katalog_eintrag(hass: HomeAssistant, sitzung_einpflanzen, api=None):
    attrappe = sitzung_einpflanzen([])
    katalog_einpflanzen(attrappe)
    github_api_einpflanzen(attrappe, api or {})
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "import"}, data={}
    )
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return hass.config_entries.async_entries(DOMAIN)[0], attrappe


async def test_eigenes_github_repo_hinzufuegen(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    roh = Aufzeichnung(text=json.dumps(GITHUB_REPO), kopfzeilen={})
    eintrag, attrappe = await katalog_eintrag(
        hass,
        sitzung_einpflanzen,
        {"/repos/Eigen/ha-neu": roh, "/repositories/555": roh},
    )

    ergebnis = await menue_waehlen(hass, eintrag, "repository")
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {CONF_ADRESSE: "https://github.com/Eigen/ha-neu"}
    )
    await hass.async_block_till_done()
    assert ergebnis["step_id"] == "kategorie"
    for feld in ergebnis["data_schema"].schema:
        if feld.schema == CONF_KATEGORIE:
            vorbelegung = feld.default() if callable(feld.default) else feld.default
            assert vorbelegung == "plugin"

    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {CONF_KATEGORIE: "plugin"}
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    gespeichert = hass_storage["haigs.github_com"]["data"]["eintraege"]
    assert gespeichert[0]["storage_key"] == "github@github.com:555"
    # Ohne Token reist keine Authorization-Kopfzeile zur API.
    api = [a for a in attrappe.abrufe if a[0].startswith("https://api.github.com")]
    assert api and all("Authorization" not in (a[2] or {}) for a in api)


async def test_github_ratenlimit_wird_benannt(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    gesperrt = Aufzeichnung(
        status=403,
        text="",
        kopfzeilen={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1796000400"},
    )
    eintrag, _ = await katalog_eintrag(
        hass, sitzung_einpflanzen, {"/repos/Eigen/ha-neu": gesperrt}
    )
    ergebnis = await menue_waehlen(hass, eintrag, "repository")
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {CONF_ADRESSE: "https://github.com/Eigen/ha-neu"}
    )
    assert ergebnis["errors"] == {"base": "ratenlimit"}
    assert ergebnis["description_placeholders"]["zeit"] == "01:00"


async def test_github_token_wird_gespeichert_und_entfernt(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    eintrag, _ = await katalog_eintrag(hass, sitzung_einpflanzen)

    ergebnis = await menue_waehlen(hass, eintrag, "github_token")
    assert ergebnis["step_id"] == "github_token"
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {"token": "  geheim  "}
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert eintrag.data["token"] == "geheim"
    assert eintrag.state is ConfigEntryState.LOADED

    ergebnis = await menue_waehlen(hass, eintrag, "github_token")
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {"token": ""}
    )
    await hass.async_block_till_done()
    assert eintrag.data["token"] == ""


# -- Repository hinzufuegen ---------------------------------------------


async def test_repository_hinzufuegen(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    mock, attrappe = await dialog_und_eintrag(
        hass,
        sitzung_einpflanzen,
        [antwort(), antwort(), projekt_als_antwort(), antwort()],
    )

    ergebnis = await menue_waehlen(hass, mock, "repository")
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "repository"

    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"],
        {CONF_ADRESSE: "https://gitlab.example.net/foo/bar"},
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "kategorie"
    assert ergebnis["description_placeholders"]["name"] == "foo/bar*lab"
    # Der Blick ging durch die API, an das echte Projekt.
    assert "foo%2Fbar" in attrappe.abrufe[2][0]

    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {CONF_KATEGORIE: "integration"}
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY

    laufzeit = hass.data[DOMAIN][mock.entry_id]
    assert len(laufzeit.eintraege) == 1
    assert laufzeit.eintraege.alle()[0].anzeigename == "foo/bar*lab"
    gespeichert = hass_storage["haigs.gitlab_example_net"]["data"]["eintraege"]
    assert gespeichert[0]["storage_key"] == "gitlab@gitlab.example.net:789012"
    assert gespeichert[0]["kategorie"] == "integration"


async def test_kategorie_vorbelegung_aus_topic(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    mock, _ = await dialog_und_eintrag(
        hass,
        sitzung_einpflanzen,
        [antwort(), antwort(), projekt_als_antwort(topics=("hacs", "hacs-plugin"))],
    )

    ergebnis = await menue_waehlen(hass, mock, "repository")
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"],
        {CONF_ADRESSE: "gitlab.example.net/foo/bar"},
    )
    await hass.async_block_till_done()

    assert ergebnis["step_id"] == "kategorie"
    for feld in ergebnis["data_schema"].schema:
        if feld.schema == CONF_KATEGORIE:
            vorbelegung = feld.default() if callable(feld.default) else feld.default
            assert vorbelegung == "plugin"


async def test_falsche_adresse_wird_benannt(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    mock, attrappe = await dialog_und_eintrag(
        hass, sitzung_einpflanzen, [antwort(), antwort()]
    )

    ergebnis = await menue_waehlen(hass, mock, "repository")
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {CONF_ADRESSE: "nur-text-ohne-pfad"}
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "repository"
    assert ergebnis["errors"] == {"base": "adresse_ungueltig"}
    assert len(attrappe.abrufe) == 2


async def test_anderer_host_wird_benannt(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    mock, attrappe = await dialog_und_eintrag(
        hass, sitzung_einpflanzen, [antwort(), antwort()]
    )

    ergebnis = await menue_waehlen(hass, mock, "repository")
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {CONF_ADRESSE: "https://other.example.net/foo/bar"}
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["errors"] == {"base": "anderer_host"}
    assert len(attrappe.abrufe) == 2


async def test_nicht_gefunden_wird_benannt(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    nicht_da = Aufzeichnung(
        status=404,
        text=json.dumps({"message": "404 Project Not Found"}),
        kopfzeilen={},
    )
    mock, _ = await dialog_und_eintrag(
        hass, sitzung_einpflanzen, [antwort(), antwort(), nicht_da]
    )

    ergebnis = await menue_waehlen(hass, mock, "repository")
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {CONF_ADRESSE: "gitlab.example.net/foo/bar"}
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["errors"] == {"base": "nicht_gefunden"}


async def test_doppeltes_repository_wird_abgewiesen(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    # Die fuenfte und sechste Aufzeichnung gehoeren dem M8-Lauf nach dem
    # Anlegen: erst die Stammdaten ueber die ID, dann die Releases (das
    # Anlegen des Eintrags stoesst sofort eine Update-Runde an,
    # update.py-Beobachter).
    mock, _ = await dialog_und_eintrag(
        hass,
        sitzung_einpflanzen,
        [
            antwort(),
            antwort(),
            projekt_als_antwort(),
            projekt_als_antwort(),
            Aufzeichnung(
                text=json.dumps(
                    [
                        {
                            "tag_name": "v1.0.0",
                            "name": "Version v1.0.0",
                            "description": "",
                            "released_at": "2026-09-01",
                            "assets": {},
                        }
                    ]
                ),
                kopfzeilen={},
            ),
            projekt_als_antwort(),
        ],
    )
    ergebnis = await menue_waehlen(hass, mock, "repository")
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {CONF_ADRESSE: "gitlab.example.net/foo/bar"}
    )
    await hass.async_block_till_done()
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {CONF_KATEGORIE: "integration"}
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY

    # Zweiter Anlauf mit derselben Adresse: abgewiesen, bevor angelegt wird.
    ergebnis = await menue_waehlen(hass, mock, "repository")
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {CONF_ADRESSE: "https://gitlab.example.net/foo/bar*lab"}
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["errors"] == {"base": "bereits_vorhanden"}
    laufzeit = hass.data[DOMAIN][mock.entry_id]
    assert len(laufzeit.eintraege) == 1


# -- Eintraege entfernen -------------------------------------------------


async def test_repository_entfernen(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    hass_storage["haigs.gitlab_example_net"] = {
        "version": 1,
        "minor_version": 1,
        "key": "haigs.gitlab_example_net",
        "data": {"eintraege": [dict(EINTRAG)]},
    }
    sitzung_einpflanzen([antwort(), antwort()])
    mock = MockConfigEntry(
        domain=DOMAIN,
        title="gitlab.example.net",
        data={CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
        unique_id="gitlab.example.net",
    )
    mock.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock.entry_id)
    await hass.async_block_till_done()

    ergebnis = await menue_waehlen(hass, mock, "eintraege")
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "eintraege"
    assert "foo/bar*lab (integration)" in ergebnis["description_placeholders"]["liste"]

    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"],
        {
            CONF_ENTFERNEN: "gitlab@gitlab.example.net:789012",
            CONF_DATEIEN_DEINSTALLIEREN: True,
        },
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert len(hass.data[DOMAIN][mock.entry_id].eintraege) == 0
    assert hass_storage["haigs.gitlab_example_net"]["data"]["eintraege"] == []


async def test_entfernen_ohne_eintraege_bricht_ab(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    mock, _ = await dialog_und_eintrag(hass, sitzung_einpflanzen, [antwort(), antwort()])

    ergebnis = await menue_waehlen(hass, mock, "eintraege")

    assert ergebnis["type"] is FlowResultType.ABORT
    assert ergebnis["reason"] == "liste_leer"


async def test_entfernen_mit_dateien_haelt_das_versprechen(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    """#24 Punkt 3: die Checkbox nimmt die Dateien wirklich mit.

    Dateien verschwinden VOR dem Eintrag (eine Transaktion: schlaegt
    die Deinstallation ab, bleibt der Eintrag), der Nachbar bleibt
    unberuehrt, der Stand vergisst Version und Weg, und die Integration
    bekommt ihren Neustart-Hinweis -- derselbe Weg, den der
    Panel-Befehl faehrt.
    """
    schluessel = "gitlab@gitlab.example.net:789012"
    hass_storage["haigs.gitlab_example_net"] = {
        "version": 1,
        "minor_version": 1,
        "key": "haigs.gitlab_example_net",
        "data": {
            "eintraege": [dict(EINTRAG)],
            "stand": {
                schluessel: {
                    "installiert": "v1.2.0",
                    "pfad": "custom_components/beispiel_integration",
                }
            },
        },
    }
    sitzung_einpflanzen([antwort(), antwort()])
    mock = MockConfigEntry(
        domain=DOMAIN,
        title="gitlab.example.net",
        data={CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
        unique_id="gitlab.example.net",
    )
    mock.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock.entry_id)
    await hass.async_block_till_done()

    ziel = Path(hass.config.config_dir) / "custom_components" / "beispiel_integration"
    ziel.mkdir(parents=True)
    (ziel / "manifest.json").write_text("{}", encoding="utf-8")
    nachbar = Path(hass.config.config_dir) / "custom_components" / "andere"
    nachbar.mkdir(parents=True)
    (nachbar / "manifest.json").write_text("{}", encoding="utf-8")

    ergebnis = await menue_waehlen(hass, mock, "eintraege")
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"],
        {CONF_ENTFERNEN: schluessel, CONF_DATEIEN_DEINSTALLIEREN: True},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert not ziel.exists()  # die Dateien sind mitgereist
    assert (nachbar / "manifest.json").exists()  # der Nachbar bleibt
    laufzeit = hass.data[DOMAIN][mock.entry_id]
    assert len(laufzeit.eintraege) == 0
    stand = hass_storage["haigs.gitlab_example_net"]["data"]["stand"][schluessel]
    assert stand["installiert"] == ""
    assert stand["pfad"] == ""
    register = issue_registry.async_get(hass)
    neustart = [
        kennung
        for (bereich, kennung) in register.issues
        if bereich == DOMAIN and kennung.startswith("neustart_")
    ]
    assert neustart == ["neustart_" + _kennung(schluessel)]


async def test_entfernen_mit_dateien_ohne_weg_bleibt_stehen(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    """Vor M4b installiert: kein Weg verzeichnet -- der Dialog bleibt ehrlich.

    Der Eintrag bleibt stehen (keine halbe Entfernung), der Fehler nennt
    den Grund, und die Checkbox abzuwaehlen ist der Ausweg.
    """
    schluessel = "gitlab@gitlab.example.net:789012"
    hass_storage["haigs.gitlab_example_net"] = {
        "version": 1,
        "minor_version": 1,
        "key": "haigs.gitlab_example_net",
        "data": {
            "eintraege": [dict(EINTRAG)],
            "stand": {schluessel: {"installiert": "1.1.0", "vorabversionen": False}},
        },
    }
    sitzung_einpflanzen([antwort(), antwort()])
    mock = MockConfigEntry(
        domain=DOMAIN,
        title="gitlab.example.net",
        data={CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
        unique_id="gitlab.example.net",
    )
    mock.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock.entry_id)
    await hass.async_block_till_done()

    ergebnis = await menue_waehlen(hass, mock, "eintraege")
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"],
        {CONF_ENTFERNEN: schluessel, CONF_DATEIEN_DEINSTALLIEREN: True},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "eintraege"
    assert ergebnis["errors"] == {"base": "deinstallation_nicht_moeglich"}
    assert (
        "kein installierter Pfad verzeichnet"
        in (ergebnis["description_placeholders"]["grund"])
    )
    laufzeit = hass.data[DOMAIN][mock.entry_id]
    assert len(laufzeit.eintraege) == 1  # der Eintrag bleibt stehen


# -- Reauth (#17, 17.10.): ein abgelaufenes Token heilt im Dialog ------


def herzschlag_antwort() -> Aufzeichnung:
    """Die leere Instanz-Antwort des Herzschlags."""
    return Aufzeichnung(text="[]", kopfzeilen={})


def reauth_starten(hass: HomeAssistant, mock: MockConfigEntry) -> dict:
    """Oeffnet den Reauth-Weg, wie Home Assistant ihn aufruft."""
    return hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": SOURCE_REAUTH,
            "entry_id": mock.entry_id,
            "title_placeholders": {"name": mock.title},
        },
        data=mock.data,
    )


async def test_reauth_zeigt_nur_das_token_feld(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Der Reauth-Weg fragt nur nach dem Token -- Host und Anbieter bleiben."""
    sitzung_einpflanzen([antwort(), antwort()])
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    mock = hass.config_entries.async_entries(DOMAIN)[0]

    ergebnis = await reauth_starten(hass, mock)
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "reauth_confirm"

    schema: vol.Schema = ergebnis["data_schema"]
    felder = {naehe.key if hasattr(naehe, "key") else naehe for naehe in schema.schema}
    assert felder == {CONF_TOKEN}, "der Reauth-Weg fragt nur das Token ab"


async def test_reauth_erste_anzeige_liefert_alle_platzhalter(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Die ERSTE Anzeige des reauth_confirm liefert jeden Platzhalter des Texts.

    Fund (Nachschau 05.11., 21:46): die Beschreibung nennt {grund}
    (strings.json, de.json, en.json), der Code lieferte beim ersten
    Oeffnen nur {host} -- das HA-Frontend formatiert Titel und
    Beschreibung ueber IntlMessageFormat und wirft bei fehlendem Wert
    den MissingValueError; localize faengt ihn und rendert "Translation
    Error" statt der Beschreibung. de.json und en.json haelt die Kern-
    Pruefung (test_uebersetzungen) schluessel- und platzhaltergleich.
    """
    sitzung_einpflanzen([antwort(), antwort()])
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {CONF_HOST: "gitlab.example.net", CONF_PROVIDER: "gitlab", CONF_TOKEN: ""},
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    mock = hass.config_entries.async_entries(DOMAIN)[0]

    ergebnis = await reauth_starten(hass, mock)
    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "reauth_confirm"

    quelle = Path(__file__).resolve().parents[1] / "custom_components" / "haigs"
    schritt = json.loads((quelle / "strings.json").read_text(encoding="utf-8"))
    schritt = schritt["config"]["step"]["reauth_confirm"]
    text = f"{schritt['title']} {schritt['description']}"
    erwartet = set(re.findall(r"\{([a-z_]+)\}", text))
    geliefert = set(ergebnis["description_placeholders"])
    fehlen = erwartet - geliefert
    assert not fehlen, (
        f"der erste Bildschirm liefert {sorted(geliefert)}, Titel und Beschreibung "
        f"brauchen {sorted(erwartet)} -- ohne den Wert rendert das HA-Frontend "
        f"'Translation Error' statt des Texts: {fehlen}"
    )


async def test_reauth_heilt_den_eintrag(hass: HomeAssistant, sitzung_einpflanzen) -> None:
    """Neues Token rein, Eintrag aktualisiert und neu gerichtet -- ohne Neu-Anlegen."""
    attrappe = sitzung_einpflanzen(
        [
            antwort(),  # Probe des Einrichtungsdialogs
            herzschlag_antwort(),  # erster Herzschlag: leerer Scan
            antwort(),  # Probe des Reauth-Wegs
            herzschlag_antwort(),  # Herzschlag des Neuladens
            herzschlag_antwort(),  # Lager-Scan des Neuladens: leer
        ]
    )
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {
            CONF_HOST: "gitlab.example.net",
            CONF_PROVIDER: "gitlab",
            CONF_TOKEN: "altes-token",
        },
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    mock = hass.config_entries.async_entries(DOMAIN)[0]
    assert mock.state is ConfigEntryState.LOADED

    ergebnis = await reauth_starten(hass, mock)
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"], {CONF_TOKEN: "frisches-token"}
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.ABORT
    assert ergebnis["reason"] == "reauth_erfolgreich"
    assert mock.data[CONF_TOKEN] == "frisches-token"
    assert mock.state is ConfigEntryState.LOADED, "der Eintrag wurde neu gerichtet"
    # Die Reauth-Probe (dritter Abruf) traegt das neue Token; der letzte
    # Abruf gehoert dem NEU gerichteten Eintrag und traegt es ebenso.
    # (Der verspaetete Lagerlauf der ALTEN Laufzeit reist einmal noch mit
    # dem alten Klienten -- das ist der gewohnte Zug, der noch faehrt.)
    assert attrappe.abrufe[2][2]["Authorization"] == "Bearer frisches-token"
    assert attrappe.abrufe[-1][2]["Authorization"] == "Bearer frisches-token"


async def test_reauth_am_verschundenen_eintrag_benennt_den_zustand(
    hass: HomeAssistant,
) -> None:
    """Ist der Eintrag des Reauth-Wegs verschwunden, steht der echte
    Abort-Grund da -- nicht der Erfolgswortlaut (Fund pc-s, 05.11.:
    der bereitliegende Schluessel eintrag_verschwunden wurde nie benutzt)."""
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": SOURCE_REAUTH,
            "entry_id": "gibts-nicht-mehr",
            "title_placeholders": {"name": "weg"},
        },
        data={},
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.ABORT
    assert ergebnis["reason"] == "eintrag_verschwunden"


async def test_reauth_mit_falschem_token_bleibt_im_dialog(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Ein abgelehntes Token bleibt ein Formfehler -- nichts wird veraendert."""
    sitzung_einpflanzen(
        [
            antwort(),
            antwort(),
            Aufzeichnung(
                status=401,
                text=json.dumps({"message": "401 Unauthorized"}),
                kopfzeilen={},
            ),
        ]
    )
    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"],
        {
            CONF_HOST: "gitlab.example.net",
            CONF_PROVIDER: "gitlab",
            CONF_TOKEN: "altes-token",
        },
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    mock = hass.config_entries.async_entries(DOMAIN)[0]

    ergebnis = await reauth_starten(hass, mock)
    ergebnis = await hass.config_entries.flow.async_configure(
        ergebnis["flow_id"], {CONF_TOKEN: "falsches-token"}
    )
    await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.FORM
    assert ergebnis["step_id"] == "reauth_confirm"
    assert ergebnis["errors"] == {"base": "token_reicht_nicht"}
    assert mock.data[CONF_TOKEN] == "altes-token", "ohne Beweis wird nichts getauscht"


async def test_401_im_lauf_startet_reauth(
    hass: HomeAssistant, sitzung_einpflanzen, hass_storage
) -> None:
    """Der Aktualisierer wirft bei Token-Fehlern ConfigEntryAuthFailed --
    Home Assistant bietet dann von selbst den Reauth-Weg an (#17, 17.10.).

    Vorher endete ein abgelaufenes Token in einer Reparatur-Meldung ohne
    Weg -- der Eintrag musste entfernt und neu angelegt werden.
    """
    from .test_m5 import eintrag_daten, mock_eintrag, speichern, stammdaten
    from .test_m7 import richten

    speichern(hass_storage, [eintrag_daten()])
    sitzung_einpflanzen(
        [
            herzschlag_antwort(),  # der Herzschlag
            stammdaten(),  # M5: Stammdaten ueber die ID
            Aufzeichnung(
                status=401,
                text=json.dumps({"message": "401 Unauthorized"}),
                kopfzeilen={},
            ),  # der Lauf scheitert am Token
        ]
    )
    mock = mock_eintrag()
    await richten(hass, mock)
    await hass.async_block_till_done()

    assert mock.state is ConfigEntryState.LOADED, (
        "der erste Lauf bleibt ein stiller Fehler des Takts (#23)"
    )
    laeufe = [
        f
        for f in hass.config_entries.flow.async_progress()
        if f["handler"] == DOMAIN and f["context"].get("source") == SOURCE_REAUTH
    ]
    assert len(laeufe) == 1, "Home Assistant muss den Reauth-Weg anbieten: " + repr(
        hass.config_entries.flow.async_progress()
    )
    assert laeufe[0]["context"].get("entry_id") == mock.entry_id


async def test_http_token_warnung_reist_vor_der_ersten_reise(
    hass: HomeAssistant, sitzung_einpflanzen, monkeypatch, caplog
) -> None:
    """super-z (#17, 17.10.): die http-Token-Warnung gehoert VOR die erste
    unverschluesselte Reise -- bislang stand sie erst im Geruest, wer nur
    ins Protokoll schaute, sah sie nach der Fahrt, nicht davor."""
    import logging

    import custom_components.haigs.config_flow as config_flow_modul

    attrappe = sitzung_einpflanzen([antwort(), antwort()])
    original = config_flow_modul.verbindung_pruefen
    warnungen_bei_aufruf: list[int] = []

    async def aufzeichnend(hass_, host, token, *args, **kwargs):
        warnungen_bei_aufruf.append(
            sum("unverschluesselt" in r.message for r in caplog.records)
        )
        return await original(hass_, host, token, *args, **kwargs)

    monkeypatch.setattr(config_flow_modul, "verbindung_pruefen", aufzeichnend)

    ergebnis = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    with caplog.at_level(logging.WARNING, logger="custom_components.haigs.config_flow"):
        ergebnis = await hass.config_entries.flow.async_configure(
            ergebnis["flow_id"],
            {
                CONF_HOST: "http://gitlab.lan:8080",
                CONF_PROVIDER: "gitlab",
                CONF_TOKEN: "geheimes-ding",
            },
        )
        await hass.async_block_till_done()

    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert attrappe.abrufe, "die Probe ist ueberhaupt gefahren"
    assert warnungen_bei_aufruf == [1], (
        "genau eine Warnung muss VOR der Pruefverbindung im Protokoll stehen"
    )


async def test_karten_schalter_bleibt_neben_anderen_optionen(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Issue #40: der Schalter schreibt nur sein Feld, Voreinstellung an."""
    eintrag, _ = await katalog_eintrag(hass, sitzung_einpflanzen)
    hass.config_entries.async_update_entry(eintrag, options={CONF_ABSTAND_MINUTEN: 30})
    await hass.async_block_till_done()

    ergebnis = await menue_waehlen(hass, eintrag, "karten")
    assert ergebnis["step_id"] == "karten"
    assert ergebnis["data_schema"]({})["karten_ressourcen"] is True
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {"karten_ressourcen": False}
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert eintrag.options == {CONF_ABSTAND_MINUTEN: 30, "karten_ressourcen": False}


# -- Umzug von HACS (Issue #41) -------------------------------------------


async def test_hacs_bestand_wird_nur_gelesen(
    hass: HomeAssistant, sitzung_einpflanzen, hass_ws_client
) -> None:
    """haigs/hacs_bestand nennt Zustand je Repo und laesst HACS' Datei stehen."""
    datei = Path(hass.config.config_dir) / ".storage" / "hacs.repositories"
    datei.parent.mkdir(parents=True, exist_ok=True)
    datei.write_text(
        json.dumps(
            {
                "data": {
                    "172733314": {
                        "full_name": "hacs/integration",
                        "category": "integration",
                        "installed": True,
                    },
                    "101": {
                        "full_name": "foo/ha-bar",
                        "category": "integration",
                        "installed": True,
                        "version_installed": "1.2.3",
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    vorher = datei.read_bytes()
    await katalog_eintrag(hass, sitzung_einpflanzen)
    client = await hass_ws_client(hass)

    await client.send_json({"id": 2, "type": "haigs/hacs_bestand"})
    mit = await client.receive_json()
    assert mit["success"], mit
    assert mit["result"]["hacs_da"] is True
    assert mit["result"]["github_eintrag"] is True
    zustaende = {r["full_name"]: r["zustand"] for r in mit["result"]["repos"]}
    assert zustaende == {"foo/ha-bar": "bereit", "hacs/integration": "hacs_selbst"}

    await client.send_json(
        {"id": 3, "type": "haigs/hacs_uebernehmen", "ids": ["172733314"]}
    )
    nein = await client.receive_json()
    assert nein["result"]["ergebnisse"][0]["code"] == "nicht_bereit"
    assert datei.read_bytes() == vorher
    datei.unlink()


async def test_installation_parallel_einstellen(
    hass: HomeAssistant, sitzung_einpflanzen
) -> None:
    """Issue #44: Voreinstellung der Reihe nach, parallel mit Grenze."""
    eintrag, _ = await katalog_eintrag(hass, sitzung_einpflanzen)
    hass.config_entries.async_update_entry(eintrag, options={CONF_ABSTAND_MINUTEN: 30})
    await hass.async_block_till_done()

    ergebnis = await menue_waehlen(hass, eintrag, "installation")
    assert ergebnis["step_id"] == "installation"
    vorgabe = ergebnis["data_schema"]({})
    assert vorgabe["installation"] == "sequenziell"
    assert vorgabe["parallel_max"] == 3
    ergebnis = await hass.config_entries.options.async_configure(
        ergebnis["flow_id"], {"installation": "parallel", "parallel_max": 5}
    )
    await hass.async_block_till_done()
    assert ergebnis["type"] is FlowResultType.CREATE_ENTRY
    assert eintrag.options == {
        CONF_ABSTAND_MINUTEN: 30,
        "installation": "parallel",
        "parallel_max": 5,
    }
