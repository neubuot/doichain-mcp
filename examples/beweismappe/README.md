# Beweismappe

*English summary: a sample application (written in German) that seals a whole folder with a single proof of
existence. It writes a manifest in `sha256sum` format, anchors the SHA-256 of that manifest through the Verifile
MCP server (`https://verifile.it/mcp`) and later reports changed, missing and new files. The bundled sample folder
is anchored for real, so `pruefen` works out of the box. An optional second stage hands two read-only tools to a
Claude model.*

Die Beweismappe versiegelt einen ganzen Ordner mit einem einzigen Nachweis in der Doichain und prüft ihn später
wieder. Sie zeigt, wie eine eigene Anwendung den MCP-Server von Verifile (`https://verifile.it/mcp`) einbindet,
ohne Konto und ohne Schlüssel. Mehr zu API und MCP-Server steht auf <https://verifile.it/developers/>.

Kein Dateiinhalt verlässt den Rechner. An Verifile geht nur ein SHA-256, der Fingerabdruck des Manifests.

## Einrichten

```
cd examples/beweismappe
python -m venv .venv
.venv\Scripts\activate          (Linux, macOS: source .venv/bin/activate)
pip install "mcp>=2.3,<3"
```

Python ab 3.10. Getestet mit Python 3.14 und dem Paket mcp 2.3.0.

## Gleich ausprobieren

Die mitgelieferte Mappe `beispiel-uebergabe`, eine frei erfundene Wohnungsübergabe, ist echt verankert:
Block 443710 vom 02.12.2026, 22:23:23 UTC, Transaktion
`46ad5ac867daab17139c65545b76a4765877a7ec7d3ed6b3b3fc0cdb616dbdd9`. Jeder kann das nachprüfen.

```
$ python beweismappe.py pruefen beispiel-uebergabe
Alle Dateien stimmen mit dem Manifest überein.
Das Manifest ist verankert seit Block 443710, 2026-12-02T22:23:23Z (Bestätigungen: 4308).
```

Ändert man danach eine Zahl in `zaehlerstaende.csv`, meldet die Prüfung die Abweichung und endet mit
Rückgabewert 1. `git checkout -- beispiel-uebergabe` stellt den verankerten Zustand wieder her.

Denselben Nachweis zeigt die Prüfseite
<https://verifile.it/#93ca3a7773ed2f551d71980a945bee63a85736ef3dcc282ca252e62d28df0de6>.

Die Dateien in `beispiel-uebergabe` dürfen in diesem Repo nicht geändert werden, sonst passt der Nachweis nicht
mehr. Darüber wacht der Test `tests/test_examples.py`.

## Eigene Mappe versiegeln

```
python beweismappe.py siegeln mein-ordner --probe            Probelauf, verankert nichts
python beweismappe.py siegeln mein-ordner --notiz "Angebot 2026-117, Fassung 3"
python beweismappe.py pruefen mein-ordner
```

`siegeln` schreibt `MANIFEST.sha256` (eine Zeile je Datei im Format von `sha256sum`) und verankert den
SHA-256 dieses Manifests. `pruefen` rechnet alle Dateien nach, meldet geänderte, fehlende und neue Dateien
und fragt den Nachweis ab. Rückgabewert 0 heißt: unverändert und verankert.

Die Notiz ist öffentlich und bleibt für immer in der Kette. Keine Namen, keine Geheimnisse. Über den MCP-Server
sind 10 Nachweise je Tag und IP-Adresse frei, ein zweites `siegeln` auf dieselbe Mappe kostet nichts.

Ohne dieses Programm lässt sich eine Mappe auch von Hand prüfen:

```
cd beispiel-uebergabe
sha256sum -c MANIFEST.sha256
sha256sum MANIFEST.sha256        den Wert auf https://verifile.it eingeben
```

## Ausbaustufe mit KI-Assistent

`assistent.py` gibt einem Claude-Modell ein lokales Werkzeug (Dateien nachrechnen) und die lesenden
Werkzeuge `check_proof` und `get_anchoring_quota` des MCP-Servers. `anchor_proof` bleibt bewusst draußen.
Es braucht zusätzlich `pip install "anthropic[mcp]>=2.10,<3"` und einen Anthropic-API-Schlüssel in
`ANTHROPIC_API_KEY`.

```
python assistent.py "Ist die Mappe beispiel-uebergabe noch unverändert, und seit wann ist sie verankert?"
```

## Stand der Prüfung

- `beweismappe.py`: Die Beispielmappe ist am 02.12.2026 mit diesem Programm echt verankert und geprüft worden.
  `tests/test_examples.py` lässt alle Wege gegen den Servercode dieses Repos mit einer Attrappe der Kette laufen
  (neu, wartend, bestätigt, schon verankert, verändert).
- `assistent.py`: lokales Werkzeug und die Umwandlung der MCP-Werkzeuge getestet mit anthropic 2.10.0. Der Aufruf
  des Modells selbst ist nicht gelaufen.

## Dateien

| Datei | Inhalt |
|---|---|
| `beweismappe.py` | Kern: Manifest, Fingerabdruck, Aufruf der MCP-Werkzeuge |
| `assistent.py` | Ausbaustufe: KI-Assistent mit lokalen und MCP-Werkzeugen |
| `beispiel-uebergabe/` | frei erfundene Wohnungsübergabe, echt verankert |
| `.gitattributes` | schützt die Beispielmappe vor umgewandelten Zeilenenden |
