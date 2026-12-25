#!/usr/bin/env python3
"""Welche Suchfelder treffen, was sie versprechen — an den Saetzen gemessen.

WARUM
-----
Klassen-, Inhaber- und Anmeldersuche liefen ueber `<Any>` (Volltext), die
Datumssuche ueber `LastUpdate` (letzte Aenderung). Die oeffentlichen Schemas
unter https://schema.ige.ch/xml/ nennen eigene Felder: `NiceClassification`,
`Owner`, `Inventor`, `ApplicationDate`, `TradeMarkNumber`, `PatentNumber`.

Eine Trefferzahl allein entscheidet nichts: Auch `<Any>Klasse 41</Any>` findet
etwas. Deshalb prueft die Sonde jeden gelieferten Satz darauf, ob er das
Kriterium erfuellt, und stellt die heutige Form daneben. Ein erfundenes Feld
laeuft als Nulllinie mit.

WAS BERICHTET WIRD — UND WAS NICHT
----------------------------------
Zaehler, Anteile, Fehlermeldungen der Quelle und die FORM von Nummern
(Ziffer -> 9, Buchstabe -> A). Keine Nummern, Namen oder Titel aus dem Register.

AUFRUF
------
Braucht `IGE_USERNAME` und `IGE_PASSWORD`; laeuft im Workflow
`shape-probe.yml` mit `mode: suchfelder`.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe_request_forms import _local, befund  # noqa: E402

VON, BIS = "2026-06-01", "2026-07-01"
SATZZAHL = 20

Pruefung = Callable[[ET.Element], bool]


class Abfrage(NamedTuple):
    register: str
    beschreibung: str
    query: str
    pruefung: Pruefung | None


def saetze(root: ET.Element) -> list[ET.Element]:
    result = next((el for el in root.iter() if _local(el.tag) == "Result"), None)
    return [] if result is None else [kind for kind in result if kind.get("role") == "item"]


def form(wert: str) -> str:
    """Die Form einer Nummer ohne ihren Inhalt: `CH123/20` -> `AA999/99`."""
    return re.sub(r"[^\W\d_]", "A", re.sub(r"\d", "9", wert))


def ohne_nummern(zeile: str) -> str:
    """Lange Ziffernfolgen im Log-Teil maskieren; die Zaehler davor bleiben."""
    zaehler, trenner, log = zeile.partition("log=")
    return zaehler + trenner + re.sub(r"\d{4,}", "9999", log)


def gefaltet(text: str) -> str:
    """Klein und ohne Akzente — so sucht die Quelle (`nestle*` = `Nestlé*`)."""
    return "".join(z for z in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(z))


def fundstellen(treffer: list[ET.Element], wort: str) -> dict[str, int]:
    """In welchen Elementen steht `wort`? Pfade und Anzahl Saetze, keine Texte.

    Fuer Saetze, die eine Pruefung nicht bestehen: Trifft das Feld daneben,
    oder sucht die Pruefung am falschen Ort? Am 25.12.2026 bestanden nur 2 von
    20 `Owner`-Treffern, und die Zahl allein beantwortet das nicht.
    """
    zaehler: dict[str, int] = {}
    gesucht = gefaltet(wort)
    for satz in treffer:
        orte: set[str] = set()

        def gehe(el: ET.Element, pfad: tuple[str, ...], orte: set[str] = orte) -> None:
            hier = (*pfad, _local(el.tag))
            if gesucht in gefaltet(el.text or ""):
                orte.add("/".join(hier[-5:]))
            for kind in el:
                gehe(kind, hier)

        gehe(satz, ())
        for ort in orte or {"(nirgends)"}:
            zaehler[ort] = zaehler.get(ort, 0) + 1
    return dict(sorted(zaehler.items(), key=lambda paar: (-paar[1], paar[0])))


def hat_klasse(nummer: int) -> Pruefung:
    def pruefe(satz: ET.Element) -> bool:
        return any(
            _local(el.tag) == "ClassNumber" and (el.text or "").strip().lstrip("0") == str(nummer) for el in satz.iter()
        )

    return pruefe


def hat_partei(bags: tuple[str, ...], *woerter: str) -> Pruefung:
    """Eine Partei in einem der `bags` traegt alle `woerter` im NAMEN (nicht in der Adresse)."""

    def pruefe(satz: ET.Element) -> bool:
        for bag in (el for el in satz.iter() if _local(el.tag) in bags):
            for partei in bag:
                name = " ".join(
                    (el.text or "")
                    for el in partei.iter()
                    if _local(el.tag) in ("PersonFullName", "EntityName", "LegalEntityName", "OrganizationName")
                )
                if all(gefaltet(wort) in gefaltet(name) for wort in woerter):
                    return True
        return False

    return pruefe


def daten_im_bereich(treffer: list[ET.Element], von: str = VON, bis: str = BIS) -> dict[str, int]:
    """Je Datums-Element: in wie vielen Saetzen liegt ein Wert in [von, bis)?"""
    zaehler: dict[str, int] = {}
    for satz in treffer:
        namen = {
            _local(el.tag)
            for el in satz.iter()
            if "Date" in _local(el.tag) and von <= (el.text or "").strip()[:10] < bis
        }
        for name in namen:
            zaehler[name] = zaehler.get(name, 0) + 1
    return dict(sorted(zaehler.items(), key=lambda paar: (-paar[1], paar[0])))


def feld(praefix: str, name: str, wert: str) -> str:
    return f"<{praefix}:{name}>{wert}</{praefix}:{name}>"


def abfragen() -> list[Abfrage]:
    """Die festen Abfragen: heutige Form, Feld aus dem Schema, Nulllinie."""
    klasse = hat_klasse(41)
    marken = ("ApplicantBag",)
    stadt = hat_partei(marken, "stadt", "zürich")
    inhaber, erfinder = ("OwnerBag", "ApplicantBag"), ("InventorBag",)
    beide = inhaber + erfinder
    bereich = f'from="{VON}" to="{BIS}"'
    liste = [
        Abfrage("tm", "HEUTE Any «Klasse 41»", "<Any>Klasse 41</Any>", klasse),
        Abfrage("tm", "NiceClassification 41", feld("tm", "NiceClassification", "41"), klasse),
        Abfrage(
            "tm",
            "And(NiceClassification 41, Any Schule*)",
            f"<And>{feld('tm', 'NiceClassification', '41')}<Any>Schule*</Any></And>",
            klasse,
        ),
        Abfrage("tm", "NULLLINIE tm:NiceKlasse", feld("tm", "NiceKlasse", "41"), None),
        Abfrage("tm", "HEUTE Any «Stadt Zürich*»", "<Any>Stadt Zürich*</Any>", stadt),
        Abfrage("tm", "Owner «Stadt Zürich*»", feld("tm", "Owner", "Stadt Zürich*"), stadt),
        Abfrage("tm", "Owner «Stadt Zürich»", feld("tm", "Owner", "Stadt Zürich"), stadt),
        Abfrage("tm", "Owner «Nestlé*»", feld("tm", "Owner", "Nestlé*"), hat_partei(marken, "nestl")),
        Abfrage("tm", "Owner «nestle*» (klein, ohne Akzent)", feld("tm", "Owner", "nestle*"), None),
        Abfrage("pat", "HEUTE Any «Roche*»", "<Any>Roche*</Any>", hat_partei(beide, "roche")),
        Abfrage("pat", "Owner «Roche*»", feld("pat", "Owner", "Roche*"), hat_partei(inhaber, "roche")),
        Abfrage("pat", "Owner «*Roche*»", feld("pat", "Owner", "*Roche*"), hat_partei(inhaber, "roche")),
        Abfrage("pat", "Inventor «Müller*»", feld("pat", "Inventor", "Müller*"), hat_partei(erfinder, "müller")),
        Abfrage(
            "pat",
            "Or(Owner, Inventor) «Müller*»",
            f"<Or>{feld('pat', 'Owner', 'Müller*')}{feld('pat', 'Inventor', 'Müller*')}</Or>",
            hat_partei(beide, "müller"),
        ),
        Abfrage("pat", "NULLLINIE pat:Applicant", feld("pat", "Applicant", "Roche*"), None),
    ]
    for register, felder in (
        ("tm", ("ApplicationDate", "RegistrationDate")),
        ("pat", ("ApplicationDate", "PublicationDate", "GrantDate")),
        ("pub", ("PublicationDate", "ApplicationDate")),
        ("spc", ("ApplicationDate", "PublicationDate", "GrantDate")),
    ):
        liste.append(Abfrage(register, "HEUTE LastUpdate", f"<LastUpdate {bereich}/>", None))
        liste += [Abfrage(register, name, f"<{register}:{name} {bereich}/>", None) for name in felder]
    return liste


def text_unter(satz: ET.Element, eltern: str | None, name: str) -> str:
    """Erster Text eines Elements `name`, wahlweise nur unter `eltern`."""
    wurzeln = [satz] if eltern is None else [el for el in satz.iter() if _local(el.tag) == eltern]
    for wurzel in wurzeln:
        for el in wurzel.iter():
            if _local(el.tag) == name and (el.text or "").strip():
                return (el.text or "").strip()
    return ""


def nummern_abfragen(register: str, satz: ET.Element) -> list[tuple[str, str, str]]:
    """(Beschreibung, Form des Werts, Query) — alle Werte aus einem echten Satz."""
    anmelde = text_unter(satz, None, "ApplicationNumberText")
    if register == "tm":
        nummer, name = text_unter(satz, "Trademark", "RegistrationNumber"), "TradeMarkNumber"
    else:
        nummer, name = text_unter(satz, "PatentGrantIdentification", "PatentNumber"), "PatentNumber"
    werte = []
    if nummer:
        werte += [
            (f"{name} unveraendert", nummer, name),
            (f"{name} ohne fuehrende Nullen", nummer.lstrip("0") or nummer, name),
            ("ApplicationNumber mit der ANDEREN Nummer", nummer, "ApplicationNumber"),
        ]
        if register == "pat" and nummer[:1].isdigit():
            werte += [(f"{name} mit CH davor", f"CH{nummer}", name), (f"{name} mit * davor", f"*{nummer}", name)]
        if register == "pat" and nummer[:2].isalpha():
            werte += [
                (f"{name} mit ?? statt Amtscode", f"??{nummer[2:]}", name),
                (f"{name} ohne Amtscode", nummer[2:], name),
            ]
    if anmelde:
        werte += [
            ("ApplicationNumber unveraendert", anmelde, "ApplicationNumber"),
            (f"{name} mit der Anmeldenummer", anmelde, name),
        ]
    out = [(was, form(wert), feld(register, ziel, wert)) for was, wert, ziel in werte]
    if nummer and anmelde:
        for was, wert in (("Registernummer", nummer), ("Anmeldenummer", anmelde)):
            query = f"<Or>{feld(register, 'ApplicationNumber', wert)}{feld(register, name, wert)}</Or>"
            out.append((f"Or beider Felder mit der {was}", form(wert), query))
    return out


async def _messen() -> int:
    import swiss_ip_mcp.server as srv

    bauer = {
        "tm": srv._build_trademark_search,
        "pat": srv._build_patent_search,
        "pub": srv._build_patent_pub_search,
        "spc": srv._build_spc_search,
    }
    gemessen = 0

    async def frage(register: str, query: str, was: str, anzahl: int) -> ET.Element | None:
        nonlocal gemessen
        try:
            root = await srv._call_api(bauer[register](query, anzahl))
        except Exception as exc:
            # Nur der Typ: Die Meldung koennte Inhalte tragen.
            print(f"  {register:4}{was:46} FEHLER {type(exc).__name__}")
            return None
        gemessen += 1
        return root

    print(f"=== Suchfelder, {SATZZAHL} Saetze je Abfrage, Zeitraum [{VON}, {BIS}) ===")
    for abfrage in abfragen():
        root = await frage(abfrage.register, abfrage.query, abfrage.beschreibung, SATZZAHL)
        if root is None:
            continue
        treffer = saetze(root)
        zusatz = ""
        if abfrage.pruefung is not None:
            zusatz = f"  erfuellt={sum(map(abfrage.pruefung, treffer))}/{len(treffer)}"
        elif "from=" in abfrage.query:
            zusatz = f"  im Zeitraum: {daten_im_bereich(treffer)}"
        print(f"  {abfrage.register:4}{abfrage.beschreibung:46} {befund(root)}{zusatz}")
        wort = next((w for w in ("Roche", "Müller", "Nestl", "Zürich") if w in abfrage.query), None)
        if abfrage.pruefung is not None and wort and "Schule" not in abfrage.query:
            daneben = [satz for satz in treffer if not abfrage.pruefung(satz)]
            if daneben:
                print(f"      nicht erfuellt, «{wort}» steht in: {fundstellen(daneben, wort)}")

    print("\n=== Nummernfelder, Werte aus echten Saetzen ===")
    for register, ausgang in (("tm", "<Any>Zürich*</Any>"), ("pat", "<Any>Roche*</Any>")):
        root = await frage(register, ausgang, "Ausgangsabfrage", 10)
        if root is None:
            continue
        # Verschiedene Nummernformen, nicht dreimal dieselbe.
        gesehen: set[tuple[str, ...]] = set()
        for satz in saetze(root):
            reihe = nummern_abfragen(register, satz)
            formen = tuple(f for _, f, _ in reihe)
            if not reihe or formen in gesehen or len(gesehen) >= 3:
                continue
            gesehen.add(formen)
            print(f"  -- Satz {len(gesehen)} ({register})")
            for was, gestalt, query in reihe:
                antwort = await frage(register, query, was, 3)
                if antwort is not None:
                    # Eine Absage kann den gesuchten Wert zitieren.
                    zeile = ohne_nummern(befund(antwort))
                    print(f"  {register:4}{was:46} {gestalt:18} {zeile}")

    if srv._client is not None:
        await srv._client.aclose()
        srv._client = None
    print(f"\n{gemessen} Abfrage(n) beantwortet.")
    return 0 if gemessen else 1


def main() -> int:
    if not os.getenv("IGE_USERNAME") or not os.getenv("IGE_PASSWORD"):
        print("IGE_USERNAME und IGE_PASSWORD muessen gesetzt sein.", file=sys.stderr)
        return 1
    return asyncio.run(_messen())


if __name__ == "__main__":
    raise SystemExit(main())
