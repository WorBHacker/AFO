"""Files and pictures sent with a message (2026-10-29, the user's word): known by their bytes, kept once in
data/blobs, read out as text (UTF-8, Windows-1251, Word) through the secret filter, refused with why; every provider
gets the pictures its own way; the request's size counts a picture, not its base64; a model that does not see
pictures is not sent one; the window's composer takes files, pictures from the clipboard, and sends them."""

import base64
import io
import sys
import zipfile

import pytest

from hub import attachments, fit
from hub import chat as chat_module
from hub.gateway import anthropic_provider, gemini_provider, openai_compat, openai_responses
from hub.gateway.base import Model, ProviderError
from tests.test_autonomous import Scripted, use
from tests.test_changes import wait
from tests.test_tools import hub  # noqa: F401 - the hub fixture

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
SECRET = "sk-ant-api03-" + "x" * 40


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def word(*paragraphs: str) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')  # fmt: skip
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return out.getvalue()


def test_what_a_file_becomes(tmp_path):
    found = attachments.blocks(tmp_path, [
        {"name": "снимок.png", "data": b64(PNG)},
        {"name": "notes.txt", "data": b64(f"ключ: {SECRET}\nвторая строка".encode())},
        {"name": "старый.txt", "data": b64("Привет из Windows-1251".encode("cp1251"))},
        {"name": "отчёт.docx", "data": b64(word("Первый абзац", "Второй абзац"))},
    ])  # fmt: skip
    picture, notes, old, report = found
    assert picture["type"] == "image" and picture["media_type"] == "image/png" and picture["size"] == len(PNG)
    assert (tmp_path / picture["blob"]).read_bytes() == PNG  # kept once, by its content
    assert notes["type"] == "file" and SECRET not in notes["text"] and "вторая строка" in notes["text"]
    assert old["text"] == "Привет из Windows-1251" and report["text"] == "Первый абзац\nВторой абзац"
    assert report["source"] == "docx"
    again = attachments.blocks(tmp_path, [{"name": "копия.png", "data": b64(PNG)}])
    assert again[0]["blob"] == picture["blob"] and len(list(tmp_path.iterdir())) == 4  # the same picture once
    text = attachments.prompt_text([{"type": "text", "text": "Что тут?"}, *found])
    assert text.startswith('Что тут?\n\n<attachment name="notes.txt">\nключ: ')
    assert '<attachment name="отчёт.docx">\nПервый абзац' in text and text.endswith("[pictures attached: снимок.png]")
    assert attachments.images(tmp_path, found) == [{"media_type": "image/png", "data": b64(PNG)}]

    def refused(item):
        with pytest.raises(attachments.AttachmentError) as caught:
            attachments.blocks(tmp_path, [item])
        return str(caught.value)

    assert "не текст и не картинка" in refused({"name": "app.exe", "data": b64(b"MZ\x00\x00\x00binary")})
    assert "пустой" in refused({"name": "a.txt", "data": ""})
    assert "повреждённым" in refused({"name": "a.txt", "data": "не base64!"})
    assert "PDF не читается" in refused({"name": "a.pdf", "data": b64(b"%PDF-1.7\n...")})  # a broken one


def test_a_text_file_in_utf16_is_taken(tmp_path):
    """The «Чаты» audit, Ч14: a text file in UTF-16 - what `>` of PowerShell 5.1 writes, a log saved by Notepad as
    «Юникод» - was refused «не текст и не картинка»: its every second byte is zero, and a zero byte meant «not text».
    With its mark at the start (either byte order) it is text; a program's bytes are refused as before."""
    said = "Привет из PowerShell\r\nвторая строка"
    little, big = b"\xff\xfe" + said.encode("utf-16-le"), b"\xfe\xff" + said.encode("utf-16-be")
    found = attachments.blocks(tmp_path, [{"name": "вывод.txt", "data": b64(little)},
                                          {"name": "big.log", "data": b64(big)}])  # fmt: skip
    assert [f["type"] for f in found] == ["file", "file"]
    assert [f["text"].replace("\r\n", "\n") for f in found] == [said.replace("\r\n", "\n")] * 2
    signs = b"".join(bytes([n, 0]) for n in range(1, 9)) * 5  # control signs, as UTF-16 has them
    for junk in (b"\xff\xfe" + signs, b"MZ\x00\x00\x00binary"):
        with pytest.raises(attachments.AttachmentError, match="не текст и не картинка"):
            attachments.blocks(tmp_path, [{"name": "app.bin", "data": b64(junk)}])


