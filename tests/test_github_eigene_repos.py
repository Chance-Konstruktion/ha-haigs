"""Eigene GitHub-Repositories neben dem HACS-Katalog (Issue #38) -- ohne Netz."""

import json

import pytest
from haigs.const import GITHUB_TOKEN_HOST, token_host_mit_schema
from haigs.core.forge import NichtGefunden, Ratenlimit
from haigs.core.hacs_katalog_forge import API, HacsKatalogForge, github_pfad
from haigs.core.http_aiohttp import AiohttpClient
from haigs.installation import waehle_anhang

from tests.attrappe import Aufzeichnung, SitzungsAttrappe
from tests.attrappe_kern import FakeHttp

KATALOG = {
    "/integration/data.json": {
        "101": {"full_name": "foo/ha-bar", "last_version": "1.2.3"},
    },
    "/plugin/data.json": {},
    "/theme/data.json": {},
}

REPO = {
    "id": 555,
    "full_name": "Eigen/ha-neu",
    "description": "Nicht im Katalog",
    "default_branch": "trunk",
    "topics": ["hacs-integration"],
    "stargazers_count": 7,
    "open_issues_count": 2,
    "archived": False,
    "html_url": "https://github.com/Eigen/ha-neu",
    "owner": {"avatar_url": "https://avatars.githubusercontent.com/u/1"},
    "pushed_at": "2026-12-01T10:00:00Z",
}


def asset(name):
    return {"name": name, "browser_download_url": "https://example.invalid/" + name}


RELEASES = [
    {"tag_name": "v3.0", "draft": True, "assets": []},
    {
        "tag_name": "v2.0",
        "name": "Zwei",
        "body": "Neu",
        "published_at": "2026-12-02T00:00:00Z",
        "prerelease": True,
        "assets": [asset("ha-neu.zip"), asset("pruefsumme.txt")],
    },
    {"tag_name": "v1.0", "assets": [asset("a.zip"), asset("b.zip")]},
]


def forge(json_extra=None, dateien=None):
    antworten = dict(KATALOG)
    antworten.update(json_extra or {})
    return HacsKatalogForge(FakeHttp(json_antworten=antworten, dateien=dateien))


def api_aufrufe(f):
    return [url for url, _ in f.http.aufrufe if url.startswith(API)]


async def test_katalog_repos_kosten_keine_api_abfrage():
    f = forge({"/repos/": REPO})
    info = await f.repository("foo/ha-bar")
    assert info.provider_id == "101"
    await f.releases("foo/ha-bar")
    assert await f.tags("foo/ha-bar") == []
    assert api_aufrufe(f) == []


async def test_eigenes_repo_kommt_ueber_die_api():
    f = forge({"/repos/Eigen/ha-neu": REPO})
    info = await f.repository("Eigen/ha-neu")
    assert info.provider_id == "555"
    assert info.full_name == "Eigen/ha-neu"
    assert info.standardzweig == "trunk"
    assert info.topics == ("hacs-integration",)
    assert info.sterne == 7 and info.offene_tickets == 2
    assert info.releases_url == "https://github.com/Eigen/ha-neu/releases"
    assert api_aufrufe(f) == [API + "/repos/Eigen/ha-neu"]
    # Eine Seite, nie ein Weiterblaettern (60 Abfragen die Stunde).
    assert f.http.seitenwuensche[-1] == 1


async def test_unbekanntes_repo_bleibt_nicht_gefunden():
    f = forge()
    with pytest.raises(NichtGefunden):
        await f.repository("gibt/es-nicht")


async def test_die_id_traegt_ueber_umbenennungen():
    f = forge({"/repositories/555": REPO})
    info = await f.repository_nach_id("555", pfad="Eigen/alter-name")
    assert info.full_name == "Eigen/ha-neu"
    assert api_aufrufe(f) == [API + "/repositories/555"]
    with pytest.raises(NichtGefunden):
        await f.repository_nach_id("../x")


async def test_ohne_katalog_geht_das_eigene_repo_trotzdem():
    f = HacsKatalogForge(FakeHttp(json_antworten={"/repos/Eigen/ha-neu": REPO}))
    # Der Katalog antwortet nicht in der erwarteten Form -- egal.
    f.http.json_antworten["/data.json"] = "kaputt"
    assert (await f.repository("Eigen/ha-neu")).provider_id == "555"


@pytest.mark.parametrize(
    "pfad",
    ["", "nur-besitzer", "a/b/c", "a/..", "a b/c", "a/b?x=1", "../etc"],
)
def test_nur_besitzer_und_repo_gelten(pfad):
    with pytest.raises(NichtGefunden):
        github_pfad(pfad)


def test_adresse_wird_geglaettet():
    assert github_pfad("/Eigen/ha-neu.git/") == "Eigen/ha-neu"


