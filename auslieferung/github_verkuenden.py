"""Traegt denselben Release auf GitHub ein -- mit dem ZIP daran.

GitHub ist die Ladentheke: HACS kann nur von dort installieren, und es
installiert aus **Releases**, nicht aus dem Zweig. Die Push-Spiegelung
traegt Commits und Tags hinueber, aber ein GitLab-Release ist ein
GitLab-Objekt -- drueben entsteht daraus nichts von allein.

Die Vorlage in ``claude/ci-vorlagen`` legt den Eintrag an, haengt aber
nichts daran. Fuer HAIGS reicht das nicht: beide READMEs schicken die
Leute zu ``haigs-vX.Y.Z.zip``. Ohne Anhang faende dort nur das
automatische Quell-Archiv statt der geprueften, deterministisch gebauten
Lieferform. Darum zwei Aufrufe:

* ``POST`` des Release-Eintrags,
* ``POST`` der Anhaenge an die Upload-Adresse, die die Antwort selbst nennt.

Es haengen zwei Anhaenge daran: ``haigs-vX.Y.Z.zip`` fuer die
Hand-Installation (mit ``custom_components/haigs/``) und ``haigs.zip``
fuer HACS. HACS laedt mit ``zip_release`` (hacs.json) eine Datei mit
festem Namen und entpackt sie direkt in ``custom_components/haigs/`` --
darin liegen die Dateien also ohne Vorsilbe. Nur so zaehlt GitHub die
HACS-Installationen als Downloads.

Reine Standardbibliothek, auf dem Bild, das ohnehin laeuft.

Fehlt ``GITHUB_TOKEN``, bricht das hier **nicht** ab: es sagt im Log, dass
es nichts getan hat, und laesst die Pipeline gruen. Das GitLab-Release
steht dann trotzdem. Gibt es den Release drueben schon, ist das ebenfalls
kein Fehler -- derselbe Tag zweimal veroeffentlicht ist kein Schaden; der
Anhang wird dann nachgereicht, falls er fehlt.
"""

from __future__ import annotations

import io
import json
import os
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from auslieferung.umleitungen import oeffner

#: Die Aufrufe gehen durch diesen Opener: bei einer Umleitung auf einen
#: fremden Host verliert die Anfrage den Bearer (Ticket #20).
UMLEITUNGS_OEFFNER = oeffner()

BESITZER = os.environ.get("GITHUB_OWNER", "Chance-Konstruktion").strip()

#: Der feste Name, den hacs.json unter ``filename`` nennt.
HACS_ZIP = "haigs.zip"
#: Die Vorsilbe im Hand-ZIP, die im HACS-ZIP wegfaellt.
HACS_VORSILBE = "custom_components/haigs/"


def hacs_zip(hand_zip: bytes) -> bytes:
    """Baut aus dem Hand-ZIP den HACS-ZIP: dieselben Bytes, ohne Vorsilbe.

    Reihenfolge, Zeitstempel und Rechte bleiben, wie release_bauen sie
    deterministisch gesetzt hat. Liegt etwas ausserhalb der Vorsilbe,
    ist der Hand-ZIP nicht, was er sein soll -- dann wird nichts gebaut.
    """
    ziel = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(hand_zip)) as quelle,
        zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as hacs,
    ):
        for info in quelle.infolist():
            if not info.filename.startswith(HACS_VORSILBE):
                raise ValueError(f"{info.filename} liegt nicht unter {HACS_VORSILBE}")
            neu = zipfile.ZipInfo(
                filename=info.filename[len(HACS_VORSILBE) :], date_time=info.date_time
            )
            neu.compress_type = zipfile.ZIP_DEFLATED
            neu.create_system = info.create_system
            neu.external_attr = info.external_attr
            hacs.writestr(neu, quelle.read(info))
    return ziel.getvalue()


#: Hand geschriebene Notizen je Version, fuer die Nutzer auf GitHub (englisch).
NOTIZ_ORDNER = Path("auslieferung") / "release-notizen"


def _changelog_abschnitt(changelog: str, version: str) -> str:
    """Der Abschnitt ``## <version> ...`` aus CHANGELOG.md, ohne Ueberschrift."""
    drin, abschnitt = False, []
    for zeile in changelog.splitlines():
        if zeile.startswith("## "):
            if drin:
                break
            kopf = zeile[3:].strip()
            drin = kopf == version or kopf.startswith(version + " ")
            continue
        if drin:
            abschnitt.append(zeile)
    return "\n".join(abschnitt).strip()