def test_a_text_of_before_utf8_is_read_by_its_letters(tmp_path):
    """Ч43 (the «Чаты» audit of 2026-12-14): a text that is not UTF-8 was always read as Windows-1251, so what a
    console's program writes (cp866) or a German table (cp1252) went to the model as letters of no language."""
    rows = {"cp1251": "Отчёт по продажам за март", "cp866": "Проверка диска: ошибок не найдено",
            "koi8-r": "Письмо из старого архива", "cp1252": "Größe;Maß\nMüller;café"}  # fmt: skip
    loud = {"cp1251": "ОТЧЁТ ПО ПРОДАЖАМ", "cp866": "ИТОГИ ПРОВЕРКИ ДИСКА"}  # in capitals only
    for encoding, said in [*rows.items(), *loud.items(), ("cp1251", "int x;  // счётчик")]:
        (found,) = attachments.blocks(tmp_path, [{"name": "a.txt", "data": b64(said.encode(encoding))}])
        assert found["text"] == said, encoding


def test_the_hubs_look_at_a_file_before_it_goes(tmp_path):
    """Ч43: what the hub takes of a file, said of it alone, for the window's row: the same as `blocks` does."""
    long = "слово " * 40_000
    photo = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"
    files = {"notes.md": (b"# Notes", ""), "лог.txt": (long.encode(), "cut"), "кадр.png": (PNG, ""),
             "пусто.txt": (b"", "empty"), "пробелы.txt": (b" \n\n", "blank"), "IMG_1.HEIC": (photo, "photo"),
             "таблица.xlsx": (b"PK\x03\x04\x14\x00\x00\x00", "unknown"),
             "письмо.docx": (b"PK\x03\x04\x14\x00\x00\x00", "word")}  # fmt: skip
    for name, (data, verdict) in files.items():
        assert attachments.look(name, data) == verdict, name
        item = [{"name": name, "data": b64(data)}]
        if verdict in ("", "cut"):
            assert attachments.blocks(tmp_path, item)[0].get("cut", False) is (verdict == "cut")
        else:
            with pytest.raises(attachments.AttachmentError):
                attachments.blocks(tmp_path, item)


