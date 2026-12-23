"""The whole program through its web interface, as the browser uses it."""
import io
import time

import pytest
from fastapi.testclient import TestClient
from make_samples import CONTRACT, text_pdf
from openpyxl import load_workbook

from docassistant import settings, store, web

SAFE = {"X-App": "docassistant"}


def client(folder):
    return TestClient(web.create_app(folder), base_url="http://127.0.0.1:8620", headers=SAFE)


@pytest.fixture(autouse=True)
def private_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "ENV_FILE", tmp_path / ".env")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


@pytest.fixture
def app(tmp_path):
    with client(tmp_path / "data") as c:
        yield c


def add(app, name, data):
    reply = app.post("/api/documents", files={"files": (name, data)})
    assert reply.status_code == 200, reply.text
    return reply.json()[0]["id"]


def wait(app):
    for _ in range(300):
        documents = app.get("/api/state").json()["documents"]
        if all(d["state"] in ("done", "failed") for d in documents):
            return {d["name"]: d for d in documents}
        time.sleep(0.1)
    raise AssertionError("still reading")


def test_upload_correct_confirm_export(app, invoice):
    id_ = add(app, "Rechnung Ä.pdf", invoice[0])
    assert wait(app)["Rechnung Ä.pdf"]["status"] == "accepted"
    assert app.get(f"/api/documents/{id_}/pages/1").content[:2] == b"\xff\xd8"
    assert app.get(f"/api/documents/{id_}/pages/2").status_code == 404
    changed = app.patch(f"/api/documents/{id_}", json={"values": {"total": "1.00"}}).json()
    assert changed["status"] == "review" and changed["fields"][-1]["corrected"]
    assert app.post(f"/api/documents/{id_}/confirm", json={"on": True}).json()["status"] == "accepted"
    assert app.patch(f"/api/documents/{id_}", json={"values": {"total": invoice[1]["total"]}}).json()["status"] == "accepted"
    book = load_workbook(io.BytesIO(app.get("/api/export/xlsx").content))
    assert str(book["Invoices"]["J2"].value) == str(float(invoice[1]["total"]))
    assert app.get("/api/export/csv").status_code == app.get("/api/export/json").status_code == 200
    assert app.get("/api/export/exe").status_code == 404


@pytest.mark.parametrize("values", [{"total": "abc"}, {"total": "12 apples"}, {"invoice_date": "03/04/2026"}, {"invoice_date": "31.02.2026"}, {"status": "accepted"}])
def test_wrong_corrections_change_nothing(values, app, invoice):
    id_ = add(app, "a.pdf", invoice[0])
    wait(app)
    before = app.get(f"/api/documents/{id_}").json()
    assert app.patch(f"/api/documents/{id_}", json={"values": values | {"supplier": "Changed"}}).status_code == 422
    assert app.get(f"/api/documents/{id_}").json() == before


def test_everything_is_still_there_after_a_restart(tmp_path, invoice):
    with client(tmp_path / "data") as app:
        id_ = add(app, "a.pdf", invoice[0])
        add(app, "contract.pdf", text_pdf(CONTRACT))
        wait(app)
        app.patch(f"/api/documents/{id_}", json={"values": {"supplier": "Neuer Name GmbH"}})
        app.post("/api/chat", json={"question": "Are pets allowed?"})
        before = app.get(f"/api/documents/{id_}").json()
    with client(tmp_path / "data") as app:
        assert app.get(f"/api/documents/{id_}").json() == before
        assert before["fields"][0]["value"] == "Neuer Name GmbH"
        assert app.get("/api/chat").json()[0]["reply"]["sources"][0]["page"] == 2
        assert app.get(f"/api/documents/{id_}/pages/1").status_code == 200


