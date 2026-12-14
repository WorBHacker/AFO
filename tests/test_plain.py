"""The window's plain words (stage 10.6, D37): error cards that say what to do, «Быстрее ↔ Качественнее» for a local
model's launch and for a model's variants, «Проверить систему» as rows."""

import pytest

from app.ui import check_view, install_view, model_setup, rows
from hub import model_install as mi

GIB = 1024**3


def test_an_error_card_says_what_to_do():
    plain = rows.error_row("e1", "llama-swap: HTTP 500: CUDA error: out of memory")
    assert plain["title"] == "Не хватает памяти" and "поменьше" in plain["hint"] and "CUDA" in plain["text"]
    other = rows.error_row("e2", "что-то необычное")
    assert other["title"] == "Ошибка" and other["hint"] == ""
    said = install_view.with_hint("модель скачана, но не запустилась: llama-swap: 502 upstream command exited")
    assert said.startswith("модель скачана") and "Переустановите модель" in said.split("\n")[1]
    assert install_view.with_hint("") == "" and install_view.with_hint("неясно") == "неясно"
    from hub.gateway.vertex_provider import NO_ROLE

    role = rows.error_row("e3", f"vertex: {NO_ROLE}")  # stage 30: Google Cloud's role, not a wrong key
    assert role["title"] == "У аккаунта Google Cloud нет роли" and "Vertex AI User" in role["hint"]
    assert "IAM" in role["hint"]


def test_a_services_refusal_in_plain_words_and_its_own():
    """Ч49 (the «Чаты» audit of 2026-12-14). Each refusal comes from the real adapter, the service's answer made: the
    card names what happened, and the service's own words - dropped before - stand under it."""
    import asyncio

    import anthropic
    import httpx
    import httpx2

    from hub.gateway import ProviderError
    from hub.gateway.anthropic_provider import _describe
    from hub.gateway.cloud_openai import DeepSeekProvider
    from hub.gateway.gemini_provider import GeminiProvider
    from hub.gateway.openai_responses import OpenAIProvider

    ask = [{"role": "user", "content": "x"}]

    def card(make, model, answer):
        def service(request):
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer[0], json=answer[1])

        async def go():
            async for _ in make(lambda: "k" * 20, transport=httpx.MockTransport(service)).stream_chat(
                model, ask, "low", asyncio.Event()
            ):
                pass

        with pytest.raises(ProviderError) as told:
            asyncio.run(go())
        return rows.error_row("e", str(told.value))

    def said(code_, message, **more):
        return code_, {"error": {"message": message, **more}}

    quota = "You exceeded your current quota, please check your plan and billing details."
    empty = card(OpenAIProvider, "gpt-5.5", said(429, quota, code="insufficient_quota"))
    assert empty["title"] == "Закончились деньги на счёте" and quota in empty["text"]  # it said: wait a minute
    busy = card(OpenAIProvider, "gpt-5.5", said(429, "Rate limit reached for gpt-5.5", code="rate_limit_exceeded"))
    assert busy["title"] == "Поставщик просит подождать"
    minute = card(GeminiProvider, "gemini-3.8-flash", said(429, quota, status="RESOURCE_EXHAUSTED"))
    assert minute["title"] == "Поставщик просит подождать"  # Google says the same words of the minute's limit
    abroad = "Country, region, or territory not supported"
    closed = card(OpenAIProvider, "gpt-5.5", said(403, abroad, code="unsupported_country_region_territory"))
    assert closed["title"] == "Сервис не работает в вашей стране" and abroad in closed["text"]
    there = card(GeminiProvider, "gemini-3.8-flash", said(400, "User location is not supported for the API use."))
    assert there["title"] == "Сервис не работает в вашей стране"
    renamed = card(DeepSeekProvider, "deepseek-v4-pro", said(404, "The model was retired on 2026-12-01"))
    assert renamed["title"] == "У сервиса нет такой модели" and "retired" in renamed["text"]
    wrong = said(400, "API key not valid. Please pass a valid API key.", details=[{"reason": "API_KEY_INVALID"}])
    assert card(GeminiProvider, "gemini-3.8-flash", wrong)["title"] == "Ключ не подошёл"  # it was «Ошибка»
    leaked = card(DeepSeekProvider, "deepseek-v4-pro", said(401, "Your api key: sk-ant-api03-" + "z" * 40))
    assert leaked["title"] == "Ключ не подошёл" and "zzzz" not in leaked["text"]
    offline = card(OpenAIProvider, "gpt-5.5", httpx.ConnectTimeout("slow"))
    assert offline["title"] == "Нет связи с интернетом"  # it was: a big model loads slowly, take an SSD

    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")  # Claude's errors are its SDK's
    timeout = _describe(anthropic.APITimeoutError(request=request))
    assert rows.error_row("e", f"anthropic: {timeout}")["title"] == "Нет связи с интернетом"
    body = {"type": "error", "error": {"type": "rate_limit_error", "message": "Number of input tokens has exceeded"}}
    limited = anthropic.RateLimitError("x", response=httpx2.Response(429, request=request), body=body)
    assert "Number of input tokens has exceeded" in _describe(limited)
    slow = rows.error_row("e", "llama-swap: ReadTimeout: no answer in 600 s")
    assert slow["title"] == "Модель отвечает слишком долго"  # a local model's own wait, as before


