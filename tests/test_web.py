"""The whole program through its web interface, as the browser uses it."""
import io
import time

import pytest
from docx import Document as Word
from fastapi.testclient import TestClient
from make_samples import CONTRACT, text_pdf
from openpyxl import load_workbook

from docassistant import settings, store, web

SAFE = {"X-App": "docassistant"}


def client(folder):
    return TestClient(web.create_app(folder), base_url="http://127.0.0.1:8620", headers=SAFE)


def begin(c):
    """Headers of a new visitor."""
    return {"X-Workspace": c.post("/api/workspace").json()["workspace"]}


@pytest.fixture(autouse=True)
def private_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "ENV_FILE", tmp_path / ".env")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


@pytest.fixture
def app(tmp_path):
    with client(tmp_path / "data") as c:
        c.headers.update(begin(c))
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


def test_visitors_do_not_see_each_other(tmp_path, invoice):
    with client(tmp_path) as c:
        a, b = begin(c), begin(c)
        id_ = c.post("/api/documents", files={"files": ("a.pdf", invoice[0])}, headers=a).json()[0]["id"]
        for _ in range(300):
            if c.get("/api/state", headers=a).json()["documents"][0]["state"] == "done":
                break
            time.sleep(0.1)
        c.post("/api/chat", json={"question": "Total?"}, headers=a)
        assert c.get("/api/state", headers=b).json()["documents"] == [] and c.get("/api/chat", headers=b).json() == []
        for method, path in [("GET", ""), ("GET", "/pages/1"), ("GET", "/file"), ("DELETE", ""), ("POST", "/read")]:
            assert c.request(method, f"/api/documents/{id_}{path}", headers=b).status_code == 404
        assert c.get(f"/api/export/xlsx?document={id_}", headers=b).status_code == 409
        c.post("/api/ai", json={"on": False}, headers=b)
        assert c.app.state.workspaces.open[a["X-Workspace"]].store.use_ai
        for wrong in ({}, {"X-Workspace": "guess"}):
            assert c.get("/api/state", headers=wrong).status_code == 410


def test_closing_or_refreshing_deletes_at_once(tmp_path):
    with client(tmp_path) as c:
        a, b = begin(c), begin(c)
        for h in (a, b):
            c.post("/api/documents", files={"files": ("a.txt", b"text of a file")}, headers=h)
        c.post("/api/leave", headers=a)
        assert c.get("/api/state", headers=a).status_code == 410
        assert len(c.get("/api/state", headers=b).json()["documents"]) == 1 and len(list(tmp_path.iterdir())) == 1  # the other visitor keeps the own files


