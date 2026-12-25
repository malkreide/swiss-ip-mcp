"""Die Suchfeld-Sonde ohne Netz: Was ohne Quelle pruefbar ist, faellt hier auf.

Beruehrt auch, was die Sonde ins Log schreibt — Formen und Zaehler, keine
Registerinhalte.
"""

from __future__ import annotations

import asyncio
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

import swiss_ip_mcp.server as srv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import probe_search_fields as psf  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "live"
BAUER = {
    "tm": srv._build_trademark_search,
    "pat": srv._build_patent_search,
    "pub": srv._build_patent_pub_search,
    "spc": srv._build_spc_search,
}


def _saetze(name: str) -> list[ET.Element]:
    return psf.saetze(ET.parse(FIXTURES / name).getroot())


@pytest.mark.parametrize("abfrage", psf.abfragen(), ids=lambda a: f"{a.register}-{a.beschreibung}")
def test_jede_abfrage_ist_wohlgeformt(abfrage):
    # Ein nicht deklariertes Praefix waere hier ein ParseError.
    ET.fromstring(BAUER[abfrage.register](abfrage.query, 3))


@pytest.mark.parametrize(("register", "datei"), [("tm", "trademark-search.xml"), ("pat", "patent-search.xml")])
def test_nummern_kommen_aus_dem_satz(register, datei):
    reihen = [psf.nummern_abfragen(register, satz) for satz in _saetze(datei)]
    assert any(reihen)
    for reihe in reihen:
        for _, _, query in reihe:
            ET.fromstring(BAUER[register](query, 3))


def test_form_verraet_keinen_inhalt():
    assert psf.form("CH123/20-Ä") == "AA999/99-A"


def test_absage_zitiert_keine_nummer():
    assert psf.ohne_nummern("total=201798  log=ERROR: 'CH765432' passt nicht") == (
        "total=201798  log=ERROR: 'CH9999' passt nicht"
    )


def test_klassenpruefung_unterscheidet():
    satz = ET.fromstring("<Data><ClassNumber>41</ClassNumber></Data>")
    assert psf.hat_klasse(41)(satz)
    assert not psf.hat_klasse(4)(satz)


def test_parteipruefung_sieht_den_namen_und_nicht_die_adresse():
    satz = ET.fromstring(
        "<D><OwnerBag><Owner><PersonFullName>Muster AG</PersonFullName>"
        "<AddressLineText>Stadt Zürich</AddressLineText></Owner></OwnerBag></D>"
    )
    assert psf.hat_partei(("OwnerBag",), "muster")(satz)
    assert not psf.hat_partei(("OwnerBag",), "zürich")(satz)
    assert not psf.hat_partei(("InventorBag",), "muster")(satz)


def test_fundstellen_nennen_den_ort_und_nicht_den_text():
    satz = ET.fromstring("<D><Bag><Name>Müller Geheim</Name></Bag></D>")
    assert psf.fundstellen([satz, ET.fromstring("<D/>")], "Muller") == {"(nirgends)": 1, "D/Bag/Name": 1}


def test_zeitraum_ist_halboffen():
    satz = ET.fromstring("<D><A_Date>2026-06-01</A_Date><B_Date>2026-07-01</B_Date></D>")
    assert psf.daten_im_bereich([satz]) == {"A_Date": 1}


def test_ganzer_lauf_ohne_netz_und_ohne_inhalte(monkeypatch, capsys):
    marke = ET.fromstring(
        '<R><Result success="true"><Data role="item"><Trademark>'
        "<ApplicationNumberText>12345/2020</ApplicationNumberText><RegistrationNumber>765432</RegistrationNumber>"
        "<ApplicantBag><Applicant><PersonFullName>Geheim AG</PersonFullName></Applicant></ApplicantBag>"
        "</Trademark></Data></Result></R>"
    )
    monkeypatch.setattr(srv, "_call_api", AsyncMock(return_value=marke))
    assert asyncio.run(psf._messen()) == 0
    aus = capsys.readouterr().out
    assert "999999" in aus
    for inhalt in ("12345", "765432", "Geheim"):
        assert inhalt not in aus


def test_keine_antwort_ist_nicht_gruen(monkeypatch, capsys):
    monkeypatch.setattr(srv, "_call_api", AsyncMock(side_effect=RuntimeError("Geheim")))
    assert asyncio.run(psf._messen()) == 1
    assert "Geheim" not in capsys.readouterr().out
