"""Beweismappe: einen Ordner mit einem einzigen Nachweis in der Doichain versiegeln und später prüfen.

Beispielprojekt zum Verifile-Handbuch. Die Anwendung spricht den MCP-Server https://verifile.it/mcp
direkt an, ohne Konto und ohne Schlüssel. Kein Dateiinhalt verlässt den Rechner, nur ein SHA-256.

    python beweismappe.py siegeln <ordner> [--notiz TEXT] [--probe]
    python beweismappe.py pruefen <ordner>
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path

from mcp import Client

MCP_URL = os.environ.get("VERIFILE_MCP_URL", "https://verifile.it/mcp")
MANIFEST = "MANIFEST.sha256"
SIEGEL = "SIEGEL.json"


# ---------------------------------------------------------------- lokal: Dateien und Manifest

def datei_hash(pfad: Path) -> str:
    digest = hashlib.sha256()
    with pfad.open("rb") as datei:
        for block in iter(lambda: datei.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest_text(ordner: Path) -> str:
    """Eine Zeile je Datei im Format von sha256sum, nach Pfad sortiert.
    Manifest und Siegel selbst zählen nicht mit."""
    dateien = [p for p in ordner.rglob("*") if p.is_file() and p.name not in (MANIFEST, SIEGEL)]
    zeilen = sorted((p.relative_to(ordner).as_posix(), datei_hash(p)) for p in dateien)
    return "".join(f"{digest}  {pfad}\n" for pfad, digest in zeilen)


def eintraege(text: str) -> dict[str, str]:
    return {pfad: digest for digest, pfad in (zeile.split("  ", 1) for zeile in text.splitlines())}


def abweichungen(ordner: Path) -> list[str]:
    """Rechnet alle Dateien nach und vergleicht sie mit dem gespeicherten Manifest."""
    soll = eintraege((ordner / MANIFEST).read_text(encoding="utf-8"))
    ist = eintraege(manifest_text(ordner))
    meldungen = [f"geändert: {p}" for p in soll if p in ist and ist[p] != soll[p]]
    meldungen += [f"fehlt: {p}" for p in soll if p not in ist]
    meldungen += [f"neu: {p}" for p in ist if p not in soll]
    return meldungen


def fingerabdruck(ordner: Path) -> str:
    """SHA-256 des gespeicherten Manifests. Dieser eine Wert steht für die ganze Mappe."""
    return hashlib.sha256((ordner / MANIFEST).read_bytes()).hexdigest()


# ---------------------------------------------------------------- Verifile über MCP

async def werkzeug(name: str, **argumente) -> dict:
    """Verbindet sich mit dem MCP-Server, ruft ein Werkzeug auf und liefert das strukturierte Ergebnis."""
    try:
        async with Client(MCP_URL) as client:
            ergebnis = await client.call_tool(name, argumente)
    except Exception:  # kein Netz, Server nicht erreichbar, Zeitüberschreitung
        raise SystemExit(f"Der MCP-Server {MCP_URL} ist gerade nicht erreichbar.") from None
    if ergebnis.is_error:
        raise SystemExit(f"Verifile meldet: {ergebnis.content[0].text}")
    return ergebnis.structured_content


async def siegeln(ordner: Path, notiz: str | None, probe: bool) -> int:
    text = manifest_text(ordner)
    if not text:
        raise SystemExit("Der Ordner enthält keine Dateien.")
    ziel = ordner / MANIFEST
    if ziel.exists() and ziel.read_text(encoding="utf-8") != text:
        raise SystemExit(
            f"Die Mappe ist schon versiegelt und wurde seitdem verändert. {MANIFEST} bleibt unangetastet,\n"
            "denn ohne dieses Manifest lässt sich der alte Nachweis nicht mehr führen.\n"
            "Für einen neuen Stand die Mappe kopieren und in der Kopie Manifest und Siegel löschen."
        )
    ziel.write_bytes(text.encode("utf-8"))
    digest = fingerabdruck(ordner)
    print(f"{len(text.splitlines())} Dateien erfasst. Fingerabdruck der Mappe: {digest}")

    kontingent = await werkzeug("get_anchoring_quota")
    print(f"Heute noch frei: {kontingent.get('remaining_for_this_ip', 'unbegrenzt')} Nachweise")
    if probe:
        print("Probelauf, es wurde nichts verankert.")
        return 0
    argumente = {"sha256": digest}
    if notiz:
        argumente["note"] = notiz
    nachweis = await werkzeug("anchor_proof", **argumente)

    if nachweis.get("already_anchored"):
        print(f"Diese Mappe ist schon verankert (Status {nachweis['status']}). Es entsteht kein zweiter Eintrag.")
    else:
        print(f"Verankert mit Transaktion {nachweis['txid']}.")
        print("Endgültig ist der Nachweis mit dem nächsten Block, meist binnen zehn Minuten.")
    (ordner / SIEGEL).write_text(json.dumps(nachweis, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Prüfseite für jeden: {nachweis['verify_url']}")
    return 0


async def pruefen(ordner: Path) -> int:
    if not (ordner / MANIFEST).exists():
        raise SystemExit(f"Kein {MANIFEST} gefunden. Diese Mappe wurde noch nicht versiegelt.")
    meldungen = abweichungen(ordner)
    if meldungen:
        print("Die Mappe weicht vom Manifest ab:")
        for meldung in meldungen:
            print(f"  {meldung}")
    else:
        print("Alle Dateien stimmen mit dem Manifest überein.")

    nachweis = await werkzeug("check_proof", sha256=fingerabdruck(ordner))
    status = nachweis["status"]
    if status in ("confirmed", "expired"):
        print(f"Das Manifest ist verankert seit Block {nachweis['block_height']}, {nachweis['block_time_utc']}"
              f" (Bestätigungen: {nachweis['confirmations']}).")
    elif status == "pending":
        print("Das Manifest ist eingereicht und wartet auf den nächsten Block.")
    else:
        print("Für dieses Manifest gibt es keinen Eintrag in der Doichain.")
    return 0 if not meldungen and status in ("confirmed", "expired") else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Einen Ordner mit einem Nachweis in der Doichain versiegeln und prüfen.")
    befehle = parser.add_subparsers(dest="befehl", required=True)
    p_siegeln = befehle.add_parser("siegeln", help="Manifest schreiben und seinen Fingerabdruck verankern")
    p_siegeln.add_argument("ordner", type=Path)
    p_siegeln.add_argument("--notiz", help="öffentliche Notiz, höchstens 160 Zeichen, steht für immer in der Kette")
    p_siegeln.add_argument("--probe", action="store_true", help="alles vorbereiten, aber nichts verankern")
    p_pruefen = befehle.add_parser("pruefen", help="Dateien nachrechnen und den Nachweis abfragen")
    p_pruefen.add_argument("ordner", type=Path)
    args = parser.parse_args()
    if not args.ordner.is_dir():
        parser.error(f"{args.ordner} ist kein Ordner")
    if args.befehl == "siegeln":
        if args.notiz and len(args.notiz) > 160:
            parser.error("Die Notiz darf höchstens 160 Zeichen lang sein")
        return asyncio.run(siegeln(args.ordner, args.notiz, args.probe))
    return asyncio.run(pruefen(args.ordner))


if __name__ == "__main__":
    sys.exit(main())