def test_unused_and_deleted_workspaces(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(store.time, "monotonic", lambda: clock[0])
    with client(tmp_path) as c:
        spaces, a, b = c.app.state.workspaces, begin(c), begin(c)
        for h in (a, b):
            c.get("/api/state", headers=h)
        c.delete("/api/workspace", headers=a)
        assert c.get("/api/state", headers=a).status_code == 410 and c.get("/api/state", headers=b).status_code == 200
        for _ in range(4):  # an open page keeps its documents, but not for ever
            assert c.post("/api/alive", headers=b).json()["open"]
            clock[0] += spaces.SILENT - 1
            spaces.sweep()
            assert spaces.open
        c.post("/api/alive", headers=b)
        clock[0] += 5
        spaces.sweep()
        assert not spaces.open and not list(tmp_path.iterdir())


def test_crashed_browser(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(store.time, "monotonic", lambda: clock[0])
    with client(tmp_path) as c:
        spaces, a = c.app.state.workspaces, begin(c)
        c.get("/api/state", headers=a)
        clock[0] += spaces.SILENT + 1
        spaces.sweep()
        assert not spaces.open and not list(tmp_path.iterdir())


def test_leaving_while_reading(tmp_path, picture):
    with client(tmp_path) as c:
        a = begin(c)
        c.post("/api/documents", files=[("files", (f"{i}.png", saved(picture))) for i in range(3)], headers=a)
        time.sleep(0.5)
        c.delete("/api/workspace", headers=a)
        b = begin(c)  # the next visitor is not blocked
        c.headers.update(b)
        add(c, "a.txt", b"Total: EUR 5.00")
        assert wait(c)["a.txt"]["state"] == "done"


def test_nothing_is_left_after_closing_the_program(tmp_path, invoice):
    folder = tmp_path / "open"
    (folder / "left over").mkdir(parents=True)
    with client(folder) as c:
        assert not list(folder.iterdir())
        c.headers.update(begin(c))
        add(c, "a.pdf", invoice[0])
        assert list(folder.glob("*/*"))
    assert not folder.exists()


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
    assert app.get(f"/api/documents/{id_}").status_code == 404 and not list((tmp_path / "data").glob("*/*"))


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
    app.post("/api/chat", json={"question": "And here?", "documents": [id_]})
    assert "Who sent it?" in ai.calls[1][1]
    app.delete("/api/chat")
    app.post("/api/chat", json={"question": "Who sent it?", "documents": [id_]})
    app.post("/api/chat", json={"question": "And now?"})
    from docassistant.ai import AiError
    ai.answer = AiError("The AI limit is used up")
    failed = app.post("/api/chat", json={"question": "Again?"})
    assert failed.json()["failed"] and "limit" in failed.json()["warning"] and len(app.get("/api/chat").json()) == 3  # there is always an answer
    app.delete(f'/api/chat/{app.get("/api/chat").json()[-1]["id"]}')
    assert [len(app.get(f"/api/chat?document={d}").json()) for d in (id_, "other", "")] == [1, 0, 2]
    app.delete(f"/api/chat?document={id_}")
    assert [t["question"] for t in app.get("/api/chat").json()] == ["And now?"]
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


def saved(image):
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def online(folder, password=PASSWORD):
    return TestClient(web.create_app(folder, "docs.example.com", password), base_url="https://docs.example.com", headers=SAFE)


def test_online_password_must_be_long(tmp_path):
    with pytest.raises(ValueError):
        web.create_app(tmp_path, "docs.example.com", "short")


def test_online_shows_nothing_before_sign_in(tmp_path):
    with online(tmp_path) as c:
        assert c.get("/").status_code == 200
        for method, path in [("GET", "/api/state"), ("GET", "/api/chat"), ("GET", "/api/export/xlsx"), ("GET", "/api/documents/x/pages/1"),
                             ("POST", "/api/key"), ("POST", "/api/workspace"), ("POST", "/api/leave"), ("POST", "/api/documents"), ("DELETE", "/api/documents/x"), ("PUT", "/api/layouts/x")]:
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
        c.headers.update(begin(c))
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


def test_open_to_visitors_with_limits(tmp_path, monkeypatch, fake_ai):
    from docassistant import ai
    monkeypatch.setenv("GEMINI_API_KEY", "owner-key-1234567890")
    monkeypatch.setenv("AI_PER_VISIT", "3")
    monkeypatch.setenv("AI_PER_DAY", "4")
    monkeypatch.setattr(ai, "connect", lambda: fake_ai({"found": False, "answer": "No", "document_type": "other", "summary": "A total.", "details": []}))
    monkeypatch.setattr(settings, "ONLINE_FILES", 2)
    monkeypatch.setattr(settings, "ONLINE_FILE_MB", 1)
    with online(tmp_path, "") as c:
        a, b = begin(c), begin(c)
        c.headers.update(a)
        assert c.post("/api/key", json={"key": "visitor-key-123456"}).status_code == 403 and not settings.ENV_FILE.exists()
        assert c.post("/api/documents", files={"files": ("big.txt", b"x" * 1_100_000)}).status_code == 413
        assert c.post("/api/documents", files={"files": ("big.txt", b"x" * 3_000_000)}).status_code == 413
        used = c.app.state.workspaces.open[a["X-Workspace"]].store
        used.ai_used = 2
        c.app.state.workspaces.budget.used = 2
        add(c, "a.txt", b"Total: EUR 5.00")  # the third request, its answer cannot be used
        wait(c)
        reply = c.post("/api/chat", json={"question": "Total?"})
        assert reply.json()["failed"] and "one visit" in reply.json()["warning"]
        c.headers.update(b)
        add(c, "b.txt", b"Total: EUR 6.00")
        wait(c)
        assert "for today" in c.post("/api/chat", json={"question": "Total?"}).json()["warning"]
        add(c, "c.txt", b"x y z")
        assert "room" in c.post("/api/documents", files={"files": ("d.txt", b"x")}).json()["detail"]


def test_too_many_visitors(tmp_path, monkeypatch):
    monkeypatch.setattr(store.Workspaces, "MOST", 2)
    with client(tmp_path) as c:
        assert [c.post("/api/workspace").status_code for _ in range(3)] == [200, 200, 503]


def test_save_as_word_and_pdf(app):
    id_ = add(app, "a.txt", b"The monthly rent is GBP 1,480.00")
    wait(app)
    for kind, start in (("docx", b"PK"), ("pdf", b"%PDF")):
        for options in ("", f"?document={id_}&text=true&talk=true"):
            answer = app.get(f"/api/export/{kind}{options}")
            assert answer.status_code == 200 and answer.content.startswith(start)


def test_a_free_key_is_said_openly(app, monkeypatch):
    assert app.get("/api/state").json()["paid"] is False  # unless the owner says that the key is paid
    monkeypatch.setenv("GEMINI_KEY_IS_PAID", "yes")
    assert app.get("/api/state").json()["paid"] is True


def test_the_conversation_goes_on(app, monkeypatch, fake_ai):
    id_ = add(app, "contract.pdf", text_pdf(CONTRACT))
    add(app, "b.txt", b"Nothing about it here")
    wait(app)
    helper = fake_ai({"found": True, "answer": "The contract says it.", "next": ["When?", " "],
                      "quotes": [{"document": "contract.pdf", "page": 1, "text": "The monthly rent is GBP 1,480.00"}]})
    monkeypatch.setattr(store.ai, "connect", lambda: helper)
    first = app.post("/api/chat", json={"question": "waste is collected"}).json()
    assert [(s["id"], s["page"]) for s in first["sources"]] == [(id_, 1), (id_, 3)]  # page 3 was found by the program itself
    assert first["without"] == ["b.txt"] and first["next"] == ["When?"]
    app.post("/api/chat", json={"question": "Page 1, what does it say?"})
    assert "waste is collected" in helper.calls[1][1] and "(from contract.pdf, page 3)" in helper.calls[1][1]  # it knows what was said
    talk = app.get("/api/chat").json()
    assert app.get("/api/state").json()["asked"] == 2
    one = app.get(f"/api/export/docx?talk=true&results=false&turn={talk[0]['id']}")
    text = "\n".join(p.text for p in Word(io.BytesIO(one.content)).paragraphs)
    assert "waste is collected" in text and "Page 1, what" not in text
    app.delete(f"/api/chat/{talk[0]['id']}")
    assert [t["question"] for t in app.get("/api/chat").json()] == ["Page 1, what does it say?"]
    assert app.get("/api/chat", headers=begin(app)).json() == []  # another visitor sees nothing


def test_speech_needs_the_ai(app):
    assert app.post("/api/speech", content=b"x").status_code == 409


def test_removing_a_document_removes_its_answers(app, monkeypatch, fake_ai):
    a, b = add(app, "a.txt", b"The rent is 500.00 EUR"), add(app, "b.txt", b"The fee is 70.00 EUR")
    wait(app)
    monkeypatch.setattr(store.ai, "connect", lambda: fake_ai({"found": True, "answer": "500.00 EUR", "quotes": [{"document": "a.txt", "page": 1, "text": "rent is 500.00 EUR"}]}))
    app.post("/api/chat", json={"question": "What does the rent cost each month?"})
    monkeypatch.setattr(store.ai, "connect", lambda: fake_ai({"found": True, "answer": "70.00 EUR", "quotes": [{"document": "b.txt", "page": 1, "text": "fee is 70.00 EUR"}]}))
    app.post("/api/chat", json={"question": "What does the fee cost each month?"})
    app.delete(f"/api/documents/{a}")
    assert [t["reply"]["text"] for t in app.get("/api/chat").json()] == ["70.00 EUR"]


def test_explain_more_and_references(app, monkeypatch, fake_ai):
    from docassistant import chat
    id_ = add(app, "a.txt", b"The rent is 500.00 EUR")
    wait(app)
    helper = fake_ai({"found": True, "answer": "500.00 EUR", "quotes": [{"document": "a.txt", "page": 1, "text": "rent is 500.00 EUR"}], "phrases": ["rent law"]})
    monkeypatch.setattr(store.ai, "connect", lambda: helper)
    app.post("/api/chat", json={"question": "What is the rent for the flat?"})
    first = app.get("/api/chat").json()[0]["id"]
    assert app.post(f"/api/chat/{first}/web").status_code == 409  # no contact for Wikipedia
    monkeypatch.setenv("WIKIPEDIA_CONTACT", "https://example.org")
    monkeypatch.setattr(chat.lookup, "search", lambda p: [chat.lookup.Article("Rent", "https://en.wikipedia.org/wiki/Rent", "The rent is 500.00 EUR somewhere")])
    helper.answer["quotes"].append({"document": "Rent", "page": 1, "text": "500.00 EUR somewhere"})
    assert app.post(f"/api/chat/{first}/web").json()["web"]["sources"][0]["url"].endswith("/Rent")
    app.post("/api/chat", json={"question": "x", "explain": first, "documents": [id_], "everything": True})
    assert app.get("/api/chat").json()[1]["question"] == "Explain more: What is the rent for the flat?"
    assert "pressed a button" in helper.calls[-1][1] and "User: What is the rent" in helper.calls[-1][1]
    assert app.post("/api/chat", json={"question": "x", "explain": "gone"}).status_code == 404 and app.post("/api/chat/gone/web").status_code == 404


def test_questions_are_possible_before_the_summary_is_ready(app, monkeypatch, fake_ai):
    import threading
    go = threading.Event()

    class Slow(fake_ai):
        def ask(self, instructions, prompt, schema, pictures=()):
            if schema.__name__ == "AiExtraction":
                assert go.wait(10)
            return super().ask(instructions, prompt, schema, pictures)
    monkeypatch.setattr(store.ai, "connect", lambda: Slow({"found": True, "answer": "500.00 EUR", "quotes": [{"document": "a.txt", "page": 1, "text": "rent is 500.00 EUR"}],
                                                          "document_type": "letter", "summary": "About rent.", "details": []}))
    id_ = add(app, "a.txt", b"The rent is 500.00 EUR")
    for _ in range(100):
        d = app.get("/api/state").json()["documents"][0]
        if d["askable"]:
            break
        time.sleep(0.05)
    assert d["askable"] and d["state"] == "reading"
    reply = app.post("/api/chat", json={"question": "What does the rent cost each month?"}).json()
    assert reply["text"] == "500.00 EUR" and reply["sources"][0]["id"] == id_ and reply["warning"] is None
    go.set()
    assert wait(app)["a.txt"]["state"] == "done"
