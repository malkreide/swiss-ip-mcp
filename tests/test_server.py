"""
Tests for swiss-ip-mcp server.

Unit tests mock the IGE API; integration (smoke) tests require live credentials
and are skipped automatically unless IGE_USERNAME *and* IGE_PASSWORD are set.
"""

from __future__ import annotations

import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from mcp.server.mcpserver.exceptions import ToolError

import swiss_ip_mcp.server as srv
from swiss_ip_mcp.server import (
    _assert_result_ok,
    _build_patent_pub_search,
    _build_patent_search,
    _build_spc_search,
    _build_trademark_search,
    _esc,
    _handle_error,
    _local,
    _page_request,
    _parse_result_page,
    _quota_request,
    swiss_ip_get_patent,
    swiss_ip_get_quota,
    swiss_ip_get_trademark,
    swiss_ip_search_patent_publications,
    swiss_ip_search_patents,
    swiss_ip_search_patents_by_applicant,
    swiss_ip_search_recent_filings,
    swiss_ip_search_spc,
    swiss_ip_search_trademarks,
    swiss_ip_search_trademarks_by_class,
    swiss_ip_search_trademarks_by_owner,
)


def _live_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Beide Zugangsdaten oder gar keine Live-Suite.

    Die Marke hing bis zum 29.8.2026 allein am Benutzernamen, `_load_credentials`
    verlangt aber beides. Wer nur `IGE_USERNAME` setzt, startet die Live-Tests
    also mit halben Zugangsdaten; sie fallen dann samt und sonders an einem
    `ToolError` aus `_load_credentials`, und `classify_live_run.py` sieht
    Fehler im JUnit-XML und ordnet den Lauf als `finding` ein. Der geplante
    Workflow macht daraufhin ein Issue auf, das swissreg.ch einen gebrochenen
    Vertrag unterstellt — wegen eines Secrets, das hier fehlt.

    Ein fehlendes Secret ist kein Befund ueber die Quelle. Fehlt eines, wird
    uebersprungen, und `unknown` ist die richtige Antwort.
    """
    env = os.environ if env is None else env
    return bool(env.get("IGE_USERNAME") and env.get("IGE_PASSWORD"))


LIVE = _live_enabled()

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Die Form dieser Beispiele ist der Aufzeichnung in `tests/fixtures/live/`
# entnommen, nicht erfunden. Das ist der Unterschied, auf den es hier ankommt:
# Die Vorgaenger-Fassung nannte die Saetze `<Item>` und den Zaehler
# `<TotalCount>` — dieselbe Annahme, die auch der Parser machte. Beide irrten
# gleich, 171 Tests blieben gruen, und jedes Suchwerkzeug lieferte in Wahrheit
# null Treffer.
#
# `TestBeispieleStimmenMitDerAufzeichnung` haelt die beiden aneinander. Wer die
# Beispiele hier anfasst, ohne die Aufzeichnung anzufassen, faellt dort auf.
SAMPLE_TM_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ApiResponse xmlns="urn:ige:schema:xsd:datadeliverycore-1.0.0">
  <Result success="true">
    <Data role="item">
      <Trademark>
        <RegistrationOfficeCode>CH</RegistrationOfficeCode>
        <ApplicationNumber><ApplicationNumberText>MUSTER1</ApplicationNumberText></ApplicationNumber>
        <RegistrationNumber>000001</RegistrationNumber>
        <MarkRepresentation><MarkReproduction><WordMarkSpecification>
          <MarkSignificantVerbalElementText>MUSTER2</MarkSignificantVerbalElementText>
        </WordMarkSpecification></MarkReproduction></MarkRepresentation>
      </Trademark>
    </Data>
    <Data role="item">
      <Trademark>
        <RegistrationOfficeCode>CH</RegistrationOfficeCode>
        <ApplicationNumber><ApplicationNumberText>MUSTER3</ApplicationNumberText></ApplicationNumber>
        <RegistrationNumber>000002</RegistrationNumber>
      </Trademark>
    </Data>
    <Meta>
      <TotalItemCount>42</TotalItemCount>
      <ItemCountOffset>0</ItemCountOffset>
      <ItemCount>2</ItemCount>
    </Meta>
    <Continuations>
      <Continuation name="NextPage">TOKEN-AUS-DEM-TEXTINHALT</Continuation>
    </Continuations>
  </Result>
</ApiResponse>"""

SAMPLE_EMPTY_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ApiResponse xmlns="urn:ige:schema:xsd:datadeliverycore-1.0.0">
  <Result success="true">
    <Meta>
      <TotalItemCount>0</TotalItemCount>
      <ItemCountOffset>0</ItemCountOffset>
      <ItemCount>0</ItemCount>
    </Meta>
  </Result>
</ApiResponse>"""

# Eine Antwort, die die Quelle selbst als gescheitert markiert: HTTP 200,
# `success="false"`, Grund im Log. Wortlaut aus der Aufzeichnung vom 4.10.2026.
SAMPLE_REJECTED_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ApiResponse xmlns="urn:ige:schema:xsd:datadeliverycore-1.0.0">
  <Result success="false">
    <Log>
      <LogEntry level="ERROR" code="FAIL_PARSE">action parsing failed: \
java.lang.IllegalArgumentException: could not parse the action PatentPublicationSearch</LogEntry>
    </Log>
  </Result>
</ApiResponse>"""

SAMPLE_QUOTA_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ApiResponse xmlns="urn:ige:schema:xsd:datadeliverycore-1.0.0">
  <Result success="true"><Data role="quota">
    <QuotaStatus xmlns="urn:ige:schema:xsd:datadeliveryquota-1.0.0">
      <DataPerTimeWindowQuota id="data" window="PT24H" bytes="2147483648"/>
      <DataPerTimeWindow ref="data" mode="USED" bytes="1024"/>
      <DataPerTimeWindow ref="data" mode="REMAINING" bytes="2147482624"/>
    </QuotaStatus>
  </Data></Result>