def pdf(pages: list[str]) -> bytes:
    """A PDF with a line of text on each page, made without libraries."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objects)} 0 R "
                       "/Resources << /Font << /F1 3 0 R >> >> >>")  # fmt: skip
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    return out + f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


def test_a_pdf_is_read_page_by_page(tmp_path, monkeypatch):
    (found,) = attachments.blocks(tmp_path, [{"name": "отчёт.pdf", "data": b64(pdf(["Hello from page one",
                                                                                  "Second page text"]))}])  # fmt: skip
    assert found["type"] == "file" and found["source"] == "pdf"
    assert found["text"] == "[page 1]\nHello from page one\n\n[page 2]\nSecond page text"  # each under its mark (71.1)
    monkeypatch.setitem(sys.modules, "pypdf", None)  # without the package: refused with why
    with pytest.raises(attachments.AttachmentError, match="нужен пакет pypdf"):
        attachments.blocks(tmp_path, [{"name": "a.pdf", "data": b64(pdf(["x"]))}])
    with pytest.raises(attachments.AttachmentError):
        attachments.blocks(tmp_path, [{"name": f"{n}.txt", "data": b64(b"x")} for n in range(11)])


def test_every_provider_gets_the_pictures():
    picture = {"media_type": "image/png", "data": b64(PNG)}
    turn = {"role": "user", "content": "Что на картинке?", "images": [picture]}
    context = {"role": "system", "content": "контекст"}
    wire = openai_compat.wire_messages([turn, context])
    assert wire == [{"role": "user", "content": [
        {"type": "text", "text": "Что на картинке?"},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{picture['data']}"}},
        {"type": "text", "text": "<context>\nконтекст\n</context>"}]}]  # fmt: skip
    _system, turns = anthropic_provider.to_wire([turn], "anthropic")
    assert turns[0]["content"][0] == {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                                  "data": picture["data"]}}  # fmt: skip
    assert turns[0]["content"][1] == {"type": "text", "text": "Что на картинке?"}
    _instructions, items = openai_responses.to_input([turn], "openai")
    assert items[0]["content"][1] == {"type": "input_image", "image_url": f"data:image/png;base64,{picture['data']}"}
    _system, parts = gemini_provider.to_wire([turn], "gemini")
    assert parts[0]["parts"][0] == {"inlineData": {"mimeType": "image/png", "data": picture["data"]}}
    big = {**turn, "images": [{"media_type": "image/png", "data": "A" * 3_000_000}]}
    assert fit.tokens(big) < fit.tokens({"role": "user", "content": "Что на картинке?"}) + fit.IMAGE_TOKENS + 10


class Blind(Scripted):
    """A scripted model the settings say sees no pictures."""

    def __init__(self, name, script):
        super().__init__(name, script)
        self.models = [Model(f"{name}/m", name, "m", "Слепая", "local", {"vision": False}, {})]


def test_a_message_with_files_reaches_the_model(hub):  # noqa: F811
    eyes = use(hub, Scripted("eyes", ["Вижу красную точку."]))
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    url = f"/v1/conversations/{conv}/messages"
    files = [{"name": "точка.png", "data": b64(PNG)}, {"name": "data.csv", "data": b64(b"a,b\n1,2\n")}]
    sent = hub.post(url, json={"content": "", "model_id": "eyes/m", "files": files})
    assert sent.status_code == 202, sent.text
    stored = sent.json()["user_message"]["content"]
    assert [b["type"] for b in stored] == ["image", "file"]  # no empty text block
    wait(lambda: eyes.prompts)
    asked = eyes.prompts[0][-1]
    assert asked["images"] == [{"media_type": "image/png", "data": b64(PNG)}]
    assert '<attachment name="data.csv">\na,b\n1,2\n</attachment>' in asked["content"]
    chat = hub.get(f"/v1/conversations/{conv}").json()
    assert chat["title"] == "точка.png, data.csv"  # named after the files
    wait(lambda: conv not in hub.get("/v1/conversations").json()["busy"])

    use(hub, Blind("blind", []))
    refused = hub.post(url, json={"content": "А это?", "model_id": "blind/m", "files": files[:1]})
    assert refused.status_code == 409 and "не видит картинки" in refused.json()["detail"]
    assert hub.post(url, json={"content": "  ", "model_id": "eyes/m"}).status_code == 422
    bad = hub.post(url, json={"content": "x", "model_id": "eyes/m", "files": [{"name": "a.bin", "data": b64(b"\0\1")}]})
    assert bad.status_code == 409 and "не текст и не картинка" in bad.json()["detail"]
    assert len(hub.get(f"/v1/conversations/{conv}").json()["messages"]) == 2  # refused ones stored nothing


class BrokenEyes(Scripted):
    """A model that sees pictures and fails: the spare answers instead (D39)."""

    def __init__(self):
        super().__init__("broken", [])
        self.models = [Model("broken/m", "broken", "m", "Сломанная", "local", {"vision": True}, {})]

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        self.prompts.append(messages)
        raise ProviderError("broken: 503 the server is overloaded")
        yield  # an async generator, as a provider's


def test_a_chats_pictures_are_read_off_the_hubs_loop(hub, monkeypatch):  # noqa: F811
    """The «Чаты» audit, Ч19: each request of a chat reads every picture of it from the disk and encodes it - in the
    hub's event loop, where nobody else is served meanwhile: at each of an answer's steps, and before it, for a paid
    model's cost. Big photographs held the whole hub. The request is put together in a worker thread."""
    import threading

    read_in: list[int] = []
    load = attachments.load

    def watched(folder, name):
        read_in.append(threading.get_ident())
        return load(folder, name)

    monkeypatch.setattr(attachments, "load", watched)
    loop = hub.portal.call(threading.get_ident)
    eyes = use(hub, Scripted("eyes", ["Вижу красную точку."]))
    eyes.models = [Model("eyes/m", "eyes", "m", "Eyes", "cloud", {"vision": True}, {"input": 1.0, "output": 2.0})]
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    files = [{"name": "точка.png", "data": b64(PNG)}]
    url = f"/v1/conversations/{conv}/messages"
    assert hub.post(url, json={"content": "что тут?", "model_id": "eyes/m", "files": files}).status_code == 202
    wait(lambda: conv not in hub.get("/v1/conversations").json()["busy"])
    assert hub.post(url, json={"content": "а цвет?", "model_id": "eyes/m"}).status_code == 202  # its cost: weighed
    wait(lambda: conv not in hub.get("/v1/conversations").json()["busy"])
    assert len(eyes.prompts) == 2 and eyes.prompts[1][0]["images"]  # the picture went with both requests
    assert len(read_in) >= 3 and loop not in read_in, f"{read_in.count(loop)} of {len(read_in)} reads in the loop"


