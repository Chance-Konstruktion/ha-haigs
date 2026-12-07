"""Home-Assistant-Schicht von HAIGS (Stufe M2: das Geruest).

Die Trennung ist Absicht und Architektur-Entscheidung: alles, was ohne
Home Assistant auskommt, liegt in ``core/`` innerhalb dieser
Integration (Form-Entscheidung zu #11, ARCHITEKTUR.md Entscheidung 5)
und bleibt dort ohne HA-Installation testbar. Diese Schicht hier macht
nichts Eigenes -- sie reicht Home Assistants aiohttp-Sitzung an den
HTTP-Klienten weiter (ARCHITEKTUR.md, Entscheidung 3) und haengt die
Bausteine des Kerns an einander.

Wie diese Integration den Kern findet: ueberhaupt nicht suchen. Der
Kern ist ein Unterpaket dieser Integration; die Importe sind relativ
(``from .core.forge import ...``), der Suchpfad bleibt unberuehrt.
Egal ob Entwicklungs-Check-out, entpackter Release oder Handkopie --
das Verzeichnis, das die Integration enthaelt, enthaelt auch den Kern.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import homeassistant.util.dt as dt_util
from homeassistant.components import websocket_api as ha_websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.issue_registry import IssueSeverity
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .ablage import Ablage
from .aktualisierer import _kennung
from .const import (
    ABLAGE_VERSION,
    CONF_ABSTAND_MINUTEN,
    CONF_HOST,
    CONF_PROVIDER,
    CONF_SCHEMA,
    CONF_TOKEN,
    CONF_VERIFY_SSL,
    DOMAIN,
    HERZSCHLAG_VERSATZ_SEK,
    LAGER_START_VERZOEGERUNG_SEK,
    STANDARD_ABSTAND_MINUTEN,
    ablage_schluessel,
    token_host_mit_schema,
)
from .core.forge import Forge, ForgeFehler
from .core.http_aiohttp import AiohttpClient
from .core.identity import GITLAB
from .core.schmiede import schmiede
from .eintraege import Eintraege
from .frontend import richten as oberflaeche_richten
from .lager import Lager
from .services import async_register_services
from .websocket_api import BEFEHLE

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Einmal je Laden der Komponente: die Oberflaeche (Stufe M7).

    WebSocket-Befehle und Panel werden hier angemeldet, nicht je
    Eintrag -- sie gehoeren der Integration, nicht der Instanz. Das
    Panel bleibt in der Sidebar stehen, auch wenn die letzte Instanz
    entfernt wird; die Liste zeigt dann ehrlich Leere. Der Alias beim
    Import ist Absicht: unser Modul heisst genauso wie das von Home
    Assistant (uebliche Namensgebung fuer Befehl-Dateien).
    """
    await oberflaeche_richten(hass)
    for befehl in BEFEHLE:
        ha_websocket_api.async_register_command(hass, befehl)
    async_register_services(hass)
    _neustart_hinweise_aufraeumen(hass)
    return True


def _neustart_hinweise_aufraeumen(hass: HomeAssistant) -> None:
    """M4b: ausstehende Neustart-Hinweise gelten mit diesem Laden als erledigt.

    Die Hinweise entstehen, wenn eine Integration installiert oder
    deinstalliert wurde (Stufe M4b): Home Assistant laedt
    ``custom_components`` nur beim Start. Diese Zeile laeuft genau dann,
    wenn genau das passiert ist -- also ist jeder Neustart-Hinweis damit
    historisch. Ohne das Stuendchen wuerde der erste Hinweis fuer immer
    auf dem Reparatur-Brett stehen.
    """
    register = issue_registry.async_get(hass)
    for bereich, kennung in list(register.issues):
        if bereich == DOMAIN and kennung.startswith("neustart_"):
            issue_registry.async_delete_issue(hass, DOMAIN, kennung)


def herzschlag_takt(minuten: int) -> timedelta:
    """Der Takt des Herzschlags: der Abstand, versetzt (Ticket #23).

    Der Aktualisierer wird beim Richten kurz nach dem Herzschlag-
    Koordinator bewaffnet; ohne Versatz waeren beide Takte beinahe
    gleich faellig (Home Assistant streut jede Faelligkeit um bis zu
    eine halbe Sekunde), und welcher zuerst feuert, ist nicht
    garantiert. Der Versatz staffelt sie -- der Aktualisierer zuerst,
    der Herzschlag ``HERZSCHLAG_VERSATZ_SEK`` hinterher.
    """
    return timedelta(minutes=minuten, seconds=HERZSCHLAG_VERSATZ_SEK)


