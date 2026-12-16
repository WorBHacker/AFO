"""The first-run wizard in the window (stage 10.2, D37): «Этот компьютер» - its graphics cards and the llama.cpp build
they want, RAM and the page file; «Движок» - llama.cpp and llama-swap fetched and started with one button; «Первая
модель» - for each purpose the curated model that runs best here, installed by the model installer (10.1).

It opens by itself when the hub says the computer has no engine yet - once: «Позже» keeps it closed (app.ini), and
«Настройки» opens it again. When the hub fetches the engine by itself (39.1) the title bar's capsule says how far it is
and the wizard stays closed; once the engine is in, the wizard opens at «Первая модель» - once, «Позже» or not (39.3).
"""

from __future__ import annotations

import contextlib
import sys
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from common.i18n import N_, decimal, tr

from ..hub_client import HubError
from .install_view import gb, verdict_of

if TYPE_CHECKING:
    from .controller import Controller

PURPOSES = [("chat", N_("Разговоры"), N_("отвечает на вопросы, пишет и переводит тексты")),
            ("code", N_("Код"), N_("пишет и объясняет программы")),
            ("vision", N_("Понимать картинки"), N_("понимает картинки и снимки экрана")),
            ("image", N_("Рисовать"), N_("рисует картинки по описанию"))]  # fmt: skip
VENDORS = {"nvidia": "NVIDIA", "amd": "AMD", "intel": "Intel", "other": ""}
DISMISSED = "setup/dismissed"
OFFERED = "setup/modelOffered"  # the wizard opened at «Первая модель» once the engine came by itself (39.3)


def card_rows(cards: list[dict[str, Any]]) -> list[str]:
    out = []
    for c in cards:
        if c.get("unified"):  # a Mac's chip (M2.1): the RAM is its memory, Metal lets the models have a part of it
            memory = tr("{ram} ГБ общей памяти, моделям — до {gib} ГБ", ram=decimal(f"{c['ram_gib']:g}"),
                        gib=decimal(f"{c['vram_gib']:g}"))  # fmt: skip
        elif c.get("vram_gib"):
            memory = tr("{gib} ГБ видеопамяти", gib=f"{c['vram_gib']:g}".replace(".", ","))
        else:
            memory = tr("память общая с ОЗУ")
        out.append(f"{c['name']} — {memory}")
    if not out and sys.platform == "darwin":  # a Mac with no Metal (a virtual one): its chip's graphics in its words
        return [tr("Графика чипа не найдена")]
    return out or [tr("Видеокарта не найдена")]


def job_text(job: dict[str, Any]) -> str:
    status = job.get("status")
    if status == "downloading":
        total, done = job.get("total") or 0, job.get("done") or 0
        what = job.get("step") or tr("движок")
        if total:
            return tr("Скачиваю {what} — {done} из {total}", what=what, done=gb(done), total=gb(total))
        return tr("Скачиваю {what}", what=what)
    if status == "starting":
        return tr("Запускаю движок…")
    if status == "done":
        text = tr("Движок обновлён") if job.get("update") else tr("Движок установлен и запущен")
        if job.get("unchecked"):  # 12а: the checked build is no longer on GitHub (or not for this card)
            text += ". " + tr("Проверенной версии на GitHub уже нет — поставлена самая новая, AFO на ней не "
                              "проверялась.", checked=job.get("checked", ""), tag=job.get("tag", ""))  # fmt: skip
        return text
    if status == "failed":
        return tr("Не вышло: {error}", error=job.get("error"))
    if status == "cancelled":
        return tr("Отменено")
    return ""


def amount(size: float) -> str:
    """A download's size: in MB below a gigabyte - «340 МБ из 820 МБ» moves where «0,3 ГБ» would stand still."""
    return tr("{size:.0f} МБ", size=max(size / 1e6, 1)) if size < 1e9 else gb(size)


def fetched_by_itself(job: dict[str, Any]) -> bool:
    """The hub's scanner fetches the engine now, not the person (39.1)."""
    return bool(job.get("auto")) and job.get("status") in ("downloading", "starting")


