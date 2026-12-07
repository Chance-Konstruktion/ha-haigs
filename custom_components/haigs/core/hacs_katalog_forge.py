"""Der HACS-Katalog als Schmiede -- alles in einem Laden.

Wer HAIGS statt HACS benutzen will, braucht die Repositories, die
HACS kennt. HACS selbst laedt seine Liste aus einem oeffentlichen
Katalog (``data-v2.hacs.xyz``): je Kategorie eine JSON-Datei mit Name,
Beschreibung, Sternen, Downloads, Domain, letzter Version und Datum.
Genau diesen Katalog liest diese Schmiede -- und kommt damit ohne
einzigen Abruf der GitHub-API aus (die erlaubt ohne Token nur 60
Abfragen die Stunde, und ein Token wollen wir niemandem abverlangen):

* Liste, Stammdaten, Versionen  -> der Katalog (ETag-Zwischenspeicher)
* README und ``hacs.json``      -> ``raw.githubusercontent.com``
* Archiv einer Version          -> ``codeload.github.com``
* Release-ZIP (``zip_release``) -> ``github.com/.../releases/download``

Eigene GitHub-Repositories (Issue #38): steht ein Repository NICHT im
Katalog, fragt die Schmiede die GitHub-API (``api.github.com``) -- fuer
Stammdaten, Releases mit Anhaengen, Tags und den Kopf eines Zweigs.
Ohne Token erlaubt GitHub 60 Abfragen die Stunde; der
ETag-Zwischenspeicher des HTTP-Zugangs macht jede unveraenderte
Wiederholung zu einem 304, der nicht zaehlt. Katalog-Repositories
bleiben beim Katalog und kosten keine einzige API-Abfrage.
"""

from __future__ import annotations

import asyncio
import copy
import io
import json
import re
import stat
import time
import zipfile
import zlib
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote, unquote

from . import entpacken
from .entdeckung import Fund
from .forge import Commit, ForgeFehler, HttpClient, NichtGefunden, Release, RepositoryInfo
from .identity import GITHUB, RepositoryIdentity
from .validierung import Befund

#: Der Katalog, aus dem HACS selbst liest.
KATALOG_URL = "https://data-v2.hacs.xyz/{kategorie}/data.json"

#: Die Kategorien des Katalogs -- dieselben Worte wie in HAIGS.
KATALOG_KATEGORIEN = ("integration", "plugin", "theme")

#: Wie lange der Katalog als frisch gilt. HACS selbst erneuert ihn
#: nicht oefter; der ETag macht jeden Abruf danach ohnehin billig.
KATALOG_FRISCH_SEK = 3 * 3600

#: Der Host, unter dem die Katalog-Repositories stehen.
KATALOG_HOST = "github.com"


#: Die GitHub-API -- nur fuer Repositories ausserhalb des Katalogs (#38).
API = "https://api.github.com"

#: So viele Releases holt eine Abfrage: genau eine Seite, eine Anfrage.
API_RELEASES = 30

#: ``besitzer/repo`` -- mehr nimmt die API-Seite nicht an. Was sonst in
#: einer Adresse steht (``/tree/main``, ``.git``), ist kein Repository.
_GITHUB_PFAD = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def github_pfad(pfad: str) -> str:
    """``besitzer/repo`` aus einem Adresspfad, sonst :class:`NichtGefunden`."""
    sauber = pfad.strip().strip("/").removesuffix(".git")
    if not _GITHUB_PFAD.fullmatch(sauber) or any(
        teil in (".", "..") for teil in sauber.split("/")
    ):
        raise NichtGefunden(
            f"{pfad!r} ist keine GitHub-Repository-Adresse (besitzer/repo)"
        )
    return sauber


def _api_info(roh: dict[str, Any]) -> RepositoryInfo:
    """Eine Antwort von ``/repos/besitzer/repo`` als Stammdaten."""
    voll = str(roh.get("full_name") or "")
    web = str(roh.get("html_url") or "https://github.com/" + voll)
    besitzer = roh.get("owner") if isinstance(roh.get("owner"), dict) else {}
    return RepositoryInfo(
        provider_id=str(roh["id"]),
        full_name=voll,
        beschreibung=str(roh.get("description") or ""),
        standardzweig=str(roh.get("default_branch") or "HEAD"),
        topics=tuple(str(t) for t in (roh.get("topics") or ())),
        sterne=int(roh.get("stargazers_count") or 0),
        offene_tickets=int(roh.get("open_issues_count") or 0),
        archiviert=bool(roh.get("archived")),
        web_url=web,
        tickets_url=web + "/issues",
        releases_url=web + "/releases",
        avatar_url=str(besitzer.get("avatar_url") or ""),
        zuletzt_aktiv=str(roh.get("pushed_at") or ""),
    )