def test_why_a_local_model_did_not_start_in_plain_words(monkeypatch):
    """0.1.12: with llama.cpp's own words beside llama-swap's «exited prematurely», the person reads what to do -
    not «the file is damaged, too new or too big» for each of them."""
    from common import plain_errors

    said = "llama-swap: HTTP 502: upstream command exited prematurely - llama.cpp: "
    flag = plain_errors.explain(said + "error: invalid argument: --no-mmap")
    assert flag[0] == "Движок не знает настройку из команды модели" and "файла настроек движка" in flag[1]
    cache = plain_errors.explain(said + "llama_init_from_model: V cache type q8_0 with block size 32 does not divide "
                                        "n_embd_head_v=72")  # fmt: skip
    assert cache[0] == "Сжатие KV-кэша не подходит модели" and "f16" in cache[1]
    for words in ("llama_model_load: error loading model: error loading model hyperparameters: key not found in "
                  "model: gemma3.attention.layer_norm_rms_epsilon", "error loading model hyperparameters: key "
                  "qwen35.rope.dimension_sections has wrong array length; expected 4, got 3"):  # fmt: skip
        found = plain_errors.explain(said + words)
        assert found[0] == "Движок не читает этот файл модели" and "Ollama" in found[1]
        # 0.1.16 step 12д (the user's word): the newest build is what helps - and its button is named
        assert found[1].startswith("Этой модели нужна версия движка новее проверенной: нажмите «Поставить самую "
                                   "новую» в «Первом запуске».")  # fmt: skip
    monkeypatch.setattr(plain_errors, "MAC", False)  # Windows' words, on each system
    memory = plain_errors.explain(said + "ggml_backend_cuda_buffer_type_alloc_buffer: cudaMalloc failed: out of memory")
    assert memory[0] == "Не хватает памяти" and "видеопамяти или ОЗУ" in memory[1]
    # M2.3: a Mac has no memory of its graphics' own - its words say the one memory, Metal's too
    metal = said + "error: Insufficient Memory (00000008:kIOGPUCommandBufferCallbackErrorOutOfMemory)"
    monkeypatch.setattr(plain_errors, "MAC", True)
    title, hint = plain_errors.explain(metal)
    assert title == "Не хватает памяти" and "видеопамят" not in hint and "общей памяти Mac" in hint
    assert hint.endswith("«Настройке моделей → Запуск модели».") and "llama-swap" not in hint  # (193) plain
    no_words = plain_errors.explain("llama-swap: HTTP 502: upstream command exited prematurely")
    assert no_words[0] == "Модель не запустилась"  # llama.cpp's own words not found: the old guess


def test_a_chat_template_that_refuses_in_plain_words():
    """0.1.13: a model's chat template that raises an exception (Qwen3.8's for a depth it does not take) - the
    person reads it is the model's own rule, not the raw JSON alone."""
    from common import plain_errors

    said = ('llama-swap: HTTP 500: {"error":{"code":500,"message":"\\n------------\\nWhile executing CallExpression at '
            "line 49, column 28 in source:\\n...\\nError: Jinja Exception: Unexpected reasoning effort max. Supported "
            'types are xhigh (default), medium, and low.","type":"server_error"}}')  # fmt: skip
    title, hint = plain_errors.explain(said)
    assert title == "Шаблон чата модели не принял запрос" and "Глубин" in hint