def test_a_model_that_sees_no_pictures_is_not_sent_those_in_the_chat(hub):  # noqa: F811
    """«Стабилизация» (61.7): the spare (D39) that sees no pictures takes over from one that saw them - the picture
    the user sent stays out of its request, a word in its place (a provider refuses the whole request for one); so do
    page_snapshot's pictures. A model whose vision is not known gets them, as before."""
    broken = use(hub, BrokenEyes())
    spare = use(hub, Blind("blind", ["Картинку не вижу, но отвечу."]))
    roles = {"model_id": "", "settings": {"roles": {"fallback": "blind/m"}}}
    assert hub.put("/v1/model_settings", json=roles).status_code == 200
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    dot = [{"name": "точка.png", "data": b64(PNG)}]
    sent = hub.post(f"/v1/conversations/{conv}/messages", json={"content": "Что на картинке?", "model_id": "broken/m",
                                                                 "files": dot})  # fmt: skip
    assert sent.status_code == 202, sent.text
    wait(lambda: spare.prompts)
    assert broken.prompts[0][-1]["images"]  # the one that sees was sent it
    asked = spare.prompts[0][-1]
    assert "images" not in asked
    assert asked["content"] == "Что на картинке?\n\n[pictures attached: точка.png]\n\n" + chat_module.PICTURES_UNSEEN
    wait(lambda: conv not in hub.get("/v1/conversations").json()["busy"])
    assert hub.get(f"/v1/conversations/{conv}").json()["messages"][-1]["model_id"] == "blind/m"
    shown = [{"role": "tool", "tool_call_id": "s1", "name": "page_snapshot", "content": "The picture of a.html"},
             {"role": "user", "content": chat_module.SNAPSHOTS_SHOWN, "images": [{"media_type": "image/png",
                                                                                 "data": b64(PNG)}]}]  # fmt: skip
    blind = chat_module._pictures_for({"capabilities": {"vision": False}}, shown)
    assert blind == [shown[0], {"role": "user", "content": chat_module.SNAPSHOTS_UNSEEN}]
    assert chat_module._pictures_for({"capabilities": {}}, shown) == shown


def sized(megabytes: float, mark: int = 0) -> bytes:
    """A picture's file of that size: the one-dot PNG and bytes after its end (the hub knows a picture by its start
    and never draws it); `mark` tells two of one size apart."""
    return PNG + bytes([mark]) * (int(megabytes * 1_000_000) - len(PNG))


def wide(width: int, height: int, mark: int = 0) -> bytes:
    """The start of a PNG file that says it is `width` by `height` dots."""
    header = width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x06\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4, "big") + b"IHDR" + header + bytes(4) + bytes([mark])


def far_model(hub, provider="far"):  # noqa: F811
    """A scripted model of a cloud service that sees pictures."""
    far = Scripted(provider, [])
    far.models = [Model(f"{provider}/m", provider, "m", "Far", "cloud", {"vision": True}, {})]
    return use(hub, far)


def told(hub, conv, model, text, files=()):  # noqa: F811
    """A message sent and answered; the hub's reply to the sending."""
    body = {"content": text, "model_id": model, "files": [{"name": n, "data": b64(d)} for n, d in files]}
    sent = hub.post(f"/v1/conversations/{conv}/messages", json=body)
    if sent.status_code == 202:
        wait(lambda: conv not in hub.get("/v1/conversations").json()["busy"])
    return sent


def test_a_cloud_model_is_not_sent_a_picture_its_service_refuses(hub):  # noqa: F811
    """The «Чаты» audit of 2026-12-14, Ч23: a picture went to a model as it was sent - up to 20 MB - with every
    request of its chat. A cloud service takes a picture up to a size of its own (the Claude API 10 MB as it is
    sent, in base64; Claude on Amazon Bedrock 5 MB) and refuses the whole request for one larger: that message and
    every later one, the picture being a part of the chat for good. Now a cloud model is refused such a picture
    when it is sent, in words that say what to do; one already in the chat - sent to a local model, or before this
    was so - stays out of a cloud model's request, a word to the model in its place. A local model gets it as
    before, and the Claude API what it takes."""
    near = use(hub, Scripted("near", []))
    far, claude = far_model(hub), far_model(hub, "anthropic")
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    photo, small = sized(6), sized(0.2)
    assert told(hub, conv, "near/m", "Что на снимке?", [("фото.png", photo)]).status_code == 202
    assert near.prompts[0][0]["images"] == [{"media_type": "image/png", "data": b64(photo)}]  # a local model: as is

    assert told(hub, conv, "far/m", "А ты что видишь?", [("малый.png", small)]).status_code == 202
    first, _answer, second = far.prompts[0]
    assert "images" not in first, f"a cloud model was sent a picture of {len(photo)} bytes"
    assert first["content"].startswith("Что на снимке?\n\n[pictures attached: фото.png]\n\n(not shown to you")
    assert "too large" in first["content"] and "smaller" in first["content"]
    assert second["images"] == [{"media_type": "image/png", "data": b64(small)}]  # one the service takes goes
    assert second["content"] == "А ты что видишь?\n\n[pictures attached: малый.png]"

    assert told(hub, conv, "anthropic/m", "А ты?").status_code == 202
    assert claude.prompts[0][0]["images"]  # 6 MB is 8 MB as it is sent: within the Claude API's 10
    assert told(hub, conv, "near/m", "Ещё снимок", [("большой.png", sized(9))]).status_code == 202
    assert told(hub, conv, "anthropic/m", "А этот?").status_code == 202
    shown = [bool(m.get("images")) for m in claude.prompts[1] if m["role"] == "user"]
    assert shown == [True, True, False, False, False]  # the 9 MB one is 12 MB as it is sent: not for the Claude API

    before = len(hub.get(f"/v1/conversations/{conv}").json()["messages"])
    refused = told(hub, conv, "far/m", "И это", [("огромное.png", photo)])
    assert refused.status_code == 409 and "огромное.png" in refused.json()["detail"]
    assert "слишком большая" in refused.json()["detail"], refused.json()["detail"]
    long = told(hub, conv, "far/m", "И это", [("лента.png", wide(1200, 9000))])
    assert long.status_code == 409 and "8000" in long.json()["detail"], long.text
    assert len(hub.get(f"/v1/conversations/{conv}").json()["messages"]) == before  # a refused one stores nothing