#: Marke am Ende einer Anhang-Adresse: "diese Einzeldatei in ein ZIP packen".
_EINZELDATEI = "#haigs-einzeldatei"


def _ohne_symlinks(archiv: bytes) -> bytes:
    """Das Quellarchiv ohne Symlinks, mit begrenzter Dekomprimierung.

    GitHub-Quellarchive enthalten manchmal Symlinks, die der Kern
    bewusst abweist. Beim Entfernen wird jeder andere Eintrag in ein
    neues ZIP kopiert. Die zentrale Dateigroesse allein ist dabei kein
    ausreichender Schutz: geoeffnet wird gestreamt und die tatsaechlich
    gelesenen Bytes werden je Datei und ueber das ganze Archiv gezaehlt.
    """
    grenzen = entpacken.EntpackGrenzen()
    try:
        with zipfile.ZipFile(io.BytesIO(archiv)) as quelle:
            infos = quelle.infolist()
            if len(infos) > grenzen.eintraege:
                raise entpacken.GrenzeUeberschritten(
                    f"{len(infos)} Eintraege, Grenze ist {grenzen.eintraege}"
                )
            gesehen: set[str] = set()
            for info in infos:
                if info.filename in gesehen:
                    raise entpacken.BoesesArtefakt(
                        f"Name kommt doppelt vor: {info.filename!r}"
                    )
                gesehen.add(info.filename)
            symlinks = {
                id(info) for info in infos if stat.S_ISLNK(info.external_attr >> 16)
            }
            if not symlinks:
                return archiv

            # Erst die Metadaten pruefen, damit bekannte Ueberlaengen vor
            # dem Oeffnen irgendeines Dateiinhalts abgewiesen werden.
            gesamt_metadaten = 0
            for info in infos:
                if id(info) in symlinks or info.is_dir():
                    continue
                if info.file_size > grenzen.einzeldatei:
                    raise entpacken.GrenzeUeberschritten(
                        f"{info.filename!r} entpackt {info.file_size} Bytes, "
                        f"Grenze je Datei ist {grenzen.einzeldatei}"
                    )
                gesamt_metadaten += info.file_size
                if gesamt_metadaten > grenzen.gesamtgroesse:
                    raise entpacken.GrenzeUeberschritten(
                        "Archiv ueberschreitet die Grenze von "
                        f"{grenzen.gesamtgroesse} entpackten Bytes"
                    )

            ziel = io.BytesIO()
            gelesen_gesamt = 0
            with zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as neu:
                for info in infos:
                    if id(info) in symlinks:
                        continue
                    if info.is_dir():
                        neu.writestr(copy.copy(info), b"")
                        continue

                    gelesen_datei = 0
                    with (
                        quelle.open(info) as eingabe,
                        neu.open(copy.copy(info), "w") as ausgabe,
                    ):
                        while True:
                            # Ein Byte ueber der verbleibenden Grenze reicht
                            # aus, um eine falsche Dateigroessen-Angabe zu
                            # erkennen, ohne einen grossen Puffer anzulegen.
                            max_lesen = min(
                                1024 * 1024,
                                grenzen.einzeldatei - gelesen_datei + 1,
                                grenzen.gesamtgroesse - gelesen_gesamt + 1,
                            )
                            block = eingabe.read(max_lesen)
                            if not block:
                                break
                            gelesen_datei += len(block)
                            gelesen_gesamt += len(block)
                            if gelesen_datei > grenzen.einzeldatei:
                                raise entpacken.GrenzeUeberschritten(
                                    f"{info.filename!r} ueberschreitet die "
                                    f"Grenze je Datei von {grenzen.einzeldatei} Bytes"
                                )
                            if gelesen_gesamt > grenzen.gesamtgroesse:
                                raise entpacken.GrenzeUeberschritten(
                                    "Archiv ueberschreitet die Grenze von "
                                    f"{grenzen.gesamtgroesse} entpackten Bytes"
                                )
                            ausgabe.write(block)
            return ziel.getvalue()
    except (zipfile.BadZipFile, ValueError, zlib.error, EOFError):
        return archiv