async def test_releases_ohne_entwuerfe_neueste_zuerst():
    f = forge({"/repos/Eigen/ha-neu/releases": RELEASES})
    releases = await f.releases("Eigen/ha-neu")
    assert [r.tag for r in releases] == ["v2.0", "v1.0"]
    zwei, eins = releases
    assert zwei.vorabversion is True
    assert zwei.name == "Zwei" and zwei.beschreibung == "Neu"
    # Nur ZIPs zaehlen; Pruefsummen sind Zusatz, keine Konkurrenz.
    assert list(zwei.anhaenge) == ["ha-neu.zip"]
    assert zwei.anhaenge["ha-neu.zip"] == (
        "https://github.com/Eigen/ha-neu/releases/download/v2.0/ha-neu.zip"
    )
    assert waehle_anhang(zwei.anhaenge)
    # Zwei ZIPs: die Installation nimmt das Quellarchiv statt zu raten.
    assert waehle_anhang(eins.anhaenge) is None
    aufruf = [p for u, p in f.http.aufrufe if u.endswith("/releases")][0]
    assert aufruf == {"per_page": "30"}


async def test_zip_release_aus_hacs_json_gewinnt():
    hacs = {"zip_release": True, "filename": "haigs.zip"}
    f = forge(
        {"/repos/Eigen/ha-neu/releases": [RELEASES[2]]},
        dateien={"raw.githubusercontent.com/Eigen/ha-neu/v1.0/hacs.json": hacs},
    )
    (eins,) = await f.releases("Eigen/ha-neu")
    assert eins.anhaenge == {
        "haigs.zip": "https://github.com/Eigen/ha-neu/releases/download/v1.0/haigs.zip"
    }


async def test_einzeldatei_eines_plugins_wird_gepackt():
    hacs = {"filename": "karte.js"}
    f = forge(
        {"/repos/Eigen/karte/releases": [{"tag_name": "1.0", "assets": []}]},
        dateien={
            "raw.githubusercontent.com/Eigen/karte/1.0/hacs.json": hacs,
            "releases/download/1.0/karte.js": b"console.log(1)",
        },
    )
    (eins,) = await f.releases("Eigen/karte")
    ((name, adresse),) = eins.anhaenge.items()
    assert name == "karte.js.zip"
    inhalt = await f.anhang(adresse)
    assert inhalt[:2] == b"PK"


async def test_tags_und_zweig_kopf_fuer_eigene_repos():
    f = forge(
        {
            "/repos/Eigen/ha-neu/tags": [{"name": "v1"}, {"name": "v0"}],
            "/repos/Eigen/ha-neu/commits/trunk": {
                "sha": "abc123",
                "commit": {
                    "message": "Erste Zeile\n\nRest",
                    "committer": {"date": "2026-12-03T00:00:00Z"},
                },
            },
        }
    )
    assert await f.tags("Eigen/ha-neu") == ["v1", "v0"]
    kopf = await f.zweig_stand("Eigen/ha-neu", "trunk")
    assert kopf.sha == "abc123"
    assert kopf.nachricht == "Erste Zeile"
    assert kopf.datum == "2026-12-03T00:00:00Z"


# -- Token und Ratenlimit ----------------------------------------------


def test_token_eines_github_eintrags_reist_nur_zur_api():
    assert token_host_mit_schema("github.com", "https", "github") == GITHUB_TOKEN_HOST
    assert token_host_mit_schema("github.com", "https") == "https://github.com"


async def test_token_geht_zur_api_aber_nicht_zu_github_com():
    sitzung = SitzungsAttrappe(
        [Aufzeichnung(text=json.dumps(REPO)), Aufzeichnung(text="x")]
    )
    k = AiohttpClient(sitzung, token="geheim", token_host=GITHUB_TOKEN_HOST)
    await k.get_json(API + "/repos/Eigen/ha-neu")
    await k.get_bytes("https://github.com/Eigen/ha-neu/releases/download/v1/a.zip")
    erste, zweite = sitzung.abrufe
    assert erste[2]["Authorization"] == "Bearer geheim"
    assert "Authorization" not in zweite[2]


@pytest.mark.parametrize("status", [403, 429])
async def test_erschoepftes_kontingent_ist_ein_ratenlimit(status):
    kopf = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1796000400"}
    sitzung = SitzungsAttrappe([Aufzeichnung(status=status, text="", kopfzeilen=kopf)])

    async def warte(_):
        return None

    k = AiohttpClient(sitzung, warte=warte, warte_versuche=0)
    with pytest.raises(Ratenlimit) as fehler:
        await k.get_json(API + "/repos/Eigen/ha-neu")
    assert fehler.value.frei_ab == "01:00"
    assert "01:00" in str(fehler.value)


async def test_403_ohne_ratenlimit_bleibt_ein_verriegeltes_tor():
    sitzung = SitzungsAttrappe(
        [Aufzeichnung(status=403, text="", kopfzeilen={"X-RateLimit-Remaining": "12"})]
    )
    k = AiohttpClient(sitzung)
    with pytest.raises(Exception) as fehler:
        await k.get_json(API + "/repos/Eigen/ha-neu")
    assert not isinstance(fehler.value, Ratenlimit)
