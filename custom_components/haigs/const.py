"""Konstanten der Home-Assistant-Schicht von HAIGS."""

from __future__ import annotations

#: Domain der Integration -- Home Assistant verlangt sie hier, das
#: Manifest nennt denselben Wert.
DOMAIN = "haigs"

#: Einstellfelder des Einrichtungsdialogs.
CONF_HOST = "host"
CONF_TOKEN = "token"
CONF_PROVIDER = "provider"
#: Das Schema der Instanz (``https`` oder ``http``, Issue GitHub #1).
#: Eintraege aus der Zeit davor tragen keins -- dann gilt ``https``.
CONF_SCHEMA = "schema"
#: Zertifikat pruefen? Aus, sobald der Mensch die Instanz mit einem
#: selbstsignierten Zertifikat betreibt (#26). Eintraege aus der Zeit
#: davor tragen das Feld nicht -- dann gilt ``True`` (geprueft), und
#: ihr Verhalten bleibt Stueck fuer Stueck dasselbe.
CONF_VERIFY_SSL = "verify_ssl"

#: Der Wert "auto" im Dialog: die Schmiede soll erkennen, welcher
#: Anbieter unter der Adresse antwortet. Die anderen
#: Werte sind die Namen aus ``core.identity`` -- hier steht nur das
#: eine Wort, das kein Anbieter ist.
ANBIETER_AUTO = "auto"

#: Option im Optionsfluss: die offiziellen HACS-Repositories als eigene
#: Quelle anzeigen (Katalog-Eintrag anlegen oder entfernen). Der Wert
#: lebt nicht in den Optionen, sondern darin, ob der Eintrag existiert.
CONF_KATALOG = "katalog_anzeigen"

#: Option des Herzschlags: Abstand in Minuten (Meilenstein M2:
#: "DataUpdateCoordinator mit einstellbarem Abstand").
CONF_ABSTAND_MINUTEN = "abstand_minuten"

#: Option des Entwicklermodus: statt Releases installiert
#: HAIGS den juengsten Stand des Standardzweigs -- fuer alle
#: Repositories dieser Instanz. Aus ist die Voreinstellung.
CONF_ENTWICKLERMODUS = "entwicklermodus"

#: Option "Sprache" (Issue #34): in welcher Sprache die Attribute der
#: update-Entities heissen. Deutsch ist die Voreinstellung -- Eintraege
#: ohne das Feld bleiben, wie sie waren. Die Oberflaechentexte folgen
#: weiter der Sprache von Home Assistant (translations/).
CONF_SPRACHE = "sprache"

#: Option "Dashboard-Karten" (Issue #40): installierte Karten selbst in
#: die Lovelace-Ressourcen eintragen. An ist die Voreinstellung, wie bei
#: HACS.
CONF_KARTEN_RESSOURCEN = "karten_ressourcen"

#: Option "Installationen" (Issue #44): der Reihe nach (Voreinstellung)
#: oder parallel mit hoechstens ``parallel_max`` gleichzeitig.
CONF_INSTALLATION = "installation"
CONF_PARALLEL_MAX = "parallel_max"
INSTALLATION_SEQUENZIELL = "sequenziell"
INSTALLATION_PARALLEL = "parallel"
STANDARD_PARALLEL_MAX = 3
PARALLEL_GRENZEN = (2, 10)
SPRACHE_DEUTSCH = "de"
SPRACHE_ENGLISCH = "en"
SPRACHEN = (SPRACHE_DEUTSCH, SPRACHE_ENGLISCH)
STANDARD_SPRACHE = SPRACHE_DEUTSCH

#: Attributnamen der update-Entity je Sprache. Der deutsche Satz ist
#: das Original; der englische ist seine Uebersetzung Wort fuer Wort.
ATTRIBUT_NAMEN: dict[str, dict[str, str]] = {
    SPRACHE_DEUTSCH: {
        "quelle": "quelle",
        "tag": "tag",
        "veroeffentlicht_am": "veroeffentlicht_am",
        "kategorie": "kategorie",
        "vorabversionen": "vorabversionen",
        "fehler": "fehler",
    },
    SPRACHE_ENGLISCH: {
        "quelle": "source",
        "tag": "tag",
        "veroeffentlicht_am": "published_at",
        "kategorie": "category",
        "vorabversionen": "prereleases",
        "fehler": "error",
    },
}


def sprache_von(daten: object, optionen: object) -> str:
    """Die gewaehlte Sprache eines Eintrags: Optionen vor Daten, sonst Deutsch."""
    for quelle in (optionen, daten):
        wert = quelle.get(CONF_SPRACHE) if hasattr(quelle, "get") else None
        if wert in SPRACHEN:
            return str(wert)
    return STANDARD_SPRACHE


#: Standardabstand des Herzschlags -- ein halber Tag. GitLab bemerkt
#: das nicht, Menschen bekommen Updates am gleichen Tag noch mit.
STANDARD_ABSTAND_MINUTEN = 720

#: Version der Ablage (homeassistant.helpers.storage). Die 1 ist
#: ernst gemeint: jede Form-Aenderung bekommt eine Migration und erst
#: dann eine neue Zahl (siehe ablage.py).
ABLAGE_VERSION = 1

