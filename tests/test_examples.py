"""Offline tests for the sample application in examples/beweismappe.

Its sample folder is anchored on the Doichain for real, so the files must stay byte-identical. The other tests
run the application against the server of this repository in process, with a stand-in for the Doichain REST API.
"""

import asyncio
import importlib.util
import json
import shutil
from pathlib import Path

import httpx
import pytest
from mcp import Client

from doichain_mcp import server

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "beweismappe"
SAMPLE = EXAMPLE / "beispiel-uebergabe"
ANCHORED = "93ca3a7773ed2f551d71980a945bee63a85736ef3dcc282ca252e62d28df0de6"  # block 443710, 2026-12-02T22:23:23Z
TXID = "e" * 64


def json_response(status: int, payload: dict) -> httpx.Response:
    return httpx.Response(status, content=json.dumps(payload).encode(), headers={"content-type": "application/json"})


class FakeChain:
    """Stand-in for the proof-of-existence calls of the Doichain REST API. A new proof is pending until confirm()."""

    def __init__(self) -> None:
        self.proofs: dict[str, dict] = {}
        self.created = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/poe/quota":
            return json_response(200, {"unlimited": False, "day_utc": "2026-12-02", "per_ip_day": 10, "per_day": 200, "remaining_ip": 10 - self.created, "remaining_total": 200 - self.created})
        if path == "/v1/poe" and request.method == "POST":
            body = json.loads(request.content)
            digest = body["hash"]
            if digest in self.proofs:
                return json_response(409, {"error": {"type": "http", "code": 409, "message": "Nachweis existiert bereits"}})
            self.created += 1
            value = json.dumps({"v": 1, "alg": "sha256", "hash": digest, **({"note": body["note"]} if body.get("note") else {})})
            self.proofs[digest] = {"hash": digest, "status": "pending", "exists": True, "pending": True, "txid": TXID, "value": value}
            return json_response(201, {"txid": TXID, "status": "pending", "value": value, "explorer": f"https://explorer.test/tx/{TXID}", "quota": {"remaining_ip": 10 - self.created}})
        if path.startswith("/v1/poe/"):
            digest = path.rsplit("/", 1)[1]
            return json_response(200, self.proofs.get(digest) or {"hash": digest, "status": "unknown", "exists": False, "pending": False})
        return json_response(404, {"error": {"type": "http", "code": 404, "message": "not found"}})

    def confirm(self, digest: str) -> None:
        value = self.proofs[digest]["value"]
        first = {"txid": TXID, "height": 443710, "block_time_iso": "2026-12-02T22:23:23Z", "confirmations": 1, "explorer_tx": f"https://explorer.test/tx/{TXID}", "value": value, "owner_address": "N1"}
        self.proofs[digest] = {
            "hash": digest, "status": "confirmed", "exists": True, "pending": False, "txid": TXID, "height": 443710, "block_time_iso": "2026-12-02T22:23:23Z",
            "confirmations": 1, "owner_address": "N1", "expires_in": 36000, "expired": False, "value": value, "explorer_tx": first["explorer_tx"],
            "first_anchored": first, "reregistered_after_expiry": False, "current_registration_start": None,
        }


def load_example():
    spec = importlib.util.spec_from_file_location("beweismappe_example", EXAMPLE / "beweismappe.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def example(monkeypatch):
    """The sample application, wired to the server of this repository in process instead of the network."""
    chain = FakeChain()
    monkeypatch.setattr(server, "_client", httpx.AsyncClient(base_url="http://api.test", transport=httpx.MockTransport(chain)))
    monkeypatch.setattr(server, "POE_KEY", "test-public-poe-key-0123456789")
    monkeypatch.setattr(server, "ACCEPT_BEARER", False)
    server._cache.clear()
    module = load_example()
    monkeypatch.setattr(module, "Client", lambda url: Client(server.mcp))
    module.chain = chain
    return module


@pytest.fixture
def folder(tmp_path):
    copy = tmp_path / "mappe"
    shutil.copytree(SAMPLE, copy)
    (copy / "MANIFEST.sha256").unlink()
    return copy


def test_sample_folder_matches_its_anchored_manifest():
    module = load_example()
    assert module.abweichungen(SAMPLE) == []
    assert module.fingerabdruck(SAMPLE) == ANCHORED
    assert module.manifest_text(SAMPLE) == (SAMPLE / "MANIFEST.sha256").read_text(encoding="utf-8")


def test_dry_run_writes_the_manifest_but_anchors_nothing(example, folder, capsys):
    assert asyncio.run(example.siegeln(folder, None, True)) == 0
    assert example.fingerabdruck(folder) == ANCHORED
    assert example.chain.created == 0
    assert "Probelauf" in capsys.readouterr().out


def test_seal_then_pending_then_confirmed(example, folder, capsys):
    assert asyncio.run(example.siegeln(folder, "Testnotiz", False)) == 0
    receipt = json.loads((folder / "SIEGEL.json").read_text(encoding="utf-8"))
    assert receipt["status"] == "pending" and receipt["txid"] == TXID and receipt["public_record"]["note"] == "Testnotiz"

    assert asyncio.run(example.pruefen(folder)) == 1  # unchanged, but not in a block yet
    assert "wartet auf den nächsten Block" in capsys.readouterr().out

    example.chain.confirm(ANCHORED)
    assert asyncio.run(example.pruefen(folder)) == 0
    assert "verankert seit Block 443710, 2026-12-02T22:23:23Z (Bestätigungen: 1)" in capsys.readouterr().out


def test_sealing_twice_returns_the_existing_proof(example, folder, capsys):
    asyncio.run(example.siegeln(folder, None, False))
    example.chain.confirm(ANCHORED)
    assert asyncio.run(example.siegeln(folder, None, False)) == 0
    assert example.chain.created == 1
    assert "schon verankert (Status confirmed)" in capsys.readouterr().out
    assert json.loads((folder / "SIEGEL.json").read_text(encoding="utf-8"))["already_anchored"] is True


def test_changes_are_reported_and_a_changed_folder_is_not_sealed_again(example, folder, capsys):
    asyncio.run(example.siegeln(folder, None, False))
    example.chain.confirm(ANCHORED)
    (folder / "zaehlerstaende.csv").write_text("zaehler,stand\nStrom,1\n", encoding="utf-8")
    (folder / "fotos" / "bad.png").unlink()
    (folder / "nachtrag.txt").write_text("später dazugelegt\n", encoding="utf-8")

    assert example.abweichungen(folder) == ["geändert: zaehlerstaende.csv", "fehlt: fotos/bad.png", "neu: nachtrag.txt"]
    assert asyncio.run(example.pruefen(folder)) == 1
    assert "weicht vom Manifest ab" in capsys.readouterr().out

    with pytest.raises(SystemExit, match="schon versiegelt"):
        asyncio.run(example.siegeln(folder, None, False))
    assert example.chain.created == 1


def test_a_changed_manifest_has_no_proof(example, folder, capsys):
    asyncio.run(example.siegeln(folder, None, False))
    example.chain.confirm(ANCHORED)
    manifest = folder / "MANIFEST.sha256"
    manifest.write_bytes(manifest.read_bytes().replace(b"protokoll.txt", b"protokoll-neu.txt"))
    assert asyncio.run(example.pruefen(folder)) == 1
    assert "keinen Eintrag in der Doichain" in capsys.readouterr().out
