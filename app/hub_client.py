"""The app's side of the hub (D31): find the running hub or start it, then call its REST API with the app token.

The calls are blocking (httpx); the window runs them off the GUI thread (app/tasks.py). The hub runs as its own
process and keeps running when the window closes (D2).
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from common.i18n import N_, tr
from common.paths import DataPaths, data_paths
from hub.locate import START_TIMEOUT_S, HubUnavailable, hub_address, probe, running_hub, wanted_port

__all__ = ["HubClient", "HubError", "connect", "hub_address", "probe", "wanted_port"]

log = logging.getLogger("app.hub")

LONG_S = 30.0  # a request given more than the usual 30 s is a long wait (0.1.16 step 9б)
PRUNE_WAIT_S = 600.0  # «Очистить старое сейчас» on a big store (Н51)
DOCUMENT_WAIT_S = 660.0  # a message with a document the hub reads by its path (71.7): its reading's own limit and more
RESTART_WAIT_S = 90.0  # llama-swap stopped and started again, its answer waited for (Н10)


class HubError(Exception):
    """A hub call failed; the message is fit to show to the user. `code` and `data` come with errors the app
    acts on (e.g. code "budget_exceeded" with the budgets and whether the user may still send); `status` - the HTTP
    status, when the hub answered at all."""

    def __init__(self, message: str, *, code: str | None = None, data: dict | None = None,
                 status: int | None = None):  # fmt: skip
        super().__init__(message)
        self.code = code
        self.data = data or {}
        self.status = status


FIELDS = {  # (the settings' audit, Н32) the fields a person fills, by the names the hub's answer gives them
    "value": N_("значение"), "password": N_("пароль"), "port": N_("порт"), "imap_port": N_("порт IMAP"),
    "smtp_port": N_("порт SMTP"), "name": N_("имя"), "host": N_("адрес"), "address": N_("адрес"), "path": N_("путь"),
    "title": N_("название"), "prompt": N_("запрос"), "target": N_("команда"), "env": N_("переменные"),
    "instructions": N_("инструкции"), "width": N_("ширина"), "height": N_("высота"), "login": N_("логин"),
    "text": N_("текст"), "goal": N_("цель"),
}  # fmt: skip


def _misfit(detail: list) -> str:
    """The hub's answer to a request that does not fit its route (422) in a line for a person: «prompt: String should
    have at most 4000 characters; width: …» - each field and what is wrong with it. The answer is a list of {loc,
    msg}; shown as Python writes a list it was no words at all (the Studio's audit, Б12)."""
    said = []
    for error in detail:
        if not isinstance(error, dict):
            said.append(str(error))
            continue
        where = [str(part) for part in error.get("loc") or ()]
        if where and where[0] in ("body", "query", "path", "header"):  # where in the request: not the person's word
            del where[0]
        field, what = (
            ".".join(tr(FIELDS[part]) if part in FIELDS else part for part in where),
            str(error.get("msg") or ""),
        )
        said.append(f"{field}: {what}" if field and what else field or what)
    return "; ".join(part for part in said if part)


def _unlock(ticket: str) -> dict[str, str]:
    """The connections' unlock ticket (D13), when the window has one."""
    return {"X-LocalChat-Unlock": ticket} if ticket else {}


class HubClient:
    def __init__(self, base_url: str, token: str, http: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}
        self.token = token
        # tests pass Starlette's TestClient here; it is an httpx.Client too
        self._http = http or httpx.Client(base_url=self.base_url, timeout=httpx.Timeout(LONG_S, connect=3.0))
        # around a long request (0.1.16 step 9б): the window gives its thread's place to the others meanwhile
        # (`Background.waiting`); the client knows nothing of Qt
        self.long_wait: Callable[[], contextlib.AbstractContextManager] = contextlib.nullcontext

    @property
    def events_url(self) -> str:
        return "ws" + self.base_url.removeprefix("http") + "/v1/events"

    def close(self) -> None:
        self._http.close()

    def _call(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        params: dict | None = None,
        headers: dict | None = None,
        timeout: float | None = None,
    ) -> Any:
        """`timeout`: seconds for a request known to take long (a local model loading from disk)."""
        extra = {"timeout": httpx.Timeout(timeout, connect=3.0)} if timeout else {}
        try:
            with self._waiting(timeout):
                response = self._http.request(method, path, json=body, params=params,
                                              headers={**self._headers, **(headers or {})}, **extra)  # fmt: skip
        except httpx.HTTPError as exc:
            raise HubError(tr("хаб не отвечает ({error})", error=exc)) from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = response.text[:300]
            status = response.status_code
            if isinstance(detail, dict):
                raise HubError(str(detail.get("message") or detail), code=detail.get("code"), data=detail,
                               status=status)  # fmt: skip
            if isinstance(detail, list):
                detail = _misfit(detail)
            raise HubError(str(detail or f"HTTP {status}"), status=status)
        return response.json() if response.content else None

    def _raw(self, method: str, path: str, timeout: float | None = None) -> bytes:
        """A response's bytes as they are (a picture); refused - the hub's words (56), when it gives them, and the
        HTTP status (the Studio's audit, А6: «no such file», 404, was not told from a lost link)."""
        extra = {"timeout": httpx.Timeout(timeout, connect=3.0)} if timeout else {}
        try:
            with self._waiting(timeout):
                response = self._http.request(method, path, headers=self._headers, **extra)
        except httpx.HTTPError as exc:
            raise HubError(tr("хаб не отвечает ({error})", error=exc)) from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail")
            except ValueError, AttributeError:
                detail = None
            status = response.status_code
            raise HubError(str(detail) if isinstance(detail, str) and detail else f"HTTP {status}", status=status)
        return response.content

    def _waiting(self, timeout: float | None) -> contextlib.AbstractContextManager:
        """`long_wait` for a request given longer than the usual 30 s; nothing for the others."""
        return self.long_wait() if timeout and timeout > LONG_S else contextlib.nullcontext()

    # --- models and the machine ---

    def models(self) -> list[dict]:
        return self._call("GET", "/v1/models")["models"]

    def sync_models(self) -> dict:
        return self._call("POST", "/v1/models/sync")

    def unload_local(self) -> dict:
        return self._call("POST", "/v1/models/unload")

    # --- the models' settings (stage 8, D39) ---

    def model_settings(self, model_id: str) -> dict:
        """'' - the general row (the system prompt for every model)."""
        return self._call("GET", "/v1/model_settings", params={"model_id": model_id})

    def save_model_settings(self, model_id: str, settings: dict) -> dict:
        return self._call("PUT", "/v1/model_settings", {"model_id": model_id, "settings": settings})

    def revert_model_settings(self, model_id: str, version: int) -> dict:
        return self._call("POST", "/v1/model_settings/revert", {"model_id": model_id, "version": version})

    # --- a local model's launch settings in llama-swap (stage 8.5) ---

    def llama_models(self) -> dict:
        return self._call("GET", "/v1/llama/models")

    def change_llama_model(self, model_id: str, changes: dict) -> dict:
        return self._call("PUT", f"/v1/llama/models/{model_id}", {"changes": changes}, timeout=60)

    def trial_llama_model(self, model_id: str) -> dict:
        """The model loads with its settings first (minutes from a disk): the window waits as long as the hub."""
        return self._call("POST", f"/v1/llama/models/{model_id}/trial", timeout=330)

    # --- «Проверить систему» and the logs for support (10.6) ---

    def support_check(self) -> dict:
        return self._call("GET", "/v1/support/check", timeout=60)

    def support_report(self) -> dict:
        return self._call("POST", "/v1/support/report", timeout=120)

    # --- the first-run wizard (10.2): this computer, the engine from GitHub, the first models ---

    def setup_state(self) -> dict:
        return self._call("GET", "/v1/setup", timeout=30)

    def setup_models(self) -> dict:
        return self._call("GET", "/v1/setup/models", timeout=90)

    def setup_check(self) -> dict:
        """The window has come: the hub looks at what local models need, and fetches AFO's own engine (39.1)."""
        return self._call("POST", "/v1/setup/check", timeout=30)

    def setup_engine(self, build: str = "") -> dict:
        return self._call("POST", "/v1/setup/engine", {"build": build}, timeout=30)

    def setup_update_info(self) -> dict:
        return self._call("GET", "/v1/setup/update", timeout=30)

    def setup_update(self, target: str = "checked", build: str = "") -> dict:
        """Another llama.cpp beside the running one (12б): "checked" - the build AFO was checked on, "newest"; `build`
        - another build of the checked version (95.4: «Движок моделей» in the settings)."""
        return self._call("POST", "/v1/setup/update", {"target": target, **({"build": build} if build else {})},
                          timeout=30)  # fmt: skip

    def setup_cancel(self) -> dict:
        return self._call("POST", "/v1/setup/engine/cancel")

    # --- local models from Hugging Face (10.1, D37): the hub downloads, writes the config, tries the model ---

    def install_system(self) -> dict:
        return self._call("GET", "/v1/install/system")

    def install_reserve(self, vram_gib: float, ram_gib: float) -> dict:
        """The memory a model may not count on (38.3); this computer as an install sees it after."""
        return self._call("PUT", "/v1/install/reserve", {"vram_gib": vram_gib, "ram_gib": ram_gib})

    def install_catalog(self) -> dict:
        return self._call("GET", "/v1/install/catalog", timeout=90)

    def install_pictures(self) -> dict:
        return self._call("GET", "/v1/install/pictures", timeout=90)

    def install_pictures_start(self, spec: dict) -> dict:
        return self._call("POST", "/v1/install/pictures", spec, timeout=60)

    def install_strata(self) -> dict:
        """AFO's own Strata and the models it installs through it (45.2в): {ready, models}."""
        return self._call("GET", "/v1/install/strata", timeout=60)

    def install_strata_start(self, spec: dict) -> dict:
        return self._call("POST", "/v1/install/strata", spec, timeout=60)

    def strata_settings(self, model_id: str, changes: dict) -> dict:
        """(45.1в) An installed Strata model's settings: Strata prepares it again, an install's job shows how."""
        return self._call("PUT", f"/v1/install/strata/{model_id}", {"changes": changes}, timeout=60)

    def install_picture_repo(self, repo: str, fresh: bool = False) -> dict:
        """A found model that draws, of a family AFO knows (47.5): its variants judged with the family's parts;
        `fresh` («Проверить снова», portion 7) - whether a part is closed, asked of Hugging Face again."""
        return self._call("GET", f"/v1/install/pictures/repo/{repo}", params={"fresh": "true"} if fresh else None,
                          timeout=60)  # fmt: skip

    def visual_models(self) -> dict:
        return self._call("GET", "/v1/visual/models")

    def visual_draw(self, spec: dict) -> dict:
        return self._call("POST", "/v1/visual/images", spec)

    def visual_own(self, model_id: str, values: dict | None) -> dict:
        """A picture or video model's own settings; None - as it was installed («Как было»)."""
        path = f"/v1/visual/models/{quote(model_id, safe='')}/own"
        return self._call("DELETE", path) if values is None else self._call("PUT", path, values)

    def visual_jobs(self, limit: int = 30) -> dict:
        return self._call("GET", "/v1/visual/jobs", params={"limit": limit})

    def visual_job(self, job_id: str) -> dict:
        return self._call("GET", f"/v1/visual/jobs/{job_id}")

    def visual_cancel(self, job_id: str) -> dict:
        return self._call("POST", f"/v1/visual/jobs/{job_id}/cancel")

    def visual_delete(self, job_id: str) -> dict:
        """A picture or a video of the Studio deleted for good, with its files (2026-11-25)."""
        return self._call("DELETE", f"/v1/visual/jobs/{job_id}")

    def visual_file(self, job_id: str) -> bytes:
        """A picture's PNG."""
        return self._raw("GET", f"/v1/visual/jobs/{job_id}/file")

    def visual_video(self, spec: dict) -> dict:
        """A video asked for (29.8б): {prompt, model, shape, seconds, hd, seed, conversation_id}."""
        return self._call("POST", "/v1/visual/videos", spec)

    def visual_mp4(self, job_id: str) -> bytes:
        """A video's MP4 (29.8в): the first one fetches ffmpeg in the hub - minutes on a slow line."""
        return self._raw("GET", f"/v1/visual/jobs/{job_id}/mp4", timeout=900)

    def visual_improve(self, spec: dict) -> dict:
        """«Улучшить ролик» (54.5): {from_job | film, size: sharp | detail | None, motion: fps60 | slow2 | slow4 |
        None, select: {share, x, y} - (56) only the object clicked} - a job of the Studio's queue."""
        return self._call("POST", "/v1/visual/improve", spec)

    def improve_frame(self, target: dict, share: float) -> bytes:
        """(56) «Только предмет»: a frame of the video to be improved ({from_job | film}), `share` of its length - a
        JPEG to click the object on; the first one may fetch ffmpeg in the hub."""
        query = urlencode({**target, "share": f"{share:.4f}"})
        return self._raw("GET", f"/v1/visual/improve/frame?{query}", timeout=900)

    def improve_outline(self, target: dict, share: float, x: float, y: float, more: tuple = ()) -> bytes:
        """(63.3б) What a click picks, before the video is made: that frame with the object at (x, y) - shares of
        the frame - as it is and the rest darkened, a JPEG. The hub's SAM 2.1 looks at the one frame on the
        processor: seconds - the first time longer, its Python read from the disk. (63.3в) `more` - the further
        clicks on the frame, (x, y, keep) each: picked too, or taken away."""
        further = ";".join(f"{mx:.4f},{my:.4f},{int(bool(keep))}" for mx, my, keep in more)
        query = urlencode({**target, "share": f"{share:.4f}", "x": f"{x:.4f}", "y": f"{y:.4f}",
                           **({"more": further} if further else {})})  # fmt: skip
        return self._raw("GET", f"/v1/visual/improve/outline?{query}", timeout=900)

    def improve_depth(self, target: dict, share: float) -> bytes:
        """(63.3е) What «Перерисовать всё» draws by, before the video is made: the depth of that frame - gray, near
        bright -, a JPEG. The hub's «Глубина кадра» looks at the one frame on the processor."""
        query = urlencode({**target, "share": f"{share:.4f}"})
        return self._raw("GET", f"/v1/visual/improve/depth?{query}", timeout=900)

    def enhance(self) -> dict:
        """The parts that improve a video (54.2): RIFE, Real-ESRGAN, RelayVSR - ready, loading, missing,
        unavailable (why)."""
        return self._call("GET", "/v1/enhance")

    def install_enhance(self, part: str, licence_ok: bool = False) -> dict:
        """«Скачать»: the part's program and model, in the background (enhance.changed). `licence_ok` (62) - the
        person's «Понимаю, скачать» for a licence that forbids commercial use."""
        return self._call("POST", f"/v1/enhance/parts/{part}", {"licence_ok": True} if licence_ok else None)

    def stop_enhance(self, part: str) -> dict:
        return self._call("POST", f"/v1/enhance/parts/{part}/stop", timeout=60)

    def remove_enhance(self, part: str) -> dict:
        return self._call("DELETE", f"/v1/enhance/parts/{part}", timeout=60)

    def visual_picture(self, blob: str) -> bytes:
        """A picture a chat holds (29.6), by its sha256."""
        return self._raw("GET", f"/v1/visual/pictures/{blob}")

    def visual_picture_mp4(self, blob: str) -> bytes:
        """A video a chat holds, as MP4 (48.12: its card plays it) - made by the hub's ffmpeg, as a job's is."""
        return self._raw("GET", f"/v1/visual/pictures/{blob}/mp4", timeout=900)

    def films(self) -> dict:
        """«Режиссёр» (50.8): the films, the newest first, each with its scenes."""
        return self._call("GET", "/v1/films")

    def film(self, film_id: str) -> dict:
        return self._call("GET", f"/v1/films/{film_id}")

    def film_wait(self, film_id: str) -> dict:
        """(64.5) How long its shooting and its joining are going to take by this computer's own measures."""
        return self._call("GET", f"/v1/films/{film_id}/wait")

    def new_film(self, spec: dict) -> dict:
        """A film begun: {idea, seconds, shape, director, model, voice, music, music_words} and the product's
        photo - photo_png (base64), from_job or from_blob."""
        return self._call("POST", "/v1/films", spec)

    def update_film(self, film_id: str, fields: dict) -> dict:
        """Only what is named changes: idea, seconds, shape, director, model, fade, checks (51.1: the look at each
        scene filmed), the photo (`photo: ""` - none), the added sound (53: voice, music, music_words,
        music_path - the user's own file)."""
        return self._call("PATCH", f"/v1/films/{film_id}", fields)

    def delete_film(self, film_id: str) -> dict:
        return self._call("DELETE", f"/v1/films/{film_id}")

    def write_film(self, film_id: str) -> dict:
        """«Собрать сценарий»: the film as it begins to be written - the scenes come with film.changed."""
        return self._call("POST", f"/v1/films/{film_id}/storyboard")

    def advise_film(self, film_id: str) -> dict:
        """(64.12) «Совет режиссёра»: the film as the director begins to think of it - its `advice` comes with
        film.changed."""
        return self._call("POST", f"/v1/films/{film_id}/advice")

    def update_scene(self, film_id: str, n: int, fields: dict) -> dict:
        """A scene changed by hand - only what is named: words, prompt, mode, seconds, seed, sound_words, say."""
        return self._call("PUT", f"/v1/films/{film_id}/scenes/{n}", fields)

    def choose_take(self, film_id: str, n: int, job_id: str) -> dict:
        """(63.1а) Another of the scene's takes is its clip from now on: the film as it is then."""
        return self._call("POST", f"/v1/films/{film_id}/scenes/{n}/take", {"job": job_id})

    def shoot_film(self, film_id: str, scene: int | None = None) -> dict:
        """«Снять всё» and «Продолжить»; `scene` - «Переснять» that one."""
        return self._call("POST", f"/v1/films/{film_id}/shoot", {"scene": scene})

    def rewrite_scene(self, film_id: str, n: int, wish: str) -> dict:
        """(63.1д) A scene written anew by the person's wish, in their own words: the film as the director begins -
        the scene comes with film.changed."""
        return self._call("POST", f"/v1/films/{film_id}/scenes/{n}/rewrite", {"wish": wish})

    def look_scene(self, film_id: str, n: int) -> dict:
        """(63.1в) «Проверить сцену»: the film as the director's look at the scene's take begins - what it said
        comes with film.changed; nothing is filmed anew."""
        return self._call("POST", f"/v1/films/{film_id}/scenes/{n}/look")

    def shoot_proposed(self, film_id: str, scene: int) -> dict:
        """(63.1б) «Переснять по описанию режиссёра»: the scene filmed by what the look proposed for it."""
        return self._call("POST", f"/v1/films/{film_id}/shoot", {"scene": scene, "proposed": True})

    def stop_film(self, film_id: str) -> dict:
        """«Стоп»: the answer comes once the film has stopped - a scene's engine takes a moment."""
        return self._call("POST", f"/v1/films/{film_id}/stop", timeout=60)

    def join_film(self, film_id: str, fade: float | None = None) -> dict:
        """«Собрать ролик»: the film as it begins to be joined - the file comes with film.changed."""
        return self._call("POST", f"/v1/films/{film_id}/join", {"fade": fade})

    def film_file(self, film_id: str) -> bytes:
        """The joined film, an MP4."""
        return self._raw("GET", f"/v1/films/{film_id}/file")

    def film_photo(self, film_id: str) -> bytes:
        """The product's photo, a PNG."""
        return self._raw("GET", f"/v1/films/{film_id}/photo")

    def sound(self) -> dict:
        """A film's added sound (53.2): the engine, its parts - voice, music, effects: ready, loading, missing - and
        the narrator's voices."""
        return self._call("GET", "/v1/sound")

    def install_sound(self, part: str, licence_ok: bool = False) -> dict:
        """«Скачать»: the engine the first time, and the part's model - in the background (sound.changed).
        `licence_ok` (62) - as `install_enhance`'s."""
        return self._call("POST", f"/v1/sound/parts/{part}", {"licence_ok": True} if licence_ok else None)

    def stop_sound(self, part: str) -> dict:
        """A part's download stopped; what came stays for the next time."""
        return self._call("POST", f"/v1/sound/parts/{part}/stop", timeout=60)

    def remove_sound(self, part: str) -> dict:
        return self._call("DELETE", f"/v1/sound/parts/{part}", timeout=60)

    def say_again(self, film_id: str, n: int) -> dict:
        """(63.2в) «Озвучить заново»: the scene's line gets its next reading when the film is joined."""
        return self._call("POST", f"/v1/films/{film_id}/scenes/{n}/say")

    def tune_film(self, film_id: str) -> dict:
        """(63.2б) «Сделать и послушать»: {film, tune} - the film's music's file when it is there already, else ''
        and the film as its making begins (film.tune says when it is made)."""
        return self._call("POST", f"/v1/films/{film_id}/music")

    # «Аудио» in the Studio («Стабилизация», portion 5): pieces of sound of their own (sound.piece)

    def sound_pieces(self, limit: int = 50) -> dict:
        return self._call("GET", "/v1/sound/pieces", params={"limit": limit})

    def make_sound(self, spec: dict) -> dict:
        """{kind: voice | music | effect, words, voice, seconds} - into the hub's queue."""
        return self._call("POST", "/v1/sound/pieces", spec)

    def cancel_sound(self, piece_id: str) -> dict:
        return self._call("POST", f"/v1/sound/pieces/{piece_id}/cancel", timeout=60)

    def remove_sound_piece(self, piece_id: str) -> dict:
        return self._call("DELETE", f"/v1/sound/pieces/{piece_id}", timeout=60)

    # a file by its link (63.5): the hub fetches it into the data folder (fetch.changed)

    def transcribe(self, path: str, language: str = "") -> dict:
        """(68.2) The words of a recording the person made - {text, language, model}; the recording goes to the hub on
        this computer and is not kept there. '' - the window's language."""
        data = base64.b64encode(Path(path).read_bytes()).decode("ascii")
        return self._call("POST", "/v1/sound/transcribe", {"data": data, "language": language}, timeout=180)

    def quick(self, text: str, action: str = "", words: str = "", model: str = "") -> dict:
        """(67.2) A question asked once, no chat kept - the overlay's: {id, model_id, name}; its answer comes in the
        events `quick.*`. `model` '' - the hub picks (67.3)."""
        return self._call("POST", "/v1/quick", {"text": text, "action": action, "words": words, "model": model})

    def cancel_quick(self, quick_id: str) -> dict:
        return self._call("POST", f"/v1/quick/{quick_id}/cancel")

    def quick_chat(self, quick_id: str) -> dict:
        """(67.6) «Открыть в чате»: {conversation_id, created} - made once, the model not asked again."""
        return self._call("POST", f"/v1/quick/{quick_id}/chat")

    def privacy(self) -> dict:
        """(67.0) {local_only}: «Только локальные модели» - no request of the hub goes to a cloud model."""
        return self._call("GET", "/v1/privacy")

    def set_privacy(self, local_only: bool) -> dict:
        return self._call("PUT", "/v1/privacy", {"local_only": bool(local_only)})

    def dictation(self) -> dict:
        """(68.6) The dictation's language ('' - the window's), the person's own words [{heard, written}] and the
        languages to choose, each with the part of the engine of sound that hears it."""
        return self._call("GET", "/v1/sound/dictation")

    def set_dictation(self, language: str | None = None, words: list[dict] | None = None) -> dict:
        """The language, the words (whole) or both; the hub says what is wrong with a word in words."""
        body = {"language": language, "words": words}
        return self._call("PUT", "/v1/sound/dictation", {k: v for k, v in body.items() if v is not None})

    def fetch_link(self, url: str, kind: str = "file", fetch_id: str = "") -> dict:
        """A file's fetch begun: {id, url, kind, name, got, total, state - loading | done | failed, error, path,
        picture}. `kind` - file | picture | music: how large it may be; `fetch_id` (32 hex) - the window's own name
        for it. What is no link to a file is refused at once, in words."""
        return self._call("POST", "/v1/fetches", {"url": url, "kind": kind, "id": fetch_id})["fetch"]

    def fetch_state(self, fetch_id: str) -> dict:
        return self._call("GET", f"/v1/fetches/{fetch_id}")["fetch"]

    def drop_fetch(self, fetch_id: str) -> dict:
        """Taken away: one going on is stopped, the file gone from the disk."""
        return self._call("DELETE", f"/v1/fetches/{fetch_id}", timeout=60)

    def install_search(self, query: str, *, task: str = "", size: str = "", sort: str = "downloads",
                       plain: bool = False, build: str = "", language: str = "", license: str = "",
                       author: str = "") -> dict:  # fmt: skip
        """Hugging Face at large (32.5): words (none: the most popular), what for, size, order, none unrestricted;
        (41.2) how the model is built, its language, its licence, who put the files there."""
        params = {
            "q": query,
            "task": task,
            "size": size,
            "sort": sort,
            "plain": "true" if plain else "false",
            "build": build,
            "language": language,
            "license": license,
            "author": author,
        }
        return self._call("GET", "/v1/install/search", params=params, timeout=60)

    def install_repo(self, repo: str, fresh: bool = False) -> dict:
        """`fresh` («Проверить снова», portion 7): the repository and whether it is closed, asked again."""
        return self._call("GET", f"/v1/install/repo/{repo}", params={"fresh": "true"} if fresh else None,
                          timeout=60)  # fmt: skip

    def install(self, spec: dict) -> dict:
        return self._call("POST", "/v1/install", spec, timeout=60)

    def install_jobs(self) -> dict:
        return self._call("GET", "/v1/install/jobs")

    def install_act(self, job_id: str, action: str) -> dict:
        return self._call("POST", f"/v1/install/jobs/{job_id}/{action}")

    def install_trial(self) -> dict:
        """«Пробный запуск» (34.5): the models added and not tried, one after another in the order added."""
        return self._call("POST", "/v1/install/trial")

    def install_trial_stop(self) -> dict:
        return self._call("POST", "/v1/install/trial/stop")

    def install_forget(self, job_id: str) -> dict:
        return self._call("DELETE", f"/v1/install/jobs/{job_id}")

    def install_found(self) -> dict:
        """The models found on the drives (15.1): {job, at, models: [{name, path, size, verdict, words,
        in_config…}]}."""
        return self._call("GET", "/v1/install/found")

    def install_scan(self) -> dict:
        return self._call("POST", "/v1/install/found/scan")

    def install_scan_cancel(self) -> dict:
        return self._call("POST", "/v1/install/found/cancel")

    def install_local(self, path: str, projector: str = "", name: str = "") -> dict:
        """A model already on this computer into llama-swap's config, where it lies; `name` - the list's (Ollama's own,
        34.2), its id comes from it."""
        return self._call("POST", "/v1/install/local", {"path": path, "projector": projector, "name": name[:120]})

    # --- launch settings by measurement (15.2) ---

    def tune_state(self) -> dict:
        """{job: {status, model_id, done, total, queue}, results: {model id: {status, before, after, settings, at}},
        auto}."""
        return self._call("GET", "/v1/tune")

    def tune(self, model_id: str) -> dict:
        return self._call("POST", f"/v1/tune/{model_id}")

    def tune_all(self) -> dict:
        return self._call("POST", "/v1/tune/all")

    def tune_cancel(self) -> dict:
        return self._call("POST", "/v1/tune/cancel")

    def set_tune_auto(self, on: bool) -> dict:
        return self._call("PUT", "/v1/tune", {"auto": on})

    def speed_up(self, model_id: str) -> dict:
        """«Ускорить» (42.5): the draft model downloaded if there is one, then the model's tuning at once."""
        return self._call("POST", f"/v1/install/speedup/{model_id}")

    def speedup_state(self) -> dict:
        """{drafting: {model_id, name, done, total} | {model_id, looking} | {model_id, error} | {}, draftings: each
        model's own of those (portion 2, step 6; an older hub - none)}."""
        return self._call("GET", "/v1/install/speedup")

    # --- the graphics card for models (43.6-43.7) ---

    def gpu(self) -> dict:
        """{available, on, integrated, card, programs: [{exe, name, mib, where, why}], freed_mib}."""
        return self._call("GET", "/v1/gpu")

    def set_gpu(self, on: bool) -> dict:
        return self._call("PUT", "/v1/gpu", {"on": on})

    def gpu_choose(self, exe: str, where: str) -> dict:
        """The person's choice for a program: "card", "integrated", "" (AFO decides)."""
        return self._call("PUT", "/v1/gpu/programs", {"exe": exe, "where": where})

    def gpu_give_back(self) -> dict:
        """«Вернуть как было»: {given_back, left, state}."""
        return self._call("POST", "/v1/gpu/give-back")

    def gpu_continue(self) -> dict:
        """«Продолжить» (48.9д): the card given by «Выгрузить» is everyone's again - {card: {given, studio_held}}."""
        return self._call("POST", "/v1/gpu/continue")

    def install_remove(self, model_id: str) -> dict:
        return self._call("DELETE", f"/v1/install/models/{model_id}", timeout=60)

    def restore_llama(self, backup: str) -> dict:
        return self._call("POST", "/v1/llama/restore", {"backup": backup}, timeout=60)

    def export_model_settings(self) -> dict:
        return self._call("GET", "/v1/model_settings/export")

    def import_model_settings(self, data: dict) -> dict:
        return self._call("POST", "/v1/model_settings/import", {"data": data})

    # --- all the settings in one file (D46, 13.10) ---

    def export_settings(self) -> dict:
        return self._call("GET", "/v1/settings/export")

    def preview_settings(self, data: dict, parts: list[str] | None, ticket: str = "", builtin: str = "") -> dict:
        return self._call("POST", "/v1/settings/import/preview", {"data": data, "parts": parts, "builtin": builtin},
                          headers=_unlock(ticket))  # fmt: skip

    def import_settings(self, data: dict, parts: list[str] | None, ticket: str = "", builtin: str = "") -> dict:
        return self._call("POST", "/v1/settings/import", {"data": data, "parts": parts, "builtin": builtin},
                          headers=_unlock(ticket), timeout=60)  # fmt: skip

    # (80) packs of settings; named instruction presets
    def builtin_packs(self) -> dict:
        return self._call("GET", "/v1/settings/packs")

    def build_pack(self, body: dict) -> dict:
        return self._call("POST", "/v1/settings/pack", body)

    def instruction_presets(self) -> dict:
        return self._call("GET", "/v1/settings/presets")

    def set_instruction_presets(self, presets: list[dict]) -> dict:
        return self._call("PUT", "/v1/settings/presets", {"presets": presets})

    # --- the autonomous agent (stage 9) ---

    def start_autonomous(self, body: dict) -> dict:
        return self._call("POST", "/v1/runs/autonomous", body)

    # --- «Песочница» (D17, 9.4b): what a chat changed in its worktree ---

    # --- the proving ground and the models' exam (stage 12, D45) ---

    def proving_tasks(self) -> list[dict]:
        return self._call("GET", "/v1/proving/tasks")["tasks"]

    def proving_try(self, task_id: str, model_id: str) -> dict:
        return self._call("POST", "/v1/proving/try", {"task_id": task_id, "model_id": model_id}, timeout=120)["run"]

    def proving_runs(self) -> list[dict]:
        return self._call("GET", "/v1/proving/runs")["runs"]

    def delete_proving_run(self, run_id: str) -> None:
        self._call("DELETE", f"/v1/proving/runs/{run_id}")

    def proving_exams(self) -> list[dict]:
        return self._call("GET", "/v1/proving/exams")["exams"]

    def start_exam(self, model_ids: list[str], task_ids: list[str], judge: bool) -> dict:
        return self._call("POST", "/v1/proving/exams", {"model_ids": model_ids, "task_ids": task_ids,
                                                        "judge": judge})["exam"]  # fmt: skip

    def stop_exam(self, exam_id: str) -> dict:
        return self._call("POST", f"/v1/proving/exams/{exam_id}/stop")["exam"]

    def delete_exam(self, exam_id: str) -> None:
        self._call("DELETE", f"/v1/proving/exams/{exam_id}", timeout=120)

    # --- a chat's goal (stage 11, D44) ---

    def goal(self, conversation_id: str) -> dict:
        return self._call("GET", f"/v1/conversations/{conversation_id}/goal")

    def set_goal(self, conversation_id: str, contract: dict) -> dict:
        return self._call("PUT", f"/v1/conversations/{conversation_id}/goal", contract)["goal"]

    def draft_goal(self, conversation_id: str, text: str, model_id: str) -> dict:
        # a local model may load from disk first
        return self._call("POST", f"/v1/conversations/{conversation_id}/goal/draft",
                          {"text": text, "model_id": model_id}, timeout=600)  # fmt: skip

    def pause_goal(self, conversation_id: str) -> dict:
        return self._call("POST", f"/v1/conversations/{conversation_id}/goal/pause")["goal"]

    def resume_goal(self, conversation_id: str, limits: dict | None = None) -> dict:
        return self._call("POST", f"/v1/conversations/{conversation_id}/goal/resume",
                          {"limits": limits} if limits else None)["goal"]  # fmt: skip

    def accept_goal_tests(self, conversation_id: str) -> dict:
        return self._call("POST", f"/v1/conversations/{conversation_id}/goal/accept_tests")["goal"]

    def clear_goal(self, conversation_id: str) -> dict:
        return self._call("DELETE", f"/v1/conversations/{conversation_id}/goal")["goal"]

    def set_milestones(self, conversation_id: str, titles: list[str]) -> dict:
        """The stages in place of those not done yet (11.5)."""
        return self._call("PUT", f"/v1/conversations/{conversation_id}/goal/milestones", {"milestones": titles})["goal"]

    def steer_goal(self, conversation_id: str, text: str) -> dict:
        return self._call("POST", f"/v1/conversations/{conversation_id}/goal/steer", {"text": text})

    def sandbox(self, conversation_id: str) -> dict:
        return self._call("GET", f"/v1/conversations/{conversation_id}/sandbox")

    def chat_folder(self, conversation_id: str) -> dict:
        """What Claude Code made in a chat with no project (31.7): {path, files, count, truncated}."""
        return self._call("GET", f"/v1/conversations/{conversation_id}/folder")

    def apply_sandbox(self, conversation_id: str, project_id: str, files: list[str] | None = None,
                      hunks: dict[str, list[int]] | None = None) -> dict:  # fmt: skip
        """All the sandbox's files, or only those ticked (17.1) - of a file in `hunks`, those hunks (17.4)."""
        body = {**({"files": files} if files is not None else {}), **({"hunks": hunks} if hunks is not None else {})}
        return self._call("POST", f"/v1/conversations/{conversation_id}/sandbox/{project_id}/apply", body or None)

    def discard_sandbox(self, conversation_id: str, project_id: str) -> dict:
        return self._call("POST", f"/v1/conversations/{conversation_id}/sandbox/{project_id}/discard")

    def run_tasks(self, run_id: str) -> dict:  # a coordinator's board (16.4)
        return self._call("GET", f"/v1/runs/{run_id}/tasks")

    def apply_tasks(self, run_id: str, files: dict | None = None, hunks: dict | None = None) -> dict:
        """A coordinator's tasks' sandboxes (16.2): all, or per task and project the files ticked (17.1) and the
        hunks ticked of a file (17.4)."""
        body = {**({"files": files} if files is not None else {}), **({"hunks": hunks} if hunks is not None else {})}
        return self._call("POST", f"/v1/runs/{run_id}/tasks/apply", body or None)

    def discard_tasks(self, run_id: str) -> dict:
        return self._call("POST", f"/v1/runs/{run_id}/tasks/discard")

    # --- the user's API keys for the agent's requests (9.4b): behind the connections' password ---

    def agent_keys(self) -> dict:
        """{keys: [{name, host, header, prefix, set}]} - never a key."""
        return self._call("GET", "/v1/agent/keys")

    def set_agent_key(self, name: str, body: dict, ticket: str) -> dict:
        return self._call("PUT", f"/v1/agent/keys/{name}", body, headers=_unlock(ticket))

    def delete_agent_key(self, name: str, ticket: str) -> dict:
        return self._call("DELETE", f"/v1/agent/keys/{name}", headers=_unlock(ticket))

    # --- the agent's mailbox (9.4b, Q21): changes behind the connections' password ---

    def mail(self) -> dict:
        """{account: {address, servers...} | None, password: set or not} - never the password."""
        return self._call("GET", "/v1/mail")

    # (94) «Запросы»
    def prompts(self) -> dict:
        return self._call("GET", "/v1/prompts")

    def save_prompt(self, prompt_id: str, name: str, text: str, title: str = "") -> dict:
        body = {"name": name, "title": title, "text": text}
        if prompt_id:
            return self._call("PUT", f"/v1/prompts/{prompt_id}", body)
        return self._call("POST", "/v1/prompts", body)

    def remove_prompt(self, prompt_id: str) -> dict:
        return self._call("DELETE", f"/v1/prompts/{prompt_id}")

    # (93) «Учёба»
    def study_sets(self) -> dict:
        return self._call("GET", "/v1/study/sets")

    def new_study_set(self, source: str, model_id: str = "") -> dict:
        return self._call("POST", "/v1/study/sets", {"source": source, "model_id": model_id}, timeout=120)

    def study_set(self, set_id: str) -> dict:
        return self._call("GET", f"/v1/study/sets/{set_id}")

    def study_answer(self, set_id: str, card_id: int, **given) -> dict:
        return self._call("POST", f"/v1/study/sets/{set_id}/answer", {"card_id": card_id, **given}, timeout=180)

    def study_export(self, set_id: str) -> str:
        return self._raw("GET", f"/v1/study/sets/{set_id}/export").decode("utf-8")

    # (92) «Перевести…»
    def new_translation(self, path: str, language: str, model_id: str = "") -> dict:
        return self._call(
            "POST", "/v1/translations", {"path": path, "language": language, "model_id": model_id}, timeout=120
        )

    def translation(self, translation_id: str) -> dict:
        return self._call("GET", f"/v1/translations/{translation_id}")

    def translation_glossary(self, translation_id: str, terms: list) -> dict:
        return self._call("PUT", f"/v1/translations/{translation_id}/glossary", {"terms": terms})

    def start_translation(self, translation_id: str) -> dict:
        return self._call("POST", f"/v1/translations/{translation_id}/start")

    def stop_translation(self, translation_id: str) -> dict:
        return self._call("POST", f"/v1/translations/{translation_id}/stop", timeout=30)

    # (91) «Проверить изменения»
    def review(self, project_id: str, staged: bool = False) -> dict:
        return self._call("POST", f"/v1/projects/{project_id}/review", {"staged": staged})

    def review_state(self, project_id: str) -> dict:
        return self._call("GET", f"/v1/projects/{project_id}/review")

    def stop_review(self, project_id: str) -> dict:
        return self._call("DELETE", f"/v1/projects/{project_id}/review")

    # (90) «Персонажи»
    def personas(self) -> dict:
        return self._call("GET", "/v1/personas")

    def save_persona(self, persona_id: str, fields: dict) -> dict:
        if persona_id:
            return self._call("PUT", f"/v1/personas/{persona_id}", fields)
        return self._call("POST", "/v1/personas", fields)

    def persona_portrait(self, persona_id: str, data: str) -> dict:
        return self._call("PUT", f"/v1/personas/{persona_id}/portrait", {"data": data}, timeout=60)

    def persona_chat(self, persona_id: str) -> dict:
        return self._call("POST", f"/v1/personas/{persona_id}/chat")

    def remove_persona(self, persona_id: str, memory: bool) -> dict:
        return self._call("DELETE", f"/v1/personas/{persona_id}", params={"memory": str(memory).lower()})

    def persona_card_preview(self, name: str, data: str) -> dict:
        return self._call("POST", "/v1/personas/import/preview", {"name": name, "data": data}, timeout=60)

    def persona_card_import(self, name: str, data: str) -> dict:
        return self._call("POST", "/v1/personas/import", {"name": name, "data": data}, timeout=60)

    # (88) «Свой голос»
    def own_voices(self) -> dict:
        return self._call("GET", "/v1/voices")

    def add_voice(self, path: str, name: str, consent: bool) -> dict:
        return self._call("POST", "/v1/voices", {"path": path, "name": name, "consent": consent}, timeout=120)

    def remove_voice(self, voice_id: str) -> dict:
        return self._call("DELETE", f"/v1/voices/{voice_id}")

    # (87) «Перевести ролик»
    def dubs(self) -> dict:
        return self._call("GET", "/v1/dubs")

    def make_dub(self, path: str, language: str, mode: str, voice: str, model_id: str) -> dict:
        return self._call("POST", "/v1/dubs", {"path": path, "language": language, "mode": mode, "voice": voice,
                                               "model_id": model_id}, timeout=60)  # fmt: skip

    def dub(self, dub_id: str) -> dict:
        return self._call("GET", f"/v1/dubs/{dub_id}")

    def set_dub_lines(self, dub_id: str, lines: list[dict]) -> dict:
        return self._call("PUT", f"/v1/dubs/{dub_id}/lines", {"lines": lines})

    def start_dub(self, dub_id: str) -> dict:
        return self._call("POST", f"/v1/dubs/{dub_id}/start")

    def stop_dub(self, dub_id: str) -> dict:
        return self._call("POST", f"/v1/dubs/{dub_id}/stop", timeout=30)

    def remove_dub(self, dub_id: str) -> dict:
        return self._call("DELETE", f"/v1/dubs/{dub_id}", timeout=30)

    # (86) «Расшифровка»
    def transcripts(self) -> dict:
        return self._call("GET", "/v1/transcripts")

    def make_transcript(self, path: str, language: str = "") -> dict:
        return self._call("POST", "/v1/transcripts", {"path": path, "language": language})

    def transcript(self, transcript_id: str) -> dict:
        return self._call("GET", f"/v1/transcripts/{transcript_id}")

    def stop_transcript(self, transcript_id: str) -> dict:
        return self._call("POST", f"/v1/transcripts/{transcript_id}/stop")

    def resume_transcript(self, transcript_id: str) -> dict:
        return self._call("POST", f"/v1/transcripts/{transcript_id}/resume")

    def remove_transcript(self, transcript_id: str) -> dict:
        return self._call("DELETE", f"/v1/transcripts/{transcript_id}")

    def transcript_file(self, transcript_id: str, kind: str) -> str:
        return self._raw("GET", f"/v1/transcripts/{transcript_id}/file?kind={kind}").decode("utf-8")

    def transcript_summary(self, transcript_id: str, model_id: str) -> dict:
        return self._call("POST", f"/v1/transcripts/{transcript_id}/summary", {"model_id": model_id}, timeout=600)

    def transcript_subtitles(self, transcript_id: str, video: str) -> dict:
        return self._call("POST", f"/v1/transcripts/{transcript_id}/subtitles", {"video": video}, timeout=600)

    # (84) «База знаний»
    def knowledge(self) -> dict:
        return self._call("GET", "/v1/knowledge")

    def add_knowledge(self, path: str, cloud_ok: bool = False) -> dict:
        return self._call("POST", "/v1/knowledge", {"path": path, "cloud_ok": cloud_ok})

    def change_knowledge(self, folder_id: str, **changes) -> dict:
        return self._call("PUT", f"/v1/knowledge/{folder_id}", changes)

    def remove_knowledge(self, folder_id: str) -> dict:
        return self._call("DELETE", f"/v1/knowledge/{folder_id}")

    def rescan_knowledge(self, folder_id: str) -> dict:
        return self._call("POST", f"/v1/knowledge/{folder_id}/rescan")

    def knowledge_page(self, file: str, number: int, picture: bool = True) -> dict:
        params = {"file": file, "number": number, "picture": str(picture).lower()}
        return self._call("GET", "/v1/knowledge/page", params=params, timeout=60)

    # (83) «Фильтр личного»
    def personal(self) -> dict:
        return self._call("GET", "/v1/personal")

    def set_personal(self, on: bool) -> dict:
        return self._call("PUT", "/v1/personal", {"all": on})

    def set_personal_words(self, words: list[str] | None = None, keep: list[str] | None = None) -> dict:
        return self._call("PUT", "/v1/personal/words", {"words": words, "keep": keep})

    def chat_personal(self, conversation_id: str) -> dict:
        return self._call("GET", f"/v1/conversations/{conversation_id}/personal")

    def set_chat_personal(self, conversation_id: str, own: bool | None) -> dict:
        return self._call("PUT", f"/v1/conversations/{conversation_id}/personal", {"own": own})

    def sent_messages(self, conversation_id: str) -> dict:
        return self._call("GET", f"/v1/conversations/{conversation_id}/sent")

    def sent_message(self, conversation_id: str, message_id: int) -> dict:
        return self._call("GET", f"/v1/conversations/{conversation_id}/sent/{message_id}")

    # (82.4) «Авто»'s day budget
    def auto_budget(self) -> dict:
        return self._call("GET", "/v1/advice/auto")

    def set_auto_budget(self, day_usd: float | None) -> dict:
        return self._call("PUT", "/v1/advice/auto", {"day_usd": day_usd})

    # (81) «Совет моделей»
    def council_of_chat(self, conversation_id: str) -> dict:
        return self._call("GET", f"/v1/conversations/{conversation_id}/council")

    def council_ask(self, message_id: int, model_id: str, force: bool = False) -> dict:
        return self._call("POST", f"/v1/messages/{message_id}/council", {"model_id": model_id, "force": force})

    def council_cancel(self, answer_id: str) -> dict:
        return self._call("POST", f"/v1/council/{answer_id}/cancel", timeout=30)

    def council_summary(self, message_id: int) -> dict:
        return self._call("POST", f"/v1/messages/{message_id}/council/summary", timeout=300)

    def council_estimate(self, conversation_id: str, model_ids: list[str], text: str = "") -> dict:
        return self._call("POST", f"/v1/conversations/{conversation_id}/estimate", {"model_ids": model_ids,
                                                                                   "text": text})  # fmt: skip

    # (79.6) «Пачка»
    def batches(self) -> dict:
        return self._call("GET", "/v1/batches")

    def make_batch(self, body: dict) -> dict:
        return self._call("POST", "/v1/batches", body, timeout=120)

    def pause_batch(self, batch_id: str) -> dict:
        return self._call("POST", f"/v1/batches/{batch_id}/pause")

    def resume_batch(self, batch_id: str) -> dict:
        return self._call("POST", f"/v1/batches/{batch_id}/resume")

    def stop_batch(self, batch_id: str) -> dict:
        return self._call("POST", f"/v1/batches/{batch_id}/stop", timeout=60)

    # (77.6) «Исследование»
    def research_of(self, conversation_id: str) -> dict:
        return self._call("GET", "/v1/research", params={"conversation_id": conversation_id})

    def begin_research(self, conversation_id: str, topic: str, model_id: str = "") -> dict:
        return self._call("POST", "/v1/research", {"conversation_id": conversation_id, "topic": topic,
                                                   "model_id": model_id}, timeout=300)  # fmt: skip

    def set_research_plan(self, research_id: str, questions: list[str]) -> dict:
        return self._call("PUT", f"/v1/research/{research_id}/plan", {"questions": questions})

    def start_research(self, research_id: str) -> dict:
        return self._call("POST", f"/v1/research/{research_id}/start")

    def stop_research(self, research_id: str) -> dict:
        return self._call("POST", f"/v1/research/{research_id}/stop", timeout=60)

    def research_report(self, research_id: str) -> dict:
        return self._call("POST", f"/v1/research/{research_id}/report", timeout=600)

    # (76.9) the catalog of connections; a chat's own (76.7)
    def connectors(self) -> dict:
        return self._call("GET", "/v1/connectors")

    def connect_connector(self, connector: str, body: dict, ticket: str) -> dict:
        return self._call("POST", f"/v1/connectors/{connector}", body, headers=_unlock(ticket), timeout=120)

    def disconnect_connector(self, connector: str, ticket: str) -> dict:
        return self._call("DELETE", f"/v1/connectors/{connector}", headers=_unlock(ticket))

    def set_connector_cloud(self, connector: str, allowed: bool, ticket: str) -> dict:
        return self._call("PUT", f"/v1/connectors/{connector}/cloud", {"allowed": allowed}, headers=_unlock(ticket))

    def browser_login(self, ticket: str) -> dict:  # (78.3) «Войти самому»
        return self._call("POST", "/v1/connectors/browser/login", headers=_unlock(ticket), timeout=60)

    def browser_clear(self, ticket: str) -> dict:  # (78.3) «Очистить профиль»
        return self._call("POST", "/v1/connectors/browser/clear", headers=_unlock(ticket), timeout=60)

    def set_connector_writing(self, connector: str, allowed: bool, ticket: str) -> dict:
        return self._call("PUT", f"/v1/connectors/{connector}/writing", {"allowed": allowed}, headers=_unlock(ticket))

    def chat_connectors(self, conversation_id: str) -> dict:
        return self._call("GET", f"/v1/conversations/{conversation_id}/connectors")

    def set_chat_connector(self, conversation_id: str, connector: str, enabled: bool) -> dict:
        return self._call("PUT", f"/v1/conversations/{conversation_id}/connectors/{connector}", {"enabled": enabled})

    def set_mail(self, body: dict, ticket: str) -> dict:
        return self._call("PUT", "/v1/mail", body, headers=_unlock(ticket))

    def delete_mail(self, ticket: str) -> dict:
        return self._call("DELETE", "/v1/mail", headers=_unlock(ticket))

    def check_mail(self, ticket: str) -> dict:
        return self._call("POST", "/v1/mail/check", headers=_unlock(ticket), timeout=90)

    # --- schedules and events (9.7, Q23) ---

    def schedules(self) -> dict:
        """{schedules: [...], quiet: {enabled, from, to}}."""
        return self._call("GET", "/v1/schedules")

    def add_schedule(self, body: dict) -> dict:
        return self._call("POST", "/v1/schedules", body)

    def set_schedule(self, sid: str, **change) -> dict:
        return self._call("PUT", f"/v1/schedules/{sid}", change)

    def delete_schedule(self, sid: str) -> dict:
        return self._call("DELETE", f"/v1/schedules/{sid}")

    def run_schedule(self, sid: str) -> dict:
        return self._call("POST", f"/v1/schedules/{sid}/run")

    def set_quiet(self, **change) -> dict:
        """enabled, from, to (HH:MM)."""
        return self._call("PUT", "/v1/agent/quiet", change)

    def run_plan(self, run_id: str) -> dict:
        return self._call("GET", f"/v1/runs/{run_id}/plan")

    def retention(self) -> dict:
        return self._call("GET", "/v1/support/retention")

    def set_retention(self, days: int, max_gb: float) -> dict:
        return self._call("PUT", "/v1/support/retention", {"days": days, "max_gb": max_gb})

    def prune_kept(self) -> dict:
        """«Очистить старое сейчас»: every project's folders and git walked, a cleaning the hub's timer began waited
        for - minutes on a big store; the usual 30 s gave up while the hub went on (the settings' audit, Н51)."""
        return self._call("POST", "/v1/support/retention/prune", timeout=PRUNE_WAIT_S)

    def chat_questions(self, conversation_id: str) -> dict:
        return self._call("GET", f"/v1/conversations/{conversation_id}/questions")

    def answer_question(self, run_id: str, question_id: str, answer: str) -> dict:
        return self._call("POST", f"/v1/runs/{run_id}/questions/{question_id}", {"answer": answer})

    def message_run(self, run_id: str, text: str) -> dict:
        """A word to a running task: the answer to its question, or something it reads before its next step."""
        return self._call("POST", f"/v1/runs/{run_id}/message", {"text": text})

    def set_autonomy(self, run_id: str, autonomy: str) -> dict:
        return self._call("PUT", f"/v1/runs/{run_id}/autonomy", {"autonomy": autonomy})

    def pause_run(self, run_id: str) -> dict:
        return self._call("POST", f"/v1/runs/{run_id}/pause")

    def resume_run(self, run_id: str) -> dict:
        return self._call("POST", f"/v1/runs/{run_id}/resume")

    def edit_run_plan(self, run_id: str, steps: list, reason: str) -> dict:
        return self._call("PUT", f"/v1/runs/{run_id}/plan", {"steps": steps, "reason": reason})

    # --- the agent's memory (stage 9.3) ---

    def memory_facts(self, query: str = "") -> list[dict]:
        return self._call("GET", "/v1/memory/facts", params={"q": query})["facts"]

    def add_fact(self, text: str, about: str = "", personal: bool = False) -> dict:
        return self._call("POST", "/v1/memory/facts", {"text": text, "about": about, "personal": personal})

    def change_fact(self, fact_id: int, **changes) -> dict:
        return self._call("PUT", f"/v1/memory/facts/{fact_id}", changes)

    def delete_fact(self, fact_id: int) -> None:
        self._call("DELETE", f"/v1/memory/facts/{fact_id}")

    def skills(self, query: str = "") -> list[dict]:
        return self._call("GET", "/v1/skills", params={"q": query})["skills"]

    def add_skill(self, run_id: str, name: str = "") -> dict:
        return self._call("POST", "/v1/skills", {"run_id": run_id, "name": name})

    def delete_skill(self, skill_id: int) -> None:
        self._call("DELETE", f"/v1/skills/{skill_id}")

    def agent_access(self) -> dict:
        return self._call("GET", "/v1/agent/access")

    def set_agent_access(self, **changes) -> dict:
        return self._call("PUT", "/v1/agent/access", changes)

    def check_model(self, model_id: str) -> dict:
        """A local model may load for minutes first: the hub gives it 5, the window waits a little longer."""
        return self._call("POST", "/v1/models/check", {"model_id": model_id}, timeout=330)

    def probe_tools(self, model_id: str) -> dict:
        """(portion 9, step 5) Whether the model calls tools: {result: native | text | none, at} - as «Проверить»,
        it may load for minutes first."""
        return self._call("POST", "/v1/models/tool_probe", {"model_id": model_id}, timeout=330)

    def status(self) -> dict:
        return self._call("GET", "/v1/status")

    def usage(self) -> dict:
        return self._call("GET", "/v1/usage")

    # --- conversations ---

    def conversations(self) -> dict:
        return self._call("GET", "/v1/conversations")

    def create_conversation(self, title: str = "", home_project: str | None = None) -> str:
        """`home_project`: a session of that project - it lives in «Проекты», not in «Чаты»."""
        body = {"title": title, **({"home_project": home_project} if home_project else {})}
        return self._call("POST", "/v1/conversations", body)["id"]

    def conversation(self, conversation_id: str) -> dict:
        return self._call("GET", f"/v1/conversations/{conversation_id}")

    def rename(self, conversation_id: str, title: str) -> dict:
        return self._call("PATCH", f"/v1/conversations/{conversation_id}", {"title": title})

    def set_chat_projects(self, conversation_id: str, project_ids: list[str]) -> list[str]:
        return self._call("PUT", f"/v1/conversations/{conversation_id}/projects", {"project_ids": project_ids})[
            "projects"
        ]

    def set_context(self, conversation_id: str, **settings) -> dict:
        """map, live (bool), pinned ([{project_id, path}]) - from the chat's next message on."""
        return self._call("PUT", f"/v1/conversations/{conversation_id}/context", settings)

    def delete_conversation(self, conversation_id: str) -> None:
        self._call("DELETE", f"/v1/conversations/{conversation_id}")

    def send(self, conversation_id: str, text: str, model_id: str, effort: str, *, confirm_over_budget=False,
             files: list[dict] | None = None) -> dict:  # fmt: skip
        body = {"content": text, "model_id": model_id, "effort": effort, "confirm_over_budget": confirm_over_budget}
        if files:  # files and pictures sent with it: {name, data (base64)} - a document by its path: {name, path}
            body["files"] = files
        # (71.7) a document the hub reads where it lies may be long: it is read for up to ten minutes (hub/documents.py)
        wait = DOCUMENT_WAIT_S if any(f.get("path") for f in files or ()) else 120 if files else None
        return self._call("POST", f"/v1/conversations/{conversation_id}/messages", body, timeout=wait)

    def cancel(self, conversation_id: str) -> bool:
        return self._call("POST", f"/v1/conversations/{conversation_id}/cancel")["cancelled"]

    def continue_answer(self, conversation_id: str, effort: str, confirm_over_budget: bool = False) -> dict:
        """«Продолжить» under the chat's last answer, one the server broke off (Э2): its model writes it on - over a
        budget that allows asking, when the person said so (problem 329)."""
        body: dict[str, Any] = {"effort": effort}
        if confirm_over_budget:
            body["confirm_over_budget"] = True
        return self._call("POST", f"/v1/conversations/{conversation_id}/continue", body)

    # --- budgets (D12) ---

    def budgets(self) -> list[dict]:
        return self._call("GET", "/v1/budgets")["budgets"]

    def set_budget(self, **budget) -> dict:
        """scope ("total" / "provider"), provider, period, soft_usd, hard_usd, hard_action ("ask" / "block")."""
        return self._call("PUT", "/v1/budgets", budget)

    def delete_budget(self, budget_id: int) -> None:
        self._call("DELETE", f"/v1/budgets/{budget_id}")

    # --- projects (stage 2) ---

    def projects(self) -> list[dict]:
        return self._call("GET", "/v1/projects")["projects"]

    def add_project(self, path: str, name: str = "") -> dict:
        return self._call("POST", "/v1/projects", {"path": path, "name": name})

    def update_project(self, project_id: str, **changes) -> dict:
        """name, description, cloud_ok."""
        return self._call("PATCH", f"/v1/projects/{project_id}", changes)

    def remove_project(self, project_id: str) -> None:
        self._call("DELETE", f"/v1/projects/{project_id}")

    def tree(self, project_id: str, path: str = "") -> list[dict]:
        return self._call("GET", f"/v1/projects/{project_id}/tree", params={"path": path})["entries"]

    def trees(self, project_id: str, paths: list[str]) -> dict[str, list[dict]]:
        """Several folders of the tree in one request ("" - the project's own): the hub asks git once for them all.
        A folder that is not there any more is left out."""
        return self._call("GET", f"/v1/projects/{project_id}/trees", params={"path": paths})["folders"]

    def file(self, project_id: str, path: str) -> dict:
        return self._call("GET", f"/v1/projects/{project_id}/file", params={"path": path})

    def save_file(self, project_id: str, path: str, text: str, encoding: str, base: str) -> dict:
        """The editor's save (D47, 14.1): a 409 HubError carries `reason` and the disk's `file` in its data."""
        return self._call("PUT", f"/v1/projects/{project_id}/file",
                          {"path": path, "text": text, "encoding": encoding, "base": base})  # fmt: skip

    def complete(self, project_id: str, path: str, before: str, after: str, *, load: bool = False,
                 stop=lambda: False) -> Iterator[dict]:  # fmt: skip
        """Code completion at the cursor (D47, 14.6): the hub's lines - {model, how}, {text} pieces, {done}; or one
        {paused, message}. Once `stop()` says so (the next keystroke) the stream is closed: the hub cancels its
        request, and llama.cpp its."""
        body = {"project_id": project_id, "path": path, "before": before, "after": after, "load": load}
        try:
            with self._http.stream("POST", "/v1/editor/complete", json=body, headers=self._headers,
                                   timeout=httpx.Timeout(10.0, connect=3.0)) as response:  # fmt: skip
                if response.status_code >= 400:
                    raise HubError(f"HTTP {response.status_code}")
                for line in response.iter_lines():
                    if stop():
                        return
                    if line:
                        yield json.loads(line)
        except httpx.HTTPError as exc:
            raise HubError(tr("хаб не отвечает ({error})", error=exc)) from exc

    def fill_check(self, model_id: str) -> dict:
        """(Н4) Whether a model fits the role «Дописывание кода»: {model_id, warning} - '' when nothing to say."""
        return self._call("GET", "/v1/editor/fill", params={"model_id": model_id})

    def editor_edit(self, project_id: str, path: str, selected: str, before: str, after: str,
                    instruction: str) -> dict:  # fmt: skip
        """The model's edit of the selection (D47, 14.7): {replacement, model}; a 409 HubError says why not."""
        body = {"project_id": project_id, "path": path, "selected": selected, "before": before, "after": after,
                "instruction": instruction}  # fmt: skip
        return self._call("POST", "/v1/editor/edit", body, timeout=130)

    def editor_unsaved(self, files: list[dict[str, str]]) -> dict:
        """The files the editor holds with edits not saved ({project_id, path}), the whole list (D47, 14.2c)."""
        return self._call("PUT", "/v1/editor/dirty", {"files": files})

    def git(self, project_id: str, log: int = 20) -> dict:
        return self._call("GET", f"/v1/projects/{project_id}/git", params={"log": log})

    def links(self) -> list[dict]:
        return self._call("GET", "/v1/links")["links"]

    def scan_links(self) -> dict:
        return self._call("POST", "/v1/links/scan")

    def set_link(self, link_id: int, **changes) -> dict:
        """status (confirmed / rejected), kind, description."""
        return self._call("PUT", f"/v1/links/{link_id}", changes)

    def delete_link(self, link_id: int) -> None:
        self._call("DELETE", f"/v1/links/{link_id}")

    def notes(self, project_id: str) -> list[dict]:
        return self._call("GET", f"/v1/projects/{project_id}/notes")["notes"]

    def add_note(self, project_id: str, text: str) -> dict:
        return self._call("POST", f"/v1/projects/{project_id}/notes", {"text": text})

    def update_note(self, note_id: int, text: str) -> dict:
        return self._call("PUT", f"/v1/notes/{note_id}", {"text": text})

    def delete_note(self, note_id: int) -> None:
        self._call("DELETE", f"/v1/notes/{note_id}")

    def card(self, project_id: str) -> dict:
        return self._call("GET", f"/v1/projects/{project_id}/card")

    def draft_card(self, project_id: str, model_id: str, *, update: bool = False) -> dict:
        """A model writes a draft: anew, or (`update`) the confirmed card brought up to date."""
        body = {"model_id": model_id, "update": update}
        return self._call("POST", f"/v1/projects/{project_id}/card/draft", body)

    def confirm_card(self, project_id: str, text: str) -> dict:
        return self._call("PUT", f"/v1/projects/{project_id}/card", {"text": text})

    def restore_card(self, project_id: str, version: int) -> dict:
        return self._call("POST", f"/v1/projects/{project_id}/card/restore", {"version": version})

    def drop_card_draft(self, project_id: str) -> None:
        self._call("DELETE", f"/v1/projects/{project_id}/card/draft")

    def search(self, project_id: str, text: str, *, regex: bool = False, case: str = "smart", limit: int = 500) -> dict:
        params = {"q": text, "regex": "true" if regex else "false", "case": case, "limit": limit}
        return self._call("GET", f"/v1/projects/{project_id}/search", params=params)

    def find_files(self, project_id: str, part: str, limit: int = 20) -> list[str]:
        """The project's files whose path matches a few letters, best first."""
        return self._call("GET", f"/v1/projects/{project_id}/files", params={"q": part, "limit": limit})["files"]

    def symbols(self, project_id: str, *, q: str = "", path: str = "", kind: str = "", limit: int = 200) -> dict:
        """Definitions named like `q`, or the outline of the file `path` (the hub's symbol index, D26)."""
        params = {"q": q, "path": path, "kind": kind, "limit": limit}
        return self._call("GET", f"/v1/projects/{project_id}/symbols", params=params)

    def diff(self, project_id: str, path: str = "", *, staged: bool = False) -> dict:
        params = {"path": path, "staged": "true" if staged else "false"}
        return self._call("GET", f"/v1/projects/{project_id}/diff", params=params)

    def processes(self) -> dict[str, list[dict]]:
        """project id -> its processes."""
        return self._call("GET", "/v1/processes")["projects"]

    def stop_process(self, pid: int) -> dict:
        return self._call("POST", f"/v1/processes/{pid}/stop")

    # --- terminals ---

    def terminals(self, project_id: str | None = None) -> list[dict]:
        params = {"project_id": project_id} if project_id else None
        return self._call("GET", "/v1/terminals", params=params)["terminals"]

    def start_terminal(self, project_id: str | None, *, cols: int, rows: int, path: str = "", command=None) -> dict:
        body = {"project_id": project_id, "path": path, "command": command, "cols": cols, "rows": rows}
        return self._call("POST", "/v1/terminals", body)

    def terminal_output(self, terminal_id: str, since: int | None = None) -> dict:
        """The last output; `since`: from that offset on, when the hub still has it (`start` then equals it)."""
        params = {"since": since} if since is not None else None
        return self._call("GET", f"/v1/terminals/{terminal_id}/output", params=params)

    def terminal_input(self, terminal_id: str, data: str) -> None:
        self._call("POST", f"/v1/terminals/{terminal_id}/input", {"data": data})

    def resize_terminal(self, terminal_id: str, cols: int, rows: int) -> None:
        self._call("POST", f"/v1/terminals/{terminal_id}/resize", {"cols": cols, "rows": rows})

    def stop_terminal(self, terminal_id: str) -> None:
        self._call("POST", f"/v1/terminals/{terminal_id}/stop")

    def remove_terminal(self, terminal_id: str) -> None:
        self._call("DELETE", f"/v1/terminals/{terminal_id}")

    # --- keys and the hub itself ---

    # --- starting by itself (Q8) ---

    def autostart(self) -> dict:
        return self._call("GET", "/v1/autostart")

    # --- AFO's own updates (10.4d) ---

    def release(self) -> dict:
        """Which AFO this is, the newest on GitHub, and the installer's download: {current, latest, newer, job…}."""
        return self._call("GET", "/v1/release")

    def release_check(self) -> dict:
        return self._call("POST", "/v1/release/check")

    def release_download(self) -> dict:
        return self._call("POST", "/v1/release/download")

    def release_cancel(self) -> dict:
        return self._call("POST", "/v1/release/cancel")

    def release_install(self) -> dict:
        """The installer runs on its own: it closes the hub and this window and opens the window again."""
        return self._call("POST", "/v1/release/install")

    def set_release_auto(self, on: bool) -> dict:
        return self._call("PUT", "/v1/release", {"auto": on})

    def set_language(self, code: str, timeout: float | None = None) -> dict:
        """The language of what the hub writes for people: the window's (10.5). `timeout`: seconds to wait for it
        (the language switch waits a moment only; the settings' audit, Н20)."""
        return self._call("PUT", "/v1/language", {"language": code}, timeout=timeout)

    def set_autostart(self, **change: bool | str) -> dict:
        """login (the hub at Windows login), llama_swap (the hub starts it); llama_swap_config, llama_swap_start - the
        files chosen in the window ('' - the default; 10.3)."""
        return self._call("PUT", "/v1/autostart", change)

    def restart_llama_swap(self) -> dict:
        """llama-swap AFO starts, stopped and started again with the config chosen now (the settings' audit, Н10): the
        state of /v1/autostart back, or the hub's refusal (409: not AFO's to restart) in its words."""
        return self._call("POST", "/v1/autostart/llama-swap/restart", timeout=RESTART_WAIT_S)

    # --- connections (D13): keys, tokens and addresses behind the user's password ---

    def connections(self, ticket: str = "") -> dict:
        """{password, unlocked, connections: [...], telegram: {linked}}; never a key's value."""
        return self._call("GET", "/v1/connections", headers=_unlock(ticket))

    def set_connections_password(self, password: str, old: str = "") -> dict:
        return self._call("POST", "/v1/connections/password", {"password": password, "old": old})

    def unlock_connections(self, password: str) -> str:
        return self._call("POST", "/v1/connections/unlock", {"password": password})["ticket"]

    def lock_connections(self, ticket: str) -> None:
        self._call("POST", "/v1/connections/lock", headers=_unlock(ticket))

    def set_connection(self, name: str, value: str, ticket: str) -> dict:
        return self._call("PUT", f"/v1/connections/{name}", {"value": value}, headers=_unlock(ticket))

    def delete_connection(self, name: str, ticket: str) -> dict:
        return self._call("DELETE", f"/v1/connections/{name}", headers=_unlock(ticket))

    def check_connection(self, name: str, ticket: str) -> dict:
        return self._call("POST", f"/v1/connections/{name}/check", headers=_unlock(ticket))

    def telegram_link(self, ticket: str) -> dict:
        return self._call("POST", "/v1/connections/telegram/link", headers=_unlock(ticket))

    def telegram_unlink(self, ticket: str) -> dict:
        return self._call("DELETE", "/v1/connections/telegram/link", headers=_unlock(ticket))

    def export_answer(self, conversation_id: str, message_id: int, kind: str) -> dict:
        """(73.5) An answer written as a file by the hub, kept in the chat's folder: its record (`file`)."""
        return self._call("POST", f"/v1/conversations/{conversation_id}/messages/{message_id}/export",
                          {"kind": kind}, timeout=120)  # fmt: skip

    def export_canvas(self, canvas_id: str, kind: str) -> dict:
        """(73.6) A canvas written as a file by the hub, kept in its chat's folder: its record (`file`)."""
        return self._call("POST", f"/v1/canvases/{canvas_id}/export", {"kind": kind}, timeout=120)

    def made_file(self, conversation_id: str, name: str) -> bytes:
        """(73.4) A file a model made in a chat, its bytes - for a window not on the hub's computer."""
        return self._raw("GET", f"/v1/files/{quote(conversation_id, safe='')}/{quote(name, safe='')}")

    # --- (75) skills and errands ---

    def builtin_errands(self) -> dict:
        return self._call("GET", "/v1/errands/builtin")

    def add_builtin_errand(self, errand_id: str) -> dict:
        return self._call("POST", f"/v1/errands/builtin/{quote(errand_id, safe='')}", {})

    def errand_from_run(self, run_id: str) -> dict:
        return self._call("POST", "/v1/schedules/from-run", {"run_id": run_id})

    def preview_skill(self, path: str) -> dict:
        return self._call("POST", "/v1/skills/preview", {"path": path})

    def install_skill(self, path: str) -> dict:
        return self._call("POST", "/v1/skills/install", {"path": path})

    def set_skill_enabled(self, skill_id: int, enabled: bool) -> dict:
        return self._call("PUT", f"/v1/skills/{int(skill_id)}", {"enabled": enabled})

    # --- (74.2) reading aloud ---

    def start_speech(self, text: str, conversation_id: str = "") -> dict:
        return self._call("POST", "/v1/speech", {"text": text, "conversation_id": conversation_id})

    def stop_speech(self, reading: str) -> dict:
        return self._call("POST", f"/v1/speech/{quote(reading, safe='')}/cancel")

    def speech_piece(self, reading: str, n: int) -> bytes:
        return self._raw("GET", f"/v1/speech/{quote(reading, safe='')}/pieces/{int(n)}")

    def speech_settings(self) -> dict:
        return self._call("GET", "/v1/speech/settings")

    def set_speech_settings(self, voice: str) -> dict:
        return self._call("PUT", "/v1/speech/settings", {"voice": voice})

    def scenarios(self) -> dict:
        """(70.1) What can be done here right now: the empty chat's cards."""
        return self._call("GET", "/v1/scenarios")

    # --- (72.2) a chat's canvases ---

    def canvases(self, conversation_id: str) -> dict:
        return self._call("GET", "/v1/canvases", params={"conversation_id": conversation_id})

    def create_canvas(self, conversation_id: str, content: str, title: str = "", kind: str = "text") -> dict:
        body = {"conversation_id": conversation_id, "content": content, "title": title, "kind": kind}
        return self._call("POST", "/v1/canvases", body)

    def canvas(self, canvas_id: str) -> dict:
        return self._call("GET", f"/v1/canvases/{canvas_id}")

    def save_canvas(self, canvas_id: str, content: str, base: int, note: str = "", by: str = "person") -> dict:
        """A new version from `base`; HubError code "stale" (data["live"]) when another came meanwhile. `by`: rewrite -
        the model's rewrite of a selection the person took (72.5)."""
        body = {"content": content, "base": base, "note": note, "by": by}
        return self._call("PUT", f"/v1/canvases/{canvas_id}", body)

    def rename_canvas(self, canvas_id: str, title: str) -> dict:
        return self._call("PATCH", f"/v1/canvases/{canvas_id}", {"title": title})

    def delete_canvas(self, canvas_id: str) -> dict:
        return self._call("DELETE", f"/v1/canvases/{canvas_id}")

    def canvas_versions(self, canvas_id: str) -> dict:
        return self._call("GET", f"/v1/canvases/{canvas_id}/versions")

    def canvas_version(self, canvas_id: str, number: int) -> dict:
        return self._call("GET", f"/v1/canvases/{canvas_id}/versions/{number}")

    def restore_canvas(self, canvas_id: str, number: int, base: int) -> dict:
        return self._call("POST", f"/v1/canvases/{canvas_id}/restore", {"number": number, "base": base})

    def canvas_snapshot(self, canvas_id: str, width: int = 1280, height: int = 900) -> bytes:
        """(72.10) A page canvas's picture (PNG), drawn by the hub's Edge without the internet."""
        return self._raw("GET", f"/v1/canvases/{canvas_id}/snapshot?width={int(width)}&height={int(height)}",
                         timeout=60)  # fmt: skip

    def rewrite_canvas(self, canvas_id: str, start: int, end: int, selected: str, instruction: str, base: int,
                       model_id: str = "") -> dict:  # fmt: skip
        """(72.5) {replacement, model, start, end, base}: nothing changes until the window saves it (by rewrite)."""
        body = {"start": start, "end": end, "selected": selected, "instruction": instruction, "base": base,
                "model_id": model_id}  # fmt: skip
        return self._call("POST", f"/v1/canvases/{canvas_id}/rewrite", body, timeout=150)

    def telegram_settings(self) -> dict:
        """(69.9) What the bot does: the chat's and the tasks' models, «только уведомления», the chat «Telegram»."""
        return self._call("GET", "/v1/connections/telegram/settings")

    def set_telegram_settings(self, fields: dict, ticket: str) -> dict:
        return self._call("PUT", "/v1/connections/telegram/settings", fields, headers=_unlock(ticket))

    def provider_models(self, name: str) -> dict:
        """All the models of a provider whose models are chosen by hand (OpenRouter), and which are chosen."""
        return self._call("GET", f"/v1/connections/{name}/models")

    def choose_models(self, name: str, ids: list[str], ticket: str) -> dict:
        return self._call("PUT", f"/v1/connections/{name}/models", {"ids": ids}, headers=_unlock(ticket))

    # --- outside MCP servers (9.5, D42): their tools for new chats and agents; changes behind the password ---

    def mcp_servers(self) -> dict:
        """{servers: [{name, transport, target, enabled, state, detail, tools: [...], env: [names]}], classes}."""
        return self._call("GET", "/v1/mcp/servers")

    def add_mcp_server(self, name: str, target: str, env: str, ticket: str) -> dict:
        """Added and started: a server fetched on its first start (npx, uvx) may take a while."""
        body = {"name": name, "target": target, "env": env}
        return self._call("POST", "/v1/mcp/servers", body, headers=_unlock(ticket), timeout=60)

    def set_mcp_server(self, name: str, ticket: str, **change) -> dict:
        """enabled, env (KEY=value lines)."""
        return self._call("PUT", f"/v1/mcp/servers/{name}", change, headers=_unlock(ticket), timeout=60)

    def restart_mcp_server(self, name: str) -> dict:
        return self._call("POST", f"/v1/mcp/servers/{name}/restart", timeout=60)

    def set_mcp_tool_class(self, name: str, tool: str, cls: str, ticket: str) -> dict:
        return self._call("PUT", f"/v1/mcp/servers/{name}/tools/{tool}", {"class": cls}, headers=_unlock(ticket))

    def delete_mcp_server(self, name: str, ticket: str) -> dict:
        return self._call("DELETE", f"/v1/mcp/servers/{name}", headers=_unlock(ticket))

    def feed(self, *, limit: int = 100, before: int | None = None, project_id: str = "", types: str = "") -> dict:
        """The event log, newest first: {events, more}."""
        params: dict = {"limit": limit, "types": types}
        if before is not None:
            params["before"] = before
        if project_id:
            params["project_id"] = project_id
        return self._call("GET", "/v1/feed", params=params)

    def shutdown(self, everything: bool = False) -> None:
        """The hub stops; `everything` («Выход» in the tray, 43.2) - the models and llama-swap AFO starts too."""
        self._call("POST", "/v1/shutdown", {"everything": True} if everything else None, timeout=60)

    def card_export(self, project_id: str) -> dict:
        """What writing the card into CLAUDE.md / AGENTS.md / .clinerules would do to each (D23)."""
        return self._call("GET", f"/v1/projects/{project_id}/card/export")

    def export_card(self, project_id: str, targets: list[str]) -> dict:
        return self._call("POST", f"/v1/projects/{project_id}/card/export", {"targets": targets})

    # --- what models wrote, and the project's standing answers (stage 5, D17) ---

    def changes(self, project_id: str) -> list[dict]:
        return self._call("GET", f"/v1/projects/{project_id}/changes")["changes"]

    def change(self, change_id: int) -> dict:
        """A change with its diff."""
        return self._call("GET", f"/v1/changes/{change_id}")

    def revert_change(self, change_id: int, *, force: bool = False) -> dict:
        return self._call("POST", f"/v1/changes/{change_id}/revert", {"force": force})

    def rules(self, project_id: str) -> list[dict]:
        return self._call("GET", f"/v1/projects/{project_id}/rules")["rules"]

    # --- a project's files version after version (stage 26) ---

    def history(self, project_id: str, path: str = "") -> list[dict]:
        """The versions of `path`, newest first; without it - the files that have a history."""
        found = self._call("GET", f"/v1/projects/{project_id}/history", params={"path": path})
        return found["versions"] if path else found["files"]

    def version(self, version_id: int, against: str = "previous") -> dict:
        """A version with its text and a diff - from the version before it, or (`current`) from the file now."""
        return self._call("GET", f"/v1/history/{version_id}", params={"against": against})

    def restore_version(self, version_id: int, base: str) -> dict:
        return self._call("POST", f"/v1/history/{version_id}/restore", {"base": base})

    def delete_rule(self, rule_id: int) -> None:
        self._call("DELETE", f"/v1/rules/{rule_id}")

    def advice(
        self, *, conversation_id: str | None = None, project_ids: list[str] | None = None, priority: str = "balanced"
    ) -> dict:
        """Which model for this chat (D11): {recommended, options: [{model_id, score, reasons, blocked, ...}]}."""
        params = {"priority": priority, "project_ids": ",".join(project_ids or [])}
        if conversation_id:
            params["conversation_id"] = conversation_id
        return self._call("GET", "/v1/advice", params=params)

    def agent_estimate(self, agent_id: str) -> dict:
        return self._call("GET", f"/v1/agents/{agent_id}/estimate")

    def stats(self, days: int = 30) -> dict:
        """{days, models: per model speed / errors / money / tasks, spending: the month and its forecast}."""
        return self._call("GET", "/v1/stats", params={"days": days})

    # --- the hub's own agents (stage 5, D16) ---

    def agents(self) -> dict:
        """{agents: profiles, tools: the tool names a profile may choose from}."""
        return self._call("GET", "/v1/agents")

    def save_agent(self, body: dict, agent_id: str | None = None) -> dict:
        if agent_id:
            return self._call("PUT", f"/v1/agents/{agent_id}", body)
        return self._call("POST", "/v1/agents", body)

    def delete_agent(self, agent_id: str) -> None:
        self._call("DELETE", f"/v1/agents/{agent_id}")

    def start_run(self, agent_id: str, task: str, project_ids: list[str] | None = None) -> dict:
        return self._call("POST", f"/v1/agents/{agent_id}/runs", {"task": task, "project_ids": project_ids})

    def runs(self, limit: int = 30) -> list[dict]:
        return self._call("GET", "/v1/runs", params={"limit": limit})["runs"]

    def cancel_run(self, run_id: str) -> dict:
        return self._call("POST", f"/v1/runs/{run_id}/cancel")

    # --- approvals and Claude Code (stage 4, D18) ---

    def approvals(self) -> list[dict]:
        """What agents wait to be allowed, oldest first, each with its preview (command, diff...)."""
        return self._call("GET", "/v1/approvals")["approvals"]

    def answer_approval(self, approval_id: str, *, allow: bool, scope: str = "once", comment: str = "",
                        hunks: list[int] | None = None) -> dict:  # fmt: skip
        """`hunks`: a write allowed in part, this once (17.2)."""
        body = {"allow": allow, "scope": scope, "comment": comment, **({"hunks": hunks} if hunks is not None else {})}
        return self._call("POST", f"/v1/approvals/{approval_id}", body)

    def blocked(self) -> list[dict]:
        """«Недавно заблокировано» (0.1.17): what a trusted chat's rules refused unasked, the newest first; `pass` -
        let through ('open'), gone through ('used'); `never` - the hub's own data, nobody lets it."""
        return self._call("GET", "/v1/approvals/blocked")["blocked"]

    def pass_blocked(self, approval_id: str) -> dict:
        """«Разрешить» on a refusal of the rules: the chat's next same request goes through, once."""
        return self._call("POST", f"/v1/approvals/{approval_id}/pass")

    def programs(self) -> dict:
        """{programs, scanning, scanned_at, error, offer}: this computer's programs and the agent's permissions."""
        return self._call("GET", "/v1/programs")

    def scan_programs(self) -> dict:
        return self._call("POST", "/v1/programs/scan")

    def decide_program(self, program_id: str, decision: str | None) -> dict:
        """allow / deny / None (not decided: no)."""
        return self._call("PUT", f"/v1/programs/{program_id}", {"decision": decision})

    def put_off_program(self, program_id: str) -> dict:
        return self._call("PUT", f"/v1/programs/{program_id}", {"later": True})

    def add_program(self, path: str) -> dict:
        return self._call("POST", "/v1/programs", {"path": path})

    def remove_program(self, program_id: str) -> None:
        self._call("DELETE", f"/v1/programs/{program_id}")

    def dismiss_programs_offer(self) -> None:
        self._call("POST", "/v1/programs/offer/dismiss")

    def computer_access(self) -> dict:
        """{needed, permissions}: what the agent at the desktop needs of this computer's settings - on a Mac its two
        permissions as the Mac names them, each given or not (M5.3б); Windows needs none."""
        return self._call("GET", "/v1/computer/access")

    def ask_computer_access(self, kind: str) -> None:
        """The person's «Разрешить»: the Mac's own question, then its settings at that permission."""
        self._call("POST", f"/v1/computer/access/{kind}")

    def claude_code(self) -> dict:
        """{installed, command, detail, running}: is the user's Claude Code CLI there."""
        return self._call("GET", "/v1/claude-code")

    def claude_code_limits(self) -> dict:
        """{limits, limited_until}: the subscription's limits as Claude Code last told them (20.3)."""
        return self._call("GET", "/v1/claude-code/limits")

    def chatgpt(self) -> dict:
        """{installed, signed_in, plan, detail, limits}: OpenAI's models on the person's ChatGPT subscription."""
        return self._call("GET", "/v1/chatgpt")

    def chatgpt_look(self) -> dict:
        """The same, asked of Codex anew: installed or signed in to a moment ago."""
        return self._call("POST", "/v1/chatgpt/look", timeout=90)

    def claude_code_terminal(self, project_id: str, cols: int = 120, rows: int = 30) -> dict:
        return self._call("POST", f"/v1/projects/{project_id}/claude-code/terminal", {"cols": cols, "rows": rows})


def connect(paths: DataPaths | None = None, *, start: bool = True, timeout: float = START_TIMEOUT_S) -> HubClient:
    """The client of the running hub; starts the hub first when none answers and `start` is set."""
    paths = paths or data_paths()
    try:
        base = running_hub(paths, start=start, timeout=timeout)
    except HubUnavailable as exc:
        raise HubError(str(exc)) from exc
    try:
        token = (paths.tokens / "app.token").read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise HubError(tr("нет токена приложения ({error})", error=exc)) from exc
    return HubClient(base, token)
