# Sicherheitsrichtlinie & Sicherheitslage

[🇬🇧 English Version](SECURITY.md)

`swiss-ip-mcp` wurde gegen den internen MCP-Best-Practice-Audit-Katalog
gehärtet. Dieses Dokument fasst die Sicherheitslage zusammen und dokumentiert die
**akzeptierten Risiken** für Kontrollen, die bewusst auf der Portfolio-/Gateway-Ebene
statt innerhalb dieses einzelnen Servers behandelt werden.

## Schwachstelle melden

Bitte eröffnen Sie ein privates Security Advisory im GitHub-Repository oder
kontaktieren Sie die in `README.md` genannte verantwortliche Person. Erstellen Sie
für ausnutzbare Schwachstellen **keine** öffentlichen Issues.

## Zusammenfassung der Sicherheitslage

Dies ist ein **rein lesender**, **PII-freier** MCP-Server für **öffentliche Open
Data**. Alle 11 Tools fragen ausschliesslich die IGE/IPI Swissreg Datadelivery API
ab. Bereits umgesetzte Härtungsmassnahmen:

| Bereich | Kontrolle |
|---|---|
| Egress | HTTPS-erzwungene Code-Layer-Allow-List ausschliesslich für `www.swissreg.ch` und das IGE-IDP `idp.ipi.ch`, via `_assert_host_allowed`-Prüfung vor jedem Request (SEC-021) |
| TLS | Zertifikatsverifizierung standardmässig aktiv für alle Upstream-Aufrufe (SEC-005) |
| Binding | Netzwerk-Transporte binden standardmässig an `127.0.0.1`; `0.0.0.0` nur im Container / hinter Reverse-Proxy (SEC-016) |
| Transport | Streamable HTTP mit CORS, das nur `Mcp-Session-Id` exponiert, plus optionale `Host`-Header-Allow-List mit DNS-Rebinding-Schutz (SDK-004) |
| Input | Pydantic-v2-Validierung + XML-Escaping an allen Request-Grenzen (SEC-018) |
| Secrets | Nur Umgebungsvariablen (`IGE_USERNAME` / `IGE_PASSWORD`), `.gitignore` schützt `.env`, `.env.example` liefert Platzhalter, keine hartcodierten Secrets (ARCH-005/SEC-013) |
| Fehler | Maskierte, verständliche Meldungen an das Modell; rohe Upstream-Bodies und Stacktraces werden ausschliesslich nach stderr geloggt (OBS-002) |
| Stdout | Reserviert für den JSON-RPC-Stream; Logging fest auf stderr (OBS-004) |
| Secret-Scanning | Gitleaks-Secret-Scan-Workflow läuft in CI (SEC-013) |
| Tool-Integrität | SHA-256-Tool-Hash-Pinning in der CI gegen `tool_manifest.json` verifiziert (SEC-022); beim Serverstart wird nicht geprüft |

Den vollständigen Bericht finden Sie unter `audits/`, die Härtungshistorie in
`CHANGELOG.md`.

## Akzeptierte Risiken (Kontrollen auf Portfolio-Ebene)

Die folgenden Audit-Prüfungen sind **bewusst nicht** innerhalb dieses Servers
implementiert. Es handelt sich um portfolioweite Belange, die am besten auf einer
MCP-Gateway-/Host-Ebene durchgesetzt werden; das Restrisiko ist hier gering, da der
Server rein lesend ist und nur einen einzigen vertrauenswürdigen Open-Data-Anbieter
erreicht.

### SEC-014 — Tool-Allow-Listing über ein MCP-Gateway

**Status:** akzeptiertes Risiko (Portfolio-Ebene).
Eine Allow-List pro Tool gehört zum MCP-Host/-Gateway, das mehrere Server aggregiert,
nicht zu einem einzelnen Server, der ein festes, rein lesendes Tool-Set exponiert.
Sobald ein zentrales Gateway für das Portfolio eingeführt wird, sollte das
Tool-Allow-Listing dort konfiguriert werden. Bis dahin ist das Risiko begrenzt: Jedes
Tool ist rein lesend und durch die oben genannte Egress-Allow-List eingeschränkt.

### SEC-015 — Pre-Flight-Erkennung von Tool-Poisoning

**Status:** akzeptiertes Risiko (Portfolio-Ebene) — mit lokaler Schutzmassnahme.
Tool-Poisoning (bösartige Tool-Beschreibungen / Rug-Pulls) ist ein Lieferketten- und
Host-seitiges Problem. Die Tool-Definitionen dieses Servers sind versionskontrolliert
und werden aus diesem Repository ausgeliefert; es gibt keine dynamische/entfernte
Tool-Registrierung. Lokal erkennt **SEC-022 Tool-Hash-Pinning** (`tool_manifest.json`)
jegliche Veränderung der Tool-Oberfläche in der CI, bevor eine Änderung gemergt wird.
Beim Serverstart wird nicht geprüft. Die serverübergreifende
Poisoning-Erkennung bleibt eine Gateway-/Host-Verantwortung, die auf Portfolio-Ebene
verfolgt wird.

## Re-Evaluierungs-Auslöser

Diese Akzeptanzen sollten neu bewertet werden, falls der Server jemals:

- **Schreib**-Funktionalität erhält oder beginnt, **PII** zu verarbeiten, oder
- Tools **dynamisch** / aus entfernten Quellen registriert, oder
- hinter einem gemeinsamen MCP-Gateway aggregiert wird (dann SEC-014/015 dort umsetzen).