def test_a_cloud_models_request_holds_the_pictures_its_service_takes_together(hub):  # noqa: F811
    """Ч23, the other limits of a service: a request's size (Gemini's 20 MB, base64 and all, is the least known) and
    the pictures' sides once a request holds more than twenty of them (Claude). Past either the service refuses
    every later message too. A cloud model's request holds the chat's latest pictures that fit together, a word
    to the model where the earlier ones stood; nothing is left out while the service takes them all."""
    near, far = use(hub, Scripted("near", [])), far_model(hub)
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    for n in range(5):  # 17 MB of pictures, each one within a service's own limit
        assert told(hub, conv, "near/m", f"Снимок {n}", [(f"{n}.png", sized(3.4, n))]).status_code == 202
    assert sum(len(m.get("images", ())) for m in near.prompts[-1]) == 5  # a local model: all of them
    assert told(hub, conv, "far/m", "Что на них?").status_code == 202
    asked = [m for m in far.prompts[0] if m["role"] == "user"]
    assert [len(m.get("images", ())) for m in asked] == [0, 1, 1, 1, 1, 0], "the request is larger than a service takes"
    assert "(not shown to you" in asked[0]["content"] and "earlier in the chat" in asked[0]["content"]
    assert asked[1]["content"] == "Снимок 1\n\n[pictures attached: 1.png]"
    together = told(hub, conv, "far/m", "Все сразу", [(f"вместе{n}.png", sized(3.4, 10 + n)) for n in range(5)])
    assert together.status_code == 409 and "вместе" in together.json()["detail"], together.text

    conv = hub.post("/v1/conversations", json={}).json()["id"]
    dots = [(f"{n}.png", PNG + bytes([n])) for n in range(21)]
    for at in (0, 10, 20):
        assert told(hub, conv, "far/m", "Точки", dots[at : at + 10]).status_code == 202
    assert sum(len(m.get("images", ())) for m in far.prompts[-1]) == 21  # small ones: any number of them
    assert told(hub, conv, "far/m", "И снимок экрана", [("экран.png", wide(2560, 1440))]).status_code == 202
    counts = [len(m.get("images", ())) for m in far.prompts[-1] if m["role"] == "user"]
    assert counts == [8, 10, 1, 1], f"over twenty pictures with a wide one among them: {counts}"
    assert "earlier in the chat" in far.prompts[-1][0]["content"]


def test_a_pictures_side_is_read_from_its_start(qapp):
    """What the hub knows of a picture without drawing it: its longer side, as the file's own start says it."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage

    def file(kind, width, height):
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image = QImage(width, height, QImage.Format.Format_RGB32)
        image.fill(0xFF336699)
        assert image.save(buffer, kind), kind
        return bytes(buffer.data())

    assert attachments.picture_side(file("PNG", 640, 480)) == 640
    assert attachments.picture_side(file("JPEG", 300, 2100)) == 2100
    assert attachments.picture_side(file("WEBP", 1200, 90)) == 1200
    assert attachments.picture_side(b"GIF89a" + (320).to_bytes(2, "little") + (200).to_bytes(2, "little")) == 320
    assert attachments.picture_side(wide(1200, 9000)) == 9000
    assert attachments.picture_side(b"\xff\xd8\xff\xe0 not a picture after all") is None


def drawn(width, height, kind="JPEG", *, grain=0, quality=-1, clear=False, turned=False) -> bytes:
    """A picture's file as Qt writes it. `grain`: so many dots of each row, from the left, hold a camera's fine
    noise - they weigh as a photograph's do (a megabyte a million dots), the rest is one colour; `clear`: a
    transparent corner; `turned`: the camera's record says the picture is shown turned a quarter."""
    import random
    import struct

    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage, QImageWriter

    if grain:
        fine = bytes(120 + (b & 15) for b in range(256))
        rows = (random.Random(row).randbytes(grain * 3).translate(fine) + b"\x7f" * (3 * (width - grain))
                for row in range(height))  # fmt: skip
        image = QImage(b"".join(rows), width, height, width * 3, QImage.Format.Format_RGB888).copy()
    else:
        image = QImage(width, height, QImage.Format.Format_RGB32)
        image.fill(0xFF336699)
    if clear:
        image = image.convertToFormat(QImage.Format.Format_ARGB32)
        for x in range(64):
            for y in range(64):
                image.setPixelColor(x, y, QColor(0, 0, 0, 0))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QImageWriter(buffer, kind.encode())
    writer.setQuality(quality)
    assert writer.write(image), writer.errorString()
    data = bytes(buffer.data())
    if turned:  # the camera's record (Exif) after the file's first marker: orientation 6, a quarter turn
        record = b"II*\x00" + struct.pack("<IH", 8, 1) + struct.pack("<HHII", 0x0112, 3, 1, 6) + struct.pack("<I", 0)
        body = b"Exif\x00\x00" + record
        data = data[:2] + b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body + data[2:]
    return data