def test_faster_or_better_for_a_local_model():
    draft = {"context": "32768", "gpu_mode": "auto", "gpu_n": "", "flash_attn": "on", "cache_type": "q4_0",
             "parallel": "1", "ttl_min": "0"}  # fmt: skip
    small = {"layers": 32, "kv_layers": 8, "kv_heads": 4, "key_length": 128, "value_length": 128,
             "size_bytes": 4 * GIB}  # fmt: skip
    view = {"editable": True, "context": 32768, "info": {**small, "context_trained": 131072}}
    fast = model_setup.preset_draft("fast", draft, view, 16303)
    # «Стабилизация», portion 6: 16K, not 8K - a project's tool definitions took 2.1K of 8K before the first message
    assert (fast["context"], fast["cache_type"], fast["gpu_mode"]) == ("16384", "q8_0", "all")
    assert model_setup.preset_of({**draft, "context": "8192", "cache_type": "q8_0", "gpu_mode": "all"}, view,
                                 16303) == ""  # a model set to the old «Быстрее»: no preset of the three  # fmt: skip
    assert model_setup.preset_of(fast, view, 16303) == "fast" and model_setup.preset_of(draft, view, 16303) == ""
    trained = {**view, "info": {**small, "context_trained": 40960}}
    quality = model_setup.preset_draft("quality", draft, trained, 16303)  # never past what the model was trained for
    assert (quality["context"], quality["cache_type"], quality["gpu_mode"]) == ("40960", "f16", "all")
    assert model_setup.preset_of(quality, trained, 16303) == "quality" and fast["parallel"] == "1"  # the rest as was
    # 0.1.15: all of the model on the card only when it fits so - else as much as fits; a card or a file not known
    # - as much as fits too
    laptop = {**view, "info": {**small, "size_bytes": 12 * GIB}}
    balanced = model_setup.preset_draft("balanced", draft, laptop, 7168)  # 6 GB of it for models
    assert balanced["gpu_mode"] == "auto" and model_setup.preset_of(balanced, laptop, 7168) == "balanced"
    assert model_setup.preset_of({**balanced, "gpu_mode": "all"}, laptop, 7168) == ""
    assert model_setup.preset_draft("balanced", draft, laptop, 16303)["gpu_mode"] == "all"
    assert model_setup.preset_draft("balanced", draft, laptop, 16303, 10.0)["gpu_mode"] == "auto"  # the user's reserve
    assert model_setup.preset_draft("fast", draft, view, None)["gpu_mode"] == "auto"
    assert model_setup.preset_draft("fast", draft, {"editable": True}, 16303)["gpu_mode"] == "auto"
    # 0.1.12: a model whose attention head a quantized cache's blocks of 32 do not divide (Kimi-Linear's V: 72)
    kimi = {"key_length": 576, "value_length": 72, "context_trained": 131072}
    view = {"editable": True, "context": 8192, "info": {**kimi, "architecture": "kimi-linear", "layers": 27,
            "kv_layers": 7, "kv_heads": 1, "size_bytes": 10 * 1024**3}}  # fmt: skip
    assert model_setup.preset_draft("fast", draft, view, 16303)["cache_type"] == "f16"
    assert model_setup.preset_of(model_setup.preset_draft("fast", draft, view, 16303), view, 16303) == "fast"
    said, tone = model_setup.launch_judged({**fast, "gpu_mode": "auto"}, view, 16303)
    assert tone == "error" and "q8_0" in said and "72" in said and "f16" in said
    assert model_setup.launch_judged({**fast, "gpu_mode": "auto", "cache_type": "f16"}, view, 16303)[1] != "error"
    assert model_setup.launch_verdict({**fast, "gpu_mode": "auto"}, view, 16303) == ("", "")  # the estimate says