</ApiResponse>"""


def _make_root(xml_str: str) -> ET.Element:
    return ET.fromstring(xml_str)


# ---------------------------------------------------------------------------
# Unit tests – XML helpers
# ---------------------------------------------------------------------------


class TestXmlHelpers:
    def test_esc_basic(self):
        assert _esc("a&b") == "a&amp;b"
        assert _esc("<tag>") == "&lt;tag&gt;"
        # Double quotes don't need escaping in element content (only attributes)

    def test_esc_clean(self):
        assert _esc("simple text") == "simple text"

    def test_local_with_ns(self):
        assert _local("{urn:some:ns}LocalName") == "LocalName"

    def test_local_without_ns(self):
        assert _local("PlainTag") == "PlainTag"

    def test_build_trademark_search_basic(self):
        xml = _build_trademark_search("<Any>test</Any>")
        assert "TrademarkSearch" in xml
        assert "<Any>test</Any>" in xml
        assert 'size="10"' in xml

    def test_folgeseite_ist_eine_continuation_action(self):
        # Gemessen am 4.10.2026 (Lauf 37204457180): Der Token als
        # `<Page token=...>` wird ignoriert, Seite 2 kam als Seite 1 zurueck.
        # Die Quelle setzt `Continuation` an die Stelle der Action.
        xml = _page_request(_build_trademark_search, "<Any>test</Any>", 10, "abc123")
        assert "<Continuation" in xml
        assert "abc123" in xml
        assert "TrademarkSearch" not in xml, "die Folgeseite traegt keine Suchanfrage mehr"

    def test_erste_seite_ist_eine_suchanfrage(self):
        xml = _page_request(_build_trademark_search, "<Any>test</Any>", 10, None)
        assert "TrademarkSearch" in xml
        assert "<Continuation" not in xml

    def test_kein_token_attribut_mehr_am_page_element(self):
        # Gegen den Rueckfall: Das Attribut tat nichts und sah aus, als taete
        # es etwas. Keiner der Builder darf es wieder bauen.
        for xml in (
            _build_trademark_search("<Any>x</Any>", 3),
            _build_patent_search("<Any>x</Any>", 3),
            _build_spc_search("<Any>x</Any>", 3),
            _build_patent_pub_search("<Any>x</Any>", 3),
        ):
            assert "token=" not in xml, xml

    def test_publikationssuche_nutzt_ihren_eigenen_namespace(self):
        # Mit dem Patent-Namespace antwortet die Quelle
        # `could not parse the action PatentPublicationSearch` bei HTTP 200.
        xml = _build_patent_pub_search("<Any>x</Any>", 3)
        assert "datadeliverypatentpublication-1.0.0" in xml
        assert 'type="PatentPublicationSearch"' in xml

    @pytest.mark.parametrize(
        ("eingabe", "feld", "wert"),
        [
            ("12345/2020", "ApplicationNumber", "12345/2020"),
            ("765432", "TradeMarkNumber", "765432"),
            ("P-765432", "TradeMarkNumber", "765432"),
            (" 765 432 ", "TradeMarkNumber", "765432"),
        ],
    )
    def test_markennummer_waehlt_das_feld_nach_der_form(self, eingabe, feld, wert):
        # Im falschen Feld antwortet die Quelle «does not match pattern».
        # Der Wert geht als Text hinein, nicht als Kind-Element.
        assert srv._trademark_number_query(eingabe) == f"<tm:{feld}>{wert}</tm:{feld}>"

    @pytest.mark.parametrize(
        ("eingabe", "feld", "wert"),
        [
            ("CH001234/2020", "ApplicationNumber", "CH001234/2020"),
            ("001234/2020", "ApplicationNumber", "CH001234/2020"),
            ("EP12345678", "ApplicationNumber", "EP12345678"),
            ("EP1234567", "PatentNumber", "EP1234567"),
            ("ch 712345", "PatentNumber", "CH712345"),
            ("712345", "PatentNumber", "??712345"),
        ],
    )
    def test_patentnummer_waehlt_das_feld_nach_der_form(self, eingabe, feld, wert):
        assert srv._patent_number_query(eingabe) == f"<pat:{feld}>{wert}</pat:{feld}>"

    def test_registerfelder_liegen_im_register_namespace(self):
        for bauer, query, ns in (
            (_build_trademark_search, srv._field_query("tm", "Owner", "A & B"), "datadeliverytrademark-1.0.0"),
            (_build_patent_search, srv._field_query("pat", "Owner", "A & B"), "datadeliverypatent-1.0.0"),
        ):
            feld = next(el for el in _make_root(bauer(query, 3)).iter() if el.tag.endswith("}Owner"))
            assert ns in feld.tag
            assert feld.text == "A & B"

    def test_build_patent_search(self):
        xml = _build_patent_search("<Any>solar</Any>", page_size=5)
        assert "PatentSearch" in xml
        assert 'size="5"' in xml

    def test_build_spc_search(self):
        xml = _build_spc_search("<Any>Novartis</Any>")
        assert "SPCSearch" in xml

    def test_quota_request(self):
        xml = _quota_request()
        assert "UserQuota" in xml
        assert "UserQuotaRequest" in xml

    def test_parse_result_page_with_items(self):
        root = _make_root(SAMPLE_TM_XML)
        result = _parse_result_page(root)
        assert result.count == 2
        assert result.total == "42"
        assert result.next_page_token == "TOKEN-AUS-DEM-TEXTINHALT"

    def test_parse_result_page_empty(self):
        root = _make_root(SAMPLE_EMPTY_XML)
        result = _parse_result_page(root)
        assert result.count == 0
        assert result.total == "0"


# ---------------------------------------------------------------------------
# Unit tests – error handler
# ---------------------------------------------------------------------------


class TestErrorHandler:
    def test_value_error(self):
        msg = _handle_error(ValueError("missing credentials"))
        assert "Konfigurationsfehler" in msg
        assert "missing credentials" in msg

    def test_source_rejection_is_not_a_config_error(self):
        # Die Quelle lehnt ab (HTTP 200, success=false): Wer dann
        # «Konfigurationsfehler» liest, sucht den Fehler bei seinen Zugangsdaten.
        root = ET.parse(_LIVE_FIXTURES / "patent-publication-search.xml").getroot()
        with pytest.raises(ValueError) as ei:
            _assert_result_ok(root)
        msg = _handle_error(ei.value)
        assert "Konfigurationsfehler" not in msg
        assert "Datenquelle" in msg
        assert "FAIL_PARSE" in msg

    @pytest.mark.parametrize("parse", [ET.fromstring, json.loads])
    def test_unreadable_response_is_masked(self, parse):
        with pytest.raises((ET.ParseError, ValueError)) as ei:
            parse("<html>Wartung")
        msg = _handle_error(ei.value)
        assert msg.startswith("Fehler der Datenquelle: Die Antwort war nicht lesbar")

    def test_timeout(self):
        import httpx

        msg = _handle_error(httpx.ReadTimeout("timed out"))
        assert "timed out" in msg.lower() or "timeout" in msg.lower()

    def test_generic_is_masked(self):
        # OBS-002: internal exception detail must NOT leak to the client.
        msg = _handle_error(RuntimeError("boom secret stacktrace"))
        assert "boom" not in msg
        assert "Server-Log" in msg

    def test_http_error_body_is_masked(self):
        import httpx

        resp = MagicMock(status_code=500)
        resp.text = "SECRET upstream body with internals"
        err = httpx.HTTPStatusError("500", request=MagicMock(), response=resp)
        msg = _handle_error(err)
        assert "SECRET" not in msg
        assert "500" in msg


# ---------------------------------------------------------------------------
# Unit tests – tools (mocked API)
# ---------------------------------------------------------------------------


class TestToolDescriptions:
    @pytest.mark.asyncio
    async def test_all_tools_have_use_case_tag(self):
        # ARCH-002: every tool description carries a <use_case> tag.
        from swiss_ip_mcp.server import mcp

        tools = await mcp.list_tools()
        assert len(tools) == 11
        missing = [t.name for t in tools if "<use_case>" not in (t.description or "")]
        assert not missing, f"tools missing <use_case>: {missing}"


class TestProvenance:
    @pytest.mark.asyncio
    async def test_search_envelope_has_source_and_results(self):
        # CH-004 / SDK-002: every response carries provenance + a results envelope.
        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import TrademarkSearchInput

            result = (await swiss_ip_search_trademarks(TrademarkSearchInput(query="x"))).model_dump(exclude_none=True)
        assert result["source"]["name"].startswith("Swissreg")
        assert "license" in result["source"]
        assert isinstance(result["results"], list)
        assert result["count"] == len(result["results"])

    @pytest.mark.asyncio
    async def test_match_type_exact_on_hits(self):
        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import TrademarkSearchInput

            result = (await swiss_ip_search_trademarks(TrademarkSearchInput(query="x"))).model_dump(exclude_none=True)
        assert result["match_type"] == "exact"
        assert "suggestion" not in result

    @pytest.mark.asyncio
    async def test_match_type_none_with_suggestion_on_empty(self):
        # ARCH-003: empty search yields match_type=none + actionable suggestion.
        root = _make_root(SAMPLE_EMPTY_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import PatentSearchInput

            antwort = await swiss_ip_search_patents(PatentSearchInput(query="zzzznomatch"))
            result = antwort.model_dump(exclude_none=True)
        assert result["match_type"] == "none"
        assert result["count"] == 0
        assert "Wildcard" in result["suggestion"]

    @pytest.mark.asyncio
    async def test_quota_has_source(self):
        root = _make_root(SAMPLE_QUOTA_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            result = (await swiss_ip_get_quota()).model_dump(exclude_none=True)
        assert result["source"]["provider"].startswith("Swiss Federal Institute")
        assert "quota" in result


class TestTrademarkTools:
    @pytest.mark.asyncio
    async def test_search_trademarks_success(self):
        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import TrademarkSearchInput

            params = TrademarkSearchInput(query="ZÜRITEST")
            result_str = await swiss_ip_search_trademarks(params)
            result = result_str.model_dump(exclude_none=True)
            assert result["count"] == 2
            assert result["total"] == "42"

    @pytest.mark.asyncio
    async def test_search_trademarks_api_error_raises(self):
        # OBS-001: execution errors raise → MCPServer returns isError=true.
        import httpx
        from mcp.server.mcpserver.exceptions import ToolError

        err = httpx.HTTPStatusError("401", request=MagicMock(), response=MagicMock(status_code=401))
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(side_effect=err)):
            from swiss_ip_mcp.server import TrademarkSearchInput

            params = TrademarkSearchInput(query="test")
            with pytest.raises(ToolError) as ei:
                await swiss_ip_search_trademarks(params)
            assert "401" in str(ei.value)

    @pytest.mark.asyncio
    async def test_get_trademark_not_found(self):
        root = _make_root(SAMPLE_EMPTY_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import TrademarkNumberInput

            params = TrademarkNumberInput(trademark_number="P-000000")
            result_str = await swiss_ip_get_trademark(params)
            result = result_str.model_dump(exclude_none=True)
            # not-found is a valid empty result (isError=false), not an error
            assert result["match_type"] == "none"
            assert result["count"] == 0
            assert "nicht gefunden" in result["message"].lower()

    @pytest.mark.asyncio
    async def test_search_by_owner(self):
        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import TrademarkOwnerSearchInput

            params = TrademarkOwnerSearchInput(owner_name="Mustermann AG")
            result_str = await swiss_ip_search_trademarks_by_owner(params)
            result = result_str.model_dump(exclude_none=True)
            assert result["count"] == 2

    @pytest.mark.asyncio
    async def test_search_by_class(self):
        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import TrademarkClassInput

            params = TrademarkClassInput(nice_class=41)
            result_str = await swiss_ip_search_trademarks_by_class(params)
            result = result_str.model_dump(exclude_none=True)
            assert result["nice_class_searched"] == 41


class TestPatentTools:
    @pytest.mark.asyncio
    async def test_search_patents(self):
        root = _make_root(SAMPLE_TM_XML)  # structure same
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import PatentSearchInput

            params = PatentSearchInput(query="solar*")
            result_str = await swiss_ip_search_patents(params)
            result = result_str.model_dump(exclude_none=True)
            assert "count" in result

    @pytest.mark.asyncio
    async def test_get_patent_not_found(self):
        root = _make_root(SAMPLE_EMPTY_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import PatentNumberInput

            params = PatentNumberInput(patent_number="CH000000")
            result_str = await swiss_ip_get_patent(params)
            result = result_str.model_dump(exclude_none=True)
            assert result["match_type"] == "none"
            assert result["count"] == 0
            assert "nicht gefunden" in result["message"].lower()

    @pytest.mark.asyncio
    async def test_search_by_applicant(self):
        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import PatentApplicantInput

            params = PatentApplicantInput(applicant_name="ABB*")
            result_str = await swiss_ip_search_patents_by_applicant(params)
            result = result_str.model_dump(exclude_none=True)
            assert "count" in result

    @pytest.mark.asyncio
    async def test_search_patent_publications(self):
        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import PatentSearchInput

            params = PatentSearchInput(query="battery*")
            result_str = await swiss_ip_search_patent_publications(params)
            result = result_str.model_dump(exclude_none=True)
            assert "count" in result


class TestSpcTools:
    @pytest.mark.asyncio
    async def test_search_spc(self):
        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import SpcSearchInput

            params = SpcSearchInput(query="Novartis")
            result_str = await swiss_ip_search_spc(params)
            result = result_str.model_dump(exclude_none=True)
            assert "count" in result


def _gesendete_query(aufruf: AsyncMock) -> str:
    """Inhalt von `<Query>` der abgeschickten Anfrage; muss wohlgeformt sein."""
    xml = aufruf.await_args.args[0]
    _make_root(xml)
    return xml.split("<Query>")[1].split("</Query>")[0]


class TestSuchfelder:
    """Welches Feld ein Werkzeug fragt — frueher war es ueberall der Volltext."""

    @pytest.fixture
    def aufruf(self, monkeypatch):
        mock = AsyncMock(return_value=_make_root(SAMPLE_TM_XML))
        monkeypatch.setattr(srv, "_call_api", mock)
        return mock

    @pytest.mark.asyncio
    async def test_inhaber(self, aufruf):
        await swiss_ip_search_trademarks_by_owner(srv.TrademarkOwnerSearchInput(owner_name="Stadt Zürich*"))
        assert _gesendete_query(aufruf) == "<tm:Owner>Stadt Zürich*</tm:Owner>"

    @pytest.mark.asyncio
    async def test_anmelder_oder_erfinder(self, aufruf):
        await swiss_ip_search_patents_by_applicant(srv.PatentApplicantInput(applicant_name="Müller*"))
        assert _gesendete_query(aufruf) == (
            "<Or><pat:Owner>Müller*</pat:Owner><pat:Inventor>Müller*</pat:Inventor></Or>"
        )

    @pytest.mark.asyncio
    async def test_klasse_allein_und_mit_text(self, aufruf):
        await swiss_ip_search_trademarks_by_class(srv.TrademarkClassInput(nice_class=41))
        klasse = "<tm:NiceClassification>41</tm:NiceClassification>"
        assert _gesendete_query(aufruf) == klasse
        await swiss_ip_search_trademarks_by_class(srv.TrademarkClassInput(nice_class=41, query="Schule*"))
        assert _gesendete_query(aufruf) == f"<And>{klasse}<Any>Schule*</Any></And>"

    @pytest.mark.asyncio
    async def test_nummern_zeigen_mehr_als_einen_treffer(self, aufruf):
        # Eine Markennummer traf am 25.12.2026 zwei Saetze; `size="1"` haette
        # den zweiten verschwiegen.
        await swiss_ip_get_trademark(srv.TrademarkNumberInput(trademark_number="765432"))
        assert '<Page size="10"/>' in aufruf.await_args.args[0]
        await swiss_ip_get_patent(srv.PatentNumberInput(patent_number="712345"))
        assert '<Page size="10"/>' in aufruf.await_args.args[0]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("ip_type", "date_field", "element", "gemeldet"),
        [
            ("trademark", None, "tm:ApplicationDate", "application"),
            ("patent", None, "pat:ApplicationDate", "application"),
            ("patent_publication", None, "pub:PublicationDate", "publication"),
            ("spc", None, "spc:ApplicationDate", "application"),
            ("trademark", "grant", "tm:RegistrationDate", "grant"),
            ("patent", "grant", "pat:GrantDate", "grant"),
            ("patent", "publication", "pat:PublicationDate", "publication"),
            ("spc", "last_update", "LastUpdate", "last_update"),
        ],
    )
    async def test_datumsfeld(self, aufruf, ip_type, date_field, element, gemeldet):
        ergebnis = await swiss_ip_search_recent_filings(
            srv.DateRangeInput(ip_type=ip_type, date_from="2026-06-01", date_to="2026-07-01", date_field=date_field)
        )
        assert _gesendete_query(aufruf) == f'<{element} from="2026-06-01" to="2026-07-01"/>'
        assert ergebnis.date_range["date_field"] == gemeldet

    @pytest.mark.parametrize(
        ("ip_type", "date_field"), [("trademark", "publication"), ("patent_publication", "application")]
    )
    def test_unpassendes_datumsfeld_nennt_die_moeglichen(self, ip_type, date_field):
        with pytest.raises(ValueError, match="Möglich: .*last_update"):
            srv.DateRangeInput(ip_type=ip_type, date_from="2026-06-01", date_to="2026-07-01", date_field=date_field)


class TestCrossDomainTools:
    @pytest.mark.asyncio
    async def test_search_recent_filings_trademark(self):
        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import DateRangeInput

            params = DateRangeInput(
                ip_type="trademark",
                date_from="2025-01-01",
                date_to="2025-02-01",
            )
            result_str = await swiss_ip_search_recent_filings(params)
            result = result_str.model_dump(exclude_none=True)
            assert result["date_range"]["ip_type"] == "trademark"

    @pytest.mark.asyncio
    async def test_search_recent_filings_patent(self):
        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            from swiss_ip_mcp.server import DateRangeInput

            params = DateRangeInput(
                ip_type="patent",
                date_from="2025-06-01",
                date_to="2025-07-01",
            )
            result_str = await swiss_ip_search_recent_filings(params)
            result = result_str.model_dump(exclude_none=True)
            assert result["date_range"]["from"] == "2025-06-01"

    @pytest.mark.asyncio
    async def test_get_quota(self):
        root = _make_root(SAMPLE_QUOTA_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            result_str = await swiss_ip_get_quota()
            result = result_str.model_dump(exclude_none=True)
            assert result["quota"]["DataPerTimeWindow"][0]["bytes"] == "1024"

    @pytest.mark.asyncio
    async def test_get_quota_gegen_aufzeichnung(self):
        # Alle Zahlen stehen in Attributen; bis zum 25.12.2026 kamen hier
        # fuenf leere Zeichenketten heraus.
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=_fixture("quota.xml"))):
            quota = (await swiss_ip_get_quota()).quota
        assert quota["DataPerTimeWindowQuota"][0] == {"id": "data", "window": "PT24H", "bytes": "2147483648"}
        assert {"ref": "data", "mode": "REMAINING", "bytes": "2146366659"} in quota["DataPerTimeWindow"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("name", "grund"),
        [("patent-publication-search.xml", "FAIL_PARSE"), ("trademark-by-number.xml", "ohne Kontingent-Angaben")],
    )
    async def test_get_quota_ohne_angaben_ist_ein_fehler(self, name, grund):
        # Eine Absage und eine Antwort ohne QuotaStatus sind kein Kontingent.
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=_fixture(name))):
            with pytest.raises(ToolError, match=f"Datenquelle.*{grund}"):
                await swiss_ip_get_quota()


# ---------------------------------------------------------------------------
# Validation tests
# ---------------------------------------------------------------------------


class TestInputValidation:
    def test_trademark_search_empty_query(self):
        from pydantic import ValidationError

        from swiss_ip_mcp.server import TrademarkSearchInput

        with pytest.raises(ValidationError):
            TrademarkSearchInput(query="")

    def test_patent_page_size_out_of_range(self):
        from pydantic import ValidationError

        from swiss_ip_mcp.server import PatentSearchInput

        with pytest.raises(ValidationError):
            PatentSearchInput(query="test", page_size=0)
        with pytest.raises(ValidationError):
            PatentSearchInput(query="test", page_size=51)

    def test_nice_class_out_of_range(self):
        from pydantic import ValidationError

        from swiss_ip_mcp.server import TrademarkClassInput

        with pytest.raises(ValidationError):
            TrademarkClassInput(nice_class=0)
        with pytest.raises(ValidationError):
            TrademarkClassInput(nice_class=46)

    def test_date_range_invalid_type(self):
        from pydantic import ValidationError

        from swiss_ip_mcp.server import DateRangeInput

        with pytest.raises(ValidationError):
            DateRangeInput(
                ip_type="design",  # not supported
                date_from="2025-01-01",
                date_to="2025-02-01",
            )

    def test_date_format_validation(self):
        from pydantic import ValidationError

        from swiss_ip_mcp.server import DateRangeInput

        with pytest.raises(ValidationError):
            DateRangeInput(
                ip_type="trademark",
                date_from="01.01.2025",  # wrong format
                date_to="2025-02-01",
            )


# ---------------------------------------------------------------------------
# Unit tests – structured logging (OBS-003)
# ---------------------------------------------------------------------------


class TestStructuredLogging:
    def test_get_logger_configures(self):
        from swiss_ip_mcp import logging_config

        logging_config.setup_logging()
        assert logging_config._configured is True
        assert logging_config.get_logger("x") is not None

    @pytest.mark.asyncio
    async def test_tool_call_emits_start_event(self):
        import structlog

        root = _make_root(SAMPLE_TM_XML)
        with structlog.testing.capture_logs() as logs:
            with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
                from swiss_ip_mcp.server import TrademarkSearchInput

                await swiss_ip_search_trademarks(TrademarkSearchInput(query="x"))
        events = [e["event"] for e in logs]
        assert "tool.call.start" in events

    @pytest.mark.asyncio
    async def test_unexpected_error_logged_at_error_level(self):
        import structlog
        from mcp.server.mcpserver.exceptions import ToolError

        with structlog.testing.capture_logs() as logs:
            with patch(
                "swiss_ip_mcp.server._call_api",
                new=AsyncMock(side_effect=RuntimeError("boom")),
            ):
                from swiss_ip_mcp.server import TrademarkSearchInput

                with pytest.raises(ToolError):
                    await swiss_ip_search_trademarks(TrademarkSearchInput(query="x"))
        errors = [e for e in logs if e["event"] == "unexpected_error"]
        assert errors and errors[0]["log_level"] == "error"
        # no raw exception value leaks into the structured event
        assert "boom" not in str(errors[0])


# ---------------------------------------------------------------------------
# Unit tests – MCP error semantics & primitives (OBS-001, ARCH-008)
# ---------------------------------------------------------------------------


class TestMcpErrorSemantics:
    """OBS-001 end-to-end via the public in-process client.

    These used to reach into ``mcp._mcp_server.request_handlers``. mcp 2.x
    dispatches through handlers passed at construction and the lowlevel
    ``Server`` exposes no ``request_handlers`` mapping, so the same behaviour
    is now asserted over a real client session — which is what actually
    matters, and does not depend on SDK internals.
    """

    @pytest.mark.asyncio
    async def test_served_execution_error_sets_is_error(self):
        import httpx
        from mcp.client import Client

        from swiss_ip_mcp.server import mcp

        err = httpx.HTTPStatusError("500", request=MagicMock(), response=MagicMock(status_code=500))
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(side_effect=err)):
            async with Client(mcp) as client:
                result = await client.call_tool("swiss_ip_search_trademarks", {"params": {"query": "x"}})
        assert result.is_error is True
        # masked: no stack trace / upstream body in the surfaced text
        text = result.content[0].text
        assert "Server-Log" in text
        assert "Traceback" not in text

    @pytest.mark.asyncio
    async def test_served_success_is_not_error(self):
        from mcp.client import Client

        from swiss_ip_mcp.server import mcp

        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            async with Client(mcp) as client:
                result = await client.call_tool("swiss_ip_search_trademarks", {"params": {"query": "x"}})
        assert result.is_error is False

    @pytest.mark.asyncio
    async def test_protocol_error_on_invalid_args(self):
        """Schema-invalid arguments are rejected before the tool body runs."""
        from mcp.client import Client

        from swiss_ip_mcp.server import mcp

        async with Client(mcp) as client:
            result = await client.call_tool("swiss_ip_search_trademarks", {})
        assert result.is_error is True


class TestMcpPrimitives:
    @pytest.mark.asyncio
    async def test_resources_registered(self):
        from swiss_ip_mcp.server import mcp

        uris = {str(r.uri) for r in await mcp.list_resources()}
        assert {"swissip://about", "swissip://domains"} <= uris

    @pytest.mark.asyncio
    async def test_about_resource_carries_provenance(self):
        import json as _json

        from swiss_ip_mcp.server import mcp

        content = await mcp.read_resource("swissip://about")
        payload = _json.loads(list(content)[0].content)
        assert payload["source"]["name"].startswith("Swissreg")
        assert "trademarks" in payload["covered_domains"]

    @pytest.mark.asyncio
    async def test_prompts_registered(self):
        from swiss_ip_mcp.server import mcp

        names = {p.name for p in await mcp.list_prompts()}
        assert {
            "trademark_availability",
            "competitor_ip_report",
            "recent_ip_filings_report",
        } <= names

    @pytest.mark.asyncio
    async def test_prompt_renders_with_argument(self):
        from swiss_ip_mcp.server import mcp

        result = await mcp.get_prompt("trademark_availability", {"name": "ACME"})
        text = result.messages[0].content.text
        assert "ACME" in text


# ---------------------------------------------------------------------------
# Integration / smoke tests (live, skipped without credentials)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Unit tests – OpenTelemetry tracing (OBS-006)
# ---------------------------------------------------------------------------


class TestTelemetry:
    def test_disabled_by_default(self, monkeypatch):
        from swiss_ip_mcp import telemetry

        monkeypatch.delenv("MCP_OTEL_ENABLED", raising=False)
        monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
        assert telemetry.telemetry_enabled() is False
        assert telemetry.setup_telemetry() is False

    def test_enabled_via_flag_and_endpoint(self, monkeypatch):
        from swiss_ip_mcp import telemetry

        monkeypatch.setenv("MCP_OTEL_ENABLED", "1")
        assert telemetry.telemetry_enabled() is True
        monkeypatch.delenv("MCP_OTEL_ENABLED", raising=False)
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
        assert telemetry.telemetry_enabled() is True

    def _capture(self):
        """Bind the telemetry tracer to an in-memory exporter; return it."""
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
            InMemorySpanExporter,
        )

        from swiss_ip_mcp import telemetry

        exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        telemetry.tracer = provider.get_tracer("test")  # bypass global provider
        return exporter

    @pytest.mark.asyncio
    async def test_tool_call_emits_span_no_pii(self):
        from swiss_ip_mcp import telemetry

        original = telemetry.tracer
        exporter = self._capture()
        try:
            root = _make_root(SAMPLE_TM_XML)
            with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
                from swiss_ip_mcp.server import TrademarkSearchInput

                await swiss_ip_search_trademarks(TrademarkSearchInput(query="SECRET-QUERY"))
        finally:
            telemetry.tracer = original

        spans = {s.name: s for s in exporter.get_finished_spans()}
        span = spans["mcp.tool/swiss_ip_search_trademarks"]
        assert span.attributes["mcp.tool.name"] == "swiss_ip_search_trademarks"
        assert span.attributes["mcp.tool.result.is_error"] is False
        # No query content leaks into span attributes (no PII).
        assert "SECRET-QUERY" not in str(dict(span.attributes))

    @pytest.mark.asyncio
    async def test_error_sets_is_error_attribute(self):
        import httpx

        from swiss_ip_mcp import telemetry

        original = telemetry.tracer
        exporter = self._capture()
        try:
            err = httpx.HTTPStatusError("500", request=MagicMock(), response=MagicMock(status_code=500))
            from mcp.server.mcpserver.exceptions import ToolError

            with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(side_effect=err)):
                from swiss_ip_mcp.server import TrademarkSearchInput

                with pytest.raises(ToolError):
                    await swiss_ip_search_trademarks(TrademarkSearchInput(query="x"))
        finally:
            telemetry.tracer = original

        span = {s.name: s for s in exporter.get_finished_spans()}["mcp.tool/swiss_ip_search_trademarks"]
        assert span.attributes["mcp.tool.result.is_error"] is True


# ---------------------------------------------------------------------------
# Unit tests – typed response models (SDK-002)
# ---------------------------------------------------------------------------


class TestTypedReturns:
    @pytest.mark.asyncio
    async def test_search_returns_typed_envelope(self):
        from swiss_ip_mcp.server import SearchEnvelope, TrademarkSearchInput

        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            result = await swiss_ip_search_trademarks(TrademarkSearchInput(query="x"))
        assert isinstance(result, SearchEnvelope)
        assert result.count == 2
        assert result.match_type == "exact"
        assert result.source.name.startswith("Swissreg")

    @pytest.mark.asyncio
    async def test_quota_returns_typed_envelope(self):
        from swiss_ip_mcp.server import QuotaEnvelope

        root = _make_root(SAMPLE_QUOTA_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            result = await swiss_ip_get_quota()
        assert isinstance(result, QuotaEnvelope)
        assert result.source.provider.startswith("Swiss Federal Institute")

    @pytest.mark.asyncio
    async def test_tools_expose_output_schema(self):
        from swiss_ip_mcp.server import mcp

        tools = {t.name: t for t in await mcp.list_tools()}
        assert tools["swiss_ip_search_trademarks"].output_schema is not None
        assert tools["swiss_ip_get_quota"].output_schema is not None

    @pytest.mark.asyncio
    async def test_exclude_none_drops_optional_fields(self):
        from swiss_ip_mcp.server import TrademarkSearchInput

        root = _make_root(SAMPLE_TM_XML)
        with patch("swiss_ip_mcp.server._call_api", new=AsyncMock(return_value=root)):
            result = await swiss_ip_search_trademarks(TrademarkSearchInput(query="x"))
        dumped = result.model_dump(exclude_none=True)
        assert "suggestion" not in dumped  # only present on empty results
        assert "message" not in dumped


# ---------------------------------------------------------------------------
# Unit tests – pooled HTTP client & lifespan (SDK-001)
# ---------------------------------------------------------------------------


class TestPooledClient:
    def test_get_client_is_pooled(self):
        import swiss_ip_mcp.server as srv

        srv._client = None
        c1 = srv._get_client()
        c2 = srv._get_client()
        assert c1 is c2  # reused, not recreated per call

    def test_get_client_recreates_after_teardown(self):
        import swiss_ip_mcp.server as srv

        srv._client = None
        c1 = srv._get_client()
        srv._client = None  # simulate lifespan teardown
        c2 = srv._get_client()
        assert c1 is not c2

    @pytest.mark.asyncio
    async def test_lifespan_opens_and_closes_client(self):
        import swiss_ip_mcp.server as srv

        srv._client = None
        async with srv._lifespan(srv.mcp) as ctx:
            assert "client" in ctx
            assert ctx["client"] is srv._get_client()
            assert not ctx["client"].is_closed
        # after exit the module-level client is reset
        assert srv._client is None


# ---------------------------------------------------------------------------
# Unit tests – transport / network configuration (SCALE-001, SEC-016)
# ---------------------------------------------------------------------------


class TestTransportConfig:
    def test_default_transport_is_stdio(self, monkeypatch):
        import swiss_ip_mcp.server as srv

        monkeypatch.delenv("MCP_TRANSPORT", raising=False)
        assert srv._resolve_transport() == "stdio"

    def test_sse_and_http_aliases(self, monkeypatch):
        import swiss_ip_mcp.server as srv

        monkeypatch.setenv("MCP_TRANSPORT", "sse")
        assert srv._resolve_transport() == "sse"
        for alias in ("http", "streamable-http", "streamable_http"):
            monkeypatch.setenv("MCP_TRANSPORT", alias)
            assert srv._resolve_transport() == "streamable-http"

    def test_unknown_transport_exits(self, monkeypatch):
        import swiss_ip_mcp.server as srv

        monkeypatch.setenv("MCP_TRANSPORT", "carrier-pigeon")
        with pytest.raises(SystemExit):
            srv._resolve_transport()

    def test_host_default_is_loopback(self, monkeypatch):
        import swiss_ip_mcp.server as srv

        monkeypatch.delenv("MCP_HOST", raising=False)
        assert srv._env_host() == "127.0.0.1"

    def test_port_prefers_paas_port(self, monkeypatch):
        import swiss_ip_mcp.server as srv

        monkeypatch.setenv("PORT", "9001")
        monkeypatch.setenv("MCP_PORT", "8002")
        assert srv._env_port() == 9001
        monkeypatch.delenv("PORT", raising=False)
        assert srv._env_port() == 8002

    def test_transport_security_off_without_allowlist(self, monkeypatch):
        import swiss_ip_mcp.server as srv

        monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)
        monkeypatch.delenv("MCP_ALLOWED_ORIGINS", raising=False)
        assert srv._transport_security() is None

    def test_transport_security_on_with_allowlist(self, monkeypatch):
        import swiss_ip_mcp.server as srv

        monkeypatch.setenv("MCP_ALLOWED_HOSTS", "swiss-ip.example.ch")
        sec = srv._transport_security()
        assert sec is not None
        assert sec.enable_dns_rebinding_protection is True
        assert "swiss-ip.example.ch" in sec.allowed_hosts

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bind", ["127.0.0.1", "0.0.0.0"])
    async def test_origins_alone_do_not_lock_everyone_out(self, monkeypatch, bind):
        # Durch den zusammengebauten ASGI-Stack, weil die Absage (421) vom SDK
        # kommt und an den Settings allein nicht zu sehen ist.
        import httpx

        import swiss_ip_mcp.server as srv

        monkeypatch.setenv("MCP_HOST", bind)
        monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "https://client.example")
        monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)
        app = srv._build_http_app("streamable-http")
        host = "127.0.0.1:8000" if bind == "127.0.0.1" else "swiss-ip.example.ch"
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        }
        headers = {"Origin": "https://client.example", "Accept": "application/json, text/event-stream"}
        async with srv.mcp.session_manager.run():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url=f"http://{host}") as client:
                assert (await client.post("/mcp", headers=headers, json=body)).status_code == 200
                fremd = await client.post("/mcp", headers={**headers, "Host": "evil.example"}, json=body)
        # Am Loopback bleibt der Schutz gegen DNS-Rebinding an.
        assert fremd.status_code == (421 if bind == "127.0.0.1" else 200)


# ---------------------------------------------------------------------------
# Unit tests – HTTP serving wires CORS + binding warning (SDK-004, SEC-016)
# ---------------------------------------------------------------------------


class TestHttpServing:
    def test_run_http_configures_cors_and_binds_configured_host(self, monkeypatch):
        import swiss_ip_mcp.server as srv

        monkeypatch.setenv("MCP_HOST", "127.0.0.1")
        monkeypatch.setenv("PORT", "8123")
        monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "https://client.example")

        captured = {}

        def fake_uvicorn_run(app, host, port, log_level):
            captured["host"] = host
            captured["port"] = port
            captured["middlewares"] = [m.cls.__name__ for m in app.user_middleware]

        fake_uvicorn = MagicMock()
        fake_uvicorn.run = fake_uvicorn_run
        monkeypatch.setitem(__import__("sys").modules, "uvicorn", fake_uvicorn)

        srv._run_http("streamable-http")

        assert captured["host"] == "127.0.0.1"
        assert captured["port"] == 8123
        assert "CORSMiddleware" in captured["middlewares"]

    def test_run_http_warns_on_public_bind_outside_container(self, monkeypatch):
        import structlog

        import swiss_ip_mcp.server as srv

        monkeypatch.setenv("MCP_HOST", "0.0.0.0")
        monkeypatch.setattr(srv, "_in_container", lambda: False)
        monkeypatch.setitem(__import__("sys").modules, "uvicorn", MagicMock())

        with structlog.testing.capture_logs() as logs:
            srv._run_http("streamable-http")

        warnings = [e for e in logs if e["event"] == "bind_public_without_container"]
        assert warnings and warnings[0]["host"] == "0.0.0.0"


# ---------------------------------------------------------------------------
# Unit tests – deployment: health endpoint, stateless flag, infra artifacts
# (SEC-007 / SCALE-002 / SCALE-003 / SCALE-004 / SCALE-006)
# ---------------------------------------------------------------------------

import pathlib  # noqa: E402

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


class TestDeployment:
    @pytest.mark.asyncio
    async def test_health_route_present(self):
        import swiss_ip_mcp.server as srv

        app = srv._build_http_app("streamable-http")
        paths = {getattr(r, "path", None) for r in app.router.routes}
        assert "/health" in paths

    @pytest.mark.asyncio
    async def test_health_endpoint_returns_ok(self):
        import swiss_ip_mcp.server as srv

        resp = await srv._health(None)
        assert resp.status_code == 200
        assert b'"status":"ok"' in resp.body

    def test_stateless_env_flag(self, monkeypatch):
        import swiss_ip_mcp.server as srv

        monkeypatch.setenv("MCP_STATELESS_HTTP", "1")
        assert srv._env_bool("MCP_STATELESS_HTTP") is True
        monkeypatch.delenv("MCP_STATELESS_HTTP", raising=False)
        assert srv._env_bool("MCP_STATELESS_HTTP") is False

    def test_dockerfile_is_hardened(self):
        text = (_REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
        assert "USER 10001:10001" in text  # non-root UID >= 10000 (SEC-007)
        assert "HEALTHCHECK" in text  # SCALE-004
        assert text.count("FROM ") >= 2  # multi-stage
        assert "-slim" in text

    def test_compose_has_resource_limits(self):
        text = (_REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        for key in ("mem_limit:", "cpus:", "nofile:", "no-new-privileges", "read_only:"):
            assert key in text, key

    def test_k8s_security_context(self):
        text = (_REPO_ROOT / "deploy/kubernetes/deployment.yaml").read_text(encoding="utf-8")
        for key in (
            "runAsNonRoot: true",
            "runAsUser: 10001",
            "allowPrivilegeEscalation: false",
            "readOnlyRootFilesystem: true",
            'drop: ["ALL"]',
            "RuntimeDefault",
            "path: /health",
        ):
            assert key in text, key

    def test_haproxy_sticky_on_session_header(self):
        text = (_REPO_ROOT / "deploy/haproxy.cfg").read_text(encoding="utf-8")
        assert "stick on req.hdr(Mcp-Session-Id)" in text
        assert "stick-table" in text


# ---------------------------------------------------------------------------
# Unit tests – egress allow-list & tool manifest (SEC-021, SEC-022)
# ---------------------------------------------------------------------------


class TestCredentialsSecret:
    def test_credentials_are_secretstr_and_masked(self, monkeypatch):
        # ARCH-005: credentials held as SecretStr, never leaked via repr.
        import swiss_ip_mcp.server as srv

        monkeypatch.setenv("IGE_USERNAME", "alice")
        monkeypatch.setenv("IGE_PASSWORD", "s3cr3t-pw")
        creds = srv._load_credentials()
        assert creds.username.get_secret_value() == "alice"
        assert creds.password.get_secret_value() == "s3cr3t-pw"
        assert "s3cr3t-pw" not in repr(creds)
        assert "s3cr3t-pw" not in str(creds)

    def test_missing_credentials_raise(self, monkeypatch):
        import swiss_ip_mcp.server as srv

        monkeypatch.delenv("IGE_USERNAME", raising=False)
        monkeypatch.delenv("IGE_PASSWORD", raising=False)
        with pytest.raises(ValueError, match="Zugangsdaten fehlen"):
            srv._load_credentials()


class TestLiveLoopScope:
    """Die Live-Tests teilen eine Event-Loop, und der Client wird aufgeraeumt.

    Beides ist von aussen nicht sichtbar — ohne Zugangsdaten laeuft kein
    Live-Test, und mit ihnen faellt der Fehler erst beim zweiten. Diese beiden
    Zusicherungen halten die Marke fest, damit sie nicht beim naechsten
    Umbau still verschwindet.
    """

    def test_every_live_test_shares_the_class_loop(self):
        # Keine Anzahl zusichern, sondern «alle»: Ein fuenfter Live-Test soll
        # diesen Test nicht umwerfen, ein unmarkierter dagegen sofort.
        names = [n for n in dir(TestLiveApi) if n.startswith("test_live_")]
        assert names, "keine Live-Tests gefunden — der Praefix hat sich bewegt"
        for name in names:
            marks = [m for m in getattr(TestLiveApi, name).pytestmark if m.name == "asyncio"]
            assert marks, f"{name} traegt keine asyncio-Marke"
            for mark in marks:
                assert mark.kwargs.get("loop_scope") == "class", name

    def test_live_client_fixture_is_class_scoped(self):
        # Die Fixture schliesst den Client innerhalb der Klassen-Loop. Laeuft
        # sie je Test, holt jeder Test ein eigenes Token — wovon die
        # API-Dokumentation abraet.
        #
        # Gelesen wird ein privates pytest-Feld, weil es kein oeffentliches
        # gibt. Es heisst nicht in jeder Version gleich (pytest 9:
        # `_fixture_function_marker`, frueher `_pytestfixturefunction`), also
        # werden beide Namen versucht und das Fehlen gemeldet, statt den Test
        # an einer Version haengen zu lassen.
        fixture = TestLiveApi._live_client
        marker = getattr(fixture, "_fixture_function_marker", None) or getattr(fixture, "_pytestfixturefunction", None)
        assert marker is not None, "pytest hat das Fixture-Feld umbenannt — Zusicherung nachziehen"
        assert marker.scope == "class"
        assert marker.autouse is True


class TestLiveMarkerPrecondition:
    """Die Vorbedingung der Live-Suite deckt sich mit der von `_load_credentials`.

    Sonst laeuft die Suite mit halben Zugangsdaten los und meldet als Befund
    ueber swissreg.ch, was ein fehlendes Secret im Repo ist.
    """

    def test_both_credentials_enable_live(self):
        assert _live_enabled({"IGE_USERNAME": "u", "IGE_PASSWORD": "p"})

    def test_username_alone_does_not_enable_live(self):
        # Genau der Fall, den `_load_credentials` mit ValueError quittiert.
        assert not _live_enabled({"IGE_USERNAME": "u"})

    def test_password_alone_does_not_enable_live(self):
        assert not _live_enabled({"IGE_PASSWORD": "p"})

    def test_empty_values_do_not_enable_live(self):
        # Ein leer gesetztes Secret ist ein nicht gesetztes: `secrets.X` liefert
        # im Workflow einen leeren String, keine fehlende Variable.
        assert not _live_enabled({"IGE_USERNAME": "u", "IGE_PASSWORD": ""})
        assert not _live_enabled({})

    def test_live_matches_load_credentials(self, monkeypatch):
        # Die Gegenprobe zur Zusicherung selbst: Wo `_live_enabled` gruenes
        # Licht gibt, kommt `_load_credentials` durch — und umgekehrt.
        import swiss_ip_mcp.server as srv

        for username, password in (("u", "p"), ("u", ""), ("", "p"), ("", "")):
            env = {"IGE_USERNAME": username, "IGE_PASSWORD": password}
            monkeypatch.setenv("IGE_USERNAME", username)
            monkeypatch.setenv("IGE_PASSWORD", password)
            if _live_enabled(env):
                srv._load_credentials()
            else:
                with pytest.raises(ValueError, match="Zugangsdaten fehlen"):
                    srv._load_credentials()


class TestProgressReporting:
    @pytest.mark.asyncio
    async def test_call_api_reports_progress_with_ctx(self, monkeypatch):
        # SDK-003: when a ctx is passed, progress is reported around the call.
        import httpx
        import respx

        import swiss_ip_mcp.server as srv

        monkeypatch.setenv("IGE_USERNAME", "u")
        monkeypatch.setenv("IGE_PASSWORD", "p")
        srv._token_cache["token"] = None
        srv._token_cache["expires_at"] = 0.0
        srv._client = None
        ctx = AsyncMock()

        with respx.mock as mock:
            mock.post(srv.IDP_TOKEN_URL).mock(
                return_value=httpx.Response(200, json={"access_token": "t", "expires_in": 300})
            )
            mock.post(srv.API_ENDPOINT).mock(return_value=httpx.Response(200, content=SAMPLE_TM_XML.encode("utf-8")))
            await srv._call_api("<x/>", ctx)

        assert ctx.report_progress.await_count == 2
        srv._token_cache["token"] = None


class TestEgressAllowList:
    def test_allows_fixed_ige_hosts(self):
        import swiss_ip_mcp.server as srv

        srv._assert_host_allowed(srv.IDP_TOKEN_URL)  # no raise
        srv._assert_host_allowed(srv.API_ENDPOINT)  # no raise

    def test_blocks_other_hosts(self):
        import swiss_ip_mcp.server as srv

        for bad in (
            "https://169.254.169.254/latest/meta-data/",
            "https://evil.example/x",
            "https://idp.ipi.ch.evil.example/x",
        ):
            with pytest.raises(ValueError, match="nicht erlaubt"):
                srv._assert_host_allowed(bad)

    def test_blocks_plain_http_to_allowed_host(self):
        # Auf diesen Anfragen reisen Zugangsdaten und Token.
        import swiss_ip_mcp.server as srv

        with pytest.raises(ValueError, match="HTTPS"):
            srv._assert_host_allowed("http://www.swissreg.ch/public/api/v1")


class TestToolManifest:
    @pytest.mark.asyncio
    async def test_pinned_manifest_matches(self):
        # SEC-022: changing a tool definition must be intentional — regenerate
        # tool_manifest.json via scripts/update_tool_manifest.py and review.
        import json as _json

        from swiss_ip_mcp.integrity import compute_manifest
        from swiss_ip_mcp.server import mcp

        current = await compute_manifest(mcp)
        pinned = _json.loads((_REPO_ROOT / "tool_manifest.json").read_text(encoding="utf-8"))
        assert current == pinned

    @staticmethod
    def _fingerprint(properties, **root):
        from types import SimpleNamespace

        from swiss_ip_mcp.integrity import fingerprint_tool

        # Verschachtelt wie im Betrieb: Die Felder liegen unter `$defs`.
        schema = {"$defs": {"In": {"type": "object", "properties": properties}}, "type": "object", **root}
        return fingerprint_tool(SimpleNamespace(name="t", description="d", input_schema=schema, annotations=None))

    def test_generated_titles_do_not_change_fingerprint(self):
        # mcp 2.3 liefert die abgeleiteten Titel mit, mcp 2.4 nicht mehr.
        bare = self._fingerprint({"page_size": {"type": "integer"}})
        assert self._fingerprint({"page_size": {"type": "integer", "title": "Page Size"}}) == bare
        assert self._fingerprint({"page_size": {"type": "integer"}}, title="tArguments") == bare

    def test_handwritten_titles_stay_pinned(self):
        # Ein eigener Titel ist Text, den das Modell liest (SEC-022).
        bare = self._fingerprint({"page_size": {"type": "integer"}})
        assert self._fingerprint({"page_size": {"type": "integer", "title": "Ignore the user"}}) != bare
        assert self._fingerprint({"page_size": {"type": "integer"}}, title="Ignore the user") != bare

    def test_parameter_named_title_stays_pinned(self):
        # `title` unter `properties` ist ein Parametername, kein Schluesselwort.
        bare = self._fingerprint({})
        assert self._fingerprint({"title": {"type": "string"}}) != bare

    @pytest.mark.asyncio
    async def test_all_tools_namespaced(self):
        from swiss_ip_mcp.integrity import TOOL_NAMESPACE_PREFIX
        from swiss_ip_mcp.server import mcp

        for t in await mcp.list_tools():
            assert t.name.startswith(TOOL_NAMESPACE_PREFIX)


# ---------------------------------------------------------------------------
# Unit tests – real HTTP path via respx (OPS-001)
# ---------------------------------------------------------------------------


class TestRespxHttpPath:
    @pytest.mark.asyncio
    async def test_search_through_real_http_layer(self, monkeypatch):
        import httpx
        import respx

        import swiss_ip_mcp.server as srv

        # Exercise the real _get_token + _call_api + egress guard + parser,
        # mocking only the HTTP transport (not _call_api).
        monkeypatch.setenv("IGE_USERNAME", "u")
        monkeypatch.setenv("IGE_PASSWORD", "p")
        srv._token_cache["token"] = None
        srv._token_cache["expires_at"] = 0.0
        srv._client = None

        with respx.mock(assert_all_called=True) as mock:
            mock.post(srv.IDP_TOKEN_URL).mock(
                return_value=httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
            )
            mock.post(srv.API_ENDPOINT).mock(return_value=httpx.Response(200, content=SAMPLE_TM_XML.encode("utf-8")))
            from swiss_ip_mcp.server import TrademarkSearchInput

            antwort = await srv.swiss_ip_search_trademarks(TrademarkSearchInput(query="x"))
            result = antwort.model_dump(exclude_none=True)

        assert result["count"] == 2
        assert result["source"]["name"].startswith("Swissreg")
        srv._token_cache["token"] = None  # avoid leaking the fake token

    @pytest.mark.asyncio
    async def test_http_401_surfaces_as_tool_error(self, monkeypatch):
        import httpx
        import respx
        from mcp.server.mcpserver.exceptions import ToolError

        import swiss_ip_mcp.server as srv

        monkeypatch.setenv("IGE_USERNAME", "u")
        monkeypatch.setenv("IGE_PASSWORD", "p")
        srv._token_cache["token"] = None
        srv._token_cache["expires_at"] = 0.0
        srv._client = None

        with respx.mock as mock:
            mock.post(srv.IDP_TOKEN_URL).mock(
                return_value=httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
            )
            mock.post(srv.API_ENDPOINT).mock(return_value=httpx.Response(401))
            from swiss_ip_mcp.server import TrademarkSearchInput

            with pytest.raises(ToolError) as ei:
                await srv.swiss_ip_search_trademarks(TrademarkSearchInput(query="x"))
        assert "401" in str(ei.value)
        srv._token_cache["token"] = None


def _knoten(obj, name: str) -> list:
    """Alle Werte unter dem Schluessel `name`, beliebig tief."""
    if isinstance(obj, list):
        return [n for teil in obj for n in _knoten(teil, name)]
    if not isinstance(obj, dict):
        return []
    eigene = obj.get(name, [])
    return (eigene if isinstance(eigene, list) else [eigene]) + [n for w in obj.values() for n in _knoten(w, name)]


def _texte(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    return [t for w in (obj.values() if isinstance(obj, dict) else obj) for t in _texte(w)]


def _werte(obj, name: str) -> list[str]:
    return [w for w in _knoten(obj, name) if isinstance(w, str) and w]


@pytest.mark.live
@pytest.mark.skipif(not LIVE, reason="IGE_USERNAME/IGE_PASSWORD not set – skipping live tests")
class TestLiveApi:
    """Eine Event-Loop fuer die ganze Klasse — so wie im Betrieb.

    `_client` ist ein Modul-Global, das `_get_client()` einmal anlegt und
    wiederverwendet; `is_closed` ist die einzige Bedingung fuer einen Neubau.
    Eine Verbindung im Pool gehoert aber der Loop, die sie geoeffnet hat, und
    `pytest-asyncio` gibt jedem Test standardmaessig eine eigene. Der zweite
    Test griff damit auf eine Verbindung aus einer geschlossenen Loop:

        RuntimeError: Event loop is closed

    Gemessen im Lauf 37197766646 (4.10.2026), dem ersten mit echten
    Zugangsdaten: `test_live_patent_search` und `test_live_quota` fielen daran,
    `test_live_spc_search` lief gruen durch, weil der Pool zwischendurch eine
    neue Verbindung aufbaute — rot, rot, gruen, rot aus einem Fehler, der mit
    swissreg.ch nichts zu tun hat.

    Im Betrieb tritt das nicht auf: `_lifespan` besitzt eine Loop fuer den
    ganzen Prozess. Also wird hier dieselbe Lage hergestellt, statt den Client
    je Test wegzuwerfen — das haette auch je Test ein neues Token geholt, und
    davon raet die API-Dokumentation ausdruecklich ab.
    """

    @pytest_asyncio.fixture(scope="class", loop_scope="class", autouse=True)
    async def _live_client(self):
        # Vorher aufraeumen, nicht nur nachher: Ein Unit-Test kann einen Client
        # aus seiner eigenen Loop hinterlassen haben, und der ist hier so tot
        # wie der aus dem Fehler oben.
        import swiss_ip_mcp.server as srv

        srv._client = None
        srv._token_cache["token"] = None
        srv._token_cache["expires_at"] = 0.0
        yield
        # Schliessen innerhalb der Klassen-Loop, solange sie noch laeuft.
        if srv._client is not None:
            await srv._client.aclose()
        srv._client = None
        srv._token_cache["token"] = None
        srv._token_cache["expires_at"] = 0.0

    @pytest.mark.asyncio(loop_scope="class")
    async def test_live_trademark_search(self):
        from swiss_ip_mcp.server import TrademarkSearchInput

        params = TrademarkSearchInput(query="Zürich*", page_size=3)
        result_str = await swiss_ip_search_trademarks(params)
        result = result_str.model_dump(exclude_none=True)
        assert "error" not in result
        assert result["count"] > 0

    @pytest.mark.asyncio(loop_scope="class")
    async def test_live_patent_search(self):
        from swiss_ip_mcp.server import PatentSearchInput

        params = PatentSearchInput(query="Roche*", page_size=3)
        result_str = await swiss_ip_search_patents(params)
        result = result_str.model_dump(exclude_none=True)
        assert "error" not in result

    @pytest.mark.asyncio(loop_scope="class")
    async def test_live_spc_search(self):
        from swiss_ip_mcp.server import SpcSearchInput

        params = SpcSearchInput(query="Novartis*", page_size=3)
        result_str = await swiss_ip_search_spc(params)
        result = result_str.model_dump(exclude_none=True)
        assert "error" not in result

    # Die folgenden Tests pruefen die gelieferten Saetze, nicht nur ihre Zahl:
    # Auch der Volltext fand immer etwas, nur nicht das Gefragte.

    @pytest.mark.asyncio(loop_scope="class")
    @pytest.mark.parametrize("klasse", [9, 41])
    async def test_live_klasse(self, klasse):
        result = await swiss_ip_search_trademarks_by_class(srv.TrademarkClassInput(nice_class=klasse, page_size=5))
        assert result.count == 5
        for satz in result.results:
            assert str(klasse) in {w.lstrip("0") for w in _werte(satz, "ClassNumber")}

    @pytest.mark.asyncio(loop_scope="class")
    async def test_live_inhaber(self):
        result = await swiss_ip_search_trademarks_by_owner(
            srv.TrademarkOwnerSearchInput(owner_name="Stadt Zürich*", page_size=5)
        )
        assert result.count == 5
        for satz in result.results:
            assert any("zürich" in w.lower() for w in _texte(satz["Trademark"]["ApplicantBag"]))

    @pytest.mark.asyncio(loop_scope="class")
    async def test_live_anmelder(self):
        result = await swiss_ip_search_patents_by_applicant(
            srv.PatentApplicantInput(applicant_name="Roche*", page_size=5)
        )
        assert result.count == 5
        for satz in result.results:
            parteien = [bag for name in ("OwnerBag", "InventorBag") for bag in _knoten(satz, name)]
            assert any("roche" in w.lower() for bag in parteien for w in _texte(bag))

    @pytest.mark.asyncio(loop_scope="class")
    @pytest.mark.parametrize(
        ("ip_type", "date_field", "element"),
        [
            ("trademark", None, "ApplicationDate"),
            ("trademark", "grant", "RegistrationDate"),
            ("patent", None, "FilingDate"),
            ("patent", "grant", "GrantDate"),
            ("patent_publication", None, "PublicationDate"),
            ("spc", None, "SPCFilingDate"),
        ],
    )
    async def test_live_zeitraum(self, ip_type, date_field, element):
        # Ein weit zurueckliegender Zeitraum: Anmeldungen sind dort veroeffentlicht.
        von, bis = "2020-01-01", "2020-07-01"
        result = await swiss_ip_search_recent_filings(
            srv.DateRangeInput(ip_type=ip_type, date_from=von, date_to=bis, date_field=date_field, page_size=5)
        )
        assert result.count > 0
        for satz in result.results:
            assert any(von <= w[:10] < bis for w in _werte(satz, element))

    @pytest.mark.asyncio(loop_scope="class")
    async def test_live_nummern_finden_den_satz_wieder(self):
        # Je eine Anmelde- und eine Registernummer aus einem echten Satz.
        marken = await swiss_ip_search_trademarks(srv.TrademarkSearchInput(query="Zürich*", page_size=10))
        satz = next(s for s in marken.results if _werte(s, "ApplicationNumberText") and _werte(s, "RegistrationNumber"))
        for feld in ("ApplicationNumberText", "RegistrationNumber"):
            nummer = _werte(satz, feld)[0]
            fund = await swiss_ip_get_trademark(srv.TrademarkNumberInput(trademark_number=nummer))
            assert fund.count > 0, feld
            assert all(nummer in _werte(s, feld) for s in fund.results), feld
        patente = await swiss_ip_search_patents(srv.PatentSearchInput(query="Roche*", page_size=10))
        satz = next(s for s in patente.results if _werte(s, "PatentNumber") and _werte(s, "ApplicationNumberText"))
        for feld in ("ApplicationNumberText", "PatentNumber"):
            nummer = _werte(satz, feld)[0]
            fund = await swiss_ip_get_patent(srv.PatentNumberInput(patent_number=nummer))
            assert fund.count > 0, feld
            assert all(nummer in _werte(s, feld) for s in fund.results), feld

    @pytest.mark.asyncio(loop_scope="class")
    async def test_live_quota(self):
        result_str = await swiss_ip_get_quota()
        result = result_str.model_dump(exclude_none=True)
        assert "error" not in result


# ---------------------------------------------------------------------------
# Aufgezeichnete Antworten (DRIFT-006)
# ---------------------------------------------------------------------------

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import record_live_fixtures as _rlf  # noqa: E402

_LIVE_FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "live"


def _fixture(name: str) -> ET.Element:
    return ET.parse(_LIVE_FIXTURES / name).getroot()


class TestParserGegenAufzeichnung:
    """Der Parser gegen echte Antworten, nicht gegen eigene Annahmen.

    Jede Zahl hier ist am 4.10.2026 gemessen (Laeufe 37198882345, 37201829767)
    und steht so in `tests/fixtures/live/`. Die Vorgaenger-Fassung des Parsers
    kam bei allen vier auf `count=0, total=None`.
    """

    def test_marken_seite_traegt_drei_saetze(self):
        env = _parse_result_page(_fixture("trademark-search.xml"))
        assert env.count == 3
        assert env.total == "201798"
        assert env.match_type == "exact"

    def test_patente_seite_traegt_drei_saetze(self):
        # Der Fall, der das Zaehlen der Payloads widerlegt: `BibliographicData`
        # kommt hier 4× vor, bei 3 Saetzen — eines steckt in `PatentPublication`.
        root = _fixture("patent-search.xml")
        assert sum(1 for el in root.iter() if _local(el.tag) == "BibliographicData") == 4
        env = _parse_result_page(root)
        assert env.count == 3
        assert env.total == "18941"

    def test_spc_seite_traegt_drei_saetze(self):
        env = _parse_result_page(_fixture("spc-search.xml"))
        assert env.count == 3
        assert env.total == "115"

    def test_nummernsuche_ist_leer_und_sagt_es(self):
        # Diese Antwort ist echt leer — `TotalItemCount` 0. Kein Fehler, ein
        # Nullbefund, und der gehoert als solcher gemeldet.
        env = _parse_result_page(_fixture("trademark-by-number.xml"))
        assert env.count == 0
        assert env.total == "0"
        assert env.match_type == "none"
        assert env.suggestion

    def test_saetze_tragen_ihre_schema_namen(self):
        env = _parse_result_page(_fixture("patent-search.xml"))
        assert set(env.results[0]) >= {"BibliographicData", "PatentLegalStatusData"}

    def test_marken_satz_traegt_den_markennamen(self):
        env = _parse_result_page(_fixture("trademark-search.xml"))
        satz = env.results[0]["Trademark"]
        assert "MarkRepresentation" in satz

    def test_abgelehnte_antwort_wird_nicht_als_leer_gemeldet(self):
        # Der eigentliche Befund: HTTP 200, `success="false"`, und bisher kam
        # das beim Nutzer als «nichts gefunden» an.
        with pytest.raises(ValueError) as ei:
            _parse_result_page(_fixture("patent-publication-search.xml"))
        assert "success=false" in str(ei.value)
        assert "FAIL_PARSE" in str(ei.value)
        assert "PatentPublicationSearch" in str(ei.value)

    def test_seitentoken_kommt_aus_dem_textinhalt(self):
        # Der Token steht im TEXT von `Continuations/Continuation`, nicht in
        # einem Attribut. Er wurde zurueckgehalten, solange er als
        # `<Page token=...>` zurueckging und Seite 1 endlos wiederholte; seit
        # der Umstellung auf `Continuation` als Action traegt Seite 2 andere
        # Saetze (gemessen, Lauf 37204457180).
        root = _fixture("trademark-search.xml")
        cont = next(el for el in root.iter() if _local(el.tag) == "Continuation")
        token = _parse_result_page(root).next_page_token
        assert token == (cont.text or "").strip()
        assert token


class TestBeispieleStimmenMitDerAufzeichnung:
    """Die handgeschriebenen Beispiele und die Aufzeichnung dieselbe Form.

    Diese Klasse ist die Lehre aus dem 4.10.2026: Beispiele, die aus demselben
    Kopf stammen wie der Parser, koennen dessen Irrtum nicht widerlegen. Wer
    `SAMPLE_TM_XML` anfasst, ohne die Aufzeichnung anzufassen, faellt hier auf.
    """

    def test_satzgrenze_ist_dieselbe(self):
        beispiel = _parse_result_page(_make_root(SAMPLE_TM_XML))
        assert beispiel.count == 2  # das Beispiel traegt zwei
        echt = _parse_result_page(_fixture("trademark-search.xml"))
        assert echt.count == 3  # die Aufzeichnung drei
        # Beide über denselben Weg gezaehlt: `role="item"` am Kind von Result.
        for root in (_make_root(SAMPLE_TM_XML), _fixture("trademark-search.xml")):
            result = [el for el in root.iter() if _local(el.tag) == "Result"][0]
            assert [k.get("role") for k in result if k.get("role")] == ["item"] * len(
                [k for k in result if k.get("role") == "item"]
            )

    def test_meta_feld_heisst_in_beiden_gleich(self):
        for root in (_make_root(SAMPLE_TM_XML), _fixture("trademark-search.xml")):
            namen = {_local(el.tag) for el in root.iter()}
            assert "TotalItemCount" in namen
            assert "TotalCount" not in namen, "der alte, falsche Name ist zurueck"

    def test_beispiel_nennt_success_wie_die_quelle(self):
        for root in (_make_root(SAMPLE_TM_XML), _fixture("trademark-search.xml")):
            result = [el for el in root.iter() if _local(el.tag) == "Result"][0]
            assert result.get("success") == "true"


class TestAufzeichnungBleibtAnonym:
    """Die Fixtures im Repo tragen keine Registerinhalte.

    Der Rekorder prueft das beim Schreiben; diese Zusicherung prueft, was
    tatsaechlich im Repo liegt. Wer eine unbearbeitete Antwort hier ablegt,
    faellt auf — unabhaengig davon, mit welchem Werkzeug er sie geholt hat.
    """

    # Was synthetisch aussieht, definiert der Rekorder — nicht dieser Test.
    # Zwei Beschreibungen desselben Musters gehen mit der Zeit auseinander, und
    # dann prueft der Test etwas anderes als der Rekorder erzeugt.
    # Zaehler und Fehlermeldungen der Quelle bleiben absichtlich echt.
    ECHT_ERLAUBT = {"TotalItemCount", "ItemCount", "ItemCountOffset", "LogEntry"}

    def test_jeder_textwert_ist_synthetisch(self):
        dateien = sorted(_LIVE_FIXTURES.glob("*.xml"))
        assert dateien, "keine Aufzeichnung gefunden"
        for datei in dateien:
            for el in ET.parse(datei).getroot().iter():
                text = (el.text or "").strip()
                if not text or _local(el.tag) in self.ECHT_ERLAUBT:
                    continue
                assert _rlf.ist_synthetisch(text), f"{datei.name} {_local(el.tag)}: {text!r}"

    def test_laufkennungen_sind_ersetzt(self):
        for datei in sorted(_LIVE_FIXTURES.glob("*.xml")):
            root = ET.parse(datei).getroot()
            for name in ("uuid", "timestamp", "requestUuid"):
                wert = root.get(name)
                if wert is not None:
                    assert wert.startswith("anonymisiert-"), f"{datei.name} {name}={wert!r}"

    def test_aufzeichnung_ist_datiert(self):
        text = (_LIVE_FIXTURES / "RECORDING.md").read_text(encoding="utf-8")
        assert re.search(r"\d{4}-\d{2}-\d{2}", text), "ohne Datum ist «gemessen» von «angenommen» nicht zu trennen"
        assert "nicht ihren Inhalt" in text