def looked_at(data: bytes):
    """A picture's file as it lies there - drawn by one who does not read the camera's record of a turn."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImageReader

    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setAutoTransform(False)
    image = reader.read()
    assert not image.isNull(), reader.errorString()
    return image


def test_the_window_sends_a_picture_the_size_a_service_takes(qapp, tmp_path):
    """Ч23, the window's part: a phone's photograph - megabytes, 4000 dots wide - went to the hub as it was, and a
    cloud service refuses one that large. The window makes it smaller as it reads it for the message: a photograph to
    the side a model looks at, upright as its camera recorded; any heavy picture until it fits - a screenshot as PNG
    while that fits, else as JPEG on white. A picture already within a service's limits goes byte for byte."""
    from app.ui import pictures
    from app.ui.chat_pane import read_files

    photo = drawn(4000, 3000, grain=4000, quality=100)
    assert len(photo) > 8_000_000, f"the test's photograph weighs {len(photo)}: lighter than a camera's"
    (tmp_path / "снимок.JPG").write_bytes(photo)
    (tmp_path / "точка.png").write_bytes(PNG)
    (tmp_path / "notes.md").write_bytes(b"# Notes")
    sent = read_files([{"path": str(tmp_path / n), "name": n} for n in ("снимок.JPG", "точка.png", "notes.md")])
    assert [f["name"] for f in sent] == ["снимок.JPG", "точка.png", "notes.md"]
    small = base64.b64decode(sent[0]["data"])
    assert len(small) <= pictures.BYTES, f"the photograph went {len(small)} bytes large"
    assert pictures.kind_of(small) == "jpeg" and looked_at(small).size().toTuple() == (2576, 1932)
    assert base64.b64decode(sent[1]["data"]) == PNG and base64.b64decode(sent[2]["data"]) == b"# Notes"

    light = drawn(4000, 2000, quality=80)  # a photograph that weighs little is still wider than a model looks at
    data, name = pictures.fitted(light, "небо.jpeg")
    assert len(light) < pictures.BYTES and looked_at(data).size().toTuple() == (2576, 1288) and name == "небо.jpeg"
    turned = drawn(3000, 2000, quality=80, turned=True)
    assert looked_at(turned).size().toTuple() == (3000, 2000)  # as it lies in the file: on its side
    assert looked_at(pictures.fitted(turned, "стоя.jpg")[0]).size().toTuple() == (1717, 2576)  # upright

    screen = drawn(3000, 2000, "PNG")  # a screenshot within the limits: not a byte of it changes
    assert pictures.fitted(screen, "экран.png") == (screen, "экран.png")
    heavy = drawn(6000, 1000, "PNG", grain=4000)
    data, name = pictures.fitted(heavy, "лента.png")
    assert len(heavy) > pictures.BYTES >= len(data) and pictures.kind_of(data) == "png" and name == "лента.png"
    assert looked_at(data).size().toTuple() == (2576, 429)
    grainy = drawn(2000, 1500, "PNG", grain=2000, clear=True)  # no smaller as PNG: JPEG, white where it was clear
    data, name = pictures.fitted(grainy, "зерно.png")
    assert len(grainy) > pictures.BYTES >= len(data) and pictures.kind_of(data) == "jpeg" and name == "зерно.jpg"
    corner = looked_at(data).pixelColor(10, 10)
    assert looked_at(data).size().toTuple() == (2000, 1500) and min(corner.red(), corner.green(), corner.blue()) > 240
    long = drawn(9000, 40, "PNG")
    assert looked_at(pictures.fitted(long, "полоса.png")[0]).size().toTuple() == (8000, 35)
    broken = wide(1200, 9000)  # its start says a picture, Qt reads none: as it is - the hub says what is wrong
    assert pictures.fitted(broken, "битая.png") == (broken, "битая.png")
    assert pictures.fitted(b"plain text", "a.txt") == (b"plain text", "a.txt")