def _einzel_zip(hacs: dict[str, Any], gewuenscht: str, inhalt: bytes) -> bytes:
    """Release-Datei und ``hacs.json`` als ZIP (CPU-Arbeit, laeuft im Thread)."""
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as zip_datei:
        zip_datei.writestr("hacs.json", json.dumps(hacs or {"filename": gewuenscht}))
        zip_datei.writestr(gewuenscht, inhalt)
    return puffer.getvalue()


def _info(repo_id: str, roh: dict[str, Any], kategorie: str) -> RepositoryInfo:
    """Eine Zeile des Katalogs als Stammdaten."""
    voll = str(roh.get("full_name") or "")
    besitzer = voll.split("/", 1)[0]
    domain = str(roh.get("domain") or "")
    # Das Bild: bei Integrationen das Marken-Icon (dasselbe, das HACS
    # zeigt), sonst das Bild des Besitzers auf GitHub.
    bild = (
        f"https://brands.home-assistant.io/_/{domain}/icon.png"
        if kategorie == "integration" and domain
        else f"https://github.com/{besitzer}.png?size=64"
    )
    themen = tuple(str(t) for t in (roh.get("topics") or ()))
    return RepositoryInfo(
        provider_id=str(repo_id),
        full_name=voll,
        beschreibung=str(roh.get("description") or ""),
        # raw.githubusercontent.com versteht HEAD als Standardzweig --
        # der Katalog nennt den Zweig nicht, und nachfragen hiesse API.
        standardzweig="HEAD",
        topics=("hacs", "hacs-" + kategorie, *themen),
        sterne=int(roh.get("stargazers_count") or 0),
        offene_tickets=int(roh.get("open_issues") or 0),
        archiviert=False,
        web_url="https://github.com/" + voll,
        tickets_url="https://github.com/" + voll + "/issues",
        releases_url="https://github.com/" + voll + "/releases",
        avatar_url=bild,
        downloads=int(roh.get("downloads") or 0),
        zuletzt_aktiv=str(roh.get("last_updated") or ""),
    )


