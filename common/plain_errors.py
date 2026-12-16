"""Errors in plain words (stage 10.6, D37): what a person without technical knowledge can do about the usual ones -
a model that does not fit the memory, llama-swap that is not running, a key the provider refuses, a provider that
asks to wait or wants money. The technical text stays beside it, for whoever helps. The title and the advice say the
engine's things in AFO's words (DirectorIssues 193): «движок», «файл настроек движка», «Запуск модели» - llama-swap,
llama.cpp and config.yaml stay in the technical text under them.

`plain` (DirectorIssues 193б): a hub's refusal the window puts into its own line («Не записано: {error}») - «llama-swap
не принял правку (…) — конфиг возвращён», «llama-bench не смог: …» - in AFO's words; the hub's text itself waits under
«Подробнее» where the line has one, and in the window's log.
"""

from __future__ import annotations

import re
import string
import sys
from functools import cache

from .i18n import LANGUAGES, N_, SOURCE, catalog, tr

MAC = sys.platform == "darwin"  # a Mac's graphics and processor share one memory: its words say so (M2.3)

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
    (  # (stage 67.5) llama.cpp's and the engines' CUDA, on a card their build has no code for, or an old driver
        re.compile(
            r"(?i)no kernel image is available|cudaErrorNoKernelImageForDevice|unsupported gpu architecture|"
            r"CUDA driver version is insufficient|PTX was compiled with an unsupported toolchain"
        ),
        N_("Движок не подходит этой видеокарте"),
        N_(
            "В этой сборке движка нет кода для вашей видеокарты, или драйвер NVIDIA старше нужного. AFO сам ставит "
            "подходящую сборку; выбрать её можно и в «Настройки → Модели» → «Движок моделей». Потом повторите."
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
    # OpenAI's models on the person's ChatGPT subscription, through its program Codex (2026-12-14): before the rules of
    # the services with keys - there is no key here, nor money on an account
    (
        re.compile(r"the subscription's limit is reached"),
        N_("Лимит подписки ChatGPT исчерпан"),
        N_(
            "Модели этой подписки снова ответят, когда лимит сбросится, — время сброса написано ниже. А пока "
            "выберите другую модель рядом с полем ввода."
        ),
    ),
    (
        re.compile(r"Codex is not (signed in|installed)"),
        N_("Codex не вошёл в ChatGPT"),
        N_(
            "Модели ChatGPT работают через программу Codex от OpenAI. Откройте её, войдите в свою учётную запись "
            "ChatGPT и нажмите «Проверить» в «Подключениях»."
        ),
    ),
    (
        re.compile(r"chatgpt: Codex: "),
        N_("Программа Codex не ответила"),
        N_(
            "Модели ChatGPT работают через программу Codex от OpenAI, а она остановилась или не запустилась. "
            "Спросите ещё раз; если так каждый раз — обновите Codex."
        ),
    ),
    (  # before the next: «cannot reach … (ConnectTimeout)» is no slow model (Ч49)
        re.compile(
            r"(?i)name resolution|getaddrinfo|Network is unreachable|no route to host|SSL|certificate|"
            r"connection attempts failed|connection refused|ConnectError|ConnectTimeout|"
            r"cannot reach|\(network"
        ),
        N_("Нет связи с интернетом"),
        N_("Облачная модель недоступна: проверьте интернет. Локальные модели работают и без него."),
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
    (  # before the key: a service says it with 403 or 400 (Ч49)
        re.compile(r"(?i)(country|region|territory|location)[^.]{0,40}not supported|unsupported_country"),
        N_("Сервис не работает в вашей стране"),
        N_(
            "Поставщик этой модели не обслуживает страну, из которой идёт запрос. Выберите модель другого поставщика "
            "или локальную."
        ),
    ),
    (
        re.compile(
            r"(?i)\b401\b|invalid[_ ]api[_ ]key|authentication|unauthori[sz]ed|incorrect api key|"
            r"API key not valid|permission[_ ]denied|did not accept the service account"
        ),
        N_("Ключ не подошёл"),
        N_(
            "Поставщик не принял ключ API: он неверный, отозван или без нужных прав. Замените его в «Подключениях» и "
            "нажмите «Проверить»."
        ),
    ),
    (
        re.compile(r"(?i)\b429\b|rate[_ ]limit|too many requests|overloaded|\b529\b|resource[_ ]exhausted"),
        N_("Поставщик просит подождать"),
        N_("Слишком много запросов или серверы перегружены. Подождите минуту и спросите ещё раз."),
    ),
    (
        re.compile(
            r"(?i)\b402\b|insufficient[_ ]?(quota|credit|balance|funds)|credit balance|billing|"
            r"payment required"
        ),
        N_("Закончились деньги на счёте"),
        N_("У поставщика кончился баланс или лимит. Пополните счёт на его сайте или выберите локальную модель."),
    ),
    (  # a service's 403 and 404 (the «Чаты» audit of 2026-12-14, Ч49): its own words say why, below
        re.compile(r"(?i)may not use that( model)? \(403\)"),
        N_("Сервис не разрешил это ключу"),
        N_(
            "Ключ верный, но того, о чём его просят, сервис ему не даёт: доступ к этой модели или к услуге не "
            "включён в его настройках. Слова самого сервиса — ниже; поправить это можно на его сайте."
        ),
    ),
    (
        re.compile(r"(?i)no such model \(404\)"),
        N_("У сервиса нет такой модели"),
        N_("Модель убрали, переименовали или не открыли этому ключу. Выберите другую модель рядом с полем ввода."),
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
    (  # («доделки», the live check of Claude Code) a cloud model over a project only local ones may see (D10)
        # the hub's, in both languages; the goal's, agents' and judge's in the person's (problem 329)
        re.compile(
            r"(?i)only local models may see|только локальным моделям"  # i18n: keep
            r"|видят только локальные модели"  # i18n: keep
        ),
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


MAC_HINTS = {  # a rule's words on a Mac, where they are not Windows'
    RULES[0][2]: N_(
        "Модели не хватило общей памяти Mac — её делят графика чипа, macOS и программы. Закройте браузер и другие "
        "программы, выберите вариант модели поменьше или уменьшите контекст в «Настройке моделей → Запуск "
        "модели»."
    ),
}


def explain(text: str) -> tuple[str, str] | None:
    """(title, what to do) for a technical error text, or None when it is not one of the usual."""
    for pattern, title, hint in RULES:
        if pattern.search(text or ""):
            return tr(title), tr(MAC_HINTS.get(hint, hint) if MAC else hint)
    return None


# (193б) the engine's programs and its settings file by name - the developers' words, not the person's («the config
# is back»: the English of the tuning's «конфиг возвращён», the one hub text that says only that). «конфиг», not
# «конфигурация»: a model's or a server's words about its configuration are not the engine's file
DEVELOPMENT = re.compile(
    r"(?i)llama-swap|llama\.cpp|llama-bench|llama-server|sd-server|config\.yaml|конфиг(?!ур)"  # i18n: keep
    r"|the config is back"
)
# the hub's own refusals that say them (the hub's keys, as it writes them), and what a person reads for each: the
# engine, its settings file, the speed's measure; a model's id, a path, the program's own words stay in the hub's text.
# A field the line keeps ({advice}, {name}) is said plainly too; a line the same as its key - only its fields change
ENGINE_SAID: list[tuple[str, str]] = [
    # the engine's settings file written: the engine took it, or the earlier came back
    (N_("llama-swap не принял правку ({problem}) — конфиг возвращён"),
     N_("движок не принял новые настройки — прежние возвращены")),
    (N_("llama-swap не принял новую модель ({problem}) — конфиг возвращён"),
     N_("движок не принял новую модель — прежние настройки возвращены")),
    (N_("llama-swap не принял новый конфиг ({problem}) — возвращён прежний"),
     N_("движок не принял новый файл настроек — возвращён прежний")),
    (N_("копии прежних настроек ({backup}) уже нет — настройки модели остались как записаны"),
     N_("копии прежних настроек уже нет — настройки модели остались как записаны")),
    (N_("копия прежних настроек ({backup}) сохранена не в UTF-8 — настройки модели остались как записаны"),
     N_("копия прежних настроек сохранена не в UTF-8 — настройки модели остались как записаны")),
    (N_("прежние настройки не возвращены: {error}"), N_("прежние настройки не возвращены: {error}")),
    (N_("llama-swap не видит: {models}"), N_("движок не видит модели")),
    (N_("llama-swap ещё не перечитал файл"), N_("движок ещё не перечитал файл настроек")),
    (N_("config.yaml не записан: {error}"), N_("файл настроек движка не записан")),
    (N_("config.yaml сохранён не в UTF-8 — AFO его не меняет; сохраните файл в UTF-8"),
     N_("файл настроек движка сохранён не в UTF-8 — AFO его не меняет; сохраните его в UTF-8")),
    (N_("слишком много копий config.yaml за одну секунду"),
     N_("слишком много копий файла настроек движка за одну секунду")),
    (N_("кавычка переходит на другую строку — правьте config.yaml вручную"),
     N_("кавычка в команде модели переходит на другую строку — поправьте файл настроек движка вручную")),
    (N_("в config.yaml нет раздела models"), N_("в файле настроек движка нет списка моделей")),
    (N_("в config.yaml нет макроса {name}"), N_("в файле настроек движка нет подстановки из команды модели")),
    (N_("в config.yaml нет модели {model}"), N_("этой модели нет в файле настроек движка")),
    (N_("модель {model} в config.yaml уже есть"), N_("такая модель в файле настроек движка уже есть")),
    (N_("модель {model} входит в группу (groups:) — уберите её оттуда в config.yaml сами"),
     N_("модель входит в группу моделей — уберите её оттуда в файле настроек движка сами")),
    (N_("в config.yaml нет llama-server: сначала нужна сборка llama.cpp (мастер первого запуска)"),
     N_("в файле настроек движка нет его программы: сначала установите движок в «Первом запуске»")),
    (N_("нет конфига llama-swap ({path}): сначала нужен llama-swap (мастер первого запуска)"),
     N_("нет файла настроек движка: сначала установите движок в «Первом запуске»")),
    (N_("нет конфига llama-swap"), N_("нет файла настроек движка: сначала установите движок в «Первом запуске»")),
    (N_("в config.yaml llama-server указан в каждой модели, а не в макросе — поменяйте путь на {server} сами"),
     N_("в файле настроек движка путь к его программе записан у каждой модели — поменяйте его сами")),
    # a setting this version of the engine has not
    (N_("эта сборка llama.cpp не умеет угадывать вперёд — {advice}"),
     N_("эта версия движка не умеет угадывать вперёд — {advice}")),
    (N_("эта сборка llama.cpp не знает кэша экспертов MoE (--moe-cache-mib) — {advice}"),
     N_("эта версия движка не знает кэша экспертов MoE — {advice}")),
    (N_("{key}: 0 (как решит llama.cpp) или от {low} до {high}"),
     N_("{key}: 0 (как решит движок) или от {low} до {high}")),
    # installs and their trials
    (N_("«{model}» ставил не AFO — удалите её из config.yaml сами"),
     N_("эту модель ставил не AFO — удалите её из файла настроек движка сами")),
    (N_("продолжить можно приостановленную или неудачную установку, а вернуть в llama-swap — модель, которой нет в "
        "config.yaml"),
     N_("продолжить можно приостановленную или неудачную установку, а вернуть в движок — модель, которой в нём нет")),
    (N_("в config.yaml нет движка картинок (sd-server) — поставьте модель заново"),
     N_("в файле настроек движка нет движка картинок — поставьте модель заново")),
    (N_("в пути не может быть «{mark}» — llama-swap прочтёт это как свой макрос: {path}"),
     N_("в пути к модели не может быть «{mark}» — движок прочтёт это как свою подстановку")),
    (N_("в этом репозитории нет файлов GGUF для llama.cpp"), N_("в этом репозитории нет файлов GGUF для движка")),
    (N_("llama-swap не отвечает — модель проверится при первом разговоре"),
     N_("движок не отвечает — модель проверится при первом разговоре")),
    (N_("llama-swap не отвечает — модель проверится при первой картинке"),
     N_("движок не отвечает — модель проверится при первой картинке")),
    (N_("llama-swap всё время останавливал модели (перечитывал файл) — модель проверится при первом разговоре"),
     N_("движок всё время останавливал модели — модель проверится при первом разговоре")),
    (N_("хаб не видит модель в списке llama-swap"), N_("хаб не видит модель в списке движка")),
    (N_("модель скачана, но не запустилась: {error}. Файлы остались — «Повторить» попробует снова; или удалите"),
     N_("модель скачана, но не запустилась. Файлы остались — «Повторить» попробует снова; или удалите")),
    (N_("модель скачана, но пробная картинка не вышла: {error}. Файлы остались — «Повторить» попробует снова; или "
        "удалите"),
     N_("модель скачана, но пробная картинка не вышла. Файлы остались — «Повторить» попробует снова; или удалите")),
    (N_("модель скачана, но пробное видео не вышло: {error}. Файлы остались — «Повторить» попробует снова; или "
        "удалите"),
     N_("модель скачана, но пробное видео не вышло. Файлы остались — «Повторить» попробует снова; или удалите")),
    # the engine itself
    (N_("llama-swap не отвечает"), N_("движок не отвечает")),
    (N_("llama-swap не ответил ({error})"), N_("движок не ответил")),
    (N_("llama-swap не выгрузил модели: {error}"), N_("движок не выгрузил модели")),
    (N_("llama-swap закрылся сразу после запуска — подробности в журнале {log}"),
     N_("движок закрылся сразу после запуска — подробности в журнале движка")),
    (N_("порт {port} занят: {name} (pid {pid}) — закройте эту программу, и хаб запустит llama-swap сам"),
     N_("место движка занято другой программой: {name} — закройте её, и хаб запустит движок сам")),
    (N_("llama-swap не запустился: {why}"), N_("движок не запустился: {why}")),
    (N_("не найден llama-server, который можно обновить"), N_("не найден движок, который можно обновить")),
    (N_("в последних выпусках llama.cpp нет сборки {build} для Windows"),
     N_("в последних выпусках движка нет версии для этой видеокарты")),
    (N_("в последнем выпуске llama-swap нет архива для Windows"),
     N_("в последнем выпуске движка нет архива для Windows")),
    (N_("в {folder} нет llama-server.exe"), N_("в папке движка нет его программы")),
    (N_("в {folder} нет sd-server.exe"), N_("в папке движка картинок нет его программы")),
    (N_("в архиве llama-swap нет llama-swap.exe ({folder})"), N_("в архиве движка нет его программы")),
    # the speed's measure (the tuning)
    (N_("рядом с llama-server нет llama-bench ({path}) — {advice}"),
     N_("рядом с движком нет программы замера скорости — {advice}")),
    (N_("в команде «{model}» есть макрос llama-swap, который AFO не подставит"),
     N_("в команде модели есть подстановка движка, которую AFO не подставит")),
    (N_("«{model}» запускается не llama.cpp или её команда записана в одну строку — подбирать нечего"),
     N_("эта модель запускается другим движком или её команда записана в одну строку — подбирать нечего")),
    (N_("в команде «{model}» AFO не разобрала {flags} — запишите в config.yaml число, тогда подбор пойдёт"),
     N_("AFO не разобрала числа в команде модели — запишите их в файл настроек движка, тогда подбор пойдёт")),
    (N_("«{model}» убрали из config.yaml, пока шёл замер"),
     N_("модель убрали из файла настроек движка, пока шёл замер")),
    (N_("с новыми настройками модель не запустилась ({error}) — конфиг возвращён"),
     N_("с новыми настройками модель не запустилась — прежние настройки возвращены")),
    (N_("с новыми настройками модель не запустилась ({error}); возвращать нечего — модели уже нет в config.yaml"),
     N_("с новыми настройками модель не запустилась; возвращать нечего — модели уже нет в файле настроек движка")),
    (N_("с новыми настройками модель не запустилась ({error}); прежние настройки уже на месте"),
     N_("с новыми настройками модель не запустилась; прежние настройки уже на месте")),
    (N_("с новыми настройками модель не запустилась ({error}); прежние настройки не возвращены — подробности в "
        "журнале хаба"),
     N_("с новыми настройками модель не запустилась; прежние настройки не возвращены — подробности в журнале хаба")),
    (N_("llama-bench не дал замеров — подробности в журнале хаба"),
     N_("замер скорости ничего не дал — подробности в журнале хаба")),
    (N_("llama-bench не смог: {error}"), N_("замер скорости не удался")),
    (N_("llama-server не ответил: {error}"), N_("модель не ответила на замере")),
    (N_("llama-server не ответил"), N_("модель не ответила на замере")),
    (N_("llama-server не запустился: {error}"), N_("модель не запустилась на замере")),
    (N_("llama-server не загрузил модель за {seconds} с"), N_("модель не загрузилась на замере за {seconds} с")),
    (N_("llama.cpp не взял черновую модель: {error}"), N_("движок не взял черновую модель")),
    (N_("llama.cpp не стал угадывать слоем MTP модели: {error}"), N_("движок не стал угадывать слоем MTP модели")),
]  # fmt: skip
UNKNOWN = N_("движок сообщил об ошибке")  # a text that names the engine's programs and no rule knows
CLAUSES = (": ", "; ", "(", "\n")  # where the part of a text that says them begins


def _shape(text: str) -> re.Pattern[str]:
    """A text with fields - «llama-swap не принял правку ({problem}) — …» - as a pattern that finds it filled in:
    a field any text, the last one to the text's end; a field met again - the same text."""
    parts = list(string.Formatter().parse(text))
    out, named = [], set()
    for i, (literal, field, _spec, _conversion) in enumerate(parts):
        out.append(re.escape(literal))
        if field is None:
            continue
        name = field.split(".")[0].split("[")[0]
        if name in named:
            out.append(f"(?P={name})")
            continue
        named.add(name)
        out.append(f"(?P<{name}>.*)" if i == len(parts) - 1 else f"(?P<{name}>.*?)")
    return re.compile("".join(out), re.S)


@cache
def _said() -> list[tuple[re.Pattern[str], str]]:
    """ENGINE_SAID as patterns, the hub's text in each language AFO speaks (the hub may speak another than the window
    for a moment: the person just chose); the longer texts first - a shorter one may stand inside a longer."""
    found = []
    for key, line in ENGINE_SAID:
        texts = {key, *(catalog(code).get(key) or key for code in LANGUAGES if code != SOURCE)}
        found += [(text, _shape(text), line) for text in texts]
    return [(pattern, line) for _text, pattern, line in sorted(found, key=lambda f: -len(f[0]))]


def _lower(text: str) -> str:
    return text[:1].lower() + text[1:]


def plain(text: str) -> str:
    """A text with the hub's refusals in it as a person reads it (DirectorIssues 193б): as it is when it names none of
    the engine's programs or its settings file; else each refusal of the hub's own (ENGINE_SAID) in AFO's words, its
    fields too, and what still names them - from where its part begins (after «: », «; », «(») - as its usual error's
    title (`explain`), or «движок сообщил об ошибке». Begins as it began: the hub's texts in lower case, the window's
    lines with their own words before them. The text itself is for «Подробнее» and the log."""
    if not text or not DEVELOPMENT.search(text):
        return text
    for pattern, line in _said():
        text = pattern.sub(lambda m, line=line: tr(line, **{k: plain(v or "") for k, v in m.groupdict().items()}),
                           text)  # fmt: skip
    found = DEVELOPMENT.search(text)
    if found is None:
        return text
    start = max((i + len(mark) for mark in CLAUSES if (i := text.rfind(mark, 0, found.start())) >= 0), default=0)
    head, usual = text[:start], explain(text[start:])
    said = _lower(usual[0]) if usual else tr(UNKNOWN)
    return head + said + (")" if head.count("(") > head.count(")") else "")
