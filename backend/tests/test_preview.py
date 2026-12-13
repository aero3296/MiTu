from fastapi.testclient import TestClient

from app.api.main import app


def test_export_preview_does_not_persist():
    payload = {
        "destination": "北京",
        "start_date": "2027-02-01",
        "end_date": "2027-02-02",
        "travelers": 2,
        "budget": 3000,
    }
    with TestClient(app) as client:
        gen_resp = client.post("/trip/generate", json=payload)
        assert gen_resp.status_code == 200
        itinerary = gen_resp.json()
        trip_id = itinerary["trip_id"]

        md_resp = client.post("/export/preview/markdown", json=itinerary)
        assert md_resp.status_code == 200 and "#" in md_resp.text and "北京" in md_resp.text

        pdf_resp = client.post("/export/preview/pdf", json=itinerary)
        assert pdf_resp.status_code == 200 and pdf_resp.content.startswith(b"%PDF-")
        assert client.get(f"/trip/{trip_id}").status_code == 404

        save_resp = client.post("/trip/save", json={"trip_id": trip_id, "itinerary": itinerary})
        assert save_resp.status_code in (200, 201)
        original_summary = itinerary["summary"]

        modified = {**itinerary, "summary": f"{original_summary or ''} (preview)"}
        assert client.post("/export/preview/markdown", json=modified).status_code == 200
        mod_pdf = client.post("/export/preview/pdf", json=modified)
        assert mod_pdf.status_code == 200 and mod_pdf.content.startswith(b"%PDF-")

        fetched = client.get(f"/trip/{trip_id}")
        assert fetched.status_code == 200 and fetched.json()["itinerary"]["summary"] == original_summary