def test_reading_goes_on_after_a_crash(tmp_path, invoice, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(store.Store, "_start", lambda self, entry: None)  # the program stops before it reads
        with client(tmp_path / "data") as app:
            add(app, "a.pdf", invoice[0])
    with client(tmp_path / "data") as app:
        assert wait(app)["a.pdf"]["status"] == "accepted"


def test_bad_file_does_not_stop_the_others(app, invoice):
    add(app, "bad.pdf", b"%PDF-broken")
    add(app, "good.pdf", invoice[0])
    add(app, "good.pdf", invoice[0])
    documents = wait(app)
    assert documents["bad.pdf"]["state"] == "failed" and "damaged" in documents["bad.pdf"]["error"]
    assert documents["good.pdf"]["status"] == "accepted" and documents["good (2).pdf"]["status"] == "review"  # duplicate


def test_many_uploads_at_once(app, invoice):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: add(app, "same.pdf", invoice[0]), range(24)))
    documents = wait(app)
    assert len(documents) == 24 and all(d["state"] == "done" for d in documents.values())


def test_remove(app, invoice, tmp_path):
    id_ = add(app, "a.pdf", invoice[0])
    wait(app)
    assert app.delete(f"/api/documents/{id_}").status_code == 200
    assert app.get(f"/api/documents/{id_}").status_code == 404 and not list((tmp_path / "data" / "files").iterdir())


def test_dangerous_file_name_and_size(app, monkeypatch, tmp_path):
    add(app, "..\\..\\evil<script>.pdf", b"x")
    assert list(wait(app)) == ["evil_script_.pdf"] and not list(tmp_path.glob("**/evil*"))
    monkeypatch.setattr(settings, "MAX_FILE_MB", 0)
    assert app.post("/api/documents", files={"files": ("a.pdf", b"xx")}).status_code == 413