def test_whether_a_local_model_fits_the_card_in_plain_words():
    """0.1.15: the line under the presets - the whole model on the card, part of it in RAM, or not at all; a
    Mixture-of-Experts model with its experts in RAM fits as it is fastest; nothing when the card is not known."""
    draft = {"context": "8192", "gpu_mode": "all", "gpu_n": "", "flash_attn": "on", "cache_type": "q8_0",
             "parallel": "1", "ttl_min": "0"}  # fmt: skip
    info = {"layers": 32, "kv_layers": 8, "kv_heads": 4, "key_length": 128, "value_length": 128,
            "size_bytes": 12 * GIB}  # fmt: skip
    view = {"editable": True, "context": 8192, "info": info}
    assert model_setup.launch_verdict(draft, view, 16303) == ("Поместится в видеокарту целиком — быстро.", "ok")
    assert model_setup.launch_verdict({**draft, "gpu_mode": "auto"}, view, 7168) == (
        "Поместится не вся: часть ляжет в обычную память — в несколько раз медленнее.", "warn")  # fmt: skip
    assert model_setup.launch_verdict({**draft, "gpu_mode": "n", "gpu_n": "10"}, view, 16303)[1] == "warn"
    assert model_setup.launch_verdict(draft, view, 7168) == (
        "Не поместится: с этими настройками модель больше видеокарты. Выберите „сколько поместится“ или модель "
        "меньше.", "error")  # fmt: skip
    assert model_setup.launch_verdict(draft, view, None) == ("", "")
    assert model_setup.launch_verdict(draft, {**view, "info": None}, 16303) == ("", "")
    assert model_setup.launch_verdict({**draft, "context": "много"}, view, 16303) == ("", "")
    assert model_setup.launch_verdict(draft, {**view, "editable": False}, 16303) == ("", "")
    experts = {**info, "size_bytes": 18 * GIB, "expert_bytes": [GIB // 2] * 32}  # 16 GB of experts
    moe = {**draft, "moe_mode": "ram", "moe_n": "", "moe_cache": ""}
    assert model_setup.launch_verdict(moe, {**view, "info": experts}, 7168) == (
        "Поместится: часть модели в обычной памяти — так она быстрее всего.", "ok")  # fmt: skip
    assert model_setup.launch_verdict({**moe, "moe_mode": "card"}, {**view, "info": experts}, 7168)[1] == "error"
    # a Mac's chip (M2.2): its graphics and the processor - in the same RAM; the card is Metal's limit, the hub's
    # reserve the RAM's too (card_reserve)
    mac = {**view, "unified": True}
    assert model_setup.launch_verdict(draft, mac, 16303) == ("Поместится на графику чипа целиком — быстро.", "ok")
    assert model_setup.launch_verdict({**draft, "gpu_mode": "auto"}, mac, 7168) == (
        "Поместится не вся: часть будет считать процессор — в несколько раз медленнее.", "warn")  # fmt: skip
    assert model_setup.launch_verdict(draft, mac, 7168) == (
        "Не поместится: с этими настройками модели мало памяти, что Metal даёт графике. Выберите „сколько поместится“ "
        "или модель меньше.", "error")  # fmt: skip
    said = model_setup.launch_estimate(draft, mac, 16303)
    assert "что Metal даёт графике" in said and said.endswith(" — помещается на графику чипа целиком")


def test_a_macs_install_sheet_says_its_chip_and_memory():
    """M2.2: the install sheet on a Mac - what models may have of the shared memory (the less of Metal's limit and the
    RAM macOS and the programs leave), the search's «Подходит этому Mac», the kept computer while the hub starts, the
    reserve of the memory alone (the chip's own of Metal's limit is 0 and not shown)."""
    space = {"gpu": "Apple M1 Pro", "vram_total_gib": 11.8, "vram_gib": 11.5, "ram_total_gib": 16.0, "ram_gib": 0.0,
             "unified": True}  # fmt: skip
    assert install_view.system_text({"space": space}) == ("Apple M1 Pro: моделям можно занять ≈ 11,5 ГБ из 16,0 ГБ "
                                                          "общей памяти — остальное оставлено macOS и другим "
                                                          "программам")  # fmt: skip
    roomy = {**space, "vram_total_gib": 48.0, "vram_gib": 48.0, "ram_total_gib": 64.0, "ram_gib": 11.5}
    assert install_view.system_text({"space": roomy}).endswith(" · ещё ≈ 11,5 ГБ — для слоёв на процессоре")

    def fits(system):
        return next(r["name"] for r in install_view.size_rows(system) if r["id"] == "fits")

    assert fits({"space": space, "fits_params": 16e9}) == "Подходит этому Mac (до 16 млрд)"
    assert fits({"space": {"vram_total_gib": 0.0}}) == "Поместится в ОЗУ"  # no graphics: a virtual Mac
    kept = {"gpu": "Apple M1 Pro", "vram_total_gib": 11.8, "ram_total_gib": 16.0, "unified": True}
    assert install_view.kept_text(kept) == "Apple M1 Pro: 16,0 ГБ общей памяти — хаб запускается…"
    mac = {"vram_gib": 0.0, "ram_gib": 4.5, "default": {"vram_gib": 0.0, "ram_gib": 4.5}}
    said = {"vram": "0", "ram": "4,5", "isDefault": True, "unified": True, "defaults": "по умолчанию: 4,5 ГБ",
            "bounds": "можно: 0–32 ГБ"}  # fmt: skip
    assert install_view.reserve_words(mac, unified=True) == said
    card = {"vram_gib": 2.5, "ram_gib": 3.0, "default": {"vram_gib": 1.0, "ram_gib": 3.0}}
    said = {"vram": "2,5", "ram": "3", "isDefault": False, "unified": False,
            "defaults": "по умолчанию: видеопамять 1 ГБ, ОЗУ 3 ГБ",
            "bounds": "можно: видеопамять 0–8 ГБ, ОЗУ 0–32 ГБ"}  # fmt: skip
    assert install_view.reserve_words(card, unified=False) == said


def test_faster_or_better_among_the_variants():
    variants = [{"quant": "Q2_K", "size": 6 * GIB, "bits": 2.9}, {"quant": "Q3_K_M", "size": 8 * GIB, "bits": 3.9},
                {"quant": "Q4_K_M", "size": 10 * GIB, "bits": 4.8}, {"quant": "Q6_K", "size": 13 * GIB, "bits": 6.6},
                {"quant": "Q8_0", "size": 17 * GIB, "bits": 8.5},
                {"quant": "BF16", "size": 32 * GIB, "bits": 16.0}]  # fmt: skip
    judged = {"Q2_K": "gpu", "Q3_K_M": "gpu", "Q4_K_M": "gpu", "Q6_K": "gpu", "Q8_0": "split", "BF16": "no"}
    assert mi.recommend(variants, judged) == "Q6_K"
    assert mi.extremes(variants, judged) == {"fast": "Q3_K_M", "quality": "Q8_0"}  # not the 2-bit, not 16-bit
    picks = ("", "fast", "", "", "quality", "")
    shown = install_view.variant_rows({"variants": [{**v, "pick": p} for v, p in zip(variants, picks, strict=True)]})
    assert [r["pick"] for r in shown] == ["", "быстрее", "", "", "качественнее", ""]


def test_the_system_check_as_rows():
    lines = [{"id": "hub", "title": "Хаб", "ok": True, "text": "работает"},
             {"id": "memory", "title": "Память", "ok": None, "text": "подкачка 4 ГБ", "advice": "увеличьте"},
             {"id": "llama-swap", "title": "llama-swap", "ok": False, "text": "не отвечает",
              "advice": "включите"}]  # fmt: skip
    shown = check_view.check_rows(lines)
    assert [(r["tone"], r["mark"]) for r in shown] == [("ok", "в порядке"), ("warn", "стоит взглянуть"),
                                                        ("error", "не работает")]  # fmt: skip
    assert check_view.summary(lines) == "Не работает: 1, стоит взглянуть: 1"
    assert check_view.summary(lines[:1]) == "Всё в порядке" and check_view.summary([]) == ""


def test_a_project_only_local_models_may_see_says_what_to_do():
    """«Доделки», found on the live check of Claude Code (П18, Б4): a chat with Claude Code over a project that only
    local models may see ended in a card «Ошибка» over the hub's English (D10) - nothing said what to do. Now the card
    says it: which switch of the project, or a local model, or a new chat."""
    from hub import chat

    assert chat  # the hub's own words, as it says them
    cc = ("«Сайт»: only local models may see it (D10), and Claude Code is a cloud model. Allow the cloud in the "
          "project's settings to work on it with Claude Code.")  # fmt: skip
    held = ("this chat already holds data of «Сайт», which only local models may see (D10): a cloud model may not "
            "get it. Start a new chat, or allow the cloud in the project's settings.")  # fmt: skip
    cc, held = rows.error_row("e1", cc), rows.error_row("e2", held)
    for said in (cc, held):
        assert said["title"] == "Проект только для локальных моделей"  # the old code: «Ошибка»
        assert "«Локальные и облачные»" in said["hint"] and "новый чат" in said["hint"]


def test_the_hubs_refusals_in_plain_words():
    """DirectorIssues 193б: a hub's refusal the window puts into its own line is said in AFO's words - each of the
    hub's own by its line, in the language the hub spoke it; what no rule knows, from where it names the engine's
    programs on, by its usual error's title; a text that names none of them stays as it is."""
    from common import i18n
    from common.i18n import tr
    from common.plain_errors import plain

    def refused():
        hub = tr("llama-swap не принял правку ({problem}) — конфиг возвращён",
                 problem=tr("llama-swap не видит: {models}", models="big"))  # fmt: skip
        return tr("Не записано: {error}", error=hub)

    assert plain(refused()) == "Не записано: движок не принял новые настройки — прежние возвращены"
    assert plain(tr("рядом с llama-server нет llama-bench ({path}) — {advice}", path="D:/e/llama-bench.exe",
                    advice="обновите движок в «Первом запуске»")) == (
        "рядом с движком нет программы замера скорости — обновите движок в «Первом запуске»")  # fmt: skip
    taken = tr("порт {port} занят: {name} (pid {pid}) — закройте эту программу, и хаб запустит llama-swap сам",
               port=8080, name="strata.exe", pid=4242)  # fmt: skip
    assert plain(tr("llama-swap не запустился: {why}", why=taken)) == (
        "движок не запустился: место движка занято другой программой: strata.exe — закройте её, и хаб запустит "
        "движок сам")  # a field the line keeps: said plainly too  # fmt: skip
    # no rule: from where it names them, the usual error's title - or that the engine said an error
    assert plain("Не вышло: llama-swap: HTTP 502: CUDA error: out of memory") == "Не вышло: не хватает памяти"
    assert plain("Не вышло (llama.cpp: что-то новое)") == "Не вышло (движок сообщил об ошибке)"
    assert plain("хаб не отвечает (ReadTimeout)") == "хаб не отвечает (ReadTimeout)"  # nothing of the engine's
    server = "Неверная конфигурация MCP-сервера «files»: нет command"  # «конфигурация» is not the engine's file
    assert plain(server) == server
    i18n.set_language("en")
    try:  # the hub's English: the same rules
        engine = "the engine did not accept the new settings — the earlier ones are back"
        assert plain(refused()) == tr("Не записано: {error}", error=engine)
        back = tr("с новыми настройками модель не запустилась ({error}) — конфиг возвращён", error="no answer")
        assert "config" in back
        assert plain(back) == "the model did not start with the new settings — the earlier settings are back"
    finally:
        i18n.set_language("ru")


def test_an_install_says_what_of_it_was_on_the_disk_before_it_began():
    """Д15.7 (the user, 2026-12-10: «при нажатие на установить оно магическим образом полняется на 50 процентов»): an
    install whose encoder and VAE another model already keeps begins at more than half - its line says why: «… уже
    было на диске». One with nothing there says nothing of it."""
    job = {"id": "j", "status": "downloading", "percent": 57.0, "done_bytes": 5_070_000_000,
           "total_bytes": 8_900_000_000, "speed": 0, "plan": {"had_bytes": 5_070_000_000}}  # fmt: skip
    line = install_view.job_state(job)["line"]
    assert line.startswith("57 % · ") and line.endswith(f" · {install_view.gb(5_070_000_000)} уже было на диске")
    assert "уже было" in install_view.job_state({**job, "status": "paused"})["line"]
    for plan in ({}, {"had_bytes": 0}, None):
        assert "уже было" not in install_view.job_state({**job, "plan": plan})["line"]