class HaigsKoordinator(DataUpdateCoordinator[dict[str, int | str]]):
    """Herzschlag gegen die Instanz.

    M2 fragt hier nur, was ohnehin gefragt wird: die Projekte zum Topic
    ``hacs``. Das beweist Sitzung, Token und API auf jedem Takt und
    haelt die Instanz warm -- M5 haengt an dieselbe Stelle die echten
    Update-Laeufe.

    Der Folgetakt liegt versetzt hinter dem Takt des Aktualisierers
    (``herzschlag_takt``), damit die beiden Bewaffnungen nicht
    beinahe gleich faellig werden.
    """

    def __init__(self, hass: HomeAssistant, eintrag: ConfigEntry, forge: Forge) -> None:
        minuten = int(
            eintrag.options.get(CONF_ABSTAND_MINUTEN) or STANDARD_ABSTAND_MINUTEN
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=eintrag,
            name=f"{DOMAIN}_{forge.host}",
            update_interval=herzschlag_takt(minuten),
        )
        self.forge = forge
        #: Der stille Zuhoerer, der den Takt haelt (s. _async_refresh_
        #: finished) -- seine Abmeldung verwaist mit dem Koordinator.
        self._takthalter: Callable[[], None] | None = None

    @callback
    def _async_refresh_finished(self) -> None:
        """Der Takt bleibt scharf, auch ohne Entity (Ticket #23).

        Wie beim Lager: der Koordinator von Home
        Assistant haengt seinen Takt an Zuhoerer -- der erste
        bewaffnet ihn. Der Herzschlag hat keine (nichts liest
        ``koordinator.data``), also haelt er sich nach dem ersten Lauf
        selbst einen stillen Zuhoerer. Vorher wirkte das
        ``abstand_minuten`` des Herzschlags nicht: der erste Lauf
        geschah, danach nie wieder einer. Erst nach dem ersten Lauf
        bewusst -- der Start gehoert dem Richten.
        """
        if self._takthalter is None and not self.hass.is_stopping:
            self._takthalter = self.async_add_listener(lambda: None)

    async def _async_update_data(self) -> dict[str, int | str]:
        try:
            funde = await self.forge.suche_nach_topic()
        except ForgeFehler as fehler:
            raise UpdateFailed(str(fehler)) from fehler
        except Exception as fehler:
            # Breit gefasst mit Absicht: ein stockender Takt darf Home
            # Assistant nie umwerfen, nur einen Wiederholungsversuch
            # ausloesen.
            raise UpdateFailed(f"unerwarteter Fehler: {fehler}") from fehler
        return {
            "instanz": self.forge.host,
            "gefundene_projekte": len(funde),
        }


@dataclass
class Laufzeit:
    """Was ein eingerichteter Eintrag im Arbeitsspeicher braucht.

    Seit Stufe M3 gehoert die Liste der Custom Repositories dazu: sie
    wird beim Richten aus der Ablage gelesen und bleibt fuer den
    Optionsdialog greifbar. Das Lager haengt als Naht
    dynamisch dazu -- dieselbe Form wie ``staende`` und
    ``aktualisierer``, bis M0.5 die Form der Laufzeit geklaert hat.
    """

    forge: Forge
    koordinator: HaigsKoordinator
    ablage: Ablage
    eintraege: Eintraege
    lager: Lager | None = None
    #: ha-haigs#5: die update-Entities je storage_key -- der Befehl
    #: ``haigs/installieren`` (Versionswahl, Uebernehmen) greift ueber
    #: sie, damit es nur EINEN Installationsweg gibt.
    update_entities: dict = field(default_factory=dict)


