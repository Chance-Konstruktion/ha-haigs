"""Installationen der Reihe nach oder parallel (Issue #44)."""

import asyncio
from types import SimpleNamespace

import pytest
from haigs.schranke import grenze, schranke


@pytest.mark.parametrize(
    ("optionen", "erwartet"),
    [
        ({}, 1),
        ({"installation": "sequenziell", "parallel_max": 5}, 1),
        ({"installation": "parallel"}, 3),
        ({"installation": "parallel", "parallel_max": 7}, 7),
        ({"installation": "parallel", "parallel_max": 1}, 2),
        ({"installation": "parallel", "parallel_max": 99}, 10),
        ({"installation": "parallel", "parallel_max": "kaputt"}, 3),
    ],
)
def test_grenze(optionen, erwartet):
    assert grenze(optionen) == erwartet


async def hoechstens_gleichzeitig(hass, optionen, auftraege=6):
    laufend = 0
    spitze = 0

    async def lauf():
        nonlocal laufend, spitze
        async with schranke(hass, "eintrag", optionen):
            laufend += 1
            spitze = max(spitze, laufend)
            await asyncio.sleep(0.01)
            laufend -= 1

    await asyncio.gather(*(lauf() for _ in range(auftraege)))
    return spitze


async def test_der_reihe_nach_laeuft_immer_nur_einer():
    hass = SimpleNamespace(data={})
    assert await hoechstens_gleichzeitig(hass, {}) == 1


async def test_parallel_haelt_die_grenze_ein():
    hass = SimpleNamespace(data={})
    optionen = {"installation": "parallel", "parallel_max": 3}
    assert await hoechstens_gleichzeitig(hass, optionen) == 3


async def test_neue_grenze_bringt_neue_schranke():
    hass = SimpleNamespace(data={})
    erste = schranke(hass, "e", {})
    assert schranke(hass, "e", {}) is erste
    zweite = schranke(hass, "e", {"installation": "parallel"})
    assert zweite is not erste
    # Jeder Eintrag hat seine eigene.
    assert schranke(hass, "anderer", {}) is not erste
