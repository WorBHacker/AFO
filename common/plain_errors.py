"""Errors in plain words (stage 10.6, D37): what a person without technical knowledge can do about the usual ones -
a model that does not fit the memory, llama-swap that is not running, a key the provider refuses, a provider that
asks to wait or wants money. The technical text stays beside it, for whoever helps. The title and the advice say the
engine's things in AFO's words (DirectorIssues 193): «движок», «файл настроек движка», «Запуск модели» - llama-swap,
llama.cpp and config.yaml stay in the technical text under them.
"""

from __future__ import annotations

import re

from .i18n import N_, tr

# (what the technical text says, a short title, what to do) - the first that matches wins
RULES: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(
            r"(?i)out of memory|cudaMalloc failed|failed to allocate|ErrorOutOfDeviceMemory|not enough memory|"
            r"unable to allocate|insufficient memory|std::bad_alloc|VK_ERROR_OUT_OF"
        ),
        N_("Не хватает памяти"),
        N_(
            "Модели не хватило видеопамяти или ОЗУ. Закройте браузер и игры, выберите вариант модели поменьше или "
            "уменьшите контекст в «Настройке моделей → Запуск модели»."
        ),
    ),
    (
        re.compile(
            r"(?i)llama-swap[^\n]*(не отвечает|not answering|cannot list models|connection attempts failed|"
            r"connection refused|ConnectError)"  # i18n: keep - llama-swap's errors, the hub's in both languages
        ),
        N_("Локальные модели не запущены"),
        N_(
            "Движок локальных моделей не отвечает. Включите «Хаб сам запускает движок» в «Настройки → Запуск и "
            "трей» и перезапустите хаб, или откройте «Первый запуск», если движок ещё не установлен."
        ),
    ),
    (  # llama-swap could not run the model's program at all (found live 2026-10-28)
        re.compile(r"(?i)failed to start command|fork/exec"),  # not a model's own file: that is the next rule
        N_("Программа модели не найдена"),
        N_(
            "Движок не нашёл программу, которой запускается модель: путь к ней в файле настроек движка неверный или "
            "движок удалили. Установите движок в «Первом запуске» или поправьте путь в файле настроек; «Проверить "
            "систему» покажет, где он."
        ),
    ),
    # 0.1.12: llama.cpp's own words beside llama-swap's «exited prematurely» (hub/llama_config.said) - each its own
    (
        re.compile(r"invalid argument: --?[A-Za-z]"),
        N_("Движок не знает настройку из команды модели"),
        N_(
            "В команде модели есть настройка, которой эта версия движка не знает: её убрали или переименовали. AFO "
            "исправляет такие настройки сам при запуске хаба; если она осталась — уберите её из файла настроек "
            "движка («Проверить систему» покажет, где он)."
        ),
    ),
    (
        re.compile(r"does not divide n_embd_head"),
        N_("Сжатие KV-кэша не подходит модели"),
        N_(
            "Голова внимания этой модели не делится на блоки сжатого KV-кэша (q8_0, q4_0). Выберите сжатие f16 в "
            "«Настройке моделей → Запуск модели»."
        ),
    ),
    (
        re.compile(
            r"key not found in model|wrong array length|unknown model architecture|invalid magic|"
            r"error loading model hyperparameters"
        ),
        N_("Движок не читает этот файл модели"),
        N_(  # 0.1.16 step 12д (the user's word): the newest build helps, its button named
            "Этой модели нужна версия движка новее проверенной: нажмите «Поставить самую новую» в «Первом запуске». "
            "Если это файл Ollama (у Ollama свой формат некоторых моделей) — возьмите эту модель в GGUF с Hugging "
            "Face."
        ),
    ),
    (  # 0.1.13: the model's chat template refused the request (Qwen3.8's - a reasoning depth it does not take)
        re.compile(r"Jinja Exception|raise_exception"),
        N_("Шаблон чата модели не принял запрос"),
        N_(
            "Это правило самой модели — её шаблона чата; что ему не подошло, написано ниже. Если это глубина "
            "размышлений (reasoning effort) — выберите другую «Глубину» у поля ввода; если другое — напишите "
            "иначе или возьмите другую сборку модели."
        ),
    ),
    (
        re.compile(
            r"(?i)upstream command exited|exited prematurely|exit status|failed to load model|"
            r"error loading model|unknown model architecture|invalid magic|failed to open"
        ),
        N_("Модель не запустилась"),
        N_(
            "Движок не смог загрузить файл модели: он повреждён, слишком новый для этой версии движка или не "
            "помещается в память. Переустановите модель или обновите движок в «Первом запуске»."
        ),
    ),
    (
        re.compile(r"(?i)timed? ?out|ReadTimeout|no answer in"),
        N_("Модель отвечает слишком долго"),
        N_(
            "Большая модель долго загружается, особенно с жёсткого диска. Подождите и спросите ещё раз; если так "
            "каждый раз — переложите модель на SSD или выберите модель поменьше."
        ),
    ),
    (  # Vertex AI (stage 30): the key file is right, the account has no right to call models
        re.compile(r"Vertex AI User|aiplatform\.endpoints\.predict"),
        N_("У аккаунта Google Cloud нет роли"),
        N_(
            "Сервисному аккаунту не дано право вызывать модели Vertex AI. Владелец проекта даёт его в консоли Google "
            "Cloud: IAM → «Предоставить доступ» → адрес аккаунта → роль «Vertex AI User». Затем — «Проверить» в "
            "«Подключениях»."
        ),
    ),
    (
        re.compile(
            r"(?i)\b401\b|invalid[_ ]api[_ ]key|authentication|unauthori[sz]ed|incorrect api key|"
            r"API key not valid|permission[_ ]denied"
        ),
        N_("Ключ не подошёл"),
        N_(
            "Поставщик не принял ключ API: он неверный, отозван или без нужных прав. Замените его в «Подключениях» и "
            "нажмите «Проверить»."
        ),
    ),
    (
        re.compile(
            r"(?i)\b402\b|insufficient[_ ]?(quota|credit|balance|funds)|credit balance|billing|"
            r"payment required"
        ),
        N_("Закончились деньги на счёте"),
        N_("У поставщика кончился баланс или лимит. Пополните счёт на его сайте или выберите локальную модель."),
    ),
    (
        re.compile(r"(?i)\b429\b|rate[_ ]limit|too many requests|overloaded|\b529\b|resource[_ ]exhausted"),
        N_("Поставщик просит подождать"),
        N_("Слишком много запросов или серверы перегружены. Подождите минуту и спросите ещё раз."),
    ),
    (
        re.compile(r"(?i)budget|бюджет"),  # i18n: keep - the hub's own refusal, in Russian too
        N_("Бюджет исчерпан"),
        N_("Для этой модели закончился бюджет. Поднимите его в «Бюджетах» (Ctrl+B) или выберите другую модель."),
    ),
    (
        re.compile(r"(?i)context (length|window)|too many tokens|maximum context|prompt is too long|exceeds the"),
        N_("Разговор не помещается в модель"),
        N_(
            "Разговор стал длиннее, чем модель может прочитать. Начните новый чат или выберите модель с большим "
            "контекстом; у локальной модели контекст можно поднять: «Настройка моделей → Запуск модели → "
            "Контекст» (агенту нужно не меньше 32768)."
        ),
    ),
    (  # git's lock files: another program works with the repository right now (D46)
        re.compile(r"(?i)index\.lock|\.lock'?: File exists|cannot lock ref|Unable to create '[^']*\.lock'"),
        N_("Git занят другой программой"),
        N_(
            "С этим репозиторием сейчас работает другая программа — терминал, VS Code или git в фоне. Подождите "
            "минуту и повторите. Если это повторяется, а git нигде не запущен, удалите файл .git/index.lock."
        ),
    ),
    (
        re.compile(
            r"(?i)name resolution|getaddrinfo|Network is unreachable|no route to host|SSL|certificate|"
            r"connection attempts failed|connection refused|ConnectError|ConnectTimeout"
        ),
        N_("Нет связи с интернетом"),
        N_("Облачная модель недоступна: проверьте интернет. Локальные модели работают и без него."),
    ),
    (  # («доделки», the live check of Claude Code) a cloud model over a project only local ones may see (D10)
        re.compile(r"(?i)only local models may see"),
        N_("Проект только для локальных моделей"),
        N_(
            "Облачные модели и Claude Code не видят этот проект. Разрешите облако в настройках проекта: «Какие модели "
            "могут видеть проект» → «Локальные и облачные» — или выберите локальную модель. Если в чате уже работала "
            "локальная модель с этим проектом, облачной начните новый чат."
        ),
    ),
    (  # a chat's answer cut at its step limit (31.3, found live 2026-11-08): the hub's words, app/ui/rows.py
        re.compile(r"(?i)step limit for one answer"),
        N_("Модель остановилась на пределе шагов"),
        N_(
            "За один ответ модель делает ограниченное число шагов с инструментами, и в этот раз их не хватило: "
            "работа может быть не закончена. Напишите «продолжай» — модель продолжит с того же места."
        ),
    ),
]


def explain(text: str) -> tuple[str, str] | None:
    """(title, what to do) for a technical error text, or None when it is not one of the usual."""
    for pattern, title, hint in RULES:
        if pattern.search(text or ""):
            return tr(title), tr(hint)
    return None