def release_text(tag: str, wurzel: Path) -> str:
    """Der Text des GitHub-Release: was sich fuer die Nutzer aendert.

    Zuerst ``auslieferung/release-notizen/<tag>.md`` (von Hand, englisch),
    sonst der Abschnitt der Version aus ``CHANGELOG.md``. Gibt es beides
    nicht, entsteht KEIN Release mit Platzhaltertext: lieber rot als ein
    Eintrag, in dem nichts Brauchbares steht (Chris, 07.12.2026).
    """
    notiz = wurzel / NOTIZ_ORDNER / f"{tag}.md"
    if notiz.is_file():
        text = notiz.read_text(encoding="utf-8").strip()
        if text:
            return text
    changelog = wurzel / "CHANGELOG.md"
    if changelog.is_file():
        abschnitt = _changelog_abschnitt(
            changelog.read_text(encoding="utf-8"), tag.removeprefix("v")
        )
        if abschnitt:
            return abschnitt
    raise ValueError(
        f"keine Release-Notizen fuer {tag}: weder {NOTIZ_ORDNER}/{tag}.md "
        "noch ein Abschnitt in CHANGELOG.md"
    )


class GithubFehler(Exception):
    """Was GitHub abgelehnt hat -- Code und Klartext, ohne urllib.

    Der Transport uebersetzt hier, damit der Pruefstand ohne ein
    Netz-Modul auskommt: ``tests-ohne-netz`` in der Pipeline verbietet
    ``import urllib`` in tests/ -- zu Recht, ein Test, der ein Netz-Modul
    braucht, ist auf dem besten Weg, eines zu benutzen.
    """

    def __init__(self, code: int, koerper: str = ""):
        super().__init__(f"GitHub antwortet {code}: {koerper[:400]}")
        self.code = code
        self.koerper = koerper


def _ruf(
    adresse: str,
    token: str,
    daten: bytes | None = None,
    art: str = "application/json",
    methode: str = "GET",
) -> dict:
    anfrage = urllib.request.Request(
        adresse,
        data=daten,
        method=methode,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": art,
            "User-Agent": "gitlab-ci",
        },
    )
    try:
        with UMLEITUNGS_OEFFNER.open(anfrage, timeout=120) as antwort:
            koerper = antwort.read()
    except urllib.error.HTTPError as fehler:
        raise GithubFehler(
            fehler.code, fehler.read().decode("utf-8", "replace")
        ) from fehler
    return json.loads(koerper) if koerper else {}


def _vorhandener_release(repo: str, tag: str, token: str, ruf=_ruf) -> dict | None:
    try:
        return ruf(f"https://api.github.com/repos/{repo}/releases/tags/{tag}", token)
    except GithubFehler as fehler:
        if fehler.code == 404:
            return None
        raise


def main(ruf=_ruf) -> int:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    tag = os.environ["CI_COMMIT_TAG"]
    name = os.environ.get("GITHUB_REPO", "").strip() or os.environ["CI_PROJECT_NAME"]
    repo = f"{BESITZER}/{name}"

    if not token:
        print(f"GITHUB_TOKEN ist nicht gesetzt -- kein GitHub-Release fuer {tag}.")
        print("Das ist kein Fehler, aber HACS-Nutzer sehen diesen Stand nicht.")
        return 0

    archive = sorted(Path("dist").glob("*.zip"))
    if len(archive) != 1:
        print(
            f"FEHLER: genau ein ZIP unter dist/ erwartet, gefunden: {archive}",
            file=sys.stderr,
        )
        return 1
    archiv = archive[0]

    try:
        text = release_text(tag, Path("."))
    except ValueError as fehler:
        print(f"FEHLER: {fehler}", file=sys.stderr)
        return 1

    eintrag = _vorhandener_release(repo, tag, token, ruf)
    if eintrag:
        print(f"Release {tag} gibt es auf GitHub bereits -- Eintrag bleibt, wie er ist.")
    else:
        nutzlast = json.dumps(
            {
                "tag_name": tag,
                "name": tag,
                "body": text,
                "draft": False,
                "prerelease": False,
            }
        ).encode()
        try:
            eintrag = ruf(
                f"https://api.github.com/repos/{repo}/releases",
                token,
                nutzlast,
                methode="POST",
            )
        except GithubFehler as fehler:
            print(str(fehler), file=sys.stderr)
            return 1
        print(f"GitHub-Release angelegt: {eintrag.get('html_url')}")

    hand = archiv.read_bytes()
    try:
        anhaenge = [(archiv.name, hand), (HACS_ZIP, hacs_zip(hand))]
    except (ValueError, zipfile.BadZipFile) as fehler:
        print(f"FEHLER: HACS-ZIP nicht baubar -- {fehler}", file=sys.stderr)
        return 1

    vorhanden = {a.get("name") for a in eintrag.get("assets", [])}
    # Die Upload-Adresse steht in der Antwort und endet auf "{?name,label}".
    basis = eintrag["upload_url"].split("{", 1)[0]
    for name, inhalt in anhaenge:
        if name in vorhanden:
            print(f"{name} haengt schon daran -- nichts nachzureichen.")
            continue
        try:
            angehaengt = ruf(
                f"{basis}?name={name}",
                token,
                inhalt,
                art="application/zip",
                methode="POST",
            )
        except GithubFehler as fehler:
            print(f"Anhang {name} schlug fehl -- {fehler}", file=sys.stderr)
            return 1
        print(f"Anhang liegt: {angehaengt.get('browser_download_url')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