#: Version des Lagers -- der Zwischenspeicher des Ladens.
#: Dieselbe Ernsthaftigkeit wie bei der Ablage: die Form ist neu, die
#: 1 ist ihr Anfang; jede kuenftige Umdeutung bekommt eine Migration.
LAGER_VERSION = 1

#: Das Ereignis, das der Laden feuert, sobald das Lager frisch liegt.
#: Das Panel hoert darauf und malt neu, ohne dass jemand einen Knopf
#: drueckt -- offen bleiben und zuschauen genuegt.
EREIGNIS_AKTUALISIERT = DOMAIN + "_aktualisiert"

#: Wie lange nach dem Start der erste Hintergrund-Lauf des Lagers
#: kommt (Sekunden). Der Laden soll nach dem Neustart nicht leer
#: aufgehen; 45 Sekunden geben Home Assistant Zeit, zuerst alles
#: andere anzustellen, bevor die Instanz durchsucht wird.
LAGER_START_VERZOEGERUNG_SEK = 45

#: Um wie viel der Herzschlag-Takt hinter dem Takt des Aktualisierers
#: herhaengt (Sekunden, Ticket #23). Beide Koordinatoren werden beim
#: Richten kurz nacheinander bewaffnet; Home Assistant streut jede
#: Faellichkeit selbst um bis zu eine halbe Sekunde -- welcher Takt
#: zuerst feuert, bleibt damit eine Zufallsfrage. Der Versatz trennt
#: die Takte um ein Vielfaches davon: erst der Aktualisierer, dann
#: der Herzschlag. Dieselbe Schule wie die Start-Verzoegerung des
#: Lagers; fuer einen minuetlichen Takt bleibt der Verzug unsichtbar.
HERZSCHLAG_VERSATZ_SEK = 45


def host_normalisieren(host: str) -> str:
    """Bringt jede Menscheneingabe auf die Form ``gitlab.example.net``.

    Nebeneffekt mit Absicht: Wer den Link eines Projekts einfuegt
    (``https://GitLab.Example.Net/gruppe/projekt``), bekommt daraus den
    Host -- das Projekt selbst ist Stufe M3. Kleinschreibung, weil es
    fuer Hosts egal ist, fuer Speicherschluessel aber nicht.
    """
    gereinigt = host.strip()
    for praefix in ("https://", "http://"):
        if gereinigt.startswith(praefix):
            gereinigt = gereinigt[len(praefix) :]
            break
    return gereinigt.split("/", 1)[0].lower()


def schema_aus_eingabe(host: str) -> str:
    """Das Schema, das der Mensch eingegeben hat -- ``https`` ohne Angabe.

    Nur ein ausdrueckliches ``http://`` schaltet auf Klartext: selbst
    gehostete Forgejo/Gitea im LAN laufen oft ohne TLS (GitHub #1).
    Der Host bleibt davon unberuehrt, er ist der Speicherschluessel.
    """
    return "http" if host.strip().lower().startswith("http://") else "https"


#: Wohin das Token eines GitHub-Eintrags reist (Issue #38): nur zur API.
#: github.com selbst bekommt es nie -- Release-Anhaenge werden von dort
#: auf fremde Speicher-Hosts umgeleitet.
GITHUB_TOKEN_HOST = "https://api.github.com"


def token_host_mit_schema(
    host: str, schema: str | None, anbieter: str | None = None
) -> str:
    """Der token_host MIT Schema fuer den Forge-Klienten (Codex C03,
    Befund 5).

    Der gespeicherte Host ist schemalos — er ist der Speicherschluessel.
    Der Klient vergleicht aber Schema und Port: ein schemaloser Host
    zaehlte dort still als https (Port 443), waehrend die echte URL
    einer http-Forge Port 80 traegt — das ``Authorization``-Kopf fehlte
    still. Der token_host reist deshalb mit dem Schema des Eintrags;
    Eintraege ohne Schema-Feld bleiben bei https, wie sie es immer
    waren.
    """
    if anbieter == "github":
        return GITHUB_TOKEN_HOST
    return f"{schema or 'https'}://{host}"


def ablage_schluessel(host: str) -> str:
    """Speicherschlüssel der Ablage für eine Instanz.

    Der Host steckt drin, damit mehrere Instanzen nebeneinander
    existieren (gitlab.com und die eigene) ohne sich zu verdraengen --
    dieselbe Unterscheidung wie im storage_key des Kerns.
    """
    return DOMAIN + "." + host.replace(".", "_").replace(":", "_")


def lager_schluessel(host: str) -> str:
    """Speicherschluessel des Lagers fuer eine Instanz.

    Das Lager ist der Zwischenspeicher des Ladens: die Zeilen der
    Liste und die Funde des letzten Scans, damit der Laden nie leer
    aufgeht -- nicht beim Betreten, nicht nach dem Neustart. Es liegt
    in einer eigenen Datei neben der Ablage, weil es abgeleitetes
    Wissen ist: alles darin laesst sich aus Instanz und Ablage
    wiederherstellen, die Ablage bleibt die Wahrheit.
    """
    return DOMAIN + ".lager." + host.replace(".", "_").replace(":", "_")