class HacsKatalogForge:
    """Umsetzung von :class:`~forge.Forge` ueber den HACS-Katalog."""

    provider = GITHUB

    def __init__(
        self, http: HttpClient, host: str = KATALOG_HOST, schema: str = "https"
    ) -> None:
        self.http = http
        self.host = KATALOG_HOST
        self.schema = "https"  # der Katalog kennt nur github.com
        self._zeilen: dict[str, tuple[dict[str, Any], str]] = {}
        self._nach_name: dict[str, str] = {}
        self._geholt_am = 0.0

    # -- der Katalog --------------------------------------------------
    async def katalog(
        self, frisch: bool = False
    ) -> dict[str, tuple[dict[str, Any], str]]:
        """Alle Zeilen: Repo-ID -> (Rohdaten, Kategorie).

        Scheitert eine Kategorie, bleibt ihr alter Stand stehen; scheitern
        alle beim ersten Mal, ist das ein Fehler der Schmiede.
        """
        if (
            self._zeilen
            and not frisch
            and time.monotonic() - self._geholt_am < KATALOG_FRISCH_SEK
        ):
            return self._zeilen
        neu: dict[str, tuple[dict[str, Any], str]] = {}
        gescheitert: list[str] = []
        for kategorie in KATALOG_KATEGORIEN:
            try:
                roh = await self.http.get_json(KATALOG_URL.format(kategorie=kategorie))
            except Exception as fehler:  # noqa: BLE001 - eine Kategorie darf fehlen
                gescheitert.append(f"{kategorie}: {fehler}")
                neu.update({k: v for k, v in self._zeilen.items() if v[1] == kategorie})
                continue
            if not isinstance(roh, dict):
                gescheitert.append(f"{kategorie}: unerwartete Antwort")
                continue
            for repo_id, zeile in roh.items():
                if isinstance(zeile, dict) and "/" in str(zeile.get("full_name") or ""):
                    neu[str(repo_id)] = (zeile, kategorie)
        if not neu:
            raise ForgeFehler("HACS-Katalog nicht erreichbar: " + "; ".join(gescheitert))
        self._zeilen = neu
        self._nach_name = {
            str(zeile["full_name"]).lower(): repo_id
            for repo_id, (zeile, _) in neu.items()
        }
        self._geholt_am = time.monotonic()
        return self._zeilen

    async def _zeile(self, pfad: str) -> tuple[str, dict[str, Any], str]:
        katalog = await self.katalog()
        repo_id = self._nach_name.get(pfad.strip("/").lower())
        if repo_id is None:
            raise NichtGefunden(pfad + " steht nicht im HACS-Katalog")
        zeile, kategorie = katalog[repo_id]
        return repo_id, zeile, kategorie

    async def kategorie(self, pfad: str) -> str:
        """Die Kategorie, unter der HACS das Repository fuehrt."""
        return (await self._zeile(pfad))[2]

    async def katalog_funde(self, stichwort: str | None = None) -> list:
        """Der ganze Katalog als Funde -- ohne ``hacs.json``-Abruf je Repo.

        HACS hat jedes Repository bei der Aufnahme in den Katalog schon
        geprueft; ein zweiter Abruf je Kandidat waeren ueber 4000
        Anfragen an GitHub bei jedem Lauf.
        """
        nadel = (stichwort or "").strip().lower()
        funde = []
        for repo_id, (zeile, kategorie) in (await self.katalog()).items():
            info = _info(repo_id, zeile, kategorie)
            if nadel and nadel not in (info.full_name + " " + info.beschreibung).lower():
                continue
            identitaet = RepositoryIdentity(
                provider=self.provider,
                host=self.host,
                provider_id=info.provider_id,
                full_name=info.full_name,
            )
            name = str(
                (zeile.get("manifest") or {}).get("name")
                or zeile.get("manifest_name")
                or ""
            )
            funde.append(
                Fund(
                    identitaet,
                    info,
                    Befund(True, kategorie=kategorie, name=name),
                    letzte_version=str(zeile.get("last_version") or ""),
                )
            )
        return funde

    # -- Stammdaten ---------------------------------------------------
    async def repository(self, pfad: str) -> RepositoryInfo:
        if await self._im_katalog(pfad):
            repo_id, zeile, kategorie = await self._zeile(pfad)
            return _info(repo_id, zeile, kategorie)
        return await self._api_repo("/repos/" + github_pfad(pfad))

    async def repository_nach_id(
        self, anbieter_id: str, pfad: str = ""
    ) -> RepositoryInfo:
        try:
            katalog = await self.katalog()
        except ForgeFehler:
            katalog = {}
        if str(anbieter_id) in katalog:
            zeile, kategorie = katalog[str(anbieter_id)]
            return _info(str(anbieter_id), zeile, kategorie)
        # Nicht (mehr) im Katalog: ein eigenes GitHub-Repository. Die
        # numerische ID traegt auch hier ueber jede Umbenennung (#38).
        if not str(anbieter_id).isdigit():
            raise NichtGefunden(f"ID {anbieter_id} ist keine GitHub-ID")
        return await self._api_repo(f"/repositories/{anbieter_id}")

    # -- eigene GitHub-Repositories (#38) -----------------------------
    async def _im_katalog(self, pfad: str) -> bool:
        """Steht ``pfad`` im Katalog? Ist der Katalog weg, gilt: nein."""
        try:
            await self.katalog()
        except ForgeFehler:
            return False
        return pfad.strip("/").lower() in self._nach_name

    async def _api(self, adresse: str, params: dict[str, str] | None = None) -> Any:
        """Eine Seite der GitHub-API -- nie ein Weiterblaettern."""
        return await self.http.get_json(API + adresse, params, seiten=1)

    async def _api_repo(self, adresse: str) -> RepositoryInfo:
        roh = await self._api(adresse)
        if (
            not isinstance(roh, dict)
            or "id" not in roh
            or "/" not in str(roh.get("full_name") or "")
        ):
            raise NichtGefunden(f"GitHub kennt {adresse} nicht")
        return _api_info(roh)

    async def _api_releases(self, pfad: str) -> list[Release]:
        """Releases ueber die API, neueste zuerst, ohne Entwuerfe.

        Die Anhaenge folgen derselben Regel wie beim Katalog: nennt die
        ``hacs.json`` ein ``zip_release``, zaehlt genau dieses ZIP; nennt
        sie eine Einzeldatei, wird die gepackt; sonst stehen alle ZIPs
        da, und bei mehr als einem nimmt die Installation das
        Quellarchiv statt zu raten.
        """
        voll = github_pfad(pfad)
        roh = await self._api(f"/repos/{voll}/releases", {"per_page": str(API_RELEASES)})
        if not isinstance(roh, list):
            return []
        liste = [
            r
            for r in roh
            if isinstance(r, dict) and r.get("tag_name") and not r.get("draft")
        ]
        if not liste:
            return []
        hacs = await self._hacs_json(voll, str(liste[0]["tag_name"]))
        datei = str(hacs.get("filename") or "")
        ergebnis: list[Release] = []
        for r in liste:
            tag = str(r["tag_name"])
            adresse = (
                f"https://github.com/{voll}/releases/download/{quote(tag, safe='/')}/"
            )
            zips = {
                str(a["name"]): adresse + quote(str(a["name"]))
                for a in (r.get("assets") or ())
                if isinstance(a, dict)
                and str(a.get("name") or "").lower().endswith(".zip")
                and "/" not in str(a.get("name"))
            }
            if hacs.get("zip_release") and datei.lower().endswith(".zip"):
                anhaenge = {datei: adresse + quote(datei)}
            elif datei and not hacs.get("zip_release"):
                anhaenge = {
                    datei + ".zip": adresse + PurePosixPath(datei).name + _EINZELDATEI
                }
            else:
                anhaenge = zips
            ergebnis.append(
                Release(
                    tag=tag,
                    name=str(r.get("name") or tag),
                    beschreibung=str(r.get("body") or ""),
                    veroeffentlicht_am=str(r.get("published_at") or ""),
                    vorabversion=bool(r.get("prerelease")),
                    anhaenge=anhaenge,
                )
            )
        return ergebnis

    async def identitaet(self, pfad: str) -> RepositoryIdentity:
        info = await self.repository(pfad)
        return RepositoryIdentity(
            provider=self.provider,
            host=self.host,
            provider_id=info.provider_id,
            full_name=info.full_name,
        )

    async def suche_nach_topic(
        self,
        topic: str = "hacs",
        gruppe: str | None = None,
        stichwort: str | None = None,
        mit_untergruppen: bool = True,
        grenze: int | None = None,
    ) -> list[RepositoryInfo]:
        """Der Katalog als Kandidatenliste (fuer Herzschlag und Probe)."""
        nadel = (stichwort or "").strip().lower()
        ergebnis: list[RepositoryInfo] = []
        for repo_id, (zeile, kategorie) in (await self.katalog()).items():
            info = _info(repo_id, zeile, kategorie)
            if gruppe and not info.full_name.lower().startswith(
                gruppe.lower().strip("/") + "/"
            ):
                continue
            if nadel and nadel not in (info.full_name + " " + info.beschreibung).lower():
                continue
            ergebnis.append(info)
            if grenze is not None and len(ergebnis) >= grenze:
                break
        return ergebnis

    # -- Versionen ----------------------------------------------------
    async def _hacs_json(self, pfad: str, ref: str) -> dict[str, Any]:
        try:
            roh = await self.datei(pfad, "hacs.json", ref)
            daten = json.loads(roh.decode("utf-8", errors="replace"))
        except Exception:  # noqa: BLE001 - ohne hacs.json gilt das Quellarchiv
            return {}
        return daten if isinstance(daten, dict) else {}

    async def releases(self, pfad: str) -> list[Release]:
        """Die letzte Version laut Katalog -- mit dem ZIP, wenn HACS eins nimmt.

        Steht in der ``hacs.json`` des Tags ``zip_release`` samt
        ``filename``, laedt HACS dieses ZIP aus dem Release; HAIGS
        tut dasselbe (es ist der Anhang, den die Installation zuerst
        nimmt). Sonst bleibt das Quellarchiv des Tags.
        """
        if not await self._im_katalog(pfad):
            return await self._api_releases(pfad)
        _, zeile, _ = await self._zeile(pfad)
        tag = str(zeile.get("last_version") or "")
        if not tag:
            return []
        anhaenge: dict[str, str] = {}
        hacs = await self._hacs_json(pfad, tag)
        datei = str(hacs.get("filename") or "")
        # Codex C03, Befund 6: der Tag reist gequotet in die Adresse
        # (ein Leerzeichen macht daraus sonst eine ungueltige URL),
        # Schraegstriche bleiben Schraegstriche — GitHub nennt einen
        # Tag mit Schraegstrich als mehrere Pfadsegmente, und der
        # Rueckweg in _einzeldatei traegt das ganze Stueck wieder heim.
        adresse = f"https://github.com/{pfad}/releases/download/{quote(tag, safe='/')}/"
        if hacs.get("zip_release") and datei.lower().endswith(".zip"):
            anhaenge[datei] = adresse + datei
        elif datei and not hacs.get("zip_release") and tag:
            # Plugins und Themes: HACS laedt die gebaute Einzeldatei aus
            # dem Release. Sie wird beim Laden in ein kleines ZIP gepackt
            # (siehe anhang), damit die Installation einen Weg kennt.
            anhaenge[datei + ".zip"] = adresse + PurePosixPath(datei).name + _EINZELDATEI
        return [
            Release(
                tag=tag,
                name=tag,
                veroeffentlicht_am=str(zeile.get("last_updated") or ""),
                vorabversion=False,
                anhaenge=anhaenge,
            )
        ]

    async def tags(self, pfad: str) -> list[str]:
        """Der Katalog kennt keine Tags ausser der letzten Version.

        Eigene Repositories fragen die API: eine Seite, hoechstens 100.
        """
        if await self._im_katalog(pfad):
            return []
        roh = await self._api(f"/repos/{github_pfad(pfad)}/tags", {"per_page": "100"})
        if not isinstance(roh, list):
            return []
        return [str(t["name"]) for t in roh if isinstance(t, dict) and t.get("name")]

    async def zweig_stand(self, pfad: str, zweig: str) -> Commit:
        if await self._im_katalog(pfad):
            raise ForgeFehler(
                "Den Entwicklermodus gibt es fuer den HACS-Katalog nicht -- "
                "er braeuchte die GitHub-API"
            )
        roh = await self._api(
            f"/repos/{github_pfad(pfad)}/commits/{quote(zweig, safe='')}"
        )
        if not isinstance(roh, dict) or not roh.get("sha"):
            raise NichtGefunden(f"Zweig {zweig} gibt es in {pfad} nicht")
        commit = roh.get("commit") if isinstance(roh.get("commit"), dict) else {}
        autor = commit.get("committer")
        autor = autor if isinstance(autor, dict) else {}
        return Commit(
            sha=str(roh["sha"]),
            datum=str(autor.get("date") or ""),
            nachricht=str(commit.get("message") or "").split("\n", 1)[0],
        )

    # -- Inhalte ------------------------------------------------------
    async def datei(self, pfad: str, datei: str, ref: str) -> bytes:
        return await self.http.get_bytes(
            f"https://raw.githubusercontent.com/{pfad}/{ref or 'HEAD'}/{datei}"
        )

    async def archiv_url(self, pfad: str, ref: str) -> str:
        return f"https://codeload.github.com/{pfad}/zip/{ref}"

    async def archiv(self, pfad: str, ref: str) -> bytes:
        roh = await self.http.get_bytes(await self.archiv_url(pfad, ref))
        # Entpacken und neu packen ist CPU-Arbeit: nie auf der Ereignisschleife
        # von Home Assistant (Review frenck, hacs/default#11671).
        return await asyncio.to_thread(_ohne_symlinks, roh)

    async def anhang(self, url: str) -> bytes:
        if not url.endswith(_EINZELDATEI):
            return await self.http.get_bytes(url)
        return await self._einzeldatei(url[: -len(_EINZELDATEI)])

    async def _einzeldatei(self, url: str) -> bytes:
        """Eine Release-Datei als ZIP mit der zugehoerigen ``hacs.json``.

        Gibt es sie im Release nicht, sucht die Schmiede wie HACS an den
        ueblichen Stellen des Tags (``dist/`` und Wurzel).

        Codex C03, Befund 6: der Tag wird zwischen ``releases/download/``
        und dem letzten Schraegstrich ganz gelesen — ein Tag mit
        Schraegstrich (die README nennt solche) wurde vorher am ersten
        Segment abgeschnitten, und ``hacs.json``-Suche wie
        ``dist/``-Rueckgriff fragten das falsche Tag.
        """
        roh = unquote(url).split("/releases/download/")[1]
        teile = url.split("/releases/download/")[0].removeprefix("https://github.com/")
        tag, name = roh.rsplit("/", 1)
        hacs = await self._hacs_json(teile, tag)
        gewuenscht = str(hacs.get("filename") or name)
        inhalt: bytes | None = None
        try:
            inhalt = await self.http.get_bytes(url)
        except NichtGefunden:
            for kandidat in (f"dist/{name}", name):
                try:
                    inhalt = await self.datei(teile, kandidat, tag)
                    break
                except NichtGefunden:
                    continue
        if inhalt is None:
            raise NichtGefunden(f"{name} liegt weder im Release {tag} noch im Tag")
        return await asyncio.to_thread(_einzel_zip, hacs, gewuenscht, inhalt)
