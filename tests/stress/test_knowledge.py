"""(84.7) The knowledge base on a folder of 1000 files: how long the first reading takes, how long a second pass that
reads nothing again, the index's size, a search's time. Made-up files in a test folder (texts and PDFs of two pages);
no network, nothing of the user's."""

import asyncio
import time

from hub.db import Database, migrate
from hub.knowledge import Knowledge
from tests.test_attachments import pdf

from .stand import Clock, note

FILES = 1000


class Bus:
    async def publish(self, *args, **kwargs):
        return None


def test_a_folder_of_a_thousand_files(tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    for n in range(FILES):
        if n % 10 == 0:
            (folder / f"report{n}.pdf").write_bytes(pdf([f"Report {n} on supplies", f"Totals of {n} contracts"]))
        else:
            (folder / f"note{n}.txt").write_text(f"Заметка {n}: договор поставки номер {n}, срок {n % 30} дней. " * 20,
                                                 encoding="utf-8")  # fmt: skip
    db = Database(tmp_path / "hub.db")
    db.call(migrate)

    async def run():
        knowledge = Knowledge(db, Bus(), tmp_path / "knowledge.db")
        knowledge._watch = lambda *args: None  # the stand measures the reading, not the watcher
        folder_id = (await knowledge.add(str(folder)))["id"]
        with Clock() as first:
            while folder_id in knowledge._readers:
                await asyncio.sleep(0.05)
        knowledge.kick(folder_id)
        with Clock() as second:
            while folder_id in knowledge._readers:
                await asyncio.sleep(0.01)
        began = time.perf_counter()
        found = await knowledge.search("договоры поставки")
        searched = time.perf_counter() - began
        facts = (await knowledge.folders())[0]
        await knowledge.close()
        return first, second, searched, found, facts

    first, second, searched, found, facts = asyncio.run(run())
    size = (tmp_path / "knowledge.db").stat().st_size / (1024 * 1024)
    print(f"\n{FILES} files: read in {first.s:.1f} s, again in {second.s:.2f} s, index {size:.1f} MB, "
          f"search {searched * 1000:.0f} ms, pages {facts['pages']}")  # fmt: skip
    assert facts["files"] == FILES and found["found"]
    note("База знаний: 1000 файлов, первое чтение", first.s, "с", 120)
    note("База знаний: второй проход без изменений", second.s, "с", 10)
    note("База знаний: размер указателя", size, "МБ", 200)
    note("База знаний: поиск", searched * 1000, "мс", 500)
