"""Die Woerterbuecher des Panels sprechen jede Sprache gleich laut.

``panel.js`` haelt zwei Woerterbuecher (``TEXTE`` fuer die alte
Bedienung, ``LADEN_TEXTE`` fuer den HACS-Laden) mit je einem Block
pro Sprache: ``de``, ``en``, ``fr`` (ha-haigs#5), ``zh-Hans``
(ha-haigs#36), ``ru`` und ``es`` (26.1208). Ein vergessener Schluessel
waere im Betrieb ein
leeres Etikett -- das Panel zeigt dann ``undefined``. Diese Pruefung
liest die Datei (kein Import, kein Node, kein Raten) und wiegt:

* jede Sprache fuehrt JEDEN Schluessel, den ``en`` fuehrt, und
  keinen anderen -- Formgleichheit ueber alle Bloecke,
* ``sprache()`` mappt jede Sprache, die ein Woerterbuch kennt,
  wirklich darauf (``zh`` und ``zh-Hant`` gehen auf ``zh-Hans``).

Absichtlich ohne JavaScript-Engine: der Parser kennt genau die
Mittel, die die Woerterbuecher benutzen -- Zeichenketten in
Anfuehrungszeichen, Template-Literale, Kommentare, geschweifte
Klammern. Alles andere gibt es dort nicht.
"""

from __future__ import annotations

import re
from pathlib import Path

PANEL = Path(__file__).resolve().parents[1] / (
    "custom_components/haigs/frontend/panel.js"
)

#: Die zwei Woerterbuecher der Datei und die Referenzsprache.
WOERTERBUECHER = ("TEXTE", "LADEN_TEXTE")
REFERENZ = "en"


def _bloecke(text: str, name: str) -> dict:
    """Liest ``const <name> = { ... }`` und gibt die Sprachbloecke zurueck.

    Der Scanner ist Zeichen fuer Zeichen mit Bewusstsein fuer
    Zeichenketten (", '), Template-Literale (`...` samt ${...}) und
    Kommentare; alles, was die Woerterbuecher nicht benutzen, wirft
    er beim Namen.
    """
    anfang = text.index(f"const {name} = {{")
    i = anfang + len(f"const {name} = ")
    tiefe = 0
    in_zeichen: str | None = None
    in_template = False
    ausdruck_tiefe = 0  # ${ ... } innerhalb eines Template-Literals
    kommentar: str | None = None
    inhalt_start = None
    while i < len(text):
        zeichen = text[i]
        if kommentar:  # /* ... */ und // ... bis Zeilenende
            if kommentar == "//" and zeichen == "\n":
                kommentar = None
            elif kommentar == "/*" and text[i - 1 : i + 1] == "*/":
                kommentar = None
            i += 1
            continue
        if in_zeichen:
            if zeichen == "\\":
                i += 2
                continue
            if zeichen == in_zeichen:
                in_zeichen = None
            i += 1
            continue
        if in_template:
            if zeichen == "\\":
                i += 2
                continue
            if ausdruck_tiefe > 0:  # innerhalb von ${ ... }
                if zeichen in "\"'":
                    in_zeichen = zeichen  # Zeichenkette im Ausdruck
                elif zeichen == "{":
                    ausdruck_tiefe += 1
                elif zeichen == "}":
                    ausdruck_tiefe -= 1
            elif zeichen == "$" and text[i + 1 : i + 2] == "{":
                ausdruck_tiefe = 1
                i += 2
                continue
            elif zeichen == "`":
                in_template = False
                # Anfuehrungszeichen im Template-TEXT sind nur Text:
                # „l'état“ oeffnet keine Zeichenkette (ha-haigs#36-Fund)
            i += 1
            continue
        if zeichen in "\"'":
            in_zeichen = zeichen
        elif zeichen == "`":
            in_template = True
        elif zeichen == "/" and text[i + 1 : i + 2] == "/":
            kommentar = "//"
        elif zeichen == "/" and text[i + 1 : i + 2] == "*":
            kommentar = "/*"
        elif zeichen == "{":
            if tiefe == 0:
                inhalt_start = i + 1
            tiefe += 1
        elif zeichen == "}":
            tiefe -= 1
            if tiefe == 0:
                return _sprachbloecke(text[inhalt_start:i])
        i += 1
    raise AssertionError(f"const {name} = {{}} ohne Ende -- Scanner verwirrt")


def _sprachbloecke(inhalt: str) -> dict:
    """Zerlegt den Koerper eines Woerterbuchs in seine Sprachbloecke."""
    bloecke: dict[str, str] = {}
    name = None
    anfang = 0
    tiefe = 0
    in_zeichen: str | None = None
    in_template = False
    i = 0
    while i < len(inhalt):
        zeichen = inhalt[i]
        if in_zeichen:
            if zeichen == "\\":
                i += 2
                continue
            if zeichen == in_zeichen:
                in_zeichen = None
            i += 1
            continue
        if in_template:
            if zeichen == "\\":
                i += 2
                continue
            if zeichen == "`":
                in_template = False
            i += 1
            continue
        if zeichen in "\"'":
            in_zeichen = zeichen
        elif zeichen == "`":
            in_template = True
        elif zeichen == "{":
            if tiefe == 0:
                name = _name_davor(inhalt, i)
                anfang = i + 1
            tiefe += 1
        elif zeichen == "}":
            tiefe -= 1
            if tiefe == 0 and name is not None:
                bloecke[name] = inhalt[anfang:i]
                name = None
        i += 1
    return bloecke