def _meldung_unlesbare_ablage(hass: HomeAssistant, host: str, anzahl: int) -> None:
    """Stufe M8: uebersprungene Eintraege gehoeren aufs Reparatur-Brett.

    Frueher war das nur eine Warnung im Protokoll -- unsichtbar fuer jeden,
    der nicht gerade hinschaut. Jetzt steht es als Meldung da, solange
    die Ablage Unlesbares enthaelt, und verschwindet, sobald das Richten
    wieder sauber liest. Entfernt wird nichts: Uebersprungenes bleibt in
    der Datei liegen, bis die Liste das naechste Mal sichert (dann
    schreibt sie nur noch Lesbares).
    """
    meldung = "ablage_unlesbar_" + _kennung(host)
    if anzahl > 0:
        issue_registry.async_create_issue(
            hass,
            DOMAIN,
            meldung,
            is_fixable=False,
            severity=IssueSeverity.WARNING,
            translation_key="ablage_unlesbar",
            translation_placeholders={"host": host, "anzahl": str(anzahl)},
        )
    else:
        issue_registry.async_delete_issue(hass, DOMAIN, meldung)


async def async_setup_entry(hass: HomeAssistant, eintrag: ConfigEntry) -> bool:
    """Eintrag richten: Sitzung, Klient, Forge, Ablage, Herzschlag.

    Der erste Herzschlag entscheidet: schlaegt er fehl, meldet sich der
    Eintrag als "nicht bereit" und Home Assistant versucht spaeter
    erneut -- ehrlicher als ein scheinbar eingerichteter Eintrag ohne
    Verbindung.
    """
    # Das Schema kam mit GitHub #1: Eintraege davor tragen keins und
    # bleiben bei https. Klartext nur, wenn der Mensch http:// eingab.
    schema = eintrag.data.get(CONF_SCHEMA) or "https"
    # Die Sitzung nach dem Zertifikats-Wunsch des Eintrags (#26): nur
    # bei https ueberhaupt eine Frage -- ueber http:// laeuft keine
    # Pruefung, da gibt es nichts zu verifizieren. Eintraege aus der
    # Zeit davor tragen das Feld nicht und bleiben bei der geprueften
    # gemeinsamen Sitzung, Stueck fuer Stueck.
    zertifikat_pruefen = bool(eintrag.data.get(CONF_VERIFY_SSL, True))
    if schema == "https" and not zertifikat_pruefen:
        sitzung = async_get_clientsession(hass, verify_ssl=False)
        _LOGGER.warning(
            "%s: das Zertifikat wird NICHT geprueft (selbstsignierte "
            "Instanz) -- einem Angreifer zwischen Heimassistant und "
            "Instanz stehen diese Verbindungen offen",
            eintrag.data[CONF_HOST],
        )
    else:
        sitzung = async_get_clientsession(hass)
    klient = AiohttpClient(
        sitzung,
        eintrag.data.get(CONF_TOKEN) or None,
        # Codex C03, Befund 5: der token_host reist mit dem Schema des
        # Eintrags — der schemalose Host galt im Klienten still als
        # https (Port 443), und bei einer http-Forge fehlte das Token
        # dann still. Eintraege ohne Schema-Feld bleiben bei https.
        token_host=token_host_mit_schema(
            eintrag.data[CONF_HOST], schema, eintrag.data.get(CONF_PROVIDER)
        ),
    )
    # Die Schmiede formt den Forge nach dem Namen im Eintrag.
    # Eintraege aus der Zeit davor tragen keinen -- dann gilt
    # GitLab, die einzige Schmiedung, die es damals gab; das Verhalten
    # dieser Eintraege bleibt Stueck fuer Stueck dasselbe.
    forge = schmiede(
        klient,
        eintrag.data[CONF_HOST],
        eintrag.data.get(CONF_PROVIDER) or GITLAB,
        schema,
    )
    if schema == "http" and eintrag.data.get(CONF_TOKEN):
        _LOGGER.warning(
            "%s laeuft ueber http:// -- das Token geht unverschluesselt "
            "ueber das Netz. Im eigenen LAN oft vertretbar, sonst https nutzen",
            eintrag.data[CONF_HOST],
        )

    ablage = Ablage(
        Store(hass, ABLAGE_VERSION, ablage_schluessel(eintrag.data[CONF_HOST]))
    )
    # Geladen und gleich gehalten: Frueher verfiel das Ergebnis hier,
    # die Liste der Eintraege blieb unlesbar -- seit Stufe M3 gehoert
    # sie in die Laufzeit (Nachschau zu #13).
    eintraege = await Eintraege.aus_ablage(ablage)
    _meldung_unlesbare_ablage(hass, forge.host, eintraege.unlesbar)

    koordinator = HaigsKoordinator(hass, eintrag, forge)
    await koordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[eintrag.entry_id] = laufzeit = Laufzeit(
        forge=forge, koordinator=koordinator, ablage=ablage, eintraege=eintraege
    )
    # Das Lager wird beim Richten aus dem Speicher gelesen
    # -- der Laden ist nach dem Neustart sofort voll, auch bevor der
    # erste volle Lauf ueberhaupt stattfand. Der Start-Lauf kommt
    # verzuegert (unten), der Takt haelt das Lager danach frisch.
    lager = Lager(hass, eintrag, laufzeit)
    await lager.laden()
    laufzeit.lager = lager
    # Stufe M5: die Plattform-Entities des Vorhabens -- eine update-Entity je Eintrag
    # samt Vorab-Schalter. Erst nach dem Herzschlag: steht die Verbindung
    # nicht, gibt es nichts zu beobachten, und der Eintrag meldet sich
    # ohnehin als nicht bereit.
    await hass.config_entries.async_forward_entry_setups(eintrag, ("update", "switch"))
    eintrag.async_on_unload(eintrag.add_update_listener(_abstand_geaendert))

    @callback
    def _erster_lauf(_jetzt: Any) -> None:
        """Der Start-Lauf des Lagers -- im Hintergrund, ohne Eile."""
        hass.async_create_task(lager.async_refresh())

    eintrag.async_on_unload(
        async_track_point_in_utc_time(
            hass,
            _erster_lauf,
            dt_util.utcnow() + timedelta(seconds=LAGER_START_VERZOEGERUNG_SEK),
        )
    )
    _LOGGER.info("HAIGS eingerichtet fuer %s", forge.host)
    return True