def test_a_row_says_at_once_what_the_hub_would_refuse(qapp, tmp_path):
    """Ч43, the window's part: a table of Excel, an empty file, an iPhone's photograph stood in the composer as «готов»
    - the message went, the hub refused it, and it came back. Each row says it as the file is read, such a file stays
    out of the message; a long text says how much of it the model reads; files too many together are warned of. A
    picture in BMP is written as PNG, as the hub takes it."""
    from app.ui import pictures
    from app.ui.main import QuickApp
    from common.paths import data_paths
    from tests.test_ui import FakeClient, item_named, opened, wait_until

    made = {"таблица.xlsx": b"PK\x03\x04\x14\x00\x00\x00", "пусто.txt": b"",
            "IMG_1.HEIC": b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic",
            "лог.txt": ("слово " * 40_000).encode(), "рисунок.bmp": drawn(60, 40, "BMP")}  # fmt: skip
    for name, data in made.items():
        (tmp_path / name).write_bytes(data)
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, client = quick.controller, FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        app.pane.attachFiles([str(tmp_path / name) for name in made])
        wait_until(lambda: not any(a["phase"] == "reading" for a in app.pane.attachments))
        assert [a["phase"] for a in app.pane.attachments] == ["big", "big", "big", "ready", "ready"]
        notes = [a["note"] for a in app.pane.attachments]
        assert notes[:3] == ["не текст и не картинка — не отправится", "пустой файл — не отправится",
                             "снимок HEIC или AVIF — сохраните его как JPEG"]  # fmt: skip
        assert notes[3].endswith("модель прочтёт первые 200\u00a0000 знаков") and notes[4] == ""
        assert app.pane.attachSummary == "2 из 5 готовы"
        assert item_named(quick.window.contentItem(), "attachmentNote_3").property("text") == notes[3]
        app.pane.send("посмотри")
        wait_until(lambda: not app.bg.busy and client.sent)
        assert [f["name"] for f in client.files_sent] == ["лог.txt", "рисунок.png"]
        drawing = base64.b64decode(client.files_sent[1]["data"])
        assert pictures.kind_of(drawing) == "png" and looked_at(drawing).size().toTuple() == (60, 40)
        assert pictures.fitted(b"BMW is a car", "a.txt") == (b"BMW is a car", "a.txt")  # a text, not a bitmap

        paper = {"path": "", "name": "a.txt", "size": 15 * 1024 * 1024, "picture": False, "state": "ready", "key": "k"}
        app.pane._set_files([{**paper, "key": str(n)} for n in range(3)])
        assert app.pane.attachWarning == "Вместе файлы больше 40 МБ — отправьте их по частям"
        assert quick.warnings == []
    finally:
        quick.close()


