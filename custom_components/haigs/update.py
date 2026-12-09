"""Update-Entities je Eintrag -- Stufe M5, die sichtbare Seite.

Jedes beobachtete Custom Repository bekommt eine ``update``-Entity:
installierte Version, neueste Version, Release-Notizen, und einen
``install``-Dienst, der den Release-Anhang (sonst das Archiv des Tags)
ueber die Naht an den Zielort tauscht (siehe :mod:`.installation`).
Deinstallation ist bewusst KEIN update-Dienst: Home Assistants update-
Entities kennen kein Uninstall-Konzept -- der Befehl
``haigs/deinstallieren`` (WebSocket, das Panel ruft ihn) nimmt den
verzeichneten Zielweg wieder. Integrationen bekommen danach einen
Neustart-Hinweis aufs Reparatur-Brett (siehe :mod:`.neustart`). Neue
Eintraege erscheinen ohne Neustart als Entity, entfernte verschwinden
-- genau das verlangt die Abnahme: «ein neues Release im GitLab
erscheint ohne Zutun in HA».
"""

from __future__ import annotations

import logging
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .aktualisierer import HaigsAktualisierer, hole_aktualisierer
from .const import (
    ATTRIBUT_NAMEN,
    CONF_KARTEN_RESSOURCEN,
    DOMAIN,
    STANDARD_SPRACHE,
    sprache_von,
)
from .core.aktualisierungen import Fund
from .core.versionen import normalisiere
from .core.zielpfade import ist_flach
from .installation import (
    HalbeInstallation,
    InstallationsFehler,
    deinstalliere_version,
    installiere_version,
)
from .neustart import neustart_hinweis
from .ressourcen import karte_abmelden, karte_anmelden
from .schranke import schranke
from .sichtbarkeit import lies_dialog_flag
from .stand import integrations_domain