def _name_davor(inhalt: str, klammer: int) -> str:
    """Liest den Schluessel (``de``, ``en``, ``"zh-Hans"``) vor einer {{."""
    rest = inhalt[:klammer]
    # alles seit dem letzten Komma auf hoechster Ebene gehoert zum Namen
    stueck = re.split(r",\s*\n", rest)[-1].strip()
    stueck = stueck.rstrip(":").strip()
    if stueck.startswith(('"', "'")):
        stueck = stueck[1:-1]
    return stueck


def _schluessel(inhalt: str, prefix: str = "") -> set[str]:
    """Sammelt alle Schluesselpfade eines Blockkoerpers (vollstaendig)."""
    ergebnis: set[str] = set()
    for name in _paare(inhalt):  # die eigenen Blatt-Schluessel
        ergebnis.add(f"{prefix}.{name}" if prefix else name)
    for name, koerper in _sprachbloecke(inhalt).items():  # die Unterbloecke
        pfad = f"{prefix}.{name}" if prefix else name
        ergebnis |= _schluessel(koerper, pfad)
    return ergebnis


def _paare(inhalt: str) -> set[str]:
    """Liest ``schluessel: wert``-Paare auf hoechster Ebene eines Blocks."""
    schluessel: set[str] = set()
    i = 0
    tiefe = 0
    in_zeichen: str | None = None
    in_template = False
    while i < len(inhalt):
        zeichen = inhalt[i]
        if in_zeichen:
            if zeichen == "\\":
                i += 2
                continue
            if zeichen == in_zeichen:
                in_zeichen = None
            i += 1
            continue
        if in_template:
            if zeichen == "\\":
                i += 2
                continue
            if zeichen == "`":
                in_template = False
            i += 1
            continue
        if zeichen in "\"'":
            in_zeichen = zeichen
        elif zeichen == "`":
            in_template = True
        elif zeichen == "{":
            tiefe += 1
        elif zeichen == "}":
            tiefe -= 1
        elif zeichen == ":" and tiefe == 0:
            schluessel.add(_name_links(inhalt, i))
        i += 1
    return schluessel


def _name_links(inhalt: str, doppelpunkt: int) -> str:
    """Liest den Schluessel links vom Doppelpunkt."""
    rest = inhalt[:doppelpunkt]
    treffer = re.search(r'([A-Za-z0-9_"]+|"[^"]*")\s*$', rest)
    if not treffer:
        raise AssertionError(f"kein Schluessel vor ':' an Stelle {doppelpunkt}")
    name = treffer.group(1)
    if name.startswith('"'):
        name = name.strip('"')
    return name


def _panel_text() -> str:
    return PANEL.read_text(encoding="utf-8")


def test_jede_sprache_fuehrt_alle_schluessel_der_referenz() -> None:
    """TEXTE und LADEN_TEXTE: Formgleichheit mit en, Sprache fuer Sprache."""
    text = _panel_text()
    for name in WOERTERBUECHER:
        bloecke = _bloecke(text, name)
        assert REFERENZ in bloecke, f"{name} hat keinen Block {REFERENZ!r}"
        referenz = _schluessel(bloecke[REFERENZ])
        assert referenz, f"{name}.{REFERENZ} ist leer"
        for sprache, koerper in sorted(bloecke.items()):
            schluessel = _schluessel(koerper)
            fehlen = sorted(referenz - schluessel)
            zusaetzlich = sorted(schluessel - referenz)
            assert not fehlen, (
                f"{name}.{sprache} fehlt: {fehlen} -- das Panel zeigt dort undefined"
            )
            assert not zusaetzlich, (
                f"{name}.{sprache} kennt Schluessel ohne Referenz: {zusaetzlich}"
            )


def test_sprache_mappt_auf_einen_vorhandenen_block() -> None:
    """sprache() kennt jede Sprache der Woerterbuecher -- zh inclusive."""
    text = _panel_text()
    quelltext = text[
        text.index("function sprache(") : text.index("}", text.index("function sprache("))
        + 1
    ]
    vorhanden: set[str] = set()
    for name in WOERTERBUECHER:
        vorhanden |= set(_bloecke(text, name))
    gemappt = set(re.findall(r'return "([^"]+)"', quelltext))
    assert gemappt <= vorhanden, (
        f"sprache() liefert {sorted(gemappt - vorhanden)} -- "
        "dafuer gibt es keinen Woerterbuch-Block"
    )
    assert "zh-Hans" in gemappt, "zh-Hans fehlt in sprache() (ha-haigs#36)"
    for code in ("ru", "es"):  # 26.1208
        assert code in gemappt, f"{code} fehlt in sprache()"
    assert re.search(r'code\.startsWith\("zh"\)', quelltext), (
        "zh muss vor dem Rueckfall auf en geprueft werden -- "
        "auch zh-Hant-Nutzer bekommen so Chinesisch"
    )


def test_alle_aktualisieren_nutzt_die_zentrale_installationsschranke() -> None:
    """Alle Update-Auftraege gehen an den bestehenden HAIGS-Installationsweg."""
    quelltext = _panel_text()
    anfang = quelltext.index("async _alle_aktualisieren()")
    ende = quelltext.index("\n  _fehlertext(", anfang)
    methode = quelltext[anfang:ende]

    assert 'type: "haigs/installieren"' in methode
    assert "Promise.all(auftraege)" in methode
    assert "status.fehler.push" in methode
    assert "status.fertig += 1" in methode
    assert "update.install" not in methode
    assert "setTimeout" not in methode
