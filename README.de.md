🇨🇭 **Teil des [Swiss Public Data MCP Portfolios](https://github.com/malkreide/swiss-public-data-mcp)**

# 💡 swiss-ip-mcp

**MCP-Server für Schweizer Immaterialgüterrechts-Daten (IGE/IPI)**

![Version](https://img.shields.io/badge/version-1.2.0-blue)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![MCP](https://img.shields.io/badge/MCP-Model%20Context%20Protocol-purple)](https://modelcontextprotocol.io/)
[![Data Source](https://img.shields.io/badge/Data-swissreg.ch-red)](https://www.swissreg.ch/public/apidocs/)
[![CI](https://github.com/malkreide/swiss-ip-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/malkreide/swiss-ip-mcp/actions)

🇬🇧 [English version → README.md](README.md)

---

## Übersicht

`swiss-ip-mcp` ist ein [Model Context Protocol (MCP)](https://modelcontextprotocol.io/)-Server, der KI-Modellen strukturierten, sprachgesteuerten Zugriff auf das Schweizer Schutzrechtsregister [Swissreg](https://www.swissreg.ch) des **Eidgenössischen Instituts für Geistiges Eigentum (IGE/IPI)** ermöglicht.

Er ist der Nachfolger von [`patent-mcp`](https://github.com/malkreide/patent-mcp) und deckt alle verfügbaren Domänen der [Swissreg Datadelivery API](https://www.swissreg.ch/public/apidocs/) ab: Marken, Patente, Patentpublikationen und Ergänzende Schutzzertifikate (ESZ/SPC).

**Dieser Server ist modell-agnostisch.** Er funktioniert mit Claude, GPT-4, Llama und jedem anderen MCP-kompatiblen Client – nicht nur mit Claude Desktop.

![Demo: Claude fragt das Schweizer Markenregister via swiss-ip-mcp ab](docs/assets/demo.svg)

---

## Anwendungsbeispiele

Die eigentliche Stärke liegt in der Sprachsteuerung. Statt manuell im Register zu suchen, stellt man einfach eine Frage:

> «Welche Marken hat die Stadt Zürich beim IGE eingetragen?»

> «Ist der Name ‹Lernstadt Zürich› als Marke in der Schweiz geschützt?»

> «Welche Unternehmen aus der Pharmabranche haben in den letzten sechs Monaten Schweizer Patente eingereicht?»

> «Zeig mir alle Markenanmeldungen im Bildungsbereich (Nizza-Klasse 41) seit Januar 2025.»

> «Welche ergänzenden Schutzzertifikate hält Novartis in der Schweiz?»

---

## Abgedeckte Domänen

| Domäne | Beschreibung |
|--------|-------------|
| **Marken** | Schweizer Markenregister – Anmeldung, Schutz, Inhaber, Nizza-Klassen |
| **Patente** | CH-Patente – Anmeldung, Erteilung, IPC-Klassen, Anmelder, Erfinder |
| **Patentpublikationen** | Offizielle Patentpublikationen im Schweizerischen Bundesblatt |
| **ESZ / SPC** | Ergänzende Schutzzertifikate für Arzneimittel und Pflanzenschutzmittel |

> **Hinweis:** Eine Designsuche ist in der Swissreg Datadelivery API noch nicht verfügbar.

---

## Tools (11)

| Tool | Funktion |
|------|---------|
| `swiss_ip_search_trademarks` | Markensuche nach Freitext (Wildcard `*` möglich) |
| `swiss_ip_get_trademark` | Marke anhand Anmelde- oder Markennummer abrufen |
| `swiss_ip_search_trademarks_by_owner` | Alle Marken eines Inhabers finden |
| `swiss_ip_search_trademarks_by_class` | Marken nach Nizza-Klasse filtern |
| `swiss_ip_search_patents` | Patentsuche nach Freitext |
| `swiss_ip_get_patent` | Patent anhand Patent- oder Anmeldenummer abrufen |
| `swiss_ip_search_patents_by_applicant` | Patente eines Anmelders oder Erfinders finden |
| `swiss_ip_search_patent_publications` | Patentpublikationen durchsuchen |
| `swiss_ip_search_spc` | ESZ/SPC-Suche (Pharma und Pflanzenschutz) |
| `swiss_ip_search_recent_filings` | Nach Anmelde-, Erteilungs-, Publikations- oder Änderungsdatum filtern (alle Domänen) |
| `swiss_ip_get_quota` | Verbleibendes API-Datenkontingent prüfen |

### Resources & Prompts

Neben Tools stellt der Server zwei weitere MCP-Primitive bereit:

**Resources** (read-only Metadaten, URI-Schema `swissip://`):

| URI | Inhalt |
|-----|--------|
| `swissip://about` | Server- + Datenquellen-Metadaten (Provenance, Domänen) |
| `swissip://domains` | Liste der abgedeckten IP-Domänen |

**Prompts** (kuratierte Workflow-Vorlagen):

| Prompt | Argumente | Zweck |
|--------|-----------|-------|
| `trademark_availability` | `name` | Prüfen, ob ein Name als CH-Marke registriert ist |
| `competitor_ip_report` | `company` | IP-Überblick (Marken + Patente) zu einem Unternehmen |
| `recent_ip_filings_report` | `ip_type, date_from, date_to` | Report zu neuen Eintragungen in einem Zeitraum |

### Fehler-Semantik

Tool-**Ausführungsfehler** (API-Fehler, Timeouts, fehlende Credentials) werden mit
MCP `isError: true` und einer maskierten, verständlichen Meldung zurückgegeben —
interne Details (Stacktraces, rohe API-Bodies) gehen nur ins Server-Log. Ein
Nummern-Lookup ohne Treffer ist **kein** Fehler: er liefert ein normales Ergebnis
mit `match_type: "none"` und einer `message`.

---

## Projektphase

Dieser Server befindet sich in **Phase 1 (read-only)** des MCP-Phasenmodells:
alle Tools sind ausschliesslich lesend und schreiben nichts. Der Phasenplan und
die Voraussetzungen für eine künftige schreibfähige Phase stehen in
[`ROADMAP.md`](ROADMAP.md).

---

## Architektur

```
KI-Client (Claude Desktop, Cursor, VS Code + Continue, …)
         │
         │  MCP (stdio oder SSE)
         ▼
   swiss-ip-mcp
         │
         │  HTTPS + OAuth2 (IGE IDP)
         ▼
  Swissreg Datadelivery API
  https://www.swissreg.ch/public/api/v1
         │
         ├── TrademarkSearch
         ├── PatentSearch
         ├── PatentPublicationSearch
         ├── SPCSearch
         └── UserQuota
```

### Transportmodi

| Transport | Einsatz | Konfiguration |
|-----------|---------|---------------|
| **stdio** | Claude Desktop, lokale Entwicklung | Standard (kein Zusatzaufwand) |
| **Streamable HTTP** | Cloud-Deployment, Render.com | `MCP_TRANSPORT=streamable-http` |
| **SSE** | Legacy-HTTP-Clients — *veraltet* | `MCP_TRANSPORT=sse` |

> **SSE ist veraltet.** Die Protokollrevision `2026-07-28` hat den
> HTTP+SSE-Transport unter der Feature-Lifecycle-Politik als Deprecated
> eingestuft (SEP-2596; weich veraltet war er seit `2025-03-26`). Er bleibt hier
> fuer das zwoelfmonatige Auslauffenster verfuegbar — neue Deployments nehmen
> `MCP_TRANSPORT=streamable-http`.

Der Transport wird beim Start aus der Umgebungsvariable `MCP_TRANSPORT`
gewählt (Standard `stdio`). Die HTTP-Transporte laufen unter uvicorn und
berücksichtigen:

| Variable | Standard | Zweck |
|----------|----------|-------|
| `MCP_HOST` | `127.0.0.1` | Bind-Adresse. `0.0.0.0` **nur** im Container / hinter Reverse-Proxy. |
| `PORT` / `MCP_PORT` | `8000` | Bind-Port (`PORT` gewinnt — PaaS-Konvention). |
| `MCP_ALLOWED_ORIGINS` | _(leer)_ | Komma-separierte CORS-Origin-Allow-List. Kein Wildcard in Produktion. |
| `MCP_ALLOWED_HOSTS` | _(leer)_ | Komma-separierte `Host`-Header-Allow-List; aktiviert DNS-Rebinding-Schutz. |

Der `Mcp-Session-Id`-Header wird via CORS exponiert, damit Browser-Clients ihn
lesen und bei Folge-Requests zurücksenden können.

---

## Voraussetzungen

1. **IGE-Zugangsdaten** (kostenlos): Die [Nutzungsbedingungen](https://www.ige.ch/de/uebersicht-dienstleistungen/digitales-angebot/ip-daten/datenabgabe-api) unterschreiben und per Post an das IGE senden. Nach Eingang erhält man Benutzername und Passwort.
2. **Python 3.11 oder neuer**
3. **`uv`** (empfohlen) oder `pip`

---

## Installation

```bash
# Direkt ausführen mit uv (empfohlen, keine lokale Installation nötig)
uvx swiss-ip-mcp

# Lokale Entwicklungsinstallation
git clone https://github.com/malkreide/swiss-ip-mcp
cd swiss-ip-mcp
pip install -e ".[dev]"
```

---

## Konfiguration

### Umgebungsvariablen

```bash
export IGE_USERNAME="dein_benutzername"
export IGE_PASSWORD="dein_passwort"
```

### Claude Desktop

Datei öffnen:
- **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "swiss-ip": {
      "command": "uvx",
      "args": ["swiss-ip-mcp"],
      "env": {
        "IGE_USERNAME": "dein_benutzername",
        "IGE_PASSWORD": "dein_passwort"
      }
    }
  }
}
```

### Cloud / Render.com (Streamable HTTP)

```bash
MCP_TRANSPORT=streamable-http \
  MCP_HOST=0.0.0.0 PORT=8000 \
  MCP_ALLOWED_ORIGINS="https://dein-client.example" \
  MCP_ALLOWED_HOSTS="deine-app.onrender.com" \
  IGE_USERNAME=... IGE_PASSWORD=... \
  swiss-ip-mcp
```

> **Sicherheitshinweis:** `0.0.0.0` nur im Container oder hinter einem
> Reverse-Proxy binden. Für öffentliche Deployments stets `MCP_ALLOWED_ORIGINS`
> und `MCP_ALLOWED_HOSTS` setzen — das aktiviert CORS-Scoping und
> DNS-Rebinding-Schutz. Der Endpunkt ist unauthentifiziert und liefert nur
> öffentliche IP-Registerdaten; ohne vorher ergänzte Authentifizierung keine
> credential-behafteten oder nicht-öffentlichen Tools dahinter betreiben.

### Docker / Kubernetes

Enthalten sind ein gehärteter Multi-Stage-[`Dockerfile`](Dockerfile) (non-root
UID 10001, `HEALTHCHECK` auf `/health`), eine [`docker-compose.yml`](docker-compose.yml)
mit Resource-Limits sowie Kubernetes-Manifeste + eine HAProxy-Sticky-Session-Config
unter [`deploy/`](deploy/).

```bash
docker compose up --build   # liest IGE_* aus .env
```

Details zu Hardening, Resource-Limits und Skalierung (stateless vs.
Sticky-Session) siehe [`docs/deployment.md`](docs/deployment.md).

---

## Tests

```bash
# Unit-Tests (ohne Zugangsdaten)
PYTHONPATH=src pytest tests/ -v

# Mit Live-Tests gegen die echte API
IGE_USERNAME=... IGE_PASSWORD=... PYTHONPATH=src pytest tests/ -v
```

Der CI-Workflow läuft auf Python 3.11, 3.12 und 3.13.

---

## Observability (optional)

Der Server kann OpenTelemetry-Traces senden — ein Span pro Tool-Call plus
Child-Spans für die Backend-Aufrufe an Swissreg/IDP. Tracing ist **standardmässig
deaktiviert** und erzeugt ohne Aktivierung keinen Overhead.

```bash
pip install 'swiss-ip-mcp[otel]'

MCP_OTEL_ENABLED=1 \
  OTEL_EXPORTER_OTLP_ENDPOINT=http://dein-collector:4318 \
  MCP_ENV=production \
  swiss-ip-mcp
```

| Variable | Zweck |
|----------|-------|
| `MCP_OTEL_ENABLED` | `1` aktiviert den Trace-Export (oder einfach den Endpunkt unten setzen). |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | OTLP/HTTP-Collector-Endpunkt (Standard-OTEL-Variable). |
| `MCP_ENV` | Wert für das Resource-Attribut `deployment.environment` (Standard `production`). |

Tool-Spans enthalten ausschliesslich `mcp.tool.name` und
`mcp.tool.result.is_error` — **keine Suchargumente, Credentials oder
Antwort-Bodies**.

### Logging

Der Server loggt strukturiertes JSON auf **stderr** (stdout ist für das
stdio-Protokoll reserviert). Jeder Tool-Call bindet einen `tool`-Namen und eine
`correlation_id`, sodass alle Log-Zeilen eines Calls korreliert sind. Das Level
wird über `LOG_LEVEL` gesetzt (`DEBUG` / `INFO` / `WARNING` / `ERROR`, Standard
`INFO`):

```json
{"event": "tool.call.start", "tool": "swiss_ip_search_trademarks", "correlation_id": "da55…", "level": "info", "timestamp": "…Z"}
```

---

## MCP-Protokollversion

Dieser Server bedient **zwei Protokoll-Aeren** ueber denselben Endpunkt. Die
erste Anfrage einer Verbindung entscheidet, welche gilt; ein spaeterer Anspruch
aus der jeweils anderen Aera wird abgewiesen.

| Aera | Revision | Wer sie erreicht |
|---|---|---|
| `initialize`-Handshake | `2024-11-05` … **`2025-11-25`** | Was heutige Clients sprechen. Der Server antwortet mit der angefragten Revision — oder mit der Obergrenze `2025-11-25`, wenn die Anfrage etwas Neueres verlangt. |
| Pro-Request-Envelope | **`2026-07-28`** | Eine Anfrage mit dem `2026-07-28`-`_meta`-Envelope oeffnet eine moderne Verbindung. |

Beide Revisionen sind in
[`tests/test_protocol_version.py`](tests/test_protocol_version.py) gepinnt und
werden gegen das installierte SDK geprueft; ein Dependabot-Bump von `mcp` kann
also keine der beiden still verschieben.

Daneben **misst** [`tests/test_modern_era.py`](tests/test_modern_era.py) beide
Aeren: Er schickt echte Anfragen durch die zusammengebaute ASGI-App — einen
`2026-07-28`-`_meta`-Envelope samt den Routing-Headern `Mcp-Method` und
`Mcp-Protocol-Version`, und ein Legacy-`initialize` — und sichert zu, was
zurueckkommt. Frueher stand hier das Gegenteil («Dieser Server baut keine
ASGI-App, durch die sich ein `initialize` schicken liesse»), und das stimmte
nie: `_build_http_app()` baut genau eine, und `tests/test_cors.py` schickte seit
je Anfragen hindurch. Das Gate ruhte auf einer Begruendung, die nicht trug.

Zu beachten: `LATEST_PROTOCOL_VERSION` im SDK ist ein Alias auf die **moderne**
Aera, nicht auf die Handshake-Aera — wer nur dagegen pinnt, laesst genau die
Aera frei wandern, die heutige Clients tatsaechlich aushandeln.

### Server-Identitaet

Unter `2026-07-28` weist sich der Server in **jedem** Resultat im `_meta` aus
(`io.modelcontextprotocol/serverInfo`, SEP-2575) und nicht mehr einmalig in
einer `initialize`-Antwort. Dieser Server meldet dort seine Paketversion und
`websiteUrl`; bis zur Messung trug er den SDK-Vorgabewert — eine leere
Versionszeichenkette. `icons` bleibt bewusst ungesetzt: das Repo liefert kein
Icon-Asset aus.

**Update-Politik.** Faellt das Gate, die Konstante nicht blind nachziehen: erst
das Spec-Changelog zwischen den beiden Revisionen lesen, pruefen, ob sich der
Server weiterhin richtig verhaelt, dann Konstante, diesen Abschnitt, `README.md`
und [`CHANGELOG.md`](CHANGELOG.md) gemeinsam bewegen.

---

## Datenquelle

Alle Daten stammen aus der [IGE/IPI Swissreg Datadelivery API](https://www.swissreg.ch/public/apidocs/). Die API ist nach Unterzeichnung der Nutzungsbedingungen kostenlos, unterliegt aber einem Datentransfer-Kontingent (2 GiB Antwortdaten pro rollendes 24-Stunden-Fenster). Das verbleibende Kontingent lässt sich jederzeit mit dem Tool `swiss_ip_get_quota` prüfen.

| Feld | Wert |
|------|------|
| Anbieter | Eidgenössisches Institut für Geistiges Eigentum (IGE/IPI) |
| Quelle | Swissreg Datadelivery API — <https://www.swissreg.ch/public/apidocs/> |
| Lizenz / Bedingungen | [IGE/IPI Swissreg Datadelivery API Terms of Use](https://www.ige.ch/de/uebersicht-dienstleistungen/digitales-angebot/ip-daten/datenabgabe-api) |

**Provenance:** Jede Tool-Antwort enthält einen `source`-Block (Anbieter, Quell-URL, Lizenz), damit die Attribution erhalten bleibt. Das Ergebnis-Envelope ist `{ source, total, count, match_type, results, next_page_token }`.

---

## Sicherheit & Grenzen

- **Nur-Lesen:** Alle Tools führen authentifizierte POST-Anfragen an die Swissreg API durch — es werden keine Daten geschrieben, verändert oder gelöscht.
- **Keine Personendaten:** Die API liefert öffentliche Registereinträge (Markennamen, Patentsachtitel, Anmelderorganisationen). Keine personenbezogenen Daten werden durch diesen Server verarbeitet oder gespeichert — ausser den Inhalten, die die IGE API in ihren öffentlichen Registern zurückgibt.
- **Rate Limits & Kontingent:** Die IGE Swissreg API erzwingt ein Datentransfer-Kontingent pro Account (2 GiB Antwortdaten pro rollendes 24-Stunden-Fenster). Mit dem Tool `swiss_ip_get_quota` lässt sich das verbleibende Kontingent prüfen. Der Server erzwingt ein 60-Sekunden-Timeout pro Anfrage. Für Erkundungsabfragen empfiehlt sich `page_size` ≤ 20.
- **Authentifizierung:** Zugangsdaten (`IGE_USERNAME`, `IGE_PASSWORD`) werden zur Laufzeit aus Umgebungsvariablen gelesen und weder protokolliert noch gespeichert.
- **Nutzungsbedingungen:** Die Daten unterliegen den [Nutzungsbedingungen der IGE Swissreg Datadelivery API](https://www.ige.ch/de/uebersicht-dienstleistungen/digitales-angebot/ip-daten/datenabgabe-api). Für den API-Zugang ist eine unterzeichnete Nutzungsvereinbarung mit dem IGE/IPI erforderlich.
- **Adressliste ohne Zugangsdaten geprüft (2026-08-08).** Jede Adresse, der Keycloak-Realm und der `client_id`, die dieser Server baut, sind die, die die Quelle führt. Ein Nullbefund — und als solcher aufgezeichnet, denn ein Nullbefund, den niemand notiert hat, ist beim nächsten Durchgang keiner. Drei unabhängige Belege, weil einer nicht getragen hätte:
  - Der IDP unterscheidet: `realms/egov` mit falschen Zugangsdaten → `invalid_grant` («Invalid user credentials»); ein erfundener Realm → 404 «Realm does not exist»; ein erfundener `client_id` → `invalid_client`. Realm und Client existieren also, und es fehlen nur die Zugangsdaten.
  - Der Realm nennt seinen Token-Endpunkt selbst unter `.well-known/openid-configuration` — identisch mit der hier gebauten URL.
  - Die offizielle API-Doku deklariert beide Adressen wörtlich, den `client_id` ausdrücklich als «constant string».
- **Warum es den dritten Beleg braucht:** Die Swissreg-API selbst unterscheidet **nicht**. Ein POST ohne Token gibt 403, mit erfundenem Token 401 — und ein frei erfundener Pfad unter `/public/api/` gibt jeweils dasselbe. Ein Statuscode belegt dort nichts. `scripts/record_fixtures.py` misst das bei jedem Lauf neu und bricht ab, wenn eine Kontrolle nicht mehr unterscheidet.
- **Die Antwort-Payloads sind seit dem 4.10.2026 aufgezeichnet** (`tests/fixtures/live/`, mit eigener `RECORDING.md`): echte Form, synthetische Textwerte. Bis die Zugangsdaten kamen, standen sie als NICHT AUFGEZEICHNET — und diese Lücke hatte einen Preis. Die handgeschriebenen Fixtures nannten die Satzelemente `Item` und den Zähler `TotalCount`, genau wie der Parser sie suchte. Die Quelle nennt sie anders: Sätze sind Kinder von `Result` mit `role="item"`, der Zähler heisst `Meta/TotalItemCount`. Beide irrten gleich, und deshalb lieferte **jedes Suchwerkzeug null Treffer**, während 171 Unit-Tests grün blieben. Gemessen in den Läufen 37198882345 und 37201829767.
- **Keine Gewähr:** Dieses Projekt ist eine Community-Initiative ohne Verbindung zum Eidgenössischen Institut für Geistiges Eigentum (IGE/IPI). Die Verfügbarkeit hängt vom Upstream-API-Betrieb ab.

---

## Verwandte Server

| Server | Inhalt |
|--------|--------|
| [`zurich-opendata-mcp`](https://github.com/malkreide/zurich-opendata-mcp) | Stadt Zürich Open Data (CKAN, Wetter, Parking, Geodaten) |
| [`fedlex-mcp`](https://github.com/malkreide/fedlex-mcp) | Schweizer Bundesrecht via Fedlex SPARQL |
| [`swiss-transport-mcp`](https://github.com/malkreide/swiss-transport-mcp) | ÖV-Daten, Störungen, Billette, Zugformationen |
| [`swiss-road-mobility-mcp`](https://github.com/malkreide/swiss-road-mobility-mcp) | Shared Mobility, E-Ladestationen, Verkehrsdaten |
| [`global-education-mcp`](https://github.com/malkreide/global-education-mcp) | UNESCO / OECD Bildungsdaten |
| [`patent-mcp`](https://github.com/malkreide/patent-mcp) | ⚠️ Veraltet – durch diesen Server ersetzt |

---

## Mitwirken

Siehe [`CONTRIBUTING.de.md`](CONTRIBUTING.de.md) ([English](CONTRIBUTING.md)) für
das Melden von Fehlern und das Einreichen von Änderungen.

---

## Sicherheit

Siehe [`SECURITY.md`](SECURITY.md) für die Sicherheitslage, eine Zusammenfassung der Härtungsmassnahmen und das Vorgehen zur Meldung von Schwachstellen ([deutsche Version](SECURITY.de.md)).

---

## Lizenz

MIT-Lizenz — siehe [LICENSE](LICENSE)

---

## Autor

**Hayal Oezkan** · [github.com/malkreide](https://github.com/malkreide)