async def async_unload_entry(hass: HomeAssistant, eintrag: ConfigEntry) -> bool:
    """Eintrag abmelden. Die Sitzung gehoert Home Assistant und bleibt.

    Ticket #23: erst entladen, dann aufraeumen. Vorher verschwand die
    Laufzeit aus ``hass.data`` und die Koordinatoren wurden
    abgeschaltet, selbst wenn das Entladen der Plattformen fehlschlug -- der
    Eintrag blieb geladen, war danach aber taub, bis zum Neustart.
    """
    waben_entladen = await hass.config_entries.async_unload_platforms(
        eintrag, ("update", "switch")
    )
    if not waben_entladen:
        return False
    laufzeit: Laufzeit | None = hass.data.get(DOMAIN, {}).pop(eintrag.entry_id, None)
    if laufzeit is not None:
        await laufzeit.koordinator.async_shutdown()
        aktualisierer = getattr(laufzeit, "aktualisierer", None)
        if aktualisierer is not None:
            await aktualisierer.async_shutdown()
        if laufzeit.lager is not None:
            await laufzeit.lager.async_shutdown()
    return True


async def _abstand_geaendert(hass: HomeAssistant, eintrag: ConfigEntry) -> None:
    """Optionswechsel ohne Neustart: alle Takte werden neu gesetzt."""
    laufzeit: Laufzeit | None = hass.data.get(DOMAIN, {}).get(eintrag.entry_id)
    if laufzeit is None:
        return
    minuten = int(eintrag.options.get(CONF_ABSTAND_MINUTEN) or STANDARD_ABSTAND_MINUTEN)
    laufzeit.koordinator.update_interval = herzschlag_takt(minuten)
    if laufzeit.lager is not None:
        laufzeit.lager.update_interval = timedelta(minutes=minuten)
    _LOGGER.info("Abstand fuer %s auf %s Minuten gesetzt", laufzeit.forge.host, minuten)
    # Der Entwicklermodus wechselt, was "neueste" heisst --
    # also gleich frisch pruefen, und das Lager zieht hinterher.
    aktualisierer = getattr(laufzeit, "aktualisierer", None)
    if aktualisierer is not None:
        hass.async_create_task(_frisch_nach_optionen(aktualisierer, laufzeit.lager))


async def _frisch_nach_optionen(aktualisierer: Any, lager: Any) -> None:
    """Ein Lauf nach dem Optionswechsel, danach das Lager."""
    await aktualisierer.async_refresh()
    if lager is not None:
        try:
            await lager.voller_lauf()
        except Exception as fehler:  # noqa: BLE001 - der Takt holt es nach
            _LOGGER.debug("Lager nach Optionswechsel gescheitert: %s", fehler)