def test_other_websites_are_locked_out(app):
    assert app.get("/api/state", headers={"Host": "evil.example"}).status_code == 403
    assert app.post("/api/ai", json={"on": False}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert app.post("/api/ai", json={"on": False}, headers={"X-App": ""}).status_code == 403
    assert app.post("/api/ai", json={"on": False}, headers={"Origin": "http://127.0.0.1:8620"}).status_code == 200
    assert "default-src 'self'" in app.get("/").headers["content-security-policy"]


@pytest.mark.parametrize("path", ["/.env", "/static/../../.env", "/static/%2e%2e/%2e%2e/.env", "/data/documents.db"])
def test_private_files_are_not_served(path, app):
    assert app.get(path).status_code == 404


def test_key_is_saved_but_never_sent_back(app):
    assert app.post("/api/key", json={"key": "short"}).status_code == 422
    assert app.post("/api/key", json={"key": "abc\nOTHER=1 long enough"}).status_code == 422
    assert app.post("/api/key", json={"key": "test-key-1234567890"}).status_code == 200
    state = app.get("/api/state")
    assert state.json()["ai"] is True and "test-key" not in state.text
    app.post("/api/ai", json={"on": False})
    assert app.get("/api/state").json()["ai"] is False


def test_ai_and_conversation(app, invoice, fake_ai, monkeypatch):
    ai = fake_ai({"found": True, "answer": "It costs {result}", "quotes": [{"document": "a.pdf", "page": 1, "text": invoice[1]["supplier"]}],
                  "calculation": {"operation": "sum", "values": ["5.00"]}})
    id_ = add(app, "a.pdf", invoice[0])
    wait(app)
    monkeypatch.setattr(store.Store, "provider", lambda self: ai)
    ai.answer = {"found": True, "answer": "From them.", "quotes": [{"document": "a.pdf", "page": 1, "text": invoice[1]["supplier"]}]}
    reply = app.post("/api/chat", json={"question": "Who sent it?", "documents": [id_]}).json()
    assert reply["sources"][0]["id"] == id_
    app.post("/api/chat", json={"question": "And now?"})
    assert "Who sent it?" in ai.calls[1][1]
    from docassistant.ai import AiError
    ai.answer = AiError("The AI limit is used up")
    failed = app.post("/api/chat", json={"question": "Again?"})
    assert failed.status_code == 502 and "limit" in failed.json()["detail"] and len(app.get("/api/chat").json()) == 2
    app.delete("/api/chat")
    assert app.get("/api/chat").json() == []


def test_layouts(app, invoice):
    add(app, "a.pdf", invoice[0])
    wait(app)
    assert app.put("/api/layouts/Client A", json={"columns": ["total", "supplier"], "names": {"total": "Betrag"}}).status_code == 200
    assert app.put("/api/layouts/x", json={"columns": ["password"]}).status_code == 422
    book = load_workbook(io.BytesIO(app.get("/api/export/xlsx", params={"layout": "Client A"}).content))
    assert [c.value for c in book["Invoices"][1]] == ["Betrag", "Supplier"]


def test_questions_need_a_document(app):
    assert app.post("/api/chat", json={"question": "Hello?"}).status_code == 409
    assert app.post("/api/chat", json={"question": ""}).status_code == 422


# --- online use

PASSWORD = "correct horse battery"


def online(folder, password=PASSWORD):
    return TestClient(web.create_app(folder, "docs.example.com", password), base_url="https://docs.example.com", headers=SAFE)


def test_online_needs_a_long_password(tmp_path):
    with pytest.raises(ValueError):
        web.create_app(tmp_path, "docs.example.com", "short")


def test_online_shows_nothing_before_sign_in(tmp_path):
    with online(tmp_path) as c:
        assert c.get("/").status_code == 200
        for method, path in [("GET", "/api/state"), ("GET", "/api/chat"), ("GET", "/api/export/xlsx"), ("GET", "/api/documents/x/pages/1"),
                             ("POST", "/api/key"), ("POST", "/api/documents"), ("DELETE", "/api/documents/x"), ("PUT", "/api/layouts/x")]:
            assert c.request(method, path).status_code == 401, path
        assert c.get("/api/state", headers={"Host": "other.example.com"}).status_code == 403
        for cookie in ("", "9999999999.", "9999999999.abc", "²." + "a" * 64, "x.y"):
            assert c.get("/api/state", headers={"Cookie": f"{web.COOKIE}={cookie}".encode()}).status_code == 401


def test_online_sign_in_and_out(tmp_path):
    with online(tmp_path) as c:
        assert c.post("/api/login", json={"password": "wrong"}).status_code == 403
        reply = c.post("/api/login", json={"password": PASSWORD})
        assert reply.status_code == 200
        for part in ("Secure", "HttpOnly", "SameSite=strict", "Path=/"):
            assert part in reply.headers["set-cookie"]
        assert c.get("/api/state").json()["online"] is True
        session = c.cookies[web.COOKIE]
        assert c.post("/api/logout").status_code == 200
        assert c.get("/api/state").status_code == 401
    with online(tmp_path, "a new long password") as c:  # a new password ends old sessions
        assert c.get("/api/state", headers={"Cookie": f"{web.COOKIE}={session}"}).status_code == 401


def test_online_session_expires(tmp_path, monkeypatch):
    with online(tmp_path) as c:
        monkeypatch.setattr(web, "STAY", -10)
        session = c.post("/api/login", json={"password": PASSWORD}).headers["set-cookie"].split("=", 1)[1].split(";")[0]
        assert c.get("/api/state", headers={"Cookie": f"{web.COOKIE}={session}"}).status_code == 401


def test_online_stops_guessing(tmp_path):
    with online(tmp_path) as c:
        for _ in range(web.MAX_WRONG):
            c.post("/api/login", json={"password": "wrong"})
        assert c.post("/api/login", json={"password": PASSWORD}).status_code == 429


def test_on_this_computer_no_password_is_needed(app):
    assert app.get("/api/state").json()["online"] is False
    assert app.post("/api/login", json={"password": "x"}).status_code == 404


def test_new_file_kinds_samples_and_single_download(app):
    assert app.post("/api/samples").status_code == 200
    found = wait(app)
    table, word, pdf = (found[f"Sample {n}"] for n in ("sales_2026.xlsx", "service_agreement.docx", "invoice_04.pdf"))
    assert (table["kind"], word["kind"], pdf["kind"]) == ("table", "text", "pdf")
    assert app.get(f"/api/documents/{table['id']}/pages/1").status_code == 404  # no page picture
    assert app.get(f"/api/documents/{table['id']}").json()["text"][1]["tables"][0][0][0] == "Date"
    one = load_workbook(io.BytesIO(app.get(f"/api/export/xlsx?document={pdf['id']}").content))
    assert one["Invoices"].max_row == 2
    file = app.get(f"/api/documents/{pdf['id']}/file")
    assert file.content[:4] == b"%PDF" and file.headers["content-disposition"].startswith("attachment")
