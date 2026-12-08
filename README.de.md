# HAIGS

**H**ome **A**ssistant **I**ndependent **G**it **S**ource

<p align="center">
  <img src="logo.png" alt="HAIGS-Logo" width="192">
</p>

> [🇬🇧 English](README.md) · 🇩🇪 Deutsch · [🇨🇳 简体中文](README.zh-Hans.md) · [🇷🇺 Русский](README.ru.md) · [🇪🇸 Español](README.es.md)

Ein Store für Home-Assistant-Custom-Components, die auf **GitLab**, **Gitea**
oder **Forgejo** ([Codeberg](https://codeberg.org)) liegen statt auf GitHub —
hinzufügen, entdecken, aktuell halten, selbst gehostet oder öffentlich.

Der Home-Assistant-Marketplace (seit 2026.11 — früher HACS) kennt nur GitHub.
HAIGS ist eine eigene Integration, die *neben* ihm läuft: die Ergänzung für
GitLab, Gitea und Forgejo/Codeberg. Auch **AppDaemon**-Apps und
**Python-Skripte** verwaltet HAIGS weiter — der Marketplace tut das nicht.
Kein Fork, kein geänderter Marketplace-Code.

## Funktionen

- **Vertrauter Store** — Tabelle, Gruppen, Suche, Filter und Detailseite wie
  im HACS-Store, dazu eine Spalte *Quelle* mit Forge und Host.
- **Beliebig viele Instanzen** — GitLab, Gitea und Forgejo gemischt, jede mit
  eigenem Token und Prüfintervall; der Anbieter wird selbst erkannt.
- **Entdecken** — Projekte mit dem Topic `hacs` erscheinen unter *Neu*; ein
  zweites Topic (`hacs-plugin`, `hacs-theme`, …) legt die Kategorie fest.
- **Benutzerdefinierte Repositories** — Projekt-URL einfügen, Kategorie
  wählen, installieren.
- **Updates** — je installiertem Repository eine Update-Entität; Releases
  zuerst, Tags als Rückfall.
- **Sichere Installation** — Archive werden auf Pfadausbruch, Größe,
  Dateianzahl und Symlinks geprüft; Aufbau im Zwischenordner, atomarer
  Wechsel, Rückrollen bei Fehlern; die Deinstallation entfernt genau das
  Installierte.
- **Entwicklermodus** — je Instanz den neuesten Stand des Standardzweigs
  statt eines Releases installieren.
- **Offizieller HACS-Katalog, zuschaltbar** — die rund 4000 HACS-Repositories
  im selben Store. Der Marketplace zeigt denselben Katalog; HAIGS hält ihn
  als Option vor, Standard ist aus.
- **Icons** aus dem `brand/`-Ordner der Repositories.
- **Klare nächste Schritte** nach der Installation: Neustart-Hinweis,
  Einrichten-Knopf oder Hinweis auf YAML-Einrichtung.

Ausführlich (englisch): [docs/features.md](docs/features.md) · Website: <https://chance-konstruktion.github.io/ha-haigs/>

## Installation

**Über den Marketplace (Home Assistant 2026.11 und neuer)**

Der HACS-Installer stoppt bei Home Assistant 2026.11 — der Marketplace ist
der eingebaute Nachfolger. Benutzerdefinierte Repositories brauchen eine
GitHub-Verbindung (Geräte-Anmeldung, nur lesend); der Marketplace führt
durch die Einrichtung.

1. *Einstellungen → Marketplace → ⋮ → Benutzerdefinierte Repositories →
   Über Link hinzufügen* → `https://github.com/Chance-Konstruktion/ha-haigs`,
   Typ *Integration*.
2. **HAIGS** herunterladen, falls gefragt neu starten, weiter mit Schritt 3.

**Über HACS (Home Assistant bis 2026.10)**

[![Öffne deine Home-Assistant-Instanz und dieses Repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Chance-Konstruktion&repository=ha-haigs&category=integration)

Oder von Hand:

1. HACS → ⋮ → *Benutzerdefinierte Repositories* →
   `https://github.com/Chance-Konstruktion/ha-haigs`, Typ *Integration*.
2. **HAIGS** herunterladen, Home Assistant neu starten.
3. *Einstellungen → Geräte & Dienste → Integration hinzufügen* → **HAIGS**.
   Host eintragen (gitlab.com, codeberg.org, gitea.com oder der eigene
   Server), für private Repositories ein Lese-Token. Anbieter auf **auto**
   lassen.
4. **HAIGS** erscheint in der Seitenleiste. Weitere Instanzen genauso.

**Ohne GitHub:** HAIGS liegt auch auf seiner Heimat-Instanz,
`https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs` (öffentlich, kein
Konto nötig). `haigs-vX.Y.Z.zip` aus den
[Releases](https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs/-/releases)
ins Konfigurationsverzeichnis entpacken und neu starten. Damit HAIGS sich von
dort selbst aktualisiert: die Instanz `gitlab.schanz.ipv64.net` in HAIGS
anlegen, dann *Optionen → Custom Repository hinzufügen* →
`https://gitlab.schanz.ipv64.net/chance-konstruktion/haigs`.

**Ein Repository von HACS zu HAIGS umziehen:** zuerst aus HACS entfernen
(HACS → Repository → ⋮ → *Entfernen*). Sonst prüft HACS es weiter und
schreibt bei jedem Lauf `no manifest at custom_components/None` ins Log.

**Sprache:** Die Attribute der update-Entities heißen standardmäßig deutsch
(`quelle`, `veroeffentlicht_am`, `kategorie`, `vorabversionen`, `fehler`).
Im Einrichtungsdialog oder unter *Optionen → Sprache* lässt sich *English*
wählen; dann heißen sie `source`, `published_at`, `category`, `prereleases`,
`error`.

**Voraussetzungen:** Home Assistant 2025.2 oder neuer. Ein Token braucht es
nur für private Repositories (`read_api` bei GitLab, Lese-Token bei
Gitea/Forgejo).

## Lizenz

[MIT](LICENSE) — Copyright (c) 2026 chance-konstruktion und die
HAIGS-Mitwirkenden.