def test_a_picture_heavier_than_the_hub_takes_goes_made_smaller(qapp, tmp_path):
    """Problem 311 (left of Ч23): a file over 20 MB stood in the composer as «больше 20 МБ — не отправится» even when
    it was a picture the window makes smaller as it goes - a scan, a large screenshot. A picture is taken up to
    100 MB now, read and looked at as it will go: made smaller, it goes; one that cannot be - not a picture, under a
    picture's name - says so in its row at once. Any other file over 20 MB, and a picture over 100 MB, stay rows that
    say so, unread."""
    from app.ui import pictures
    from app.ui.chat_pane import MAX_FILE_BYTES, PICTURE_BYTES
    from app.ui.main import QuickApp
    from common.paths import data_paths
    from tests.test_ui import FakeClient, opened, wait_until

    scan = drawn(3000, 2400, "BMP")
    assert len(scan) > MAX_FILE_BYTES, f"the test's scan weighs {len(scan)}: no heavier than the hub takes"
    (tmp_path / "скан.bmp").write_bytes(scan)
    (tmp_path / "не картинка.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * (MAX_FILE_BYTES + 1))
    for name, size in (("лог.txt", MAX_FILE_BYTES + 1), ("огромная.tif", PICTURE_BYTES + 1)):
        with (tmp_path / name).open("wb") as handle:
            handle.truncate(size)
    names = ["скан.bmp", "не картинка.png", "лог.txt", "огромная.tif"]
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app, client = quick.controller, FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        app.pane.attachFiles([str(tmp_path / name) for name in names])
        wait_until(lambda: not any(a["phase"] == "reading" for a in app.pane.attachments), timeout=30)
        assert [(a["phase"], a["note"]) for a in app.pane.attachments] == [
            ("ready", ""),
            ("big", "больше 20 МБ, и уменьшить её не вышло — не отправится"),
            ("big", "больше 20 МБ — не отправится"),
            ("big", "больше 100 МБ — не отправится"),
        ]
        assert app.pane.pictureLimitMb == 100 and app.pane.attachLimitMb == 20
        app.pane.send("что на скане?")
        wait_until(lambda: not app.bg.busy and client.sent, timeout=30)
        assert [f["name"] for f in client.files_sent] == ["скан.png"]
        went = base64.b64decode(client.files_sent[0]["data"])
        assert len(went) <= pictures.BYTES and looked_at(went).size().toTuple() == (2576, 2060)
        assert quick.warnings == []
    finally:
        quick.close()


def test_claude_code_gets_the_files_paths(tmp_path):
    from hub.chat import ChatService

    found = attachments.blocks(tmp_path / "blobs", [{"name": "../secret/plan.txt", "data": b64(b"plan")}])
    service = ChatService.__new__(ChatService)
    service.blobs = tmp_path / "blobs"
    text = ChatService._files_for_agent(service, "c1", 7, "Посмотри", found)
    path = tmp_path / "attachments" / "c1" / "7" / "plan.txt"  # no way out of the folder by its name
    assert text == f"Посмотри\n\nFiles sent with this message (read them):\n- {path}" and path.read_text() == "plan"


class Clipboard:
    """The clipboard as the composer reads it: a picture, or files copied in Explorer (file: URLs), or neither."""

    def __init__(self, image):
        self.held = image
        self.copied: list[str] = []
        self.said = ""

    def image(self):
        return self.held

    def mimeData(self):
        from PySide6.QtCore import QMimeData, QUrl

        data = QMimeData()
        if self.copied:
            data.setUrls([QUrl(u) for u in self.copied])
        if self.said:
            data.setText(self.said)
        return data


def test_the_composer_takes_files_and_pictures(qapp, tmp_path):
    from PySide6.QtCore import QObject
    from PySide6.QtGui import QImage

    from app.ui import rows
    from app.ui.main import QuickApp
    from common.paths import data_paths
    from tests.test_ui import FakeClient, opened, wait_until

    picture = tmp_path / "кадр.png"
    picture.write_bytes(PNG)
    notes = tmp_path / "notes.md"
    notes.write_bytes(b"# Notes\n12")
    quick = QuickApp(qapp, data_paths().ensure(), connect=False)
    try:
        app = quick.controller
        client = FakeClient()
        app.attach(client, start_events=False)
        wait_until(lambda: not app.bg.busy)
        opened(app)
        app.pane.attachFiles([picture.as_uri(), str(notes), str(tmp_path / "нет.txt"), str(notes)])
        assert [(a["name"], a["picture"]) for a in app.pane.attachments] == [("кадр.png", True), ("notes.md", False)]
        assert app.pane.attachments[1]["size"] == "10 Б" and app.pane.attachWarning == ""
        assert quick.window.findChild(QObject, "attachments").property("visible")
        app.models[app.pane.modelId] = {**app.models[app.pane.modelId], "capabilities": {"vision": False}}
        app.modelChanged.emit()
        assert app.pane.attachWarning.endswith("не видит картинки — выберите модель со зрением")
        app.pane.removeAttachment(1)
        assert [a["name"] for a in app.pane.attachments] == ["кадр.png"]
        image = QImage(4, 4, QImage.Format.Format_RGB32)
        image.fill(0xFF0000)
        board = Clipboard(image)  # a stand-in: the user's own clipboard is never touched
        app._clipboard = lambda: board
        assert app.pane.pasteImage() and app.pane.attachments[-1]["name"].startswith("картинка-")
        before = len(app.pane.attachments)
        board.said = "Март\t120\nАпрель\t95"  # Ч44: cells copied in Excel - their text, and a picture of them beside it
        # on the old code: the picture went
        assert app.pane.pasteImage() is False and len(app.pane.attachments) == before
        board.said = ""
        board.held = QImage()  # text only on it
        assert app.pane.pasteImage() is False  # plain text is pasted as usual
        board.held, board.copied = QImage(), [notes.as_uri()]  # files copied in Explorer
        assert app.pane.pasteImage() and app.pane.attachments[-1]["name"] == "notes.md"
        app.pane.removeAttachment(2)
        app.pane.send("")  # files only: they go
        wait_until(lambda: not app.bg.busy and client.sent)
        names = [f["name"] for f in client.files_sent]
        assert names[0] == "кадр.png" and names[1].startswith("картинка-") and len(names) == 2
        assert base64.b64decode(client.files_sent[0]["data"]) == PNG and app.pane.attachments == []
        content = [{"type": "text", "text": "вот"}, {"type": "image", "name": "кадр.png"},
                   {"type": "file", "name": "a.md"}]  # fmt: skip
        row = rows.user_row({"id": 5, "role": "user", "content": content})
        assert row["files"] == [{"name": "кадр.png", "picture": True}, {"name": "a.md", "picture": False}]
        for _ in range(10):
            qapp.processEvents()
        assert quick.warnings == []
    finally:
        quick.close()


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
