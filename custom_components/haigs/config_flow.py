"""Einrichtungsdialog: Anbieter, Host, optionaler Token, Pruefverbindung.

Der Anbieter gehoert zur ersten Frage: GitLab, Forgejo
(Codeberg) oder Gitea -- oder "auto", und die Schmiede erkundet,
was unter der Adresse antwortet (zwei, hoechstens drei Abrufe, siehe
``core/schmiede.py``). Der erkannte (oder gewaehlte) Name reist in
die Eintragsdaten; Eintraege aus der Zeit davor tragen keinen und
gelten als GitLab -- die einzige Schmiedung, die es damals gab.

Die Pruefung geht durch den echten Weg -- Klient, Forge, Kern -- und
nicht durch eine Sonderleitung: schlaegt sie fehl, zeigt der Dialog
genau das, was der Kern zu sagen hat (401/403 → «Token fehlt oder
reicht nicht», kein erkannter Anbieter → «von Hand waehlen»,
alles andere → Klartext). Ein Stacktrace erreicht den Menschen nie.

Dafuer eignet sich die Topic-Suche am besten: sie ist dasselbe Mittel,
mit dem spaeter die Entdeckung laeuft (M6), und sie klappt ohne Token
auf oeffentlichen Instanzen genauso wie mit Token auf eigenen.

Der Optionsdialog verwaltet seit Stufe M3 ausserdem die Liste der
Custom Repositories: volle Adresse eingeben, Identitaet ueber die API
klaeren, Kategorie waehlen (Vorbelegung aus ``hacs-<kategorie>``),
Fehler beim Namen nennen. Doppelte Eintraege weist er ab, bevor er
anlegt; Entfernen geht mit und ohne Deinstallation -- seit #24 haelt
die Checkbox ihr Versprechen, und der Weg dahinter steht in
:mod:`.deinstallation` (mit dem Panel-Befehl geteilt).
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    ANBIETER_AUTO,
    CONF_ABSTAND_MINUTEN,
    CONF_ENTWICKLERMODUS,
    CONF_HOST,
    CONF_INSTALLATION,
    CONF_KARTEN_RESSOURCEN,
    CONF_KATALOG,
    CONF_PARALLEL_MAX,
    CONF_PROVIDER,
    CONF_SCHEMA,
    CONF_SPRACHE,
    CONF_TOKEN,
    CONF_VERIFY_SSL,
    DOMAIN,
    INSTALLATION_PARALLEL,
    INSTALLATION_SEQUENZIELL,
    PARALLEL_GRENZEN,
    SPRACHE_DEUTSCH,
    SPRACHE_ENGLISCH,
    STANDARD_ABSTAND_MINUTEN,
    STANDARD_PARALLEL_MAX,
    STANDARD_SPRACHE,
    host_normalisieren,
    schema_aus_eingabe,
    sprache_von,
    token_host_mit_schema,
)
from .core.forge import ForgeFehler, NichtGefunden, Ratenlimit, RepositoryInfo
from .core.hacs_katalog_forge import KATALOG_HOST
from .core.http_aiohttp import AiohttpClient
from .core.identity import FORGEJO, GITEA, GITHUB, GITLAB, RepositoryIdentity
from .core.schmiede import AnbieterUnbekannt, erkenne, schmiede
from .core.validierung import KATEGORIEN
from .deinstallation import (
    DeinstallationNichtMoeglich,
    NichtsInstalliert,
    deinstalliere_eintrag,
)
from .eintraege import (
    CONF_ADRESSE,
    CONF_DATEIEN_DEINSTALLIEREN,
    CONF_ENTFERNEN,
    CONF_KATEGORIE,
    AdresseUngueltig,
    BereitsVorhanden,
    KategorieUnbekannt,
    adresse_zerlegen,
    kategorie_aus_topics,
)

_LOGGER = logging.getLogger(__name__)

#: Die Auswahl des Anbieters im Dialog. Die Marken sind Eigennamen
#: und brauchen keine Uebersetzung; "auto" ist das Wort der Schmiede
#: (erkennen statt waehlen) und wird im Beschreibungstext je Sprache
#: erklaert.
ANBIETER_WAHL = {
    ANBIETER_AUTO: "auto",
    GITLAB: "GitLab",
    FORGEJO: "Forgejo",
    GITEA: "Gitea",
}

#: Die Namen, die der Eintrag tragen darf -- alles andere weist der
#: Dialog zurueck, bevor es zur Schmiede kommt.
ANBIETER_NAMEN = frozenset(ANBIETER_WAHL)


async def verbindung_pruefen(
    hass: HomeAssistant,
    host: str,
    token: str | None,
    anbieter: str = ANBIETER_AUTO,
    schema: str = "https",
    zertifikat_pruefen: bool = True,
) -> tuple[list, str]:
    """Ein echter Abruf ueber die Instanz -- beweist Host, API und Token.

    Gelingt er, kommen die Antwort (der Dialog meldet ihre Groesse)
    und der Name des Anbieters zurueck, der dieses Tor geformt hat --
    bei "auto" von der Erkennung geklaert, sonst der gewaehlte.
    Gelingt er nicht, wirft der Kern seine Fehlerarten -- und genau
    die werden im Dialog uebersetzt.

    ``zertifikat_pruefen`` steht auf ``False``, sobald der Mensch die
    Instanz mit einem selbstsignierten Zertifikat betreibt (#26) --
    die Probe im Dialog muss dann denselben Weg nehmen wie spaeter
    der Eintrag, sonst verneint die Pruefung eine Verbindung, die
    real steht.
    """
    # Bei http:// gibt es kein Zertifikat zu pruefen -- die Probe bleibt
    # dann bei der normalen Sitzung, genau wie der Eintrag selbst.
    sitzung = async_get_clientsession(
        hass, verify_ssl=(schema != "https" or zertifikat_pruefen)
    )
    # Codex C03, Befund 5: der token_host reist mit dem Schema der
    # Eingabe — der schemalose Host galt im Klienten still als https,
    # und bei einer http-Forge fehlte das Authorization-Kopf dann still.
    klient = AiohttpClient(sitzung, token, token_host=token_host_mit_schema(host, schema))
    if anbieter == ANBIETER_AUTO:
        # Die Erkennung laeuft OHNE Token (Ticket #20): der Host ist
        # noch nicht als Forge bestaetigt, und 401/403 ist selbst eine
        # Antwort. Mit Token geprueft wird erst danach — die Probe.
        anbieter = await erkenne(AiohttpClient(sitzung), host, schema)
    forge = schmiede(klient, host, anbieter, schema)
    # Eine Probe, kein Bestandsabruf: hoechstens ein Eintrag, genau
    # eine Seite. Ohne die Grenze holte ein Klick auf "Absenden"
    # gegen eine grosse Instanz im schlimmsten Fall zwanzigtausend
    # Projekte, bevor der Dialog antwortet (Issue #11).
    funde = await forge.suche_nach_topic(grenze=1)
    return funde, anbieter


class HaigsFluss(config_entries.ConfigFlow, domain=DOMAIN):
    """Einrichten einer Instanz -- GitLab, Forgejo oder Gitea."""

    VERSION = 1

    async def async_step_user(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        fehler: dict[str, str] = {}
        platzhalter: dict[str, str] = {}

        if benutzereingabe is not None:
            host = host_normalisieren(benutzereingabe[CONF_HOST])
            schema = schema_aus_eingabe(benutzereingabe[CONF_HOST])
            token = (benutzereingabe.get(CONF_TOKEN) or "").strip() or None
            anbieter = str(benutzereingabe.get(CONF_PROVIDER) or ANBIETER_AUTO)
            zertifikat_pruefen = bool(benutzereingabe.get(CONF_VERIFY_SSL, True))
            sprache = str(benutzereingabe.get(CONF_SPRACHE) or STANDARD_SPRACHE)
            if anbieter not in ANBIETER_NAMEN:
                fehler["base"] = "anbieter_unbekannt"
            # Die Leerpruefung steht absichtlich VOR dem Verbindungs-
            # versuch: ein leerer Host ist kein Netzfall und darf nie
            # eine Verbindung kosten (Nachschau zu Issue #13).
            elif not host:
                fehler["base"] = "host_leer"
            else:
                # super-z (#17, 17.10.): die Warnung reist VOR der ersten
                # unverschluesselten Reise -- bislang gab es sie erst im
                # Geruest (async_setup_entry), wer nur ins Protokoll
                # schaute, sah sie nach der Fahrt, nicht davor.
                if schema != "https" and token:
                    _LOGGER.warning(
                        "%s: die Pruefverbindung laeuft ueber http:// -- das "
                        "Token geht unverschluesselt ueber das Netz. Im "
                        "eigenen LAN oft vertretbar, sonst https nutzen",
                        host,
                    )
                try:
                    funde, erkannt = await verbindung_pruefen(
                        self.hass, host, token, anbieter, schema, zertifikat_pruefen
                    )
                except AnbieterUnbekannt as fehlgeschlag:
                    fehler["base"] = "anbieter_unerkannt"
                    platzhalter["grund"] = str(fehlgeschlag)
                except ForgeFehler as fehlgeschlag:
                    fehler["base"] = (
                        "token_reicht_nicht"
                        if "Token fehlt oder reicht nicht" in str(fehlgeschlag)
                        else "verbindung_fehlgeschlagen"
                    )
                    platzhalter["grund"] = str(fehlgeschlag)
                except Exception as fehlgeschlag:
                    # Breit mit Absicht: ob der DNS-, TLS- oder Timeout-Fall
                    # eintritt, ist fuer den Menschen einer -- die Instanz
                    # ist nicht erreichbar, und mehr steht nicht im Dialog.
                    fehler["base"] = "host_nicht_erreichbar"
                    platzhalter["grund"] = f"{type(fehlgeschlag).__name__}"
                else:
                    await self.async_set_unique_id(host)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=host,
                        data={
                            CONF_HOST: host,
                            CONF_TOKEN: token or "",
                            CONF_PROVIDER: erkannt,
                            CONF_SCHEMA: schema,
                            CONF_VERIFY_SSL: zertifikat_pruefen,
                            CONF_SPRACHE: sprache,
                        },
                        description="verbunden",
                        description_placeholders={
                            "host": host,
                            "anzahl": str(len(funde)),
                            "anbieter": ANBIETER_WAHL.get(erkannt, erkannt),
                        },
                    )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_HOST,
                    default=(benutzereingabe or {}).get(CONF_HOST, "gitlab.com"),
                ): str,
                vol.Required(
                    CONF_PROVIDER,
                    default=(benutzereingabe or {}).get(CONF_PROVIDER, ANBIETER_AUTO),
                ): vol.In(ANBIETER_WAHL),
                vol.Optional(
                    CONF_TOKEN, description={"hint": "token_hint"}
                ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Optional(
                    CONF_VERIFY_SSL,
                    description={"hint": "verify_ssl_hint"},
                    default=(benutzereingabe or {}).get(CONF_VERIFY_SSL, True),
                ): bool,
                vol.Optional(
                    CONF_SPRACHE,
                    default=(benutzereingabe or {}).get(CONF_SPRACHE, STANDARD_SPRACHE),
                ): vol.In(SPRACH_WAHL),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=fehler,
            description_placeholders=platzhalter,
        )

    async def async_step_reauth(self, eintragsdaten: dict[str, Any]) -> FlowResult:
        """Nachschärfen eines Eintrags mit abgelaufenem Token (#17, 17.10.).

        Home Assistant startet diesen Weg, wenn der Lauf ``401/403``
        meldet (``ConfigEntryAuthFailed``). Der Eintrag selbst bleibt
        stehen -- nur das Token wird neu gefasst, nichts muss entfernt
        und neu angelegt werden.
        """
        self._reauth_eintrag = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        if self._reauth_eintrag is None:
            return self.async_abort(reason="eintrag_verschwunden")
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        """Nur das Token -- Host, Anbieter und Schalter bleiben, wie sie sind."""
        eintrag = self._reauth_eintrag
        assert eintrag is not None
        fehler: dict[str, str] = {}
        # super-z (#17, 17.10., Nachschau 05.11.): die Beschreibung des
        # Schritts nennt {grund} (strings.json, de.json, en.json) -- ohne
        # Wert an der ERSTEN Anzeige wirft das HA-Frontend (IntlMessage-
        # Format) den MissingValueError und zeigt "Translation Error"
        # statt des Texts. Hier steht der Klasse-Ausdruck fuer den einen
        # Fall, in dem sich der Weg bietet (401/403, s. async_step_reauth);
        # der echte Wortlaut folgt ab der ersten gescheiterten Runde.
        platzhalter: dict[str, str] = {
            "host": eintrag.data[CONF_HOST],
            "grund": "401/403",
        }

        if benutzereingabe is not None:
            token = (benutzereingabe.get(CONF_TOKEN) or "").strip() or None
            schema = eintrag.data.get(CONF_SCHEMA) or "https"
            anbieter = eintrag.data.get(CONF_PROVIDER) or ANBIETER_AUTO
            zertifikat_pruefen = bool(eintrag.data.get(CONF_VERIFY_SSL, True))
            host = eintrag.data[CONF_HOST]
            try:
                await verbindung_pruefen(
                    self.hass, host, token, anbieter, schema, zertifikat_pruefen
                )
            except ForgeFehler as fehlgeschlag:
                fehler["base"] = (
                    "token_reicht_nicht"
                    if "Token fehlt oder reicht nicht" in str(fehlgeschlag)
                    else "verbindung_fehlgeschlagen"
                )
                platzhalter["grund"] = str(fehlgeschlag)
            except Exception as fehlgeschlag:
                # Dieselbe Breite wie im user-Schritt: DNS, TLS oder
                # Timeout sind fuer den Menschen ein Fall.
                fehler["base"] = "host_nicht_erreichbar"
                platzhalter["grund"] = f"{type(fehlgeschlag).__name__}"
            else:
                return self.async_update_reload_and_abort(
                    eintrag,
                    data={**eintrag.data, CONF_TOKEN: token or ""},
                    reason="reauth_erfolgreich",
                )

        schema_form = vol.Schema(
            {
                vol.Required(CONF_TOKEN): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                )
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema_form,
            errors=fehler,
            description_placeholders=platzhalter,
        )

    async def async_step_import(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        """Der HACS-Katalog als eigener Eintrag (aus dem Optionsfluss).

        Kein Dialog, keine Pruefverbindung, kein Token: der Katalog ist
        oeffentlich, und ein erster Fehlschlag soll den Eintrag nicht
        verhindern -- Home Assistant versucht das Richten erneut.
        """
        await self.async_set_unique_id(KATALOG_HOST)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=KATALOG_HOST + " (HACS)",
            data={CONF_HOST: KATALOG_HOST, CONF_TOKEN: "", CONF_PROVIDER: GITHUB},
        )

    @staticmethod
    def async_get_options_flow(
        eintrag: config_entries.ConfigEntry,
    ) -> HaigsOptionen:
        return HaigsOptionen(eintrag)


#: Auswahl im Dialog (Issue #34) -- jede Sprache in ihrem eigenen Namen.
SPRACH_WAHL = {SPRACHE_DEUTSCH: "Deutsch", SPRACHE_ENGLISCH: "English"}


class HaigsOptionen(config_entries.OptionsFlow):
    """Abstand des Herzschlags und die Liste der Custom Repositories.

    Ohne Menue kaeme Stufe M3 in einen Konflikt mit M2: beide gehoeren
    in denselben Dialog, aber nur eins darf das erste Formular sein.
    Das Menue entschaerft das -- jede Stufe haengt ihren Punkt an.
    """

    def __init__(self, eintrag: config_entries.ConfigEntry) -> None:
        self._eintrag = eintrag
        self._adresse: tuple[RepositoryIdentity, RepositoryInfo] | None = None

    def _laufzeit(self) -> Any:
        """Die Laufzeit dieses Eintrags -- oder None, wenn nicht bereit."""
        return self.hass.data.get(DOMAIN, {}).get(self._eintrag.entry_id)

    # -- Menue --------------------------------------------------------
    async def async_step_init(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        if self._eintrag.data.get(CONF_PROVIDER) == GITHUB:
            # Der Katalog kennt keinen Entwicklermodus. Eigene Adressen
            # gehen seit Issue #38 ueber die GitHub-API, mit optionalem
            # Token gegen die Grenze von 60 Abfragen die Stunde.
            optionen = [
                "abstand",
                "repository",
                "github_token",
                "katalog",
                "eintraege",
                "karten",
                "installation",
                "sprache",
            ]
        else:
            optionen = [
                "abstand",
                "entwickler",
                "repository",
                "eintraege",
                "katalog",
                "karten",
                "installation",
                "sprache",
            ]
        return self.async_show_menu(step_id="init", menu_options=optionen)

    # -- Offizielle HACS-Repos als Quelle -----------------------------
    def _katalog_eintrag(self) -> config_entries.ConfigEntry | None:
        for eintrag in self.hass.config_entries.async_entries(DOMAIN):
            if eintrag.data.get(CONF_PROVIDER) == GITHUB:
                return eintrag
        return None

    async def async_step_katalog(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        """Schalter: den HACS-Katalog als eigene Quelle ein- oder ausschalten."""
        katalog = self._katalog_eintrag()
        if benutzereingabe is not None:
            an = bool(benutzereingabe[CONF_KATALOG])
            if an and katalog is None:
                await self.hass.config_entries.flow.async_init(
                    DOMAIN, context={"source": config_entries.SOURCE_IMPORT}, data={}
                )
            elif not an and katalog is not None:
                await self.hass.config_entries.async_remove(katalog.entry_id)
                if katalog.entry_id == self._eintrag.entry_id:
                    # Der eigene Eintrag ist weg: es gibt keine Optionen
                    # mehr, die man speichern koennte.
                    return self.async_abort(reason="katalog_entfernt")
            return self.async_create_entry(title="", data={**self._eintrag.options})
        return self.async_show_form(
            step_id="katalog",
            data_schema=vol.Schema(
                {vol.Required(CONF_KATALOG, default=katalog is not None): bool}
            ),
        )

    # -- Bahn M2: Abstand ---------------------------------------------
    async def async_step_abstand(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        if benutzereingabe is not None:
            # Die anderen Optionen bleiben stehen -- ein Formular schreibt
            # nur sein eigenes Feld (sonst loeschte der Abstand
            # den Entwicklermodus).
            return self.async_create_entry(
                title="",
                data={
                    **self._eintrag.options,
                    CONF_ABSTAND_MINUTEN: int(benutzereingabe[CONF_ABSTAND_MINUTEN]),
                },
            )

        aktuell = self._eintrag.options.get(
            CONF_ABSTAND_MINUTEN, STANDARD_ABSTAND_MINUTEN
        )
        return self.async_show_form(
            step_id="abstand",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ABSTAND_MINUTEN, default=aktuell): vol.All(
                        int, vol.Range(min=1)
                    )
                }
            ),
        )

    # -- Dashboard-Karten (Issue #40) -----------------------------------
    async def async_step_karten(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        """Schalter: installierte Karten selbst in die Ressourcen eintragen."""
        if benutzereingabe is not None:
            return self.async_create_entry(
                title="",
                data={
                    **self._eintrag.options,
                    CONF_KARTEN_RESSOURCEN: bool(benutzereingabe[CONF_KARTEN_RESSOURCEN]),
                },
            )
        aktuell = self._eintrag.options.get(CONF_KARTEN_RESSOURCEN, True)
        return self.async_show_form(
            step_id="karten",
            data_schema=vol.Schema(
                {vol.Required(CONF_KARTEN_RESSOURCEN, default=aktuell): bool}
            ),
        )

    # -- Installationen: der Reihe nach oder parallel (Issue #44) -------
    async def async_step_installation(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        """Wie viele Installationen gleichzeitig laufen duerfen."""
        if benutzereingabe is not None:
            return self.async_create_entry(
                title="",
                data={
                    **self._eintrag.options,
                    CONF_INSTALLATION: str(benutzereingabe[CONF_INSTALLATION]),
                    CONF_PARALLEL_MAX: int(benutzereingabe[CONF_PARALLEL_MAX]),
                },
            )
        optionen = self._eintrag.options
        unten, oben = PARALLEL_GRENZEN
        return self.async_show_form(
            step_id="installation",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_INSTALLATION,
                        default=optionen.get(CONF_INSTALLATION, INSTALLATION_SEQUENZIELL),
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=[INSTALLATION_SEQUENZIELL, INSTALLATION_PARALLEL],
                            translation_key=CONF_INSTALLATION,
                            mode=SelectSelectorMode.LIST,
                        )
                    ),
                    vol.Required(
                        CONF_PARALLEL_MAX,
                        default=optionen.get(CONF_PARALLEL_MAX, STANDARD_PARALLEL_MAX),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=unten, max=oben, step=1, mode=NumberSelectorMode.BOX
                        )
                    ),
                }
            ),
        )

    # -- Sprache (Issue #34) ------------------------------------------
    async def async_step_sprache(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        """Sprache der Entity-Attribute: Deutsch (Voreinstellung) oder English."""
        if benutzereingabe is not None:
            return self.async_create_entry(
                title="",
                data={
                    **self._eintrag.options,
                    CONF_SPRACHE: str(benutzereingabe[CONF_SPRACHE]),
                },
            )
        aktuell = sprache_von(self._eintrag.data, self._eintrag.options)
        return self.async_show_form(
            step_id="sprache",
            data_schema=vol.Schema(
                {vol.Required(CONF_SPRACHE, default=aktuell): vol.In(SPRACH_WAHL)}
            ),
        )

    # -- Entwicklermodus ----------------------------------------------
    async def async_step_entwickler(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        """Statt Releases den juengsten Stand des Standardzweigs laden."""
        if benutzereingabe is not None:
            return self.async_create_entry(
                title="",
                data={
                    **self._eintrag.options,
                    CONF_ENTWICKLERMODUS: bool(benutzereingabe[CONF_ENTWICKLERMODUS]),
                },
            )
        aktuell = bool(self._eintrag.options.get(CONF_ENTWICKLERMODUS, False))
        return self.async_show_form(
            step_id="entwickler",
            data_schema=vol.Schema(
                {vol.Required(CONF_ENTWICKLERMODUS, default=aktuell): bool}
            ),
        )

    # -- Bahn M3: Repository hinzufuegen -------------------------------
    async def async_step_repository(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        fehler: dict[str, str] = {}
        platzhalter: dict[str, str] = {}

        if benutzereingabe is not None:
            try:
                host, pfad = adresse_zerlegen(benutzereingabe.get(CONF_ADRESSE, ""))
            except AdresseUngueltig as fehlgeschlag:
                fehler["base"] = "adresse_ungueltig"
                platzhalter["grund"] = str(fehlgeschlag)
            else:
                if host != self._eintrag.data[CONF_HOST]:
                    fehler["base"] = "anderer_host"
                    platzhalter["host"] = host
                    platzhalter["eigener"] = self._eintrag.data[CONF_HOST]
                else:
                    return await self._pruefen_und_weiter(host, pfad)

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_ADRESSE,
                    default=(benutzereingabe or {}).get(CONF_ADRESSE, ""),
                ): str,
            }
        )
        return self.async_show_form(
            step_id="repository",
            data_schema=schema,
            errors=fehler,
            description_placeholders=platzhalter,
        )

    async def _pruefen_und_weiter(self, host: str, pfad: str) -> FlowResult:
        """Identitaet klaeren (ein einziger API-Abruf) und weiterreichen.

        Der Forge des LAUFENDEN Eintrags ist der richtige: er traegt
        bereits Host und Token. Der Laufweg entspricht identitaet() des
        Forges, nur ohne den zweiten Abruf.
        """
        fehler: dict[str, str] = {}
        platzhalter: dict[str, str] = {}
        laufzeit = self._laufzeit()

        if laufzeit is None:
            fehler["base"] = "nicht_bereit"
        else:
            try:
                info = await laufzeit.forge.repository(pfad)
            except Ratenlimit as fehlgeschlag:
                fehler["base"] = "ratenlimit"
                platzhalter["zeit"] = fehlgeschlag.frei_ab or "?"
            except NichtGefunden as fehlgeschlag:
                fehler["base"] = "nicht_gefunden"
                platzhalter["grund"] = str(fehlgeschlag)
            except ForgeFehler as fehlgeschlag:
                fehler["base"] = "verbindung_fehlgeschlagen"
                platzhalter["grund"] = str(fehlgeschlag)
            except Exception as fehlgeschlag:
                fehler["base"] = "host_nicht_erreichbar"
                platzhalter["grund"] = f"{type(fehlgeschlag).__name__}"
            else:
                identitaet = RepositoryIdentity(
                    provider=laufzeit.forge.provider,
                    host=laufzeit.forge.host,
                    provider_id=info.provider_id,
                    full_name=info.full_name,
                )
                if laufzeit.eintraege.vorhanden(identitaet.storage_key):
                    fehler["base"] = "bereits_vorhanden"
                    platzhalter["grund"] = (
                        identitaet.display_full_name + " steht bereits in der Liste"
                    )
                else:
                    self._adresse = (identitaet, info)
                    return await self.async_step_kategorie()

        schema = vol.Schema({vol.Required(CONF_ADRESSE, default=""): str})
        return self.async_show_form(
            step_id="repository",
            data_schema=schema,
            errors=fehler,
            description_placeholders=platzhalter,
        )

    async def async_step_kategorie(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        if self._adresse is None:
            # Ohne geprueftes Repository gibt es hier nichts zu waehlen.
            return await self.async_step_repository()

        identitaet, info = self._adresse
        fehler: dict[str, str] = {}
        platzhalter: dict[str, str] = {
            "name": identitaet.display_full_name,
            "host": identitaet.host,
            "themen": ", ".join(info.topics) or "-",
        }

        if benutzereingabe is not None:
            kategorie = str(benutzereingabe.get(CONF_KATEGORIE) or "")
            laufzeit = self._laufzeit()
            if laufzeit is None:
                fehler["base"] = "nicht_bereit"
            else:
                try:
                    eintrag = await laufzeit.eintraege.hinzufuegen(identitaet, kategorie)
                except BereitsVorhanden as fehlgeschlag:
                    fehler["base"] = "bereits_vorhanden"
                    platzhalter["grund"] = str(fehlgeschlag)
                except KategorieUnbekannt as fehlgeschlag:
                    fehler["base"] = "kategorie_unbekannt"
                    platzhalter["grund"] = str(fehlgeschlag)
                else:
                    _LOGGER.info(
                        "Custom Repository aufgenommen: %s (%s)",
                        eintrag.anzeigename,
                        eintrag.kategorie,
                    )
                    # Die Optionen bleiben, wie sie sind: der Eintrag
                    # lebt in der Ablage, nicht in den Optionen, und
                    # braucht deshalb keinen Neuanfang des Eintrags.
                    return self.async_create_entry(
                        title="", data=dict(self._eintrag.options)
                    )

        vorbelegung = kategorie_aus_topics(info.topics) or "integration"
        schema = vol.Schema(
            {vol.Required(CONF_KATEGORIE, default=vorbelegung): vol.In(KATEGORIEN)}
        )
        return self.async_show_form(
            step_id="kategorie",
            data_schema=schema,
            errors=fehler,
            description_placeholders=platzhalter,
        )

    # -- GitHub-Token (Issue #38) --------------------------------------
    async def async_step_github_token(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        """Optionales GitHub-Token: hebt die Grenze von 60 auf 5000 Abfragen.

        Es reist nur zu ``api.github.com`` (siehe ``GITHUB_TOKEN_HOST``).
        Ein leeres Feld entfernt ein gespeichertes Token. Der Eintrag
        laedt danach neu, damit der HTTP-Zugang das Token kennt.
        """
        if benutzereingabe is not None:
            token = str(benutzereingabe.get(CONF_TOKEN) or "").strip()
            self.hass.config_entries.async_update_entry(
                self._eintrag, data={**self._eintrag.data, CONF_TOKEN: token}
            )
            self.hass.config_entries.async_schedule_reload(self._eintrag.entry_id)
            return self.async_create_entry(title="", data=dict(self._eintrag.options))
        return self.async_show_form(
            step_id="github_token",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_TOKEN, default=""): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
        )

    # -- Bahn M3: Eintraege verwalten -----------------------------------
    async def async_step_eintraege(
        self, benutzereingabe: dict[str, Any] | None = None
    ) -> FlowResult:
        laufzeit = self._laufzeit()
        liste = list(laufzeit.eintraege) if laufzeit is not None else []

        if not liste:
            return self.async_abort(reason="liste_leer")

        fehler: dict[str, str] = {}
        platzhalter: dict[str, str] = {
            "liste": "\n".join(
                f"{eintrag.anzeigename} ({eintrag.kategorie})" for eintrag in liste
            )
        }
        if benutzereingabe is not None:
            schluessel = str(benutzereingabe.get(CONF_ENTFERNEN) or "")
            mit_dateien = bool(benutzereingabe.get(CONF_DATEIEN_DEINSTALLIEREN))
            if laufzeit is None:  # pragma: no cover -- Liste war eben noch da
                fehler["base"] = "nicht_bereit"
            else:
                try:
                    await self._entferne_mit_dateien(laufzeit, schluessel, mit_dateien)
                except KeyError:
                    fehler["base"] = "nicht_mehr_da"
                except DeinstallationNichtMoeglich as fehlschlag:
                    # Der Eintrag bleibt stehen: erst wenn die Dateien
                    # sauber weg sind, verschwindet er -- halbe Zustaende
                    # (Eintrag weg, Dateien als Geister) gibt es nicht.
                    fehler["base"] = "deinstallation_nicht_moeglich"
                    platzhalter["grund"] = str(fehlschlag)
                else:
                    return self.async_create_entry(
                        title="", data=dict(self._eintrag.options)
                    )

        auswahl = {eintrag.storage_key: eintrag.anzeigename for eintrag in liste}
        schema = vol.Schema(
            {
                vol.Required(CONF_ENTFERNEN): vol.In(auswahl),
                vol.Optional(CONF_DATEIEN_DEINSTALLIEREN, default=False): bool,
            }
        )
        return self.async_show_form(
            step_id="eintraege",
            data_schema=schema,
            errors=fehler,
            description_placeholders=platzhalter,
        )

    async def _entferne_mit_dateien(
        self, laufzeit: Any, schluessel: str, mit_dateien: bool
    ) -> None:
        """Eintrag entfernen -- mit Dateien in EINER Transaktion (#24).

        Bei ``mit_dateien`` verschwinden die Dateien VOR dem Eintrag:
        schlaegt die Deinstallation ab, bleibt der Eintrag stehen und der
        Dialog zeigt den Grund (die Checkbox abwaehlen und erneut
        entfernen ist dann der ehrliche Ausweg). Steht nichts im Stand,
        gibt es keine Dateien -- dann reist nur der Eintrag. Der Weg
        selbst ist der aus :mod:`.deinstallation`, denselben teilt der
        Panel-Befehl.
        """
        if not mit_dateien:
            await laufzeit.eintraege.entfernen(schluessel)
            return
        eintrag = laufzeit.eintraege.finde(schluessel)
        if eintrag is None:
            raise KeyError(schluessel)
        try:
            await deinstalliere_eintrag(self.hass, laufzeit, eintrag, schluessel)
        except NichtsInstalliert:
            pass  # kein Stand: keine Dateien -- nur den Eintrag mitnehmen
        else:
            _LOGGER.info(
                "Custom Repository ueber den Optionsdialog deinstalliert: %s",
                eintrag.anzeigename,
            )
        await laufzeit.eintraege.entfernen(schluessel)
