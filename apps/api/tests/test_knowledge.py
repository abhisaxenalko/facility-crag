import time

from fastapi.testclient import TestClient

from facility_api.ingestion.chunker import TARGET_CHARS, chunk_document
from facility_api.ingestion.parsers import ParsedDocument, ParsedPage, parse_text
from tests.conftest import CONTOSO


def test_upload_flow_ingests_and_becomes_searchable(client: TestClient) -> None:
    r = client.post(
        "/api/knowledge/upload-batches",
        headers=CONTOSO,
        json={
            "files": [
                {
                    "clientFileId": "f1",
                    "fileName": "manuals/vrf-faults.csv",
                    "contentType": "text/csv",
                    "sizeBytes": 80,
                }
            ],
            "assetTypes": ["hvac_vrf"],
            "siteIds": ["hq"],
        },
    )
    assert r.status_code == 200, r.text
    [target] = r.json()
    assert target["clientFileId"] == "f1"

    csv = b"code,meaning,action\nU4,communication error,check transmission wiring between indoor and outdoor units\n"
    assert client.put(target["uploadUrl"], content=csv).status_code == 201
    assert (
        client.post(f"/api/knowledge/documents/{target['documentId']}/complete", headers=CONTOSO).status_code
        == 202
    )

    for _ in range(50):
        docs = client.get("/api/knowledge/documents", headers=CONTOSO).json()["items"]
        if docs[0]["status"] in ("ready", "failed"):
            break
        time.sleep(0.05)
    assert docs[0]["status"] == "ready" and docs[0]["chunkCount"] == 1
    assert "tenantId" not in docs[0] and "blobPath" not in docs[0]


def test_rejects_unsupported_type_and_unknown_site(client: TestClient) -> None:
    f = {
        "clientFileId": "x",
        "fileName": "setup.exe",
        "contentType": "application/octet-stream",
        "sizeBytes": 10,
    }
    assert (
        client.post("/api/knowledge/upload-batches", headers=CONTOSO, json={"files": [f]}).status_code == 400
    )
    f["fileName"] = "a.pdf"
    bad_site = {"files": [f], "siteIds": ["mall1"]}  # Fabrikam's site
    assert client.post("/api/knowledge/upload-batches", headers=CONTOSO, json=bad_site).status_code == 400


def test_complete_unknown_document_is_404(client: TestClient) -> None:
    assert client.post("/api/knowledge/documents/nope/complete", headers=CONTOSO).status_code == 404


def test_chunker_keeps_table_header_when_splitting() -> None:
    rows = "\n".join(f"| E{i} | fault {i} | {'check wiring ' * 10} |" for i in range(200))
    md = "# Fault codes\n\n| Code | Meaning | Action |\n|---|---|---|\n" + rows
    chunks = chunk_document(ParsedDocument([ParsedPage(1, md)], "spreadsheet"), "faults.xlsx")
    assert len(chunks) > 1
    assert all("| Code | Meaning | Action |" in c.text for c in chunks)
    assert all(c.heading == "faults.xlsx > Fault codes" for c in chunks)
    assert all(len(c.text) <= TARGET_CHARS * 1.2 for c in chunks)


def test_csv_parsed_as_table() -> None:
    doc = parse_text("x.csv", b"a,b\n1,2\n")
    assert doc.pages[0].markdown.startswith("| a | b |")