def model_rows(models: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for purpose, title, what in PURPOSES:
        m = models.get(purpose)
        best = (m or {}).get("recommended") or {}
        words, tone = verdict_of(best) if best else (tr("подходящей модели нет"), "error")
        out.append({"id": purpose, "title": tr(title), "what": tr(what), "name": (m or {}).get("name", ""),
                    "repo": (m or {}).get("repo", ""), "quant": best.get("quant", ""),
                    "offer": " · ".join(x for x in (best.get("quant"), gb(best["size"])) if x) if best else "",
                    "words": words, "tone": tone,
                    "installed": bool((m or {}).get("installed")), "canInstall": bool(best)})  # fmt: skip
    return out


class SetupView(QObject):
    changed = Signal()
    openRequested = Signal()  # the hub says this computer needs the wizard
    modelsRequested = Signal()  # the engine came by itself: the wizard at «Первая модель» (39.3)

    def __init__(self, app: Controller):
        super().__init__(app)
        self.app = app
        self._state: dict[str, Any] = {}
        self._models: dict[str, Any] = {}
        self._models_loading = False
        self._loading = False  # the hub was asked to look and has not answered yet (ВО24)
        self._load_again = False  # asked for meanwhile: once more after the answer
        self._build = ""
        self._asked = False
        self._update: dict[str, Any] = {}  # the llama.cpp build running against the checked one (10.4, 12а)
        self._updating = False  # another build asked for, the hub has not answered yet (12в)

    # ================= for QML =================

    @Property(bool, notify=changed)
    def needed(self) -> bool:
        return bool(self._state.get("needed"))

    @Property(bool, notify=changed)
    def loaded(self) -> bool:
        return bool(self._state)

    @Property(list, notify=changed)
    def cards(self) -> list:
        return card_rows(self._state.get("cards") or [])

    @Property(str, notify=changed)
    def why(self) -> str:
        return (self._state.get("build") or {}).get("why", "")

    def _why_not(self, build: str) -> str:
        """(stage 95.3) Why this card cannot run the build, in words; '' - it can."""
        return ((self._state.get("build") or {}).get("options") or {}).get(build, "")

    @Property(list, notify=changed)
    def builds(self) -> list:
        """The builds to choose of: those this card cannot run say why on hover, their words muted (95.3)."""
        return [{"id": k, "name": v, **({"tip": why} if (why := self._why_not(k)) else {})}
                for k, v in (self._state.get("builds") or {}).items()]  # fmt: skip

    @Property(str, notify=changed)
    def build(self) -> str:
        """The build chosen: the person's; else the one running when this card runs it (95.4: «Движок моделей» offers
        no change by itself); else the one this card wants."""
        running = self._update.get("build", "")
        if self._build:
            return self._build
        if running and running in (self._state.get("builds") or {}) and not self._why_not(running):
            return running
        return (self._state.get("build") or {}).get("build", "")

    @Property(str, notify=changed)
    def runningBuild(self) -> str:
        """(95.4) The kind of the llama.cpp running (cuda-13 | cuda-12 | vulkan | cpu | metal); '' - none known."""
        return self._update.get("build", "")

    @Property(str, notify=changed)
    def engineNow(self) -> str:
        """(95.4) «Движок моделей» in the settings: the build running, in words - and when this card cannot run it."""
        running = self.runningBuild
        if not running:
            return ""
        name = tr((self._state.get("builds") or {}).get(running) or running)
        why = self._why_not(running)
        if why:
            return tr("{build} — эта видеокарта её не умеет ({why}): AFO ставит подходящую", build=name, why=why)
        return tr("Стоит {build}", build=name)

    @Property(bool, notify=changed)
    def canReplace(self) -> bool:
        """(95.4) «Заменить»: another build chosen, one this card runs, and nothing being put now."""
        chosen = self.build
        return bool(self.runningBuild and chosen and chosen != self.runningBuild and not self._why_not(chosen)
                    and not self._updating and self.jobStatus not in ("downloading", "starting"))  # fmt: skip

    @Property(str, notify=changed)
    def memoryText(self) -> str:
        memory = self._state.get("memory") or {}
        if not memory:
            return ""
        page = (self._state.get("page_file") or {}).get("gib")
        text = tr("ОЗУ {gib} ГБ", gib=f"{memory.get('ram_total_gib', 0):g}".replace(".", ","))
        if page is None:
            return text
        return text + " · " + tr("файл подкачки ≈ {gib} ГБ", gib=f"{page:g}".replace(".", ","))

    @Property(str, notify=changed)
    def pageAdvice(self) -> str:
        return (self._state.get("page_file") or {}).get("advice", "")

    @Property(str, notify=changed)
    def picturesText(self) -> str:
        """What pictures and videos this computer can make (29.2), before the engine is there."""
        why = (self._state.get("pictures") or {}).get("why", "")
        return tr("Картинки и видео: {what}", what=why) if why else ""

    @Property(str, notify=changed)
    def engineText(self) -> str:
        if not self._state:
            return tr("Смотрю, что есть на этом компьютере…")
        engine = self._state.get("engine") or {}
        if self._state.get("answering"):
            return tr("llama-swap уже работает — движок ставить не нужно")
        if not self._state.get("needed"):
            return tr("Движок на месте: {start}", start=engine.get("start", ""))
        folder = self._state.get("folder", "")
        return tr("Движка для локальных моделей ещё нет. AFO скачает llama.cpp и llama-swap с их страниц на "
                  "GitHub (около 40–600 МБ, смотря по сборке) в {folder} и сам их запустит.",
                  folder=folder)  # fmt: skip

    @Property("QVariantMap", notify=changed)
    def status(self) -> dict:
        """The capsule's word (Д3.2) while the hub fetches the engine by itself (39.3): {text, short, percent, tip}; {}
        when it does not."""
        job = self._state.get("job") or {}
        if not fetched_by_itself(job):
            return {}
        total, done = job.get("total") or 0, job.get("done") or 0
        far = tr("{done} из {total}", done=amount(done), total=amount(total)) if total else ""
        if job["status"] == "starting":
            text = tip = tr("Запускаю движок…")
        else:
            text = (
                tr("Ставлю движок, который умеет эту видеокарту…")
                if job.get("update")  # (95.4) by itself
                else tr("Скачиваю программу для локальных моделей…")
            ) + (f" {far}" if far else "")
            # the tip in plain words (DirectorIssues 193б): «llama.cpp b8000 (…) и llama-swap v180» stood in it - the
            # programs and their numbers are the wizard's, under «Подробнее»
            tip = tr("Скачиваю движок — {far}", far=far) if far else tr("Скачиваю движок…")
        return {"text": text, "short": far or text, "percent": done / total if total else 0.0, "tip": tip}

    @Property(str, notify=changed)
    def jobStatus(self) -> str:
        return (self._state.get("job") or {}).get("status", "idle")

    @Property(str, notify=changed)
    def jobText(self) -> str:
        if self._updating:
            return tr("Скачиваю новую версию движка…")
        return job_text(self._state.get("job") or {})

    @Property(str, notify=changed)
    def jobFailed(self) -> str:
        """The line under «Не вышло» (DirectorIssues 193): what did not happen, in plain words - the hub's refusal
        («llama-swap не запустился: …», a port, an archive) waits under «Подробнее»."""
        job = self._state.get("job") or {}
        if job.get("status") != "failed":
            return ""
        return tr("Движок не обновлён") if job.get("update") else tr("Движок не установлен")

    @Property(float, notify=changed)
    def jobPercent(self) -> float:
        job = self._state.get("job") or {}
        return round(100 * (job.get("done") or 0) / job["total"], 1) if job.get("total") else 0.0

    @Property(list, notify=changed)
    def models(self) -> list:
        return model_rows(self._models)

    @Property(bool, notify=changed)
    def modelsLoading(self) -> bool:
        return self._models_loading

    # ================= actions =================

    @Slot()
    def load(self) -> None:
        """The hub looks at what local models need and says what it found. One question at a time (ВО24): the engine
        in, this was called and the wizard opened - which calls it as it opens - and the two looks at the hub together
        began two installs of Strata into one folder. Called while the hub has not answered, it goes once it has: the
        answer on its way may be older than what this call was about (the engine just in, the hub back after a
        break)."""
        if self.app.client is None:
            return
        if self._loading:
            self._load_again = True
            return
        client = self.app.client

        def looked() -> dict[str, Any]:  # in the background: the hub looks first (39.1), a hub without it says 404
            with contextlib.suppress(HubError):
                client.setup_check()
            return client.setup_state()

        def again() -> None:  # the one asked for meanwhile - unless the answer's own showing has asked since
            asked, self._load_again = self._load_again, False
            if asked and not self._loading:
                self.load()

        def failed(_error: Exception) -> None:  # the mark goes here too: left, nothing would ever be asked again
            self._loading = False
            again()

        def show(state: dict[str, Any]) -> None:
            self._loading = False
            self._state = state
            self.changed.emit()
            if not self._asked:
                self._asked = True
                fetching = fetched_by_itself(state.get("job") or {})  # the capsule says it, not the wizard (39.3)
                if state.get("needed") and not fetching and not self.app.settings.value(DISMISSED, False, bool):
                    self.openRequested.emit()
            if not state.get("needed") and not self._models and not self._models_loading:
                self._load_models()
            if not state.get("needed"):
                self._load_update()
            again()

        self._loading = self.app._call(looked, show, failed)

    def _load_update(self) -> None:
        def show(found: dict[str, Any]) -> None:
            self._update = found
            self.changed.emit()

        self.app._call(lambda: self.app.client.setup_update_info(), show, lambda _e: None)

    @Property(str, notify=changed)
    def updateText(self) -> str:
        """The llama.cpp build running against the one AFO was checked on (12в)."""
        found = self._update
        current, checked, state = found.get("current"), found.get("checked", ""), found.get("state")
        if not current:
            return ""
        if state == "checked":
            return tr("llama.cpp {current} — проверенная сборка: AFO проверена на ней.", current=current)
        if state == "older":
            return tr("llama.cpp {current} — есть версия новее, проверенная с AFO: {checked}. Она встанет рядом со "
                      "старой, настройки запуска моделей получат путь к новой (копия прежних — рядом).",
                      current=current, checked=checked)  # fmt: skip
        if state == "newer":
            return tr("llama.cpp {current} — новее проверенной {checked}: AFO на ней не проверялась. Сама AFO её не "
                      "заменит.", current=current, checked=checked)  # fmt: skip
        return ""

    @Property(bool, notify=changed)
    def updateAvailable(self) -> bool:
        """«Обновить движок»: the build running is older than the checked one."""
        return self._update.get("state") == "older" and not self._updating

    @Property(bool, notify=changed)
    def updateBack(self) -> bool:
        """«Поставить проверенную» (12в): the build running is newer than the checked one - by the person's word."""
        return self._update.get("state") == "newer" and not self._updating

    @Property(str, notify=changed)
    def checkedText(self) -> str:
        return tr("Поставить проверенную", checked=self._update.get("checked", ""))

    @Property(bool, notify=changed)
    def newestAvailable(self) -> bool:
        """«Поставить самую новую» (12г): GitHub has a build newer than the running one."""
        return bool(self._update.get("newest_newer")) and not self._updating

    @Property(str, notify=changed)
    def newestText(self) -> str:
        if not self._update.get("newest_newer"):
            return ""
        return tr("Новейшим моделям иногда нужна новая сборка llama.cpp. Самая новая сейчас — {latest}.",
                  latest=self._update.get("latest", ""))  # fmt: skip

    @Slot()
    def updateEngine(self) -> None:
        """«Обновить движок» and «Поставить проверенную»: the checked build."""
        self._put("checked")

    @Slot()
    def putNewest(self) -> None:
        """«Поставить самую новую» (12г, the user's word): only after a question - AFO was not checked on it. The
        build numbers are under the row's «Подробнее», not in the question (DirectorIssues 193)."""
        text = tr("Самая новая версия движка новее проверенной: AFO на ней не проверялась, что-то может работать "
                  "иначе. Она нужна, если новая модель не запускается на проверенной. Прежняя версия останется рядом, "
                  "вернуться можно кнопкой «Поставить проверенную».")  # fmt: skip
        self.app._ask(tr("Поставить самую новую версию движка?"), text, tr("Поставить самую новую"),
                      lambda yes: self._put("newest") if yes else None)  # fmt: skip

    def _put(self, target: str) -> None:
        """Another llama.cpp build (12в): «Скачиваю сборку…» at once, the buttons off; a second click while the hub
        has not answered sends nothing."""
        if self._updating:
            return
        self._updating = True
        self.changed.emit()

        def done(result: dict[str, Any]) -> None:
            self._updating = False
            self._state = {**self._state, "job": result.get("job") or {}}
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._updating = False
            self.changed.emit()
            self.app.show_error(tr("Движок не обновить: {error}", error=error))

        self.app.call_or_fail(lambda: self.app.client.setup_update(target), done, failed)

    def reserve_changed(self) -> None:
        """The memory reserve was changed in «Настройки → Модели»: the models recommended were judged with the old
        one - read again, once they have been read (the settings' audit, Н13: once in the window's life)."""
        if self._models or self._models_loading:
            self._load_models()

    def _load_models(self) -> None:
        self._models_loading = True
        self.changed.emit()

        def show(data: dict[str, Any]) -> None:
            self._models, self._models_loading = data.get("models") or {}, False
            self.changed.emit()

        def failed(_error: Exception) -> None:
            self._models_loading = False
            self.changed.emit()

        self.app._call(lambda: self.app.client.setup_models(), show, failed)

    @Slot(str)
    def setBuild(self, build: str) -> None:
        why = self._why_not(build)
        if why:  # (95.3) not chosen: its models would not start - said why
            self.app.show_error(tr("Этот вариант не подходит: {why}", why=why))
            return
        self._build = build
        self.changed.emit()

    @Slot()
    def replaceEngine(self) -> None:
        """(95.4, the user's word 2026-12-16) «Заменить» in «Настройки → Модели»: the chosen build of the checked
        version beside the running one, the models' settings pointed at it."""
        if not self.canReplace:
            return
        build = self.build
        self._updating = True
        self.changed.emit()

        def done(result: dict[str, Any]) -> None:
            self._updating = False
            self._state = {**self._state, "job": result.get("job") or {}}
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._updating = False
            self.changed.emit()
            self.app.show_error(tr("Движок не заменить: {error}", error=error))

        self.app.call_or_fail(lambda: self.app.client.setup_update("checked", build), done, failed)

    @Slot()
    def installEngine(self) -> None:
        build = self.build

        def done(result: dict[str, Any]) -> None:
            self._state = {**self._state, "job": result.get("job") or {}}
            self.changed.emit()

        self.app.call_or_fail(lambda: self.app.client.setup_engine(build), done,
                              lambda e: self.app.show_error(tr("Движок не поставить: {error}", error=e)))  # fmt: skip

    @Slot()
    def cancelEngine(self) -> None:
        self.app._call(lambda: self.app.client.setup_cancel(), lambda _r: None, lambda _e: None)

    @Slot(str)
    def installModel(self, purpose: str) -> None:
        row = next((r for r in model_rows(self._models) if r["id"] == purpose), None)
        if row and row["canInstall"]:
            self.app.install_view.startInstall(row["repo"], row["quant"])

    @Slot()
    def dismiss(self) -> None:
        """«Позже»: it does not open by itself again (Settings opens it)."""
        self.app.settings.setValue(DISMISSED, True)

    def on_event(self, kind: str, payload: dict[str, Any]) -> None:
        job = payload.get("job")
        if job is not None:
            self._state = {**self._state, "job": job}
            if kind == "setup.changed" and job.get("status") == "done":
                self.load()  # the engine is there now: the first models
                self.app.load_models()
                if job.get("auto") and not self.app.settings.value(OFFERED, False, bool):
                    self.app.settings.setValue(OFFERED, True)  # once: «Позже» was about the engine by hand (39.3)
                    self.modelsRequested.emit()
            self.changed.emit()