if TYPE_CHECKING:
    from . import Laufzeit
    from .eintraege import Eintrag
    from .stand import Staende

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    eintrag: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Richtet die M5-Plattform: Spur holen, Entities anlegen, weiter wachsen."""
    laufzeit: Laufzeit | None = hass.data.get(DOMAIN, {}).get(eintrag.entry_id)
    if laufzeit is None:
        return

    aktualisierer = hole_aktualisierer(hass, eintrag)
    if aktualisierer is None:
        return
    await laufzeit.staende.laden()
    # Ticket #23: der erste Lauf wirft seinen Fehler NICHT mehr hoch.
    # Bei genau einem beobachteten Eintrag hiess "alle Funde
    # fehlerhaft" gleich "der eine" -- und die ganze update-Plattform
    # wurde gar nicht erst angelegt. Jetzt entsteht die Entity und
    # meldet ehrlich "nicht verfuegbar"; der Takt versucht es erneut.
    await aktualisierer.async_refresh()

    entities: dict[str, HaigsUpdateEntity] = {}
    # ha-haigs#5: dieselbe Sammlung haengt an der Laufzeit, damit der
    # Befehl haigs/installieren die Entity findet (getattr: Attrappen).
    if isinstance(getattr(laufzeit, "update_entities", None), dict):
        entities = laufzeit.update_entities

    def _anlegen(eintrag_obj: Eintrag) -> None:
        entity = HaigsUpdateEntity(laufzeit, aktualisierer, eintrag_obj, eintrag)
        entities[eintrag_obj.storage_key] = entity
        async_add_entities([entity])

    for eintrag_obj in laufzeit.eintraege.alle():
        _anlegen(eintrag_obj)

    def _bei_aenderung(art: str, eintrag_obj: Eintrag) -> None:
        if art == "hinzugefuegt":
            _anlegen(eintrag_obj)
            # Frischer Eintrag, frischer Fund: gleich eine Runde ansetzen,
            # statt auf den naechsten Takt zu warten. async_create_task,
            # weil der Beobachter selbst synchron ist.
            hass.async_create_task(aktualisierer.async_request_refresh())
            return
        if art == "nachgezogen":
            # Stufe M8: dasselbe Repository unter neuem Namen -- die Entity
            # bleibt (der Schluessel traegt), sie liest Name und Kategorie
            # je Schreibvorgang frisch aus der Liste.
            entity = entities.get(eintrag_obj.storage_key)
            if entity is not None and entity.hass is not None:
                entity.async_write_ha_state()
            return
        entity = entities.pop(eintrag_obj.storage_key, None)
        if entity is not None and entity.hass is not None:
            hass.async_create_task(entity.async_remove())

    laufzeit.eintraege.melde_aenderungen(_bei_aenderung)


class HaigsUpdateEntity(UpdateEntity):
    """Eine ``update``-Entity je Custom Repository."""

    _attr_should_poll = False

    def __init__(
        self,
        laufzeit: Laufzeit,
        aktualisierer: HaigsAktualisierer,
        eintrag: Eintrag,
        config_eintrag: ConfigEntry | None = None,
    ) -> None:
        # Issue #34: der Config-Eintrag traegt die Sprachoption; ohne ihn
        # (aeltere Aufrufer, Tests) gilt Deutsch.
        self._config_eintrag = config_eintrag
        self._forge = laufzeit.forge
        self._staende: Staende = laufzeit.staende
        self._eintraege = laufzeit.eintraege
        # Das Lager der Instanz -- die Installation zieht den
        # Stand der Zeile nach (symmetrisch zur Deinstallation), damit die
        # Karte den Zustands-Chip auch OHNE erneuern zeigen kann.
        self._lager = getattr(laufzeit, "lager", None)
        self._eintrag = eintrag
        self._aktualisierer = aktualisierer
        self._attr_unique_id = eintrag.storage_key
        # ha-haigs#5: jede Version aus der Release-Liste ist waehlbar
        # (Downgrade, alte Staende zum Nachstellen eines Fehlers).
        self._attr_supported_features = (
            UpdateEntityFeature.INSTALL | UpdateEntityFeature.SPECIFIC_VERSION
        )
        self._laeuft_gerade = False

    @property
    def _eintrag_aktuell(self) -> Eintrag:
        """Der Eintrag, wie er JETZT in der Liste steht (Stufe M8).

        Ein nachgezogener Name darf nicht auf einen Neustart warten:
        Entities lesen hier frisch, der Schluessel (und damit die
        Entity selbst) bleibt bei einer Umbenennung unberuehrt.
        """
        return self._eintraege.finde(self._eintrag.storage_key) or self._eintrag

    @property
    def name(self) -> str:
        return self._eintrag_aktuell.anzeigename

    @property
    def title(self) -> str:
        return self._eintrag_aktuell.anzeigename

    @property
    def entity_picture(self) -> str | None:
        """Das Zeichen des Repositorys, nicht das von HAIGS.

        Home Assistant malt eine update-Entity sonst mit dem Icon ihrer
        Plattform -- und das ist haigs, fuer jedes Repository gleich.
        Eine installierte Integration hat ihre eigene Domain im Zielweg
        (``custom_components/<domain>``); ueber denselben Marken-Proxy,
        den HA fuer seine eigenen update-Entities nutzt
        (``/api/brands/integration/<domain>/icon.png``), kommt ihr Icon
        aus dem ``brand/``-Ordner.
        Alles andere zeigt das Projektbild der Schmiede, sonst HA-Standard.
        """
        domain = integrations_domain(self._staende.stand(self._eintrag.storage_key).pfad)
        if domain:
            return f"/api/brands/integration/{domain}/icon.png"
        if self._lager is not None:
            for zeile in self._lager.zeilen:
                if zeile.get("storage_key") == self._eintrag.storage_key:
                    bild = str(zeile.get("avatar_url") or "")
                    if bild:
                        return bild
                    break
        return super().entity_picture

    @property
    def in_progress(self) -> bool:
        """Eigene Fassung statt ``_attr_``: steuerbar waehrend des Laufs."""
        return self._laeuft_gerade

    async def async_added_to_hass(self) -> None:
        """Auf den Takt horchen -- und auf den eigenen Stand (M4b).

        Der Takt bringt neue Funds; der Stand aendert sich auch ohne
        Takt (Deinstallation ueber den Befehl, Vorab-Schalter). Ohne
        das Abonnement stunde die installierte Version in der Entity,
        bis der naechste Herzschlag kaeme.
        """
        self.async_on_remove(self._aktualisierer.async_add_listener(self._schreibe))
        self.async_on_remove(self._staende.beobachte(self._schreibe))

    def _schreibe(self) -> None:
        if self.hass is not None:
            self.async_write_ha_state()

    @property
    def _fund(self) -> Fund | None:
        daten: dict[str, Fund] | None = self._aktualisierer.data
        if daten is None:
            return None
        return daten.get(self._eintrag.storage_key)

    @property
    def available(self) -> bool:
        # Stufe M8: ein Instanz-Ausfall macht die Entity unehrlich-verfuegbar,
        # aber der letzte Fund bleibt im Koordinator -- alte Daten werden
        # behalten, nicht geloescht, und kommen zurueck, sobald es wieder geht.
        if not self._aktualisierer.last_update_success:
            return False
        fund = self._fund
        return fund is None or fund.fehler is None

    @property
    def installed_version(self) -> str | None:
        installiert = self._staende.stand(self._eintrag.storage_key).installiert
        return installiert or None

    @property
    def latest_version(self) -> str | None:
        fund = self._fund
        if fund is None or fund.fehler is not None:
            return None
        return fund.neueste or None

    @property
    def release_summary(self) -> str | None:
        fund = self._fund
        if fund is None or fund.fehler is not None or not fund.notizen:
            return None
        return fund.notizen

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        fund = self._fund
        if fund is None:
            return {}
        werte = {
            "quelle": fund.quelle,
            "tag": fund.tag,
            "veroeffentlicht_am": fund.veroeffentlicht_am,
            "kategorie": self._eintrag_aktuell.kategorie,
            "vorabversionen": self._staende.stand(
                self._eintrag.storage_key
            ).vorabversionen,
            "fehler": fund.fehler or "",
        }
        ce = self._config_eintrag
        sprache = sprache_von(ce.data, ce.options) if ce is not None else STANDARD_SPRACHE
        namen = ATTRIBUT_NAMEN[sprache]
        return {namen[schluessel]: wert for schluessel, wert in werte.items()}

    async def _karte_eintragen(self, alter_weg: str, pfad: str, version: str) -> None:
        """Dashboard-Karten in die Lovelace-Ressourcen (Issue #40).

        Ein Fehler hier macht die Installation nicht ungeschehen: die
        Dateien liegen, nur der Eintrag fehlt -- das Protokoll sagt es.
        """
        if self._eintrag_aktuell.kategorie != "plugin":
            return
        ce = self._config_eintrag
        if ce is not None and not ce.options.get(CONF_KARTEN_RESSOURCEN, True):
            return
        try:
            if alter_weg and alter_weg != pfad:
                await karte_abmelden(self.hass, self._eintrag_aktuell, alter_weg)
            await karte_anmelden(self.hass, self._eintrag_aktuell, pfad, version)
        except Exception as fehler:  # noqa: BLE001 - Zusatz, kein Fundament
            _LOGGER.warning(
                "%s: Dashboard-Ressource nicht eingetragen: %s",
                self._eintrag_aktuell.anzeigename,
                fehler,
            )

    async def async_install(
        self, version: str | None = None, backup: bool = False
    ) -> None:
        """Installiert eine Version: Anhang zuerst, sonst Tag-Archiv.

        Ohne ``version`` die neueste. Mit ``version`` jede, die das
        Repository als Release (sonst Tag) fuehrt -- auch eine aeltere
        (ha-haigs#5). Eine Version, die es dort nicht gibt, wird
        abgewiesen, nicht geraten.
        """
        await self.installiere(version)

    async def installiere(
        self, version: str | None = None, uebernehmen: bool = False
    ) -> None:
        """Eingereiht nach der Option "Installationen" (Issue #44).

        Der Reihe nach heisst: ein Lauf je Eintrag zur Zeit, die anderen
        warten. Parallel heisst: bis zu N zugleich. Wer wartet, zeigt
        schon "laeuft" -- der Auftrag ist angenommen, nicht abgewiesen.
        """
        ce = self._config_eintrag
        if ce is None:
            await self._installiere(version, uebernehmen)
            return
        self._laeuft_gerade = True
        self._schreibe()
        try:
            async with schranke(self.hass, ce.entry_id, ce.options):
                await self._installiere(version, uebernehmen)
        finally:
            self._laeuft_gerade = False
            self._schreibe()

    async def _installiere(
        self, version: str | None = None, uebernehmen: bool = False
    ) -> None:
        """Der eigentliche Lauf -- auch fuer den Befehl ``haigs/installieren``.

        ``uebernehmen`` (ha-haigs#5): ein gefuellter Zielordner, der zu
        keiner Installation dieses Eintrags gehoert (Handinstallation,
        Marketplace), wird nur auf ausdruecklichen Wunsch ersetzt -- das
        Panel fragt vorher nach. Ohne den Wunsch bleibt es beim Ablehnen.

        Stufe M4b: der Zielweg wird mit der Version zusammen verzeichnet
        (ohne Weg keine ehrliche Deinstallation), und bei Integrationen
        landet ein Neustart-Hinweis auf dem Reparatur-Brett.

        Der Hinweis nennt auch den zweiten Schritt -- «Geräte
        & Dienste» oder configuration.yaml, je nachdem, ob die gerade
        installierte manifest.json einen Einrichtungsdialog verspricht.
        Der Flag kommt aus dem Ordner am Ziel, nicht aus dem Archiv:
        was dort liegt, ist die Wahrheit, die Home Assistant lesen wird.
        """
        fund = self._fund
        ziel_tag, ziel_version = await self._waehle_ziel(fund, version)
        self._laeuft_gerade = True
        self._schreibe()
        # Befund #19: flache Kategorien verzeichnen ihre Dateiliste --
        # der fruehere Stand entscheidet, was ein Update ersetzen darf.
        stand_alt = self._staende.stand(self._eintrag.storage_key)
        # Ticket #29 (HA 2026.11, Marketplace): dieser Eintrag verwaltet
        # nur seinen verzeichneten Bestand -- Version oder Weg. Eine
        # Erstinstallation auf einen vorhandenen, gefuellten Zielordner
        # (Marketplace, Handinstallation) wird abgewiesen, nicht
        # ueberschrieben.
        bestand = bool(stand_alt.installiert or stand_alt.pfad) or uebernehmen
        # Review zu !50, Befund 2: ein Altbestand aus 0.6.3 traegt Version
        # und Wurzel, aber keine Dateiliste -- ohne Erben der Namen waere
        # das Update eine Sackgasse (Kollision an den eigenen Dateien).
        altbestand = (
            bool(stand_alt.installiert)
            and not stand_alt.dateien
            and ist_flach(self._eintrag_aktuell.kategorie)
        )
        try:
            ergebnis = await installiere_version(
                self.hass,
                self._forge,
                self._eintrag_aktuell,
                ziel_tag,
                fruehere_dateien=stand_alt.dateien,
                altbestand=altbestand,
                bestand=bestand,
            )
        except InstallationsFehler as fehlschlag:
            # Review zu !50, Befund 1: ein Bruchstueck wird verzeichnet,
            # BEVOR der Fehler hochgeht -- der zweite Versuch (und die
            # Deinstallation) scheitern nicht mehr an den eigenen Resten.
            # Die Version bleibt, wie sie ist: der Stand luegt nicht
            # ueber eine Version, die nie ganz ankam.
            if isinstance(fehlschlag, HalbeInstallation):
                await self._staende.setzen(
                    self._eintrag.storage_key,
                    pfad=str(fehlschlag.pfad),
                    dateien=sorted(set(stand_alt.dateien) | set(fehlschlag.dateien)),
                )
            # Ohne eigenen Meldungstext: nur dann setzt Home Assistant die
            # Meldung aus der Sprachdatei zusammen (exceptions.<schluessel>).
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=fehlschlag.schluessel,
                translation_placeholders=fehlschlag.platzhalter,
            ) from fehlschlag
        finally:
            self._laeuft_gerade = False
        pfad = str(ergebnis.pfad)
        await self._staende.setzen(
            self._eintrag.storage_key,
            installiert=ziel_version,
            pfad=pfad,
            dateien=list(ergebnis.dateien),
        )
        # Das Lager zieht nach -- Version UND Zielweg. Ohne
        # diesen Griff bliebe die Zeile "nichts installiert", bis der
        # naechste Lauf sie neu baute; die Karte (und ihr Zustands-Chip)
        # waere eine Erinnerung statt einer Wahrheit.
        if self._lager is not None:
            await self._lager.stand_geaendert(
                self._eintrag.storage_key,
                installiert=ziel_version,
                zielweg=pfad,
            )
        self._schreibe()
        # Ticket #29: steht der alte Bestand unter einem anderen Weg --
        # Templates vor 2026.11 unter ``templates/``, oder das Repo hat
        # seine Domain gewechselt -- zieht die Installation um. Der neue
        # Stand ist schon verzeichnet, erst danach weicht der alte
        # Ordner; schlaegt das Entfernen fehl, bleibt er als totes
        # Ueberbleibsel liegen -- die Warnung nennt ihn, das Protokoll
        # weist auf den neuen Weg.
        alter_weg = stand_alt.pfad
        if alter_weg and PurePosixPath(alter_weg) != ergebnis.pfad:
            try:
                await deinstalliere_version(
                    self.hass, alter_weg, dateien=stand_alt.dateien
                )
            except InstallationsFehler as fehl:
                _LOGGER.warning(
                    "Der alte Bestand unter %r liess sich nicht entfernen (%s) "
                    "-- die neue Version steht unter %r; der alte Ordner kann "
                    "von Hand entfernt werden",
                    alter_weg,
                    fehl,
                    pfad,
                )
        await self._karte_eintragen(alter_weg, pfad, ziel_version)
        mit_dialog = (
            await lies_dialog_flag(self.hass, pfad)
            if self._eintrag_aktuell.kategorie == "integration"
            else None
        )
        neustart_hinweis(
            self.hass,
            self._eintrag_aktuell,
            ziel_version,
            "installation",
            mit_dialog=mit_dialog,
            pfad=pfad,
        )
        _LOGGER.info(
            "%s auf %s installiert",
            self._eintrag_aktuell.anzeigename,
            ziel_version,
        )

    async def _waehle_ziel(
        self, fund: Fund | None, version: str | None
    ) -> tuple[str, str]:
        """Tag und Versionsnamen der gewuenschten Installation.

        Ohne Wunsch (oder mit der neuesten) traegt der letzte Fund.
        Sonst wird die Release-Liste des Repositorys befragt (Tags als
        Rueckfall, wie beim Update-Lauf) -- verglichen wird ohne
        fuehrendes ``v``, so dass ``1.2.0`` und ``v1.2.0`` dasselbe sind.
        """
        if version is None or (
            fund is not None
            and fund.fehler is None
            and fund.tag
            and normalisiere(version) == normalisiere(fund.neueste)
        ):
            if fund is None or fund.fehler is not None or not fund.tag:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="kein_stand",
                )
            return fund.tag, fund.neueste
        gesucht = normalisiere(version)
        pfad = self._eintrag_aktuell.identitaet.full_name
        tags: list[str] = []
        try:
            tags = [release.tag for release in await self._forge.releases(pfad)]
        except Exception as fehler:  # noqa: BLE001 - Tags sind der Rueckfall
            _LOGGER.debug("Releases zu %s gescheitert: %s", pfad, fehler)
        if not any(normalisiere(tag) == gesucht for tag in tags):
            try:
                tags = tags + list(await self._forge.tags(pfad))
            except Exception as fehler:  # noqa: BLE001
                _LOGGER.debug("Tags zu %s gescheitert: %s", pfad, fehler)
        for tag in tags:
            if tag == version or normalisiere(tag) == gesucht:
                return tag, normalisiere(tag)
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="version_unbekannt",
            translation_placeholders={"version": version, "repository": pfad},
        )
