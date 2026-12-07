# AFO

Единственный рабочий документ проекта. **Новая сессия: сначала прочитай разделы «Суть проекта» и «Правила работы» в конце
файла.** Что делать дальше — раздел «План».

## Карта файлов

Все файлы под git. Папки `data/`, `build/`, `.venv/` и другие, которых нет в git, сюда не входят.

### Корень

- `.gitattributes` — как git хранит файлы: переводы строк, двоичные типы
- `.gitignore` — что не попадает в git
- `.github/workflows/release.yml` — сборка установщика и AFO.app для Mac (`macos-26`) на GitHub по тегу vX.Y.Z и
  черновик выпуска
- `.github/workflows/tests.yml` — ruff и тесты текущего шага плана Mac на GitHub (`windows-2025`, `macos-26`) при
  каждой отправке рабочей ветки Mac
- `AFO.cmd` — запуск окна двойным щелчком, без консоли
- `CLAUDE.md` — инструкции Claude Code: работать по TechDoc.md, протокол взаимодействия
- `LICENSE` — лицензия GNU GPL 3
- `PRIVACY.md` — политика конфиденциальности, её требует подпись SignPath
- `README.md` — страница проекта на GitHub, в ней политика подписи кода
- `README.en.md` — та же страница по-английски
- `TechDoc.md` — этот файл, единственный рабочий документ: карта, план, суть, правила
- `pyproject.toml` — пакет, зависимости, настройки ruff и pytest
- `requirements.lock` — точные проверенные версии зависимостей (Windows)
- `requirements-macos.lock` — то же для macOS: снят на Mac, общие библиотеки — тех же версий (`tests/test_installer.py`)

### common/ — общий код хаба и окна

- `common/__init__.py` — пакет общего кода
- `common/crashes.py` — след от аварийного падения окна и хаба
- `common/disks.py` — диски компьютера и их тип (NVMe, SSD, HDD, USB) для установки моделей
- `common/efforts.py` — глубины размышлений по порядку и ближайшая, которую берёт модель, — для хаба и окна
- `common/gguf.py` — чтение заголовка файла GGUF для оценки памяти; словарь модели для пары с черновиком
- `common/hardlinks.py` — все имена одного файла (жёсткие ссылки)
- `common/hardware.py` — видеокарты компьютера (на Mac — его чип) для мастера первого запуска; что рисует и снимает
  компьютер (`pictures_here`; на Mac — Metal в общей памяти)
- `common/i18n.py` — перевод текстов: tr(), plural(), выбор языка
- `common/i18n_catalog.py` — сверка ключей английского каталога с кодом, `--sync` добавляет новые
- `common/invisible.py` — символы, которых человек не видит
- `common/kept_json.py` — JSON в папке данных, чтобы не выяснять одно и то же при каждом запуске
- `common/llama_memory.py` — сколько видеопамяти и ОЗУ займёт модель llama.cpp (с черновой моделью)
- `common/mac_hardware.py` — чип Mac: `sysctl`, устройство Metal и его предел, загрузка графики (IOKit)
- `common/locale/en.json` — английский каталог: русский текст из кода → перевод
- `common/logging_setup.py` — журналы всех процессов AFO
- `common/paths.py` — где AFO держит данные и установленное
- `common/picture_sizes.py` — ступени размера картинки, общие для хаба и окна
- `common/samepath.py` — путь, как его сравнивает диск (регистр Windows и Mac, NFC/NFD Mac), — для защиты
- `common/shellpath.py` — PATH оболочки входа Mac для окна и хаба, запущенных из Finder или при входе
- `common/plain_errors.py` — ошибки простыми словами

### hub/ — хаб: основные модули

- `hub/__init__.py` — пакет хаба
- `hub/__main__.py` — командная строка: запуск, остановка, токены, восстановление базы
- `hub/advisor.py` — какая модель подойдёт чату или задаче и сколько задача будет стоить
- `hub/agent_tools.py` — инструменты автономного агента за пределами проектов
- `hub/agents.py` — агенты хаба: запуск, очередь видеокарты (`_gpu`), итоги, возобновление
- `hub/api_reference.py` — справка по API из кода, по запросу: `python -m hub.api_reference`
- `hub/appcontainer.py` — скрипты агента в Windows AppContainer
- `hub/approvals.py` — очередь разрешений
- `hub/attachments.py` — файлы и картинки, отправленные с сообщением
- `hub/audio_cpp.py` — audio.cpp, движок добавленного звука фильма: сборка (на Mac — Metal, tar.gz), модели, один
  запуск — одна часть;
  высота голоса в реплике (`pitch_of`, `amiss`); слушатель — что слышно в звуке (`listen_args`, `hear`)
- `hub/voices/` — образцы девяти голосов диктора (`<id>.wav`): по образцу модель читает реплику этим голосом
- `hub/auth.py` — токены клиентов хаба
- `hub/autonomous.py` — автономный агент и его режимы
- `hub/autostart.py` — запуск AFO при входе в Windows (ключ Run) и в Mac (LaunchAgent); запуск llama-swap и его порт
- `hub/backup.py` — копии базы средствами SQLite
- `hub/budgets.py` — бюджеты платных моделей
- `hub/cards.py` — карточки проектов
- `hub/changes.py` — запись файлов моделями: diff, откат
- `hub/checks.py` — проверки проекта по его файлам: тесты, линтер, типы
- `hub/chat.py` — один ответ модели через шлюз с потоком в шину событий
- `hub/checkpoints.py` — контрольные точки цели
- `hub/claude_code.py` — Claude Code под управлением хаба
- `hub/commands.py` — команды, которые запускают модели
- `hub/compact.py` — определения инструментов по размеру модели
- `hub/completion.py` — автодополнение кода для редактора окна
- `hub/computer.py` — управление окнами программ: правила для обеих систем, сторона Windows (UI Automation)
- `hub/computer_mac.py` — сторона Mac управления окнами: клавиши Mac, разрешение «Универсальный доступ» (macOS 27:
  «Управление устройством и доступ к данным»), ввод человека, окна и дерево элементов (Accessibility API), снимок окна
  (`screencapture`), настоящий ввод (события Quartz) (M5)
- `hub/connections.py` — ключи, токены и адреса за паролем подключений
- `hub/context.py` — что модель узнаёт о проектах
- `hub/delegate.py` — инструменты координатора: раздача задач агентам, чтение их правок (`task_diff`)
- `hub/diagnostics.py` — «Проверить систему» и журналы для поддержки
- `hub/director.py` — «Режиссёр»: фильм из сцен, проверка снятых сцен, добавленный звук (диктор, музыка, звуки сцен),
  сцена «говорит в кадре» (губы под реплику); на Mac фильма нет — отказ словами
- `hub/editor.py` — что пользователь делает в VS Code
- `hub/engines.py` — движки локальных моделей: llama.cpp, llama-swap, sd.cpp (на Mac — архивы macOS arm64: tar.gz, у
  sd.cpp — zip, бит запуска сохраняется)
- `hub/enhance.py` — «Улучшить ролик»: части (RIFE, Real-ESRGAN, RelayVSR) — загрузка, запуск программ; (59)
  «Перерисовать всё» — глубина каждого момента (`hub/torch_scripts/depth.py`), VACE рисует по ней; «Камера» —
  ReCamMaster переснимает ролик другим движением (`hub/torch_scripts/camera.py`); на Mac (M3.3) — сборки RIFE и
  Real-ESRGAN для macOS (`MAC_PARTS`), движки на PyTorch (`hub/torch_engines.py`) — uv, Python и PyTorch для macOS,
  SAM 2.1 на MPS, остальное — отказ словами
- `hub/events.py` — шина событий: таблица `events` и живые подписчики
- `hub/export.py` — выгрузка карточки в проект
- `hub/ffmpeg.py` — ffmpeg: MP4 из ролика (со звуком — AAC), кадры, обложка, склейка фильма со звуком, сведение добавленного звука (`dub`); сборка 9.1 — Windows BtbN, Mac — закреплённая Martin Riedl
- `hub/fit.py` — беседа, переросшая окно контекста модели; сколько окна занято (`filled`, этап 40)
- `hub/goals.py` — цель чата: работа ход за ходом до результата
- `hub/gpu_card.py` — кто держит видеокарту: задание Студии, проба установки или звук фильма, и держит ли её от чатов (`gate`); одна очередь работы без человека (`lane`); что ещё на ней — игра или чужая модель (`other`), её ждёт фоновая работа; пришедшей во время работы она считается только по взгляду, сделанному после начала работы (`looked`)
- `hub/gpu_prefs.py` — «Видеокарта — моделям»: программы на карте (счётчики Windows), перевод на встроенную графику и «Вернуть как было»; чьи они — AFO или чужие (`own_pids`); игра или чужая модель на карте (`on_card`)
- `hub/guard.py` — страж цели
- `hub/hf.py` — Hugging Face: поиск и сведения о моделях
- `hub/hearing.py` — звук сцены услышан и оценён: изъяны по замеру полос, вопрос модели-режиссёру, вердикт дубля
- `hub/history.py` — версии файлов проекта
- `hub/judge.py` — судья цели
- `hub/language.py` — язык того, что хаб пишет людям
- `hub/limits.py` — сколько контекста получает модель
- `hub/links.py` — связи между проектами
- `hub/llama_config.py` — `config.yaml` llama-swap: чтение и запись настроек запуска; флаги угадывания вперёд по
  `--help` сборки (`server_flags`, `match_build`)
- `hub/locate.py` — найти работающий хаб или запустить новый, отдельно от запустившего (Windows — вне его задания,
  Mac — в своей сессии)
- `hub/macsandbox.py` — песочница скриптов агента на Mac (`sandbox-exec`): своя папка и Python, сеть по задаче
- `hub/mail.py` — почта автономного агента (IMAP/SMTP)
- `hub/mcp_client.py` — хаб как клиент внешних MCP-серверов
- `hub/mcp_server.py` — MCP-сервер хаба
- `hub/mcp_stdio.py` — stdio-переходник к MCP-серверу хаба
- `hub/meaning.py` — поиск по смыслу без векторов
- `hub/memory.py` — память автономного агента
- `hub/model_catalog.json` — подборка локальных моделей для установки; черновые модели для угадывания вперёд
- `hub/model_install.py` — установка моделей, пробный запуск по одной на видеокарте; черновые модели («Ускорить»);
  модели через Strata и их настройки (45.2в, 45.1в); на Mac картинки — в одной общей памяти, видео — только
  Wan2.2-TI2V-5B (`mac` в каталоге), его VAE — на процессоре (`MAC_VIDEO_VAE`, M3.4)
- `hub/model_scan.py` — модели, уже лежащие на дисках (на Mac — домашняя папка и диски в `/Volumes`)
- `hub/model_settings.py` — настройки моделей из окна
- `hub/notes.py` — заметки проекта для моделей
- `hub/openai_proxy.py` — хаб как OpenAI-совместимый сервер
- `hub/portable.py` — все настройки хаба одним файлом
- `hub/processes.py` — процессы и порты в папках проектов; кто слушает порт (на Mac — сокеты каждого процесса)
- `hub/programs.py` — программы компьютера и права агента на них
- `hub/programs_mac.py` — программы Mac для агента: пакеты `.app`, их имена на языке пользователя (M5)
- `hub/projects.py` — реестр проектов, дерево, файлы, git
- `hub/proving.py` — полигон и экзамен моделей
- `hub/pty_mac.py` — консоль терминала на Mac: псевдотерминал системы, оболочка входа человека и как ей дать команду
  (M1.2); сессия терминала — что он запустил (M1.3в)
- `hub/pty_win.py` — консоль терминала на Windows: ConPTY (pywinpty), оболочки Windows и их командные строки (M1.1);
  задание Windows терминала (M1.3в)
- `hub/release.py` — обновления самой AFO: на Windows — установщик, на Mac — `AFO.app` из образа `.dmg` целиком (M4.2)
- `hub/resources.py` — что нужно локальным моделям: файлы движка на диске, отвечает ли llama-swap; сканер, который
  качает свой движок AFO, когда его нет, и свою Strata там, где её модели помещаются (45.2б)
- `hub/retention.py` — сколько хаб хранит на диске
- `hub/rewrite.py` — модель правит выделенное в редакторе
- `hub/ripgrep.py` — загрузка ripgrep
- `hub/runtimes.py` — общий вход движков: чей запуск у модели (llama.cpp, картинки, Strata), что окно в нём меняет,
  мерит ли подбор, читается ли заголовок файла, качаются ли черновые модели (45.1)
- `hub/sandbox.py` — режим чата «Песочница»
- `hub/schedule.py` — задачи по расписанию и событиям
- `hub/search.py` — поиск по файлам проекта
- `hub/secret_filter.py` — секреты не попадают к моделям
- `hub/secrets.py` — хранение ключей в диспетчере учётных данных Windows и в Связке ключей Mac
- `hub/security.py` — с хабом говорят только программы этого компьютера
- `hub/server.py` — веб-приложение хаба: сборка и запуск служб
- `hub/settings.py` — адрес хаба и папка данных
- `hub/setup.py` — первый запуск: подбор и установка движков и моделей
- `hub/shellwords.py` — оболочка команд модели словами хаба: имя, вызов программы, проверка файла (PowerShell, zsh)
- `hub/singleton.py` — только один хаб одновременно
- `hub/snapshot.py` — снимок страницы этого компьютера или HTML-файла (Edge без окна) для модели, видящей картинки
- `hub/sound.py` — добавленный звук фильма: части движка (загрузка, удаление), голос, музыка, звук сцены;
  `listen` — что слышно в звуке, на процессоре
- `hub/stats.py` — что хаб узнал о моделях и расходах
- `hub/store.py` — запросы к базе: каталог, чаты, сообщения, расход
- `hub/strata.py` — своя Strata AFO: выпуск v0.2.18 с GitHub (sha256), движок из её подписанной ленты, свои папки
  и PATH без чужих Strata; её модели (`MODELS`), подготовка без запуска, окружение для llama-swap (45.2)
- `hub/strata_prepare.py` — запускается Python самой Strata: готовит модель её `Runner.run(start=False)`, шаги —
  строками JSON (45.2в)
- `hub/symbols.py` — индекс символов на tree-sitter
- `hub/syntax.py` — разбираются ли изменённые файлы
- `hub/system_status.py` — видеокарта, память, llama-swap, освобождение видеопамяти
- `hub/telegram.py` — разрешения с телефона через Telegram-бота
- `hub/terminals.py` — терминалы хаба: журнал, вывод клиентам, конец; консоль — слой своей системы (`hub/pty_win.py`,
  `hub/pty_mac.py`)
- `hub/tool_probe.py` — вызывает ли модель инструменты: один короткий запрос с инструментом по кнопке листа модели
- `hub/tools.py` — инструменты модели в чате
- `hub/tuning.py` — подбор настроек запуска замерами; угадывание вперёд — замер самим llama-server
- `hub/visual.py` — картинки и видео; улучшенный ролик — работа той же очереди (`improve`); на графике чипа Mac —
  ролик до 2 с, без «Качественнее»; ролик с VAE на процессоре после последнего шага ждёт до своего общего срока (M3.4)
- `hub/watch.py` — слежение за папками проектов
- `hub/web.py` — сеть для моделей хаба
- `hub/websearch.py` — поиск в сети (`web_search`)
- `hub/winjob.py` — Windows Job, а на Mac — сессия процесса с замером памяти: процессы агента, движков и терминалов
  уходят со всем, что запустили; процесс, кончившийся до `add`, берётся по номеру своей сессии (M3.3)

### hub/api/ — HTTP и WebSocket под /v1

- `hub/api/__init__.py` — сборка всех маршрутов /v1
- `hub/api/advice.py` — `/v1/advice`: совет по модели и цена задачи
- `hub/api/agents.py` — `/v1/agents`, `/v1/runs`: агенты и прогоны
- `hub/api/approvals.py` — `/v1/approvals`: очередь разрешений, «Недавно заблокировано»
- `hub/api/autostart.py` — `/v1/autostart`: запуск при входе в Windows
- `hub/api/budgets.py` — `/v1/budgets`: бюджеты
- `hub/api/cards.py` — карточка проекта
- `hub/api/changes.py` — что записали модели, постоянные ответы проекта
- `hub/api/claude_code.py` — `/v1/claude-code`: Claude Code пользователя
- `hub/api/connections.py` — `/v1/connections`: ключи и адреса
- `hub/api/conversations.py` — `/v1/conversations`: чаты и сообщения
- `hub/api/deps.py` — общие зависимости запросов: токен, права
- `hub/api/editor.py` — `/v1/editor`: сообщения расширения VS Code
- `hub/api/events_ws.py` — WebSocket `/v1/events`
- `hub/api/films.py` — `/v1/films`: фильмы «Режиссёра»
- `hub/api/goals.py` — цель чата
- `hub/api/history.py` — история файлов проекта
- `hub/api/install.py` — `/v1/install`: установка локальных моделей
- `hub/api/language.py` — `/v1/language`: язык хаба
- `hub/api/links.py` — `/v1/links`: связи проектов
- `hub/api/llama.py` — `/v1/llama`: настройки запуска в `config.yaml`
- `hub/api/mail.py` — `/v1/mail`: почта агента
- `hub/api/mcp_servers.py` — `/v1/mcp/servers`: внешние MCP-серверы
- `hub/api/memory.py` — `/v1/memory`, `/v1/skills`: память агента
- `hub/api/model_settings.py` — `/v1/model_settings`: настройки моделей
- `hub/api/models.py` — `/v1/models`: каталог моделей
- `hub/api/notes.py` — заметки проекта
- `hub/api/openai.py` — `/v1/openai`: OpenAI-совместимый сервер
- `hub/api/portable.py` — `/v1/settings`: перенос настроек
- `hub/api/processes.py` — `/v1/processes`: процессы и порты
- `hub/api/programs.py` — `/v1/programs`: программы для агента
- `hub/api/projects.py` — `/v1/projects`: реестр, дерево, файлы, git
- `hub/api/proving.py` — `/v1/proving`: полигон и экзамен
- `hub/api/release.py` — `/v1/release`: обновления AFO
- `hub/api/sandbox.py` — «Песочница» чата
- `hub/api/schedules.py` — `/v1/schedules`, тихие часы
- `hub/api/setup.py` — `/v1/setup`: мастер первого запуска
- `hub/api/sound.py` — `/v1/sound`: части движка звука
- `hub/api/enhance.py` — `/v1/enhance`: части «Улучшить ролик»
- `hub/api/stats.py` — `/v1/stats`: статистика
- `hub/api/support.py` — `/v1/support`: проверка системы и журналы
- `hub/api/system.py` — `/v1/health`, `/v1/info`
- `hub/api/terminals.py` — `/v1/terminals`: терминалы
- `hub/api/tuning.py` — `/v1/tune`: подбор настроек замерами
- `hub/api/visual.py` — `/v1/visual`: картинки и видео; `POST /v1/visual/improve` — «Улучшить ролик»

### hub/db/ — база SQLite

- `hub/db/__init__.py` — пакет базы
- `hub/db/database.py` — одно соединение SQLite на хаб
- `hub/db/migrate.py` — применение нумерованных миграций
- `hub/db/migrations/001_init.sql` — клиенты и токены, настройки, каталог моделей, чаты, сообщения, расход, события
- `hub/db/migrations/002_budgets.sql` — бюджеты
- `hub/db/migrations/003_projects.sql` — реестр проектов
- `hub/db/migrations/004_terminals.sql` — терминалы
- `hub/db/migrations/005_conversation_projects.sql` — проекты чата
- `hub/db/migrations/006_conversation_context.sql` — что входит в контекст чата
- `hub/db/migrations/007_project_cards.sql` — карточки проектов
- `hub/db/migrations/008_notes.sql` — заметки
- `hub/db/migrations/009_project_links.sql` — связи проектов
- `hub/db/migrations/010_conversation_tools.sql` — инструменты, отправленные чату вначале
- `hub/db/migrations/011_card_baseline.sql` — против чего подтверждена карточка
- `hub/db/migrations/012_approvals.sql` — очередь разрешений
- `hub/db/migrations/013_file_changes.sql` — правки файлов, разрешение на весь проект
- `hub/db/migrations/014_agents.sql` — агенты хаба
- `hub/db/migrations/015_subtasks.sql` — подзадачи координатора
- `hub/db/migrations/016_programs.sql` — программы и права агента
- `hub/db/migrations/017_model_settings.sql` — настройки моделей по версиям
- `hub/db/migrations/018_chat_instructions.sql` — инструкции чата
- `hub/db/migrations/019_autonomous.sql` — автономные задачи
- `hub/db/migrations/020_memory.sql` — память агента
- `hub/db/migrations/021_agent_access.sql` — доступ агента вне проектов
- `hub/db/migrations/022_mcp_servers.sql` — внешние MCP-серверы
- `hub/db/migrations/023_computer.sql` — журнал управления компьютером
- `hub/db/migrations/024_schedules.sql` — расписания и события
- `hub/db/migrations/025_sandbox_mode.sql` — режим «Песочница»
- `hub/db/migrations/026_model_installs.sql` — установки моделей
- `hub/db/migrations/027_refusal_vector.sql` — снятие отказов у модели
- `hub/db/migrations/028_chat_refusal_vector.sql` — снятие отказов в чате
- `hub/db/migrations/029_question_options.sql` — варианты ответа в вопросах
- `hub/db/migrations/030_chat_home_project.sql` — домашний проект чата
- `hub/db/migrations/031_goals.sql` — цели чатов
- `hub/db/migrations/032_goal_judge.sql` — судья цели
- `hub/db/migrations/033_proving.sql` — полигон и экзамен
- `hub/db/migrations/034_conversation_client.sql` — какой клиент создал чат
- `hub/db/migrations/035_model_installs_own_files.sql` — модели с дисков без копии
- `hub/db/migrations/036_delegated_tasks.sql` — пакеты задач координатора
- `hub/db/migrations/037_delegated_task_checks.sql` — критерии проверки задач пакета
- `hub/db/migrations/038_approval_hunks.sql` — разрешение части diff
- `hub/db/migrations/039_goal_guard.sql` — страж цели
- `hub/db/migrations/040_goal_milestones.sql` — этапы цели
- `hub/db/migrations/041_goal_checkpoints.sql` — контрольные точки цели
- `hub/db/migrations/042_goal_strong_model.sql` — сильная модель цели
- `hub/db/migrations/043_screen_cloud_per_task.sql` — видит ли облако окна, по задаче
- `hub/db/migrations/044_run_step_facts.sql` — факты шага прогона
- `hub/db/migrations/045_program_kinds.sql` — виды программ
- `hub/db/migrations/046_project_ports.sql` — порты проекта
- `hub/db/migrations/047_file_versions.sql` — версии файлов
- `hub/db/migrations/048_visual_jobs.sql` — задания на картинки
- `hub/db/migrations/049_visual_source.sql` — картинка по картинке
- `hub/db/migrations/050_visual_video.sql` — кадры и частота видео
- `hub/db/migrations/051_full_autonomy.sql` — режим агента «Полный»
- `hub/db/migrations/052_model_installs_trial_states.sql` — состояния пробного запуска
- `hub/db/migrations/053_visual_last_frame.sql` — последний кадр видео по двум кадрам
- `hub/db/migrations/054_approval_pass.sql` — «Разрешить» у отказа правил «Доверенного»
- `hub/db/migrations/055_visual_sampling.sql` — свои шаги и сила подсказки видео
- `hub/db/migrations/056_films.sql` — фильмы «Режиссёра» и их сцены
- `hub/db/migrations/057_film_checks.sql` — проверка сцен: выключатель фильма и что она сказала о сцене
- `hub/db/migrations/058_visual_sound.sql` — звук ролика: выключатель задания и что слышно
- `hub/db/migrations/059_film_sound.sql` — звук фильма: выключатель фильма и что слышно в сцене
- `hub/db/migrations/060_film_added_sound.sql` — добавленный звук фильма: голос диктора, музыка, реплика сцены
- `hub/db/migrations/061_film_heard.sql` — что услышано в звуке сцены и годится ли он
- `hub/db/migrations/062_visual_enhance.sql` — работа «Студии», что улучшает ролик: что и как улучшить, чей фильм
- `hub/db/migrations/063_delegated_files.sql` — свои файлы задачи координатора
- `hub/db/migrations/064_delegated_model.sql` — своя модель задачи координатора
- `hub/db/migrations/065_film_speaks.sql` — сцена «говорит в кадре» и её ролик с губами под реплику
- `hub/db/migrations/068_approval_flags.sql` — запрос разрешения хранит, разрушителен ли он и запускает ли неназванное
  (ВО45)
- `hub/db/migrations/069_goal_tests_accepted.sql` — «Принять изменения тестов»: от чего считаются тесты цели, и принятие
  среди её проверок (ВО14)

### hub/gateway/ — шлюз моделей

- `hub/gateway/__init__.py` — пакет шлюза
- `hub/gateway/anthropic_provider.py` — адаптер Anthropic
- `hub/gateway/base.py` — общие типы шлюза
- `hub/gateway/cloud_openai.py` — облачные провайдеры по протоколу OpenAI: OpenAI, DeepSeek, OpenRouter
- `hub/gateway/gemini_provider.py` — адаптер Gemini
- `hub/gateway/openai_compat.py` — OpenAI-совместимый адаптер (llama-swap)
- `hub/gateway/openai_responses.py` — адаптер OpenAI Responses
- `hub/gateway/registry.py` — адаптеры по провайдерам, таблица моделей, поиск модели по id
- `hub/gateway/text_calls.py` — вызов инструмента, который локальная модель написала текстом
- `hub/gateway/vertex_provider.py` — Gemini на Vertex AI

### hub/proving_tasks/ — учебные задания полигона

- `hub/proving_tasks/csv_report/exam/check.py` — скрытая проверка «Отчёт по продажам»
- `hub/proving_tasks/csv_report/files/sales.csv` — данные задания
- `hub/proving_tasks/csv_report/task.json` — описание задания
- `hub/proving_tasks/fizzbuzz/exam/check.py` — скрытая проверка «Почини FizzBuzz»
- `hub/proving_tasks/fizzbuzz/files/fizzbuzz.py` — код с ошибкой
- `hub/proving_tasks/fizzbuzz/files/test_fizzbuzz.py` — тесты задания
- `hub/proving_tasks/fizzbuzz/task.json` — описание задания
- `hub/proving_tasks/log_parse/exam/check.py` — скрытая проверка «Разбор журнала»
- `hub/proving_tasks/log_parse/files/app.log` — журнал для разбора
- `hub/proving_tasks/log_parse/files/logparse.py` — заготовка функции
- `hub/proving_tasks/log_parse/files/test_logparse.py` — тесты задания
- `hub/proving_tasks/log_parse/task.json` — описание задания
- `hub/proving_tasks/readme_docs/exam/check.py` — скрытая проверка «README по коду»
- `hub/proving_tasks/readme_docs/files/tool.py` — программа, которую надо описать
- `hub/proving_tasks/readme_docs/task.json` — описание задания
- `hub/proving_tasks/refactor/exam/check.py` — скрытая проверка «Вынеси повторяющийся код»
- `hub/proving_tasks/refactor/files/check_refactor.py` — проверка: цена с НДС считается в одном месте
- `hub/proving_tasks/refactor/files/inventory.py` — код с повторами
- `hub/proving_tasks/refactor/files/test_inventory.py` — тесты задания
- `hub/proving_tasks/refactor/task.json` — описание задания
- `hub/proving_tasks/shop_bug/exam/check.py` — скрытая проверка «Найди ошибку в магазине»
- `hub/proving_tasks/shop_bug/files/shop/__init__.py` — маленький магазин: корзина и скидка
- `hub/proving_tasks/shop_bug/files/shop/cart.py` — корзина
- `hub/proving_tasks/shop_bug/files/shop/discounts.py` — скидка
- `hub/proving_tasks/shop_bug/files/shop/money.py` — деньги в центах
- `hub/proving_tasks/shop_bug/files/test_shop.py` — тесты задания
- `hub/proving_tasks/shop_bug/task.json` — описание задания

### installer/ — установщик

- `installer/__init__.py` — пакет установщика
- `installer/afo.iss` — мастер установки Inno Setup
- `installer/build.py` — сборка папки программы и установщика; на Mac — `AFO.app` и `.dmg` (M4.1)
- `installer/mac_launcher.c` — запускатель `AFO.app`: Python программы с `-m app` из `Contents/Resources` (M4.1)

### vscode/ — расширение VS Code

- `vscode/.vscodeignore` — что не входит в пакет расширения
- `vscode/extension.js` — сообщает хабу открытый файл и команды терминалов
- `vscode/l10n/bundle.l10n.ru.json` — русские строки расширения
- `vscode/lib.js` — чистые функции расширения
- `vscode/package.json` — описание расширения
- `vscode/package.nls.json` — английские подписи
- `vscode/package.nls.ru.json` — русские подписи
- `vscode/test/lib.test.js` — тесты `lib.js`

### app/ — окно: основа

- `app/__init__.py` — пакет окна
- `app/__main__.py` — вход: `python -m app` открывает окно, находит или запускает хаб
- `app/events.py` — живые события хаба на фоновом потоке → сигналы Qt
- `app/hub_client.py` — клиент API хаба
- `app/palette.py` — цвета и размеры тёмной и светлой темы
- `app/presenter.py` — что показывает окно, простым текстом, без Qt
- `app/render.py` — Markdown → то, что показывает чат
- `app/tasks.py` — блокирующие вызовы вне потока окна
- `app/vscode.py` — «Открыть в VS Code»

### app/ui/ — окно: логика для QML

- `app/ui/__init__.py` — пакет интерфейса Qt Quick
- `app/ui/agent_keys_view.py` — ключи API для запросов агента
- `app/ui/agents.py` — агенты хаба в окне
- `app/ui/approvals.py` — очередь разрешений в окне
- `app/ui/autonomy.py` — режим «Агент»
- `app/ui/brand.py` — значок AFO: `.ico` Windows, `.icns` Mac
- `app/ui/chat_folder.py` — папка чата Claude Code без проекта
- `app/ui/check_view.py` — «Проверить систему»
- `app/ui/commands.py` — палитра команд Ctrl+K
- `app/ui/completions.py` — дополнения и переход к определению без модели
- `app/ui/composer.py` — упоминания в поле ввода
- `app/ui/computer_view.py` — агент на рабочем столе глазами человека, клавиша остановки
- `app/ui/computer_view_mac.py` — то же на Mac: место окна, рамка не прячется, клавиша ⌃⌥⌘. (M5.3а)
- `app/ui/connections.py` — подключения
- `app/ui/controller.py` — главная логика окна для QML
- `app/ui/editor.py` — редактор кода
- `app/ui/enhance_view.py` — «Улучшить ролик» в окне: выбор, части, работа в очередь «Студии»
- `app/ui/feed.py` — лента событий
- `app/ui/feed_rows.py` — строки ленты
- `app/ui/film_view.py` — «Режиссёр» в Студии: фильм из сцен, его добавленный звук и части движка звука
- `app/ui/finder.py` — поиск и замена в редакторе
- `app/ui/ghost.py` — серый текст модели после курсора
- `app/ui/goal_view.py` — цель чата
- `app/ui/highlighter.py` — подсветка кода
- `app/ui/history_view.py` — «История файла»
- `app/ui/hitches.py` — сторож задержек потока окна
- `app/ui/icons.py` — поставщик значков для QML
- `app/ui/install_view.py` — установка моделей
- `app/ui/links_text.py` — связи проектов текстом
- `app/ui/logo.png` — логотип AFO
- `app/ui/mail_view.py` — почта агента
- `app/ui/main.py` — запуск QML-окна
- `app/ui/mcp_view.py` — внешние MCP-серверы
- `app/ui/memory_view.py` — память агента
- `app/ui/mentions.py` — фокус по упоминанию
- `app/ui/model_setup.py` — настройки моделей
- `app/ui/models.py` — списочные модели для QML
- `app/ui/notify.py` — уведомления вне окна
- `app/ui/programs.py` — программы для агента
- `app/ui/project_rows.py` — данные проекта → строки QML
- `app/ui/projects.py` — сторона проектов
- `app/ui/proving_view.py` — полигон и экзамен
- `app/ui/reader.py` — текст просмотрщика
- `app/ui/release_view.py` — обновления AFO
- `app/ui/rewrite.py` — правка выделенного моделью
- `app/ui/rows.py` — данные хаба → словари для QML
- `app/ui/sandbox_view.py` — «Песочница»
- `app/ui/schedule_view.py` — расписания
- `app/ui/setup_view.py` — мастер первого запуска
- `app/ui/snap.py` — поведение окна без рамки в Windows
- `app/ui/tasks_view.py` — доска координатора
- `app/ui/term_screen.py` — экран терминала
- `app/ui/terminals.py` — панель терминалов
- `app/ui/theme.py` — тема для QML
- `app/ui/transfer_view.py` — перенос настроек
- `app/ui/translator.py` — перевод QML
- `app/ui/units.py` — позиции Qt (UTF-16) и индексы Python: одна пара на всё окно (ВО49)
- `app/ui/visual_view.py` — «Студия»: картинки и видео вручную (на графике чипа Mac — ролик 1–2 с, время заранее)

### app/ui/qml/ — экраны и элементы окна

- `app/ui/qml/AgentAccessSheet.qml` — лист: папки и сайты для агента
- `app/ui/qml/AgentComposer.qml` — поле ввода режима «Агент»
- `app/ui/qml/AgentView.qml` — основная область режима «Агент»
- `app/ui/qml/AgentsSheet.qml` — лист агентов хаба
- `app/ui/qml/ApprovalBanner.qml` — карточка разрешений над беседой
- `app/ui/qml/ApprovalCard.qml` — один запрос разрешения
- `app/ui/qml/AssistantMessage.qml` — ответ модели
- `app/ui/qml/BudgetsSheet.qml` — лист бюджетов
- `app/ui/qml/CardSheet.qml` — редактор карточки проекта
- `app/ui/qml/ChatFolderBar.qml` — полоса папки чата
- `app/ui/qml/ChatView.qml` — беседа
- `app/ui/qml/CheckSheet.qml` — лист проверки системы
- `app/ui/qml/Chip.qml` — компактная кнопка в поле ввода
- `app/ui/qml/CodeBlock.qml` — блок кода в ответе
- `app/ui/qml/CodeEditor.qml` — редактируемый текст вкладки
- `app/ui/qml/CodePieces.qml` — просмотр слишком большого файла
- `app/ui/qml/CodeView.qml` — просмотр файла или diff
- `app/ui/qml/CommandPalette.qml` — палитра команд Ctrl+K
- `app/ui/qml/Composer.qml` — поле ввода чата; под ним — сколько контекста модели занято (этап 40)
- `app/ui/qml/ComputerFrame.qml` — рамка и «Стоп» вокруг окна, которым управляет агент
- `app/ui/qml/ConfirmDialog.qml` — диалог подтверждения
- `app/ui/qml/ConnectionsSheet.qml` — лист подключений
- `app/ui/qml/ContextSheet.qml` — инспектор контекста
- `app/ui/qml/DirectorView.qml` — «Режиссёр» в Студии: фото, идея, карточки сцен, плеер, склейка, лист «Звук фильма»
- `app/ui/qml/ErrorMessage.qml` — карточка ошибки
- `app/ui/qml/FeedSheet.qml` — лист ленты событий
- `app/ui/qml/Field.qml` — однострочное поле
- `app/ui/qml/FindBar.qml` — полоса поиска и замены
- `app/ui/qml/GitMark.qml` — отметка git у файла
- `app/ui/qml/GoalBar.qml` — полоса цели над полем ввода
- `app/ui/qml/GoalSheet.qml` — договор цели
- `app/ui/qml/HistorySheet.qml` — лист истории файла
- `app/ui/qml/HubNote.qml` — слово хаба модели между ходами
- `app/ui/qml/ImproveSheet.qml` — лист «Улучшить ролик»: размер, движение, губы, камера, предмет, формат, части
- `app/ui/qml/Icon.qml` — значок с цветом темы
- `app/ui/qml/IconButton.qml` — плоская кнопка-значок
- `app/ui/qml/InstallSheet.qml` — лист установки моделей
- `app/ui/qml/Kbd.qml` — подсказка клавиш
- `app/ui/qml/KeysSection.qml` — раздел ключей API агента
- `app/ui/qml/LoginElsewhere.qml` — при входе в Windows запускается другая копия AFO: её папка и «Запускать эту»
- `app/ui/qml/MailSection.qml` — раздел почты агента
- `app/ui/qml/Main.qml` — главное окно
- `app/ui/qml/McpSection.qml` — раздел MCP-серверов
- `app/ui/qml/MemorySheet.qml` — лист памяти агента
- `app/ui/qml/MenuPopup.qml` — маленькое меню
- `app/ui/qml/Meter.qml` — подпись, полоска и значение
- `app/ui/qml/ModelsSheet.qml` — лист настроек моделей
- `app/ui/qml/NewProgramPopup.qml` — вопрос о новой программе
- `app/ui/qml/OnOff.qml` — выключатель листов и панелей: галочка или крестик с названием
- `app/ui/qml/PlainButton.qml` — текстовая кнопка
- `app/ui/qml/ProgramsSheet.qml` — лист программ для агента
- `app/ui/qml/ProjectSheet.qml` — настройки проекта
- `app/ui/qml/ProjectView.qml` — основная область проектов
- `app/ui/qml/ProjectsPanel.qml` — боковая панель проектов
- `app/ui/qml/Prose.qml` — текст ответа
- `app/ui/qml/ProvingSheet.qml` — лист полигона и экзамена
- `app/ui/qml/Pulse.qml` — индикатор работы
- `app/ui/qml/RenameDialog.qml` — переименование чата
- `app/ui/qml/SandboxBar.qml` — полоса «Песочницы»
- `app/ui/qml/SandboxSheet.qml` — лист «Песочницы»
- `app/ui/qml/ScheduleList.qml` — список расписаний
- `app/ui/qml/SchedulePanel.qml` — «Когда» новой задачи
- `app/ui/qml/SectionTitle.qml` — маленький заголовок
- `app/ui/qml/Segmented.qml` — один выбор из нескольких
- `app/ui/qml/Separator.qml` — вертикальный разделитель
- `app/ui/qml/SettingsAboutSheet.qml` — настройки: о программе
- `app/ui/qml/SettingsAgentSheet.qml` — настройки: автономный агент
- `app/ui/qml/SettingsHubSheet.qml` — настройки: хаб
- `app/ui/qml/SettingsLookSheet.qml` — настройки: язык и вид
- `app/ui/qml/SettingsModelsSheet.qml` — настройки: модели
- `app/ui/qml/SettingsSheet.qml` — список настроек
- `app/ui/qml/SettingsStartupSheet.qml` — настройки: запуск
- `app/ui/qml/SettingsTransferSheet.qml` — настройки: перенос
- `app/ui/qml/Sheet.qml` — выдвижная панель справа, основа листов
- `app/ui/qml/Sidebar.qml` — боковая панель
- `app/ui/qml/SoftShadow.qml` — мягкая тень без шейдеров
- `app/ui/qml/StatusBar.qml` — строка состояния
- `app/ui/qml/SymbolBadge.qml` — вид определения одной буквой
- `app/ui/qml/TasksBar.qml` — полоса задач координатора
- `app/ui/qml/TasksSheet.qml` — доска координатора
- `app/ui/qml/TerminalPanel.qml` — панель терминалов
- `app/ui/qml/ThinScrollBar.qml` — тонкая полоса прокрутки
- `app/ui/qml/Thinking.qml` — размышления модели
- `app/ui/qml/TitleBar.qml` — заголовок окна
- `app/ui/qml/ToolCalls.qml` — вызовы инструментов в ответе
- `app/ui/qml/TransferSheet.qml` — загрузка настроек
- `app/ui/qml/UserMessage.qml` — сообщение пользователя
- `app/ui/qml/StudioView.qml` — экран «Студия»: картинки и видео (48.7; был лист «Нарисовать»)
- `app/ui/qml/WaitingPopup.qml` — кто ждёт ответа, «Недавно заблокировано»
- `app/ui/qml/WizardSheet.qml` — мастер первого запуска

### app/ui/icons/ и app/ui/fonts/ — значки и шрифты

- `app/ui/icons/*.svg` — значки Lucide, имя говорит, что нарисовано: activity.svg, arrow-left.svg, arrow-up.svg, bot.svg, check.svg, chevron-down.svg, chevron-right.svg, cloud.svg, copy.svg, cpu.svg, diff.svg, ellipsis.svg, external-link.svg, file.svg, folder-plus.svg, folder.svg, git-branch.svg, git-commit-horizontal.svg, history.svg, image.svg, key-round.svg, keyboard.svg, layers.svg, list-tree.svg, lock.svg, message-square.svg, moon.svg, panel-left.svg, paperclip.svg, pencil.svg, pin.svg, plus.svg, power.svg, refresh-cw.svg, search.svg, shield-check.svg, sliders-horizontal.svg, sparkle.svg, square-terminal.svg, sun.svg, trash.svg, wallet.svg, x.svg, zap.svg
- `app/ui/icons/LICENSE-lucide.txt` — лицензия значков
- `app/ui/fonts/Inter-*.ttf` — шрифт интерфейса Inter: Inter-Bold.ttf, Inter-BoldItalic.ttf, Inter-Italic.ttf, Inter-Regular.ttf, Inter-SemiBold.ttf
- `app/ui/fonts/JetBrainsMono-*.ttf` — моноширинный шрифт JetBrains Mono: JetBrainsMono-Bold.ttf, JetBrainsMono-Italic.ttf, JetBrainsMono-Regular.ttf
- `app/ui/fonts/LICENSE-Inter.txt` — лицензия Inter
- `app/ui/fonts/LICENSE-JetBrainsMono.txt` — лицензия JetBrains Mono

### tests/ — тесты и подставные программы

- `tests/conftest.py` — изоляция тестов: папка данных, секреты, язык, буфер обмена; упавший тест с хабом пишет
  проверки целей (M1.7)
- `tests/fake_agent_frame.py` — рамка агента и «Стоп» окна AFO (`ComputerFrame.qml`) в своём процессе на настоящем
  экране Mac вокруг данного окна; что о них говорит сам Mac — в файл (M5.3а)
- `tests/fake_app_window.py` — своё тестовое окно для управления компьютером (на Mac — показано, не отнимая у человека
  клавиатуру)
- `tests/fake_audio_cli.py` — подставной движок звука: настоящий процесс, пишет настоящий WAV; как слушатель
  называет звук по его тону
- `tests/fake_claude.py` — подставной `claude`
- `tests/fake_enhance.py` — подставные программы «Улучшить ролик» (RIFE, Real-ESRGAN, sd-cli): настоящий процесс,
  пишет кадры
- `tests/fake_mail_server.py` — подставной почтовый сервер
- `tests/fake_mcp_server.py` — подставной MCP-сервер; по файлу-флагу `NOTES_SILENCE` замолкает живым (на Mac
  замороженный процесс остановил бы цикл хаба, M1.7)
- `tests/folder_link.py` — связь папок, как её делает система: junction на Windows, символическая ссылка на Mac
- `tests/stand_in.py` — подставная программа, которую хаб запускает как настоящую: `.cmd` на Windows, сценарий оболочки
  без расширения на Mac (llama-server)
- `tests/test_advisor.py` — совет по модели и цена задачи
- `tests/test_agent_tools.py` — инструменты автономного агента
- `tests/test_agents.py` — агенты хаба
- `tests/test_anthropic.py` — адаптер Anthropic
- `tests/test_api.py` — HTTP и WebSocket API
- `tests/test_api_reference.py` — справка по API
- `tests/test_app_client.py` — клиент хаба
- `tests/test_approvals.py` — очередь разрешений
- `tests/test_attachments.py` — вложения
- `tests/test_auth.py` — токены
- `tests/test_autonomous.py` — автономный агент
- `tests/test_autostart.py` — запуск при входе
- `tests/test_backup.py` — копии базы
- `tests/test_budgets.py` — бюджеты
- `tests/test_cards.py` — карточки проектов
- `tests/test_changes.py` — запись файлов моделями
- `tests/test_chat.py` — чат через хаб целиком
- `tests/test_checks.py` — проверки проекта по его файлам
- `tests/test_checkpoints.py` — контрольные точки цели
- `tests/test_claude_code.py` — Claude Code под хабом
- `tests/test_client_rights.py` — права клиентов кроме окна
- `tests/test_cloud_openai.py` — OpenAI, DeepSeek, OpenRouter
- `tests/test_code_editor.py` — редактор кода
- `tests/test_commands.py` — команды моделей
- `tests/test_compact.py` — размер определений инструментов
- `tests/test_completion.py` — автодополнение
- `tests/test_computer.py` — управление настоящими окнами, на компьютере пользователя не запускать
- `tests/test_computer_rules.py` — правила управления окнами: решение без настоящего ввода и окон, на Windows и Mac
- `tests/test_computer_view_mac.py` — рамка агента и «Стоп» на настоящем экране Mac: слово самого Mac о её окнах
- `tests/test_computer_mac.py` — сторона Mac управления окнами: настоящие вызовы Mac, своё тестовое окно процессом
- `tests/test_connections.py` — подключения
- `tests/test_context.py` — слои контекста
- `tests/test_db.py` — база и миграции
- `tests/test_diagnostics.py` — проверка системы, простые слова
- `tests/test_director.py` — «Режиссёр»: фильм, сцены, очистка
- `tests/test_editor.py` — сообщения VS Code
- `tests/test_engines.py` — движки моделей
- `tests/test_entry_points.py` — настоящие процессы хаба и окна
- `tests/test_export.py` — выгрузка карточки
- `tests/test_ffmpeg.py` — ffmpeg
- `tests/test_fit.py` — длинная беседа и окно контекста
- `tests/test_gateway.py` — OpenAI-совместимый адаптер
- `tests/test_gemini.py` — адаптер Gemini
- `tests/test_goal_ui.py` — цель в окне
- `tests/test_goals.py` — цель чата
- `tests/test_guard.py` — страж цели
- `tests/test_hardware.py` — что решает картинки и видео на этом компьютере
- `tests/test_history.py` — версии файлов
- `tests/test_history_ui.py` — история файла в окне
- `tests/test_i18n.py` — перевод
- `tests/test_installer.py` — установщик
- `tests/test_judge.py` — судья цели
- `tests/test_license.py` — лицензия
- `tests/test_links.py` — связи проектов
- `tests/test_llama_config.py` — `config.yaml` llama-swap
- `tests/test_logging.py` — журналы
- `tests/test_mail.py` — почта агента
- `tests/test_mcp.py` — MCP-сервер хаба
- `tests/test_mcp_client.py` — хаб как MCP-клиент
- `tests/test_mcp_stdio.py` — stdio-переходник
- `tests/test_meaning.py` — поиск по смыслу
- `tests/test_memory.py` — память агента
- `tests/test_mentions.py` — упоминания
- `tests/test_model_install.py` — установка моделей
- `tests/test_model_scan.py` — модели на дисках
- `tests/test_model_settings.py` — настройки моделей
- `tests/test_name.py` — имя AFO
- `tests/test_notes.py` — заметки
- `tests/test_openai_proxy.py` — OpenAI-совместимый сервер
- `tests/test_openai_responses.py` — адаптер Responses
- `tests/test_paths.py` — пути данных
- `tests/test_plain.py` — простые слова окна
- `tests/test_portable.py` — перенос настроек
- `tests/test_presenter.py` — тексты окна без окна
- `tests/test_prices.py` — цены моделей
- `tests/test_processes.py` — процессы и порты
- `tests/test_programs.py` — программы для агента
- `tests/test_programs_mac.py` — программы Mac для агента: настоящие папки программ и свои пакеты `.app`
- `tests/test_projects.py` — проекты
- `tests/test_proving.py` — полигон и экзамен
- `tests/test_proving_ui.py` — полигон в окне
- `tests/test_release.py` — обновления AFO
- `tests/test_render.py` — Markdown
- `tests/test_retention.py` — хранение на диске
- `tests/test_ripgrep.py` — ripgrep
- `tests/test_runtimes.py` — общий вход движков
- `tests/test_sandbox.py` — «Песочница»
- `tests/test_save.py` — сохранение из редактора
- `tests/test_schedule.py` — расписания
- `tests/test_search.py` — поиск по проекту
- `tests/test_secret_filter.py` — фильтр секретов
- `tests/test_secrets.py` — хранилище секретов
- `tests/test_setup.py` — мастер первого запуска, сторона хаба
- `tests/test_singleton.py` — один хаб
- `tests/test_sound.py` — добавленный звук фильма: части движка, диктор, музыка, звуки сцен
- `tests/test_snap.py` — прилипание окна
- `tests/test_snapshot.py` — снимок страницы: настоящий Edge, адреса, координатор, видящий картинки
- `tests/test_stats.py` — статистика
- `tests/test_status.py` — состояние видеокарты и памяти
- `tests/test_strata.py` — своя Strata: установка, сканер, модели через неё и их настройки — подставная Strata
  настоящим процессом
- `tests/test_symbols.py` — индекс символов
- `tests/test_telegram.py` — разрешения через Telegram
- `tests/test_tasks.py` — очередь окна для запросов к хабу: долгий запрос не держит место
- `tests/test_terminals.py` — терминалы
- `tests/test_text_calls.py` — вызов инструмента, написанный моделью текстом
- `tests/test_together.py` — сквозные сценарии нескольких модулей
- `tests/test_tools.py` — инструменты чата
- `tests/test_tuning.py` — подбор настроек замерами
- `tests/test_ui.py` — окно: контроллер и настоящий QML
- `tests/test_ui_bounds.py` — длинные имена в окне, контраст
- `tests/test_vertex.py` — Vertex AI
- `tests/test_visual.py` — картинки и видео
- `tests/test_watch.py` — слежение за проектами
- `tests/test_web.py` — сеть моделей
- `tests/test_websearch.py` — поиск в сети

### tests/stress/ — нагрузочный стенд (`pytest -m stress`)

- `tests/stress/__init__.py` — пакет стенда
- `tests/stress/conftest.py` — настройка стенда и пределы
- `tests/stress/stand.py` — общие части стенда
- `tests/stress/test_chat.py` — длинный чат: 1000 сообщений
- `tests/stress/test_editor_typing.py` — редактор на файле 1 МБ
- `tests/stress/test_meaning.py` — поиск по смыслу на коде AFO
- `tests/stress/test_project.py` — большой проект: 20 000 файлов
- `tests/stress/test_scroll.py` — прокрутка
- `tests/stress/test_start.py` — время запуска хаба и окна
- `tests/stress/test_terminal.py` — болтливый терминал: 200 000 строк

## План

Записан по слову пользователя 2026-11-12. Этап начинается только по его слову, первый ответ по этапу — план без кода
(Правило 1). Сделанный шаг отмечается здесь в том же коммите. Номера строк — на 2026-11-12: перед работой сверить.

### Цель

Человек без усилий пользуется локальными моделями на самой большой для своего компьютера скорости. AFO сам ставит
нужные программы, сам подбирает модель и настройки; человеку остаётся один щелчок там, где нужен выбор.

### Решения пользователя (2026-11-12)

- Программы (llama.cpp, llama-swap, Strata) AFO скачивает сам при входе: сканер видит, чего нет, и докачивает.
- Первую модель AFO предлагает (мастер открывается сам, один щелчок), но сам не качает. Модели Strata (от 58 ГБ) —
  тоже по щелчку.
- Порт llama-swap (8080) занят чужой программой — llama-swap сам переходит на свободный.
- Черновую модель для ускорения AFO качает сам; кнопка «Ускорить» делает то же сразу.
- Strata (`github.com/Niko1221/Strata`, лицензия MIT): AFO ставит её сам там, где её модели помещаются. В README —
  что она делает, как ставится, благодарность автору.
- «Поместится ли модель» считается от сохранённых характеристик компьютера (`computer.json`), а не от занятого сейчас:
  видеопамять − 1 ГБ, ОЗУ − 3 ГБ (пользователь назвал 2–3; 3 — Windows 11 держит около 3). Запасы для опытных
  меняются в «Настройки → Модели».
- В окне видно, сколько контекста заполнено; щелчок ведёт к настройке контекста модели.
- Поиск на Hugging Face: больше фильтров, «подходит ли этому компьютеру» прямо в списке, вместо «bits per weight» —
  слова о качестве.
- Лицензия (2026-11-13): строго или шире, решает человек в самом фильтре — «любая», «свободная» (Apache, MIT, BSD,
  CC-BY: для работы без условий), «можно для работы» (плюс свои лицензии Llama, Gemma, Qwen — со своими условиями); и
  в открытом репозитории — что разрешает его лицензия, простыми словами.
- Черновик не помещается при нынешнем контексте (2026-11-13): контекст сам не уменьшается. Замер пробует ещё
  «черновик целиком в видеопамяти + на N слоёв модели меньше на видеокарте» — записывается, только если он быстрее
  лучшего без черновика (ngram или без угадывания) больше чем на 3 %. Иначе — ngram, а в окне: сколько черновику не
  хватает и при каком контексте он поместится; решает человек.
- Трей и видеокарта (2026-11-13, этап 43 — перед Strata): крестик окна не закрывает AFO, а прячет в трей; «Выход» в
  меню трея останавливает всё — окно, хаб, модели. AFO запускается вместе с Windows сразу в трей. Все неигровые
  программы, что рисуют на видеокарте, AFO сам переводит на встроенную графику (настройка Windows «Графика»), чтобы
  видеопамять осталась моделям; они остаются там и после выхода из AFO — вернуть можно только в настройках AFO
  («Вернуть как было»). Программы AFO сам не перезапускает — говорит, что перевод вступит после перезапуска.
- Ускорение для всех моделей (2026-11-14, этап 44 — перед Strata): не новые движки, а то, что уже есть в llama.cpp, —
  эксперты MoE в ОЗУ и их кэш на видеокарте, угадывание вперёд MTP, DFlash, EAGLE-3. Что из этого быстрее, AFO
  решает замером на этом компьютере, как в этапе 42; пишется только то, что быстрее.
- Движки — сменные части (2026-11-14, шаг 45.1): своего движка не пишем; своё у AFO — решения (что где держать, какое
  угадывание, какой контекст) и замер, а движки (llama.cpp, Strata, потом другие) стоят за одним общим входом.
- KTransformers (2026-11-14, этап 46): на Windows он работает только в WSL — AFO ставит его сам, но только спросив
  человека и сказав, что будет (права администратора, WSL, память, место на диске). Сначала замер: стоит ли он того.

### Как это выглядит (примеры; скорости условные, настоящие даёт замер)

1. Ноутбук: RTX 3060 6 ГБ, 16 ГБ ОЗУ, в IntelliJ запущен Tomcat на 8080. При входе строка «Скачиваю программу для
   локальных моделей… 340 из 820 МБ», без вопросов; llama-swap встаёт на свободный порт. Мастер предлагает модель,
   которая целиком в видеопамяти. После установки — подбор, ngram, черновая модель: «Ускорено: 38 → 61 ток/с». Под
   полем ввода — «Контекст: 3,2 тыс. из 32 тыс.».
2. 24 ГБ видеопамяти и 96 ГБ ОЗУ: сканер ставит Strata (~72 МБ). Мастер предлагает Qwen3.8-Flash-Next через Strata:
   «самая сильная для этого компьютера, ~100 ток/с, 58 ГБ» (по щелчку). Модель запускает llama-swap, как сейчас
   «coder» у автора AFO.
3. Компьютер со своим llama-swap и Strata (как у автора AFO): сканер ничего не качает и не трогает.
4. Без видеокарты: сборка llama.cpp для процессора, маленькая модель, из ускорения — ngram.

### Что уже есть и остаётся

- Сборка llama.cpp под видеокарту (`hardware.build_for` в `hub/setup.py`).
- Самая сильная модель, которая целиком влезает в видеопамять (`suggestions` в `hub/setup.py`).
- Самый большой контекст, который помещается (`CONTEXTS` и `launch_plan` в `hub/model_install.py`).
- Подбор flash attention, KV-кэша и ubatch замером (`hub/tuning.py`).

### Что найдено (2026-11-12)

1. Мастер принимает любую программу на порту llama-swap за llama-swap: `Setup.state` (`hub/setup.py` 103–104) верит
   `autostart.answers` (любой код ниже 500), а «Проверить систему» сначала смотрит `port_taken`. Мастер сам не
   открывается, кнопки «Установить движок» в нём нет. → 39.1
2. После «Позже» мастер сам больше не открывается (`app/ui/setup_view.py` 182, 263–265); лист установки пишет «нет
   конфига llama-swap», но к мастеру не ведёт. → 39.3
3. `room()` (`hub/model_install.py` 145–161) считает от занятого сейчас. При загруженной модели видеопамять —
   «всего − 1,6 ГБ», ОЗУ — «всего − занято сейчас − 4 ГБ», и ОЗУ, которую держит та же модель, не считается
   освобождаемой: модели в 3 ГБ на карте 6 ГБ «не поместятся» (скриншот с ноутбука, 14B из Ollama загружена). → 38.1
4. Буферы llama.cpp — две цифры: 0,8 ГБ (`common/llama_memory.py` 16, её берёт установщик) и 1,5 ГБ (`hub/tuning.py`
   62). → 38.1, одна цифра по замеру
5. Подбор мерит `llama-bench`, у которого нет черновой модели. В llama.cpp b11899 угадывание задают `--spec-type`
   (draft-simple, draft-mtp, ngram-*), `--spec-draft-model` (`-md`), `--spec-draft-ngl`, `--spec-draft-n-max`; старый
   `--draft-max` удалён и роняет запуск. В ответе сервера есть `timings.predicted_per_second` и `draft_n_accepted`. → 42
6. Окно не показывает заполнение контекста: `chat.done` несёт сумму за ход (`hub/chat.py` 1583–1597), а не размер
   последнего запроса. Настройка контекста — глубоко в «Настройки → Модели» (`ModelsSheet.qml` 456). → 40
7. Фильтры поиска: задача (разговоры, код, понимает картинки), размер, порядок, «без снятых отказов» (`hub/hf.py`
   45–46, `app/ui/install_view.py` 52–55). Подходит ли модель, видно только в открытом репозитории. → 41
8. Strata запускает только Qwen3.8-Flash-Next (архитектура `qwen4exp`, от 58 ГБ), другие модели не берёт. Скорость у
   неё — от угадывания вперёд (`--spec`, MTP, DFlash2), кэша экспертов MoE и KV-кэша int8. → 45
9. (2026-11-13) Рабочий стол и программы держат видеопамять, нужную моделям: у автора оба монитора на RTX 5080, без
   моделей занято 1,0–1,8 ГБ. Настройка Windows «Графика» — `HKCU\Software\Microsoft\DirectX\UserGpuPreferences`,
   значение — путь программы, данные — `GpuPreference=1;` (встроенная) или `=2;` (видеокарта) рядом с полями Windows
   (`AppStatus`, `SwapEffectUpgradeEnable`). Замер: Telegram с `GpuPreference=1` после перезапуска ушёл с RTX
   (`nvidia-smi` −86 МБ), значение убрано — вернулся. Видеопамять каждой программы на каждом адаптере — счётчики
   Windows `GPU Process Memory` (как в диспетчере задач); их сумма больше занятого (вытесненное, общие поверхности) —
   верна разница. Крестик окна закрывает AFO (`Main.qml` 22), трей — только уведомления (`app/ui/notify.py`); второй
   запуск открывает второе окно; при входе в Windows стартует только хаб (`hub/autostart.py`, `installer/afo.iss` 89).
   → 43
10. (2026-11-14) Приёмы Strata есть в самом llama.cpp, для любых моделей. В b11899 (`--help`): `--cpu-moe` и
    `--n-cpu-moe N` (эксперты MoE в ОЗУ, остальное на видеокарте), `--moe-cache-mib N` (кэш часто нужных экспертов на
    видеокарте, PR #29887 от 07.10.2026; по замерам автора 1,4–2,2×; `--fit` учитывает его в бюджете), виды
    `--spec-type`: `draft-eagle3`, `draft-mtp`, `draft-dflash`, `draft-dspark`. AFO знает только `n_cpu_moe` (ставит
    человек) и мерит только ngram и `draft-simple`; заголовок GGUF не читает ни число экспертов, ни слой MTP. Черновики
    DFlash в GGUF выложены сообществом (Qwen3.5/3.6/3.8-27B, Qwen3.6-35B-A3B, Gemma 4 31B; часть — под ответвления
    llama.cpp), MTP-версии Qwen3.6 — у ggml-org, EAGLE-3 в GGUF — единицы. Выигрыш не гарантирован: на RTX 3090 с
    Qwen3.6-35B-A3B Q4 ни один вид угадывания не обогнал запуск без него. Другие движки в этап 44 не берём:
    KTransformers на Windows — только через WSL (этап 46, по согласию человека); у ik_llama.cpp нет своих сборок под
    Windows, его форматы не читает llama.cpp; OpenVINO — уже часть llama.cpp, NPU в замерах не быстрее процессора. → 44

### Этап 43. Трей и видеокарта — моделям

- 43.1 ✓ Одно окно: второй запуск (ярлык, вход в Windows) показывает уже открытое (локальный сокет по папке данных);
  `--tray` — запуск без окна, только трей. Файлы: `app/__main__.py`, `app/ui/main.py`. Сделано: `app/single.py` —
  первый держит `data/app.lock` (`InstanceLock` хаба: двое разом — один из них) и слушает `QLocalServer` с именем по
  папке данных (только свой пользователь); второй говорит «show» (или «tray» — со входа в Windows: ничего) и выходит.
  `QuickApp(hidden=)` — окно невидимо (`StartHidden` в `Main.qml`), `show_window` показывает его как оставили
  (развёрнутое — развёрнутым); без трея `--tray` показывает окно, иначе AFO не найти. Смена языка (`restart`) сперва
  отпускает замок и сокет — новый процесс становится первым. Тесты — `test_a_start_in_the_tray_shows_no_window_until_asked`
  (`tests/test_tray.py`), `test_a_second_start_shows_the_first_window_and_leaves` (настоящие процессы).
- 43.2 ✓ Крестик прячет окно в трей (переключатель, по умолчанию так; без трея — закрывает, как сейчас). «Выход» в меню
  трея останавливает всё: окно, хаб (`POST /v1/shutdown`), модели и llama-swap, если его запустил AFO. Файлы:
  `Main.qml`, `app/ui/notify.py`, `app/ui/main.py`, `hub/api/system.py`, `hub/autostart.py`. Сделано: `closeToTray`
  (`ui/close_to_tray` в `app.ini`), `hidesOnClose` — трей есть, переключатель включён, «Выход» не идёт; `onClosing`
  прячет окно; при трее `setQuitOnLastWindowClosed(False)`, а `_shown` решает: спрятано — AFO живёт, закрыто — выход
  (после «Выхода» сперва `shutdown(everything=True)`). `quit_all`: окно видно — закрывается (несохранённые правки
  спрашивает редактор; «Отмена» — `closeCancelled`, выход отменён), спрятано — сразу. `POST /v1/shutdown`
  `{"everything": true}` — `autostart.stop_llama_swap`: модели выгружены; llama-swap, который запускает AFO
  (`llama_swap_wanted`), остановлен деревом (`llama_swap_process` — по имени и `-listen`; с ним llama-server и Strata);
  свой llama-swap человека — только выгружен. Тесты — `test_the_cross_hides_the_window_in_the_tray_and_quitting_stops_everything`,
  `test_quitting_from_the_tray_stops_the_models_and_llama_swap` (настоящий процесс `llama-swap.exe`: лаунчер venv под
  этим именем, его «модель» — дочерний процесс).
- 43.3 ✓ Меню трея: «Открыть AFO», «Новый чат», «Проекты» (последние), загруженная модель и «Выгрузить», «Видеокарта —
  моделям» (галочка и сколько освобождено), «Тихие часы», «Остановить агента» (уже есть), «Настройки», «Выход».
  Сделано: `app/ui/tray.py` — `TrayMenu`: пункты — `QAction` (QtGui, без виджетов), `QMenu` из них — только при
  QtWidgets (тесты окна идут на `QGuiApplication`: `QMenu` там роняет процесс, 0xC0000409); заполняется при каждом
  открытии (`aboutToShow` → `refresh`): `recent_projects` — проекты, чьи чаты были последними, затем остальные (8),
  «Выгрузить модель: coder» (нет загруженной — «Модель не загружена», недоступно), «Тихие часы (23:00–08:00)» с
  галочкой (переключает `setQuiet`), «Остановить агента» — пока агент за столом (`Notifier.stop_shown`). Новый чат,
  проект и «Настройки» показывают окно. Меню ушло из `Notifier` (`use_menu`). «Видеокарта — моделям» — в 43.6. Тест —
  `test_the_trays_menu_does_what_the_window_would`.
- 43.4 ✓ Вместе с Windows: значение «AFO» в Run — `pythonw -m app --tray` (окно само поднимает хаб); старое «AFO hub»
  становится им при старте; задача установщика `atlogin` — так же. Сделано: `RUN_VALUE` «AFO», `OLD_RUN_VALUES`
  («AFO hub» — хаб один, «LocalChat hub»); `renamed` при старте хаба ставит новую команду (не копирует старую) и
  убирает старые; уже стоящее «AFO» остаётся. Установщик: `atlogin` включена по умолчанию (слово пользователя), пишет
  «AFO» и убирает «AFO hub»; удаление убирает оба, если они этой копии. Тексты — «Запускать AFO при входе в Windows —
  сразу в трей». Тесты — `test_the_login_value`, `test_the_login_value_under_an_old_name_moves`, `test_the_api`,
  `test_the_wizard_agrees_with_the_program`.
- 43.5 ✓ `hub/gpu_prefs.py`: адаптеры (DXGI: имя, производитель, LUID, своя память — есть ли встроенная и дискретная),
  видеопамять программ по счётчикам Windows (PDH), значения `UserGpuPreferences`: меняется только `GpuPreference`,
  поля Windows остаются; что было до AFO — в `settings`; «Вернуть как было» — точно и только свои значения (то, что
  человек поменял после AFO, не трогается). Тесты — настоящий реестр в своём тестовом разделе. Сделано:
  `with_preference`/`preference` — поля «Ключ=Значение;»; `Registry` (ключ из `LOCALCHAT_GPU_PREFS_KEY` в тестах);
  `Prefs.move` — уже есть выбор (человека, Windows, AFO) — не трогает; `gpu.moved` — путь → {before, wrote};
  `give_back` — {given_back, left}. `adapters()`, `choice()` — какой адаптер Windows даёт на «Энергосбережение» и на
  «Высокую производительность» (`EnumAdapterByGpuPreference`, DXGI 1.6 через ctypes; `two` — их два);
  `process_memory()` — (pid, luid) → МиБ. У автора: Intel Graphics и RTX 5080 (`two`), в счётчиках NVIDIA Overlay
  6,7 ГБ, dwm 3,8 ГБ, проводник 0,5 ГБ. Тесты — `tests/test_gpu_prefs.py`.
  Находка (2026-11-14, весь pytest шага 44.2): страж реестра человека в `tests/conftest.py` возвращал «Графику» как
  была до прогона — и забрал у настоящего AFO автора (он запускается с Windows) Wallpaper Engine, переведённую им во
  время прогона; запись в `gpu.moved` у AFO осталась, и сам он её больше не писал (значение возвращено руками).
  Исправлено: изменение, которое AFO человека записал в свою базу (`gpu.moved`, только чтение) — перевёл или вернул,
  — его (`persons_afo_did`); остальное страж по-прежнему возвращает, и прогон падает. Тест —
  `test_the_registry_guard_leaves_the_persons_own_afo_alone`.
- 43.6 ✓ Кого переводить: программы на дискретной видеокарте, кроме игр (список игр Windows `GameConfigStore`, папки
  Steam, Epic, GOG, долгая нагрузка 3D), программ, которым она нужна (OBS, Blender, DaVinci, Unity, Unreal, CUDA,
  llama-server, llama-swap, Strata), частей Windows, программ с уже выбранной графикой и списка человека «оставить на
  видеокарте». Хаб смотрит каждые 30 с, пока переключатель включён; переведённые остаются и после «Выхода». Событие
  `gpu.prefs`: кто переведён, кто ждёт перезапуска, сколько видеопамяти они держали. Сделано: `why_kept` — выбор
  человека первым («card»/«integrated», `gpu.choices`), «windows» (папка Windows, `WindowsApps` — у пакетов
  настройка по пакету), «tool» (`NEEDS_CARD`, `python*`, `godot*`, папка NVIDIA, свои движки AFO), «game» (список
  Windows, папки магазинов, «game» в пути — и «GameDevelop» автора, сборка Unreal, `UnityPlayer.dll` рядом,
  `AppStatus` Windows, 3D ≥ 15 % — запоминается в `gpu.games`), «chosen»; Wallpaper Engine — не игра. `look_now` —
  программы на адаптерах карты (счётчики Windows, нагрузка 3D за секунду). `Watcher` (`gpu.on`, по умолчанию
  включён — слово пользователя; `gpu_interval_s` 30 только у `python -m hub`, в тестах 0): `check`, `set_on`
  (выключен — не переводит и не возвращает), `choose` («card» — вернуть сразу), `give_back` (и выключить);
  программы — «waits» (переведена, ещё на карте), «moved», «kept» с причиной, «card»; `freed_mib`. API —
  `/v1/gpu` (GET, PUT), `/v1/gpu/programs`, `/v1/gpu/give-back`. Тесты не трогают реестр человека: `conftest` даёт
  каждому свой ключ. Сухой прогон у автора: переводятся Telegram, VS Code, Docker Desktop, Claude, PowerToys,
  WebView2, E-IMZO (~0,5 ГБ по счётчикам); остаются части Windows и NVIDIA Overlay. Тесты — `tests/test_gpu_prefs.py`.
- 43.7 ✓ «Настройки → Трей и видеокарта»: крестик, запуск с Windows, пункты меню трея; «Программы — на встроенную
  графику» (только где она есть), список программ с «оставить на видеокарте», «Вернуть как было». Сделано:
  `SettingsTraySheet.qml` (категория в `SettingsSheet.qml`, `App.openUi("settings-tray")`); `app/ui/gpu_view.py` —
  `GpuView` (`Gpu` в QML): `summary` («Встроенная: … · видеокарта: … · переведено программ: 2, освобождено ~126 МБ ·
  ждут перезапуска: 1»), `programs` (где и почему; кнопка — «Перевести на встроенную» / «Оставить на видеокарте»; у
  частей Windows кнопки нет), `setOn`, `choose`, `giveBack` (сперва вопрос); `gpu.moved` — строка в окне и
  уведомление в трей «Перезапустите их, чтобы освободить видеопамять для моделей: …». Меню трея: «Видеокарта —
  моделям (освобождено ~126 МБ)» с галочкой; какие из «Проекты», «Загруженная модель», «Тихие часы», «Видеокарта —
  моделям» показывать — `trayItems` (`tray/<имя>` в `app.ini`). Окно подписано на `gpu.*`. Спрятанное окно — не
  «впереди» для уведомлений (`isVisible` и `isActive`). Тест — `test_the_graphics_card_for_models_in_the_window_and_the_tray`;
  снимок без экрана сверен.
- 43.8 ✓ Живая проверка на компьютере автора — по его слову, после `nvidia-smi`. Перед ней — слово пользователя
  (2026-11-13): VS Code и Claude AFO не трогает никогда — `NEVER` в `hub/gpu_prefs.py`, причина «never» («AFO её
  не трогает», без кнопки); и ручное «Перевести на встроенную» их не переводит. Итог (2026-11-13, AFO автора из
  этой папки, `--tray`): первый же взгляд хаба перевёл 6 программ (Telegram, Docker Desktop, E-IMZO, две PowerToys,
  WebView2); VS Code и Claude — «never», части Windows и NVIDIA Overlay — на карте; поля Windows в реестре не
  тронуты. Telegram перезапущен — рисует на Intel, на карте −167 МБ; AFO показал его «moved». «Вернуть как было» —
  реестр ровно как до проверки, переключатель выключен; включён снова — переведены те, кто на карте. Второй запуск
  `--tray` — «a second start asks: tray», выход 0. Найдено и сделано: `data/hub.json` хаба, умершего 29.10, держал
  порт 8765 — теперь `hub_address` не верит `hub.json`, чей процесс умер. Не сделано: порт 8765 у автора занят
  Docker-контейнером `ai-sandbox-gateway` — хаб проверки шёл на 8766 (`LOCALCHAT_HUB_PORT`); как быть насовсем —
  решает пользователь (решил — 43.9).
- 43.9 ✓ Хаб уходит с занятого порта (слово пользователя 2026-11-13: «хаб сам уходит на свободный порт»). `serve`
  выбирает порт до `hub.json`: `autostart.hub_port` — сначала тот, куда хаб ушёл раньше (`hub.port` в `settings`:
  `{wanted, port}`, читается `kept_hub_port` без записи до открытия базы), потом свой, потом 20 следующих
  (`free_port`: и слушает ли кто, и можно ли занять). Ушедший остаётся там и когда свой освободился: адрес, вписанный
  людьми в другие программы, держится, а контейнер, что поднимается после входа в Windows позже AFO, находит свой
  порт свободным. Занят и запомненный — назад на свой, запись удаляется. Выбранный порт — `HubSettings.port`,
  просимый — `wanted_port`; `create_app` хранит их после миграций, адрес для Claude Code из AFO и для блока «В проект»
  (`export.block(..., hub_url=)`, раньше там стояло `8765`) — `app.state.hub_url`. Окно (`running_hub`) больше не
  останавливается на «порт занят другой программой»: запускает хаб и ждёт его `hub.json`. Окно говорит о переезде
  раз на каждый новый порт (вспышка и, в трее, уведомление; `hub/told_port` в `app.ini`), «Настройки → Хаб» —
  пока он длится: «Порт 8765 занят другой программой — хаб AFO теперь на 127.0.0.1:8766. Где адрес хаба вписан
  руками (Cline, расширение VS Code), впишите новый». Расширение VS Code не менялось — у него своя настройка
  `localchat.hubUrl`. Тесты — `test_the_hub_moves_off_a_port_another_program_holds` (`test_app_client.py`:
  настоящий хаб и чужой HTTP-сервер на его порту; `test_autostart.py`: порядок портов на настоящих сокетах и запись в
  базе), `test_the_window_says_the_hub_moved_off_its_port`, `test_export.py::test_the_api`. Живая проверка
  (2026-11-14, AFO автора, 8765 у Docker-контейнера): AFO остановлен как «Выходом» (окно, хаб, llama-swap) и запущен
  без `LOCALCHAT_HUB_PORT` — хаб сам встал на 8766 («port 8765 is taken by another program: the hub listens on 8766»),
  в базе `{"wanted": 8765, "port": 8766}`, окно подключилось и сказало о переезде (`told_port=:8766`), второй запуск
  `--tray` услышан (43.10). Попутно: AFO, запущенный из сессии Claude Code, наследовал её окружение (`CLAUDECODE` и
  др. — Claude Code внутри AFO счёл бы себя вложенным); теперь он запущен ярлыком через Проводник — окружение
  пользователя.
- 43.10 ✓ Слово второго запуска не теряется. Найдено полным pytest этапа (2026-11-13): второй запуск «попросил
  показать», первое окно не услышало. Опыт: второй писал слово и сразу уходил — если поток первого окна в это время
  занят дольше ~2 с (строится QML, подвисание), слово уходило вместе с каналом, и ярлык ничего не делал (занят 2 с —
  дошло, 4 с — нет). Теперь первое отвечает `ok` (`HEARD`), прочитав слово, а `ask_running` ждёт его до `HEAR_S` (30 с)
  и только потом отключается; не услышал — `False` и предупреждение в журнале. Следующий полный прогон упал
  (access violation в следующем тесте окна): Single, закрытый и отпущенный сразу после слова (так делает
  перезапуск окна), уносил с собой сокет второго запуска с `ok` в пути, и Qt трогал его уже удалённым. Теперь
  `close()` сначала обрывает принятые сокеты (`abort`). Тест —
  `test_a_second_starts_word_is_not_lost_while_the_first_is_busy`: «ухо» первого окна — свой Python
  (`QGuiApplication`), каждый второй запуск — свой; первое слово приходит, пока поток первого занят 6 с, второе — в
  живое окно, после них оно живёт дальше; третье — снова в занятое, второй запуск уходит незамеченным, и сразу
  `close()`, как при перезапуске. Без `ok` теряется слово, без `abort` процесс падает. Первый вариант теста держал
  Single в процессе pytest — его обёртки PySide роняли потом чужие тесты окна, поэтому только процессы. Там же
  найдено: тест 43.7 ждал уведомление в трее, а с 23:00 до 08:00 его по умолчанию придерживают «тихие часы» — тест
  теперь от часов не зависит (`notifier.quiet`, как в `test_ui.py`).
- Риски: игра, переведённая по ошибке, теряет кадры — исключения 43.6 и список человека; реестр человека — пишутся
  только свои значения и возвращаются точно; кадр программы на встроенной копируется на экран дискретной (оба монитора
  на ней) — замер показал, что это работает; второй экземпляр AFO не должен открыть второе окно и второй трей.
  Случилось (2026-11-13, весь pytest этапа): тест MCP stdio дал адаптеру своё окружение из четырёх переменных, тот
  поднял настоящий `python -m hub` без изоляции, и его наблюдатель перевёл восемь программ автора в настоящем
  реестре (убраны вручную, всё как было). Теперь окружение теста несёт все `LOCALCHAT_*`, а `conftest`
  (`persons_registry_untouched`) после прогона сверяет «Графику» и значения AFO в Run: изменились — возвращает и
  роняет прогон. Второй весь прогон — 1188, реестр не тронут.

### Этап 38. Оценка памяти по характеристикам компьютера

- 38.1 ✓ `room()` от `computer.json`: видеопамять − 1 ГБ, ОЗУ − 3 ГБ; одна цифра буферов для установщика и подбора.
  Файлы: `hub/model_install.py`, `common/llama_memory.py`, `hub/tuning.py`. Тест сначала падает: при загруженной модели
  3-гигабайтная получает «не поместится». Сделано: запасы и буферы — в `common/llama_memory.py` (`RESERVE_GIB` 1,0,
  `RAM_RESERVE_GIB` 3,0, `COMPUTE_GIB` 0,8 до замера); тест —
  `test_a_model_is_judged_by_this_computer_not_by_what_is_busy_now`.
- 38.2 ✓ Сейчас занято больше, чем заложено, — не запрет, а слова при загрузке: «сейчас свободно N ГБ ОЗУ — закройте
  лишние программы, иначе будет медленно». Сделано: слова — `short_now` в `common/llama_memory.py`; в чате их
  считает `Installer.memory_now` по последнему замеру, когда llama-swap начал загрузку (свои загруженные модели
  llama-swap считаются свободными: они выгрузятся; конфиг читает под `llama_config.writing()`, а пока идёт запись —
  молчит), и несёт `chat.loading` (`memory`), окно пишет их под «Загрузка модели»; в окне установки — `busy` из
  `room()` (только видеопамять и только когда llama-swap пуст), строка ОЗУ — «ОЗУ для модели ≈». Тест —
  `test_a_model_loading_while_other_programs_hold_the_memory_says_so`.
- 38.3 ✓ Запасы для опытных — в «Настройки → Модели». Сделано: `hub.db` `settings`, ключ `install.reserve`
  (`reserve_saved`/`reserve_save` в `hub/model_install.py`, границы 0–8 и 0–32 ГБ); установщик читает их при старте,
  `room()` и всё, что от неё (мастер, поиск, план запуска, подбор), считает по ним; `GET /v1/install/system` —
  `reserve`, `PUT /v1/install/reserve`; оценка окна «Настройка модели» берёт `vram_reserve_gib` из
  `/v1/llama/models`. Окно — `Installer.reserve`/`setReserve`/`resetReserve` (`app/ui/install_view.py`), поля в
  `SettingsModelsSheet.qml`. Тесты — `test_the_memory_reserves_are_the_users_to_change`,
  `test_the_memory_reserves_in_the_models_settings`.
- Заодно (2026-11-12): запись `config.yaml` ждёт читателя файла (`_replace` в `hub/llama_config.py`): Windows не даёт
  заменить файл, открытый на чтение, а llama-swap перечитывает его сразу после записи хаба.
- ~~Цифру буферов проверить замером на настоящей карте~~ — не нужно (слово пользователя 2026-11-12): `COMPUTE_GIB`
  остаётся 0,8. Запас видеопамяти по умолчанию — 1 ГБ, свой — в «Настройки → Модели».

### Этап 39. Ресурсы сами (сканер)

- 39.1 `hub/resources.py` (новый): при старте хаба и при входе окна проверяет файлы — llama-swap.exe, config.yaml,
  llama-server и llama-bench по конфигу, черновики из конфига, — а не «кто отвечает на порту». Недостающее качает
  через `Setup` (одно скачивание за раз: `Setup.start` отдаёт уже идущее). Свой llama-swap человека не трогает.
  Создание config.yaml — под `llama_config.writing()`. Выключатель как `fetch_ripgrep`, в тестах выключен. Файлы:
  `hub/resources.py`, `hub/setup.py`, `hub/server.py`.
  - 39.1а ✓ Готовность — по файлам: `resources.scan()` (программа llama-swap, конфиг, llama-server; llama-bench
    только называется), `resources.llama_swap_answers()` — отвечает его `/running`, а не любая программа на порту.
    `Setup.state` — `needed`, если нет файлов и не отвечает настоящий llama-swap; `resources` в ответе. Первый
    config.yaml — под замком. Тест — `test_the_engine_is_judged_by_its_files_not_by_who_answers_on_its_port`.
  - 39.1б ✓ Скачивание само: `resources.Resources.check()` при старте хаба (`_initial_sync`) и по
    `POST /v1/setup/check` (окно, 39.3). Качает только свой движок AFO (`afo_own()`: программа и конфиг в
    папке движков или ничего не выбрано), сборку по видеокарте (`Setup.recommended_build`), через
    `Setup.start(auto=True)`; свой llama-swap человека — только слова. Выключатель
    `HubSettings.fetch_engines`. Тест — `test_a_computer_with_nothing_gets_the_engine_by_itself`.
  - 39.1в ✓ Риски. Сбой (лимит GitHub, нет сети) — повтор сам через `RETRY_S` (30 мин; `Setup.on_finished`,
    `Setup.finished_at`), окно до этого не гоняет GitHub. Программа, которая была (`resources.seen` в
    `settings`), пропала — «удалил антивирус», сама не качается. Место на диске (архивы × 2) — до скачивания,
    `_room` в `hub/setup.py`. Тест — `test_the_engines_fetch_meets_github_s_limit_an_antivirus_and_a_full_disk`.
- 39.2 Свободный порт: 8080 занят чужой программой — другой порт, запоминается в базе. Выбирается при старте хаба до
  сборки служб: адрес llama-swap запоминают 26 мест в 13 файлах. Переносится только llama-swap.exe, который запускает
  AFO; запущенный своим скриптом — нет. Файлы: `hub/server.py`, `hub/autostart.py`.
  ✓ Сделано: `autostart.llama_swap_url` в начале `lifespan` (до сборки служб): свой llama-swap на запомненном порту
  (`llama_swap.port` в `settings`) — там и остаётся; порт по умолчанию свободен или на нём llama-swap — он; занят
  чужой программой, а запуск — .exe — первый свободный из следующих 20 (`free_port`: никто не слушает и сокет
  садится). Выключатель `HubSettings.move_llama_swap` — только когда адрес не задан `LOCALCHAT_LLAMA_SWAP_URL`.
  Тест — `test_llama_swap_moves_off_a_port_another_program_holds` (настоящие сокеты).
- 39.3 Окно: ход скачивания простыми словами в строке состояния, без мастера; мастер открывается сам, когда движок
  готов, — на «Первая модель». Установка модели, пока движок качается, ждёт его, а не падает с 409. Файлы:
  `app/ui/setup_view.py`, строка состояния.
  - 39.3а ✓ Окно: при входе `POST /v1/setup/check`, потом состояние; пока сканер качает (`job.auto`) — мастер закрыт,
    в строке состояния `statusEngine` («Скачиваю программу для локальных моделей… 340 МБ из 820 МБ», `Setup.status`);
    движок готов — мастер открывается сам на «Первая модель» (`setup-first-model`, `WizardSheet.revealModels`) один
    раз (`setup/modelOffered`), и после «Позже» тоже. Тест —
    `test_the_engine_fetched_by_itself_shows_in_the_status_bar_then_offers_a_model`.
  - 39.3б ✓ Хаб: `Installer.engine_coming` (движок качается — `Setup.job`): установка без конфига не 409, модель
    качается, затем ждёт «в очереди» с пояснением (`_engine_wait`), а `_configure` заново выбирает свободный id. Тест —
    `test_a_model_installed_while_the_engine_comes_waits_for_it`.
- Риски: лимит GitHub — 60 запросов в час (ходить, только когда чего-то нет, ответы запоминать); нет сети или 403 —
  повтор позже и простые слова; антивирус удаляет exe — не качать по кругу, сказать прямо; место на диске — проверить
  до скачивания.

### Этап 40. Контекст на виду

- 40.1 ✓ `chat.done` несёт «занято N из M» по последнему запросу и окну контекста модели. Файл `hub/chat.py`. Миграция
  не нужна: `usage` хранит токены каждого ответа. Сделано: `fill` — `{used, window, shortened, estimated}`
  (`fit.filled`): вход последнего запроса прогона и его ответ (следующий запрос несёт оба; размышления модели могут в
  него не входить — цифра чуть больше), окно отвечавшей модели (`capabilities.context`), `shortened` — `fit` уже
  сжимал этот запрос (в `usage.meta`). Открытый заново чат — тот же `fill` в `GET /v1/conversations/{id}`
  (`store.context_fill`: последний расход с сообщением — судья цели и отказ его не меняют); `null` до первого ответа и
  у остановленного без счёта. Claude Code ведёт свой контекст сам — у его `chat.done` поля нет. Тест —
  `test_the_window_hears_how_full_the_models_context_is` (и `shortened` в
  `test_a_chat_past_its_window_still_asks_the_model`).
- 40.2 ✓ Под полем ввода «Контекст: 12,4 тыс. из 32 тыс.»; от 80 % — жёлтым, с пояснением, что старые результаты
  инструментов сожмутся (`hub/fit.py`); щелчок открывает настройку контекста модели. Файлы: `app/ui/controller.py`,
  `Composer.qml`. Порог — 80 % или `fit.room`, если он ниже (окно 8 тыс.); «из» — окно выбранной сейчас модели. Чип
  проектов «Контекст ≈ N» становится «О проектах ≈ N» (слово пользователя 2026-11-12: две надписи «Контекст» рядом
  путали бы). Сделано: строка `contextFill` (`presenter.context_fill`: текст, цвет, подсказка; больше окна — красным,
  `shortened` — «уже сжаты»; окно неизвестно — число без «из» и «укажите в настройках»; Claude Code — без строки),
  `fill` — из `chat.done` и открытого чата; числа — `presenter.tokens_words` (окна llama.cpp — по 1024: 32768 —
  «32 тыс.»). Щелчок — `ModelsSheet.openAtContext`: поле `-c` запуска локальной модели (Strata — её раздел запуска)
  или окно среди возможностей облачной, курсор в поле (`ModelSetup.contextPlace`). Тесты —
  `test_how_full_the_models_context_is_under_the_input`, `test_tokens_and_the_projects_chip_in_words`.

### Этап 41. Поиск на Hugging Face

- 41.1 ✓ Возле каждого репозитория — «≈ 4,4 ГБ в Q4_K_M — поместится в видеопамять», по числу весов из ответа поиска,
  без лишних запросов (оценка; точное — в открытом репозитории). Цифры — те же, что в этапе 38. Файлы: `hub/hf.py`,
  `hub/model_install.py`, `app/ui/install_view.py`. Сделано: `search_fit` (число весов × `FIT_BITS`, `verdict` с
  запасами этапа 38; число не прочитано — оценки нет), у каждой строки поиска — `fit` {gb, quant, verdict, words}; MoE
  — `hf.experts` (архитектура `…moe`, тег, имя вида «30B-A3B»), его же теперь берёт и открытый репозиторий. Окно —
  строка «≈ 16,7 ГБ в Q4_K_M: часть в ОЗУ — медленнее» цветом вердикта (`install_view.fit_of`, `installHitFit`). Тесты
  — `test_each_found_model_says_whether_it_fits_this_computer`, `test_installing_a_local_model_from_the_window`.
- 41.2 Фильтры: задача + «Рисует», «Видео»; устройство — MoE или обычная (по архитектуре и имени вроде «30B-A3B»:
  метку moe ставят не все); язык; лицензия — любая / свободная / можно для работы (решение пользователя выше; и слова о
  лицензии в открытом репозитории); кто сжал (unsloth, bartowski, ggml-org…); порядок +
  «Новые». У моделей для картинок и видео «Установить» — только у тех, что AFO умеет собрать (сейчас 4 из каталога), у
  остальных — ссылка на страницу и «AFO пока не умеет ставить её сам».
  - 41.2а ✓ Хаб: `GET /v1/install/search` — `task` image/video (`text-to-image`, `text-to-video`), `language` ru/en
    (тег), `author` (5 известных, `author=` Hugging Face), `sort=new` (`createdAt`); свои фильтры хаба — `build`
    moe/dense (`hf.experts`) и `license` free/work: `hf.license_kind` — free (Apache, MIT, BSD, CC-BY…), terms (Llama,
    Gemma, Qwen, OpenRAIL…), closed (NC, research), '' — не разобрать; у каждой строки — `license_kind`. Модель картинок
    или видео — `picture`: набор AFO, если это основной файл набора (`PICTURE_MAIN`), и без оценки памяти. Тесты —
    `test_licences_in_words`, `test_the_search_by_build_language_licence_author_and_newest`.
  - 41.2б ✓ Окно: «Для чего» + «Рисовать», «Видео»; «Сначала» + «Новые»; «Ещё фильтры (N)» (свёрнуты, число выбранных
    видно) — устройство, язык (с пояснением: метки ставят не все), лицензия «Любая / Свободная / Можно для работы» с
    пояснением под ней, кто сжал. У каждой найденной — «лицензия mit — свободная»; в открытом репозитории — строка
    «Лицензия gemma: для работы можно, но со своими условиями — прочитайте их на странице модели» цветом
    (`repo.licence`, `licenceTone`). Модель картинок или видео (`drawn` от хаба): набор AFO — щелчок ведёт в
    «Рисовать» к его карточке (`shownSet`, рамка), другая — её страница на Hugging Face (`openFound`). Тест —
    `test_the_search_s_filters_licences_and_pictures_in_the_window`.
- 41.3 ✓ Вместо «bits per weight» — слова: «качество почти как у оригинала» (от ~4,5 бита), «заметно хуже» (ниже 3,5);
  биты — во всплывающей подсказке. Сделано: хаб — `quality_of` (same от `SAME_BITS` 7,5, near от `GOOD_BITS`, less от
  `MIN_BITS`, worse ниже), `quality` у каждого варианта открытого репозитория; окно — «как у оригинала», «качество почти
  как у оригинала», «немного хуже оригинала», «заметно хуже» (`QUALITY`), биты — в подсказке строки варианта
  (`bitsTip`). Тесты — `test_a_variants_quality_in_words`, `test_installing_a_local_model_from_the_window`.

### Этап 42. Ускорение: угадывание вперёд

- 42.1 ✓ Конфиг знает флаги угадывания; их имена — из `--help` той сборки, что в конфиге. Файл `hub/llama_config.py`;
  тест — настоящий файл на диске и чтение параллельным потоком. Сделано: `server_flags` (`--help` один раз на файл
  сборки, `parse_help`: синонимы, «has been removed», виды `--spec-type`; не запускается — `None`); `FLAGS` +
  `spec_type`, `draft_model`, `draft_gpu_layers`, `draft_max`, `draft_min`, `draft_cache_k/v` (старые имена читаются);
  `model_view` — `spec`; `edit(..., build=)` пишет их именами сборки (без сборки — «не умеет угадывать вперёд»), без
  черновых видов — флаги черновика снимаются, `none` — все. `match_build`: после обновления llama.cpp в мастере, в той
  же записи под замком (`Setup._update`), — старое имя под новым, незнакомые виды и снятые сборкой флаги прочь, пустая
  строка уходит. В b11899 `--spec-type` по умолчанию `none` (один `-md` не угадывает), своего контекста у черновика нет
  (его KV — на весь `-c`). Тесты — `test_the_speculative_flags_are_the_builds_own`,
  `test_a_new_llama_cpp_gets_the_flags_it_takes_while_llama_swap_reads_the_file`,
  `test_the_engine_is_updated_beside_the_old_one`.
- 42.2 ✓ Оценка памяти учитывает черновик: его веса и KV на весь контекст. Файлы: `common/llama_memory.py`,
  `app/ui/model_setup.py`. Сделано: `estimate(..., draft=)` — веса черновика, его KV на весь `-c` с его типом кэша
  (без `-ctkd` — f16, как у llama.cpp) и `DRAFT_COMPUTE_GIB` 0,3 (до замера); черновик — в видеопамяти первым, его слои
  в ОЗУ — «часть в ОЗУ»; `draft_gb` и «черновая модель N ГБ» в тексте. `draft_load(view)`; хаб читает заголовок
  черновика (`draft_info` в `/v1/llama/models`, `_files`), его считают окно «Настройка модели» (`launch_judged`),
  проверка после пробного запуска (`_estimate`) и слова при загрузке (`_estimated`); файла нет — оценка без него. Пример:
  Qwen3-0.6B при 32 тыс. — 4,4 ГБ в f16, 2,8 ГБ в q8_0. Тест — `test_the_draft_model_takes_its_share_of_the_memory`.
- 42.3 ✓ Пара по токенизатору: `common/gguf.py` дочитывает токенизатор; черновики — в `hub/model_catalog.json`.
  Сделано: `gguf.tokenizer_info` (вид, токены, bos/eos и добавляются ли), `same_vocabulary` — правило llama.cpp
  (`common_speculative_are_compatible`: тот же вид и bos/eos, разница не больше 128 токенов, токены с пятого одни);
  `hf.tokenizer` — словарь черновика из первых байт его файла на Hugging Face, до скачивания (`_first_bytes`, общий с
  `hf.header`). Каталог `drafts`: Qwen3-0.6B, Qwen3.5-0.8B, Qwen2.5-Coder-0.5B (`names`: только для «coder»),
  Qwen2.5-0.5B — Q8_0, по `architectures`. `Installer.draft_for(файл модели)`: семья, модель не меньше чем в
  `DRAFT_RATIO` 5 раз больше файла черновика (больший — его заголовок даже не читается), словари одни. Сверено с
  Hugging Face 2026-11-13: Qwen3-0.6B — пара Qwen3-8B; Qwen3.5-0.8B — Qwen3.5-35B-A3B; черновики Qwen2.5 0.5B —
  Qwen2.5-Coder-7B и Qwen2.5-VL-7B (словарь 152064 и 151936 — разница ровно 128). Без пары: Qwen3-Coder-30B-A3B от
  unsloth и Qwen3.6/3.8 — другой bos; у Gemma 4 словарь свой (`gemma4`), её черновики — MTP и DFlash («Потом»).
  Тесты — `test_a_draft_model_is_paired_by_its_tokenizer`, `test_the_catalogs_drafts`.
- 42.4 ✓ Замер самим llama-server: без угадывания, ngram, черновик (не помещается — «черновик + часть слоёв в ОЗУ»,
  решение пользователя выше); при температуре из настроек модели. Победитель
  пишется, если быстрее больше чем на 3 %, затем проверочный запуск, как сейчас. Ручной «Подобрать» тоже ждёт видео и
  останавливается, если начался чат. Файл `hub/tuning.py`; тесты — `tests/test_tuning.py` и `tests/test_together.py`.
  - 42.4а ✓ Сам замер. `spec_command`: команда модели, какой её записал бы конфиг (`llama_config.edit` именами сборки),
    макросы подставлены, `${PORT}` — свой порт замера (`free_port`), мимо llama-swap; `llama_config.arguments` —
    слова команды без кавычек. `spec_variants`: none, ngram (`ngram-mod`, нет — `ngram-simple`), черновик (KV — тип кэша
    модели) — рядом с моделью как есть, а не помещается (оценка 42.2, запас — `space`) — `draft_fewer`: черновик целиком
    на видеокарте, у модели на сколько нужно слоёв меньше; при `--fit` — просто черновик; что черновику не хватает —
    `{short_gb, context}` для окна. `Tuner._serve`: журнал в файл (`logs/tuning-server.log`, не pipe), ждёт `/health`,
    разминка, `SPEC_PROMPTS` (правка кода — ngram угадывает переписанные строки — и обычный ответ, на языке окна) с
    `SEED` и выборкой модели (`sampling` из её настроек), `timings.predicted_per_second` и доля угаданных
    (`draft_n_accepted`/`draft_n`); не запустился — последние слова его журнала; потом процесс снимается с детьми
    (`_kill` через psutil: у `.cmd` и обёрток — дочерний процесс). Тесты —
    `test_guessing_ahead_is_measured_by_llama_server_itself` (подставной llama-server — настоящий процесс на своём
    порту), `test_what_guessing_ahead_is_measured`.
  - 42.4б ✓ Подбор: после замера llama-bench — замер угадывания, выбор, запись под замком, проверочный запуск; ручной
    «Подобрать» ждёт видеокарту и останавливается чатом. Сделано: `_tune` = `_tune_bench` + `_tune_spec`, общая
    запись с проверкой — `_write` (файл как он есть после замера, свои строки назад). `_tune_spec`: сборка без
    `--spec-type` — `unsupported`; черновик — от `draft` (42.5) или из команды (`_find_draft`); перед замером модели
    снова выгружаются (проверка llama-bench её загрузила); вариант, что не запустился, пропускается (без угадывания не
    запустился — ошибка этапа); `spec_choice`: каждый дороже (ngram, черновик, черновик с меньшими слоями) — только если
    быстрее каждого дешевле больше чем на 3 %; выбранное пишется именами сборки и проверяется; не встало — свои строки
    назад, а то, что записал llama-bench, остаётся (`spec` — `failed`). Итог — `result["spec"]`: status, kind,
    spec_type, before/after, accepted, measured, short, draft. Ручной подбор ждёт тихую видеокарту и останавливается
    чатом или установкой (`_watch` всегда), снова в очередь — своего вида. Тесты —
    `test_the_fastest_guessing_ahead_goes_into_the_config_and_is_checked`,
    `test_guessing_ahead_that_does_not_start_is_passed_over_or_taken_back`,
    `test_tuning_by_hand_waits_for_the_card_and_gives_way_to_a_chat`, в `test_together.py` —
    `test_a_chat_that_begins_stops_tuning_by_hand_and_it_goes_on_after` (настоящий чат хаба).
- 42.5 ✓ Черновая модель качается сама; не дала выигрыша — файл удаляется, если им никто не пользуется. Кнопка
  «Ускорить». Файлы: `hub/model_install.py`, `hub/api/install.py`. Сделано: `Installer.speed_up` (после установки —
  `on_done`, сам; «Ускорить» — `POST /v1/install/speedup/{id}`, сразу): пара из каталога (`draft_for`) — уже скачанная
  берётся снова, иначе ждёт загрузки установок (одна за раз) и качается на самый быстрый диск с местом в
  `…\AFO\models\drafts` (sha256, докачка, повторы как у модели); ход — `drafting` (`GET /v1/install/speedup`, событие
  `install.draft`); без видеокарты не качается (только замедлит процессор — меряется ngram); затем подбор
  (`on_speed_up` → `tuner.request`, сразу или в тишине). Записи — `install.drafts` в `settings` (файл → repo, file,
  sha256, size, `waiting` — модели, чей подбор его ещё не мерил); подбор берёт его через `draft_path`. После подбора
  (`Tuner.on_tuned` → `tuned`) черновик, который ни одна команда не использует и никто не ждёт, удаляется (`prune_drafts`;
  занятый файл — в следующий раз); файл черновика пропал — `unhook_lost_drafts` под замком снимает угадывание с каждой
  команды, что на него ссылается (и при старте хаба). Снять угадывание (`spec_type: none`) можно без сборки. Тест —
  `test_a_draft_model_comes_by_itself_and_goes_when_it_gives_nothing`.
- 42.6 ✓ Окно: какое ускорение стоит и сколько дало. Файлы: `app/ui/model_setup.py`, `ModelsSheet.qml`. Сделано:
  в «Модели → Запуск → Подбор по замерам» — «Угадывание вперёд» (`spec_text`): «Ускорение — черновая модель
  Qwen3-0.6B-Q8_0.gguf: ответ 40 → 61 ток/с, угадано 72 %.», `draft_fewer` — «…, часть слоёв модели в ОЗУ», «ngram
  (повторы уже написанного)», «не дало выигрыша — выключено» с тем, чего черновику не хватило и при каком контексте он
  поместится; ход загрузки черновика («Качаю черновую модель Qwen3 0.6B: 300 МБ из 767 МБ…», событие `install.draft`
  — теперь в `ModelSetup`, не в окно установки), «Меряю угадывание вперёд: 1 из 3…», сборка без угадывания, ошибка.
  Итог подбора показывается, пока команда модели такая, какой её оставил подбор; иначе — что в команде сейчас
  («Сейчас: ngram.»). Кнопки «Ускорить» (`speedUp` → `POST /v1/install/speedup/{id}`) и «Снять ускорение» (`speedOff`
  → `spec_type: none`, только пока угадывание стоит). Тесты — `test_guessing_ahead_in_the_models_sheet`,
  `test_guessing_ahead_in_the_window` (QML, снимок без экрана сверен).
- 42.7 ✓ Живая проверка (2026-11-13, по слову пользователя, RTX 5080, сборка b11899; стенд — свой хаб и свой
  llama-swap на копии конфига, черновики в папке стенда) и что она нашла. «Ускорить» для Qwen3-VL-8B Q8_0 прошло
  целиком за 2 минуты: черновик скачан (sha256), llama-bench, три варианта, ничего не записано (без угадывания 94,6
  ток/с, ngram 96,3, черновик при 28 слоях из 36 — 50,1), черновик удалён. Вручную: кэш q8_0 — без черновика 90,3,
  с черновиком целиком на видеокарте 94,2 (правка кода 121 при 89 % угаданного, обычный ответ 67 при 34 %); кэш f16
  с черновиком не помещается (пик 15,4 из 16 ГБ, остальное Windows вытесняет — вдвое медленнее), оценка не зря его не
  мерила. `--fit` черновик учитывает, но место ему даёт, уводя слои модели в ОЗУ (46 ток/с) — замер это отбрасывает.
  Исправлено: (1) в каталоге Qwen3 0.6B — и для `qwen3vl`, `qwen3vlmoe` (словарь Qwen3-VL — Qwen3, каталог эту пару
  не называл); (2) llama-server с черновиком другого словаря не падает, а идёт без угадывания («the target and draft
  vocabs are not compatible»), держа черновик в видеопамяти (+0,9 ГБ), и его замер — шум (+2,5 % при пороге 3 %):
  вариант с черновиком, за замер не угадавший ни одного токена, — ошибка со словами llama.cpp (`_said`), не замер.
  Подозрение на `add_bos` (нет ключа против `false`) не подтвердилось: ту пару отвергают сами токены (250 `[PAD…]`
  против токенов звука), как и llama.cpp. Тест — `test_a_draft_llama_cpp_does_not_take_is_not_measured`, каталог —
  `test_the_catalogs_drafts`.
- Риски: обновление llama.cpp в мастере переименует флаги — после обновления сверить их и под замком переписать или
  снять; удалили черновик — снять `-md` у всех моделей, что на него ссылаются; черновик занимает видеопамять —
  включать только по замеру; «speculative decoding not supported by this context» — ловит проверочный запуск.

### Этап 44. Ускорение для всех моделей

Находка 10. Всё мерится самим llama-server, как в 42.4 (`spec_command`, свой порт, мимо llama-swap); вариант пишется,
если быстрее лучшего без него больше чем на 3 %, затем проверочный запуск. Имена флагов — из `--help` сборки (42.1):
у сборки без флага вариант не мерится.

- 44.1 ✓ Конфиг и оценка памяти знают MoE. `common/gguf.py` читает из заголовка число экспертов и активных на слово
  (`*.expert_count`, `*.expert_used_count`) и слой MTP (`*.nextn_predict_layers`); `hub/llama_config.py` — флаги
  `cpu_moe`, `moe_cache_mib`; `common/llama_memory.py` — эксперты в ОЗУ не в видеопамяти, кэш — в видеопамяти. Тест —
  настоящий GGUF на диске (заголовок MoE) и оценка: модель вдвое больше видеопамяти «помещается» с экспертами в ОЗУ.
  Сделано: `header_info` — `experts`, `experts_used`, `mtp_layers`; у модели с экспертами `model_info` читает весь
  заголовок и таблицу тензоров (`_tensors`: размер каждого по `TYPE_SIZES` — типы ggml, блок и его байты) и даёт
  `expert_bytes` — вес экспертов в каждом слое; эксперты — тензоры, которые выносит сам llama.cpp (шаблон b11899
  `blk\.\d+\.ffn_(up|down|gate_up|gate)_(ch|)exps`), тип, которого таблица не знает, — его доля по числу значений от
  байтов файла, что не заняли другие. Модель, разбитая на файлы (`…-00001-of-0000N.gguf`, `parts`): размер и эксперты
  — всех частей (раньше оценка видела только первый файл). Конфиг: `cpu_moe` (`-cmoe/--cpu-moe`) — флаг без значения
  (`_set_switch`: пишется один раз, снимается один, не забирая слово после себя), `moe_cache_mib` — только сборке, что
  его знает (`spelled`), снять можно без сборки; `match_build` снимает флаги экспертов, которых новая сборка не знает.
  `estimate(..., moe=moe_load(view))` — эксперты всех слоёв или первых N в ОЗУ (не «медленные слои»: каждое слово
  берёт немногих), их кэш — в видеопамяти; итог «эксперты MoE … ГБ в ОЗУ», «кэш экспертов … ГБ», «помещается: эксперты
  MoE в ОЗУ, остальное на видеокарте»; `moe` передают все четыре оценки (окно, проба хаба, установщик, подбор). Сверка
  с Qwen3-30B-A3B Q4_K_M: таблица тензоров (Q4_K, Q6_K, F32) — байт в байт с размером файла (остаток 19 — выравнивание),
  заголовок — 0,05 с; оценка при контексте 16384 и q8_0: `--cpu-moe` 2,5 ГБ, с кэшем 8000 МБ 10,3, `--n-cpu-moe 12`
  14,7, `--fit` 14,9 — замер 46.1 (вся видеокарта, с рабочим столом) 3,1 / 11,1 / 15,5 / 15,1. Тесты —
  `test_moe_experts_in_ram_and_their_cache_on_the_card`, `test_the_experts_flags_in_the_config`.
  Найдено 2026-11-14 (при 44.7): в `estimate` вес черновика (42.2) писался в ту же переменную `held`, что эксперты в
  ОЗУ, — у любой модели с черновиком окно писало «эксперты MoE 0.0 ГБ в ОЗУ» и «помещается: эксперты MoE в ОЗУ», а у
  MoE-модели с черновиком пропадали её эксперты в ОЗУ. У черновика своя переменная; тесты 42.2 и 44.1 проверяют и это.
- 44.2 ✓ Подбор для MoE: модель с экспертами, что целиком в видеопамять не входит, — варианты «эксперты N слоёв в ОЗУ»
  (`--n-cpu-moe`, от `--fit` и меньше) и «все эксперты в ОЗУ + кэш» (`--cpu-moe --moe-cache-mib`: ~10 % экспертов и
  сколько оставляет видеопамять). Сетка маленькая: замер одной модели — минуты, не час. Файл `hub/tuning.py`; тест —
  `tests/test_tuning.py` (подставной llama-server отвечает скоростью по флагам).
  Сделано: подбор — llama-bench, затем эксперты (`_tune_moe`, итог — `result["moe"]`), затем угадывание вперёд; у
  каждого шага своя ошибка. `moe_variants`: как в команде сейчас (после установки — `--fit`); эксперты наименьшего
  числа первых слоёв в ОЗУ, при котором остальное помещается по оценке 44.1 (`layers`), и на `MOE_MORE` = 3 слоя больше
  (`layers_more`: запас буферам, которых оценка не видит); все эксперты в ОЗУ и кэш их в видеопамяти — сколько
  оставляет место, шагом 256 МБ, от 1 ГБ (`cache`, только сборке с `--moe-cache-mib`) — все с `-ngl 99` без `--fit`;
  эксперты только в пределах ОЗУ (`ram_gib`); вариант, который уже стоит в команде, не мерится дважды; модель, что
  помещается целиком, а команда держит экспертов в ОЗУ, — вариант «вся на видеокарте» (`card`). Мерит llama-server
  (llama-bench не знает `--cpu-moe`): ответы как в 42.4 и чтение длинного вопроса (`LONG_PROMPT`, ~3 тыс. токенов,
  `_serve(..., reading=True)` → `pp`; при контексте от 4096). `moe_choice`: свой вариант, если другой не отвечает
  быстрее больше чем на 3 % при чтении не медленнее больше чем на 10 % (`READ_DROP`); свой не запустился — самый
  быстрый из запустившихся. Выбор пишется и проверяется (`_write`). Вес MoE-модели — по её таблице тензоров
  (`_weights`: у Qwen3-30B-A3B на 19 байт выравнивания меньше файла), так подбор мерится в тестах на заголовке без
  весов. Тесты — `test_where_the_experts_are_measured`, `test_the_experts_go_where_the_model_answers_fastest`.
- 44.3 ✓ MTP: у модели есть слой MTP (44.1) и сборка знает `draft-mtp` — вариант без лишнего файла. Файл
  `hub/tuning.py`; тест — подставной сервер и заголовок со слоем MTP.
  Сделано: `spec_variants` — вариант `mtp` (`--spec-type draft-mtp`, без `-md`: `_uses_draft` его не считает
  черновиком) после ngram и перед черновой моделью — дешевле её, своего файла и словаря нет. Слой, с которым llama.cpp
  запустился, но за замер не угадал ни одного токена, — ошибка варианта со словами llama.cpp (как черновик в 42.7), не
  замер. Окно знает вид (`SPEC_KINDS["mtp"]` — «слой MTP самой модели»). Тест —
  `test_a_model_with_a_layer_of_its_own_guesses_ahead_with_it`.
- 44.4 ✓ DFlash и EAGLE-3: каталог черновиков (`drafts` в `hub/model_catalog.json`) получает вид (`dflash`, `eagle3`) и
  модель, для которой черновик сделан (черновик DFlash обучен под одну модель — пара по ней, а не по словарю, как в
  42.3); `Installer.draft_for` — по виду; вариант `draft-dflash` / `draft-eagle3` с `-md`. В каталог — только черновики,
  что берёт обычный llama.cpp (не ответвления); перед записью сверить на Hugging Face файлы и лицензии. Отказ сборки
  взять черновик ловит 42.7. Файлы: `hub/model_catalog.json`, `hub/model_install.py`, `hub/tuning.py`.
  Сделано (✓ механизм; каталог — после живой проверки): вид черновика — по его заголовку (`general.architecture`:
  `dflash`, `eagle3` — так их называет b11899, строки в `llama.dll`), `DRAFT_KINDS` → `--spec-type draft-dflash` /
  `draft-eagle3` с `-md`; сборка без вида — вариант не мерится; черновик из команды человека мерится своим видом.
  Каталог: у записи `kind` (`simple` по умолчанию, `dflash`, `eagle3`) и обязательный `names` — файлы модели, для
  которой черновик сделан; `draft_for(model_file, kinds)` берёт такой раньше черновика семейства, если сборка знает
  его вид (`_fetch_draft` передаёт `--spec-type` сборки), словарь сверяется так же. Сверка на Hugging Face
  (2026-11-14): документация llama.cpp (`docs/speculative.md`) не называет ни одного готового GGUF — черновики
  DFlash (z-lab) и EAGLE-3 (AngelSlim, RedHatAI, lmsys, nvidia) выложены исходными весами и конвертируются
  `convert_hf_to_gguf.py --target-model-dir <исходная модель>` (берут её словарь и вложения); готовые GGUF для
  моделей каталога есть только у частных авторов (Qwen3.6-27B, Qwen3.6-35B-A3B, Gemma 4 26B-A4B), среди них пробные,
  под ответвления, и сделанные до смены формата DFlash (их надо переконвертировать). Поэтому в каталог пока ничего не
  записано: черновик туда попадает только после живой проверки с b11899 (44.6, по слову человека). Поправка
  2026-11-14 (44.7, 44.8): сверка была неполной — готовые `dflash-` и `mtp-` выкладывают сами ggml-org в репозиториях
  моделей каталога, и llama.cpp ищет их там сам (`--dflash`, `--mtp`); они в каталоге с 44.8. Тесты —
  `test_a_draft_made_for_its_model_guesses_its_own_way`, `test_a_draft_made_for_the_model_comes_before_its_familys`,
  `test_the_catalogs_drafts`.
- 44.5 ✓ Окно: в «Настройка модели» — где эксперты (видеокарта / ОЗУ / ОЗУ + кэш) и какое угадывание вперёд выбрал
  замер; можно поменять руками. Файлы: `app/ui/model_setup.py`, `ModelsSheet.qml`.
  Сделано: у модели с экспертами (`info.experts`) в «Запуске» строка «Эксперты MoE» (`launchExperts`): «на
  видеокарте» / «первых слоёв — в ОЗУ» с числом / «все в ОЗУ» с кэшем на видеокарте в МБ (`launch_draft`: `moe_mode`,
  `moe_n`, `moe_cache`; `launch_changes` — только то, что отличается от команды; оценка памяти считает экспертов по
  полям); у модели без экспертов строки нет. Запись кэша из окна — `PUT /v1/llama/models/{id}` спрашивает сборку
  (`--help`), без `--moe-cache-mib` — 422 и файл как был. Итог подбора (`moe_text`, `moeText`): «Эксперты MoE: 14
  первых слоёв в ОЗУ — ответ 102 → 111 ток/с, чтение подсказки 1455 → 1425 ток/с.», «быстрее всего как сейчас — …»,
  «не подобраны: …» — пока команда держит экспертов так, как оставил подбор (`placed` в итоге 44.2), иначе — где они
  сейчас («все в ОЗУ, их кэш 7,8 ГБ на видеокарте», «как раскладывает llama.cpp (--fit)»); замер — «Меряю, где
  держать экспертов MoE: 1 из 4…». Угадывание: «черновик DFlash …», «черновик EAGLE-3 …», «Сейчас: слой MTP самой
  модели.». Снимок окна без экрана сверен. Тесты — `test_where_the_experts_are_in_the_models_sheet`,
  `test_the_experts_in_the_window`, `test_the_window_writes_the_experts_cache_by_the_builds_word`.
- 44.6 ✓ Весь pytest (`--ignore=tests/test_computer.py`) и живая проверка на настоящих моделях — по слову
  пользователя, после `nvidia-smi`: модель MoE с кэшем и без, модель с MTP, пара с DFlash; цифры — в этот файл. После
  44.7–44.8 — на Qwen3.6-35B-A3B Q4_K_M (MoE больше видеокарты) с её `dflash-` и `mtp-`: эксперты, оба черновика,
  запись итога.
  Сделано (2026-11-14, по слову пользователя «да, загружай», RTX 5080 16 ГБ, b11899; стенд — свой хаб на 8798 со всей
  изоляцией тестов и своим ключом «Графика», свой llama-swap на 8799 со своим конфигом и портами с 12001, черновики —
  в папке стенда; модель скачана загрузчиком AFO в `D:\AI model\models\Qwen3.6-35B-A3B-GGUF`, sha256 сверен, 19,1 ГиБ
  за 12 минут). Команда — как пишет установщик модели больше видеокарты: `--fit on -c 32768 -ctk q8_0`. «Ускорить»
  прошло целиком за 5 минут: оба черновика скачаны (0,4 и 1,9 ГБ, sha256), llama-bench (6 прогонов, записывать
  нечего), эксперты — `--fit` 96,7 ток/с (чтение 1149), 13 первых слоёв в ОЗУ 104,1 (1270) — записано, 16 слоёв 93,7,
  все в ОЗУ с кэшем 11,5 ГБ 84,6 (795); угадывание — без него 104,9, ngram 102,5, DFlash 108,5 (64 %), MTP 68,4
  (72 %). Ручной замер (тем же `_serve`) нашёл, почему MTP проиграл: оба черновика мерились «черновик + слои модели
  в ОЗУ» (`-ngl 38`, у MTP `-ngl 35`) — у MoE-модели дешевле освободить место экспертами ещё нескольких слоёв: MTP
  с `-ngl 99 -ncmoe 18` — 120,4, DFlash с `-ngl 99 -ncmoe 15` — 127,8 против 117,9 (исправлено в 44.9).
  `--spec-draft-n-max` у DFlash: 3 (по умолчанию) 127,8 ток/с при 64 % угаданного, 7 — 131,2 при 44 % (в пределах
  шума), 15 (пример документации llama.cpp) — 88,6 при 22 % — AFO его не пишет. Пик видеопамяти всей карты (с рабочим
  столом 1,3 ГБ): без угадывания 15,1 ГБ, с DFlash 15,8, с MTP 14,8. После 44.9 «Ускорить» снова: эксперты — 13 слоёв
  в ОЗУ (96,7 → 104,1), угадывание — DFlash, эксперты 16 слоёв в ОЗУ (`draft_experts`): 105,8 → 129,8 ток/с при 71 %
  угаданного, MTP так же — 121,0 при 72 %; записано и проверено запуском, файл MTP удалён. Итог для модели после
  установки — 96,7 → 129,8 ток/с (+34 %). Стенд разобран; модель осталась на D:.
- 44.7 ✓ Слой MTP отдельным файлом (найдено 2026-11-14, после 44.5): ggml-org кладёт рядом с моделями каталога
  `mtp-<модель>-Q8_0.gguf` и `dflash-<модель>-Q8_0.gguf` (Qwen3.6-35B-A3B, Qwen3.8-27B), а в самой модели слоя MTP нет
  — 44.3 его не видел. Сверено по исходникам b11899: `common/speculative.cpp` (`common_speculative_init_result`) — файл
  `-md` грузится своей моделью, при `draft-mtp` её контекст — MTP; без `-md` — контекст MTP на самой модели;
  `common/arg.cpp` — `-hf … --mtp` кладёт файл `mtp-` в путь черновика, вид без `--spec-type` — по тензору
  `blk.{block_count-1}.nextn.eh_proj.weight`. Файл ggml-org: `qwen35moe`, `block_count` 41, `nextn_predict_layers` 1,
  23 тензора — блок 40 и словарь (`token_embd`, `output`), без блоков 0–39; в основной Q4_K_M — 40 блоков.
  Сделано: `common/gguf.py` — у заголовка со слоем MTP читается таблица тензоров (`_weights` даёт и блоки); все блоки
  не ниже `layers − mtp_layers` — `mtp_head`, и KV-кэш — только этих слоёв (`kv_layers = mtp_layers`); целая модель
  со своим слоем MTP (маленький черновик семейства Qwen3.5) — не голова. `hub/tuning.py` — `draft_kind`: голова —
  `draft-mtp` с `-md`, вариант `draft` (память — её блок и KV); сборка без `draft-mtp` — не мерится.
  `hub/llama_config.py` — `_set_spec`: `draft-mtp` держит файл, пока изменения его дают или вид не трогают; `draft-mtp`
  без файла — слой самой модели, `-md` снимается. Окно: «слой MTP из файла …». Тесты —
  `test_an_mtp_head_in_a_file_of_its_own`, `test_an_mtp_head_of_its_own_file_guesses_ahead`,
  `test_where_the_experts_are_in_the_models_sheet`.
- 44.8 ✓ Каталог черновиков: файлы ggml-org (`dflash-`, `mtp-`) для Qwen3.6-35B-A3B и Qwen3.8-27B — вид, `names`,
  лицензия (Apache-2.0 у обоих, сверено на Hugging Face 2026-11-14); поправить итог 44.4 («готовых нет»).
  Сделано: в `drafts` четыре записи — `dflash-…-Q8_0.gguf` и `mtp-…-Q8_0.gguf` из `ggml-org/Qwen3.6-35B-A3B-GGUF`
  (`qwen35moe`; 0,42 и 1,99 ГБ) и `ggml-org/Qwen3.8-27B-GGUF` (`qwen35`; 2,06 и 3,16 ГБ), `kind` `dflash` / `mtp`,
  `names` — файлы самой модели в любом сжатии (`^Qwen3\.6-35B-A3B[-.]`). Сверено по заголовкам на Hugging Face: у
  всех тот же словарь (248 320 токенов, `qwen35`), черновик DFlash — `dflash`, 6 и 5 блоков; b11899 сверяет словарь
  только у `draft-simple`. Какой из двух быстрее, говорит только замер — поэтому меряются оба: `Installer.drafts_for`
  (было `draft_for`) даёт каждый сделанный для модели черновик, чей вид знает сборка, а черновик семейства — только
  когда таких нет (его тогда и не читает); `_fetch_draft` качает каждый, `draft_paths` (было `draft_path`) отдаёт
  подбору все ждущие. Подбор (`_find_drafts`): найденные и тот, что в команде, — каждый свои варианты
  (`draft_variants`, имя файла при варианте и в замере), меньший раньше (дороже — только если быстрее больше чем на
  3 %); чего не хватает в видеопамяти — меньшая нехватка, пока не помещается ни один. Проигравший черновик удаляется,
  как в 42.5. Тесты — `test_a_draft_made_for_the_model_comes_before_its_familys`, `test_the_catalogs_drafts`,
  `test_each_draft_made_for_the_model_is_measured`.
- 44.9 ✓ Место черновику у MoE-модели — экспертами (найдено живой проверкой 44.6): черновик, что не помещается рядом
  с моделью как она лежит, раньше получал место, уводя целые слои модели в ОЗУ (`draft_fewer`), — у Qwen3.6-35B-A3B
  голова MTP так давала 70 ток/с, а с экспертами ещё 5 слоёв в ОЗУ — 120. Сделано: `draft_variants` у модели с
  экспертами (`expert_bytes`), пока не все они в ОЗУ (`cpu_moe`) и сборка знает `--n-cpu-moe`, — вариант
  `draft_experts`: эксперты наименьшего числа первых слоёв в ОЗУ, больше нынешнего, при котором черновик помещается
  по оценке 44.1, слои модели — как были; нет такого — `draft_fewer`, как прежде. Окно: «черновик DFlash …, ещё часть
  экспертов MoE в ОЗУ». Тесты — `test_a_draft_beside_a_moe_model_takes_the_room_of_its_experts`,
  `test_where_the_experts_are_in_the_models_sheet`.
- Риски: угадывание бывает медленнее (RTX 3090) — пишется только измеренный выигрыш; кэш экспертов и черновик делят
  видеопамять с контекстом — оценка 44.1 считает всё вместе; флаги меняются между сборками — имена из `--help`;
  черновики сообщества бывают под ответвления llama.cpp — их нет в каталоге; замер многих вариантов долог — сетка
  маленькая, очередь видеокарты держится как в 42.

### Этап 45. Движки — сменные части; Strata и README

- 45.1 Общий вход движков: для каждого — берёт ли он эту модель (архитектура из заголовка), какие у него настройки и их
  имена, команда запуска для llama-swap, как его мерить. Новый файл (`hub/runtimes.py`: имя `hub/engines.py` занято
  скачиванием llama.cpp). Первый движок — llama.cpp: его особое из `hub/llama_config.py`, `hub/tuning.py`,
  `hub/model_install.py` переезжает за вход без смены поведения — их тесты те же и проходят без правок; второй — Strata
  (45.2). Тест — оба движка отвечают на одни вопросы; модель, которую берёт только Strata, llama.cpp не предлагается.
- 45.2 Сканер ставит Strata Terminal из выпусков `Niko1221/Strata` (sha256) там, где её модели помещаются; поместится
  ли — спрашивает у неё (`strata launch --plan --output json`). Профиль готовит Strata (`--no-tui --yes`), модель
  запускает llama-swap (`strata serve --profile …`). На время её подбора держится очередь видеокарты. Своя Strata
  человека (папка или `engine: strata` в конфиге) не трогается.
- 45.3 `README.md` и `README.en.md`: раздел о Strata — что делает (движок для Qwen3.8-Flash-Next с кэшем экспертов MoE
  и угадыванием вперёд: MTP, DFlash2), как AFO её ставит и запускает, лицензия MIT, благодарность Niko1221 со ссылкой
  на `github.com/Niko1221/Strata`. Политику подписи кода не трогать: её проверяют тесты.

Начат 2026-11-22 (слово пользователя «Начни 45»; после выпуска 0.1.18.1 — «Да начни» без ответов на вопросы: взяты
советы — Flash-Next через Strata только её собственные наборы (ISTA-DASLab Q2_0…IQ3_S, Coder), обычный файл
Flash-Next — llama.cpp, как сейчас (b11899 знает `qwen4exp`); Qwen3.6-35B-A3B через Strata — не в этом этапе, потом
отдельным замером против llama.cpp; проба — «Да загружай»). Закрыт 2026-11-26 живой проверкой 45.5 — перед выпуском
0.1.18.2.

- 45.1а сделан (`2d0063c`): `hub/runtimes.py` — общий вход. Чей запуск (слово `llama-server` — llama.cpp, `sd-server`
  или строка `engine: stable-diffusion.cpp` — картинки, слово `serve` — Strata, иначе «другой»; порядок и слова —
  прежние из `model_view`), что окно меняет (ttl; у llama.cpp с командой на своих строках — прежний набор
  `check_changes`), мерит ли подбор, читается ли заголовок файла, качаются ли черновые модели, читается ли шаблон
  чата. `llama_config` спрашивает его в `model_view`, `check_changes`, `_llama_views`, `match_build`, `efforts_now`,
  `server_command`. Имена флагов llama.cpp остаются в `llama_config.FLAGS`.
- 45.1б сделан (`4652e17`): `tuning.tunable`, `_tune_bench` — `runtimes.measured`; `model_install._views` —
  `runtimes.edits`, `_fetch_draft` — `runtimes.drafted`, `_estimated` — `runtimes.estimated`. Слова «llama.cpp» в
  этих местах больше нет. Поведение прежнее: `test_llama_config` (21), `test_model_install` и `test_tuning` (96)
  без правок прошли с `tests/test_runtimes.py` (4); его тесты (движок, добавленный во вход, — тот, что называют
  окно, подбор и установка) падают на старом коде.
- 45.0 проба (2026-11-22, стенд `D:\AFO-stand48\strata45`, кода AFO нет; сценарии — в папке сессии `probe45\`):
  - Выпуск `v0.2.18`: программа — `strata-control-0.1.64-windows-x86_64.zip` (67 675 044 Б, sha256 `dce4ccae…5f10`,
    свой Python 3.12.15, `strata --version` — «0.2.18 (build 0.1.64)»), движок —
    `strata-engine-0.1.64-windows-x86_64-cuda-cuda13.tar.gz` (487 584 992 Б, `da28bc55…c288`). Обе суммы — и в
    `digest` GitHub, и в `SHA256SUMS.txt`. Подписанная лента `strata-feed.json` (последовательность 130, ключ
    `5d1bc23abbeffd0d` — встроенный) называет архив движка без адреса: папка с лентой, её `.sig` и архивом —
    тоже лента. `strata update --no-control --yes --feed <папка>` ставит движок из неё: проверяет подпись и каждый
    файл, пробно запускает `--version` (модели ещё нет) и только тогда переключается. Значит, AFO качает сам (своя
    проверка sha256, ход загрузки в окне), а ставит Strata.
  - Свои папки: Strata берёт их из `LOCALAPPDATA` (состояние: `launch\`, `procs\`), `APPDATA` (`settings.json`,
    `profiles`, `presets`, запомненные установки — её `places` найдёт и установку человека), `USERPROFILE` и
    `STRATA_DATA_DIR`, `STRATA_INSTALL_DIR`, `STRATA_COMPONENTS_DIR`, `STRATA_PROFILE_DIR`, `STRATA_PRESET_DIR`,
    `STRATA_RUNTIME_DIR`, `STRATA_SETTINGS_FILE`, `STRATA_NO_PATH`. С ними всеми на стенде папки человека
    (`%LOCALAPPDATA%\Strata`, `%APPDATA%\Strata`, `D:\AI model\Strata`, `E:\HeaviyMetal\Strata`) после установки,
    подготовки и запуска — те же файлы, что до пробы (списки с размером и временем совпали).
  - Опасность, найденная пробой: каждый запуск `strata.py` 0.2.16+ переименовывает `strata.ps1` в
    `strata-direct.ps1` в каждой папке PATH, где рядом лежит `strata.cmd` (`strata_cli/launcher_heal.py`). Первый
    же `strata --help` стенда так изменил Strata 0.1.51 человека (и записал рядом `launcher-heal.log`); возвращено
    сразу, список файлов совпал. Своей Strata AFO даёт PATH без папок со `strata.cmd`.
  - `launch --plan --output json` ничего не меняет и даёт: имя профиля, модель с размером (`model_gb`), что
    докачать (`download.parts`: слой MTP 5,2 ГБ — если нет `<data>/mtp/rt/experts.bin`; DFlash2 1,2 ГБ), предупреждения.
    «Поместится ли» он не говорит: UD-Q4_K_XL на 111 ГБ при 64 ГБ ОЗУ — только «may run slower», не отказ. Свои
    файлы — `--model-path` (папка частей), MTP человека — `--data-dir` с ним внутри: «Nothing to download».
  - Подготовить без запуска командой нельзя: `--no-tui --yes` запускает модель. Но `Runner.run(start=False)` самой
    Strata делает шаги engine, model, config, tune и пишет профиль без загрузки модели: сценарий в 20 строк на её же
    Python (`-I -X utf8`) записал `launch\iq1_m-64k.json` и `profiles\launch-iq1_m-64k.json`, видеокарта не
    тронута (13 412 МиБ до и после — чужая Gemma). Один раз собран набор `<data>\packs\coder-iq1_m` (1,5 ГБ). В
    профиле — пути версии (`--expert-profile …\terminal\0.1.64\data\…`): после обновления Strata профиль готовится
    заново. `serve --profile … --plan --output json` проверяет его, не запуская.
  - Под llama-swap стенда (v267, `127.0.0.1:8812`) команда как у человека: `${strata_py} ${strata_cli} serve
    --profile … --host 127.0.0.1 --port ${PORT}`, `checkEndpoint: /health`. Coder IQ1_M (файлы человека жёсткими
    ссылками): первый вопрос с загрузкой — 66,7 с, ответ «391» верный (3,7 т/с: эксперты ещё с диска), второй — 0,7 с,
    113,5 т/с (MTP: 41 из 56 угаданных), после выгрузки и нового запуска — 36,6 с, 118,8 т/с. Карта — до 15 861 из
    16 303 МиБ: Strata занимает её почти всю (кэш экспертов «auto») — на время её работы очередь видеокарты держится
    целиком; ОЗУ — 30 ГБ (`strata.exe` 32 ГБ RSS). Цепочка: python → `strata.exe` → помощники. «Выгрузить»
    (`/api/models/unload/<id>`) — 200, вся цепочка модели закрылась, карта — 494 МиБ. Убитый llama-swap: цепочка
    Strata закрылась сама за 2,0 с, процессов стенда не осталось.
  - Что из этого меняет план: 45.2а — загрузка AFO + `update --feed <папка>` Strata, PATH без чужих Strata, все
    папки выше; 45.2в — профиль через `Runner.run(start=False)` (команды для этого у Strata нет), затем запись в
    `config.yaml`, пробный запуск — через очередь видеокарты; настройки Strata (контекст, KV, параллельность,
    угадывание) меняются заново подготовленным профилем, не флагами команды (45.1в).
- 45.2а сделан (`3c59ac8`): `hub/strata.py` — своя Strata AFO, закреплён выпуск `v0.2.18`. AFO качает программу
  (`strata-control-0.1.64`, свой Python) и подписанную ленту с GitHub, сверяя sha256 каждого файла, распаковывает
  программу в `<engines>\strata\data\terminal\0.1.64`, спрашивает у Strata движок для этого компьютера
  (`update --check --output json`), качает его архив, только если суммы ленты и GitHub совпали, и даёт Strata
  поставить его из папки загрузок (`update --no-control --yes --feed <папка>`); `ready.json` — что стоит. Strata
  запускается своим Python прямо (`python strata.py …`, без cmd.exe: кавычки пути с пробелом), в задании Windows, со
  всеми папками в копии AFO, без переменных Python хаба и без папок PATH, где лежит `strata.cmd`.
- 45.2б сделан (`0eb16f9`): сканер (`Resources.strata_check`) сам ставит Strata, когда её самая маленькая модель
  помещается: сборка llama.cpp CUDA (видеокарта NVIDIA с драйвером), от 8 ГБ на карте (`SPLIT_MIN_VRAM_GB` Strata),
  ОЗУ − 3 ГБ не меньше 32 ГБ экспертов Coder IQ1_M. Состояния: ready, fetching (одна загрузка, её байты), failed
  (снова через `RETRY_S`), own (у человека своя Strata в `%LOCALAPPDATA%\Strata` — AFO свою не ставит), unfit, off.
- 45.2в сделан (`9052ec2`): установка моделей через свою Strata. `GET /v1/install/strata` — её наборы
  (`strata.MODELS`: Coder IQ1_M, Q2_0, IQ2_XS, IQ3_XXS, IQ3_S; ОЗУ и размер — из `setup.py` Strata 0.1.64) с оценкой
  (`strata.verdict`: fits — эксперты в ОЗУ − 3 ГБ; slower — Strata читает часть с диска, она не отказывает; no — не
  CUDA или меньше 8 ГБ), `POST` — установка. Strata качает модель в папку установки (`<диск>\AFO\models\strata\<id>`:
  там её `models`, `mtp`, `packs`) и готовит без запуска: `hub/strata_prepare.py` на её Python подменяет её
  `Runner.run` на `start=False`, `--tune skip` (её подбор грузит модель мимо очереди видеокарты). Карта свободна всю
  загрузку; шаги и слова Strata — в `install.progress` (`words`); «Пауза» убивает Strata со всеми её процессами
  (задание Windows), «Продолжить» — с места, где остановилась её загрузка. Потом очередь видеокарты для пробы (вопрос —
  чатовый, через ворота, как у чат-модели: с `chats=True` проба ждала сама себя до тайм-аута), блок
  (`llama_config.strata_block`: `serve --profile <run config> --host 127.0.0.1 --port ${PORT}`, `checkEndpoint:
  /health`, `ttl: 900`, `env:` — папки Strata и PATH без чужой Strata: `serve` тоже лечит `strata.ps1`) и один
  вопрос; ни меньших настроек, ни подбора, ни черновика потом. Удаление — папка, run config, его журнал и профиль;
  Strata остаётся. Место на диске проверяется сразу (модель и 8 ГБ своего Strata). На стенде с настоящей Strata
  0.2.18 `strata.prepare` Coder — 4,4 с, run config записан, видеокарта 445 МиБ до и после.
- 45.1в сделан (`bbc2bcf`): настройки модели своей Strata — словами самой Strata, не флагами команды. `PUT
  /v1/install/strata/<id>`: контекст (32–256 тыс.), память разговора (int8, q4_0, k8v4, fp16), запросов сразу (своё
  Strata или 1–8), угадывание (auto, mtp, dflash2, off) — `strata.checked`. Strata готовит run config заново, модель
  выгружается, потом очередь видеокарты и проба, как у установки. Другой контекст — run config другого имени: прежний
  уходит, когда новый запустился. Не запустились или Strata не подготовила — run config как был (копия до того,
  `strata.keep/put_back`: у другого KV, запросов, угадывания имя то же), блок с ним, строка «установлена» и почему
  словами; файлы модели остаются. Пока меняется — «Отменить» и «Убрать» отказывают (выбросили бы модель), «Пауза» —
  нет. `model_view` отдаёт окну эти настройки у блоков своей Strata (`strata`, по `localchat_install`); у модели
  Strata человека — только ttl.
- Найдено и исправлено в 45.1в: журнал запуска Strata после её убийства Windows держит ещё мгновение (WinError 32),
  и «Пауза» или «Отменить» становились «не вышло» — примерно один прогон теста паузы из четырёх. Удаление журнала
  повторяется 2 с, ещё занятый остаётся следующему запуску (тот убирает журналы старше часа).
- 45.2г сделан (`9475fbd`): в окне. «Подборка» показывает модели Strata, когда сканер её поставил: по одной
  карточке, «через Strata, ≈ N ГБ, по щелчку», слова оценки, без «Вариантов», по назначению (код, разговоры — не
  картинки); «Установить» — установка через Strata, строка хода — со словами самой Strata. Лист модели: у модели
  своей Strata — контекст, память разговора, запросов сразу, угадывание и «Подготовить заново» (уходит только
  изменённое); у модели Strata человека — прежняя заметка и только выгрузка по времени. Тест — настоящее окно QML вне
  экрана, без предупреждений QML.
- 45.3 сделан (`42833e8`): раздел «Strata» в `README.md` и `README.en.md` — что делает, где и как AFO её ставит, модели
  по щелчку, настройки, лицензия MIT, благодарность Niko1221 со ссылкой; в абзаце о лицензиях Strata названа среди
  движков, что качаются отдельно. Политика подписи кода не тронута.
- 45.4: весь pytest (без `tests/test_computer.py`) — 1436 из 1439. `test_paths` и `test_search[ripgrep]` падают
  только в рабочей копии (как перед 0.1.18.1). Третий — `test_every_switch_in_the_window_follows_a_click`: он
  прощёлкивает каждый переключатель окна и сверяет их с объявленными в QML, а переключатели Strata в листе модели были
  одним `Segmented` в `Repeater` (четыре на экране, одно объявление) и обход не открывал модель своей Strata. Теперь
  это четыре объявления, обход открывает такую модель (`OWN_STRATA`) — тест прошёл.
- ✓ 45.5 сделан (2026-11-25…26; слово пользователя — «Сначала проверить Strata» на вопрос перед выпуском 0.1.18.2,
  о видеокарте, занятой его моделью, — «Подожди»). Стенд `D:\AFO-stand48\stand45`: хаб с кодом ветки на 8797
  (`fetch_engines` и `manage_llama_swap` — как у `python -m hub`), свои `LOCALCHAT_*` и `LOCALAPPDATA`, свой
  llama-swap на 8813 (хаб запустил его сам), llama.cpp b11899 и llama-swap — жёсткие ссылки; сценарии — в папке
  сессии `live45\`. Что вышло:
  - Сканер сам поставил Strata v0.2.18 с настоящего GitHub: 529 МБ за 35 с, `ready.json` — движок 0.1.64-cuda13.
    «Подборка»: Coder, Q2_0, IQ2_XS, IQ3_XXS — «помещается», IQ3_S — «медленнее» (63,4 ГБ ОЗУ).
  - Установка Coder IQ1_M (части модели — жёсткие ссылки в `models\coder-IQ1_M` папки установки, слой MTP 45.0 —
    в `mtp\rt`): Strata нашла их и ничего не качала, подготовка — 18 с без карты, блок записан. С пустой картой:
    первый вопрос с загрузкой — 42 с, ответ «391» верный, 109–114 т/с, второй — 0,6 с, 112–132 т/с (MTP: 46 из 60
    угаданных), карта — 15,8 из 16,3 ГБ.
  - Смена настроек на загруженной модели (q4_0, 128 тыс.) — run config `iq1_m-128k`, проба 34 с, 97 т/с, прежний
    run config ушёл. Самые тяжёлые (fp16, 256 тыс., 8 запросов сразу) тоже запустились: 21 с, 92 т/с — Strata держит
    экспертов в ОЗУ, поэтому «не запустились — прежние назад» вживую не показать (это проверяет тест).
  - Удаление: папка модели (и пустая `strata`), блок, run config и его профиль ушли, Strata осталась, карта — 1,1 ГБ;
    файлы, на которые вели ссылки, целы.
  - Папки Strata пользователя до и после — 26 073 файла, размеры и время те же.
  - Найдено и исправлено (три коммита, у каждого тест, падающий на прежнем коде): (1) смена настроек пробовалась,
    пока llama-swap ещё отдавал прежний файл — имя то же, список тот же, а вопрос попадал на закрывающуюся Strata
    («group is shutting down», 500): новые настройки считались «не запустились», прежние возвращались непроверенными.
    Теперь `_configure_strata` ждёт (`llama_config.reloaded(meta=…)`, до `STRATA_RELOAD_S` = 60 с), пока llama-swap
    не передаст метаданные нового блока (`e5a1b11`). (2) Ответ, оборвавшийся до первого слова, засчитывался пробе:
    «установлена» при 0 т/с — так было у любой локальной модели и у «Проверить». Теперь `run_check` — не ok, «модель
    ничего не ответила — ответ оборвался» (`e5a1b11`). Тест —
    `tests/test_strata.py::test_new_settings_are_tried_once_llama_swap_has_read_them_and_an_empty_answer_is_no_trial`
    (подставной llama-swap перечитывает файл с опозданием и умеет оборвать ответ). (3) Профиль Strata прежнего
    контекста (`data\profiles\launch-<модель>-<контекст>.json`) оставался навсегда: забывался только run config.
    Теперь уходит и он (`964eabc`); тест настроек 45.1в теперь смотрит и профили.
  - Найдено, не исправлено (в «Стабилизацию»): чужая модель на видеокарте (gemma-4-26B, загруженная AFO
    пользователя через его llama-swap) очередь видеокарты стенда не видит — это не игра; проба Strata пошла рядом с
    ней, Windows вытеснила gemma из памяти карты, а ответ Strata оборвался (теперь — словами, см. (2)).
- План 45.5, как он был записан (пользователь 2026-11-22: «не сейчас, но мы будем его проводить, поэтому запиши
  это»):
  - Перед началом — `nvidia-smi`: на карте может идти игра.
  - Хаб стенда с кодом этой ветки (копия с её путём, не `stand.py` основной копии), свои `LOCALCHAT_*` и свой
    `LOCALAPPDATA`: у пользователя своя Strata в `%LOCALAPPDATA%\Strata`, с ней сканер скажет «own» и свою не
    поставит. Хаб стенда останавливать по pid.
  - Сканер ставит свою Strata AFO (архивы, уже скачанные в `D:\AFO-stand48\strata45`, — жёсткими ссылками туда, где
    их ищет хаб стенда, без новой загрузки).
  - Установка Coder IQ1_M из «Подборки» стенда: файлы модели пользователя — жёсткими ссылками туда, где Strata
    0.1.64 их ищет в папке установки (`expected_files` её `setup.py` — посмотреть до начала), чтобы не качать 58 ГБ.
    Подготовка без загрузки модели (карта не тронута), блок в `config.yaml` стенда, пробный вопрос под llama-swap
    стенда — верный ответ, скорость.
  - Смена настроек (например KV q4_0 и 128 тыс. контекста) — подготовка заново и проба; настройки, которые не
    запустятся, — возвращаются прежние.
  - Удаление: папка модели, run config и профиль ушли, Strata осталась.
  - Папки Strata пользователя (`%LOCALAPPDATA%\Strata`, `%APPDATA%\Strata`, `D:\AI model\Strata`,
    `E:\HeaviyMetal\Strata`) до и после — те же файлы (списки с размером и временем, как в 45.0).
- Открыто после этапа: лицензия моделей Strata в блоке — «?» (лента Strata её не называет, AFO не выдумывает);
  обновление Strata с подготовленными моделями — пробный запуск её движка грузит модель (45.0), очередь видеокарты для
  него не сделана, поэтому выпуск закреплён и AFO сам его не обновляет; у каждой модели своя папка — слой MTP (5,2 ГБ)
  и DFlash2 (1,2 ГБ) качаются для каждой заново (зато удаление — одна папка); смена настроек, прерванная перезапуском
  хаба, — строка «на паузе», модель в конфиге с прежним или уже новым run config, «Продолжить» доводит.

### Этап 46. KTransformers через WSL — по согласию человека (закрыт замером 46.1)

KTransformers (`kvcache-ai/ktransformers`, Apache-2.0) держит экспертов MoE в ОЗУ и считает их процессором, видеокарта —
остальное; силён на огромных MoE (DeepSeek, Kimi, GLM-5, Qwen3-MoE, MiniMax). Своя Windows у него «временно снята» —
только WSL. Его главное преимущество — ядра AMX и AVX-512 (серверные Xeon); с 2026-03 есть ядро AVX2. У автора AFO
(2026-11-14): WSL2 2.7.11 есть (Ubuntu, kali-linux, docker-desktop), Core Ultra 9 285 — AVX2 без AVX-512, в
`.wslconfig` память не задана — WSL берёт половину ОЗУ (~32 из 63 ГБ).

- 46.1 ✓ Стоит ли: на компьютере автора, по его слову и после `nvidia-smi` — KTransformers в отдельном дистрибутиве WSL
  (чужие не трогать), одна MoE-модель, которую берут оба, против llama.cpp с подбором 44.2 при той же памяти. Не
  быстрее больше чем на 20 % — этап закрывается, причина пишется сюда; остальные шаги — только при выигрыше.
  Сделано (2026-11-14): дистрибутив `AFO-kt` (Ubuntu 24.04, `wsl --import`, 31 ГБ — половина ОЗУ), kt-kernel,
  sglang-kt, ktransformers 0.7.2, Torch 2.9.1 cu128, CUDA Toolkit 12.8. Модель — Qwen3-30B-A3B (Apache-2.0): GGUF
  Q4_K_M (17,3 ГиБ, sha256 сверен) — эксперты обоих движков; BF16 (57 ГиБ) — часть KTransformers на видеокарте.
  Замер одинаковый (`kt_bench`: поток, температура 0, без размышлений, каждый вопрос с уникальным началом — кэш
  вопросов не помогает): ответ 256 токенов, длинный вопрос ~4 тыс. токенов, медиана двух. llama.cpp b11899 (Windows,
  `-c 16384 -fa on -ctk/-ctv q8_0 -t 24`): `--fit` — 15,1 ГБ видеопамяти, 102–111 ток/с, чтение 1455 ток/с;
  все эксперты в ОЗУ (`--cpu-moe`) — 3,1 ГБ, 42–45 ток/с, 476; то же + кэш экспертов 8 ГБ (`--moe-cache-mib 8000`) —
  11,1 ГБ, 73–103 ток/с, 882; эксперты 12 слоёв в ОЗУ (`--n-cpu-moe 12`) — 15,5 ГБ, 105–116 ток/с, 1425.
  KTransformers (LLAMAFILE: у процессора AVX2 без AVX-512/AMX), все эксперты в ОЗУ: 24 потока — ~1 ток/с при 100 %
  процессора (потоки на энергоэффективных ядрах), 6/8/12 потоков с `KT_KERNEL_CPU_VARIANT=avx2` — 12,8/13,3/13,6 ток/с
  при 6,1 ГБ видеопамяти — втрое медленнее `--cpu-moe` llama.cpp. По пути найдено в sglang-kt 0.7.2: обёртку
  KTransformers для MoE регистрирует только DeepSeek-V4 — у Qwen3-MoE все эксперты шли на видеокарту (в тестовой
  копии — заплатка `import kt_ep_wrapper` в `qwen3_moe.py`); с экспертами на видеокарте больше нуля видеопамять
  всё равно занята целиком; графам CUDA нужен `nvcc`, сборке — `ninja` без путей Windows в PATH. **Этап закрыт**:
  на таком компьютере llama.cpp быстрее в 3 раза при меньшей памяти, а установка требует заплаток. Шаги 46.2–46.3
  не делаются. Вернуться — если KTransformers получит Windows без WSL и обгонит llama.cpp на процессорах без AMX.
  Попутно для этапа 44: кэш экспертов поднял `--cpu-moe` в 1,7–2,4 раза, `--n-cpu-moe 12` быстрее `--fit` на 3–5 %.
- 46.2 Согласие и установка: окно говорит, что будет, до первого действия — WSL (права администратора, может быть
  перезагрузка, включённая виртуализация в BIOS), свой дистрибутив AFO (`wsl --import`), память WSL (`.wslconfig`
  человека меняется только с его «да», прежний файл сохраняется), место на диске, модели внутри WSL (с дисков Windows
  через `/mnt` медленно). Отказ — ничего не меняется и больше не спрашивается.
- 46.3 KTransformers — третий движок за общим входом (45.1): llama-swap запускает его в WSL на своём порту, его модели —
  в каталоге с пометкой «через WSL»; «Вернуть как было» убирает дистрибутив AFO.
- Риски: виртуализация выключена или занята другим гипервизором; WSL Docker Desktop и другие дистрибутивы человека
  трогать нельзя; половина ОЗУ по умолчанию мала для экспертов; CUDA в WSL зависит от драйвера Windows; без AVX-512 и
  AMX выигрыш против llama.cpp 44.2 может не быть.

### Этап 47. Модели для рисования с Hugging Face

Найдено 2026-11-14 (снимок пользователя: из десяти найденных «AFO ставит её сам» — у одной). Модель для рисования —
три части: сама модель, кодировщик текста и VAE (`model_catalog.json` `pictures`); в репозитории на Hugging Face —
только первая, в разных квантованиях. AFO ставит лишь четыре своих набора, а поиск узнаёт набор только по репозиторию
его главного файла (`PICTURE_MAIN`, `search` в `hub/model_install.py`): `leejet/Z-Image-Turbo-GGUF` — «ставит сам»,
`unsloth/Z-Image-Turbo-GGUF` с той же моделью — нет. Движок не мешает: sd.cpp `master-1053` (`model.h`) знает
Qwen-Image, Qwen-Image 2.1, FLUX.1/2/3, Z-Image. `gguf.architecture` Hugging Face ненадёжен — `flux` у FLUX.1,
FLUX.2-klein и flux-3 (кодировщики разные), у трёх из десяти его нет; семейство — по тегу `base_model:quantized:` или
`base_model:finetune:` (не `adapter:` — это LoRA, и не `merge:`), он уже приходит в ответе поиска.
`AtomicChat/Qwen-Image-2.1-Turbo-Uncensored-GGUF` — кодировщик текста (qwen3vl, с mmproj), не модель для рисования.

Память — по исходникам sd.cpp `master-1053`: раскладку частей подбирает сам движок (`auto_fit`, включён по умолчанию:
`stable-diffusion.cpp` 355, `diffusion_engine.cpp` 937). По очереди модель, кодировщик, VAE — каждая на видеокарту,
если остаётся место с запасом на вычисления (2 ГБ модели, 2 ГБ кодировщику, 1 ГБ VAE: `backend_fit.cpp` 120–122),
иначе в ОЗУ, иначе на диск; от свободной видеопамяти отнимается 512 МБ, от ОЗУ — 2 ГБ или 10 % (159, 450). Модель не
на карте — кодировщик и VAE тоже в ОЗУ и уходят с карты после своей части. `--offload-to-cpu` — это
`--params-backend *=cpu` (`common.cpp` 939): все веса в ОЗУ, `auto_fit` выключен — AFO его не ставит. Размер картинки:
2 ГБ — оценка sd.cpp, настоящий буфер растёт с числом точек; что не входит, считается частями (медленнее, не отказ),
VAE при нехватке повторяет плитками.

Решения пользователя (2026-11-15): кодировщики и VAE — общие для семейства (`pictures/_shared`), без отдельного
счётчика ссылок; новые семейства — только через поиск, без карточек в «Рисовать» (установленная модель там видна, как
сейчас); 47.1 — первым: его ошибка есть уже сейчас; видео — сначала разведка, без кода (этап 48).

- 47.1 ✓ Пробная картинка установки ждёт, пока хаб рисует: llama-swap грузил её модель посреди чужой картинки (одна
  модель на видеокарте). `Visual.busy` — работник очереди картинок и видео жив; `Installer.drawing` — в тот же `_card`,
  что ждёт подбор и ответ чата (34.4). Файлы: `hub/visual.py`, `hub/model_install.py`, `hub/server.py`. Тест —
  `tests/test_together.py`: llama-swap держит картинку, установка второй модели стоит «ждёт пробного запуска»,
  пробная — после картинки. Сделано: `busy` — `_task` работника не завершён (вся очередь, картинки и видео, а не одна
  `_running`: между двумя картинками пробная не проскочит); сервер связывает `installer.drawing` с ним. Подмена
  llama-swap (`tests/test_llama_config.py`) отвечает на `/sdapi/v1/txt2img`, пока не отпущено `held`. Тест —
  `test_an_installs_trial_picture_waits_while_the_hub_draws` (на старом коде пробная прошла посреди картинки).
- 47.2 ✓ Семейство — по базовой модели. `hf.summary` — `bases`: модели тегов `base_model:quantized:` и
  `base_model:finetune:`. У набора каталога — `bases`: для каких исходных моделей верны его флаги (у
  Wan2.2-TI2V-5B-Turbo их нет: обычной TI2V-5B нужны другие шаги). Поиск: `picture` — набор по репозиторию или по
  базовой модели. Файлы: `hub/hf.py`, `hub/model_install.py`, `hub/model_catalog.json`. Тест:
  `unsloth/Z-Image-Turbo-GGUF` — `z-image-turbo`; LoRA (`adapter:`) и обычная TI2V-5B — нет. Сделано: `hf.bases`
  (`BASES`: quantized, finetune; без учёта регистра при сравнении), у строки поиска — `family` рядом с прежним
  `picture` (его окно ведёт к карточке набора — до 47.7 окно то же), `drawn` — и у узнанной по семейству. `bases`
  наборов: sdxs — `IDKiro/sdxs-512-0.9` (у `concedo/…` тегов нет), FLUX.2-klein-4B и Z-Image-Turbo — свои, видео
  Turbo — `quanhaol/Wan2.2-TI2V-5B-Turbo` (база `hum-ma/…`; обычная `Wan-AI/Wan2.2-TI2V-5B` — не его). Тест —
  `test_a_found_picture_model_is_known_by_its_family`.
- 47.3 Общие файлы. Файл — по репозиторию, пути и sha256. Новая установка сначала ищет его среди файлов установок
  (`model_installs.files`) и берёт на месте; нет — качает в `pictures/_shared`. Удаление и отмена удаляют общий файл,
  только если его не называет ни одна другая установка (кроме отменённых и удалённых): счёт — по `model_installs`, под
  замком установщика, под которым новая установка выбирает свои файлы. Четыре нынешних набора — поиском в
  установленных или переносом в `_shared`: по выбору пользователя. Файл: `hub/model_install.py`. Тест: две установки
  делят кодировщик; удаление первой его оставляет, второй — удаляет.
  ✓ Сделано (выбор пользователя 2026-11-15 — поиск: рабочие модели, их `config.yaml` и файлы не трогаются).
  `_share` — у кодировщика и VAE новой установки `at`: где файл с тем же репозиторием, путём и sha256 держит другая
  установка (в папке набора тоже), иначе `pictures/_shared/<автор>/<репозиторий>/<имя>` (имя занято файлом с другим
  sha256 — папка по его началу); `done` — файл уже на диске. `_dest` знает `at`; `_named` — установки, кроме
  отменённых и удалённых (неудачная держит файлы для «Повторить», добавленная с дисков называет файлы человека).
  `Installer._files` (asyncio.Lock): выбор файлов и запись установки — под ним, удаление (`_throw_away`: отмена,
  «убрать из списка», удаление модели, отмена посреди загрузки) — тоже; `_delete_files(found, kept)` не трогает
  названные другими, пустые папки общего файла уходят с ним до `pictures`. Место на диске — только под то, что
  качается. Кодировщик в «найденных на дисках» — настоящая модель для разговора (Qwen3-4B и т. п.): добавить её можно,
  счёт установок не даст удалить её файл. Тест — `test_a_picture_familys_encoder_and_vae_are_one_copy_for_its_models`
  (и установка до 47.3, с файлами в папке набора).
- 47.4 Поместится ли — по размерам, правилами `auto_fit` и запасами этапа 38: «быстро» — модель с запасом на
  вычисления при своём размере картинки входит в видеопамять (кодировщик и VAE могут ждать в ОЗУ); «медленнее» —
  модель в ОЗУ, на видеокарту частями; «не поместится» — все части не входят и в ОЗУ. Запас растёт с числом точек;
  пока не измерен — 2 ГБ sd.cpp на размер семейства, число из 47.9 его заменит. Файл: `hub/model_install.py`. Тест:
  Qwen-Image-2512 Q4_K_M (13,3 + 4,7 + 0,3 ГБ) на 16 ГБ — «медленнее», а не «не поместится».
- 47.5 Хаб: квантования найденной. `GET /v1/install/pictures/repo/{a}/{b}` — варианты с итогом вместе с недостающими
  частями, вердиктом 47.4 и рекомендуемым; что докачается, а что уже есть (47.3). Файлы: `hub/model_install.py`,
  `hub/api/install.py`. Тест — на подставном Hugging Face.
- 47.4–47.5 ✓ Одним шагом: вердикт без ответа хаба проверялся бы только через новое имя (Правило 3). Сделано:
  `picture_fit(model, parts, space, side, own)` — «gpu»: модель с запасом (`PICTURE_COMPUTE_GIB` 2, растёт с числом
  точек `(side/own)²`) входит в видеопамять за вычетом `SD_MARGIN_GIB` 0,5, а кодировщик и VAE — на карту с их
  запасом (`PARTS_COMPUTE_GIB` 3) или в ОЗУ; «split» — модель в ОЗУ, все части входят в ОЗУ; «cpu» — без карты; «no» —
  и ОЗУ мало; слова — `VERDICTS`. По этим правилам кодировщик места модели на карте не занимает: Qwen-Image-2512
  Q4_K_M на 16 ГБ (12,4 + 2 против 14,5 ГиБ) — на самой границе «быстро», Q5_K_M — «медленнее»; границу покажет 47.9.
  `picture_family` — набор по своему репозиторию или по `bases` (им же теперь пользуется поиск). `picture_details` —
  варианты (`hf.variants`) с `with_parts`, `coming` (без частей, что уже на диске: `_share` 47.3), `bits`, `quality`;
  рекомендуемый — самый большой «gpu» не крупнее `MAX_BITS` (без бит — не 16-битный), нет такого — самый маленький
  не «no»; `parts` с `have`; `engine` — придёт ли движок. Неизвестное семейство — 404 словами. Тест —
  `test_a_found_picture_models_variants_judged_with_the_parts_it_runs_with`.
- 47.6 Хаб: установка найденной. `POST /v1/install/pictures` `{id, repo, quant}` — главный файл набора заменён
  выбранным, дальше прежний путь (движок, блок, пробная картинка); «уже установлена» — по набору, репозиторию и
  квантованию; имя, id модели, лицензия — найденной. Файлы: `hub/model_install.py`, `hub/api/install.py`. Тест —
  сквозной в `tests/test_together.py`: найденная Z-Image берёт кодировщик набора, не скачивая его.
  ✓ Сделано: `_found_main` — вариант найденной (его семейство — набор из `id`, иначе 422 словами; нет варианта в одном
  файле — 404: sd-server берёт по файлу на часть, варианты из нескольких файлов и в 47.5 не показываются) в роли
  главного файла набора; кодировщик и VAE — через `_share` (47.3). Папка — `pictures/<автор>/<репозиторий>`, id —
  `id_base` (`draw-more-q4_0`), имя — «<модель> <квантование>», в `plan` — `found`: карточка набора в «Рисовать» и
  её установка в окне (`_job_for_set`, `picture_catalog`) найденную за себя не берут. Тест —
  `test_a_found_picture_model_installs_with_its_familys_parts_and_draws` (на старом коде: «эта модель уже
  установлена — «Draw»»).
- 47.7 Окно: у найденной — «AFO ставит её сам: ≈ 9,9 ГБ с кодировщиком — поместится в видеопамять»; щелчок — лист
  квантований, что докачается, «Установить». Файлы: `app/ui/install_view.py`, его QML, `app/hub_client.py`. Тест —
  `tests/test_ui.py` без экрана.
  - 47.7а ✓ Хаб: у найденной узнанного семейства в поиске — `fit` {gb, quant, verdict, words, parts}: модель по числу
    весов в `FIT_QUANT` вместе с кодировщиком и VAE семейства, вердикт `picture_fit` (`_picture_fits`: части — по
    одному запросу на семейство, в кэше ответов Hugging Face; не перечислились — оценки нет). Тест —
    `test_a_found_picture_model_says_what_it_needs_here`.
  - 47.7б ✓ Окно: строка найденной узнанного семейства — «AFO ставит её сам: ≈ 6,6 ГБ с кодировщиком и VAE —
    помещается в видеопамять — быстро» цветом вердикта (`picture_fit_of`; без оценки — «щелчок покажет её
    варианты»); щелчок (`openFound`) — тот же лист репозитория, но из `install_picture_repo` (47.5): в заметках —
    «семейство «…»», «докачаются кодировщик и VAE — N ГБ» или «уже есть», «и программа для рисования»; варианты —
    `variant_rows` (у `picture_details` теперь и `recommended` у каждого); «Установить» — `install_pictures_start`
    `{id: семейство, repo, quant}`. QML не менялся. Тест — `test_a_found_picture_model_installed_from_the_search`.
- 47.8 Семейства каталога (без карточек): Qwen-Image 2.1 и 2.1-Turbo (Qwen3-VL-8B, свой VAE; Turbo — `--sigmas
  qwen-image-2.1-turbo --steps 8 --cfg-scale 1`), FLUX.3 klein (Qwen3-VL-4B, VAE FLUX.2, 16 шагов), Qwen-Image и 2512
  (Qwen2.5-VL-7B и VAE: `Comfy-Org/Qwen-Image_ComfyUI`, откуда его советует sd.cpp, Hugging Face не отдаёт — найти
  другой), FLUX.1 dev и schnell (clip_l, t5xxl, ae), Z-Image base, FLUX.2-klein-9B и base. Флаги — из документации
  sd.cpp той же сборки. Тест: у каждого — роли, которые знает sd-server, и разные имена файлов.
  ✓ Сделано: 11 семейств с `"card": false` (`picture_catalog` их не показывает, поиск и установка — знают):
  `qwen-image-2.1` и `-turbo` (Qwen3-VL-8B, VAE 2.1; Turbo — главный файл unsloth: у leejet его нет), `flux3-image-klein`
  и `-base` (Qwen3-VL-4B, VAE FLUX.2 — общий с `flux2-klein-4b`), `qwen-image` (база — и Qwen-Image, и 2512;
  Qwen2.5-VL-7B; VAE — `Comfy-Org/Qwen-Image`: `…_ComfyUI` переименован, Hugging Face отвечает 307), `flux1-dev` и
  `flux1-schnell` (clip_l, t5xxl Q8_0 city96, ae — общий с `z-image-turbo`), `z-image` (Qwen3-4B-Instruct-2507 и ae —
  общие с Turbo), `flux2-klein-9b`, `flux2-klein-base-4b`, `flux2-klein-base-9b` (Qwen3-8B или Qwen3-4B, VAE FLUX.2).
  Шаги у каждого — явно: окно шлёт `steps` из флагов, без `--steps` было бы 4 (у sd.cpp по умолчанию 20). Лицензии —
  исходных моделей: `qwen-research` у Qwen-Image 2.1, некоммерческие у FLUX.1-dev и FLUX.2-klein-9B/base-9B,
  `flux-kommunity-license` у FLUX.3, Apache-2.0 у остальных. Все файлы есть на Hugging Face с sha256 (проверено
  2026-11-15: от 5,3 ГБ у klein-base-4B до 18,0 у Qwen-Image). Тест — `test_the_catalogs_picture_families`: девять из
  десяти строк поиска пользователя узнаются, AtomicChat (кодировщик) — нет.
- 47.9 Живая проверка на RTX 5080 — по слову пользователя и после `nvidia-smi`: картинка каждого нового семейства; по
  журналу sd-server (`compute buffer size … peak`) — запас на вычисления при 512², 1024², 1536² для 47.4. Заодно:
  берёт ли sd-server через `/sdapi` `--sigmas` из командной строки (Turbo 2.1), читает ли веса unsloth и city96, и
  где на самом деле граница «быстро» у Qwen-Image-2512 Q4_K_M на 16 ГБ.
- 47.9 ✓ Сделано 2026-11-15 на стенде (свой хаб на 8798, свой llama-swap на 8799, модели — в `D:\AFO-stand47`, движок —
  с GitHub, как на новом компьютере). Через поиск, как кнопкой окна, поставлены Qwen-Image 2.1 Turbo Q4_K_M (unsloth),
  FLUX.3 klein Q4_K (leejet), Qwen-Image-2512 Q4_K_M (unsloth). Каждая нарисовала 512², 1024², 1536² (seed 47), надпись
  на табличке везде верна. Время и пик видеопамяти: Turbo — 8,4 с (с загрузкой) / 6,2 / 15,9, все части на карте
  (8,9 ГБ весов), пик 15,6 ГБ; klein — 5,0 / 7,0 / 21,2 с, на карте (5,9 ГБ), пик 7,3 / 9,8 / 14,1 ГБ; 2512 — 17,3 /
  36,7 / 124 с: auto-fit положил все веса в ОЗУ (модель 12 683 МиБ + запас 2 048 > бюджета 14 473), карта считает
  кусками. `--sigmas` работает: `/sdapi/v1/txt2img` начинает с параметров командной строки (`routes_sdapi.cpp`:
  `gen_params = *default_gen_params`), запрос меняет только шаги и cfg; `capabilities` живого sd-server — 9 sigmas
  Turbo. Веса unsloth читаются; city96 (FLUX.1) не качались — не проверены. Найдено и исправлено:
  1. Hugging Face переименовал `Comfy-Org/flux2-klein-4B` в `Comfy-Org/Flux-2-Klein-4B` и отвечает на старое имя 307;
     запросы хаба к API по переадресации не шли — не ставились ни FLUX.3 klein, ни старый набор FLUX.2 klein 4B.
     `hf._get` идёт по ней (httpx оставляет токен только на хосте Hugging Face); имя в каталоге прежнее — по нему
     узнаются общие файлы. Тест — `test_a_picture_set_whose_repository_hugging_face_renamed_installs`.
  2. У найденной без лицензии на странице (FLUX.3 klein от leejet) окно вариантов показывает лицензию семейства, как
     уже делала установка.
  3. Установки, вставшие в очередь до того, как первая вписала движок в конфиг, несли его архивы, и следующая
     распаковывала их поверх папки, из которой работал sd-server другой модели: Windows не дала (`ggml-base.dll`:
     Permission denied), 2512 не встала. Движок, который конфиг уже называет, больше не распаковывается; скачан он
     один раз — архивы лежат в общей `engines/downloads`. Тест —
     `test_a_picture_engine_the_config_names_is_not_unpacked_again` («Повторить» при занятых файлах движка).
  4. Оценка 47.4. Auto-fit (`backend_fit.cpp`, `compute_plan`) ставит модель на карту, если рядом остаются запас 2 ГиБ —
     один на все части, они считают по очереди — и самый крупный тензор кодировщика (staging, у Qwen ≈ 0,5 ГиБ). Не
     встала модель — не встаёт ничего: кодировщику на карте нужно место под её куски. Раскладка — при запуске, до
     размера картинки; вычисления потом режутся под остаток: размер меняет время, а не места. Было: запас рос с
     `(side/own)²`, без staging — 2512 Q4_K_M «быстро». Стало: `picture_fit(model, parts, space)`,
     `PICTURE_STAGING_GIB` 0,5, `PARTS_COMPUTE_GIB` убран; 2512 Q4_K_M — «медленнее», рекомендован Q4_K_S (11,5 ГиБ).
     Строка поиска — оценка типичного 4-битного варианта (`FIT_BITS`): у 2512 там «быстро», точный вердикт по
     квантованиям — в списке вариантов.
  Флаги каталога взяты из документации sd.cpp; в его рецептах (`examples/server/recipes`) cfg у четырёх иной:
  Qwen-Image 2.1 — 1 против 6, Qwen-Image — 4 против 2,5, FLUX.3 klein base — 4 против 3,5, Z-Image — 4 против 5.
  2512 с 2,5 рисует хорошо — оставлено.
- Риски: веса city96 и unsloth документация sd.cpp называет рабочими — подтвердит только картинка; дообучению
  (`finetune:`) могут быть нужны другие шаги, чем базовой, — покажет пробная картинка; квантование дообучения (его
  база — не модель семейства) не узнаётся — позже, одним запросом к Hugging Face; общий файл держит sd-server другой
  модели — удаляется после `_withdraw`, с повторами, как сейчас.

### Этап 48. Видео с Hugging Face и «Студия»

Найдено (разведка 2026-11-15). Видео в AFO — один набор, Wan2.2-TI2V-5B-Turbo, и всё вокруг подогнано под него:
размеры 832×480 и 1280×704, 24 к/с, кадров 4k+1 (`common/picture_sizes.py`); пороги «видео здесь / медленно / в
облаке» — замеры этой модели (`common/hardware.py`: `VIDEO_GIB`, `TRY_VIDEO_GIB`, `VIDEO_RAM_GIB`), а не размер модели;
проба — 480×272, 9 кадров (`visual.trial_video`). `Visual._run_video` шлёт `vid_gen` через `/upstream/<id>/sdcpp/v1` с
`sample_params` из флагов блока, остальное sd-server берёт из командной строки (как `/sdapi`, 47.9). `sd_block` пишет
роль файла флагом: `high-noise-diffusion-model`, `clip_vision`, `embeddings-connectors`, `audio-vae` лягут без правок.
- Поиск «Видео» — только тег `text-to-video` (`hf.TASKS`): Wan2.2-I2V-A14B (1,1 млн загрузок), Wan2.1-I2V и FLF2V не
  видны.
- В одном репозитории — несколько моделей: unsloth/LTX-2.3 — dev и distilled (папки), unsloth/MiniMax-H3 — fl2va,
  ref2va и кодировщик, QuantStack Wan2.2 A14B — пары HighNoise и LowNoise. `hf.variants` (`by_quant`) оставляет по
  файлу на квантование и молча выбрасывает остальные.
- У семейства свой ролик (рецепты sd.cpp, `examples/server/recipes`): Wan 16 к/с, TI2V-5B, LTX и MiniMax — 24 (MiniMax —
  только 24); кадров у Wan и Hunyuan 4k+1, у LTX 8k+1; размеры — от 832×480 до 1344×768.
- Режимы sd-server по HTTP (`common.cpp` 2407–2418): `init_image`, `end_image`, `control_frames`, `ref_images`,
  `ref_videos`, `ref_audios`. Из кадров sd.cpp сам готовит только контуры (Canny, `docs/image_preprocessing.md`) —
  глубины и скелета нет. Wan-Animate и Wan2.2-Fun-Control в sd.cpp не нашлись.
- Звук: LTX-2.3/2.5 и MiniMax-H3 снимают со звуком (`--audio-vae`), AFO просит WebP — звук теряется. Плеера со звуком
  в окне нет: AFO ставит PySide6-Essentials, QtMultimedia — в PySide6-Addons.
- Размеры (Q4): TI2V-5B 3,4 ГБ; Wan2.1 1.3B — 1,0; Wan2.2 A14B — 9,7 + 9,7; LTX-2.3 — 14,3 + Gemma-3-12B
  (`unsloth/gemma-3-12b-it-qat-GGUF`) + коннекторы 2,3; LTX-2.5 — 13,6 + Gemma-4-12B (у unsloth только bf16, 26,3 ГБ;
  GGUF — чужой, `elix3r/gemma4-12b-with-proj-ltx-2.5-GGUF`); MiniMax-H3 — 11,4 + кодировщик 18,2 + VAE 5,2;
  HunyuanVideo 1.5 — `jayn7/…`, T2V и I2V, 480p и 720p — отдельные репозитории.
- Окно: картинки и видео — в окошке «Нарисовать» поверх чата (`VisualSheet.qml`, до 760 точек): модель не выбрать
  (только «Быстрее ↔ Качественнее»), мест под кадры нет, очереди нет, видео — WebP без перемотки, последние — значки.

Решения пользователя (2026-11-15): «Студия» — свой экран, четвёртый режим боковой панели рядом с «Чаты», «Проекты»,
«Агент»: слева настройки (модель, режим, кадры), в центре холст или плеер, внизу очередь и галерея. Семейства — Wan,
LTX-2.3/2.5, HunyuanVideo 1.5, MiniMax-H3. Сначала без звука. Режимы — по тексту, по картинке, по первому и последнему
кадру; по видео (VACE по контурам), по образцам и по звуку (S2V) — этап 49.

- 48.1 Поиск «Видео» — оба тега, `text-to-video` и `image-to-video`: два запроса, найденное слито по имени, порядок —
  как просили. Файлы: `hub/hf.py`, `hub/model_install.py`. Тест — подставной Hugging Face: модель только с
  `image-to-video` находится. ✓ Сделано: `TASKS["video"]` — два тега; `hf.search` спрашивает по запросу на тег
  одновременно (`asyncio.gather`), сливает по имени и сортирует по полю Hugging Face (`SORTS`; для слияния оно просится
  в `expand[]`). `hub/model_install.py` менять не пришлось. Тест —
  `test_the_video_search_finds_models_by_text_and_by_picture`.
- 48.2 Модель внутри репозитория. Вариант — по модели: папка и имя без квантования (dev и distilled, fl2va и ref2va);
  кодировщик в репозитории модели — не её вариант; пара HighNoise и LowNoise одного квантования — один вариант, файлы
  с ролями `diffusion-model` и `high-noise-diffusion-model`. У семейства — каким файлам репозитория оно соответствует.
  Файлы: `hub/hf.py`, `hub/model_install.py`. Тест — подставной репозиторий «две модели и кодировщик» и пара.
  Разделён (Правило 2): 48.2а — хаб, 48.2б — окно ставит вариант его семейства.
  - 48.2а ✓ `hf.model_of` — путь без квантования и слова половины (`NOISE`: «HighNoise», «_high_noise_»);
    `hf.picture_variants(files, has, lacks)` — вариант одной модели одного квантования: файл (`diffusion-model`) или
    пара (низкая — модель, высокая — `high-noise-diffusion-model`; половина без пары не предлагается), разбитые на
    части — нет; осталось несколько моделей — в `quant` и имя модели. `PICTURE_MAIN` знает вторую половину. У
    семейства каталога — `names` (`has`, `lacks`); `picture_families` — все семейства репозитория (свой главный
    репозиторий или база), `picture_family` — первое; `family_variants`. `picture_details` — варианты каждого
    семейства с его частями (`family`, `name`, `files`; бит на вес — у половины), `families`; рекомендуемый — сам
    вариант, не квантование. `_found_main` — файлы варианта списком. Тест —
    `test_a_found_video_model_among_the_others_of_its_repository`.
  - 48.2б ✓ Окно: `variant_key` — квантование, у варианта семейства — с семейством; строка варианта — `key`,
    `variant`, `family`, подпись «LTX-2.3 distilled · Q4_K_M», когда семейств два; «Установить» (`install(key)`) ставит
    вариант как его семейства; загрузка видна на своём варианте (`_job_for` — по `plan.set`). Файлы:
    `app/ui/install_view.py`, `app/ui/qml/InstallSheet.qml`. Тест —
    `test_a_found_repository_of_two_families_in_the_window`.
- 48.3 Свой ролик у семейства: в каталоге `video` — к/с, шаг кадров (4 или 8), размеры обычный и HD; `Visual.video` и
  проба берут их вместо общих TI2V-5B. Файлы: `common/picture_sizes.py`, `hub/visual.py`, `hub/model_catalog.json`.
  Тест: у LTX кадров 8k+1, у Wan2.1 — 16 к/с. ✓ Сделано: у семейства в каталоге — `clip` (`fps`, `step`, `grid`,
  `sizes`, `hd`), чего нет — TI2V-5B (`picture_sizes.CLIP`, `clip_of`); установка кладёт его в план, `installed` отдаёт
  его у видеомодели (поставленная раньше — TI2V-5B). `video_size(shape, hd, clip)`, `frames_for(seconds, fps, step)`,
  `trial_size(clip)` — проба 480×272 до сетки семейства (у сетки 32 — 480×288), к/с семейства, 9 кадров (и 4k+1, и
  8k+1). Строка модели в окне — по её `clip` (`app/ui/visual_view.py`). Каталог наполнит 48.6. Тест —
  `test_a_video_familys_own_clip` и проба пары в `test_a_found_video_model_among_the_others_of_its_repository`.
- 48.4 Память видео — по размерам, правилами auto-fit sd.cpp (47.9), с парой экспертов (как sd.cpp держит вторую
  половину — по исходнику). Пороги `pictures_for` — для своего набора, найденные — по размерам. Файл:
  `hub/model_install.py`. ✓ Сделано. По исходнику (`backend_fit.cpp` `classify_tensor`): auto-fit считает моделью
  только `model.diffusion_model.`, вторая половина грузится как `model.high_noise_diffusion_model.`
  (`diffusion_engine.cpp` 700) в тот же модуль diffusion и в план не входит; у модуля — вытеснение весов
  (`device_residency_manager.h`: `evict_compute_backend_params`) — на карте половина, которая считает. `variant_fit`:
  у пары на карте — большая половина, вторая ждёт в ОЗУ с частями; окно вариантов судит так. Найденное видео ставится
  по размерам: отказ — только «не поместится» (`InstallError`), пороги TI2V-5B (`picture_verdict`) — только для своего
  набора. Подтвердит живая проверка 48.8 (Wan2.2 A14B на 16 ГБ). Тест — `test_a_found_video_model_judged_by_its_sizes`.
- 48.5 Режимы в хабе: видео по картинке и по двум кадрам — источник как у картинок (`from_job`, `from_blob`,
  `from_png`) и последний кадр, в `vid_gen` — `init_image` и `end_image`; у семейства — какие режимы оно умеет (по
  рецептам); модель «только по картинке» (Wan2.2-I2V-A14B, Wan2.1-I2V) без кадра не предлагается, её проба — с кадром.
  Файлы: `hub/visual.py`, `hub/api/visual.py`, `hub/model_install.py`. ✓ Сделано: `POST /v1/visual/videos` —
  `from_job`/`from_blob`/`from_png` (первый кадр, как у «По картинке») и `last_job`/`last_blob`/`last_png`
  (последний); оба — PNG рядом с заданием (`source`, новый `last_frame`, миграция 053); форма ролика — по первому
  кадру (`picture_sizes.shape_of`); в `vid_gen` — `init_image` и `end_image` (base64, движок сам обрежет). У семейства
  каталога — `modes` (`text`, `picture`, `frames`), установка кладёт их в план, `installed` отдаёт (поставленная
  раньше — только `text`); без модели в запросе — первая, что так снимает; не умеет — отказ словами (`MODE_WORDS`);
  последний кадр без первого — отказ. Проба модели только по картинке — с кадром AFO (`visual.trial_frame`: небо над
  снегом, PNG размера пробы). Тест — `test_a_video_by_a_picture_and_by_two_frames`, проба — в
  `test_a_found_video_model_among_the_others_of_its_repository`.
- 48.6 Семейства в каталог (как 47.8: `card: false`, флаги — по рецептам sd.cpp, sha256 у всех файлов): Wan2.1 T2V 1.3B
  и 14B, I2V 480p и 720p (`clip_vision`), FLF2V 720p; Wan2.2 TI2V-5B (обычная), T2V A14B, I2V A14B; LTX-2.3 и 2.5 — dev
  и distilled; HunyuanVideo 1.5 T2V и I2V; MiniMax-H3 fl2va — без `--audio-vae`. Общие части: umt5, VAE Wan2.1,
  clip_vision_h. Тест — `test_the_catalogs_video_families`. ✓ Сделано (скрипт `videos48.py` сессии): 15 семейств,
  у Turbo — `modes` (TI2V снимает и по картинке). Части: umt5 Q4_K_M (city96, общий с Turbo), VAE Wan2.1 и
  `clip_vision_h` (Comfy-Org/Wan_2.1), VAE Wan2.2 (общий с Turbo); LTX-2.3 — Gemma-3-12B qat UD-Q4_K_XL (unsloth),
  коннекторы и видео-VAE своей модели (dev или distilled); LTX-2.5 — Gemma-4-12B с проекцией Q4_K_M (elix3r), видео-VAE
  unsloth; HunyuanVideo 1.5 — Qwen2.5-VL-7B Q4_K_M (общий с Qwen-Image), byT5 и VAE (Comfy-Org/HunyuanVideo_1.5);
  MiniMax-H3 — кодировщик и VAE из своего репозитория. Флаги — рецепты sd.cpp (у A14B — `--high-noise-cfg-scale`,
  `--high-noise-sampling-method`, `--moe-boundary`; `--high-noise-flow-shift` в командной строке нет); шаги — у всех
  явно (MiniMax — 20). `names`: LTX — `dev` / `distilled` (distilled-1.1 — вариант distilled), Hunyuan — `t2v` / `i2v`
  без `distilled` (cfg-distilled — другие флаги), MiniMax — `fl2va` (ref2va — этап 49). Сетки: у LTX 32 (768×512,
  1216×704), у остальных 16. Лицензии — карточек исходных моделей: Apache-2.0 у Wan,
  `ltx-2-community-license-agreement`, `ltx-2.x-…`, `tencent-hunyuan-community`,
  `minimax-h3-community-license-agreement`. Проверено на Hugging Face
  (`verify48.py`): все файлы есть с sha256, главный файл каждого семейства — среди его вариантов (`family_variants`), у
  MiniMax кодировщик — не вариант; объёмы с частями — от 4,9 ГБ (Wan2.1 1.3B) до 34,8 (MiniMax-H3). В тесте 47.8 —
  правила 48.2: семейства одной базы различаются `names`, у пары — два главных файла; обычная TI2V-5B — своё
  семейство, не Turbo.
- 48.7 «Студия», частями (Правило 2); тесты — настоящий QML без экрана, как `tests/test_ui_bounds.py`:
  - 48.7а Экран: режим «Студия» в боковой панели, три зоны; «Нарисовать» в поле ввода чата открывает Студию с текстом;
    окошко `VisualSheet` уходит. Файлы: `app/ui/qml/StudioView.qml` (новый), `app/ui/qml/Main.qml`,
    `app/ui/qml/Sidebar.qml`, `app/ui/controller.py`. ✓ Сделано: `MODES` — и `studio`; вкладка «Студия» (Ctrl+4) — на
    узкой боковой панели (меньше 340 точек) подпись у выбранной, у остальных значок и подсказка с именем;
    `StudioView`: слева «Что сделать» (описание, картинка или видео, форма, длина, «Быстрее ↔ Качественнее», «По
    картинке…», кнопка, модель), в центре ход и холст, под ним действия (переносятся), внизу «Последние» лентой;
    `Visual.load()` — когда экран показан. `openUi("draw")` (фишка «Нарисовать» в поле чата, картинка чата) — в Студию;
    заголовок окна — «Студия». Имена элементов прежние (`visualPrompt`, `visualDraw`…). `VisualSheet.qml` удалён, тест
    длинного заголовка листа — на `budgetsSheet`. Тест — `test_drawing_a_picture_in_the_window` (переход в Студию,
    описание из фишки), снимок без экрана — скрипт `shot48.py` сессии.
  - 48.7б Настройки: модель (установленные картинки и видео; «Авто» — нынешнее «Быстрее ↔ Качественнее»), режим и
    места под кадры, форма, длина, HD. Файлы: `app/ui/visual_view.py`, `StudioView.qml`. ✓ Сделано: `modelChoices`
    («Авто» и установленные этого вида; у видео в пояснении — как она снимает), `setModel`, фишка «Модель: …» с
    меню; выбранная модель рисует сама (у картинки — и по образцу, если умеет), «Быстрее ↔ Качественнее» у картинок —
    только при «Авто»; смена картинка ↔ видео — снова «Авто». У видео `videoModes` — как снимает выбранная (при «Авто» —
    любая из установленных), переключатель «Описание | Кадр | Два кадра» (короткие слова: колонка узкая), неумеющая —
    к ближнему (два кадра → кадр); при «Авто» снимает первая, что умеет. Первый кадр — тот же образец «По картинке»
    («Первый кадр…»; выбран при «Описании» — видео по нему), без «насколько менять»; последний — `chooseLast`,
    `clearLast` (`image://pictures/last/…`). Без первого кадра «Снять видео» не идёт — «Выберите первый кадр». Тест —
    `test_the_studio_chooses_its_model_and_films_by_two_frames`.
  - 48.7в Очередь и галерея: задания с ходом и отменой; картинки и видео, по щелчку — на холст. ✓ Сделано:
    «Нарисовать» / «Снять видео» во время чужого задания (кнопка «В очередь», Enter) ставит новое в очередь хаба,
    холст остаётся за первым (`_send`); `queue` — задания в очереди и в работе, по порядку хаба (`_keep`: новое —
    первым, известное — на своём месте), у каждого ход (`visual.progress` — по каждому, не только показанному), ✕ —
    `cancelJob`; лента карточек над «Последними». Галерея — 30 последних (`RECENT`), «Всё | Картинки | Видео»
    (`setGallery`), у видео — значок; надпись на пустом холсте — по виду показанного задания (`shownVideo`). Тест —
    `test_the_studios_queue_and_gallery`.
  - 48.7г Плеер видео без звука: кадры WebP с паузой и перемоткой. ✓ Сделано: под холстом — «Пауза»/«Дальше», ползунок
    кадра и время «0:02 / 0:03» по к/с задания (`videoFps`). Qt читает WebP и GIF только вперёд: перемотка — по
    кадрам, что хранит `AnimatedImage` (`cache`), а хранить можно короткий ролик — до 200 МБ кадров
    (`SEEKABLE_BYTES`: 2 с HD, не 4 с); длиннее — ползунок не двигается, пауза и время есть. Тест —
    `test_the_studios_video_player` (GIF из трёх кадров собран вручную: Qt не пишет анимацию, Pillow нет).
  - 48.7д Найденные видео — в поиске и окне вариантов, как 47.7 (`app/ui/install_view.py`, `InstallSheet.qml`).
    ✓ Сделано: путь 47.7 общий (строка поиска с оценкой, окно вариантов, «Установить» — семейству варианта, 48.2б); хаб
    отдаёт `modes` у репозитория и у варианта, окно пишет «видео: по картинке · по двум кадрам», вариант-пара — «две
    половины — на карте по одной» (`VIDEO_MODES` — из `visual_view`). `InstallSheet.qml` менять не пришлось. Тест —
    `test_a_found_video_model_in_the_window`, `modes` хаба — в
    `test_a_found_video_model_among_the_others_of_its_repository`.
- Ревью этапа 48 (2026-11-15, только чтение, 16 неотправленных коммитов): 11 находок и «неудобно». До 48.8, по слову
  пользователя, — 1, 2, 6, 7, 8 и ход видео; на каждую сначала тест, который падает на нынешнем коде (Правило 3): не
  падает — находка неверна, не чинится. Решения пользователя: предел видео — «нет хода 15 мин» (число поправит 48.8),
  у модели без шага — 3 ч на всё и прошедшее время в окне; ✕ во время видео — по-прежнему выгрузка модели; замок карты —
  свой модуль, не `Visual`.
  - Р1 Половины с одним именем в разных папках (`HighNoise/m-Q4_K_M.gguf` и `LowNoise/m-Q4_K_M.gguf`; dev и distilled
    одного репозитория) ложились в один файл: `_dest` — по имени, папка одна на репозиторий, файл того же размера —
    «скачан» без sha256. Файл найденной модели — с пометкой `tree`: лежит по своему пути в репозитории внутри папки
    установки; прежние установки — как были; путь с `..` или абсолютный — по имени. Файл: `hub/model_install.py`. ✓
    Сделано: `_found_main` ставит `tree`, `_delete_files` убирает и опустевшие папки репозитория. Тест —
    `test_two_halves_of_one_name_in_two_folders_are_two_files`.
  - Р7 «Продолжить» оборванной загрузки отказывал «не хватает места»: нужно было место под весь недокачанный файл, а
    его `.part` уже занял его (`hf._pieces`: `truncate`). Нужное — без байтов `.part` на диске. Файл:
    `hub/model_install.py`. ✓ Сделано: `_left`; проверки файлов в `_download` — в потоке. Тест (настоящий диск: NTFS
    занимает место при `truncate`) — `test_a_paused_download_goes_on_where_its_part_already_took_the_room`.
  - Р2 Проба не держала карту: `_card` ждал один раз, между ним и пробой задание Студии и чат успевали взять карту. Замок
    карты — `hub/gpu_card.py` (после 48.8 — один хозяин карты, 48.9): кто держит и держит ли от чатов. Проба берёт его
    там же, где проверяет подбор и чат, — без `await` между проверкой и взятием, щели нет; держит до конца пробы;
    работник Студии — на каждое задание. Взаимного ожидания с чатом нет: установщик ждёт чат, только пока не держит
    карту, чат ждёт карту, только пока её держат. Проба чат-модели держит карту от Студии, но не от чатов: её запрос
    идёт через тот же `gpu_gate` и ждал бы сам себя. Разделён: 2а — Студия и проба (`hub/gpu_card.py`,
    `hub/model_install.py`, `hub/visual.py`, проводка в `hub/server.py`), 2б — чат ждёт пробу картинки или видео со
    своими словами (`hub/gateway/openai_compat.py`). ✓ 2а: `GpuCard` (`try_take`, `take`, `give`, `free`, `gate`) —
    один на хаб (`app.state.card`); `Installer._card` — `tuning() or chat_busy() or not card.try_take(TRIAL)`, отдаёт в
    `finally` `_run`; `installer.drawing` ушёл; работник `Visual` берёт карту (`STUDIO`, видео — и от чатов) до чтения
    задания заново (✕, пока ждало) и отдаёт по его концу, видео — как только движок встал. Тест —
    `test_an_installs_trial_video_holds_the_card_from_the_studio` (видео Студии ждёт, пока пишется конфиг пробы и пока
    она снимает). ✓ 2б: проба модели картинок и видео берёт карту и от чатов (`_card(chats=…)`); `GpuCard.words` — кто
    держит, словами, провайдер llama-swap — `gate_words`. Тесты —
    `test_a_chat_waits_for_an_installs_trial_video_and_the_trial_for_a_chat_never_both` (ответ чата, потом проба, потом
    следующий чат — с «пробный запуск») и `test_a_chat_models_trial_does_not_wait_for_itself` (за 20 с).
  - Ход видео: в `vid_gen` — `preview: proj` (шаг sd-server отдаёт только в `preview` опроса, `async_jobs.cpp` 249;
    проекция латентов в цвет, без VAE); шаг — в `visual.progress`, у пары — сквозной через два прохода (`pass`); у модели
    без проекции (HunyuanVideo 1.5: 32 канала латентов, `diffusion_engine.cpp` 2052–2120) — прошедшее время. Окно:
    «снимаю: шаг N из M» или «снимаю: 12:34». Файлы: `hub/visual.py`, `app/ui/visual_view.py`. ✓ Сделано: `_Steps`
    (проходы `pass`, всего — `--steps` и `--high-noise-steps`: `high_steps` в `installed`), `_said` — шаг или прошедшее
    время (`seconds`, без шага — раз в `VIDEO_CLOCK_S`); окно — `filming`, `clock_text` (холст и карточка очереди).
    Тесты — `test_a_videos_steps_shown_as_it_films`, `test_the_studio_shows_a_videos_steps_or_its_time`.
  - Р6 По пределу времени движку не говорили остановиться: sd-server снимал дальше, следующее видео вставало в его
    очередь. Отмена — `POST …/jobs/<id>/cancel` (только если модель в `/running` llama-swap: `/upstream` загрузил бы её
    ради отмены), «cancelled» ждётся до `CANCEL_WAIT_S`, иначе модель выгружается; карта — после. Предел — «нет хода»
    (`VIDEO_STALL_S`: статус, проход, шаг, место в очереди), у модели без шага — 3 ч на всё; у пробы — так же. Ошибка
    движка — `message` его объекта `{code, message}`. Файл: `hub/visual.py`. ✓ Сделано: `halt` (и у `trial_video`),
    `_engine_error`; `VIDEO_STALL_S` = 15 мин — после первого шага, до него и у модели без шага — `VIDEO_TIMEOUT_S` =
    3 ч от начала. Тесты — `test_a_video_that_stops_moving_is_stopped_in_the_engine` (медленное, но идущее не
    обрывается; вставшее отменено в движке; неотменяемое выгружено; ошибка движка — словами),
    `test_a_trial_video_past_its_time_is_stopped_in_the_engine`.
  - Р8 Половина, удалённая вручную, — ролик «готово» (sd.cpp лишь предупреждает, `diffusion_engine.cpp` 698–702): перед
    `vid_gen` файлы установки на месте и своего размера, нет — «не вышло» со словами. Файлы: `hub/visual.py`,
    `hub/model_install.py`, `hub/server.py`. ✓ Сделано: `Installer.missing` (через `_dest`, в потоке) —
    `Visual.missing`; «Докачать» — не делали. Тест — `test_a_video_whose_half_was_deleted_by_hand_fails_in_words`.
- 48.8 Живая проверка на RTX 5080 — по слову пользователя и после `nvidia-smi`: Wan2.2 TI2V-5B, Wan2.2 I2V A14B (по
  картинке), LTX-2.3 distilled; MiniMax-H3 — по отдельному слову (≈ 35 ГБ). Записать сюда: строку «auto-fit plan»
  журнала sd-server; что обе половины A14B загрузились (журнал sd-server); пик видеопамяти при смене половин; время
  ролика; самый долгий промежуток без шага (загрузка половины, VAE) — для `VIDEO_STALL_S`; проба FLF2V с одним кадром.
  Стенд (2026-11-15): хаб 8798 и свой llama-swap 8799 (пустой конфиг, движок с GitHub), модели — `D:\AFO-stand48`;
  окно и хаб пользователя остановлены на время проверки, его llama-swap выгружен. Стенд целиком (данные хаба,
  движки, конфиг, скрипты stand.py, one.py, film.py, vram.py — nvidia-smi раз в 0,5 с, window.py, stand_stop.py) —
  `D:\AFO-stand48\stand`, как запускать и останавливать — его `README.md`; для перепроверок 48.9, 48.10 и плеера 48.12.
  - Wan2.2 TI2V-5B (QuantStack Q8_0 — рекомендованный: 9,7 ГиБ с частями, «помещается — быстро»): загрузка 10,6 ГБ за
    9 мин, проба 12,4 с. auto-fit plan: CUDA0 free 14985 MiB, budget 14473; DiT 5150 MiB + запас 2048, Conditioner
    (umt5) 3479 + 2048, VAE 1344 + 1024 — всё `params CUDA0`; итого 9977 МБ в видеопамяти, ОЗУ 0. Ролик по умолчанию
    832×480, 49 кадров, 20 шагов: 43,6 с (семплинг 26,3 с, декодирование VAE 13,4 с); шаги по ~1 с, самый долгий
    промежуток без шага — 16,8 с после последнего (VAE и WebP), первый шаг — через 2 с. Видеопамять: 11,6 ГБ с
    загруженной моделью, пик 15,5 ГБ из 16,3. Проба 480×272 выровнена движком до 480×288 («multiple=32»): у TI2V-5B
    сетка 32, в каталоге её нет — проба шлёт размер не по сетке (у Turbo — то же).
    HD (1280×704, 49 кадров, 20 шагов; модель грузилась заново): 166,5 с — семплинг 70,1 с (шаг ~3,5 с), VAE 87,3 с.
    VAE движок резал плитками: целиком не влез («need 24590 MB device / 23566 MB budget, available 14729 / 14473»),
    с временными плитками — 29072 MB, затем «Reducing VAE decode tiles from 1280x704 to 640x352» и «retrying with
    spatial+temporal tiling» (`backend_fit.cpp` 526–530) — так и декодировал. Первый шаг — через 8,3 с (загрузка),
    самый долгий промежуток без шага — 95,2 с после последнего (VAE плитками). Видеопамять: пик 12,6 ГБ из 16,3 —
    ниже, чем у 832×480 (плитки меньше целого декодирования).
  - Wan2.2 I2V A14B (QuantStack Q6_K — рекомендованный: 26,0 ГиБ с частями, «помещается — быстро»): загрузка 26 ГиБ
    за 10,4 мин (umt5 уже был), проба (480×272, 9 кадров) 56,8 с. Обе половины загрузились — «loading diffusion model
    … LowNoise-Q6_K.gguf» и «loading high noise diffusion model … HighNoise-Q6_K.gguf» — и обе отработали
    («sampling(high noise) completed», «sampling completed»). auto-fit plan: CUDA0 free 14985 MiB, budget 14473; DiT
    11447 MiB + запас 2048 → `params CUDA0`; Conditioner (umt5) 3479 + 2048 и VAE 242 + 1024 → `params cpu` (считают
    на карте): `--backend "diffusion=CUDA0,te=CUDA0,vae=CUDA0" --params-backend "te=cpu,vae=cpu"`; итого 26633 МБ
    (VRAM 22911 — обе половины, на карте по очереди; ОЗУ 3722). Ролик по первому кадру 832×480, 33 кадра (16 к/с),
    с холодной загрузки: 599,7 с — высокая половина 20 шагов за 293,5 с, низкая 20 шагов за 290,7 с, VAE 5,7 с (без
    плиток). Шаг ~14 с; часть весов половины подгружается на каждом шаге (~11 раз по 0,2 с). Первый шаг — через 31,6 с
    (обе половины, umt5 на процессоре, кодирование кадра); до него окно показывало прошедшее время. Смена половин —
    22,2 с между 20-м и 21-м шагом (обычный — 14 с), пик видеопамяти при ней — 15,7 ГБ из 16,3, самый высокий за
    ролик (в остальном ~15,1). Самый долгий промежуток без шага — 31,6 с, до первого. Журнал ролика — последние 100 КБ
    (столько держит llama-swap), строка auto-fit — из журнала пробы.
  - Найдено при 48.8, не чинилось: у пары без `--high-noise-steps` (A14B ставится без него) sd.cpp делает `--steps` в
    каждом проходе — 20 + 20, а хаб считает всего 20 (`installed`: `high_steps` — 0, `_run_video`): окно показывает
    «шаг 20 из 20» на середине ролика, затем «шаг 21 из 40» — ещё ~5 мин.
  - LTX-2.3 distilled (unsloth, `ltx-2.3-22b-distilled-1.1 Q4_0` — у distilled хаб не советует ни один, взят тот же
    квант, что советует у `-dev`: 22,3 ГиБ с частями, «помещается — быстро»): загрузка 22,3 ГиБ за 15 мин (последние
    10% — 0–2 МиБ/с со стороны Hugging Face), проба (480×288, 9 кадров) 29,5 с. auto-fit plan: CUDA0 free 14985 MiB,
    budget 14473; DiT 12127 MiB + 2048, Conditioner (gemma-3-12b) 9286 + 2048, VAE 1384 + 1024 — все `params cpu`,
    считают на карте: `--params-backend "diffusion=cpu,te=cpu,vae=cpu"`; итого 23613 МБ в ОЗУ, 0 в видеопамяти. Ролик
    по тексту 768×512, 49 кадров, 8 шагов, с холодной загрузки: 62,4 с — gemma 10,1 с, чтение DiT 9,9 с, семплинг
    44,0 с (шаг ~4 с), VAE 2,9 с (без плиток). Первый шаг — через 29,5 с, самый долгий промежуток без шага — он же.
    Видеопамять: пик 15,7 ГБ из 16,3. Но ролик был белым — см. ниже; с поправкой: 64,0 с, 49 кадров, 6,4 МБ (лиса
    в снегу), gemma 9,6 с, семплинг 44,0 с, VAE 3,0 с; первый шаг — через 28,5 с; пик 15,7 ГБ.
  - Найдено пользователем на стенде (ролик LTX 960×960 в окне «готово за 104 с» — белый, плеер «0:00 / 0:00»), не
    чинилось в коде: LTX-2.3 снимает белым — и мой замер выше, и проба (её проверка — только «completed»). Каждый кадр
    белый (Y 235), libwebp сливает одинаковые кадры — WebP одна картинка (VP8, 1,5–3 КБ, без ANIM), поэтому и плеер
    «0:00». Латенты чёрные с первого шага (`preview` proj — Y 16), `preview` ни при чём (без него — то же). Причина —
    flash attention в текстовом кодировщике (gemma-3-12b, CUDA MMA): с `--flash-attn off` ролик верный, с
    `--flash-attn auto,te=off` — тоже (у DiT flash attention остаётся, время то же). Стенд — блок LTX в config.yaml
    с этим флагом вручную. В коде: флаг — в `flags` семейств LTX каталога (2.3 и 2.5: у 2.5 кодировщик gemma-4 — не
    проверено); в выпусках LTX ещё не было (122ecf5 — после v0.1.13), установленных у людей нет. И проба, и ролик,
    вернувшие одну картинку вместо видео, — не «готово», а ошибка словами. ✓ Сделано по слову пользователя: флаг — у
    четырёх семейств LTX (`hub/model_catalog.json`); `moving` (`hub/visual.py`) — WebP из кадров, больше одного
    (`ANMF`), иначе `STILL_WORDS` — у `trial_video` и `_run_video`, файл не хранится. Тесты —
    `test_a_family_with_a_gemma_text_encoder_runs_it_without_flash_attention`,
    `test_a_video_that_came_back_as_one_still_picture_fails_in_words` (оба падали на старом коде); `WEBP` тестов —
    теперь анимированный, как у движка, `STILL` — одна картинка. Открыто (слово пользователя, не чинилось): флаг у
    LTX-2.5 (кодировщик gemma-4) вживую не проверен — поставлен по аналогии с 2.3.
  - Ролики 48.8 по файлам стенда (слово пользователя: смотреть кадры, а не только время; `live48/frames_check.py` —
    кадры `ANMF`, яркость и изменение от кадра к кадру по ffmpeg `signalstats`, средний кадр глазами): TI2V-5B 832×480 —
    49 кадров из 49, яркость 161–169, изменение 3,8–30,0; TI2V-5B HD — 49 из 49, 149–154, 14,9–18,6; A14B — 33 из 33,
    152–165, 10,8–33,2; LTX с поправкой — 49 из 49, 99–125, 5,4–16,5. На средних кадрах — лиса в снежном лесу (у
    A14B — сцена первого кадра, лиса вошла в кадр). Пустых и из одного кадра нет.
  - Та же проверка у картинок (слово пользователя) — уже есть с 29.1 и 29.3б: `blank` (`hub/visual.py`) — картинка
    одного цвета (разброс яркости < `FLAT_SPREAD`) у пробы — ошибка установки «картинка вышла пустой, одного цвета…»
    (`trial`; в установщике — «не вышло» с «Повторить»), у картинки по просьбе — ступень ниже, затем ошибка
    (`_run`). Тесты — `test_a_blank_picture_is_told_from_a_real_one`, `test_a_picture_that_does_not_come_out_says_why`,
    в `tests/test_model_install.py` — проба серой картинкой на карте и на процессоре.
  - Найдено пользователем на стенде, не чинилось (разведка без кода, `live48/seek_probe.py` — `AnimatedImage` как в
    `StudioView.qml` над файлами стенда, нарисованное сверено с кадром ffmpeg): перемотка не двигает ролик. Его ролик
    LTX — 960×960, 73 кадра (3 с HD), 9,6 МБ файла, кадров в памяти 256,6 МиБ > `SEEKABLE_BYTES` 200 МиБ
    (`app/ui/visual_view.py` 43, `videoSeekable`): `cache: false`, ползунок выключен, окно не говорит почему; без
    кэша `currentFrame` не уходит с 0 — у Qt WebP только вперёд (`QImageReader.jumpToImage` — False). Ниже предела на
    настоящем WebP sd-server перемотка верна (768×512, 49 кадров: 30, 10, 45, 0 — расхождение с кадром ffmpeg 1,3–1,4,
    с первым 39–48; окно +89 МиБ); тест 48.7г — только GIF 8×8 из трёх кадров. Тот же ролик с кэшем — верно, +244 МиБ;
    с кэшем и `sourceSize` 480×480 — верно, +79 МиБ. Qt читает WebP с начала за 12–16 мс на кадр (73 кадра 960×960 —
    0,9 с, 49 кадров 1280×704 — 0,8 с). Выше предела — только HD 3 с (окно: 1–3 с) и HD 3–4 с (чат: до 4 с); больше
    всех — MiniMax-H3 HD 4 с, 1344×768×97 — 382 МиБ. QtMultimedia в окне нет (`PySide6-Essentials`, без Addons).
    Варианты (выбор — за пользователем): слова у выключенного ползунка — в любом случае; предел от свободной ОЗУ
    вместо 200 МиБ (худший ролик каталога — 382 МиБ); кадры в кэше — по размеру холста (`sourceSize`); перемотка без
    кэша — перечитывать с начала до кадра в потоке окна и показывать его поверх (до ~1,5 с, память — один кадр);
    MP4 через QtMultimedia — настоящая перемотка и звук этапа 49 (WebP звука не несёт), но PySide6-Addons и ffmpeg.
  - Найдено пользователем на стенде (обход Студии руками), не чинилось: при одних видеомоделях Студия пуста — «Модели
    для картинок ещё нет» и «Поставить модель картинок», панель слева скрыта, снять видео нельзя. `Visual.hasModels`
    (`app/ui/visual_view.py` 281) — только модели картинок (`_models`), видео (`_videos`) не в счёт; так с 29.8 — в
    тестах окна модель картинок есть всегда. Пользователь поставил из «Подборки» Wan2.2 TI2V 5B Turbo (Q4_K_M, 8,5 ГБ,
    проба 11,4 с) — Студия осталась пустой. Заодно: шапка установщика называет загруженную модель по id
    («wan2.2-ti2v-5b-turbo»), не по имени. ✓ Сделано по слову пользователя, посреди обхода: `hasModels` — модели
    картинок или видео; `_kinds` — что есть чем делать: переключатель «Картинка / Видео» — только при обоих
    (`modes`), без моделей картинок Студия встаёт на видео (`load`, `setMode`). Тест —
    `test_the_studio_with_only_video_models_films` (на старом коде — `hasModels` ложно).
  - Время до первого шага (для предела «до первого шага» вместо 3 ч — решить после 48.8): TI2V-5B — 2,0 с (модель
    загружена пробой), 8,3 с с холодной загрузки (HD); A14B — 31,6 с с холодной; LTX — 29,5 с с холодной. Самый долгий
    промежуток без шага после первого — 95,2 с (VAE плитками у TI2V-5B в HD): `VIDEO_STALL_S` = 15 мин — с запасом
    в 9 раз.
  - Найдено при 48.8: «Снять видео» в окне не работало никогда — `HubClient.visual_video` (с 29.8б, 24727dd) зовёт
    `_call(..., json=spec)`, а `_call` берёт тело позиционно: TypeError, «background call failed». Тесты окна
    подменяют клиента (`FakeClient.visual_video`) и этого не видели. ✓ Сделано по слову пользователя, пока качался
    A14B: тело — позиционно. Тест — `test_the_windows_client_asks_the_hub_for_a_video` (настоящий `HubClient` на
    настоящем хабе, HD; на старом коде — тот же TypeError). Поиск по `app/hub_client.py`: имена и число аргументов всех
    227 вызовов `_call` и 3 `_raw` сверены с их подписями (ast) — другой такой ошибки нет; метод и путь каждого из 230
    вызовов сверены с маршрутами хаба — у каждого маршрут есть.
- 48.9 Один хозяин видеокарты для чата, подбора, пробы, Студии и «Выгрузить» (находки 3 и 4) — после 48.8, отдельным
  шагом: разведка без кода, затем план. 3: подбор (`hub/tuning.py` 541, 558) не знает о Студии — пока видеомодель
  грузится, карта «тихая», llama-bench идёт рядом и выгружает все модели (822). 4: «Выгрузить модель»
  (`hub/api/models.py` 41) Студии не говорит, опрос через `/upstream` через секунду грузит модель снова. Вопрос
  пользователя: что будет, если во время пробы чат-модели придёт чат к другой локальной модели (проба карту от чатов не
  держит — её запрос идёт через тот же `gate`, Р2б).
  - Разведка (2026-11-15, без кода). Кто трогает карту сейчас: `GpuCard` (`hub/gpu_card.py`) — Студия (`STUDIO`:
    видео держит карту от чатов, картинка — нет: её синхронный запрос llama-swap сам не выгрузит) и проба установки
    (`TRIAL`: видео- и картинко-модели — от чатов, чат-модель — нет). Ворота `gate` в провайдере llama-swap
    (`hub/gateway/openai_compat.py`) — все локальные запросы: чаты и агенты (`chat.py` 1417), проверка модели и проба
    чат-модели (`run_check`, `hub/api/model_settings.py` 133), внешние клиенты `/v1/openai` (`hub/api/openai.py`),
    автодополнение (`completion.py`), черновик карточки (`api/cards.py`), `judge.py`, `rewrite.py`, `computer.py`.
    Мимо `GpuCard`: подбор (`hub/tuning.py`: `_wait` — `chat.busy`, установки, загрузка карты < `BUSY_PCT` 15 %;
    `_unload` — llama-swap выгружает всё; llama-bench и llama-server мимо llama-swap; `_watch` останавливает замер
    только от чата или установки); «Выгрузить модель» (`/v1/models/unload`, `require_client` — окно, трей, любой
    клиент) — всё, никому не говоря; удаление модели (`Installer._unload`) — всё, если удаляемая загружена; «Выход» —
    всё (хаб уходит). `chat.busy` — идущие разговоры, облачные тоже; остальные локальные запросы в нём не видны.
  - Столкновения по коду: Р3 в обе стороны — видео грузится (карта «тихая») → подбор выгружает всё, llama-bench рядом,
    видео «не вышло», замер сохранён; видео начато во время замера → Студия берёт карту (подбор её не держит), sd-server
    рядом с llama-bench, `_watch` Студию не видит. Р4 — «Выгрузить» во время видео: опрос `/upstream` грузит снова, 404.
    «Выгрузить» во время пробы установки — проба «не запустилась», установщик берёт меньшие настройки (`smaller`) у
    исправной модели; во время картинки — ступень ниже, и она запоминается как место модели (`visual.py` 527–571).
    Автодополнение, `/v1/openai`, черновик карточки, проверка модели — не `chat.busy`: подбор их не ждёт и не
    останавливается (llama-bench рядом с моделью), проба установки их не ждёт. Облачный разговор — `chat.busy`: подбор и
    проба ждут его зря.
  - Ответ на вопрос пользователя — по исходнику llama-swap v267 (`internal/router/scheduler/fifo.go`, `OnRequest`,
    правила 4–5; конфиг без групп — одна модель за раз): модель с идущим запросом не выгружается, запрос к другой ждёт в
    очереди, пока проба не ответит (загрузка + ответ, до 300 с `run_check`), затем llama-swap меняет модель. Проба не
    страдает; чат ждёт молча — ворота карту от чатов не держат, слов «пробный запуск» нет. Опасен обратный порядок: чат
    вошёл между концом `_card` и запросом пробы (запись конфига и перечитывание llama-swap) или между попытками — проба
    ждёт весь его ответ: её время раздуто, а дольше 300 с — «не запустилась», и установщик ставит меньшие настройки
    исправной модели. Подтвердить на стенде (две малые чат-модели).
  - Порядок старшинства (решения пользователя 2026-11-15): 1) человек сейчас > 2) работа человека без него > 3) проба
    установки > 4) подбор. Старший, кому нужна карта, прерывает младшего (1 и 2 — пробу и подбор, 3 — подбор);
    между собой 1 и 2 друг друга не прерывают — их запросы ставит в очередь llama-swap (модель с идущим запросом он не
    выгружает). Прерванное не считается проваленным и ничего не сохраняет: видео и картинка — «отменено», как ✕ (у
    картинки — без ступени ниже, место модели не запоминается); проба — назад в «ждёт пробного запуска»
    (`trialwait`), настройки не уменьшаются, попытка не пишется; подбор — замер не сохраняется, модель снова в его
    очереди. «Выгрузить» значит «карта нужна мне сейчас».
    - 1, человек сейчас: сообщение человека в чате (окно, Telegram) и ответ на него с инструментами; Студия
      («Нарисовать», «Снять видео», её очередь); «Выгрузить»; кнопки «Пробный запуск», «Подобрать», «Проверить»,
      «Набросать карточку»; «Продолжить». Карту, отданную по «Выгрузить», берёт — это и есть «Продолжить».
    - 2, работа человека без него: автономный агент (`/v1/runs/autonomous`, шаги цели), задачи по расписанию,
      автодополнение в редакторе, внешние клиенты через `/v1/openai`. Прерывают пробу и подбор. Карту, отданную по
      «Выгрузить», не берут: агент и расписание ждут у ворот со словами «видеокарта отдана — „Продолжить“» (прогон
      стоит, не падает); автодополнение — сразу без подсказки (ждать незачем: подсказка устаревает за секунды);
      `/v1/openai` — отказ 503 со словами и `Retry-After` (внешний клиент не висит).
  - Ответы пользователя: «Выгрузить» во время видео — остановить, как ✕; во время пробы — прервать и отложить; Студия
    во время замера прерывает подбор; проба чат-модели и чужой чат — вариант А: чат прерывает пробу (по старшинству), а
    отложенная проба не стартует, как только карта свободна (иначе при живом чате модели грузятся туда-сюда на каждое
    сообщение), — она ждёт тишины, как подбор.
  - Тишина сейчас (только у подбора, `hub/tuning.py` `_wait`): нет ни одного разговора (`chat.busy`, облачные тоже),
    у установщика нет работы (`installer.busy` — и скачивание), загрузка карты < 15 % (`BUSY_PCT`, проба монитора
    раз в 2 с); автоматическому подбору — всё это 60 с подряд (`IDLE_S`), ручному — сразу; прерванный ручной подбор
    возвращается в очередь ручным — тоже сразу, без минуты: та самая «туда-сюда». Не видит Студию, «Выгрузить»,
    автодополнение, `/v1/openai`, проверку модели.
  - Тишина — одно правило для всякой фоновой работы (предложение): автоматический подбор, прерванный подбор (ручной
    тоже), отложенная проба. Тихо, когда 3 мин подряд: ни одного локального запроса в воротах (любого ранга; облачные
    не в счёт), Студия карту не держит, карта не «отдана человеку», загрузка карты < 15 % (игра, чужая программа),
    и на карте нет игры, даже когда загрузка ниже (игра в меню, на паузе; слово пользователя) — её узнаёт «Видеокарта
    — моделям» (43.6, `hub/gpu_prefs.py`: `why_kept` → "game", взгляд раз в 30 с; при одной видеокарте он не смотрит —
    остаётся загрузка). 3 мин — на обдумывание следующего сообщения; число поправим по жизни. Скачивание установщика тишину не нарушает
    (карту не трогает). Начатое кнопкой человека («Подобрать», «Пробный запуск») — ранг 1: стартует, как только карта
    свободна, без трёх минут; прерванное — становится фоновым и ждёт тишины.
  - После «Выгрузить» (слово пользователя: очередь Студии, отложенная проба и подбор не забирают карту сами): карта
    «отдана человеку» до первого действия ранга 1 или кнопки «Продолжить» (трей, лента очереди Студии, строка
    установки «ждёт пробного запуска»). По «Продолжить» — сразу, в порядке старшинства: очередь Студии, работа ранга 2,
    отложенные пробы, подбор; по действию человека (например, чат) — само действие, а фоновое — после тишины. До того у
    каждого — слова «видеокарта отдана — „Продолжить“». Пока карта отдана, это видно в строке состояния окна с кнопкой
    «Продолжить» (слово пользователя); автодополнение не молчит без объяснения — редактор говорит те же слова.
    Перезапуск хаба (вход в Windows) снимает «отдано». Без таймера: игра на паузе карту не отпускает.
  - Известное ограничение (слово пользователя: записать, не делать): ранги 1 и 2 ждут друг друга в очереди llama-swap
    — модель с идущим запросом он не выгружает, и чат человека к другой модели ждёт, пока ответит запрос агента
    (автодополнения, `/v1/openai`).
  - План (код — по слову пользователя 2026-11-15; каждый шаг — отдельный коммит, у каждого сначала тест, который
    падает на прежнем коде; полный прогон — в конце 48.9д; живая проверка 48.9е — по его слову):
    48.9а — ворота шлюза считают локальные запросы и знают, кто спросил (чат, агент, автодополнение, `/v1/openai`,
    кнопка человека, проба), — вместо `chat.busy` у подбора и установщика; облачные не в счёт. ✓ Счёт — у
    `GpuCard` (`asked`: кто → сколько, `asking`); кто спросил — `ASKER` в контексте (`named` в корутине, `ask_as` в
    запросе к API хаба — у него своя задача, поток ответа от неё же). Считаются: каждый запрос провайдера llama-swap,
    пока идёт, и пока ждёт у ворот тоже; ход чата на локальной модели — целиком, от начала до конца (между его
    запросами работает инструмент, а модель ждёт следующего — подбор и проба не влезают); автодополнение — целиком
    (его `/infill` идёт мимо ворот, через `/upstream`). Имена: сообщение человека — `chat`; прогон агента,
    автономный, ход цели, задача по расписанию — `agent` (он же — когда никто не назвался); `completion`; `openai`;
    «Проверить», пробный запуск настроек, «Набросать карточку», набросок цели, Ctrl+I — `button`; проба установки —
    `trial`. Подбор (`_wait`, `_watch`) и проба (`_card`) смотрят на `asked`. Тесты (падали на прежнем коде: облачный
    чат держал и подбор, и пробу) — `test_tuning_waits_for_any_local_request_and_not_for_a_cloud_chat`,
    `test_an_installs_trial_waits_for_the_editors_completion_and_not_for_a_cloud_chat`;
    48.9б1 — подбор — держатель карты `TUNE` (сейчас мимо неё); старшинство в `GpuCard`: держатели по рангу, старший
    прерывает младшего через его «стоп», прерванное — не провал; проба не ждёт подбор, а прерывает его. ✓ Ранги —
    `RANKS` (`chat`, `button`, Студия — 1; `agent`, `completion`, `openai` — 2; проба — 3; подбор — 4), `senior`.
    Держатель называет свой «стоп» (`try_take`/`take` … `stop=`); старший, которому нужна карта, — берёт её
    (`try_take`, `take`) или спрашивает у ворот (`gate`) — зовёт «стоп» младшего и ждёт, пока тот отдаст. Подбор
    берёт карту в `_wait` (тем же шагом, что смотрит на тишину) и держит от локальных запросов (`chats=True`:
    llama-bench и llama-server — мимо llama-swap), отдаёт в `_work`; Студия или проба держат — ждёт. Его «стоп»
    (`_stop`): замер отпущен (`_halt`, `_kill`), проверка записанных настроек доходит до конца, следующий шаг не
    начинается и модели не выгружает (`_unload` смотрит на `_halt`; llama-bench, начавшийся после «стопа», тут же
    отпущен) — «halted», ничего не сохранено, модель снова в очереди. Проба больше не ждёт `installer.tuning`
    (убран): её `try_take` останавливает подбор. Автодополнение через `/infill` проходит ворота карты. У ворот слова
    «видеокарта останавливает подбор параметров — ответ начнётся сразу после». Попутно закрыт изъян: `_watch`
    следил только за первым замером — после записи лучших настроек («checking») он выходил, и замеры экспертов и
    угадывания никто не останавливал; теперь их останавливает «стоп» через карту (`_watch` остаётся до 48.9б2 —
    для работы установщика). Тесты (падали на прежнем коде: чат уходил в llama-swap рядом с замером, подбор
    мерил, пока Студия рисовала) — `test_a_local_request_stops_tuning_and_goes_once_it_lets_the_card_go`,
    `test_the_studio_stops_tuning_and_tuning_waits_for_the_studio`;
    48.9б2 — одно правило тишины для фоновой работы (3 мин без локальных запросов, Студия не держит, карта не отдана,
    загрузка < 15 %, нет игры). ✓ `GpuCard.still` — на карте сейчас ничего: нет локального запроса, её никто не
    держит, загрузка ниже `BUSY_PCT` (15 %, взгляд монитора состояния — `load`), нет игры (`game`: строка
    «Видеокарта — моделям» с `why` "game", не перенесённая); `Quiet` — тихо `QUIET_S` (180 с) подряд, считая от начала
    ожидания (прерванное не возвращается сразу). «Карта не отдана» войдёт в `still` с 48.9г. У подбора очередь
    помнит, фоновая ли работа: автоматический — фоновый, «Подобрать» — ждёт только `still`, прерванный старшим —
    становится фоновым (выключатель «автоматически» по-прежнему снимает только автоматический). `IDLE_S` (60 с),
    своя загрузка карты и ожидание работы установщика (`installing` — скачивание тоже) у подбора убраны; `_watch`
    останавливает замер от локального запроса весь подбор, не только первый замер (запрос не через ворота — чат
    чужой программы на карте). Тесты (падали на 48.9б1: прерванный «Подобрать» вернулся через 0,04 с после чата;
    подбор мерил рядом с игрой) — `test_tuning_a_chat_stopped_goes_on_after_quiet_not_at_once`,
    `test_background_tuning_waits_for_a_game_and_not_for_a_download`; переписан
    `test_tuning_waits_for_an_installs_trial_and_gives_way_to_one` (вместо «ждёт работы установщика»);
    48.9б3 (найдено перед 48.9е, слово пользователя: отдельным шагом) — игра для тишины. 43.6 считал игрой и
    лаунчер Epic с его помощником и оверлеем (`EpicGamesLauncher.exe`, `EpicWebHelper.exe`,
    `EOSOverlayRenderer-Win64-Shipping.exe`: «Games» в пути папки, 13–35 МиБ, 3D 0 %), и пока лаунчер открыт, фоновая
    работа не шла никогда, «Продолжить» тоже. ✓ `gpu_prefs.playing`: игра для тишины — та, что знает Game Bar
    Windows или запомнил 43.6, видев, как она рисует (в меню и на паузе — всё ещё игра), или любая программа, что
    рисует 3D сейчас от `BUSY_3D` (15 %, порог 43.6); не процессы самого AFO (его движки — `OWN_ENGINES`; папки AFO,
    и базового интерпретатора venv — `afo`) и не `dwm.exe`. Строки «Видеокарта — моделям» получили `playing`, карта
    смотрит на него (`card.game`); решение 43.6 держать программу на карте (`why_kept`) не тронуто. Тест (падал на
    48.9б2: три процесса Epic держали подбор) — `test_a_launcher_does_not_break_the_quiet_a_known_game_paused_does`:
    Epic, Riot и Rockstar, `dwm.exe` и llama-server, рисующие 3D, тишину не ломают; игра из списка Windows и игра,
    которую помнит 43.6, на паузе — ломают; незнакомая программа, рисующая 3D, — ломает. Известное ограничение (слово
    пользователя, переписано в 48.9б4): работа не уступает игре, но её результат не сохраняется — игра, запущенная,
    когда подбор или проба уже идут, их не останавливает (подбор останавливают только локальный запрос, Студия,
    проба и «Выгрузить», пробу — локальный запрос, Студия и «Выгрузить»), а намеренное рядом с ней не записывается
    (48.9б4); полный прогон после 48.9б3 (без `tests/test_computer.py`, 2026-11-15): 1268
    тестов, одно падение — `test_an_ollama_model_is_named_by_ollama_not_by_its_file` (второе «Добавить файл…» не
    получило задания); отдельно прошёл 7 раз из 7, к 48.9 не относится — в список «Стабилизация»;
    48.9б4 (после 48.9е, до 48.10; слово пользователя: результат, полученный не в тишине, не сохраняется) — по коду
    оба ответа были «да»: подбор, домеривший рядом с игрой, писал выбранное в config.yaml (на каждом шаге — llama-bench,
    эксперты, угадывание наперёд) и итог в базу; проба, у которой игра заняла память, писала меньшие настройки
    (`_relaunch`), затем «не запустилась» и убирала модель из конфига (модель картинок — навсегда на процессор). ✓
    `GpuCard`: `Played` — была ли игра на карте (`card.game`, 48.9б3), пока работа держала карту: сейчас или хоть раз
    с её начала. Подбор: `_watch` заодно смотрит на игру каждые `WAIT_S`; перед каждой записью конфига (`_write`) и в
    конце — игра была: работа прервана (`_Halted`) — ничего не пишет, итога нет, модель в очереди как фоновая работа
    (тишина `QUIET_S`). Проба: игру смотрит задача рядом с ней (`Played.watch`, каждые `CARD_WAIT_S`, с взятия карты в
    `_card` до конца `_run`); ответ или отказ каждого вопроса пробы (`_attempt`) при игре не берётся — `_Deferred`, как
    при старшем: попыток не записано, меньших настроек нет, вердикта нет, «ждёт пробного запуска» и тишина. Саму работу
    посреди игры не останавливают: идущий замер и вопрос пробы доходят до конца; подбор, увидевший игру, кончается на
    ближайшей записи. Сколько игра видна: 43.6 смотрит программы раз в `CHECK_S` (30 с) — игра короче может пройти
    незамеченной. Тесты (падали на 48.9е: подбор записал `-b 2048 -ub 2048 -t 16` по замеру рядом с игрой; проба —
    «не запустилась») — `test_what_tuning_measured_beside_a_game_is_not_kept` (игра осталась к записи; игра пришла и
    ушла во время замера; замер не остановлен), `test_a_game_that_takes_the_card_during_a_trial_leaves_no_verdict`;
    тестовый llama-swap отказывает и после задержанного ответа (`fail` во время `answering`). Тесты шага (подбор,
    установки, «вместе», конфиг llama-swap, поиск моделей) нашли гонку теста 48.9б1
    `test_a_local_request_stops_tuning_and_goes_once_it_lets_the_card_go`: он смотрел, отдана ли карта, в тот же миг,
    как увидел итог подбора, а подбор отдаёт её чуть позже (запись итога в базу, новость окну) — падал и на прежнем
    коде (1 из 10); теперь ждёт, пока карта отдана (10 из 10), отдельным коммитом; полный прогон после 48.9б4 (без
    `tests/test_computer.py`, 2026-11-16): 1270 тестов, все прошли. Снимки окна без экрана (2026-11-16, слово
    пользователя; 21 проверка 48.9е шла только через хаб): окно на `FakeClient` с ответами хаба из 48.9е, изоляция
    тестов, временный файл в `tests/` удалён после снимков — строка состояния «Видеокарта отдана» и «Продолжить»;
    нижняя строка редактора «Дописывание ждёт: видеокарта отдана — „Продолжить“»; «Установки»: отложенная проба —
    «ждёт пробного запуска», причины нет (в «Стабилизацию»);
    48.9б5 (слово пользователя, до 48.10а) — проба по кнопке при игре грузила модель рядом с игрой, а ответ потом
    выбрасывался (48.9б4): игре мешали, работа впустую. ✓ `_card` смотрит игру до загрузки: игра на карте — проба,
    и по кнопке, и первая после загрузки файлов, ждёт тишины (`Quiet`), модель не грузится; в строке «Установок» —
    «ждёт: на видеокарте игра» (`GAME_WORDS`, в `error` ожидающей пробы, как «видеокарта отдана»; без имени игры),
    снимаются, когда проба взяла карту. Шаг — в три файла (`hub/model_install.py`, `common/locale/en.json`,
    `tests/test_together.py`), слова вошли. Тест (падал на 48.9б4: вопрос пробы ушёл в llama-swap рядом с игрой) —
    `test_a_trial_by_the_button_with_a_game_on_the_card_loads_nothing`; тест 48.9б4 ждёт теперь эти слова у отложенной
    пробы, а не пустые;
    48.9в — чат прерывает пробу чат-модели (вариант А): проба — в `trialwait`, ждёт тишины. ✓ По старшинству — не
    только чат и не только чат-модели: любой локальный запрос (ранги 1–2) и Студия прерывают пробу любой модели
    (чат-модели, картинки, видео). Проба называет свой «стоп» (`_stop_trial`): её вопрос отпущен (`_attempt` —
    задача, которую «стоп» отменяет; пробное видео при этом останавливается в движке, `halt`, как ✕ в Студии);
    конфиг, если пишется, дописывается целиком; меньших настроек не ставится (`_relaunch` после «стопа» не идёт).
    Установка — снова «ждёт пробного запуска», без ошибки, попытка не пишется (`_Deferred`), и ждёт как фоновая
    работа — тихо `QUIET_S` (`_card(background=True)`, `_quiet`); путь `trialwait` теперь различает картинку и чат
    (пробу картинки отложенной установки ведёт `_try_picture`). Ворота зовут «стоп» младшего и тогда, когда карту от
    чатов он не держит (проба чат-модели): запрос чата идёт сразу, вопрос пробы снят. Слова у ворот — «видеокарта
    откладывает пробный запуск новой модели — ответ начнётся сразу после». Переписаны (было «Студия и чат ждут конца
    пробного видео») `test_the_studio_stops_an_installs_trial_video_and_it_films_after_quiet`,
    `test_a_chat_stops_an_installs_trial_video_and_the_trial_waits_for_a_chat`; новый —
    `test_a_chat_stops_a_chat_models_trial_and_it_waits_for_quiet`; все три падали на 48.9б2 («still trial»).
    Известное ограничение: пока отложенная проба ждёт тишины, работник установщика стоит на ней — загрузки следующих
    установок ждут (как ждали чата и до 48.9, теперь дольше: 3 мин тишины);
    48.9г — «Выгрузить модель» и удаление — через хозяина: видео — отмена, как ✕, картинка — отмена без ступени, проба
    — `trialwait`, подбор — стоп; карта «отдана человеку»; ранг 2 при отданной карте — ждёт, без подсказки или 503.
    ✓ `/v1/models/unload`: очередь Студии придержана (`Visual.hold`), `GpuCard.give_away` — «стоп» держателя любого
    ранга (Студия — её задание как ✕, `_stop_job`: видео отменено в движке, картинка — «отменено», ступень ниже не
    берётся и не запоминается; проба — отложена, 48.9в; подбор — остановлен) и карта отдана; llama-swap выгружает всё,
    а если карту кто-то держал — ещё раз, когда он отпустил (до 15 с): его последний взгляд через `/upstream` мог
    загрузить модель (находка 4). Пока отдана: `try_take` никому, `still` — нет (фоновое ждёт); у ворот ранг 1 берёт
    карту обратно (`take_back`), ранг 2 ждёт со словами «видеокарта отдана — „Продолжить“»; автодополнение — сразу
    пауза «given» со словами; `/v1/openai` к локальной модели — 503 «card_given» с `Retry-After: 60`. Обратно берут:
    запрос чата человека и кнопок (`chat`, `button`), задание Студии от человека (`STUDIO` — API Студии; инструмент
    чата человека), «Подобрать», «Подобрать для всех», «Пробный запуск». Очередь Студии после «Выгрузить» ждёт
    задания человека в Студии (или «Продолжить», 48.9д), а не любого его действия: иначе после сообщения в чат
    видео из очереди взяло бы карту и ответ ждал бы его. Удаление модели: `GpuCard.let_go` — держатель, который
    работает с ней (Студия, подбор называют модель при `take`), остановлен, как ✕; выгружается только она
    (`/api/models/unload/<id>`), а не все; карта не отдаётся. Перезапуск хаба «отдано» забывает. Тесты (падали на
    48.9в: видео не отменено, проба и подбор шли дальше) — `test_unload_stops_the_studio_as_by_x_and_its_queue_waits_for_the_person`,
    `test_unload_puts_a_trial_off_and_the_persons_unattended_work_waits_for_them`,
    `test_unload_stops_tuning_and_it_waits_while_the_card_is_the_persons`; тестовый llama-swap записывает выгрузки;
    48.9д — «Продолжить»: строка состояния окна («видеокарта отдана» и кнопка), слова у очереди Студии, пробы,
    подбора, прогона агента и в редакторе у автодополнения; продолжение по действию человека или кнопке. ✓ Хаб:
    `POST /v1/gpu/continue` — очередь Студии отпущена, `GpuCard.go_on`: карта не отдана, и всё ждавшее идёт сразу, в
    порядке старшинства (очередь Студии берёт карту, ранг 2 проходит ворота, фоновое — когда карта `still`, без
    `QUIET_S`: `Quiet` видит «Продолжить», сказанное после начала ожидания, `pushed_at`). Состояние карты — в статусе
    хаба (`/v1/status` и `system.status`: `card: {given, studio_held}`); при каждой смене монитор переотправляет
    последний снимок с ним сразу (`card_changed`, без нового опроса машины). Слова: проба — в `error` строки
    установки «видеокарта отдана — „Продолжить“», пока карта отдана (снимаются, когда проба взяла карту — `_deferring`
    сбрасывается до любого `await`); подбор — `job.why` ("given", "quiet", "busy") и строка окна по нему; прогон
    агента — слова у ворот (48.9г); автодополнение — пауза «given» (48.9г). Окно: в строке состояния справа
    «Видеокарта отдана» (или «Очередь Студии ждёт», если чат уже взял карту, а очередь ещё ждёт) и «Продолжить»
    (`App.continueCard`); очередь Студии — «видеокарта отдана — „Продолжить“» у ждущих; в трее пункт модели —
    «Продолжить — видеокарта отдана»; вопрос перед «Выгрузить» говорит, что карта останется вашей. Тесты (падали на
    48.9г: нет `/v1/gpu/continue`, нет состояния карты в статусе и строке) —
    `test_continue_gives_the_card_back_and_tuning_goes_on_at_once`,
    `test_continue_lets_a_trial_put_off_by_unload_go_on_at_once`,
    `test_the_card_given_shows_in_the_status_bar_and_continue_gives_it_back`;
    полный прогон после 48.9д (без `tests/test_computer.py`, 2026-11-15): 1268 тестов, одно падение —
    `test_status_and_unload_endpoints` сверял поля `/v1/status` и не знал нового `card`; тест дополнен (поля и
    `card` по умолчанию), его файл прошёл;
    48.9е — живая проверка на стенде (`D:\AFO-stand48\stand`): две чат-модели, Turbo, подбор, «Выгрузить»,
    «Продолжить», автодополнение и `/v1/openai` при отданной карте. ✓ 2026-11-16, после 48.9б3 (слово пользователя),
    `check489.py`: хаб стенда на 8798, его llama-swap на 8799, AFO пользователя остановлен на время и возвращён через
    ярлык Проводника; модели — файлы пользователя, вписанные в конфиг стенда там, где лежат (Qwen3-VL-8B Q8_0 — B,
    Kimi-VL-A3B-Thinking Q4_K_M — A); лаунчер Epic открыт нарочно (слово пользователя). 21 проверка из 21: проба B —
    84 ток/с; чат к B остановил пробу A — «ждёт пробного запуска», попыток не записано; проба A вернулась через
    180 с тишины при открытом Epic, одна попытка с прежними настройками; чат к A остановил «Подобрать» B — ничего
    не сохранено; подбор вернулся через 181 с тишины и домерил (better: f16, ubatch 1024); «Выгрузить» во время
    видео Turbo — «отменено», карта человека, очередь Студии ждёт, видео из очереди карту не взяло, `/v1/openai` —
    503 и Retry-After 60, автодополнение — пауза «видеокарта отдана — „Продолжить“», на карте ничего; «Продолжить»
    — второе видео снято (49 кадров, движутся); «Выгрузить» и чат человека — ответ, карта снова его. Видеопамять
    (`vram.csv`): между владельцами она падала до стола (≈ 1,25 ГиБ) — двух моделей на карте разом не было; пик
    15 684 МиБ из 16 303 — проверка подбора, B с кэшем f16. Сбои — мои, в скрипте: «Пробный запуск» попрошен до того,
    как добавление дописало конфиг (409 — хаб прав), и печать ответа Kimi в консоль cp1251 (`◁`); проверка продолжена
    с середины шага 2 (`check489b.py`), пройденное не повторялось.
- 48.10 Затем находки 5, 9, 10, 11. 5: ✕ у задания, которое работник только что взял из очереди, перетирается
  «running» (`Visual.cancel` и `_work`). 9: кадр, удалённый до начала задания, молча пропускается (`_run_video`; у
  картинок — ошибка словами). 10: чату предлагается `generate_video`, когда стоят только модели «по картинке»
  (`can_film`). 11: остановка хаба при очереди — снято только текущее, работник берёт следующее (`Visual.stop`).
  План (слово пользователя 2026-11-16): шаги а–г по находкам 5, 9, 10, 11; на каждую сначала тест, падающий на нынешнем
  коде; отдельные коммиты; полный прогон в конце; живой проверки нет (✕ в окне — на проверке плеера 48.12); очередь
  после перезапуска — как сейчас («не нарисована»), продолжение не делается.
  - 48.10а (находка 5) — ✕ у задания, которое работник взял из очереди, но ещё не назвал «running»: `cancel` видел «в
    очереди» и писал «отменено», работник писал поверх «running» — картинка рисовалась, видео снималось. «Выгрузить»
    (48.9г) идёт через тот же `cancel`: картинку уже останавливал вовремя, видео снималось на отданной карте. ✓ Работник
    называет задание своим (`_running`) сразу, как взял карту; `cancel` такого задания — как идущего (`_stopping`,
    выгрузка его модели, если уже просилась), у задания в очереди — тоже `_stopping`; перед тем, как просить модель,
    работник смотрит `_stopping` без `await` между проверкой и запросом — у картинки после записи «running», у видео
    перед `vid_gen` (и «running» не пишется) — и кончает «отменено». `_stopping` очищается, когда очередь пуста.
    Тесты (падали на 48.9б5: картинка «done» после ✕; видео после «Выгрузить» попросило модель) —
    `test_x_on_a_job_the_worker_has_just_taken_stops_it_before_its_model_loads`,
    `test_unload_in_the_same_instant_stops_a_job_the_worker_has_just_taken` (картинка и видео; работник задержан между
    «взял» и «running»); тестовый llama-swap Студии понимает выгрузку всех моделей.
  - 48.10б (находка 9) — кадр видео (первый или последний), удалённый с диска, пока задание ждало в очереди, молча
    пропускался: видео «по картинке» снималось по одним словам, по двум кадрам — без последнего. В хабе кадры заданий
    никто не удаляет — только человек руками. ✓ `_run_video` до модели смотрит, на месте ли кадры: нет — «не вышло»
    со словами «первый кадр этого видео уже удалён» / «последний кадр этого видео уже удалён» (как «образец этой
    картинки уже удалён» у картинок); кадр, пропавший между проверкой и чтением, — «кадр задания не прочитан», не
    пропуск. Тест (падал на 48.10а: «done» без первого кадра) —
    `test_a_videos_frame_deleted_before_it_begins_fails_it_with_words`.
  - 48.10в (находка 10) — `generate_video` снимает только по словам, а новому чату он предлагался при любой видеомодели,
    и при той, что снимает только по картинке (Wan2.2-I2V-A14B): каждый вызов — отказ «снимает только по картинке». ✓
    `can_film` — есть модель, что снимает по словам (`modes` с "text"); чат, начатый раньше (его инструменты не
    меняются, D14), при вызове слышит: «the video models here film only from a picture … in the window's Studio». Тест
    (падал на 48.10б: инструмент предложен) — `test_a_chat_is_offered_a_video_by_words_only_with_a_model_that_films_by_words`.
  - 48.10г (находка 11) — остановка хаба снимала только идущее задание и ждала работника, а тот брал следующее из
    очереди и грузил его модель, пока хаб уходил. ✓ `Visual.stop` сначала закрывает очередь (`_closing`): работник не
    берёт следующего и не начинает то, что ждало карту; идущее — как по ✕. Ждавшее остаётся «в очереди» и при запуске
    хаба — «не вышло», как было (слово пользователя: очередь после перезапуска не продолжается), но словами своего
    вида (уточнение пользователя): видео — «хаб перезапускался — видео не снято», картинка — «… картинка не
    нарисована» (было одно на всё). Тест (падал на 48.10в: второе видео попросило модель, пока хаб останавливался) —
    `test_the_hub_stopping_with_a_queue_begins_nothing_and_says_what_was_left`.
  - Полный прогон после 48.10 (без `tests/test_computer.py`, 2026-11-16): 1276 тестов, все прошли (17 — стенд
    нагрузки, `-m stress`, как всегда, отдельно).
- 48.11 (после 48.10, по слову пользователя — урок `visual_video`): тест, который вызывает каждый метод `HubClient`
  на настоящем хабе (`create_app` + `TestClient`, как `tests/test_app_client.py`) — хоть раз каждый, ответ той формы,
  что берёт окно; и сверка подписей `FakeClient` (`tests/test_ui.py`) с `HubClient` — имена методов и аргументов,
  тест падает на расхождении. Уже видно: у `FakeClient` нет `claude_code_limits` и `gpu` — окно в тестах зовёт их, и
  каждый тест окна пишет «background call failed» (AttributeError).
- 48.12 Плеер видео на QtMultimedia с FFmpeg из Qt (выбор пользователя после разведки 48.8 — вариант «д»; после
  48.9 и 48.10, до выпуска; код — по его слову). Предел 200 МиБ и «а + б» (предел от свободной ОЗУ, слова у
  ползунка) не делаются: плеер на `MediaPlayer` перематывает любой ролик и не держит его кадры. В план шага входит:
  карточка видео в чате (`ToolCalls.qml`, `toolVideo`) не держит кадры в памяти — сейчас `AnimatedImage` по
  умолчанию хранит все кадры в полном размере (960×960×73 — 257 МиБ на ролик при показе 420 точек), перемотки там нет;
  и плеер Студии отпускает ролик, когда Студия скрыта (находка ревью «кадры плеера при скрытой Студии»).
  - Разведка 2026-11-15, без кода: QtMultimedia в окне нет
    (`PySide6-Essentials`); отдельного колеса нет — из `PySide6-Addons` 6.12.0 (40,5 МБ, 100 МиБ распакованным) нужны
    по таблицам импорта DLL: с бэкендом FFmpeg — 11 файлов, +21,1 МиБ в папке программы, ≈ +7 МиБ в установщике
    (85,1 → ≈ 92 МиБ); с бэкендом Windows Media Foundation (не выбран) — 6 файлов, +2,0 МиБ, ≈ +0,6 МиБ, но кодеки — Windows
    (MP4 — да, кроме Windows N без Media Feature Pack; WebM — только с «Web Media Extensions»), то есть каждый ролик —
    через MP4 и ffmpeg хаба (скачивается ~86 МБ при первом). Остальное (Qt6Core, Gui, Network, Qml, Quick, MSVC) — уже
    в Essentials. FFmpeg Qt знает VP8/VP9, H.264, HEVC, AAC, Opus, Vorbis и WebM/MP4/AVI. sd-server отдаёт видео и в
    WebM (`output_format: webm` — VP8 из кадров libwebp, 25 кадров 480×288 — 1,9 МБ, примерно вчетверо больше WebP) и
    AVI; звук LTX он кладёт в WebM («mux audio chunk into WebM») — путь звука этапа 49.
  - Шаги: 1) сборка — Addons в `requirements.lock`, в `installer/build.py` — только эти 11 файлов, проверка, что
    `import QtMultimedia` в QML грузится в собранной папке (таблицы импорта — только статические зависимости: то, что
    грузится на ходу, покажет этот шаг), лицензия LGPL у FFmpeg; 2) хаб — какой файл играет: WebM от sd-server или MP4
    из WebP ffmpeg'ом (решить с пользователем; касается «Сохранить как», вложений чата, срока хранения, первого кадра в
    ленте); 3) окно, Студия — `MediaPlayer` + `VideoOutput` вместо `AnimatedImage`, ползунок по времени,
    `SEEKABLE_BYTES` и `videoSeekable` уходят, Студия скрыта — ролик отпущен; тест — настоящий QML без экрана на
    настоящем файле: перемотка к кадру, сверка с кадром ffmpeg; 4) окно, чат — карточка `toolVideo` на том же плеере,
    кадры в памяти не держит; тест; 5) живая проверка собранного установщика на стенде: показ, перемотка длинного HD,
    память окна.
  - Разведка перед кодом (2026-11-16, слово пользователя: «работай без остановок», проверка — его): FFmpeg из Qt —
    n9.0.1, собран без ограничений по форматам (строка `configure` в DLL), LGPL 2.1+; WebP он читает (`webp_anim`),
    но у ролика нет длительности (`Duration: N/A` — `MediaPlayer.duration` 0), и перемотка не показывает кадра (5 с
    ожидания на каждую, ролик стенда 960×960×73). MP4, который хаб делает из того же WebP для «Сохранить как»
    (`ffmpeg.to_mp4`), — 0,9 с, 0,7 МБ, длительность 3066 мс, перемотка к кадру за 0,34 с, кадр сходится с кадром
    ffmpeg; WebM от sd-server (`probe-webm.webm`) — так же. Переложить WebP в WebM без перекодирования нельзя: кадры
    sd-server (libwebp) — с прозрачностью (`ALPH`), наложением на прежний и рамкой меньше холста у части. Значит,
    ролики, что уже есть (и 960×960×73 пользователя), перематываются только через MP4 из WebP — выбор шага 2
    следует из его требования, WebM от sd-server помог бы лишь новым (и останется путём звука этапа 49).
  - ✓ 48.12.1 (сборка): `PySide6-Addons` 6.12.0 — в `app` (`pyproject.toml`) и в `requirements.lock`;
    `installer/build.py` (`player_only`) оставляет из него 11 файлов `PLAYER` — без Python-модуля и бэкенда Windows
    Media Foundation; файлы, что называет и RECORD Essentials (`PySide6/__init__.py`, — без него первая сборка упала
    «DLL load failed while importing QtCore»), не трогает; файла плеера нет (новый Addons) — сборка стоит со словами.
    Проверка собранной папки — `PLAYER_CHECK`: QML `MediaPlayer` показывает кадр WebP через FFmpeg («player: ok»).
    Лицензия FFmpeg (`installer/ffmpeg-license.txt`: какие DLL, версия, исходник, `configure`, текст LGPL 2.1) — рядом с
    лицензией Addons; README (обе) называют её. Установщик 85,16 → 92,01 МиБ (+6,85), папка +21,2 МиБ. Тесты —
    `test_the_program_takes_only_the_players_files_of_pyside6_addons`,
    `test_a_pyside6_addons_without_the_players_files_stops_the_build` (на настоящих RECORD Addons и Essentials).
  - ✓ 48.12.2 (хаб): играет MP4 из WebP — тот же, что «Сохранить как» (`Visual.mp4`, рядом с WebP; ffmpeg скачивается
    при первом, ~86 МБ); WebP остаётся файлом видео — «Сохранить как», вложения чата, срок хранения и первый кадр в
    ленте не меняются. Карточка чата показывает копию чата (`data/blobs`), не задание: `GET
    /v1/visual/pictures/<sha256>/mp4` (`Visual.blob_mp4`, `HubClient.visual_picture_mp4`) делает её MP4 так же, один
    раз, рядом (`<sha256>.mp4` — его не называет сообщение: уходит со старыми файлами через `days` и делается снова).
    Тест — `test_a_chats_video_has_its_mp4_as_a_studios_does` (на старом коде — 404).
  - ✓ 48.12.3 (окно, Студия): `VideoPlayer.qml` — `MediaPlayer` + `VideoOutput` над MP4 (`Visual.videoMp4`: файл есть —
    играет, нет — окно просит хаб, после привязки, один раз; не вышло — снова при следующем открытии Студии), повтор
    (`loops: Infinite`); пока MP4 нет — WebP (`Visual.videoFile`) через `AnimatedImage` с `cache: false`: кадр за кадром,
    не хранит, не перематывает; скрыт сам или выше (Студия) — ролик отпущен. `VideoControls.qml` — пауза, ползунок по
    времени (мс), время или, пока MP4 нет, почему не перематывает (`Visual.videoNote`: «готовлю перемотку… В первый раз
    AFO скачает ffmpeg (~86 МБ)», «без перемотки: …»). `SEEKABLE_BYTES`, `videoSeekable`, `videoFps`, `videoSource`
    ушли. Тест — `test_the_studios_player_goes_to_any_frame_and_keeps_none` (вместо GIF 8×8 48.7г): настоящий MP4 —
    тесты ffmpeg не запускают, `mjpeg_mp4` пишет тот же контейнер (ISO MP4, время кадра в таблице) с кадрами JPEG Qt,
    каждый своего цвета (ffmpeg стенда читает его: 12 кадров, 1,5 с); перемотка к 5, 2, 9, 0, 11 — показан кадр того
    цвета (кадр из `videoSink`), время, повтор после последнего, Студия скрыта — `source` пуст; на старом коде — MP4 не
    просится.
  - ✓ 48.12.4 (окно, чат): карточка `toolVideo` (`ToolCalls.qml`) — тот же `VideoPlayer` и `VideoControls` под вызовом:
    копия чата (`data/blobs`) кадр за кадром без хранения, пока хаб не сделал её MP4 (`Visual.showVideo` → `chatVideos`
    — {mp4, note} по sha256), потом MP4 с паузой, перемоткой и временем; размер карточки — по кадру ролика
    (`VideoPlayer.frame`); чат скрыт — ролик отпущен. Тест —
    `test_a_chats_video_card_plays_on_the_same_player_and_keeps_no_frames` (на старом коде — MP4 не просится; там
    `AnimatedImage` хранил все кадры в полном размере и перемотки не было).
  - ✓ 48.12.4б (окно, память): замер без моделей (процесс на вариант, `psutil` private, 6 с показа, 420 точек):
    ролик 960×960×73 — старая карточка (`AnimatedImage`, кэш) +280 МиБ, WebP без кэша +26, новый плеер над MP4 +165;
    1280×704×49 — старый +192, новый +158; MJPEG 64×64 — +13. Разница — аппаратное декодирование: FFmpeg Qt по
    умолчанию берёт карту (d3d11va) — +178 МиБ, на процессоре +74 (ядер 2–24 — 118–165 с картой, то есть не потоки).
    Окно и так рисует процессором, чтобы видеопамять оставалась моделям (D3), — видео теперь тоже:
    `use_software_rendering` ставит `QT_FFMPEG_DECODING_HW_DEVICE_TYPES=,` — список без устройств (пустое значение
    Windows выбрасывает — проверено: +174; на `none` окно стенда при старте писало в журнал «Unknown hw device type»),
    если человек не задал своё. Тест — `test_the_window_decodes_a_video_on_the_cpu`: плеер в своём процессе, начатом
    как окно, — «No HW decoder found» и ни слова о неизвестном устройстве.
  - Полный прогон после 48.12.1–4б (без `tests/test_computer.py`, 2026-11-16): 1281 тест, все прошли. Сборка для живой
    проверки — `build\dist\AFO-Setup-0.1.13.exe` 92,00 МиБ (до 48.12 — 85,16), проверки папки: imports, окно без
    предупреждений QML, «player: ok». На стенде окно собранной программы — `D:\AFO-stand48\stand\window_build.py`
    (изоляция `window.py`, `build\AFO\python\pythonw.exe -m app`). Шаг 5 (живая проверка) — за пользователем.
  - ✓ 48.12.6 (сборка, до выпуска — слово пользователя; найдено при 48.12): README (обе) говорят, что тексты лицензий
    библиотек — рядом с ними, а колёса Qt (PySide6-Essentials, -Addons, shiboken6) несут только
    `LicenseRef-Qt-Commercial.txt`. `installer/qt-license.txt` — какие файлы, версия 6.12.0, где исходники, что LGPL 3
    опирается на GPL 3 (её текст — `LICENSE` AFO) и текст LGPL 3 (взят у pyte, он его несёт) — `qt_licences` кладёт в
    `licenses` каждого из трёх, RECORD его называет; FFmpeg — с 48.12.1 (`ffmpeg-license.txt`). Тест —
    `test_qts_licence_lies_beside_each_qt_library`.
  - ✓ 48.12.7 (окно, живая проверка п. 1, 2026-11-16): ролик 960×960 — первая сцена, потом белое, ползунок идёт.
    Разбор по кадрам: 1) MP4 хаба цел — кадры 0, 1, 2, середина и последний (ffmpeg стенда → PNG) сходятся с кадрами
    WebP, как их накладывает Qt (среднее и отличие от первого — в 1–2 из 255), на глаз — сцена; так у всех шести
    роликов стенда. «Сохранить как MP4» белого не отдавало ни с какого коммита. 2) окно — программный граф сцены (D3)
    `VideoOutput` не рисует вовсе (он рисует шейдерами карты): снимок окна — один цвет фона все 2,5 с, а `videoSink`
    получает верные кадры (~300 цветов); так и при декодировании процессором, и картой (8e12f6c ни при чём); через
    графический API (RHI) тот же ролик виден. Первая сцена — WebP в `AnimatedImage`, пока хаб делал MP4. Пусто — с
    48.12.3 (`4c5b35f`, Студия) и 48.12.4 (`404244b`, карточка чата): тесты 48.12 смотрели в `videoSink`, не на
    картинку. Починка — `app/ui/video_surface.py`: `VideoSurface` (`QQuickPaintedItem`, QML `import AFO.Video`) —
    свой `QVideoSink` берёт кадры плеера, последний рисуется `QPainter` по форме кадра, держит один кадр; `frameSize` —
    форма карточки чата; `VideoPlayer.qml` — он вместо `VideoOutput`. Для этого в программе Python-модуль Qt Multimedia
    (`PySide6/QtMultimedia.pyd`, 566 КиБ; грузит лишь то, что в программе уже есть) — в `PLAYER`; проверка папки
    (`PLAYER_CHECK`) смотрит на нарисованное: кадр в две краски, окно рисует процессор (со старым `VideoOutput` — «the
    player drew no frame»). Замер (как окно: программный граф, процессор декодирует, 420 точек, ~25 кадров в секунду,
    6 с): 960×960 — +63 МиБ (без рисования +62), 13% ядра (11); 1280×704 — +66 (+61), 20% (15). Тесты:
    `test_the_studios_player_goes_to_any_frame_and_keeps_none`,
    `test_a_chats_video_card_plays_on_the_same_player_and_keeps_no_frames` — кадр смотрят на снимке окна (`drawn`):
    кадр из середины не одного цвета (у кадров `mjpeg_mp4` тёмная полоса) и
    не первый, перемотки — по цвету нарисованного (на старом коде: Студия — отличие от первого 0,0, карточка — один
    цвет); `test_each_qt_module_the_programs_code_imports_is_in_the_program` (на старом `PLAYER` — нет `QtMultimedia`);
    `test_a_videos_mp4_has_each_frame_as_the_webp_lays_it` (`tests/test_ffmpeg.py`, настоящий ffmpeg из PATH; нет его —
    пропуск): WebP как у движка (кадры меньше холста, прозрачные края, наложение на прежний) → MP4 хаба: середина не
    одного цвета и не первый кадр, половины первого и все квадраты на месте. На старом коде он проходит — пересборка
    цела; кадры без наложения (сброс к фону) он ловит — проверено.
  - Полный прогон после 48.12.7 (без `tests/test_computer.py`, 2026-11-16): 1284 теста, все прошли. Сборка для
    повторной живой проверки (п. 1 и 2) — `AFO-Setup-0.1.13.exe` 92,13 МиБ (+0,12 — `QtMultimedia.pyd`), проверки
    папки прошли («player: ok» — по нарисованному кадру); её Python и её `app` на ролике стенда 960×960 рисуют сцену
    (~260 цветов) и в окне Windows, не только offscreen.
  - ✓ 48.12.8 (окно, живая проверка п. 1–5 прошла, 2026-11-16; два недочёта плеера). 1) Ролик стартовал дважды: ~1 с
    кадры, потом с начала — окно играло WebP, пока хаб делал MP4 по первому показу, затем MP4 с начала. Теперь хаб
    делает MP4 сразу после съёмки (`_run_video` → `_mp4_now`), если ffmpeg уже есть: первый (~86 МБ) скачивается при
    первом показе — окно попросит, — а не перед ответом модели в чате. Ролик чата получает свой MP4 до того, как
    модель слышит «снято»: копия MP4 задания рядом с копией чата (`_chat_mp4`, имя — sha256, как у `attachments.keep`).
    Пока MP4 нет (старые ролики, первый без ffmpeg) — первый кадр WebP стоит, подпись «готовлю перемотку…»; MP4 не
    сделать (нет сети) — `videoMp4` и `chatVideos` отдают сам WebP, он играет без перемотки, как до 48.12. 2) Перемотка
    дёргалась. Замер на ролике стенда 960×960, как играет окно (программный граф, декодирует процессор,
    `VideoSurface`): переход в середину на паузе — 15–20 мс с одним опорным кадром (x264 ставит его раз в 250 —
    у роликов стенда он один, кадр 0), ~11 мс с опорным каждым; оба быстрее кадра. Причина другая: ползунок просит время
    на каждое движение мыши — экраны этого компьютера 200–240 Гц, движение каждые ~4 мс, — и каждое новое
    `setPosition` бросало недоделанное: протяжка через ролик за 1,9 с — 2 кадра, отставание до 1,5 с (с опорным каждым
    кадром — 48 кадров, до 0,6 с). Теперь `VideoPlayer.seek` держит у плеера одно время: следующее — когда пришёл кадр
    прежнего (или через 250 мс), последнее из попрошенных; ползунок стоит на нём (`position` — `wanted`). С этим — 66–67
    смен кадра на ~66 кадров пути, ползунок назад не прыгает, отставание — медиана 41 мс (опорный один) и 27 мс
    (каждый), не больше 144 мс. Опорный каждый кадр тоже взят (`-g 1`): MP4 втрое больше (ролик 3 с 960×960 — 2,3 МБ
    вместо 0,76). MP4, сделанные раньше, остаются с одним опорным — перемотка в них тоже ровная (41 мс). Файлы: п. 1 —
    `hub/visual.py`, `app/ui/visual_view.py`, `app/ui/qml/VideoPlayer.qml`; п. 2 — `hub/ffmpeg.py` и тот же
    `VideoPlayer.qml`. Тесты (на старом коде падают все): `test_a_videos_mp4_is_made_as_it_is_filmed_and_a_chats_card_has_it_at_once`
    (MP4 не было); в тестах Студии и карточки чата — `stands_still` (WebP движка, кадр — цвет: на старом коде
    нарисованы цвета 0…7) и `begins_once`; `test_the_slider_dragged_to_the_middle_shows_the_frames_on_its_way`
    (настоящий ffmpeg, аргументы хаба, 960×960, мышь каждые 4 мс от начала до середины: не меньше 12 кадров по пути из
    36, отставание не больше 0,4 с, средний кадр не позже 0,3 с после остановки; на старом коде — 1 кадр);
    `test_a_video_whose_mp4_cannot_be_made_plays_its_webp`; `-g 1` и все кадры опорные — `test_a_webp_into_mp4`,
    `test_a_videos_mp4_has_each_frame_as_the_webp_lays_it` (на старом — 1 из 9).
  - Полный прогон после 48.12.8 (без `tests/test_computer.py`, 2026-11-16): 1287 тестов, все прошли.
- Стабилизация — список этапа (слово пользователя 2026-11-15; сам этап и порядок — по его слову):
  - где окно говорит, что фоновая работа ждёт (строка подбора, строка установки «ждёт пробного запуска»), назвать
    причину словами: «ждёт: запущена игра <имя>» (48.9б3). Больше пары строк: `card.game` должен отдавать имя игры,
    `job.why` подбора и слова пробы — нести его, окно — показывать; не делалось. У пробы слова без имени есть с
    48.9б5 («ждёт: на видеокарте игра»); имя игры и подбор — открыто.
    ✓ Сделано 2026-11-26 вместе с пунктом «найдено при 45.5» ниже (шаги 3–4 там): проба — «ждёт: на видеокарте игра
    Hades2», подбор — «Жду: на видеокарте игра Hades2 — замер начнётся, когда её закроют.».
  - ✓ 48.9б5 (было «мешает человеку»): «Пробный запуск» по кнопке при открытой игре грузил модель рядом с игрой, а
    ответ потом не брался (48.9б4), строка — «ждёт пробного запуска» без слов (снимок окна 2026-11-16). Теперь модель
    не грузится, строка говорит «ждёт: на видеокарте игра», проба ждёт тишины.
  - тяжесть «ломает функцию»: второе «Добавить файл…» сразу за первым не получило задания (плавающее падение
    `test_an_ollama_model_is_named_by_ollama_not_by_its_file` в полном прогоне после 48.9б3; отдельно прошёл 7 раз из
    7). Причина не установлена: ответ хаба в том прогоне не сохранился.
  - найдено при 53.9: `tests/test_ui.py::test_the_models_sheet_answers_at_once_while_the_hub_is_slow` в полном
    прогоне не уложился в предел — пауза окна 0,255 с при 0,25; отдельно прошёл 3 раза из 3. Плавающий по времени;
    причина не искалась.
  - найдено при 53.16: `tests/test_together.py::test_unload_puts_a_trial_off_and_the_persons_unattended_work_waits_for_them`
    падает и отдельно, и на коде до этапа (4dfbc21): после «Продолжить» проба так и остаётся «ждёт». На
    видеокарте в это время — Epic Games Launcher и его оверлей; моя догадка — хаб принимает их за игру, не
    проверено. В полном прогоне за ним упали ещё пять тестов того же файла и завис шестой — отдельно проходят.
  - тяжесть «мешает человеку» (слово пользователя 2026-11-19, ролик «ночной город» после 53.9): «звук дождя слышно
    как будто из старой советской динамики или наушнике». Причина найдена (53.10): так снимает звук сама модель
    видео — узкая полоса, выше 8 кГц ничего. Сделано шагами 53.11–53.15 (слушатель и замена плохого звука сцены
    сделанным), ролик собран заново и отправлен (53.16); закрывается его словом.
  - Порция 1 «Стабилизации» — агенты и облако (слово пользователя 2026-11-21 «Порция 1»): шесть пунктов ниже,
    найденных на этапе 61, подряд, без его слова между ними, один отчёт; каждый шаг — свой коммит и тест, падающий на
    прежнем коде; весь pytest — в конце порции; в GitHub — ничего. На вопрос, что облачный координатор знает о задаче
    проекта «только локально», ответа не было — взят совет: только чем она кончилась.
    ✓ Порция сделана (шаги 1–6, 2026-11-21). Весь pytest — 1426 из 1435 за 46 мин. Не прошли: `test_i18n` —
    русское имя роли в новом сообщении шага 6 без пометки (помечено `# i18n: keep`, тест проходит); три
    `tests/test_snapshot.py` — «Edge drew no picture of the page», и отдельно тоже: это пункт «найдено при 57.5»
    ниже, порции не касается; `test_paths` и `test_search[ripgrep]` — только в worktree, как в 57.5 и 59.5; два
    `test_an_autonomous_run_at_the_test_window` (в окно напечаталась лишняя буква) и ожидание части «select» у
    `test_replace` (60 с) — отдельно проходят.
  - Порция 2 «Стабилизации» — подбор и ускорение (слово пользователя 2026-11-22 «Да, начинай» на план из семи
    шагов): пункты «найдено при 3а», «при 3б» (оба), «при 3в», «при 4» и два «при составлении плана 0.1.15» — о
    «Ускорить» второй модели и о черновике после установки — ниже, подряд, без его слова между ними, один отчёт;
    каждый шаг — свой коммит и тест, падающий на прежнем коде; весь pytest — в конце порции; в GitHub — ничего.
    Черновик, который помог (шаг 4, совет плана): остаётся, пока стоит модель, которой он помог.
    ✓ Порция сделана (шаги 1–7, 2026-11-22). Весь pytest — 2026-11-25, один прогон вместе с удалением из «Студии»
    (без `tests/test_computer.py`): 1447 из 1449. Не прошли только `test_paths` и `test_search[ripgrep]` — они
    падают только в worktree, как в 57.5, 59.5 и порции 1. Первый прогон 2026-11-22 оборвался с концом сессии.
  - Порция 3 «Стабилизации» — окно и загрузки (слово пользователя 2026-11-27 «Сперва исправления» и «Начни» на план
    из семи шагов; его жалоба того же дня — второй AFO в трее — первой): пункты ниже, подряд, без его слова между
    ними, один отчёт; каждый шаг — свой коммит и тест, падающий на прежнем коде; весь pytest — в конце; в GitHub —
    ничего. Шаг 1 (смена языка и «Остановить хаб» не закрывают окно) — догадка не подтвердилась, кода нет; шаги 2–7
    сделаны: автозапуск другой копии AFO, «Повторить» в «Студии», ролик на паузе в трее, «готовлю видео…»,
    рассуждение Kimi-VL, начатые куски после перезапуска хаба.
    Весь pytest (без `tests/test_computer.py`, 2026-11-27) — 1457 из 1460. Не прошли `test_paths` и
    `test_search[ripgrep]` (только в worktree) и `test_folders_and_sites_for_the_agent_in_the_window` — отдельно 3 из
    3, пункт «найдено в конце порции 3» ниже.
  - Порция 4 «Стабилизации» — семнадцать жалоб 2026-11-27 (ниже; слово пользователя того же дня «запиши. и мы будем
    начать исправление сначало от самого критечиского» на план из девяти шагов): от самого вредного, подряд, без его
    слова между шагами, один отчёт; каждый шаг — свой коммит и тест, падающий на прежнем коде; весь pytest — в конце;
    в GitHub — ничего. Шаги:
    1. (п. 6) Цель не теряет работу, когда контекст полон. Ответ, обрезанный концом контекста (`length`), не молчит:
       модели — записка, что места не хватило и что повторить короче, по частям; окну — «обрезано». Свёртка заранее
       (предложение пользователя): когда контекст заполнен примерно на 60 %, ходы цели, кроме двух последних, — по
       строке: изменённые файлы, команды и их итог, слово проверки, последние слова модели; договор цели и план —
       целиком. Сводку пишет хаб сам, без модели (совет; другого пользователь не выбрал). Сворачивать пачкой, а не
       каждый ход: после свёртки модель перечитывает весь контекст. При том же пороге внутри хода — старый вывод
       команд и прочитанные файлы строкой. Проверка с настоящей моделью на стенде — по его слову.
    2. (п. 1) «Режиссёр»: модель, которая пишет сценарий, выбирается на вкладке (поле фильма `director`); без модели
       «Собрать сценарий» не нажимается и говорит, что выбрать.
    3. (п. 11) Видео в чате играет, пока готовится MP4; сперва — воспроизвести.
    4. (п. 4) Полоса цели обновляется сразу: начало хода, шаги, «проверка» снимается вовремя, после переподключения.
    5. (п. 2) Полоса цели не налезает на чат и карточку разрешения, длинное прокручивается, почему ждёт — целиком.
    6. (п. 5) Прокрутка: лист установок и «Студия» не пересобирают списки на каждый шаг загрузки и рисования; журнал
       окна пользователя — только чтение: где окно было занято.
    7. (п. 10) Слова абзаца не растут, пока ответ пишется.
    8. (п. 8) «Картинка | Видео» видно всегда; у вида без модели — кнопка поставить.
    9. (п. 14) «Улучшить…» и «Звук фильма» — скорость и сколько осталось; эти загрузки — в «Установках».
    Потом — своими планами: п. 3 (проекты карты на выбор; совет — по умолчанию только проекты чата), 7 (модель видит
    свою страницу), 13 (настройки моделей картинок и видео), 15 («Звук» в «Студии»). Вопросы о п. 2 и 16 (что именно,
    снимок) — без ответа.
    Сделаны все девять шагов (у каждого ✓ под своим пунктом «Разведки» ниже). Шаг 6 вышел не таким, как в плане:
    журнал окна указал на видео в чате, а не на списки — лист установок замерен (~15 мс на секунду загрузки) и не
    тронут. Не проверено живой моделью: шаги 1 и 4. Весь pytest (без `tests/test_computer.py`, 2026-11-27) — 1466 из
    1469. Не прошли `test_paths` и `test_search[ripgrep]` (только в worktree) и
    `test_the_card_names_what_always_covers_and_says_the_chat_read_others_text` — пункт «найдено в конце порции 4» ниже.
  - Порция 5 «Стабилизации» — остаток семнадцати жалоб 2026-11-27 (слово пользователя 2026-11-28 «Как я сказал начни
    с критически», затем «Да, начинай» на план из шести шагов): от самого вредного, подряд, без его слова между
    шагами, один отчёт; каждый шаг — свой коммит и тест, падающий на прежнем коде; весь pytest — в конце. Шаги:
    1. (п. 6, 4) Цель на настоящей модели: доходит до конца, когда контекст заполняется; полоса цели — сразу.
       Видеокарта — после `nvidia-smi`; занята — шаг откладывается.
    2. (п. 7) Модель видит свою страницу: инструмент проверки страницы в чате, проекте и цели — Edge без окна,
       текстом: ошибки консоли, правила CSS, отброшенные браузером, блоки за краем и нулевого размера, на двух-трёх
       ширинах; модели с картинками — и снимок.
    3. (п. 3) Карта проектов на выбор: список с галочками в «Контексте чата»; по умолчанию — проекты чата и связанные
       с ними, и у прежних чатов (совет; на вопрос пользователь ответил «Да, начинай»).
    4. (п. 13) Настройки моделей картинок и видео: шаги, сила подсказки, негатив, зерно; «как было».
    5. (п. 15) «Аудио» в «Студии»: голос по тексту, музыка, звуки — отдельными файлами, список, плеер, «Сохранить
       как…».
    6. Мелочи: картинка в чате — в размер показа; загрузка частей — в строке внизу окна (О2); готовые части звука и
       «Удалить» — в «Установках» (Т).
    Вопросы о п. 2 и 16 — без ответа.
    Сделаны все шесть шагов (у каждого ✓ под своим пунктом «Разведки» ниже; коммиты `94b272a`, `855c898`,
    `0fe1706`, `da68771`, `f9c66e4`, `7cb760e`). Весь pytest (без `test_computer.py`) — 1481 проверка, упала одна:
    счёт переключателей «Студии» (переключатель длины «Аудио» считался двумя) — исправлено (`6746724`), она и
    соседние проверки «Студии» прошли. Не проверено вживую: шаги 2–6 в окне пользователя, «Аудио» и свои настройки
    моделей на настоящих моделях (их на стенде нет, скачивать не разрешалось; явного «да, загружай» не было — живая
    проверка шага 1 шла по «Да, начинай» на план). Новые находки — в DirectorIssues (проблемы 44, 45; рекомендации
    П2, С2): описания музыки и звуков по-русски, скорее всего, хуже; неудачные значения настроек моделей не
    предупреждаются.
  - Порция 6 «Стабилизации» — открытое, что мешает в работе (вопрос пользователя 2026-11-28 «Какие исправления
    остались», затем «Да, составь» и «Да, начинай» на план из шести шагов с двумя выборами по совету: «Быстрее» —
    16 тыс., пакеты Node — ссылкой на папку проекта). Подряд, без его слова между шагами, один отчёт; каждый шаг —
    свой коммит и тест, падающий на прежнем коде; весь pytest — в конце. Не входят: первый ролик при занятой карте
    (исправлен 2026-11-20, «Сбой первого ролика», ждёт проверки в окне) и ход «Цели» в очереди карты в окне (сделано
    в порции 4, `bfd8eff`). Шаги:
    1. `hub/fit.py`: у запроса, который не входит в окно, старые вызовы инструментов теряют длинные аргументы (тело
       `write_file`, строки `edit_file`) — запиской, сырые блоки провайдера — прочь; последние сообщения — целиком.
    2. Работа без человека на локальной модели (ход «Цели», агент, судья) ждёт между своими запросами, пока идёт
       локальный ход его чата, — словами; чат, который раздал задачи и ждёт их, её не держит.
    3. Отметка «принимает инструменты» у локальных моделей (по шаблону чата; слово пользователя в настройке модели
       главнее) — в списке моделей; в чате с проектом — предупреждение, если модель их не принимает или у неё меньше
       16 тыс. контекста.
    4. Пресет «Быстрее» — 16 тыс. контекста вместо 8 (записанные настройки не меняются).
    5. Проверки проекта на Node в копии задачи: `node_modules` копии — ссылка на папку пакетов проекта; удаление
       копии её не трогает (тест на настоящем git).
    6. «llama-swap не отвечает» после смены контекста — повторить на стенде (свой llama-swap, маленькая модель после
       `nvidia-smi`), затем исправить или записать увиденное.
    Сделаны все шесть шагов (у каждого ✓ или запись под своим пунктом «Разведки» ниже; коммиты `2a71121`, `bba5ecd`,
    `4688e88`, `f805148`, `2cbb222`). Шаг 6 — без кода: на стенде не воспроизвелось ни с подставным llama-server
    (пока на карте шла игра), ни с настоящей Qwen3-VL 8B после неё. Весь pytest (без `test_computer.py`,
    2026-11-28) — 1485 прошли, 8 пропущены, упавших нет. Не проверено: шаги 1–5 в окне пользователя и с его
    моделями. Новые находки (записи ниже, «найдено при шаге … порции 6»; по слову пользователя 2026-11-29 — и в
    `DirectorIssues.md`, проблемы 46–50, решения Р42–Р46, рекомендации Т2–Ц2): смена настроек запуска посреди ответа
    обрывает его без слова; строка листа «Модели» «llama-swap не отвечает» стоит до следующего действия; пакеты,
    которые поставит задача, лягут в проект; модель прежнего «Быстрее» не отмечена ни одним пресетом; отметка «с
    инструментами» — только по шаблону.
  - Порция 7 «Стабилизации» — найденное аудитом п. 16 и жалоба 2026-11-29 о картинке в чате (слово пользователя
    2026-11-29 «Да, начинай» на план из шести шагов; на вопросы о картинке ответа не было — шаг 5 по совету). Подряд,
    без его слова между шагами, один отчёт; каждый шаг — свой коммит и тест, падающий на прежнем коде; весь pytest —
    в конце. Контекст двух урезанных моделей (`gemma4-12b`, `qwen3.5-2b-q8_0`) не трогается: это его config.yaml.
    Шаги:
    1. «Сохранить» редактора в «Проектах» передаёт вкладку (`Editor.check(key)`); тест — настоящий щелчок в окне,
       файл на диске меняется.
    2. Проба при установке пережидает «group is shutting down» llama-swap и пробует снова с теми же настройками, не
       урезая контекст.
    3. Формат, которого движок AFO не читает (ROCm и т. п.), — «не для этой видеокарты» в поиске и в листе
       установки; установить нельзя.
    4. Пока часть модели на Hugging Face закрыта, «Установить» не нажимается; рядом — «Проверить снова».
    5. Щелчок по картинке в чате открывает её крупно в самом чате; там же «Сохранить как…» и «Нарисовать по ней»
       (это — в «Студию»).
    6. Почему продолжение загрузки после паузы иногда стоит в «скачивается» — найти; найдётся — исправить.
    Сделаны все шесть шагов (у каждого ✓ под своим пунктом ниже: «найдено при аудите п. 16», «Жалоба пользователя
    2026-11-29», пункты 1, 2 и 4 аудита п. 16; коммиты `2b2ff15`, `7033713`, `41bbb15`, `dd0f79d`, `b41c586`,
    `4d42489`). Шаг 6 нашёл причину: забранная часть куска забиралась снова до своего первого байта — по кругу.
    Весь pytest (без `test_computer.py`, 2026-11-29) — 1494 проверки, одна пропущена, упавших нет. Два теста окна,
    которые днём ждали «trialwait (на видеокарте игра javaw)», в нём прошли: игра к тому времени ушла с карты. Не
    проверено: шаги 1–5 в окне пользователя и с его моделями. Новые находки — в `DirectorIssues.md` (проблемы 51–53,
    решения Р47–Р52, рекомендации Ч2–Щ2): две копии AFO с одним llama-swap; формат, которого нет в списках, по имени
    не узнаётся; две модели пользователя остались с урезанным контекстом.
  - Порция 8 «Стабилизации» — открытое из TechDoc, DirectorIssues и аудита хаба 2026-11-10 (вопрос пользователя
    2026-11-30 «Следующий этапы исправления ?», затем «Начни порцию 8. И ещё можешь проводить проверки сам» на план из
    семи шагов). Подряд, без его слова между шагами, один отчёт; каждый шаг — свой коммит и тест, падающий на прежнем
    коде; весь pytest — в конце. Проверки в окне и на стенде с настоящими моделями (после `nvidia-smi`) — по его
    слову «можешь проводить проверки сам»; его `data/` и чаты не трогаются, в GitHub — только по его слову. Шаги:
    1. Смена языка (`QuickApp.restart`, `app/ui/main.py`) не закрывает окно, пока в редакторе несохранённые правки, —
       спрашивает, как «Выход». Не подтвердилось (запись под жалобой 2026-11-27 о второй AFO в трее, п. 2): правки
       не теряются — черновики, «восстановлено»; кода нет.
    2. Копия AFO при выходе не останавливает llama-swap, которым пользуется другая копия (п. 3 аудита п. 16;
       DirectorIssues, проблема 51).
    3. Смена настроек запуска модели, пока она отвечает: лист «Модели» предупреждает или ждёт конца ответа;
       оборванный ответ чат помечает «ответ оборван» («найдено при шаге 6 порции 6»; проблема 46).
    4. Снимок версии файла — через временный файл и `os.replace`, при чтении сверяется sha256; «Сравнить с текущим»
       не читает файл больше предела (аудит #8, #9 — «Открытое из аудита хаба» ниже).
    5. Пакеты, которые поставит задача в копии проекта на Node, не меняют проект до «Принять» («найдено при шаге 5
       порции 6»; проблема 48). Для npm не подтвердилось (запись под «найдено при шаге 5 порции 6»): npm сам убирает
       ссылку и ставит пакеты в копию; кода нет.
    6. Экран агента: под карточкой разрешения низ экрана прокручивается в вид («Найдено проходом по всем
       переключателям окна», `AgentView.qml`).
    7. Мелочи: модель прежнего «Быстрее» сказана словами, новое — одним нажатием (проблема 49); строка листа «Модели»
       «llama-swap не отвечает» гаснет, когда он снова отвечает (проблема 47); аудит #10 (два `connect` одного
       MCP-сервера) и #11 (`secret_file` вне цикла событий). Сделано — первые два (✓ под «найдено при шаге 6
       порции 6» и «найдено при шаге 4 порции 6»), #10 и #11 (✓ в «Открытое из аудита хаба»).
    Сделаны все семь шагов: пять с кодом (у каждого ✓ под своим пунктом; коммиты `0380a0d`, `a085ed0`, `f7774bd`,
    `4c69e7c`, `6902f9e`, `38c6cd6`, `6ddfed7`), два — не подтвердились, без кода (шаг 1 — `ad8cc68`, шаг 5 —
    `637ea37`). Каждый тест с кодом на прежнем коде падает. Живые проверки: шаг 3 — на стенде с настоящим llama-swap;
    шаг 2 — на компьютере пользователя только поиск (его хаб на 8766 найден), без остановки. Весь pytest (без
    `test_computer.py`, 2026-11-30) — 1503 проверки, одна пропущена, упавших нет. Не проверено: шаги 2, 3, 6 и 7 в окне
    пользователя и с его моделями; yarn и pnpm в копии задачи (их нет на этом компьютере). Записи — в
    `DirectorIssues.md` (решения Р53–Р60; проблемы 46, 49, 51 решены, 47 — отчасти, 48 — для npm не подтвердилась;
    рекомендации Т2, Х2, Ч2 сделаны, У2 — наполовину, новая Э2 — «Продолжить» у оборванного ответа). Новых проблем
    нет. Из аудита хаба 2026-11-10 открытым ничего не осталось, кроме трёх пунктов, отложенных пользователем.
  - Порция 9 «Стабилизации» — три пункта аудита, отложенные пользователем, рекомендации Ш2, Ц2, Э2, Щ2 и Ф2 и
    проверки без видеокарты (вопрос пользователя 2026-11-30 «какие следующие проблемы», затем «да начниай. и ещё
    сдлеай отложенные задачи. ещё нужно сделать все тесты кроме который требуют видеокарту» и «Да, скачивай тоже» на
    план из десяти шагов). Подряд, без его слова между шагами, один отчёт; каждый шаг с кодом — свой коммит и тест,
    падающий на прежнем коде; весь pytest — в конце. Шаги:
    1. Удаление чата посреди ответа: хаб сперва останавливает ответ и ждёт его конца (не дольше нескольких секунд),
       запись в удалённый чат пропускается без ошибки в журнале (`hub/api/conversations.py` `delete_conversation`,
       `hub/chat.py`).
       ✓ Подтвердилось: удаление ставило «Стоп» (через `agents.cancel` → `chat.cancel`) и сразу удаляло чат, а ответ,
       кончаясь мгновением позже, писал свой кусок в чат, которого нет, — `sqlite3.IntegrityError: FOREIGN KEY
       constraint failed` в `store.add_message`, «chat run … crashed» в журнале, `chat.error` окну. Теперь хаб помнит
       задачу ответа каждого чата (`ChatService._answers`, `_launch(conversation_id, …)`), удаление ждёт её конца
       (`ChatService.ended`, до `STOP_WAIT_S` 10 с; не кончилась — предупреждение в журнале и удаление); ответ,
       чей чат всё же удалён под ним, кончается тихо (`_gone`: строка в журнале, без `chat.error`) — и у Claude Code
       тоже. Тест `tests/test_together.py::test_deleting_a_chat_mid_answer_ends_the_answer_before_the_chat_goes`
       (настоящий хаб в uvicorn, подставной llama-swap, который замолкает посреди ответа, поток событий окна): на
       прежнем коде — `IntegrityError` в журнале.
    2. Удалён чат задачи из пачки `delegate_tasks`: её строка — «отменена» со словами, что чат удалён, координатор
       узнаёт (`hub/agents.py` `_record_end` ищет строку по `run_id`, который удаление чата обнуляет).
       ✓ Подтвердилось на коде до шага 1: строка «running» под давно кончившим координатором. Шаг 1 (удаление ждёт
       конца ответа) снял это, когда задача успевает остановиться; теперь её конец говорит почему
       (`AgentService.chat_deleting` → `_why`, `CHAT_DELETED` «its chat was deleted» — в `detail`), а задачу, что не
       остановилась за время ожидания, хаб помечает «cancelled» с теми же словами до удаления, пока строка находится
       (`chat_deleted`), и говорит окну (`run.tasks`); время ожидания — `ChatService.end_wait_s`. Тест
       `tests/test_agents.py::test_a_batch_task_whose_chat_is_deleted_is_cancelled_on_the_board` (успела и не
       успела); на коде до шага 1 — «running».
    3. «Стоп» окна, когда у хаба для чата ничего не идёт (`cancelled` ложь): окно снимает «занято» и перечитывает
       чат (`app/ui/controller.py` `stop`).
       ✓ Подтвердилось: ответ хаба `stop` не читал — чат, чей `chat.done` окно пропустило, оставался «занят», Enter
       в нём снова жал «Стоп». Теперь `cancelled` ложь у занятого чата — `_run_ended`, живая строка убирается, чат
       перечитывается (`openChat`): сохранённый хабом ответ на экране. Тест (окно на настоящем хабе)
       `tests/test_together.py::test_stop_when_the_hub_has_no_answer_going_on_frees_the_chat`: на прежнем коде чат
       остаётся «занят».
    4. Формат модели — из самого файла (Ш2): перед скачиванием открытого репозитория — таблица тензоров первого
       файла по сети, тип, которого движок AFO (b11899) не знает, — «не для движка AFO», установка не начинается.
       ✓ Типы — из `ggml/include/ggml.h` на теге b11899: `GGML_TYPE_COUNT` 43; 4, 5, 31–33, 36–38 убраны из файлов
       GGUF (`common/gguf.py` `TYPE_COUNT`, `REMOVED_TYPES`; `tensor_types` читает таблицу тензоров — из файла или
       первых байт загрузки). `hf.tensor_types` — заголовок по сети (как `hf.header`, до `HEADER_LIMIT`, словарь тоже —
       несколько МБ); `Installer._unread_types` при «Установить» модели чата — после проверки закрытого репозитория:
       убранный тип — «формат весов, который llama.cpp больше не читает», тип за пределом сборки — «формат весов,
       которого движок AFO не знает», когда llama.cpp в config.yaml — проверенная сборка или старше (или его ещё нет:
       мастер ставит проверенную); у сборки новее — пропускается (она может знать тип). Не прочлось (сеть, закрытый,
       не GGUF) — как раньше: скажет проба. Модели картинок (sd.cpp, своя ggml) — не трогались. Тест
       `tests/test_model_install.py::test_a_variant_whose_weights_the_engine_does_not_read_is_refused_before_its_download`
       (подставной Hugging Face, файлы с таблицей тензоров, сборка — настоящая папка `b11899-cuda-13` /
       `b12445-cuda-13` с llama-server.exe): на прежнем коде установка начиналась. Подставной Hugging Face не тратит
       свой разовый обрыв (`break_after`) на чтение заголовка — обрыв для загрузки.
    5. Проба инструментов (Ц2): кнопка у модели — один короткий запрос с инструментом через llama-swap; итог
       («вызывает», «пишет вызовы текстом», «не вызывает») — вместо отметки по шаблону. Ждёт тишины карты, как проба.
       ✓ Сделано не совсем по плану: проба — кнопка человека, как «Проверить» (`gpu_card.BUTTON`, ранг 1): идёт сразу
       и ждёт, только пока карта занята от чатов (съёмка «Студии»), — ждать тишины, как фоновая проба установки, для
       нажатой кнопки было бы странно. `hub/tool_probe.py` (инструмент `get_time` без аргументов, просьба его вызвать;
       вызов с id `text_call_…` — найденный хабом в тексте, 61.6), `POST /v1/models/tool_probe` (только окно), итог —
       в таблице настроек хаба (`models.tool_probe`); `GET /v1/models` кладёт его в `capabilities` (`tools_tried`,
       `tools`), если человек сам не задал «Инструменты». Окно: в листе модели под «Инструменты» —
       «Проверить вызовом» и слова итога (`ModelSetup.probeTools`, `toolsProbe`), в выборе модели — «· вызовы
       текстом». Тесты (настоящий хаб, подставной llama-swap, что вызывает сам, пишет вызов текстом или не вызывает):
       `tests/test_together.py::test_a_model_is_asked_whether_it_calls_tools_and_the_mark_says_what_it_did` и
       `::test_the_tools_probe_button_in_a_models_sheet` (окно); на прежнем коде пути нет (404). С настоящей моделью
       не проверялось — видеокарта (слово пользователя). Проверено позже с настоящими — «Живая проверка с настоящими моделями (2026-11-30)» ниже.
    6. «Продолжить» у оборванного ответа (Э2): модель дописывает тот же ответ с места, где он оборвался; продолжение
       приклеивается к нему же, не новым сообщением.
       ✓ «Приклеивается» — для человека и модели, не в базе: сообщения только добавляются (D14, триггер
       `messages_append_only`). Продолжение — своё сообщение, в первом текстовом блоке которого — `goes_on` (id
       оборванного; `hub/gateway/base.py` `GOES_ON`, `hub/chat.py` `_going_on`); запрос модели (`_to_prompt`) и окно (`rows.rows_for`,
       `rows.joined`) берут два как один ответ: текст целиком, вызовы и строка под ним — продолжения. Хаб:
       `POST /v1/conversations/{id}/continue` (только окно) → `ChatService.resume` — последнее сообщение чата должно быть
       ответом с `broken_off` (иначе 409), отвечает та же модель, новый контекст не пишется. Локальной модели запрос
       кончается оборванным ответом — llama.cpp b11899 сам продолжает последний ответ ассистента (`prefill_assistant`
       по умолчанию); облачной, и серверу, что такой запрос не принял (один раз), — просьба словами (`GO_ON_NOTE`).
       Окно: под последним оборванным ответом — «Продолжить» (`AssistantMessage.qml` `continueAnswer`, роль строки
       `broken`); нажатая, строка становится живой и идёт дальше со своего текста (`Controller.continueAnswer`,
       `_going_on`). Тесты (настоящий хаб, подставной llama-swap, что обрывает ответ):
       `tests/test_together.py::test_a_broken_off_answer_goes_on_in_the_same_answer` (локальная, облачная, сервер без
       продолжения) и `::test_the_continue_button_writes_a_broken_off_answer_on_in_its_row` (окно, мышь); на прежнем
       коде пути нет. С настоящей моделью не проверялось — видеокарта. Проверено позже с настоящими — «Живая проверка с настоящими моделями (2026-11-30)» ниже.
       Хвост, найден после шага (`929beb1`): судья цели (`judge.last_words`) и итог запуска агента
       (`agents._last_answer`) читали последнее сообщение ассистента одно — после «Продолжить» это только дописанный
       хвост. Теперь оба читают `gateway/base.last_answer`: последний ответ с текстом вместе с оборванными, от которых
       он продолжен. Тест `tests/test_together.py::test_the_last_answer_a_goal_and_a_run_read_is_whole_after_continue`;
       на прежнем коде — только хвост.
    7. Контекст двух моделей пользователя (Щ2): `gemma4-12b` 8192 → 16384, `qwen3.5-2b-q8_0` 16384 → 32768 —
       через его хаб, как запись листа «Модели», когда ни одна из них не отвечает (его слово — «сделай отложенные
       задачи» на совет «скажите, и сделаю я»).
       ✓ 2026-11-30 13:31, кода нет: его хаб (checkout, 0.1.18, порт 8766 по `data\hub.json`), `PUT
       /v1/llama/models/{id}` `{"changes": {"context": N}}` — как пишет лист «Модели»; перед этим llama-swap не держал ни
       одной модели (`/running` пуст), занятых чатов у хаба не было. Обе правки llama-swap перечитал (`verified`),
       каталог хаба говорит 16384 и 32768; в `config.yaml` — `-c 16384` / `-c 32768` и `context` в metadata, копии
       прежнего — `config.yaml.bak-2026-11-30-133126` и `-133128`. Модели не загружались (видеокарта — его слово).
    8. yarn и pnpm в копии задачи (Ф2): yarn 1.22.22 и pnpm 12.23.0 с registry.npmjs.org — во временную папку сессии,
       после проверки удаляются (его слово «Да, скачивай тоже»); меняют пакеты проекта — исправить для них.
       ✓ Подтвердилось — для обоих, по-разному. Проба (`pm_junction.py` во временной папке сессии; «проект» с
       `node_modules\tiny`, «копия» с junction на неё, без сети): yarn через ссылку **удалил** у проекта `tiny`, которой
       нет в package.json копии, и положил туда свои пакеты и `.yarn-integrity`; pnpm `tiny` не тронул, но записал к
       проекту `.pnpm`, `.modules.yaml`, свой файл состояния и новые пакеты. Ссылку, в отличие от npm, не убирает ни
       один. Исправлено проще, чем в Ф2: не копией всей `node_modules` (дорого, а у pnpm внутри — свои junction на
       проект), а как делает npm сам — перед командой, что меняет пакеты (npm, pnpm, bun: install, add, ci, update,
       remove…; yarn: install, add, remove, upgrade, import и голый `yarn`; `sandbox.PACKAGES_CHANGED`), в копии задачи
       хаб снимает ссылку (`sandbox.own_packages` перед терминалом в `commands.execute`): команда ставит в свою папку
       копии, у проекта всё как было; модель читает почему; ссылка у этой копии больше не ставится (`_UNLINKED`).
       Команда, что пакетов не меняет (`yarn run lint`, `npm test`), — ссылку не трогает. Следствие то же, что у npm:
       у копии свои пакеты появятся, когда команда их скачает. bun не проверялся (его нет). Тест
       `tests/test_together.py::test_a_package_command_in_a_tasks_copy_leaves_the_projects_packages` (yarn, pnpm;
       настоящий git, терминал хаба; сами yarn и pnpm — когда есть на компьютере): на прежнем коде с настоящими
       yarn 1.22.22 и pnpm 12.23.0 в терминале хаба — ссылка цела, они пишут через неё. Скачано больше обещанного:
       pnpm 12 тянет свою программу под Windows (`@pnpm/exe.win32-x64`, ~30 МБ). pnpm положил своё хранилище в
       `%LOCALAPPDATA%\pnpm` мимо настройки, yarn — пустую `%LOCALAPPDATA%\Yarn\bin`: удалены вместе со скачанным.
    9. Проверки в окне на стенде — то из порций 6–8, где не нужна настоящая модель (ответы — подставной
       llama-swap); настоящие модели, «Аудио» и ролики — нет (его слово: «кроме который требуют видеокарту»).
       ✓ 2026-11-30, 9 проверок из 9, без предупреждений QML (`window9.py` в папке `live9` временной папки сессии):
       окно (offscreen, настоящий QML, мышь) на хабе кода этой ветки в uvicorn — события по настоящему WebSocket, чего
       в тестах окна нет (`start_events=False`), — и второй настоящий llama-swap (его `llama-swap.exe`, порт 8799,
       свой `swap9.yaml`) над подставным llama-server (продолжает ответ с его конца, на пробу с одним инструментом
       зовёт его сам); все `LOCALCHAT_*` — свои, его AFO (8766) и llama-swap (8080) не тронуты. Лист «Модели»: у
       модели с 8192 и q8_0 — «Сейчас — прежнее „Быстрее“…» и «Поставить новое» (шаг 7 порции 8); «Проверить
       вызовом» — «Проба: модель вызывает инструменты сама.» (шаг 5). Чат отвечает, в листе пишется пресет — сначала
       вопрос «Модель сейчас отвечает» (шаг 3 порции 8); «Записать сейчас» — llama-swap перезапускает модель, у ответа
       «ответ оборван…» и «Продолжить»; нажатая — тот же ответ дописан до конца, одна строка, без «оборван», и так же
       после нового открытия чата (шаг 6). llama-swap остановлен — запись говорит «Записано, но не проверено:
       llama-swap не отвечает…»; запущен снова — строка сменилась на «…llama-swap снова отвечает…» (шаг 7 порции 8).
       Снимки — `live9\shots`. Не на стенде, а только тестами окна (offscreen, настоящий QML и мышь, без живых
       событий): «Сохранить» редактора, картинка в чате, формат «не для этой видеокарты» и закрытая модель в листе
       установки (порция 7), экран агента под карточкой разрешения (шаг 6 порции 8), «Стоп» без ответа (шаг 3);
       выход при второй копии AFO (шаг 2 порции 8) — только тестом хаба. Подставная модель обучена на 16 тыс.,
       поэтому «Баланс» в листе совпал с «Быстрее» (оба 16384, q8_0) — так и должно быть.
    10. Все тесты, кроме требующих видеокарту: весь pytest вместе с `tests/test_computer.py` (раньше не входил) и
        нагрузочные (`-m stress`).
        ✓ 2026-11-30: весь pytest (с `tests/test_computer.py`, 12 проверок) — 1529 прошли, одна пропущена (нет
        ripgrep, `tests/test_search.py`), упавших нет. Нагрузочные (`-m stress`, 14 мин 42 с) — 12 прошли, 5 упали; на
        коде до порции (`origin/main` `1977fd7`, те же три файла стенда, 9 проверок) — те же 5 с близкими числами, так
        что не от порции: самый долгий кусок раскраски 1 МБ в просмотрщике и редакторе — 16,1–17,9 мс при пределе 16;
        индекс символов 20 000 файлов с нуля — 135–170 с при пределе 20; наблюдатель — `history.changed` не пришёл за
        3 с тишины (5000 версий сохраняются дольше; `hub/history.py` не менялся с 26.2); прокрутка настроек — 2000 мс,
        то есть кадра за 2 с не было (`tests/stress/test_scroll.py` `frames`). Подставной клиент стенда (`FakeClient`)
        не знает `claude_code_limits` (20.3) и `gpu` (43) — ошибки в журнале, не падения. Компьютер в это время был
        занят (javaw — около трети процессора, видеокарта 64 %, 10 ГБ): стенд, обещанный на ~3 мин, шёл почти 15.
        Найденное — ниже, «найдено при шаге 10 порции 9».
    Сделаны все десять шагов: семь с кодом (у каждого ✓ под своим шагом; коммиты `5a4d850`, `b769bbe`, `4515bc4`,
    `8fd1218`, `3b944ee`, `0eb56db` с хвостом `929beb1`, `43c3264`), шаг 7 — без кода, в настройках пользователя
    через его хаб (`77e800f`), шаги 9 и 10 — проверки; план — `0bf349e`, мелочи линтера в тестах — `1f67b8f`,
    `b7d63be`. Каждый тест с кодом на прежнем коде падает. Не проверено: всё — с настоящими моделями (его слово — без
    видеокарты); bun в копии задачи (его нет). На компьютере пользователя изменено: контекст двух его моделей (шаг 7,
    прежний файл — две копии `.bak`); yarn и pnpm скачаны для шага 8 и удалены вместе со следами. Записи — в
    `DirectorIssues.md` (решения Р61–Р68; проблемы 48, 50, 52, 53 решены; рекомендации Ф2, Ц2, Ш2, Щ2, Э2 сделаны;
    новые проблемы 54 и 55, рекомендации Ю2 и Я2).
  - найдено при шаге 10 порции 9 (2026-11-30): нагрузочный стенд устарел — 5 из 17 проверок падают и на коде до
    порции (шаг 10 выше). Сделать: подставному клиенту стенда — `claude_code_limits` и `gpu`; прокрутка настроек —
    выяснить, почему кадра нет (лист короче своей рамки? не тот `sheetFlick`?), и чинить тест или окно; пределы
    раскраски, индекса символов и наблюдателя — перемерить на свободном компьютере (`nvidia-smi`, загрузка
    процессора) и только тогда решать, медленно ли это на деле. DirectorIssues — проблема 55, рекомендация Я2.
  - Живая проверка с настоящими моделями (2026-11-30; вопрос пользователя «какие следующие проблемы», затем
    «Проверка с моделями» и «Да, загружай» на план из пяти частей): то, что порции 6–9 видели только на подставных.
    Стенд: хаб кода ветки в uvicorn (8798; данные — `live10\data` временной папки сессии, все `LOCALCHAT_*` свои,
    автоподбор выключен `tuning.set_auto`, `installer.drives` — папка стенда), свой llama-swap (8799, `swap10.yaml`:
    четыре блока моделей из config.yaml пользователя как есть, его llama-server b11899, веса читаются, где лежат), окно
    offscreen — настоящий QML и мышь (`window10.py`). Его AFO (8766) и llama-swap (8080) не тронуты, его `data/` и
    чаты не читались; перед загрузкой `nvidia-smi` — 1 %, 1,8 ГБ; после — модели выгружены, стенд остановлен, ключи
    `HKCU\Software\AFO-tests\live9`, `live10` (стенды) удалены.
    1. «Проверить вызовом» (шаг 5 порции 9): qwen3.5-2b-q8_0 и gemma4-12b — «вызывает инструменты сама» (8 и 11 с),
       qwen2.5-coder-14b-instruct-abliterated-q3_k_xl — «пишет вызовы текстом» (8 с), llama3.1-8b-text-q4_k_m —
       «не вызвала» (132 с — ниже, «найдено при живой проверке»); в выборе модели — те же метки.
    2. Чат с проектом, «Доверенный», «создай файл» (шаг 3 порции 6): у первых трёх предупреждения нет, файл создан
       (`write_file`; у qwen2.5-coder — вызов из текста, 61.6); у llama3.1-8b-text — «…не умеет вызывать
       инструменты…», файла нет. Проба и дело совпали у всех четырёх; gemma4-12b — 269 с и пустой ответ (ниже).
    3. Длинный чат с проектом при окне 16 тыс. (шаг 1 порции 6, `hub/fit.py`): qwen3.5-2b-q8_0 с `-c 16384` на
       стенде — пять файлов по 133–218 строк, 7–11 с на ход; пятый запрос — `shortened: 2` (вход 10 535 токенов
       против 11 432 у четвёртого), ошибок нет, на вопрос — имена всех пяти. gemma4-12b не справилась (ниже).
    4. «Продолжить» (шаг 6 порции 9; обрыв — записью «Баланс» в листе, сперва его вопрос — шаг 3 порции 8):
       qwen3.5-2b — оборван на «45. Лягушка», продолжение с « - амфибия…» до 80, 6 с; gemma4-12b — оборван на
       «24. Сова — мудрая ночная охотница», продолжение с «.» до 80, 21 с. Оба — один ответ без «оборван», после
       нового открытия чата тот же; предупреждений QML нет. llama.cpp b11899 продолжил с конца ответа сам
       (`prefill_assistant`), просьба словами не понадобилась.
    5. Формат из файла на настоящем Hugging Face (шаг 4 порции 9; `format10.py`, хаб в процессе, без llama-swap):
       `bartowski/Llama-3.2-1B-Instruct-GGUF` `Q4_0_4_4` — типы [0, 14, 31] (31 убран), «Установить» — 422 «формат
       другой сборки llama.cpp — движок AFO его не читает» (проверка по имени, порция 7, сработала раньше; таблица
       тензоров говорит то же); `Q4_K_M` — [0, 12, 14], читается; ничего не скачано.
    Не проверялось: «Продолжить» облачной модели (ключа на стенде нет); работа без человека рядом с чатом (шаг 2
    порции 6).
  - найдено при живой проверке 2026-11-30: проба вызова без предела ответа (`hub/tool_probe.py`: `stream_chat` без
    `max_tokens`) — модель, что не останавливается (llama3.1-8b-text — модель продолжения текста), пишет до конца
    контекста: 132 с вместо нескольких; итог верный. Предлагается: предел ответа пробы — несколько сотен токенов.
    DirectorIssues — проблема 56, рекомендация А3.
  - найдено при живой проверке 2026-11-30: gemma4-12b (файл Ollama, `-c 16384`, выборка — умолчания llama.cpp) в
    работе с инструментами. (а) После `tool_result` один раз — 13 780 токенов до `length`, в потоке ни текста, ни
    размышлений: окно 4,5 мин пусто, ответ пустой. Девять повторов того же тела запроса (снято с хаба,
    `live10\bodies\2.json`) — 10 токенов «Файл … создан» за 0,3 с: редко. (б) `write_file` длинного файла:
    llama.cpp отдаёт аргументы без `path`, в конце `content` — `""",path:` (похоже, модель закрыла строку тройными
    кавычками, а не своим `<|"|>`); «`path` must be…», модель повторяет — за один ход 503 с четыре неудачных вызова
    и два «[AFO hub] Your last answer was cut off», файла нет; `/completion` того же запроса — повтор строк до
    предела. Это модель и её выборка; со стороны хаба — нет предела ответа шага у локальной модели, пустой ответ на
    `length` не сказан словами, тот же неудачный вызов не останавливается. DirectorIssues — проблема 57,
    рекомендация Б3.
  - Порция 10 «Стабилизации» — находки живой проверки 2026-11-30 (слово пользователя «Да, исправляй» на А3 и Б3).
    Сделана 2026-11-30 в ветке `claude/afo-new-features-cdbf39` (коммиты `b0e8360`…`4697ad6`) и в `main` не попала:
    аудит внутренних ошибок шёл от `3a4fdee`, раньше неё. Перенесена сюда 2026-12-03 по слову пользователя
    «Перенести порцию 10» — каждый шаг заново сведён с нынешним кодом, его тест снова падает на прежнем.
    Подряд, без его слова между шагами, один отчёт; каждый шаг с кодом — свой коммит и тест, падающий на прежнем коде;
    весь pytest — в конце. Шаги:
    1. А3: ответ пробы вызова — не длиннее `PROBE_TOKENS` (1024: хватает и думающей модели на «low»); упёрлась, не
       вызвав, — «не вызывает».
       ✓ `hub/tool_probe.py` `PROBE_TOKENS` 1024 — `max_tokens` запроса пробы у локальной модели (если провайдер его
       берёт; `probe(…, local=)` из `POST /v1/models/tool_probe` по `locality`); облачной — без предела: её провайдеру
       может понадобиться место под бюджет размышлений. При переносе: проба теперь идёт через `_Counted` (расход и
       бюджеты, аудит внутренних ошибок) — он отдаёт и `accepts` шлюза. Тест
       `tests/test_together.py::test_the_tools_probe_asks_a_local_model_for_a_short_answer` (настоящий хаб в uvicorn,
       подставной llama-swap: слова до `length` без вызова — «не вызывает», вызов — «вызывает»): на прежнем коде в
       запросе нет `max_tokens` («assert None == 1024»).
    2. Б3, предел шага: у локальной модели в чате с проектом один ответ — не длиннее четверти её окна (от 2048 до 8192
       токенов), если человек не задал свой `max_tokens`; длинный вызов, упёршийся в него, — как и прежде, `CUT_CALL`
       («частями»). Чат без проекта и облачные модели — как были.
       ✓ `hub/chat.py` `step_tokens(window)` — четверть окна модели в пределах `STEP_TOKENS` (2048…8192; окно не
       известно — `STEP_WINDOW` 16384): в `setup` `_run` — `max_tokens` локальной модели, когда у чата видны проекты,
       провайдер его берёт и человек не задал свой. Окно 16 тыс. — 4096 токенов (~1,5 мин у gemma4-12b на 50 т/с
       вместо 4,5). Тест `tests/test_together.py::test_a_local_models_answer_in_a_chat_with_a_project_has_a_limit`
       (настоящий хаб в uvicorn, подставной llama-swap, тело запроса): с проектом — предел, без проекта — нет, свой
       `max_tokens` человека (777) — его; на прежнем коде предела нет.
    3. Б3, слова: ответ без текста, упёршийся в предел, — в окне не «обрезано по лимиту» под пустой строкой, а «модель
       ничего не написала и упёрлась в предел — похоже, зациклилась».
       ✓ `app/presenter.py` `answer_meta(…, said=)`: ответ без текста и без вызова, кончившийся `length`/`max_tokens`
       (и не остановленный человеком), — «ничего не написано до предела длины — модель, похоже, зациклилась;
       попробуйте ещё раз или другую модель» вместо «обрезано по лимиту»; `said` — из строки при `chat.done`
       (`Controller`) и из сообщения при открытии чата (`rows.assistant_row`). Перевод — в `common/locale/en.json`.
       Тест `tests/test_ui.py::test_an_answer_that_wrote_nothing_up_to_its_limit_says_the_model_looped` (живая строка
       и открытый заново чат; с текстом, с вызовом, остановленный — как раньше): на прежнем коде — «обрезано по
       лимиту».
    4. Б3, повтор: тот же инструмент второй раз подряд с той же ошибкой — ход останавливается, окну — словами, что и
       почему.
       ✓ `hub/chat.py` `failures(calls, results)` — (инструмент, его аргументы, ошибка) неудачных вызовов шага, кроме
       не запущенных из-за «Стоп» (`NOT_RUN`); строковый аргумент длиннее `LONG_ARGUMENT` (200 знаков) — текст,
       который модель пишет, а не то, о чём вызов, и в сравнении он «…»; `_answer_tools` теперь отдаёт свои результаты.
       Тот же вызов с той же ошибкой в двух шагах с инструментами подряд (заметки хаба между ними, `CUT_CALL`, не в
       счёт) — `GatewayError` словами: «Модель второй раз подряд получила ту же ошибку от {tool}: «{error}». Ход
       остановлен — попробуйте другую модель или скажите ей, что изменить.» (окну — `chat.error`; перевод —
       `en.json`). Работа без человека («Цель», `limits.autonomous`) — не останавливается: у неё свои пределы шагов,
       времени и денег и свой судья. Другая ошибка, удачный вызов или вызов о другом (иные короткие аргументы) — новая
       попытка, счёт сначала. Почему аргументы: первый вариант сравнивал только (инструмент, ошибка) и остановил
       `tests/test_agents.py::test_a_batch_is_checked_before_anything_starts` — начальник шлёт два разных неверных
       пакета (пустой и из девяти задач) и слышит одни и те же слова «`tasks`: a list of 1 to 8 tasks»; это две
       разные попытки, не застревание. А gemma4-12b на живой проверке слала четыре записи с одними короткими
       аргументами (`project`, без `path`) и каждый раз другим текстом файла (5–9 тыс. знаков) — это одна и та же.
       Тест `tests/test_together.py::test_the_same_failing_call_twice_in_a_row_ends_the_turn_in_words` (хаб, сценарий
       модели: пять раз `write_file` без `path`, текст каждый раз длиннее): `chat.error` с этими словами после двух
       запросов; на прежнем коде — пять неудачных записей и `chat.done`. Попутно: первый прогон связанных тестов
       завис на 4,5 часа и был остановлен; повтор с `-o faulthandler_timeout=240` прошёл за 18 минут без зависаний
       (221 из 222, упал тест агентов выше) — где висел первый, не установлено.
    5. Живая проверка на gemma4-12b (стенд, как 2026-11-30): длинный файл — ход кончается за минуты, а не за восемь, и
       говорит почему; проба llama3.1-8b-text — за секунды.
       ✓ 2026-11-30, на коде ветки после `d8ae532` (стенд: `window10.py` в папке `live10` временной папки сессии; свой
       llama-swap на 8799, AFO (8766) и llama-swap (8080) пользователя не тронуты, его `data/` и чаты не читались;
       `nvidia-smi` перед загрузкой — 1,7 ГБ, 2 %, игр нет; после — стенд остановлен, на карте 1,7 ГБ, ключ
       `HKCU\Software\AFO-tests\live10` удалён). Два прогона:
       (1) `P T L` с одним большим файлом: проба llama3.1-8b-text-q4_k_m — «не вызвала инструмент» за 14 с вместе с
       загрузкой модели (было 132 с), в выборе модели — «без инструментов»; gemma4-12b в чате с проектом,
       «Доверенный», «создай файл» — `write_file`, файл есть, 13 с, ответ словами (в прошлый раз — 269 с и пустой
       ответ: тот редкий сбой, в этот раз его не было); большой файл — 97 строк за 22 с.
       (2) `L` — пять больших файлов подряд на gemma4-12b (16 тыс.): первые три записаны (94, 64, 82 строки; 38–60 с
       на ход; к третьему `shortened: 1`); в четвёртом и пятом она снова теряет `path` — и ход кончается после второй
       такой записи: 50 и 42 с вместо 503 с, в журнале хаба «got the same error from write_file twice in a row»,
       в окне — строка «Ошибка» со словами «Модель второй раз подряд получила ту же ошибку от write_file:
       «`path` must be a file's path inside the project». Ход остановлен — попробуйте другую модель или скажите ей,
       что изменить.». После этого чат отвечает; но на «перечисли созданные файлы» gemma называет все пять, хотя
       четвёртого и пятого нет: её неудачные записи в истории есть, она их не учла — это модель, не хаб. Предел шага
       (шаг 2) на стенде не достигнут (самый длинный ответ шага — 1700 токенов при пределе 4096), пустого ответа у
       предела в этот раз не было — то и другое проверено только тестами; что запрос к llama-swap несёт
       `max_tokens`, на стенде не смотрелось (стенд тел запросов не пишет) — это проверяют тесты на настоящем HTTP.
       После переноса в `main` (2026-12-03) живая проверка не повторялась: перенесён тот же код, кроме того, что проба
       идёт через `_Counted` (шаг 1) — это проверяет тест на настоящем HTTP.
    Сделаны все пять шагов: в ветке — 2026-11-30 (`b0e8360`…`4697ad6`, весь pytest там — 1533 прошли, 1 пропущен), в
    `main` перенесены 2026-12-03: план — `5e832be`, шаги с кодом — `3a0ed97`, `10ab4f1`, `0325fe2`, `78dd8ef`; каждый
    тест на прежнем коде падает по существу. Весь pytest после переноса (`--ignore=tests/test_computer.py`, под сторожем
    зависания) — одним прогоном за 62 минуты, без зависаний и сбоев: прошли 1731, пропущен 1, упавших нет. Не проверено
    на настоящей модели: предел шага, достигнутый в деле, и подпись пустого ответа у предела — только тестами;
    gemma4-12b с выборкой, что советуют для Gemma (часть Б3). Записи — в `DirectorIssues.md` (решения Р117–Р119;
    проблема 56 решена, 57 — отчасти; рекомендации А3 и Б3 сделаны, у Б3 — кроме выборки). В GitHub — 2026-12-04
    (`main` — `59469ef`), в выпуске 0.1.18.5.
  - найдено при 45.5 (2026-11-25, стенд): очередь видеокарты AFO не видит чужую модель на карте — модель, которую
    держит другой llama-swap (у пользователя — его AFO на 8080 с gemma-4-26B, 15,8 ГБ), не игра, и проба Strata
    пошла рядом с ней: Windows вытеснила gemma из памяти карты, ответ Strata оборвался. Теперь это хотя бы не
    «установлена при 0 т/с», а словами (45.5 (2)). Нужно решение: ждать, пока чужой процесс не отпустит большую часть
    карты, как ждёт игру, или говорить «на видеокарте другая модель — проба будет медленной или оборвётся».
    Решение пользователя 2026-11-26 — «Ждать, как игру» (на план из пяти шагов; чаты и «Студия» человека не меняются:
    то, что он запускает сам, идёт сразу). Разведка: чужую модель не видно по двум причинам — любой `llama-server.exe`
    по имени считался своим движком AFO (`OWN_ENGINES`), а при одной видеокарте без встроенной графики программы на
    карте не смотрелись вовсе (`seen` — только при `two`): там не видно и игр. И счётчики Windows по программам
    завышены: на карте пользователя без моделей — dwm 7,1 ГБ и оверлей NVIDIA 3,6 ГБ по ним, 1,5 ГБ по самой карте
    (`nvidia-smi`; у программ C+G память там «N/A»).
    ✓ 1 (`5295f10`). Чьё на карте: свои процессы AFO — этот хаб и всё, что он запустил, и llama-swap на порту AFO
    (`processes.listener`) со всем, что запустил он (`own_pids`; llama-swap человека, которым пользуется AFO, — тоже
    свой); у каждой программы — `afo_mib` и `other_mib` (по `pid_mib` счётчиков). Карта своей памяти от 2 ГБ
    (`CARD_MIB`) смотрится и одна; переводить программы — только при двух, список в окне без двух скрыт. Тесты —
    настоящие процессы: два «llama-swap», которых тест не запускал, с движком под каждым, один на порту AFO; на прежнем
    коде падают.
    ✓ 2 (`fef033d`). Что ещё на карте (`GpuCard.other`, было `.game`; `gpu_prefs.on_card`): игра — по имени; чужая
    модель — программа, что работает на карте (`WORKS_ON_CARD`: движки моделей, CUDA, Python), не AFO, держит по
    счётчику от 2 ГБ (`OTHER_GIB`), и сама карта это подтверждает: всё занятое минус своё AFO больше запаса рабочего
    стола на 2 ГБ. Тишина фоновой работы и `Played` (вердикт рядом с ней не берётся) считают её как игру. Тест: подбор
    ждёт рядом с чужим llama-server (15,8 ГБ) и идёт, когда тот выгрузился; свой движок с тем же именем и счётчик,
    которого карта не подтверждает, — не держат.
    ✓ 3 (`fcd5d33`). Проба — и по кнопке — с чужой моделью на карте ничего не грузит и ждёт тишины; строка: «ждёт:
    видеокарту занимает llama-server — 15,8 ГБ», у игры — её имя. Слова, что проба написала, помнятся по заданию
    (`_card_said`) — убираются, когда карта её, хотя теперь в них имена.
    ✓ 4 (`9ab7e49`). Подбор: в задании — что держит карту (`card`), строка листа «Модели» называет и говорит, когда
    начнётся замер.
    Без моделей, только чтением (2026-11-26): на карте пользователя `on_card` — ничего (занято 1,6 ГБ, dwm и оверлей
    по счётчикам — 7,2 и 3,6 ГБ), llama-swap пользователя на 8080 по порту — свой. Весь pytest после шагов 1–4 —
    1452 из 1454 (не прошли только `test_paths` и `test_search[ripgrep]`, они падают только в worktree); до него, в
    прогоне трёх файлов, один раз упал `test_strata.py::test_a_strata_model_installed_tried_and_removed` — отдельно,
    всем файлом, повтором и в полном прогоне проходит; что было, не сохранилось (плавающий, под нагрузкой).
    ✓ 5 — живая проверка (2026-11-26, по слову пользователя «Да загружай»). Стенд `D:\AFO-stand48\stand45`: хаб 8797 с
    кодом этой копии и его llama-swap 8813; «чужая программа» — отдельный llama-server из `D:\AFO-stand48\foreigncard`
    на 8821, запущенный руками, с Qwen2.5-7B Q4_K_M целиком на карте (4,7 ГБ). Без неё `on_card` — ничего. С ней
    стенд назвал её: «llama-server, 4,7 ГБ». Проба той же модели по кнопке «Пробный запуск» ничего не загрузила и
    полторы минуты писала «ждёт: видеокарту занимает llama-server — 4,7 ГБ»; программу закрыли — через 3 с надпись
    ушла, после 180 с тишины проба пошла и ответила (155,6 т/с). «Подобрать» с ней на карте ждал (`card`:
    llama-server 4,7); закрыли — замер начался в ту же секунду и сохранился («same»: настройки фонового подбора после
    пробы уже лучшие; ngram — 166,8 т/с).
    ✓ 6 — найдено этой проверкой и исправлено. Программы на карте смотрятся раз в 30 с, а занятое на карте — сразу:
    чужая модель ушла — занятое упало, карта «свободна», работа пошла; своя модель AFO загрузилась — занятое выросло,
    а последний взгляд наблюдателя (до 30 с назад) ещё называет чужую, и `Played` счёл, что та пришла во время работы.
    На стенде проба отложила свой ответ и снова написала «ждёт: видеокарту занимает llama-server — 4,7 ГБ» — о своей
    же модели. У настоящего хаба то же в окне до 30 с: «Подобрать» сразу после ухода чужой модели выбросил бы замер,
    проба по кнопке отложилась бы. Теперь `Played` считает только взгляд, сделанный после начала работы
    (`GpuCard.looked`; `Watcher.looked` — время перед взглядом, ставится вместе с состоянием, без `await` между ними).
    Тест `test_the_trial_s_own_model_is_not_read_as_another_s_that_has_just_left` (через настоящий `Watcher.check`):
    на прежнем коде проба остаётся «trialwait». Тест игры во время пробы теперь говорит, что наблюдатель взглянул.
    Сам стенд: хаб, собранный руками без `gpu_interval_s`, смотрел на карту только по запросу — потому на первой пробе
    это было так заметно; во втором прогоне — 30 с, как у `python -m hub`. И стенду не был задан его диск: фоновый
    подбор скачал черновую модель (Qwen2.5 0.5B) в `E:\AFO\models\drafts` — папку моделей AFO пользователя — и сам её
    удалил (не помогла); файлов пользователя это не коснулось: по журналу его хаба там был только другой черновик, и
    того уже нет. Не видно по-прежнему: программа с незнакомым именем, что держит карту CUDA (не из `WORKS_ON_CARD` и
    не Python); новая чужая модель — до 30 с (`CHECK_S`).
    Весь pytest после исправления (без `tests/test_computer.py`, 2026-11-26) — 1453 из 1455; не прошли только
    `test_paths` и `test_search[ripgrep]` (только в worktree).
  - найдено при 61.4: проверки проекта на Node (`package.json`) не находятся — копия задачи без `node_modules`.
    Нужно решение: ставить их в копию (`npm ci` — сеть и время на каждую задачу) или давать копии пакеты проекта
    только для чтения.
    ✓ Шаг 5 порции 6 (2026-11-28, решение пользователя по совету — ссылкой на папку проекта; закрывается его
    словом). `sandbox.link_packages`: при создании копии (`ensure`) её `node_modules` — junction на папку пакетов
    проекта (`_winapi.CreateJunction`, прав не нужно), если у проекта есть `package.json` и `node_modules`, а git
    копии её не берёт (`git check-ignore -q node_modules/` — с косой чертой: правило `node_modules/` о
    несуществующем пути без неё молчит); не берёт — ссылки нет, копия помнится (`_UNLINKED`). `discard` сперва
    убирает ссылку (`unlink_packages`: `os.rmdir` junction — только её): git 2.55 `worktree remove --force` в неё не
    заходит, но оставляет её и с ней папку копии (проба 2026-11-28); `shutil.rmtree` (3.14) её тоже не проходит.
    `checks.found` предлагает скрипты проекта `lint`, `typecheck`, `type-check`, `test` (`npm.cmd` — не npm.ps1,
    который PowerShell может не дать запустить по своей политике; npm-ное «no test specified» — не тест), когда
    пакеты на месте, git их не берёт и npm на этом компьютере. Риск, названный пользователю: пакеты, которые задача
    поставит сама, лягут в папку проекта. Тест —
    `tests/test_sandbox.py::test_a_node_projects_copy_gets_its_packages_and_removing_the_copy_leaves_them`
    (настоящий git, junction и npm: `npm test` в копии видит пакет проекта, ссылка — не изменение копии, после
    `discard` и после `rmtree` пакет проекта на месте, проект без правила в `.gitignore` — без ссылки и без
    проверок); на прежнем коде проверок нет.
  - найдено при 61.1 (по коду): облачный координатор получает на доске ответ задачи и имена поменянных ею файлов и
    тогда, когда её агент (локальная модель) работал с проектом «только локально» (D10) — `board`, `_batch_task`.
    Содержимое правок с 61.1 ему не показывается; ответ и имена — как прежде.
    ✓ Порция 1, шаг 1 (2026-11-21). Утекало в трёх местах, не в одном: доска пакета, задание облачной задачи, которая
    ждала такую (`_batch_task` дописывает ответы тех, кого она ждала), и ответ одиночного `delegate_task`
    (`AgentService.delegate`). Теперь облачной модели о задаче, чей запуск работал с проектом «только локально»
    (`local_names` — проекты разговора запуска с `cloud_ok` ложь), говорится только чем она кончилась и
    `LOCAL_ANSWER`: «it worked with «proj» - local-only (D10): its answer, files and checks are not shown to a cloud
    model; the user sees them in AFO» — без ответа, файлов, слов проверки и судьи. Локальному координатору — всё, как
    было; окно показывает всё. Файл — `hub/agents.py` (`board(…, hidden)`, `_board_of`, `_batch_task`, `delegate`).
    Тест — `tests/test_agents.py::test_a_cloud_model_is_not_told_what_a_local_only_projects_task_found` (облачный
    координатор: доска, зависимая облачная задача, `delegate_task`; локальный — всё видит); на прежнем коде падает.
  - найдено при 61.7 (по коду): снимки страниц в разговоре координатора идут модели с каждым следующим запросом
    (`_to_prompt`), а она не знает, видит ли картинки та, что отвечает. Запасная модель (D39), которая их не видит,
    получит их всё равно — llama-server без проектора откажет запросу. Инструмент дан только видящей модели.
    ✓ Порция 1, шаг 4 (2026-11-21). Так же было с картинками, которые прислал сам пользователь: модель, выбранная
    в чате позже, или запасная получала их все. Теперь `_pictures_for` перед каждым запросом (`_steps`; и в оценке
    цены, `_upper_cost`) снимает картинки, если у отвечающей модели `vision` — ложь (слово поставщика или отметка
    пользователя); на их месте — слова: у снимков — `SNAPSHOTS_UNSEEN`, у сообщения — `PICTURES_UNSEEN` («the
    pictures sent with this message are not shown: this model does not take pictures»). Модель, о которой не
    известно, видит ли она, получает их, как прежде. Файл — `hub/chat.py`. Тест —
    `tests/test_attachments.py::test_a_model_that_sees_no_pictures_is_not_sent_those_in_the_chat` (видящая модель
    падает, отвечает запасная, которая не видит; и снимки страниц); на прежнем коде запасной уходит картинка.
  - найдено при 61.9 (вживую): архитектор даёт задаче критерий словами, а модели для «Проверки цели» нет —
    задача сделана, но кончается `escalated` («проверить некому»). Хаб мог бы сказать это до начала пакета
    (`check_batch` / `_criteria`) или в описании `delegate_tasks`: без судьи — только команды и `{checks: true}`.
    ✓ Порция 1, шаг 6 (2026-11-21). `_judge_ready` (`hub/agents.py`, из `delegate_many` после `_criteria`): у задач
    с критериями словами нет модели роли «Проверка цели» — пакет не начинается, координатору: «nothing started: the
    criteria in words of 'w' need a model to check them, and none is set for the role «Проверка цели» … give such
    tasks commands or {"checks": true} as criteria, or none and judge their answers yourself»; судья есть, но не
    может видеть проекты задачи (облачный, а проект «только локально», D10; Claude Code) — так же, словами
    `judge.check_model`. Тест — `tests/test_agents.py::test_a_task_that_never_passes_needs_a_person` (прежде ждал
    задачу «w» с «проверить некому» в конце; теперь первый пакет отказан, второй идёт; и облачный судья); на
    прежнем коде пакет с «w» запускается.
  - найдено при 61.9 (вживую): вызов, чьи аргументы — сломанный JSON (`{"__invalid_json__": …}`,
    `hub/gateway/openai_compat.py` 450), `delegate_tasks` отвечает «`tasks`: a list of 1 to 8 tasks» — модель не
    узнаёт, что дело в JSON. Ответ должен называть причину: аргументы вызова — не JSON.
    ✓ Порция 1, шаг 5 (2026-11-21). Беда была шире `delegate_tasks`: любой инструмент запускался со сломанными
    аргументами наугад (`list_files` — вовсе без них). Теперь `_answer_tools` такой вызов не запускает, а отвечает
    `NOT_JSON`: «not done: this call's arguments are not valid JSON (слово разборщика: где и что): начало текста, как
    прислан - call it again with one JSON object» (`_not_json`). Метка сломанного вызова — одна на хаб,
    `INVALID_JSON` в `hub/gateway/base.py`; её ставят `openai_compat` и `openai_responses`. Файлы — `hub/chat.py`,
    `hub/gateway/base.py`, `openai_compat.py`, `openai_responses.py`. Тест —
    `tests/test_tools.py::test_a_call_whose_arguments_are_not_json_is_told_so` (`delegate_tasks` с оборванным JSON и
    `list_files` с лишней запятой); на прежнем коде `list_files` выполняется.
  - найдено при 61.9 (вживую): «Проверить» у ключа OpenRouter говорит «ключ работает», когда ключ просрочен —
    проверка лишь читает список моделей (`_try` → `list_models`), а он у OpenRouter открыт и без ключа; первый же
    запрос модели получает 401 («API key expired»). Проверять надо запросом, которому нужен ключ (`/api/v1/key`).
    ✓ Порция 1, шаг 2 (2026-11-21). `OpenRouterProvider.check_key` — `GET /api/v1/key` с ключом: не 200 — отказ
    словами `describe` и самого OpenRouter («openrouter: the API key was rejected (401): API key expired»); 200 —
    дальше список моделей, как было. `_try` (`hub/api/connections.py`) зовёт `check_key` у поставщика, у которого он
    есть. Файлы — `hub/gateway/cloud_openai.py`, `hub/api/connections.py`. Тест —
    `tests/test_connections.py::test_an_expired_openrouter_key_does_not_pass_the_check` (подставной OpenRouter: список
    открыт, ключ просрочен, потом рабочий); на прежнем коде — «ключ работает».
  - найдено при 61.9 (вживую): у моделей OpenRouter хаб не знает, видят ли они картинки — `capabilities.vision`
    из его списка не берётся (там есть `architecture.input_modalities`), — так что `page_snapshot` облачному
    архитектору через OpenRouter не дан, пока пользователь не отметит «картинки» в настройке модели. На стенде
    отмечено так у Claude Haiku 5.5.
    ✓ Порция 1, шаг 3 (2026-11-21). `OpenRouterProvider.everything` берёт `architecture.input_modalities`: `vision` —
    есть ли там «image»; `list_models` кладёт его в `capabilities`. Отметка пользователя в настройке модели лежит
    поверх (`model_settings.overlay`), как прежде. Файл — `hub/gateway/cloud_openai.py`. Тест —
    `tests/test_cloud_openai.py::test_an_openrouter_model_that_takes_pictures_is_known_to`; на прежнем коде `vision`
    нет.
  - найдено при 61.8: ход «Цели», который ждёт очереди видеокарты (`Goals._turn_later`), окно не показывает — цель
    «работает», а в чате тишина, пока задача агента не кончится. И работа без человека не уступает чату человека
    посреди своего хода: между её запросами и его llama-swap меняет модели, если они разные.
    ✓ Первая половина — порция 4 (`bfd8eff`: `goal.waiting` с `why: "card"` доходит до полосы цели). ✓ Вторая —
    шаг 2 порции 6 (2026-11-28; закрывается словом пользователя). Ход чата человека с локальной моделью считается на
    карте целиком (`GpuCard.turn`: `asking` и `HELD` — чей ход в этом контексте); работа без человека (ранг 2 и
    ниже: агент, ход «Цели», задание по расписанию, внешний клиент) перед каждым своим запросом ждёт, пока такой ход
    идёт (`ChatService._steps` → `card.after_person`; в чат — `chat.loading` «видеокарта отвечает в вашем чате —
    продолжу после его ответа»; «Стоп» прерывает ожидание). Чтобы не ждать саму себя и не стоять всю ночь, ход,
    который ждёт человека или чужую работу, её не держит (`gpu_card.aside`: ответ на карточку разрешения —
    `Approvals.ask`, вопрос — `Autonomy.ask_question`, свои поручения — `delegate_task(s)`); учёт `asked`, по которому
    ждут подбор и пробный запуск, при этом не меняется (`_aside` отдельно). Тест —
    `tests/test_goals.py::test_work_without_the_person_waits_between_its_requests_while_their_local_chat_answers`
    (настоящий хаб; на прежнем коде запрос агента ушёл сразу, рядом с ходом человека; вторая половина — агент идёт,
    пока чат человека ждёт ответа на карточку). Судья цели (не ход чата) ждёт так же — в `Goals` перед вопросом.
  - найдено при 57.5 (весь pytest 2026-11-21): снимок страницы (61.7, `hub/snapshot.py` `take`) не выходит —
    «Edge drew no picture of the page»; три теста `tests/test_snapshot.py` падают и отдельно, на этапе 62 проходили.
    Ручная проба: `msedge.exe --headless=new --screenshot=…` (Edge 157.0.4341.60) выходит с кодом 0 сразу, а файл
    снимка появляется через секунды — его пишет процесс, который запуск оставил за собой. `take` ждёт только
    запущенный процесс и читает файл сразу. Починка: после выхода ждать файл снимка (в пределах `timeout_s`), папку
    профиля убирать после. Кода этапа 57 не касается.
    ✓ Сделано (2026-11-22). Проба: запущенный `msedge.exe` выходит через 0,04 с, а страницу рисует его дочерний
    процесс (с тем же `--user-data-dir`) — снимок целый (последний кусок PNG, `IEND`) через 0,45 с, потом процессы
    кончаются сами. `take` ждёт целый снимок, а не запущенный процесс (`_drawn`: файл — раз в 0,1 с; раз в секунду —
    остались ли процессы Edge с папкой этого снимка в командной строке, `_left` через psutil; нет — «нет снимка»
    сразу, без ожидания до конца `timeout_s`). Потом `_stop`: после снимка Edge даётся до 3 с кончиться самому,
    страница не пришла в срок — останавливаются сразу и запущенный, и те, кому он её отдал; Edge человека не
    трогается (в его командной строке нет этой папки). Только потом папка профиля уходит. Прежний код удалял папку,
    пока Edge ещё работал, и Edge создавал её заново: в `%TEMP%` копились профили `afo-snapshot-*` по ≈ 245 файлов
    (14 от прогонов тестов убраны). Снимок теперь — 0,6 с. Тест —
    `tests/test_snapshot.py::test_a_page_of_this_computer_is_drawn_and_nothing_goes_to_the_internet`: после снимка и
    после страницы, что не пришла за 3 с, нет ни процессов Edge снимка, ни папок; на прежнем коде три теста файла
    падают («Edge drew no picture of the page»).
  - Слово пользователя 2026-11-20: «первый ролик падает, если другие программы заняли часть видеокарты». Найдено при
    пробе 55 (стенд, sd.cpp `master-1053`, LTX-2.3 distilled Q4_0, 768×512, 49 кадров): в только что запущенном
    движке, когда другие программы держат на карте ≈ 1,2 ГБ, не снимается ни одно задание без LoRA — 4 подряд, — а
    задание с LoRA снимается, и после него без LoRA тоже. Человек видит «не вышло: движок не снял видео:
    generate_video returned no results». Разведка и план — «Сбой первого ролика» после этапа 55.
  - найдено при 48.9е: рассуждение Kimi-VL-A3B-Thinking приходит в тексте ответа, с её метками («◁think▷Хорошо,
    пользователь спрашивает…») — llama-server b11899 не отделяет их в `reasoning_content`, а хаб берёт рассуждение
    только оттуда (`openai_compat`); в чате оно — часть ответа, не свёрнутое «думает».
    ✓ Шаг 6 порции 3 (2026-11-27; закрывается словом пользователя). `_Marks` (`hub/gateway/openai_compat.py`): в
    самом начале ответа то, что между метками модели (`THINK_MARKS`: «◁think▷…◁/think▷» и `<think>…</think>`), —
    рассуждение, и когда метки приходят кусками («◁thi», «nk▷»); переводы строк после закрывающей — не ответ. Ответ,
    что только похож на метку, метка дальше в ответе, метки после рассуждения, отделённого самим сервером, — как
    есть; незакрытая — рассуждение до конца. Тест — `test_reasoning_a_model_writes_between_its_own_marks_is_reasoning`
    (на прежнем коде всё — ответ). Kimi-VL на стенде не проверялась (модели нет; метки — из записи 48.9е).
  - тяжесть «мешает человеку» (слово пользователя при 48.10): у задания Студии «хаб перезапускался — … не нарисована /
    не снято» нет кнопки «Повторить» (по коду: кнопки под кадром — «Ещё вариант» и др. — видны только у готового,
    `Visual.done`).
    ✓ Шаг 3 порции 3 (2026-11-27; закрывается словом пользователя). У картинки или ролика на холсте, которые не
    вышли (`Visual.failed`: не улучшаемый ролик и того же рода, что холст сейчас), под кадром — «Повторить»
    (`Visual.retry`): то же описание и то же зерно задания, остальное — как на холсте (модель, первый кадр, форма);
    кнопки готового («Ещё вариант», «Сохранить как…», «Удалить» и др.) у него не видны. Тест —
    `test_a_picture_or_a_video_that_did_not_come_out_is_asked_again_by_a_click` (настоящий QML, щелчки; на прежнем
    коде кнопки нет).
  - найдено при 48.12: плеер (Студия, карточка чата) отпускает ролик, когда скрыт его вид, но не когда окно AFO убрано
    в трей или свёрнуто — ролик крутится и декодируется дальше (так было и с `AnimatedImage`).
    ✓ Шаг 4 порции 3 (2026-11-27). `VideoPlayer.away` — окно спрятано (трей) или свёрнуто (`Window.visibility`):
    ролик на паузе, не отпущен — место в нём держится, окно вернулось — играет дальше; пауза человека (`held`) —
    своя, ▶ после трея нажимать не нужно. Одно на «Студию» и карточку чата. Тест — продолжение
    `test_the_studios_player_goes_to_any_frame_and_keeps_none` (окно спрятано: пауза, то же место, тот же ролик;
    показано — играет; свёрнуто — пауза; на прежнем коде ролик играет дальше).
  - найдено при 48.12.8: пока MP4 нет, ролик стоит, а подпись говорит «готовлю перемотку…» — вернее «готовлю видео…»;
    не менялась: это ключ каталога `common/locale/en.json`, четвёртый файл шага.
    ✓ Шаг 5 порции 3 (2026-11-27): «готовлю видео… В первый раз AFO скачает ffmpeg (~86 МБ)» (`play_note`), в
    каталоге — «getting the video ready…». Проверка — в `test_the_studios_player_goes_to_any_frame_and_keeps_none`.
  - Порция 0.1.15 — шаги 1–8 плана `D:\AFO-plans\plan-0.1.15.md` (вне репозитория). Правило на шаги 5–8 (слово
    пользователя 2026-11-16, при шаге 4): разведку по Правилу 1 сессия пишет, но «начни» пользователя не ждёт, если шаг
    не расходится с планом; на вопросы, где у неё есть совет, действует по совету и пишет об этом в отчёте.
    Останавливается и спрашивает, только если тест не падает на старом коде, нужна настоящая модель, правка выходит за
    файлы шага или затрагивает папку `data/` пользователя или GitHub. Каждый шаг — отдельный коммит; весь
    `pytest --ignore=tests/test_computer.py` — один раз в конце порции; в GitHub — ничего.
  - ✓ 0.1.15, шаг 1 (найдено пользователем при выпуске 0.1.14; слово — «начни», четвёртая фраза — его выбор):
    пресеты «Быстрее», «Баланс» и «Качественнее» ставили все слои на видеокарту, даже когда модель в неё не
    помещается, — модель работала в разы медленнее. Теперь «все» — только когда модель с контекстом и кэшем пресета
    помещается целиком по той же оценке, что внизу листа (запас памяти человека, черновая модель, эксперты в ОЗУ,
    проектор), иначе «сколько поместится», как у установщика (`launch_plan`); карта или файл модели не известны —
    тоже «сколько поместится». Под пресетами — строка вердикта (`launch_verdict`): «Поместится в видеокарту целиком —
    быстро.», «Поместится не вся: часть ляжет в обычную память — в несколько раз медленнее.», «Не поместится: с этими
    настройками модель больше видеокарты. Выберите „сколько поместится“ или модель меньше.», у модели с экспертами в
    ОЗУ — «Поместится: часть модели в обычной памяти — так она быстрее всего.»; из описания пресетов убрано «целиком
    на видеокарте», добавлено «На видеокарту ляжет столько модели, сколько поместится». Файлы — `app/ui/model_setup.py`,
    `ModelsSheet.qml`, `common/locale/en.json`. Тесты — `test_a_preset_puts_all_of_a_model_on_the_card_only_when_it_fits`
    (окно без экрана: 6 ГБ под модели, модель 12 ГБ, «Баланс»; на старом коде — «все»),
    `test_whether_a_local_model_fits_the_card_in_plain_words`, `test_faster_or_better_for_a_local_model`.
  - ✓ 0.1.15, шаг 2 (слово — «начни», окончание текста — рекомендованное): «Записать в config.yaml» с настройками
    больше видеокарты (строка под пресетами — «Не поместится») сначала спрашивает: «Модель не поместится в
    видеокарту» — «С этими настройками модель больше видеокарты: она будет работать в разы медленнее или не
    запустится. Надёжнее выбрать „сколько поместится“ или модель меньше. Записать всё равно?», кнопка «Записать всё
    равно»; без неё ничего не пишется, «Отмена» или Escape — «Не записано.». Пишется то, что было на экране при
    вопросе. «Поместится не вся» (медленнее, но запустится) и неизвестная карта — пишется сразу, как раньше. Файлы —
    `app/ui/model_setup.py`, `common/locale/en.json`. Тест — `test_writing_a_model_larger_than_the_card_asks_first`
    (окно без экрана: 6 ГБ под модели, модель 12 ГБ на видеокарте целиком; на старом коде записано сразу, вопроса нет).
  - ✓ 0.1.15, шаг 3а (слово — «начни», после записанных настроек — рекомендованное): «Остановить» закрывал только
    работающий llama-bench — подбор шёл дальше (следующий проход, эксперты, ускорение), а половина замера
    записывалась провалом «llama-bench не дал замеров» — красная строка «Не подобрано». «Стоп» во время «Жду…»: ожидание
    шло дальше, подбор брал видеокарту и падал на пустой очереди — карта оставалась за подбором, разговоры на
    локальных моделях ждали её до перезапуска хаба. Теперь «Стоп» — не провал (`Tuner.cancel`, `_stopped`): ничего не
    сохраняется, прежний результат остаётся, модель снова сама не замеряется; ожидание кончается без карты (`_stops`),
    «Подобрать» сразу после — не теряется; «Стоп», когда настройки llama-bench уже записаны (проверка, эксперты,
    ускорение), сохраняет то, что они дали, — строка совпадает с config.yaml, шагов дальше нет, черновая модель, ждущая
    замера, не удаляется (`on_tuned` не зовётся). Окно — «Замер остановлен.». Проверку записанных настроек «Стоп» не
    прерывает — она кончается сама. Файлы — `hub/tuning.py`, `app/ui/model_setup.py`, `common/locale/en.json`. Тесты —
    `test_stop_is_not_a_failure` (настоящая программа вместо llama-bench, «Стоп» после первой строки: на старом коде —
    провал «не дал замеров»; «Стоп» во время «Жду…»: на старом — карта у подбора, `IndexError` в `_work`),
    `test_stopped_after_its_settings_were_written_keeps_what_they_gave`, `test_tuning_by_measurement_in_the_models_sheet`.
  - найдено при 3а: в `Tuner._work` между чтением очереди и `pop` — ожидание базы (автоподбор выключен?); «Стоп» в
    это мгновение — `IndexError`, подбор падает (карта не взята, следующий «Подобрать» работает).
    ✓ Порция 2, шаг 1 (2026-11-22). Хуже, чем было записано: при включённом «Подбирать сам» подбор после такого «Стоп»
    ждал тишины, брал карту и падал на пустой очереди уже с ней — карта оставалась за подбором, локальные разговоры
    ждали её до перезапуска хаба. Теперь «Стоп» считается до чтения переключателя (`_work`: `stops` — до
    `self._db.acall(auto)`, `_wait(…, stops)`): голова очереди не снимается, ожидание кончается без карты. Файл —
    `hub/tuning.py`. Тест — `tests/test_tuning.py::test_a_stop_while_the_switch_is_read_ends_the_tuning_cleanly`
    (база хаба, её чтение задержано на это мгновение; переключатель выключен и включён; «Подобрать» после — мерит); на
    прежнем коде — `IndexError` в обоих.
  - ✓ 0.1.15, шаг 3б (слово — «начни»; «нет llama-bench» — рекомендованное; когда удалять черновик — слово
    пользователя): llama-bench не дал замеров, упал или его нет рядом с llama-server — подбор кончался, ускорение с
    черновой моделью, скачанной «Ускорить», не мерилось, а сам черновик после этого удалялся. Теперь сбой llama-bench —
    свой (`Tuner._bench_all`, `_tune_bench`): строка «Не подобрано: …», ничего не записано, а эксперты MoE и ускорение
    меряются дальше с настройками config.yaml. «Стоп» после такого сбоя — ничего не сохраняется (записано ничего не
    было). Черновик удаляется в одном случае: его замер дошёл до конца и выигрыша нет — `on_tuned` зовётся, только
    когда каждый черновик, ждущий модель, замерен до конца (`_drafts_measured`); сбой или «Стоп» основного замера или
    замера черновика, чат, Студия, игра — файл остаётся и ждёт, «Ускорить» снова берёт его с диска. Заодно: черновик,
    который llama.cpp не взял (другой словарь, 42.7), тоже остаётся и меряется при каждом подборе; из двух черновиков
    одной модели, когда один не замерен, ждут оба. Файл — `hub/tuning.py`. Тесты (на старом коде падают оба) —
    `test_llama_bench_failing_does_not_cancel_the_drafts_measuring` (настоящая программа вместо llama-bench: строки без
    замеров, падение, её нет; на старом — подбор кончен, черновик не запущен),
    `test_a_draft_goes_only_once_measured_to_its_end_without_a_gain` (черновики держит установщик хаба; на старом —
    удалён, когда настройки llama-bench не встали).
  - найдено при 3б: настройки, найденные llama-bench, не встали (проверка, конфиг возвращён) — подбор кончается,
    ускорение с черновиком не меряется (черновик теперь остаётся и ждёт). Это `Tuner._write` — та же ошибка, что
    «модель убрали из config.yaml», при которой дальше идти нельзя: их надо развести.
    ✓ Порция 2, шаг 3 (2026-11-22). Разведены: модель не запустилась с настройками шага — своя ошибка `_NotStarted`
    (наследник `TuneError`, конфиг возвращён); на шаге llama-bench это сбой шага, как падение llama-bench в 3б: строка
    «Не подобрано: с новыми настройками модель не запустилась (…) — конфиг возвращён», эксперты MoE и ускорение
    меряются дальше с настройками config.yaml. «Стоп» или старший во время проверки — как прежде; модель убрали из
    config.yaml, пока шёл замер, — подбор кончается. Файл — `hub/tuning.py` (`_write`, `_tune_bench`). Тест —
    `tests/test_tuning.py::test_settings_that_do_not_start_leave_the_rest_measured` (проверка не запускает только
    ubatch llama-bench; подставной llama-server мерит черновик, он записан; модель убрана посреди замера — дальше
    ничего); `test_a_draft_goes_only_once_measured_to_its_end_without_a_gain` теперь ждёт замер черновика и после
    невставших настроек (черновик остаётся). На прежнем коде — подбор кончен, черновик не мерился.
  - найдено при 3б: llama-bench упал без строк на первом типе кэша (q8_0) — второй (f16) уже не меряется, весь
    основной замер — сбой (`Tuner._bench_all`).
    ✓ Порция 2, шаг 2 (2026-11-22). Падение на одном типе — своё: в журнал хаба, остальные типы меряются, лучшее из
    них записывается; упал на всех — слова первого, как прежде. Файл — `hub/tuning.py` (`_bench_all`). Тест —
    `tests/test_tuning.py::test_llama_bench_failing_on_one_cache_measures_the_other` (настоящая программа вместо
    llama-bench падает только на q8_0; потом на обоих); на прежнем коде f16 не запускался.
  - ✓ 0.1.15, шаг 3в (слово — «начни», рекомендованное: вошёл в 3б, кода нет): «черновик не стирается, пока его не
    замерили» — сделано шагом 3б. Черновик стирает только `Installer.tuned` → `prune_drafts`, а подбор зовёт его лишь
    при `_drafts_measured` и без «Стоп»; удаление и отмена установки модели черновиков не трогают. Тест шага («сбой
    подбора — старый код удаляет файл») на коде после 3б не падает: это проверяет
    `test_a_draft_goes_only_once_measured_to_its_end_without_a_gain`.
  - найдено при 3в: черновик, который помогал, после «Снять ускорение» стирается в конце следующего подбора любой
    модели (`prune_drafts`: команда его больше не называет, никто не ждёт), и следующий «Ускорить» качает его заново —
    расходится со словом пользователя при 3б «удалять, только если замерен до конца и не помог».
    ✓ Порция 2, шаг 4 (2026-11-22; срок — совет плана). `prune_drafts` запоминает в записи черновика модели, чья
    команда его брала (`helped`, хранится с черновиками), и оставляет файл, пока хоть одна из них есть в config.yaml:
    «Снять ускорение» снимает его с команды, не с диска; модель удалена — черновик уходит в конце следующего подбора;
    config.yaml не прочитан — не удаляется ничего. Файл — `hub/model_install.py`. Тест —
    `tests/test_tuning.py::test_a_draft_that_helped_stays_after_guessing_ahead_is_taken_off` (установщик хаба,
    «Снять ускорение» — `PUT /v1/llama/models/big`, как окно; модель убрана — черновик удалён); на прежнем коде черновик
    стёрт после второго подбора.
  - ✓ 0.1.15, шаг 4 (слово — «начни»; время — от начала текущего замера, слова для экспертов и починка поля —
    рекомендованные; подсказка о выгрузке — слово пользователя): строка подбора минутами стояла на «Меряю: 0 из ?» —
    хаб сообщал окну число замеров только с первой строкой llama-bench, а до неё модель грузится. Теперь хаб говорит
    его до запуска llama-bench, с шагом (`step`: `bench`, `moe`, `spec`) и временем начала каждого замера (`since`), и
    повторяет каждые `TICK_S` = 15 с (`Tuner._watch`). Окно (`measuring_words`, `elapsed_words`): «Готовлю замер…»;
    «Замер настроек: 0 из 6, идёт 3 мин. Сначала модель загружается в память — первый результат бывает через несколько
    минут…»; «Замер ускорения (угадывание вперёд): 1 из 3, идёт 5 мин…»; «Замер, какую часть модели держать в обычной
    памяти: 1 из 4, идёт меньше минуты…»; строкой ниже — «Модели на это время выгружены из видеопамяти, после замера
    вернутся сами.». Заодно: каждый замер перерисовывал весь лист настроек — число, набираемое в поле запуска,
    возвращалось к сохранённому; теперь ход замера перерисовывает только строку (`tuneChanged`). Файлы —
    `hub/tuning.py`, `app/ui/model_setup.py`, `common/locale/en.json`. Тесты (на старом коде падают все) —
    `test_the_measuring_says_how_much_there_is_before_its_first_line` (настоящая программа вместо llama-bench молчит,
    потом шесть строк; на старом — до первой строки «0 из 0»),
    `test_the_measuring_line_says_what_is_measured_and_how_long`,
    `test_a_number_being_typed_stays_while_the_tuning_measures` (окно без экрана, набор клавишами; на старом — «32768»
    вместо набранного «65536»).
  - найдено при 4 (по коду): так же весь лист перерисовывает ход скачивания черновой модели (`install.draft` →
    `ModelSetup._set_drafting` → `changed`) — набираемое в поле запуска число, по-видимому, возвращается к сохранённому
    и пока качается черновик.
    ✓ Порция 2, шаг 5 (2026-11-22). Подтвердилось: «65536» в поле контекста вернулось к «32768» с первым словом
    загрузки. У хода черновика свой сигнал (`draftingChanged`): перерисовываются только его строка (`specText`,
    `specTone`) и сдержанная «Ускорить» (`speedBusy`); изменения листа их по-прежнему обновляют. Файл —
    `app/ui/model_setup.py`. Тест — `tests/test_ui.py::test_a_number_being_typed_stays_while_the_draft_downloads`
    (настоящее окно без экрана, набор клавишами, события `install.draft`); на прежнем коде — «32768».
  - ✓ 0.1.15, шаг 5 (по правилу шагов 5–8, без «начни»): кусок большого файла, у которого оборвалась связь, просился
    заново с начала — уже скачанные байты (до 64 МБ на кусок) качались второй раз, а число в окне откатывалось на них.
    Теперь кусок продолжается с места обрыва (`Progress.partial` — байты каждого начатого куска на диске, живут между
    попытками той же загрузки; запрос `Range` — с них), число в окне не уменьшается (`Progress.top`, `_shown`); заново
    с нуля — только когда файл выброшен (`_forget_pieces`, sha256 не совпал). Файл — `hub/hf.py`. Тест —
    `test_a_broken_piece_goes_on_from_where_it_broke` (подставной сервер рвёт связь одного куска; на старом коде все
    запросы — с начала куска).
  - найдено при составлении плана 0.1.15: после перезапуска хаба недокачанные куски (до 64 МБ каждый) качаются с
    начала — `Progress` новый, байты начатых кусков не записаны в `.parts`.
    ✓ Шаг 7 порции 3 (2026-11-27). Список кусков (`<файл>.parts`) — номер каждого готового и `[кусок, байты]` у
    начатого: его байты на диске от начала (`_mark`); прежний хаб читает только номера, новый — и прежний список из
    одних номеров. Пишется, пока куски идут (каждые `MARK_S` = 5 с — на случай, если хаб убили), на остановке и
    сбое; целиком рядом (`.parts.new`) и `os.replace` — убитый посреди записи хаб оставляет прежний список, а не
    половину. Байты считаются после `flush()` — список не называет того, чего нет на диске (после отключения
    питания сверка sha256 по-прежнему выбросит файл). Запись, которая не удалась (файл на миг держит антивирус), —
    строка в журнал, загрузка идёт дальше; первая, при новом `.part`, — как прежде, ошибка. `hf.left_of` — `.part`,
    `.parts`, `.parts.new`; их убирают и удаление черновика, и удаление модели. Тест —
    `test_a_piece_begun_goes_on_after_a_restart_from_its_bytes` (список называет начатый кусок, пока куски идут;
    байты в нём — те, что на диске; новый хаб просит у каждого только остаток, число в окне начинается с них; на
    прежнем коде начатого в списке нет); `test_pieces_go_on_after_a_break_and_after_a_restart` читает номера из
    нового списка.
  - ✓ 0.1.15, шаг 6 (по правилу шагов 5–8): каждый «Ускорить» запускал свою работу — второй и третий щелчок, пока
    черновик качался, качали его снова в тот же файл и трижды просили подбор; до начала загрузки хаб молчал. Теперь у
    модели один «Ускорить» за раз (`Installer._speedups`; щелчок человека поверх автоматического — подбор сразу, без
    ожидания тишины), во всём хабе одна загрузка черновика за раз (`_draft_lock`; дождавшийся снова смотрит, не скачан
    ли уже черновик), с первой секунды — `drafting` «looking»: окно пишет «Ищу черновую модель для ускорения на Hugging
    Face…», кнопка «Ускорить» недоступна (`speedBusy`). Ход загрузки идёт из своего словаря, а не из `drafting`, который
    к тому времени может быть чужим. Файлы — `hub/model_install.py`, `app/ui/model_setup.py`, `common/locale/en.json`.
    Тест — `test_a_second_speed_up_starts_no_second_download` (три щелчка подряд; на старом коде подбор попрошен
    трижды).
  - найдено при составлении плана 0.1.15: «Ускорить» второй модели, пока качается черновик первой, ждёт молча — её
    «Ищу…» затирает событие загрузки первой (`drafting` у хаба один).
    ✓ Порция 2, шаг 6 (2026-11-22). Хуже, чем записано: у второй снова оживала «Ускорить». Хаб держит слово каждой
    модели (`Installer.draftings`: ищет, качает, ошибка) рядом с последним (`drafting` — для окна прежней версии) в
    ответах (`GET /v1/install/speedup`, `POST …/speedup/<id>`) и событиях `install.draft` (`drafting_state`,
    `_say_draft`); слово хода загрузки, не дошедшее до цикла хаба к её концу, ничего не говорит. Окно берёт слово
    своей модели (`draft_on_its_way`; у хаба прежней версии — его один `drafting`, как было). Какая из двух моделей
    качает первой — как успеет к загрузке (одна за раз), вторая ждёт со своим «Ищу…». Файлы — `hub/model_install.py`,
    `hub/api/install.py`, `app/ui/model_setup.py`, `app/hub_client.py`. Тесты —
    `tests/test_model_install.py::test_two_models_speeding_up_at_once_each_have_their_own_word` (загрузчик хаба и
    подставной Hugging Face: две модели, один черновик; в ответах и каждом событии вторая — «Ищу…»),
    `tests/test_ui.py::test_the_open_models_draft_word_is_its_own`; на прежнем коде оба падают.
  - ✓ 0.1.15, шаг 7 (по правилу шагов 5–8): «Ускорить» для модели, которая не лежит на видеокарте целиком, сразу
    качал черновик — сотни мегабайт ради ускорения, которого, скорее всего, не будет: черновику тоже нужно место на
    карте. Теперь по тону строки под пресетами (поля равны config.yaml — с несохранёнными правками кнопка недоступна)
    он сначала спрашивает «Модель не помещается в видеокарту целиком»: «Поместится не вся…» (часть в ОЗУ) или «Не
    поместится…» (больше карты), кнопка «Ускорить всё равно»; без неё хабу ничего не уходит. Поместится целиком или
    карта не известна — как раньше, сразу. Файлы — `app/ui/model_setup.py` (`speedUp`, `SPEED_UP_ASKS`),
    `common/locale/en.json`. Тест — `test_speeding_up_a_model_that_does_not_fit_asks_first` (на старом коде запрос ушёл
    сразу).
  - найдено при составлении плана 0.1.15: после установки AFO сама качает черновик и для модели, которая не
    помещается в видеокарту (`on_done` → `speed_up` с `automatic=True`) — спросить некого, вернее не качать.
    ✓ Порция 2, шаг 7 (2026-11-22). Сам (`automatic`) черновик теперь качается только для модели, которая лежит на
    видеокарте целиком по той же оценке, что строка под пресетами (`Installer._whole`: запуск из config.yaml, память
    карты, запас человека; эксперты MoE в ОЗУ — «помещается»; карта или файл не известны — как прежде); подбор
    модели просится всё равно. «Ускорить» человека — как прежде (окно спрашивает с 0.1.15 шаг 7). Файл —
    `hub/model_install.py` (`_fetch_draft(…, automatic)`, `_estimated(…, reserve_gib)`). Тест —
    `tests/test_model_install.py::test_a_model_not_whole_on_the_card_gets_no_draft_by_itself` (проводка хаба, его
    загрузчик, подставной Hugging Face: 0,5 ГБ под модели — черновика нет ни при всех слоях, ни при `--fit`, подбор
    попрошен; 15 ГБ — черновик, как прежде); на прежнем коде черновик скачан.
  - ✓ 0.1.15, шаг 8а (по правилу шагов 5–8): нажатая кнопка выглядела так же, как под курсором, — щелчок не был виден
    на самой кнопке, а ответ хаба приходил через секунды. Теперь, пока кнопку держат, у неё свой фон: у основной —
    темнее её цвета под курсором, у остальных — цвет выбранной строки (`Theme.p.item_selected`); новых цветов нет.
    Отпущенная в стороне — не щелчок, как было. Файл — `app/ui/qml/PlainButton.qml` (все такие кнопки окна). Тест —
    `test_a_button_shows_it_is_pressed` (окно без экрана, мышь; на старом коде цвет нажатой — тот же, что под курсором).
  - ✓ 0.1.15, шаг 8б (по правилу шагов 5–8): кнопка листа «Модели», которая спрашивает хаб, оставалась прежней, пока
    не придёт ответ, — при медленном хабе секунды, — и каждый щелчок слал запрос заново. Теперь (`ModelSetup._asked`,
    `pending`, `pendingText`) она сразу гаснет и пишет слово: «Ускорить: спрашиваю хаб…», «Снимаю ускорение…», «Подбор:
    спрашиваю хаб…», «Подбор для всех моделей: спрашиваю хаб…», «Останавливаю замер…», «Сохраняю…» (автоподбор,
    «Сохранить»), «Возвращаю версию…», «Выгружаю настройки…», «Загружаю настройки…»; второй щелчок, пока ответа нет,
    ничего не шлёт; запрос, ждущий свободного из четырёх потоков окна, тоже сразу виден. Слово — под рядом своей
    кнопки: подбора и ускорения (`pendingText`), сохранения и версий (`pendingSaveText`), файла (`pendingFileText`); их
    сигнал свой (`pendingChanged`) — лист не перерисовывается (как в шаге 4). При открытии модели — «Читаю настройки
    модели…» (`modelLoading`). У «Ускорить» слово — после «да» на вопрос шага 7. Файлы — `app/ui/model_setup.py`,
    `app/ui/qml/ModelsSheet.qml`, `common/locale/en.json`. Тест —
    `test_the_models_sheet_answers_at_once_while_the_hub_is_slow` (хаб отвечает через 3 с; на старом коде кнопка после
    трёх щелчков активна, окно молчит; пауза окна — меньше 0,25 с).
  - Полный прогон порции 0.1.15 после шага 8б (без `tests/test_computer.py`, 2026-11-16): 1302 теста, 1301 прошёл.
    Упал `test_unload_stops_tuning_and_it_waits_while_the_card_is_the_persons` (`tests/test_together.py`): второй замер
    не начался за 20 с. Отдельно — 3 из 3, весь `test_together.py` — прошёл; подставной замер этого теста заменяет
    `Tuner._tune`, правки порции его пути не трогают.
  - плавающее, найдено при полном прогоне 0.1.15: `test_unload_stops_tuning_and_it_waits_while_the_card_is_the_persons`
    в полном прогоне не дождался второго замера. По коду подбор ждёт тишины настоящей видеокарты (`GpuCard.load` —
    монитор хаба, порог `BUSY_PCT`): занятая в это время карта или нагрузка машины всем прогоном растягивают ожидание
    дальше 20 с теста. Причина не установлена.
  - Порция 0.1.16 — шаги 9а–12 плана `D:\AFO-plans\plan-0.1.16.md` (вне репозитория). Слово пользователя
    2026-11-16: 9а–11 — подряд без «начни», один отчёт в конце; перед шагом 12 (какую сборку llama.cpp ставит AFO) —
    остановиться и показать разведку. Остановки — как в 0.1.15 (тест не падает на старом коде, настоящая модель,
    правка вне файлов шага, папка `data/`). Каждый шаг — отдельный коммит; весь прогон — в конце; в GitHub — ничего.
  - ✓ 0.1.16, шаг 9а: кнопки листа «Установка моделей», которые спрашивают хаб («Добавить», «Пробный запуск», его
    остановка, поиск на дисках и его остановка, кнопки строк установок), оставались прежними до ответа хаба, и каждый
    щелчок слал запрос заново. Теперь (`InstallView._doing`, `pending`, `pendingText`, сигнал `pendingChanged` — лист
    не перерисовывается) кнопка сразу гаснет, слово — под кнопками вкладки «На этом компьютере» и над списком
    «Установки» («Добавляю модель…», «Пробный запуск: спрашиваю хаб…», «Останавливаю пробные запуски…», «Начинаю
    поиск моделей на дисках…», «Останавливаю поиск…», «Выполняю…», «Начинаю установку…»); второй щелчок ничего не
    шлёт. «Установить» в каталоге и у варианта пишет на себе «Устанавливается…» (поправка пользователя). Запас памяти
    («Настройки → Модели», четвёртый файл — по его слову): «Сохраняю запас памяти…» под полями; число, набранное,
    пока первое в пути, уходит после ответа (последнее побеждает), то же самое — никуда. Общий запрет «одна установка
    за раз» из плана не ставился: он молча терял бы вторую модель мастера первого запуска; повтор той же кнопки
    отсекается и без него. Файлы — `app/ui/install_view.py`, `app/ui/qml/InstallSheet.qml`,
    `app/ui/qml/SettingsModelsSheet.qml`, `common/locale/en.json`. Тест —
    `test_the_install_sheet_answers_at_once_while_the_hub_is_slow` (хаб отвечает через 3 с; на старом коде «Добавить»
    после трёх щелчков активна, окно молчит).
  - ✓ 0.1.16, шаг 9б: у окна четыре места для запросов к хабу; четыре долгих («Проверить запуск» — до 330 с, запись
    настроек, каталог) занимали все, и любая другая кнопка ждала их. Теперь запрос, которому клиент дал срок больше
    обычных 30 с (`LONG_S`, `HubClient._waiting`), на время ожидания отдаёт своё место другим и берёт его обратно
    после (`Background.waiting` — штатные `QThreadPool.releaseThread` / `reserveThread`, только внутри задачи этого же
    пула; окно подключает его в `Controller.attach`: `client.long_wait`). Запрос в 30 с место держит, как раньше.
    Очередь терминала (свой пул на один поток, клавиши по порядку) не затронута. Файлы — `app/tasks.py`,
    `app/hub_client.py`, `app/ui/controller.py`. Тест — `tests/test_tasks.py`,
    `test_a_long_request_does_not_hold_the_quick_ones` (настоящий HTTP-сервер и настоящий клиент: на старом коде
    быстрый запрос за четырьмя долгими ждал 3 с; счёт мест пула сходится и после ответа, и после оборванной связи).
  - ✓ 0.1.16, шаг 10 (рассчитано на 300+ моделей — слово пользователя): приход списка моделей держал окно 0,3 с при
    327 моделях — после каждой записи настроек, при смене того, что в видеопамяти. Причин две. Главная, которой не было
    в плане: привязка `App.pickerItems.concat(…)` (`Main.qml`, меню выбора модели) читала из Python весь список заново
    на каждую свою строку — 330 сборок списка по 1 мс (Qt 6.12: `.concat` над списком-свойством; `.map`, `.length`,
    чтение в переменную — по одному разу, проверено опытом). Теперь список читается один раз в переменную: 0,285 →
    0,005 с. Вторая — по плану: `MenuPopup.qml` строил строку на каждый пункт даже закрытым; теперь `ListView`:
    закрытое меню строк не держит, открытое — только видимые и немного вокруг; при открытии выбранная строка — в
    середине видимой части; строки пунктов названы `menuItem_<id>`, меню выбора модели — `modelMenu`. Меню — общее
    для 23 мест окна, чинится сразу везде. Файлы — `app/ui/qml/MenuPopup.qml`, `app/ui/qml/Main.qml`. Тест —
    `test_a_long_list_of_models_does_not_hold_the_window` (325 моделей; на старом коде закрытое меню держит 332 строки).
  - ✓ 0.1.16, шаг 11а: «Установить» у варианта, который ляжет на видеокарту не целиком, ставил сразу — в разы
    медленнее того, что помещается. Теперь сначала вопрос «Модель не поместится в видеокарту целиком»
    (`smaller_advice`, `_offer_variant`, `_advise`): есть рекомендованный вариант того же хранилища, который помещается,
    — «Поставить Q4_K_M» / «Всё равно Q8_0» / «Отмена»; нет такого — «Найти меньшую» (поиск на Hugging Face, размер
    «поместится») / «Всё равно поставить»; не поместится совсем — «Не поместится — выберите модель меньше…». Так же —
    «Установить» в «Подборке», когда её лучший вариант не целиком, и «Добавить» у найденной на дисках («Всё равно
    добавить»). «Примерно до {count} млрд параметров» — из `fits_params` хаба (`fits_count`, общий с размерами
    поиска). Не спрашивают (по совету, не по букве плана, где — только «целиком»): Mixture-of-Experts с экспертами в
    обычной памяти (выбор пользователя в 0.1.15 — для неё это быстрее всего) и компьютер без видеокарты (там все
    модели в обычной памяти). Без изменений: модели для рисования, «Добавить файл…», мастер первого запуска. Файлы —
    `app/ui/install_view.py`, `common/locale/en.json`. Тест —
    `test_installing_a_model_that_does_not_fit_offers_a_smaller_one` (на старом коде Q8_0 ставится сразу).
  - ✓ 0.1.16, шаг 11б: модель, которая уже поставлена или добавлена и легла на видеокарту не вся (любым путём:
    «Добавить файл…», поиск на дисках, «всё равно»), об этом молчала. Теперь её строка в «Установках» говорит
    «Поместилась не вся: часть в обычной памяти — в несколько раз медленнее. Меньшие модели: «Поиск» → размер
    «поместится».» (`advice_of`, поле `advice` в `job_rows`, `jobAdvice` в `InstallSheet.qml`), те же слова — в
    сообщении «Модель … установлена» и новом ««…» добавлена. …» для добавленной с диска. Признак — `plan.where`
    записанных настроек запуска: хаб пишет его и для добавленных с диска (`Installer._configure`), правка хаба не
    понадобилась. Mixture-of-Experts (в сведениях модели есть эксперты) — без слов, как в 11а. Файлы —
    `app/ui/install_view.py`, `app/ui/qml/InstallSheet.qml`, `common/locale/en.json`. Тест —
    `test_an_installed_model_that_did_not_fit_says_so` (на старом коде строка молчит).
  - Полный прогон порции 0.1.16 после шага 11б (без `tests/test_computer.py`, 2026-11-17): 1307 тестов, все прошли.
    Шаг 12 (какую сборку llama.cpp ставит AFO) — по слову пользователя только после его взгляда на разведку.
  - Шаг 12 — по слову пользователя 2026-11-17 («Начни»): 12а–12д подряд, один отчёт; добавлен 12д (его решение:
    ошибка «llama.cpp не читает этот файл модели» и сообщение подбора ведут на нужную кнопку сборки); живая проверка —
    один раз после 12д, отдельный хаб в пустой папке вне проекта качает настоящую b11899, папка потом удаляется. Шаги
    1–12 выходят одной версией 0.1.15 — версии 0.1.16 не будет. Разрешение «шаги подряд, разведка — в отчёт» записано
    в начале `D:\AFO-plans\plan-0.1.16.md`.
  - ✓ 0.1.16, шаг 12а: новая установка движка и «Обновить движок» брали самую новую сборку llama.cpp — их выходит
    несколько в день, AFO на них никто не проверял. Теперь — проверенная `LLAMA_TAG = "b11899"` (`hub/engines.py`,
    `llama_cpp_release`: сначала GitHub спрашивается про неё); её нет на GitHub или в ней нет архива для этой
    видеокарты — самая новая, в задании `unchecked` (слова в окне — 12в); самая новая — только по просьбе (`newest`).
    Что стоит, хаб узнаёт по номеру в коде, не спрашивая GitHub (одобренное отступление от плана): `update_info` —
    `checked`, `state` (`checked` / `older` / `newer` — не проверялась / `unknown`), `newer` — только при `older`,
    `latest` (самая новая; GitHub молчит — пусто, ответ всё равно есть), `newest_newer`. Сама AFO ничего не заменяет.
    Подставной GitHub тестов отвечает про одну сборку (`releases/tags/…`) или 404. Файлы — `hub/engines.py`,
    `hub/setup.py`. Тест — `test_the_engine_is_the_build_afo_was_checked_on` (на старом коде ставится b120, самая
    новая).
  - ✓ 0.1.16, шаг 12б: окно не могло попросить хаб о нужной сборке — «Обновить» ставил ту, что хаб выбирал сам. Теперь
    `POST /v1/setup/update` принимает `{"target": "checked" | "newest"}` (без тела — проверенная, как просит прежнее
    окно); менять нечего — 409 «проверенная сборка уже стоит» / «новее сборки нет» (GitHub не сказал, какая новейшая
    — не отказ: задание само скажет, почему не скачалось). Клиент — `setup_update(target="checked")`. Файлы —
    `hub/api/setup.py`, `app/hub_client.py`, `common/locale/en.json`. Тест — `test_the_window_asks_which_build_to_put`
    (на старом коде тело не читается и снова ставится проверенная).
  - ✓ 0.1.16, шаг 12в: мастер писал «llama.cpp … — самая новая сборка» или «есть новее» про самую новую. Теперь — про
    проверенную (`SetupView.updateText` по `state`): «— проверенная сборка: AFO проверена на ней.», «— есть
    проверенная новее: …» (кнопка «Обновить движок»), «— новее проверенной …: AFO на ней не проверялась. Сама AFO её не
    заменит.» и кнопка «Поставить проверенную b11899» (`wizardCheckedEngine`, `updateBack`, `checkedText`). Щелчок —
    сразу «Скачиваю сборку…», кнопки гаснут, второй щелчок до ответа хаба ничего не шлёт (`_put`, `_updating`).
    Проверенной на GitHub не было — после «Движок установлен…» / «Движок обновлён» слова «Проверенной сборки … на
    GitHub уже нет — поставлена …, AFO на ней не проверялась.» (`job_text`, поле задания `unchecked`). Файлы —
    `app/ui/setup_view.py`, `app/ui/qml/WizardSheet.qml`, `common/locale/en.json`. Тест —
    `test_the_wizard_says_which_llama_cpp_build_runs` (на старом коде у b12318 — «самая новая сборка»).
  - ✓ 0.1.16, шаг 12г: самую новую сборку человек поставить не мог. Теперь, когда на GitHub есть новее той, что
    стоит, в мастере строка «Новейшим моделям иногда нужна новая сборка llama.cpp. Самая новая сейчас — …» и кнопка
    «Поставить самую новую» (`wizardNewest`, `wizardNewestEngine`, `newestAvailable`); щелчок — сначала вопрос
    «Поставить самую новую сборку llama.cpp?» (AFO на ней не проверялась, прежняя остаётся рядом, назад — «Поставить
    проверенную»), по «Поставить …» — `setup_update("newest")` с той же защитой от второго щелчка (`putNewest`).
    Файлы — `app/ui/setup_view.py`, `app/ui/qml/WizardSheet.qml`, `common/locale/en.json`. Тест —
    `test_the_newest_llama_cpp_build_is_put_only_after_a_warning` (на старом коде кнопки нет).
  - ✓ 0.1.16, шаг 12д (решение пользователя 2026-11-17): слова «обновите сборку llama.cpp в мастере первого запуска»
    не говорили, какую кнопку нажать. Теперь ошибка «llama.cpp не читает этот файл модели» (`common/plain_errors.py`)
    — «Этой модели нужна сборка новее проверенной: нажмите «Поставить самую новую» в «Первом запуске». Если это файл
    Ollama… — возьмите эту модель в GGUF с Hugging Face.»; подбор и настройки о том, чего сборка не умеет (llama-bench
    рядом — `tuning.bench_path`, угадывание вперёд — `_tune_spec` и `llama_config._check_spec`, кэш экспертов MoE),
    говорят по сборке, что стоит (`engines.advice`, путь — `llama_config.server_of`): старше проверенной —
    «поставьте проверенную сборку b11899: «Обновить движок» в мастере первого запуска», проверенная или новее — «нужна
    сборка новее: «Поставить самую новую» в мастере первого запуска», номер не прочитать — прежние слова. Окно берёт
    слова хаба (`advice` в ответе подбора «unsupported»; `model_setup.spec_text`). В карточке ошибки кнопки нет — слова
    называют кнопку и место. Файлы — `common/plain_errors.py`, `hub/engines.py`, `hub/llama_config.py`,
    `hub/tuning.py`, `app/ui/model_setup.py`, `common/locale/en.json`. Тест —
    `test_what_the_build_lacks_points_to_the_build_that_has_it` (настоящие папки сборок; на старом коде везде
    «обновите сборку…»), `tests/test_plain.py`, `test_guessing_ahead_in_the_models_sheet`.
  - Живая проверка шага 12 (по слову пользователя, 2026-11-17): хаб в этом же процессе (TestClient), всё — в пустой
    папке во временном каталоге вне проекта (изоляция как `isolated_data_dir`, свой ключ «Графики», без опроса
    видеокарты, сборка `cuda-13` названа), GitHub — настоящий. `POST /v1/setup/engine` за 1,7 мин поставил
    `llama.cpp/b11899-cuda-13` (612 МБ вместе с llama-swap v273, sha256 сверены), `unchecked` ложь; `GET
    /v1/setup/update` — `state: checked`, `latest: b12445`, `newest_newer: true`. Папка и ключ удалены, процессов не
    осталось. Запуск llama-swap этой проверкой не проверен: путь к конфигу из изоляции (`LOCALCHAT_LLAMA_SWAP_CONFIG`)
    сильнее выбора мастера, llama-swap получил несуществующий файл и закрылся (`started: slow`) — так только при
    изоляции; на компьютере человека этой переменной нет.
  - Полный прогон порции 0.1.16 после шага 12д (без `tests/test_computer.py`, 2026-11-17): 1312 тестов, 1311 прошли.
    Упал `test_dxgi_sees_the_cards_the_registry_knows` (`tests/test_hardware.py`) — правки порции `common/hardware.py`
    не трогают; утром при прогоне после 11б он проходил. После перезагрузки компьютера реестр Windows записывает
    встроенной графике Intel (драйвер 32.0.101.9033 от 24.09.2026, не новый) 37 ГБ своей памяти
    (`HardwareInformation.qwMemorySize`), DXGI — 0,1 ГБ. Первый прогон этой порции оборвался на 5 % — компьютер
    выключился ночью.
  - найдено при полном прогоне после 12д: `hardware.adapters` берёт память карты из реестра, и встроенная Intel с 37 ГБ
    в реестре встаёт первой: мастер первого запуска и «Проверить систему» пишут «Intel(R) Graphics — 37 ГБ
    видеопамяти»; на компьютере только с Intel она прошла бы порог `MIN_VRAM_GIB` (Vulkan вместо процессора). Сколько
    модели помещается — не затронуто (это `nvidia-smi`), выбор сборки при отвечающем драйвере NVIDIA — тоже. Не
    чинилось. Исправлено к 0.1.16 по слову пользователя (2026-11-17) — «Исправление после 0.1.15», «Видеокарты»;
    проверка в окне — за ним.
  - Найдено пользователем 2026-11-17 в AFO 0.1.15 (слово — «запиши в „Стабилизацию“, не чини сейчас»): режим
    проекта, Qwen2.5-Coder-14B-Instruct-abliterated Q3_K_XL, контекст 32K, задача «search
    `https://en.wikipedia.org/wiki/Artificial_intelligence` and collect all data and write this in txt document». Его
    слова: «Модель описала шаги и вывела вызов web_fetch как текст в блоке json ({"name":"web_fetch","arguments":
    {"url":…, "start_char":0}}), затем попросила подтверждения. Инструмент не выполнился, файл не создан». Пять
    пунктов ниже — его словами (по Правилу 5); разведка — по коду, журналу хаба, копиям config.yaml и заголовку файла
    модели; разговор не читался.
  - тяжесть «ломает функцию». Слова пользователя: «Проверить по журналу хаба и коду: в каком виде AFO ждёт вызов
    инструмента и что именно прислала модель. Если модель пишет вызов текстом — AFO должна распознать JSON с именем
    известного инструмента и выполнить его по обычным правилам разрешений, а не показывать человеку». Разведка: хаб
    берёт вызов только из поля `tool_calls` ответа llama-server (`hub/gateway/openai_compat.py` 270–275), остальное
    идёт в чат текстом (290–291); это поле llama-server заполняет сам, когда узнаёт вызов по формату шаблона модели.
    Шаблон в файле этой модели инструменты принимает и просит вызов в метках `<tool_call>{"name": …, "arguments":
    …}</tool_call>`; модель написала тот же JSON без меток, в блоке json, — b11899 вызовом его не сочла. Инструменты
    модели были переданы: имя `web_fetch` и поле `start_char` — из описания AFO (`hub/web.py` 54). Журнал хаба ответов
    модели не пишет (в `hub.log` за 15:24–15:43 о разговоре ни строки) — что именно пришло от llama-server, показать на
    стенде с этой моделью. ✓ Исправлено в 61.6 (2026-11-20): вызов, написанный текстом, хаб читает сам
    (`hub/gateway/text_calls.py`) и пишет в журнал «tool call(s) read from the answer's text».
  - тяжесть «мешает человеку». Слова пользователя: «В списке моделей нет отметки, какие умеют работать с
    инструментами. В режиме проекта предупреждать, если выбранная модель не умеет». Разведка: у локальной модели хаб
    такого признака не знает (`capabilities` — `hub/gateway/openai_compat.py` 168–174). Опора: хаб уже читает шаблон
    чата каждой модели ради глубины (`llama_config.model_efforts`, 0.1.13) — по нему видно, принимает ли модель
    инструменты; без `--jinja` не принимает никакая. Но шаблон этой модели их принимает — отметка по шаблону её не
    выделила бы: сбой пункта выше — в том, как она пишет вызов.
    ✓ Шаг 3 порции 6 (2026-11-28; закрывается словом пользователя). Хаб читает тот же шаблон, что и ради глубины
    (`llama_config._command_facts`, кэш `_TEMPLATES` — глубины и инструменты разом): шаблон принимает инструменты
    (`template_tools`), когда читает `tools` или `tool_calls` в своих `{% %}` / `{{ }}` — по исходнику b11899
    (`common/chat.cpp`: шаблон, который пишет вызовы, но не описывает инструменты, получает их описание от самого
    llama.cpp, «may produce bad results»; иначе модель их не видит); `--no-jinja` — не принимает; встроенный шаблон по
    имени, файл, который не прочесть, — не известно, не говорится. `model_tools` → `capabilities.tools` у моделей
    llama-swap (`OpenAICompatProvider.tools_known`); слово пользователя в настройке модели («Инструменты») поверх.
    Окно: в выборе модели у локальной — « · с инструментами» / « · без инструментов»; в чате с проектом над полем —
    `projectWarning` (`Composer.qml`): модель не принимает инструменты — или у неё меньше 16 тыс. контекста
    (`PROJECT_CONTEXT`; пункт ниже). Что уходит модели, не менялось. Тесты —
    `tests/test_llama_config.py::test_each_local_model_says_whether_its_chat_template_takes_tools` (настоящие GGUF и
    config.yaml) и `tests/test_ui.py::test_a_chat_with_a_project_warns_of_a_model_that_takes_no_tools_or_little_context`
    (настоящий QML); на прежнем коде — нет ни функции, ни строки. Предел: отметка — «шаблон принимает», не «хорошо
    пользуется» (у Flash-Next шаблон принимал, а вызовы шли текстом — с 61.6 их читает хаб).
  - тяжесть «мешает человеку». Слова пользователя: «Модель сама просит подтверждения словами („Please confirm“), хотя
    для этого есть режим „Спрашивать“. В указаниях модели: не просить подтверждения текстом, вызывать инструмент».
    Разведка: указание модели в чате с проектом (`TOOLS_NOTE`, `RIGHTS_NOTES["ask"]` — `hub/context.py` 52–66) говорит
    только «the user approves each»; слов «не проси подтверждения текстом, вызывай инструмент» нет — они есть у
    автономных задач (`hub/autonomous.py` 82, `hub/chat.py` 1671). ✓ Исправлено в 61.6 (2026-11-20): `TOOLS_NOTE`
    говорит вызывать инструмент и не просить подтверждения словами.
  - Слова пользователя: «Строка состояния показывает „llama-swap не отвечает“, когда модель только что ответила (после
    смены контекста в настройках). Проверить, обновляется ли индикатор». Разведка (смена контекста — 15:41): таких
    мест два. Строка состояния внизу окна по коду не застывает: хаб каждые 2 с спрашивает llama-swap (`/running`, ждёт 2 с)
    и шлёт окну новое, как только оно другое (`hub/system_status.py` 134–145, 166–187); «не отвечает» — порт закрыт
    или ответ дольше 2 с. Строка листа «Модели» после записи — «Записано, но не проверено: llama-swap не отвечает…»
    (`app/ui/model_setup.py` 867; хаб ждёт, пока llama-swap перечитает файл, до 15 с — `llama_config.reloaded`) —
    пишется один раз и стоит до следующего действия: ответ модели её не меняет. Какую из двух видел пользователь и
    почему llama-swap не ответил при записи — не установлено, показать на стенде.
    Шаг 6 порции 6 (2026-11-28) — на этом компьютере не воспроизводится; кода нет. Сначала на видеокарте шла игра
    (Call of Duty Modern Warfare, загрузка 82 %, занято 14,1 ГБ из 16) — модель не загружалась, проба шла на
    настоящем llama-swap v267 стенда (8799, `--watch-config`) с подставным llama-server (скрипт, который «грузится»
    15 с и отвечает потоком; без карты). Когда игра кончилась (0 %, 1,5 ГБ), — то же с настоящей моделью: Qwen3-VL 8B
    Q8_0 с E:, 16 тыс. Хаб — код worktree в процессе, строка состояния каждые 2 с; скрипты и отчёты — `live6\` во
    временной папке сессии (`probe6.py`, `report6-fake-ctx.json`, `report6-qwen3-ctx.json`). Ответ, смена контекста
    16 → 32 тыс. (llama-swap перечитывает файл и выгружает модель), ответ с новой загрузкой, смена назад: llama-swap
    ответил на `/running` и `/v1/models` 262 раза из 262 (подставной) и 180 из 180 (настоящая модель, загрузка 12 и
    5 с), каждый раз быстрее 1 с; строка состояния — «отвечает» все 18 и 23 раза; запись — «llama-swap перечитал
    конфиг» все четыре раза (1,5–2 с). «localhost» вместо 127.0.0.1 — 0,26 с, не 2 (сейчас). Чем стенд отличается
    от компьютера пользователя в тот день: его llama-swap (версия, конфиг со многими моделями, gemma-4-26B 15,8 ГБ —
    выгрузка и загрузка дольше) и его адрес llama-swap в хабе — не смотрелись (данные пользователя не читались).
    Повторится — нужен снимок строки и время: `probe6.py` готов для его конфига на стенде.
  - найдено при шаге 6 порции 6 (2026-11-28, стенд, подставной llama-server): смена контекста (или другой настройки
    запуска) в листе «Модели», пока эта модель отвечает, обрывает ответ — llama-swap перечитывает файл и
    останавливает модель посреди потока («recovered from upstream disconnection during streaming»), а хаб записывает
    ответ как законченный, без слова, что он оборван. С настоящей моделью не попалось (ответ успел кончиться до
    записи). Не чинилось. Предлагается: лист предупреждает, что модель
    сейчас отвечает и запись оборвёт ответ (или ждёт его конца), и хаб, получив поток без конца (`finish_reason`
    нет), говорит «ответ оборван». В `DirectorIssues.md` — проблема 46, рекомендация Т2.
    ✓ Шаг 3 порции 8 (2026-11-30; закрывается словом пользователя). Сначала — что видит хаб: настоящий llama-swap
    стенда (8799, `--watch-config`) с подставным llama-server, который отвечает 20 с; файл изменён после первого
    слова — llama-swap закрыл поток чисто, без `[DONE]` и без `finish_reason`, после «При» (`live8\cut8.py` во
    временной папке сессии). Теперь такой поток кончается `broken_off` (`gateway/base.BROKE_OFF`,
    `openai_compat._stream`): ответ хранится, как пришёл, его вызовы инструментов не выполняются (`chat.py`), под ним
    в окне — «ответ оборван: модель остановилась посреди ответа» (`presenter.answer_meta`; и при новом открытии
    чата — из записи расхода). Лист «Модели» перед записью настроек запуска (и Strata) спрашивает, если модель сейчас
    отвечает в чате, с его названием: «Отмена» — «Не записано.», «Записать сейчас» — пишет
    (`ModelSetup._mind_answers`, `answering_with`). Тесты: `test_an_answer_the_server_stopped_midway_is_said_to_be_
    broken_off` (настоящий хаб, подставной сервер на сокете закрывает поток, как llama-swap стенда) и
    `test_a_launch_setting_written_while_the_model_answers_is_asked_first`; на прежнем коде оба падают. Живая
    проверка (`live8\probe8.py`): хаб с кодом worktree, настоящий llama-swap стенда, `PUT /v1/llama/models/fake-ctx`
    посреди ответа — записано и проверено, сохранено «Привет» с `broken_off`, подпись «… · ответ оборван…».
  - ✓ Шаг 7 порции 8 (2026-11-30, к пункту ниже; закрывается словом пользователя): пока в листе стоит «Записано, но
    не проверено: llama-swap не отвечает», окно смотрит на `system.status`: llama-swap не отвечал и снова отвечает —
    строка «Записано, llama-swap снова отвечает…» (`ModelSetup.llama_seen`); взгляд старше записи её не меняет, другое
    сказанное после неё — тоже. Тест `test_the_sheets_line_that_llama_swap_does_not_answer_goes_once_it_answers` на
    прежнем коде падает.
  - найдено при шаге 6 порции 6 (2026-11-28, по коду): строка листа «Модели» после записи («Записано, но не
    проверено: llama-swap не отвечает…», `app/ui/model_setup.py`) стоит до следующего действия, даже когда llama-swap
    уже снова отвечает и модель ответила — одна из двух строк, которые мог видеть пользователь (пункт выше о его
    словах). Не чинилось. Предлагается: лист переспрашивает хаб и снимает строку, как только llama-swap ответил.
    В `DirectorIssues.md` — проблема 47, рекомендация У2.
  - найдено при шаге 5 порции 6 (2026-11-28; риск, названный пользователю при выборе): `node_modules` копии задачи —
    junction на папку проекта, поэтому `npm install` / `npm ci` / `npm update`, запущенные задачей в копии, меняют
    пакеты самого проекта до «Принять». Не чинилось. Предлагается: перед такой командой в копии `sandbox` заменяет
    junction настоящей копией папки пакетов. В `DirectorIssues.md` — проблема 48, рекомендация Ф2.
    Шаг 5 порции 8 (2026-11-30): для npm не подтвердилось, кода нет. Проба с настоящим npm 11.17 (node 24.19) —
    папка «проекта» с `node_modules\tiny`, «копия» с junction на неё, `npm install --offline` в копии
    (`npm_junction.py` во временной папке сессии): npm сам убирает ссылку («npm warn reify Removing non-directory
    …\node_modules») и ставит пакеты в новую папку копии; у проекта `tiny` на месте — и без зависимостей, и с ними (там
    npm упал на «ENOTCACHED» без сети). То же через команду модели в терминале хаба на копии задачи (`sb.ensure`, тест
    не вошёл): пакет проекта цел, ссылки в копии больше нет. Следствие другое: после `npm install` задачи у копии своих
    пакетов нет, пока npm не скачает их заново (без сети — ни пакетов, ни проверок). Сделанная было замена ссылки
    копией пакетов перед такой командой откатана: она лечила то, чего npm не делает, а стоит копирования всей
    `node_modules`. yarn и pnpm на этом компьютере нет (только corepack, который их скачивает) — как они ведут себя
    со ссылкой, не проверено; скачивать их — по слову пользователя.
  - найдено при шаге 4 порции 6 (2026-11-28): модель, записанная прежним «Быстрее» (8192, q8_0), теперь не
    совпадает ни с одним пресетом (`preset_of` → ""), и в листе модели не выделен ни один из трёх — человек может
    решить, что настройки сбились. Не чинилось. Предлагается: при 8192 и q8_0 — подпись «прежнее „Быстрее“ — 8 тыс.»
    и новое одним нажатием. В `DirectorIssues.md` — проблема 49, рекомендация Х2.
    ✓ Шаг 7 порции 8 (2026-11-30; закрывается словом пользователя). Под пресетами — «Сейчас — прежнее „Быстрее“: 8 тыс.
    контекста. Новое „Быстрее“ — 16 тыс.» и «Поставить новое»: новое пишется одним нажатием, с теми же вопросами, что
    у любой записи (`old_fast`, `launchOldFast`, `takeNewFast`; прежнее — как его делал `preset_draft`: 8 тыс. или
    меньше по модели, q8_0). Тест окна `test_a_model_set_by_the_old_fast_is_said_so_and_takes_the_new_at_one_click`
    (щелчок мышью) на прежнем коде падает.
  - найдено при шаге 3 порции 6 (2026-11-28): отметка «с инструментами» — по шаблону (`template_tools`), не по делу:
    шаблон может принимать инструменты, а модель — писать вызовы текстом (Flash-Next, 61.6); у встроенного шаблона
    по имени отметки нет. Не чинилось. Предлагается: пробный вызов инструмента по кнопке у модели (или перед первым
    чатом с проектом), итог — в `capabilities.tools`. В `DirectorIssues.md` — проблема 50, рекомендация Ц2.
  - Слова пользователя: «Контекст 8 тыс. по умолчанию в режиме проекта при свободной видеопамяти: описание
    инструментов занимает 2,1 тыс. до первого сообщения». Разведка: своего контекста у режима проекта нет — это
    контекст модели в config.yaml. По копиям config.yaml: до 16.11 16:24 у этой модели было 32768; запись в 16:24
    поставила 8192 и кэш q8_0 — ровно пресет «Быстрее» (`LAUNCH_PRESETS`, `app/ui/model_setup.py` 243); запись 17.11 в
    15:41 — 32768, f16 и слои «сколько поместится» (`--fit on` вместо `-ngl 99`; почему сменились слои — не
    смотрелось).
    ✓ Шаг 4 порции 6 (2026-11-28, выбор пользователя по совету — 16 тыс.; закрывается его словом). «Быстрее»
    (`LAUNCH_PRESETS["fast"]`) — 16384 и q8_0, подпись под пресетами — «~16 тыс.»; записанные настройки моделей не
    меняются, модель, записанная прежним «Быстрее» (8192), ни одним из трёх пресетов теперь не считается. В чате с
    проектом меньше 16 тыс. — предупреждение над полем (шаг 3). Тест —
    `tests/test_plain.py::test_faster_or_better_for_a_local_model` (на прежнем коде — «8192»).
  - Жалоба пользователя, давняя (записана 2026-11-17; тяжесть — «ломает функцию», его слово). Его слова: «Режим
    проекта, чат „web“, выбран режим „Доверенный“, модель Flash-Next Coder (abliterated). На каждом шаге появляется
    окно разрешения: „Править scrape_wikipedia.py“ с кнопками „Разрешить“, „Разрешить: все edit_file в чате“,
    „Разрешить всегда в «web»“, „Отклонить“. Файл лежит внутри папки проекта». Дополнение: «Я нажал „Разрешить всегда в
    «web»“, но окна разрешений продолжили появляться на следующих шагах. … Режим проектов с вопросом на каждом шаге
    непригоден для работы „до результата“». Его решение: «„Доверенный“ не спрашивает ни о чём внутри папки проекта:
    чтение, запись, правка, запуск команд; спрашивает, только если действие выходит за папку проекта; при включении
    режима один раз словами: „Модель сможет менять файлы и запускать команды в проекте без вопросов. Команды могут
    затронуть и остальной компьютер“; смена режима действует сразу, в том числе на идущий ответ». «„Разрешить всегда в
    «web»“ для правки файлов снимает вопросы на все правки в этом проекте, для команд — на все команды в этом проекте.
    Название кнопки должно говорить, что именно разрешается».
    Диагноз (по коду; в TechDoc о «Доверенном» не было ни слова; разговор не читался). «Доверенный» (`trusted_skips` —
    `hub/approvals.py` 240; `hub/chat.py` 1102–1300) без вопроса правит файлы проекта, запускает команды (сетевые
    тоже), читает сайты и ищет, если в чате нет проекта «только локально»; спрашивает разрушительные команды
    (удаление, `git push`, `reset --hard`, команду, которая запускает не названное в строке), команды о данных AFO,
    запись в файл с несохранёнными правками редактора — и всё, правки и команды, после того как чат прочитал
    написанное чужими: страницу, поиск, письмо, ответ API, чужое окно (`read_the_web`, `hub/chat.py` 1312; D19). Тогда
    же ответы «для чата» и «всегда» не действуют: при запросе не читаются (`cover=False`), а «всегда» не записывается
    вовсе — `_close` делает его «один раз» (`hub/approvals.py` 663–676), хотя окно эти кнопки показывает
    (`app/ui/approvals.py` 170–177). Задача о Википедии почти наверняка читала сайт — отсюда окно на каждой правке. В
    чистом чате «всегда» пишется в `permission_rules` и читается при следующем запросе (`_rule_allows`), но ключ у
    правок — имя инструмента (`edit_file` и `write_file` — разные), у команд — точная команда (`grant_key`, 315–328):
    новая команда спрашивается заново. «Разрешить: все edit_file в чате» — все `edit_file` этого чата, пока он не
    читал сайт. Режим читается из базы при каждом действии (`store.context_settings`, `hub/chat.py` 1106, 1198):
    следующее действие идущего ответа берёт новый режим, но окно, открытое в момент смены, остаётся.
    Воспроизведение (2026-11-17; настоящий хаб, настоящий `web_fetch` на маленьком сайте этого компьютера, настоящие
    терминалы, модель — по сценарию; тесты в репозиторий не вошли): прошли «Доверенный» в чистом чате и «следующее
    действие идущего ответа берёт новый режим»; упали «Доверенный» после чтения сайта (окно `edit_file`), «всегда» на
    правки (`write_file` спрошен), «всегда» на команды (`Write-Output two` спрошена), «всегда» после чтения сайта
    (правил — 0, окно снова), «все edit_file в чате» после чтения сайта, окно, открытое при смене на «Доверенный».
    Не чинилось: шаги — по слову пользователя.
  - Жалоба пользователя 2026-11-17, AFO 0.1.15, основной ПК (RTX 5080). Его слова: «установить видеомодель через окно
    нельзя». «Студия, пустое состояние: „Модели для картинок ещё нет“ и кнопка „Поставить модель картинок“. Про видео
    ни слова, хотя Студия снимает видео». «Выбираю „Поиск на Hugging Face“, фильтр „Видео“. Вижу репозитории:
    unsloth/LTX-2.5-GGUF, QuantStack/Wan2.2-I2V-A14B-GGUF и другие, под ними зелёным „AFO ставит её сам — „Установить“ в
    „Рисовать““». «Щёлкаю по unsloth/LTX-2.5-GGUF. Вместо выбора варианта и установки открывается подборка с фильтром
    „Рисовать“: SDXS 512, FLUX.2 klein 4B, Z-Image-Turbo, Wan2.2 TI2V 5B Turbo. LTX-2.5 там нет. При этом подсвечена
    вкладка „Поиск на Hugging Face“». «У MiniMax-H3-Pruned написано „≈ 35,7 ГБ с кодировщиком и VAE — помещается в
    видеопамять — быстро“, у hyperflow-h3-flash — „≈ 32,0 ГБ… помещается“. Карта 16 ГБ, свободно 14,9 ГБ». Дополнение:
    «В 0.1.13 щелчок по такой строке вёл туда же, в подборку „Рисовать“, но тогда других моделей картинок и не было».
    Диагноз (окно без экрана на своём хабе в пустой папке, настоящий поиск Hugging Face, щелчки мышью): на месте пути
    47.7б–48.7д остался переход 0.1.13 — `openFound` (`app/ui/install_view.py` 1162–1167) сначала смотрит `picture`
    и ведёт в «Рисовать», ветка `family` (варианты) — ниже; хаб даёт `picture` всякому репозиторию главного файла
    семейства (`hub/model_install.py` 1118–1121), а 47.8 и 48.6 добавили 26 семейств без карточек — с v0.1.14 у 24
    репозиториев (самые скачиваемые: unsloth LTX, QuantStack Wan, city96 Wan2.1, leejet FLUX и Qwen) щелчок ведёт в
    «Рисовать», где их нет; v0.1.13 — тот же переход при четырёх наборах с карточками. Тесты окна подставляли ответ хаба
    с пустым `picture` у этих репозиториев. Вкладка: `Segmented` сам пишет `value` по щелчку
    (`app/ui/qml/Segmented.qml` 20) и рвёт связь `value: Installer.tab` — программа меняет вкладку, подсветка стоит.
    «35,7 ГБ помещается»: на карту по правилам 47.9 идёт одна модель (12,3 ГБ + 2 + 0,5 против 14,4), кодировщик 18,2 и
    VAE 5,2 — в ОЗУ; слова говорят о всех 35,7. Расчёт на границе оптимистичен: у LTX-2.3 distilled на 48.8 вердикт
    «быстро», движок положил всё в ОЗУ — место «карта минус 1 ГБ» при рабочем столе 1,3 ГБ, кусок кодировщика 0,5 ГБ
    при ≈ 0,8 у gemma. «14,9 ГБ» — не свободное, а «карта минус запас». 47.9 и 48.8 ставили модели через хаб (скрипт
    стенда `one.py`), окно не участвовало. Исправление — раздел «Исправление после 0.1.15: модели картинок и видео из
    поиска» ниже. Попутно: репозиторий кодировщика joeygambino/MiniMax-H3-encoder-GGUF поиск называет моделью
    MiniMax-H3 («≈ 43,5 ГБ»), как AtomicChat в 47 — не чинилось.
  - Жалоба пользователя 2026-11-18, AFO 0.1.16, этот компьютер (RTX 5080). Его слова: «вчём проблема» — снимок
    карточки «LTX-2.5 Q3_K_M — загружается — 0,3 ГБ из 22,1 ГБ · 1,0 МБ/с · ещё ≈ 359 мин». Диагноз (по событиям
    `install.changed` его `hub.db` — копия, только чтение; файлы `engines/downloads`; замеры с этого компьютера):
    установка начата в 14:36, отменена им в 14:39. Первые файлы задания — программа для видео с GitHub (три архива sd.cpp,
    0,94 ГБ); GitHub отдаёт этому компьютеру 0,6 МБ/с на соединение и 8,9 МБ/с на восемь, Hugging Face — 6,5 и 35
    (кусками по 16 МБ). Архив 363 МБ — шесть кусков по 64 МБ: пять пришли, шестой стоял на 56 МБ из 64 — к концу файла
    работало одно соединение. Окно считало время всех 22,1 ГБ по скорости GitHub. Второе, хуже: кодировщик Gemma 4 12B
    (8,4 ГБ) лежит в закрытом репозитории elix3r/gemma4-12b-with-proj-ltx-2.5-GGUF (`gated: auto`, без ключа — 401);
    ключа Hugging Face в его AFO нет — после программы и модели (≈ 12 ГБ) установка встала бы «модель закрыта». Хаб
    смотрит закрытость только главного репозитория найденной модели. Исправление — раздел «Исправление после 0.1.16»
    ниже (решение пользователя 2026-11-18: все три шага, вместе с 0.1.17).
  - Жалоба пользователя 2026-11-19, AFO 0.1.17, этот компьютер (RTX 5080). Его слова: «в чём проблема изучи и скажи» —
    снимок карточки «LTX-2.5 UD-Q3_K_XL — не вышло: gemma4-12b-with-proj-ltx-2.5-Q4_K_M.gguf: файл пришёл
    повреждённым (sha256 не совпал) — скачается заново», кнопки «Повторить», «Показать в проводнике», «Убрать».
    Диагноз (его `data/logs/hub.log` и `data/hf_answers.json` — только чтение; Hugging Face без ключа): провалы в 15:42,
    15:47, 16:04 и 16:15, каждый после 8,4 ГБ дважды (`_fetch`: второй 409 — конец); главная модель (12 ГБ) скачалась.
    Hugging Face показывает список файлов закрытого репозитория тому, кого не пускает, с 64 звёздочками на месте
    каждой sha256 (elix3r/gemma4-12b-with-proj-ltx-2.5-GGUF, проверено в тот день). Хаб 0.1.16 спросил его без ключа
    около 15:07 и сохранил звёздочки; ключ появился после 15:31 — файл качался, а сверялся со звёздочками. Кэш ответов
    (`files:<репозиторий>`) не знает, с каким ключом спрошен, «Повторить» берёт суммы из задания. Слово пользователя
    2026-11-19: «да исправь» — раздел «Исправление после 0.1.17» ниже.
  - Жалоба пользователя 2026-11-27, AFO 0.1.18.1, этот компьютер. Его слова: «ещё не ушло баг который создаёт в трей
    ещё одну afo». Разведка (только чтение: значение Run, журналы окна обеих копий, процессы) — причина одна (вторая,
    записанная сперва, не подтвердилась — п. 2):
    1. При входе в Windows запускается не установленный AFO, а копия из папки разработки: значение «AFO» в
       `HKCU\…\Run` — `"D:\AI model\LocalChat\.venv\Scripts\pythonw.exe" -m app --tray`. У неё своя папка данных
       (`D:\AI model\LocalChat\data`), свой замок и свой сокет (`AFO-45c48d…`, у установленной — `AFO-c5c06…`), и
       установленный AFO, запущенный потом, — второй значок в трее, второй хаб. По журналам окна: 2026-11-23 обе
       жили с 17:42 до 23:10, 2026-11-24 — с 14:33 до 14:51. `set_login` пишет `sys.executable` той копии, где включили
       «Вместе с Windows», а `login_enabled` говорит «включено», куда бы значение ни вело. Вероятно, это и «„Выход“ в
       трее не закрывает AFO» (2026-11-15): «Выход» закрыл одну копию, вторая осталась — запись той жалобы называет
       `pythonw -m app --tray`, запущенный Проводником, как запускает Run.
       ✓ Шаг 2 порции 3 (2026-11-27; закрывается словом пользователя). «Запускать AFO при входе в Windows» включён,
       только если значение запускает эту копию (`login_enabled`: её `python.exe` или `pythonw.exe`, путь — без
       оглядки на регистр). Другая копия — `login_other` (папка копии: `<копия>\python\…` у установленной,
       `<копия>\.venv\Scripts\…` у папки разработки) и `login_other_gone`; переключатель выключен, под ним в «Трей и
       видеокарта» и в «Запуск» — строка с папкой той копии и кнопка «Запускать эту» (`LoginElsewhere.qml`): значение
       становится этой копии. Само, без щелчка, AFO значение не перехватывает (план порции, слово «Начни»). Тесты —
       `test_a_login_value_of_another_afo_copy_is_not_this_ones` (хаб, значение Run в памяти: на прежнем коде
       `login` — True), `test_the_login_switch_says_when_another_afo_copy_starts_at_login` (оба листа, щелчок мышью по
       «Запускать эту»; на прежнем коде строки нет). У пользователя после выпуска: в установленном AFO — «Запускать
       эту».
    2. Не подтвердилось (2026-11-27, шаг 1 порции 3): смена языка (`QuickApp.restart`) и «Остановить хаб» закрывают
       окно и при «крестик прячет в трей». Догадка была: Qt 6 `quit()` сперва закрывает окна, `Main.qml` `onClosing`
       не даёт — выход отменён. Так у `QGuiApplication` (проба offscreen, PySide6 6.12: выход 7), но окно AFO — на
       `QApplication`, а его `quit()` закрывает только окна виджетов, окна QML не спрашивает: та же проба с
       `QApplication` — выход 0, и тест через настоящий процесс окна (трей включён, «Остановить хаб») на прежнем коде
       прошёл. Исправление откатано, кода нет. Попутно, по коду (не проверялось): поэтому при смене языка окно
       уходит, не спросив о несохранённых правках редактора (`Editor.mayClose` зовёт только `onClosing`).
       Шаг 1 порции 8 (2026-11-30): не подтвердилось, кода нет. Окно и правда уходит без вопроса, но правки не
       теряются: `quit()` → `aboutToQuit` → `QuickApp.close` → `controller.shutdown` пишет черновики
       (`editor.write_drafts`, `settle`), и новое окно, показав проект, открывает вкладки «восстановлено» (14.4).
       Проверено пробой на контроллере с подставным хабом: правка за миг до смены (до таймера черновиков в 2 с),
       `setLanguage("en")` с тем же путём до `shutdown` — черновик на диске, новый редактор над той же папкой данных
       открывает вкладку с набранным текстом. Тест в репозиторий не вошёл: исправлять нечего.
  - найдено при шаге 7 порции 3 (2026-11-27), плавающее:
    `tests/test_model_install.py::test_a_paused_download_goes_on_where_its_part_already_took_the_room` упал один раз в
    прогоне тестов загрузки; отдельно прошёл 3 раза из 3, той же группой — 2 из 2. Что сказал, не сохранилось. Место
    для продолжения установщик считает по длине `.part`, не по списку кусков — шаг 7 его не меняет; тест мерит
    свободное место настоящего диска и ставит запас от него — догадка: на диск в это время писало что-то ещё. Не
    проверено.
  - найдено в конце порции 3 (весь pytest 2026-11-27), плавающее:
    `tests/test_ui.py::test_folders_and_sites_for_the_agent_in_the_window` — последним запросом пришёл
    `{"domains": ["pypi.org", "api.example.com", "docs.python.org"]}` (`setDomains`), а не сброс (`resetDomains`):
    оба уходят в фон окна, под нагрузкой — в другом порядке. Отдельно — 3 из 3. Порция этих мест не трогала. Тест ли
    ждёт порядка, которого окно не обещает, или окно может так и записать сайты агента — не проверено.
  - найдено в конце порции 4 (весь pytest 2026-11-27), плавающее:
    `tests/test_ui.py::test_the_card_names_what_always_covers_and_says_the_chat_read_others_text` — после щелчка по
    «Разрешить все правки файлов…» запрос не ушёл (`approvals.count` осталось 2, строка 11254). Отдельно — 2 из 3;
    на коде до порции 4 (`de7bf53`, временная копия) — 4 из 6: не от порции. Догадка: карточка ещё въезжает
    (`ApprovalBanner.qml`, 160 мс), и щелчок попадает туда, где кнопки уже нет. Не проверено.
    Разбор по слову пользователя 2026-11-28 («Сперва узнай из-за чего падают тесты»): наутро не воспроизвёлся — тест
    12 из 12 (и 12 из 12 по четыре сразу, под нагрузкой), его копия с записью состояния — 15 из 15. Причина не
    установлена. Тест теперь щёлкает, когда окно кончило фоновые загрузки, карточка проявилась и кнопка стоит на месте
    два кадра подряд; приложение не менялось. Вернётся — записать, что было на экране (тест печатает).
  - найдено при шаге 1 порции 5 (2026-11-28, стенд): `hub/fit.py` урезает у запроса, который не входит в окно,
    старые результаты инструментов и длинные тексты, но не аргументы прошлых вызовов — тело `write_file`, строки
    `edit_file`. У цели их теперь сворачивает `goals.folded`; обычный чат, где модель за один ответ пишет много больших
    файлов, упрётся в окно с ними. Предлагается: в `fit` — тот же шаг для старых вызовов, что у результатов (их
    длинные аргументы — запиской, сырые блоки провайдера — прочь).
    ✓ Шаг 1 порции 6 (2026-11-28; закрывается словом пользователя). `fit` в первом шаге, от старых к новым, вместе
    с результатами сворачивает и старые вызовы (`call_stubs`): строковый аргумент длиннее `TOOL_MIN` — записка
    `CALL_STUB` («… знаков этого вызова убрано … лежит на диске, прочитайте файл»), имя и id вызова остаются в паре
    с результатом, `provider_raw` и `provider` — прочь (Gemini без них берёт `PLACEHOLDER_SIGNATURE`, Anthropic
    строит вызов из `tool_calls`); последние `KEEP_TAIL` сообщений и сохранённый разговор — целиком. Тест —
    `tests/test_fit.py::test_a_chat_whose_model_wrote_many_big_files_still_fits` (настоящий хаб, двенадцать
    `write_file` по 5 КБ, окно 16 тыс.): на прежнем коде запрос — 44 480 при месте 13 952.
    Там же разобраны два «только в worktree» — ошибки самих тестов, код прав:
    `test_paths::test_default_is_project_data_folder` ждал `<проект>/data` всегда, а `data_paths` берёт её, только
    когда она уже есть (в новой копии и в worktree её нет) — тест проверяет теперь оба случая
    (`test_default_is_the_checkouts_data_folder_or_afos_own`); `test_search[ripgrep]` решал «пропустить, если ripgrep
    нет» при сборе тестов, до подмены папки AFO, — находил ripgrep в настоящей папке AFO пользователя (только
    проверка, есть ли файл) и шёл без него; теперь спрашивает внутри теста: в worktree — пропуск, с ripgrep на PATH —
    3 из 3.
  - Жалоба пользователя 2026-11-27, семнадцать пунктов одним списком, после отправки порции 3. Версию не назвал:
    установлен 0.1.18.1, при входе в Windows запускается копия из папки разработки — на 0.1.18 (жалоба о трее выше).
    Его слова, по пунктам:
    1. «Студия — во вкладке "Режиссёр" невозможно работать, там нет выбора роли.»
    2. «В чате Проекты — некорректно отображается окно цели.»
    3. «В режиме "Проекты" — в "О проектах" зачем нужно Контекст чата, а именно "карта проектов", которые не
       касаются к проекту. Нужно сделать так, чтобы пользователь сам выбрал касаемые проекты.»
    4. «Окно "Цели" не обновляется в реальном времени.»
    5. «Нужно править подтормаживание при прокрутки настройки или другие части ПО.»
    6. «Из-за переполнение контекста режим цель не выполняет коды.»
    7. «По итогам оценки модели в работе в ПО есть нюансы: у моделях плохо работает «внутренний рендер», она пишет
       спанскую классы вслепую, не отслеживая конфликты каскада и валидности CSS grid.»
    8. «В режиме "Студия" нет переключения между режимами "картина" и "видео".»
    9. «Нужно понять, как работает система генерации картинок в самом режиме "Чат".»
    10. «Когда модель пишет ответ, иногда текста, а именно слова в абзаце, увеличивается.»
    11. «В чате не работает воспроизведение видео.»
    12. «Нужно добавить возможность удаление медиа из студии.» — есть с 0.1.18.2 (раздел «Удаление из «Студии»»),
        у пользователя этой версии нет.
    13. «В настройки модели нет возможности настроить генеративные модели "медиа".»
    14. «В "Студии" в окне улучшение не показано скорость скачивание и скачивание не видно в самой настройки.»
    15. «Нет в Студии "Аудио".»
    16. «У скачивание и установкой моделя проблема.»
    17. «В трей появляется два значка.» — тот же, что жалоба о трее выше: шаг 2 порции 3, после выпуска — «Запускать
        эту» в установленном AFO.
    Разведка (2026-11-27, по коду, без запуска; data/ и разговоры не читались). Ни один пункт, кроме 12 и 17, кодом
    после 0.1.18.1 не менялся.
    - 1: сценарий пишет модель роли «Режиссёр», а роль выбирается только в листе «Модели» при «Все модели — общий
      системный промпт» (`ModelsSheet.qml` 152–199, `app/ui/model_setup.py` 215); лист открывается на модели чата —
      путь подсказки «(«Модели» → «Роли»)» (`DirectorView.qml` 509) так не виден. «Собрать сценарий» доступна и без
      модели (`film_view.py` 176: только идея), хаб отказывает 422 (`hub/director.py` 666–668), окно — на 10 с. Модель
      на фильм хаб уже принимает (`director`, `hub/api/films.py` 67, 82), окно её не шлёт.
      ✓ Шаг 2 порции 4 (2026-11-27; закрывается словом пользователя). На вкладке — «Сценарий пишет: <модель>»
      (`filmDirector`, меню: «Как в «Ролях»: …», потом модели чата, кроме Claude Code; у видящих картинки — «видит
      картинки»); фильм, что уже начат, получает модель сразу (`update_film {director}`), новый — с «Собрать
      сценарий». Без модели фильма и роли «Собрать сценарий» не нажимается, подпись — «Выберите модель, которая
      напишет сценарий…»; у облачной — «…фото товара — в облако». Роли, пришедшие от хаба, обновляют окно
      (`_set_roles` → `modelChanged`: и судья цели). Тест — `test_the_director_in_the_studio_makes_a_film_by_clicks`
      (щелчки по меню; на прежнем коде кнопка нажималась без модели), два теста «Режиссёра» берут роль.
    - 2: полоса цели (`GoalBar.qml`, одна в «Чатах» и «Проектах», `Main.qml` 108–113): высота без предела и прокрутки
      (13); высота чата может уйти в ноль (`Main.qml` 96–98); место карточки одобрения не считает полос цели, задач,
      песочницы (`Main.qml` 175); ширина названия в узком окне может стать отрицательной (37); почему цель ждёт или
      встала — только в одной строке с многоточием (111–121). Что именно видел пользователь — не установлено.
      ✓ Шаг 5 порции 4 (2026-11-27; закрывается словом пользователя). На прежнем коде в самом маленьком окне
      (900×560) раскрытая цель с 20 этапами была выше всего места под чат (583 точки при 534). Теперь полоса берёт
      не больше 45 % окна и оставляет разговору 160 точек; строка с кнопками стоит, остальное прокручивается под ней;
      почему цель ждёт или встала — целиком, в несколько строк; карточка одобрения кончается над полосами цели,
      задач, песочницы и папки; высота чата не уходит ниже нуля; название цели не уходит в минус; длинный список
      этапов прокручивается в своём поле. Тест — `test_the_goal_bar_leaves_the_chat_and_the_approval_card_their_room`
      («Чаты» и чат проекта); на прежнем коде падает.
    - 3: «Карта всех проектов» (`ContextSheet.qml` 35–40) — один переключатель, по умолчанию включён: строка о каждом
      проекте AFO (имя, описание, стек; до 2000 токенов — `context.map_layer`, `hub/chat.py` 805–897). Выбора по
      проектам нет: нужны миграция (проекты карты), API, список в листе.
      ✓ Шаг 3 порции 5 (2026-11-28; закрывается словом пользователя). На карте чата — не все проекты AFO: по
      умолчанию проекты чата и связанные с ними подтверждённой связью, и у прежних чатов (`links.chat_map`; выбора
      нет — `map_projects` NULL, миграция 066). В «Контексте чата» переключатель — «Карта проектов», под ним все
      проекты с галочками: сперва проекты чата («проект чата»), потом остальные по имени, у связанного —
      «связан с проектом чата»; щелчок ставит или снимает галочку, и с этой минуты карта — отмеченные (хаб получает
      весь список); «Как по умолчанию» забывает галочки. Действует со следующего сообщения; ни одной галочки — карты
      нет. API: `PUT …/context` берёт `map_projects` и `map_default`, `GET` и `PUT` отдают `map_shown` и
      `map_chosen`; когда меняются проекты чата, окно перечитывает карту. Заголовок карты для модели — «Projects on
      this computer that concern this chat». Тесты — `test_a_chats_map_holds_its_projects_and_the_linked_ones_or_
      those_the_user_ticked` (настоящий хаб: три проекта, связь подтверждена, старый чат, галочки, ни одной, как по
      умолчанию), `test_the_maps_projects_are_ticked_in_the_context_sheet` (окно, щелчки мышью); на прежнем коде
      первый падает (на карте — проект, который к чату не относится), второй — тоже (списка нет).
    - 4: полоса цели обновляется только по событиям `goal.*` (`goal_view.py` 384–402). Пока идёт ход (до 30 шагов),
      событий нет: счёт пишется в конце хода без события (`hub/goals.py` 1361–1385); ход, ждущий видеокарту, — без
      события (1509); «проверка», похоже, не снимается до следующего хода (догадка: `goal.check` шлётся под замком
      хода, и GET видит его занятым — 803, 982); после переподключения цель не перечитывается (`controller.py` 827,
      1321); загрузки цели идут без порядка (`app/tasks.py` 77).
      ✓ Шаг 4 порции 4 (2026-11-27; закрывается словом пользователя). Догадка о «проверке» подтвердилась: на прежнем
      коде GET сразу после `goal.check` отвечал `checking: true` (замок хода держит и запуск следующего). Теперь
      `checking` — сама проверка (`Goals._checking`: от `goal.checking` до записи проверки). Новые события (не в
      ленте): `goal.turn` (ход начался, его номер), `goal.counted` (ход посчитан — и когда цель за это время
      поставили на паузу или сняли), `goal.waiting` (ход ждёт видеокарту). Полоса: «идёт ход N», «ждёт видеокарту» и
      почему, «проверка» — до слова проверки; ответ хаба, пришедший после более нового, не показывается; при новой
      встрече с хабом цель перечитывается. Тесты — `test_the_window_hears_each_turn_begin_and_end_and_the_check_ends_
      with_its_word` (настоящий хаб, события записываются у настоящей шины), `test_the_goal_bar_says_the_turn_at_work_
      what_it_waits_for_and_keeps_no_stale_check`; на прежнем коде падают оба.
    - 5: окно рисуется процессором (`app/ui/main.py` 35–41, нарочно: память карты — моделям), Python — в том же
      потоке. По коду (замера нет): лист установок пересобирает все свои списки каждую секунду загрузки, и закрытый
      (`install_view.py` 564, 646–701, 1532–1546); «Студия», пока рисует, дважды в секунду пересобирает списки и
      смотрит файлы на диске (`visual_view.py` 328–358, 533–545); у строк чата — привязка к `contentY` при
      `cacheBuffer: 20000` (`ChatView.qml` 21, 40); картинка в чате — без `sourceSize` (`ToolCalls.qml` 109–117).
      Листы настроек сами небольшие (до ~150 элементов).
      ✓ Шаг 6 порции 4 (2026-11-27; закрывается словом пользователя). Журнал окна (`app.log`, только строки
      `app.hitches`, читал, не меняя): с 22.11 — задержки 0,16–2,7 с, почти все без Python (занят сам Qt: раскладка,
      рисование), три — в `video_surface.py:52 paint` (кадр видео). Причина, найденная по коду и тестом: чат держит
      строки разложенными на 20000 точек вокруг экрана, и видео в них играло дальше — разбирало и рисовало кадры в
      потоке окна, невидимое. Теперь видео в чате играет, только пока его строка на экране (`onScreen` строки →
      `VideoPlayer.inSight`): ушло с экрана — пауза на своём месте, вернулось — дальше оттуда; поставленное на паузу
      человеком так и стоит. Замерено и не причина: одна секунда загрузки модели стоит окну ~15 мс (лист установок
      пересобирает списки и закрытым) — в «Стабилизацию», если лаги останутся. Не сделано: картинка в чате без
      `sourceSize` (рисуется из полного размера; замера нет). Тест — `test_a_chats_video_scrolled_out_of_sight_pauses_
      and_goes_on_from_there` (настоящий плеер Qt, WebP и MP4); на прежнем коде падает.
      ✓ Шаг 6 порции 5, картинка (2026-11-28; закрывается словом пользователя). Картинка в чате читается не больше
      рамки показа (`sourceSize.width` — 420 точек с учётом масштаба экрана, `ToolCalls.qml`), и поставщик картинок
      окна отдаёт не больше, чем просят (`visual_view.shrunk`: форма та же, крупнее не делает; без размера — как
      есть), — и миниатюрам «Студии» и «Режиссёра», где размер уже был задан. Тест — `test_a_chats_picture_is_read_
      at_the_size_it_is_shown` (настоящее окно, картинка 1600 × 900): на прежнем коде — 1600 точек в рамке 420.
    - 6: ответ, обрезанный концом контекста (`finish_reason "length"`), молча теряет вызовы инструментов и
      сохраняется как готовый (`hub/chat.py` 705–718): ни модель, ни цель об этом не знают, проверка — «не готово»,
      следующий ход длиннее. «Обрезано по лимиту» окно пишет только при `max_tokens` (`presenter.py` 110). Не
      урезаются (`hub/fit.py` 116–178): слои контекста каждого хода, аргументы прошлых вызовов (тела `write_file` и
      `edit_file`), описания инструментов. Сжатие — только у целей с этапами (`hub/goals.py` 667–722). На стенде с
      моделью не проверялось. Предложение пользователя того же дня: «а что если сделать compact перед заполнением
      чата и после продолжить и уже выполненых частей типа 2 шага назад очистить их кеш и контекст».
      ✓ Шаг 1 порции 4 (2026-11-27; закрывается словом пользователя). Ответ, обрезанный в вызове (`length`,
      `max_tokens`), — модели записка `CUT_CALL` (вызов не выполнен, сделать частями), и ход идёт дальше, до двух раз
      за ход (`MAX_CUTS`); окно пишет «обрезано по лимиту» и при `length`. Свёртка (`goals.folded`, `fold_point`):
      запрос цели больше 60 % места модели (`FOLD_AT`; `chat._share` считает, как fit) — ходы, кроме двух последних,
      по строке в одном сообщении хаба: вызовы с тем, что назвали, и кодом выхода, последние слова, проверка, с которой
      ход начался, что добавил пользователь; строки этапов — как были. Из слоёв контекста этих ходов — только не
      заменённые позже, договор цели — на месте. Ход, который сам больше места, — его результаты, кроме трёх
      последних, запиской. Точка свёртки помнится по чату (`_folded`) и двигается, только когда запрос снова за 60 %:
      модель перечитывает контекст раз на свёртку; после перезапуска хаба считается заново. Тесты —
      `test_an_answer_cut_off_in_its_tool_call_is_told_so_and_goes_on`, `test_a_goals_old_turns_fold_before_its_window_
      fills` (настоящий хаб, проверка цели — настоящие команды PowerShell, модель по сценарию с окном 16K),
      `test_folding_keeps_the_layers_no_later_one_replaced_and_notes_old_results_in_a_long_turn`, `test_answer_meta`;
      на прежнем коде падают все. С настоящей моделью на стенде не проверялось.
      ✓ Шаг 1 порции 5 (2026-11-28, стенд; закрывается словом пользователя). Настоящая модель — Qwen3-VL 8B Q8_0 с
      окном 16K (свой llama-swap стенда на 8799, хаб стенда с кодом worktree и всей изоляцией; AFO, llama-swap и
      данные пользователя не тронуты; видеокарта — после `nvidia-smi`, после проверки отпущена). Цель: шесть модулей
      по 60 записей (~3 КБ каждый), проверка — команда Python. Цель достигнута за один ход, но этот ход и показал
      дыру: свёртка внутри длинного хода убирала старые результаты, а вызовы `write_file` несли весь записанный текст
      дальше — после каждой свёртки запрос занимал 72, 87, 93 % места. Теперь вызов, чей результат свёрнут, оставляет
      короткие аргументы (путь), длинные — запиской `CALL_FOLDED` (`goals._called`; сырые блоки провайдера у такой
      строки не идут, иначе текст вернулся бы). Повтор на стенде — девять модулей: свёртки дают 51–53 %, цель
      достигнута за 5,5 мин, 39 тыс. токенов за ход при окне 16K. Полоса цели: `goal.turn` — через 0,5 с после
      постановки, `goal.counted`, `goal.checking`, `goal.check` — в ту же секунду, что ход кончился. Тест —
      `test_a_long_turn_folds_the_text_its_old_calls_wrote` (настоящий хаб, модель по сценарию: восемь файлов в одном
      ходе); на прежнем коде падает. Не сделано: обычный чат без цели урезает только старые результаты и тексты
      (`hub/fit.py`), аргументы старых вызовов — нет: ответ из многих записей большого файла может упереться в окно
      (пункт «найдено при шаге 1 порции 5» ниже).
    - 7: `page_snapshot` (Edge без окна, `hub/snapshot.py`) отдаёт только картинку — ни ошибок консоли и CSS, ни
      размеров блоков; предлагается лишь координатору агентов с моделью, которая видит картинки (`hub/agents.py`
      304–307), не в чате, проекте и цели (`hub/chat.py` 120–127, 644–651).
      ✓ Шаг 2 порции 5 (2026-11-28; закрывается словом пользователя). Новый инструмент `page_check`
      (`hub/pagecheck.py`) — у новых чатов (с проектом и без), значит, и у целей, и у агентов (`DEFAULT_TOOLS`; в
      профиле — «проверять свои страницы в браузере»); прежние чаты держат свой список (D14). Edge без окна, как у
      `page_snapshot` (свой пустой профиль во временной папке, интернет — в прокси, которого нет, только страницы
      этого компьютера и HTML-файлы проекта или копии задачи), но через его DevTools (`--remote-debugging-port=0`:
      порт этого компьютера на секунды проверки, адрес Edge пишет в папку профиля; разговор — `websockets`).
      Страница открывается на двух-трёх ширинах (`widths`, по умолчанию 1280, 768, 375; уже 600 — как телефон, с
      учётом `<meta name="viewport">`), ответ — словами: ошибки скриптов и `console.error` с файлом и строкой,
      файлы, которых нет, отдельно — что не пришло из интернета (не ошибка страницы); CSS, который браузер отбросил:
      свойства, которого нет, значения, которого он не берёт (`CSS.supports` в самой странице), селектора, который
      он не читает (весь блок отброшен), неизвестного at-правила (`@tailwind` без сборки), — с файлом и строкой, и
      в атрибутах `style`; на каждой ширине — страница шире окна, блоки за краем (внешние, не внутри прокрутки),
      блоки нулевого размера, в которых есть текст или картинка, картинки, которые не загрузились. Модели, которая
      видит картинки (`vision` — да), — ещё снимок на первой ширине: хранится с чатом (окно показывает под вызовом)
      и идёт ей со следующим запросом, как у `page_snapshot`. Модели с окном меньше 32K — короткое описание.
      `page_check` — в `READING` и `OUTSIDE`, как `page_snapshot`. Проверка — около 1 с на ширину. Тесты
      (`tests/test_pagecheck.py`, настоящий Edge): разбор CSS по кускам; страница с ошибками на 1280 и 375 — всё
      названное выше и ничего из того, что браузер берёт (`var()`, свои свойства, `-moz-`, `@font-face`), снимок,
      Edge после проверки не остаётся; чистая страница — «Nothing found», страница без viewport на телефоне,
      страница сервера этого компьютера; чат с проектом: модель пишет страницу и проверяет её — видящая получает
      слова и снимок, невидящая — слова; порт хаба не открывается. На прежнем коде падают все (инструмента нет).
    - 8: переключатель «картинка | видео» есть — в левой колонке «Студии» (`StudioView.qml` 187–193), только когда
      стоят модели обоих видов (`visual_view.py` 260–267); в «Режиссёре» колонки нет (142).
      ✓ Шаг 8 порции 4 (2026-11-27; закрывается словом пользователя). «Картинка | Видео» в «Студии» — всегда (решение
      48.8 «один вид — переключать нечего» снято жалобой). Вид без модели — бледный, при наведении «Модели для видео
      ещё нет — щелчок откроет «Установки»», щелчок открывает «Установки» на его моделях (`Installer.offer`), а
      «Студия» остаётся на том, что есть. Тест — `test_the_studio_with_only_video_models_films` (щелчок мышью); на
      прежнем коде падает.
    - 9 (вопрос): в чате рисует инструмент `generate_image`; он есть у чата, если модель картинок стояла, когда чат
      начался (`hub/chat.py` 644–651; список инструментов чата потом не меняется — `hub/store.py` 200–212). Очередь —
      та же, что у «Студии»; картинка — под строкой инструмента, щелчок открывает её в «Студии». Чип «Нарисовать» —
      другое: переносит текст в «Студию», и картинка в чат оттуда не возвращается.
    - 10: причина проверена разборщиком (markdown-it с настройками чата, `app/render.py` 114): кусок ответа
      «Вот варианты:\n-» — заголовок второго уровня (125 %) на весь абзац над «-»; со следующим словом («- первый») —
      снова абзац и список. «Итог\n=» — заголовок первого уровня (140 %).
      ✓ Шаг 7 порции 4 (2026-11-27; закрывается словом пользователя). Пока ответ идёт, его последняя строка из одних
      «-» или «=» ждёт следующего слова (`rows.streaming`: и при смене темы во время ответа); пришёл ответ целиком —
      читается весь, заголовок, написанный так, остаётся заголовком; ответ, оборванный на полуслове, сохраняет и эту
      строку. Тест — `test_a_paragraphs_words_keep_their_size_while_the_answer_streams`; на прежнем коде падает.
    - 11: видео в чате — результат `generate_video` (WebP в `data/blobs`); плеер ждёт MP4 (`visual_view.py` 357–386,
      408–418), пока его нет — стоит первый кадр (`VideoPlayer.qml` 105). MP4 делается сразу, только если ffmpeg уже
      скачан (`hub/visual.py` 1368–1398), иначе ждёт ~86 МБ ffmpeg; не вышло — ролик без перемотки, отказ помнится
      до открытия «Студии» (`visual_view.py` 716). Догадка, не воспроизведено.
      ✓ Шаг 3 порции 4 (2026-11-27; закрывается словом пользователя). Воспроизведено в настоящем окне без экрана:
      пока MP4 готовится, первый кадр стоит (на прежнем коде тест видит один цвет, `{0}`); плеер с настоящим MP4 от
      ffmpeg хаба играет и перематывает (тест 48.12.8) — в нём причины нет. Теперь, пока MP4 нет, WebP играет
      (`VideoPlayer.qml`: `playing: visible`), а MP4 продолжает с кадра, где был WebP (`at` → `handover`; перемотка —
      когда плеер загрузил файл: раньше она терялась), не с начала — так и не «начинается дважды» (48.12.8). Подпись
      снова «готовлю перемотку… В первый раз AFO скачает ffmpeg (~86 МБ)»: ролик идёт, ждёт перемотка (шаг 5 порции 3
      писал «готовлю видео…», пока ролик стоял). То же в «Студии». Тесты —
      `test_a_chats_video_card_plays_on_the_same_player_and_keeps_no_frames`,
      `test_the_studios_player_goes_to_any_frame_and_keeps_none` (`plays_meanwhile`, `takes_on`). Не проверено: папка
      данных окна не та, что у хаба (две копии AFO), — карточка без файла.
    - 13: модели картинок и видео в лист «Модели» не попадают (`hub/gateway/openai_compat.py` 224–225). Шаги, cfg и
      сэмплер — с установки, из флагов каталога (`hub/model_install.py` 1708–1712); `steps` и `cfg` ролика хаб
      принимает, окно не шлёт, как и негатив и зерно (`visual_view.py` 827–833, 884–892).
      ✓ Шаг 4 порции 5 (2026-11-28; закрывается словом пользователя). В «Студии» под «Быстрее ↔ Качественнее» —
      «Настройки модели» (раскрываются): шаги, «Сила подсказки» (cfg), «Чего не должно быть» (негатив) и «Зерно» —
      для модели, которой будет нарисована картинка или снято видео; пустое поле — как при установке (бледно — что
      там), пустое зерно — каждый раз новое; сохраняется, когда ввод закончен (Enter или уход из поля), неверное —
      словами, не отправляется; «Как было» — всё как при установке. Хаб хранит их у модели (`settings`
      `visual.own`, `visual.set_own`; `PUT`/`DELETE /v1/visual/models/{id}/own`, 404 — нет такой модели) и берёт
      в `draw` и `video` (`tuned`): своё в запросе — первым («Ещё вариант» — новое зерно), затем модели, затем
      установка; шаги и cfg картинки пишутся в задание; спустившись на модель легче (`made_with` в `_run`), картинка
      рисуется её шагами, не шагами заказанной. Чат рисует через тот же `draw` — с теми же настройками.
      «Нарисовать» больше не шлёт зерно −1: зерно решает хаб. Тесты —
      `test_a_models_own_settings_draw_and_film_until_as_it_was` (хаб с поддельным движком: тело запроса движку,
      PNG «parameters», ролик, «как было», ступень ниже) и `test_a_models_own_settings_are_set_in_the_studio_and_put_back`
      (окно: клики и ввод с клавиатуры); оба падают на прежнем коде. Не проверено на настоящих моделях: влияние шагов
      и cfg на картинку — дело движка, хаб передаёт их как раньше передавал установочные.
    - 14: части «Улучшить…» и «Звук фильма» — не установки моделей: в листе «скачивается: N %» без скорости и времени
      (`enhance_view.py` 360–382, `hub/enhance.py` 634–643, `hub/sound.py` 40); в «Установках» и строке состояния их
      нет, после закрытия листа не видны нигде.
      ✓ Шаг 9 порции 4 (2026-11-27; закрывается словом пользователя). Хаб считает скорость скачивания части по
      последним 3 секундам (`hf.measure`; новый этап — заново) и шлёт её в `enhance.changed` и `sound.changed`. Лист
      пишет как у моделей: «скачивается: 50% · 23 МБ из 45 МБ · 5,0 МБ/с · ещё ≈ 5 с». На вкладке «Установки» —
      карточка каждой скачиваемой части (имя, «Улучшить ролик» или «Звук фильма», полоса, та же строка), и когда её
      лист закрыт. Не сделано: строка состояния внизу окна их не показывает. Тесты —
      `test_a_parts_download_tells_its_speed` (настоящий хаб, архив идёт две секунды), `test_a_video_is_improved_
      from_the_studio_and_a_film_by_clicks`, тест «Звука фильма»; на прежнем коде падают.
      ✓ Шаг 6 порции 5, части (2026-11-28; закрывается словом пользователя). Строка внизу окна показывает и
      скачивание части «Звука фильма» или «Улучшить…», когда установки моделей нет: имя, полоса, «скачивается: 50% ·
      … · ещё ≈ …», в подсказке — для чего часть; щелчок открывает «Установки» (`InstallView.status` теперь
      `statusChanged` — и от `partsChanged`; `parts_line`). На вкладке «Установки» — и готовые части: имя, для чего,
      «установлено · N ГБ», «Удалить» (с вопросом, как в их листе; `partsHere`, `removePart`); их состояние
      спрашивается при открытии листа, даже если «Звук фильма» и «Улучшить…» не открывались (`load_sound`,
      `load_parts`). Тест — `test_a_parts_download_is_in_the_status_bar_and_the_parts_here_are_in_installs` (окно,
      клики); на прежнем коде падает.
    - 15: режима «Звук» в «Студии» нет: голос, музыка и звуки этапа 53 — только «Звук фильма…» в «Режиссёре»
      (`DirectorView.qml` 538–547); хаб делает звук лишь при склейке фильма (`hub/director.py` 1137, 1144, 1265).
      ✓ Шаг 5 порции 5 (2026-11-28; закрывается словом пользователя). В переключателе «Студии» — «Картинка | Видео |
      Аудио»; «Аудио» не требует модели картинок или видео (и в пустой «Студии» — кнопка «Аудио: голос, музыка,
      звуки»). Слева: «Голос | Музыка | Звуки», текст или описание (у каждого своё), голос из девяти (меню) или длина
      (музыка 15 с / 30 с / 1 мин, звук 3 / 5 / 10 с), нужная часть движка звука — «Скачать» и «Стоп» тем же путём,
      что в «Звуке фильма…» (лицензия спрашивается так же), «Прочитать» / «Сделать музыку» / «Сделать звук». В центре
      — плеер выбранного звука (`AudioPlayer.qml`: пауза, перемотка, время; громкость — общая «Студии»), «Сохранить
      как…» (WAV) и список сделанных: что, голос, длина или «в очереди / делаю… / не вышло», ▶, ✕, «Удалить» (с
      вопросом; плеер отпускает файл до удаления). Хаб: `hub/sound_pieces.py` (таблица `sound_pieces`, миграция
      067; `/v1/sound/pieces` — список, создание, ✕, удаление, файл; событие `sound.piece`) — очередь по одному,
      карта берётся как для звука фильма (`Sound.working`), те же слова ещё раз — другое зерно (`take`; у музыки
      `music_args` теперь принимает его), оставшиеся от остановленного хаба — «не вышло» при запуске, файл, который
      держит Windows, удаляется с повтором две секунды. Тесты — `test_the_studios_pieces_of_sound_are_made_listed_
      stopped_and_removed` (хаб и поддельный движок — настоящий процесс) и `test_the_studio_makes_a_voice_music_and_
      a_sound_and_plays_them` (окно, клики); оба падают на прежнем коде. Не проверено: настоящие модели звука (их нет
      на стенде — 2,6–5,8 ГБ, скачивание не разрешалось) и звук из колонок. Известное ограничение: музыка и звуки
      по описанию на русском выходят хуже — модели учились на английском (подсказка в поле говорит об этом;
      режиссёр фильма пишет их по-английски сам). Найдено полным прогоном в конце порции: переключатель длины был с
      разными вариантами у музыки и у звуков, и `test_every_switch_in_the_window_follows_a_click` считал его двумя
      переключателями (11 вместо 10 в `StudioView.qml`); теперь варианты одни — «short / middle / long», подписи и
      секунды у каждого вида свои (`audio_view.LENGTHS`).
    - 16: что именно — не сказано. В 0.1.18.2 (у пользователя нет) исправлены пять сбоев ускорения и пробы; после
      него, не выпущено, — начатые куски после перезапуска хаба и чужая модель на карте. Открыто: кодировщик
      MiniMax-H3 в поиске как модель, плавающий тест места при продолжении.
      Аудит 2026-11-29 (слово пользователя «Про 16 проверь навернека я там что-то нашёл но забыл что именно сделай
      маленький аудит»). Читалось, ничего не меняя: журналы окна и хаба обеих копий AFO, записи установок в копии их
      баз, `D:\AI model\llama-swap\config.yaml`; разговоры не читались. 27.11 у пользователя — 0.1.18.2 (обновился в
      09:56; запись выше «установлен 0.1.18.1» — неверна). Установок, оборванных сбоем, после 19.11 нет: LTX-2.5 и
      Qwen-Image (22.11), Qwen3.5-4B BF16 (23.11) дошли до конца с пробой; в config.yaml 36 моделей, файлы всех на
      месте. Найдено:
      1) 23.11 в 03:19 — шесть щелчков «Установить» за 7 с у `Harsha001/LTX-2.5-22B-dev-uncensored-ROCmFPX`
         (Q4_0_ROCMFP4) и шесть отказов «ваш ключ туда не пускает» (`app.log` окна). Отказ верный (репозиторий
         закрыт, `gated: auto`), но модель — для видеокарт AMD: метки `amd`, `rocm`, `rocmfp4`, в репозитории
         заплатка к движку `sdcpp-rocmfpx.patch`, кодировщик — `…-Q8_0_ROCMFPX.gguf`. В движке картинок AFO
         (stable-diffusion.cpp master-1053, сборка cuda12, `ggml-base.dll`) таких форматов нет — есть q4_0, mxfp4,
         nvfp4. Прими пользователь условия — AFO скачал бы ~29 ГБ, которые на его карте не запустятся: формат берётся
         из имени файла (`hf.quant_of`), и ни поиск, ни установка не спрашивают, знает ли его движок. «Установить» под
         строкой «закрыто» (`InstallSheet.qml`, `installRepoClosed`) нажимается снова и снова.
         ✓ Шаг 3 порции 7 (2026-11-29; закрывается словом пользователя). `hf.foreign` по имени файла: «amd» —
         формат для видеокарт AMD (`ROCMFP`: Q4_0_ROCMFP4, Q8_0_ROCMFPX), «other» — ik_llama.cpp (IQ4_KS, IQ2_KT,
         …_R4) и выброшенные из ggml (Q4_0_4_4, Q4_0_4_8, Q4_0_8_8). Такой вариант — модели llama.cpp и картинки или
         видео — с оценкой `foreign` и словами «не для этой видеокарты: формат для видеокарт AMD (ROCm), движок AFO
         его не читает» (или «формат другой сборки llama.cpp…»), не рекомендуется, «Установить» у него не нажимается
         (тон «error»), хаб отказывает 422 раньше, чем говорит «закрыто». Строка поиска у репозитория, чьё имя или
         метки говорят ROCmFP, — те же слова. Тесты: `test_a_variant_in_a_format_afos_engines_do_not_read_is_marked_
         and_not_installed` (настоящий хаб, подставной Hugging Face) и в окне `test_a_found_model_for_amd_cards_says_
         so_and_its_variant_is_not_installed` (щелчки мышью); на прежнем коде падают. По имени — потому что у
         закрытого репозитория заголовок файла не прочесть; формат, которого нет в этих списках, не отмечается.
         ✓ Шаг 4 порции 7 (2026-11-29; закрывается словом пользователя). Пока часть модели закрыта для ключа,
         «Установить» у вариантов не нажимается (`InstallSheet.qml`, `can`); рядом с «Открыть страницу на Hugging
         Face» — «Проверить снова» (`Installer.recheck`): хаб спрашивает Hugging Face заново (`fresh`), а не верит
         «закрыто» ещё минуту (`CLOSED_TTL_S`); варианты на экране не пропадают. Модель разговора из закрытого
         репозитория теперь тоже говорит «закрыто» до щелчка (`closed_of`), а не только отказом установки. Тесты:
         `test_a_closed_chat_model_is_said_before_its_install_and_asked_again_when_checked` (хаб; подставной Hugging
         Face знает «условия приняты» — `ACCEPTED`), в окне `test_a_closed_model_installs_after_its_terms_are_
         accepted_and_checked_again`; прежний `test_a_part_closed_on_hugging_face_is_said_before_anything_downloads`
         ждёт неактивную кнопку вместо отказа. На прежнем коде все три падают.
      2) Проба при установке (`_try`, `hub/model_install.py`) принимает ответ llama-swap «group is shutting down»
         (он перечитывает файл или выгружает прежнюю модель) за «не запускается с этими настройками» и берёт контекст
         вдвое меньше (`smaller`). 14.11 так у трёх из десяти добавленных с диска: Kimi-VL-A3B (32K → 16K), gemma4:12b
         (16K → 8K), qwen3.5:2b-q8_0 (32K → 16K); в config.yaml сейчас у `gemma4-12b` 8192, у `qwen3.5-2b-q8_0` 16384
         (у Kimi-VL — 100000, поменяно позже). Подбор (`tuning.py`, `RELOADING`) и проба Strata (45.5) этот ответ
         пережидают, проба моделей llama.cpp — нет.
         ✓ Шаг 2 порции 7 (2026-11-29; закрывается словом пользователя). Проба, встретив «shutting down»
         (`tuning.RELOADING`), спрашивает снова с теми же настройками каждые 2 с до 60 с (`TRIAL_RELOAD_RETRY_S`,
         `TRIAL_RELOAD_S`); эти ответы не пишутся попытками. llama-swap занят всё это время — проба пропущена
         словами «llama-swap всё время останавливал модели… проверится при первом разговоре», настройки как записаны.
         Подставной llama-swap отвечает так на следующие N вопросов (`FakeLlamaSwap.stopping`); тест
         `test_a_trial_that_meets_llama_swap_stopping_its_models_asks_again_with_the_same_settings` на прежнем коде
         падает: 16384 → 8192 → 4096 → 4096 «auto». Две модели пользователя с урезанным контекстом не тронуты.
      3) Обе копии AFO — установленная и папка разработки (0.1.18, на 159 коммитов позади; её запускает вход в
         Windows) — берут один llama-swap на 8080 и один `config.yaml` при двух разных базах. Копия, которая сама
         запустила llama-swap, при выходе останавливает его «со всем, что он запустил»: 24.11 в 14:51 копия разработки
         закрылась и остановила llama-swap, которым с 14:33 пользовалась установленная; та запустила его снова только в
         16:04, после своего перезапуска. Лечит «Запускать эту» (шаг 2 порции 3) — после выпуска; чтобы хаб не
         останавливал llama-swap, которым пользуется другой хаб, — не сделано.
         ✓ Шаг 2 порции 8 (2026-11-30; закрывается словом пользователя). Перед «Выход» хаб ищет другие хабы AFO на
         этом компьютере: порты, которые слушают программы Python, кроме него самого, и их открытый `/v1/health`
         (`autostart.hubs_sharing`). Хаб, который идёт через тот же llama-swap, — и llama-swap остаётся как есть: не
         выгружается и не останавливается, ответ — `shared`, в журнале — порт и версия того хаба. `/v1/health` теперь
         говорит порт своего llama-swap на этом компьютере (`llama_swap_port`); копия старше этого (0.1.18.x) его не
         говорит — считается, что её llama-swap на 8080, как у пользователя. Тест `test_quitting_leaves_llama_swap_
         alone_while_another_afo_copy_goes_through_it` — настоящий второй `python -m hub` со своей папкой данных и
         подставной llama-swap процессом: на прежнем коде — `stopped`; второй хаб остановлен — `stopped`, как раньше.
         На компьютере пользователя (только чтение, 2026-11-30) поиск нашёл его хаб на 8766 (AFO 0.1.18) за 0,06 с.
      4) `tests/test_model_install.py` на коде worktree — 62 из 63; упал плавающий
         `test_a_paused_download_goes_on_where_its_part_already_took_the_room` (пункт «найдено при шаге 7 порции 3»),
         и теперь видно как: после «Продолжить» загрузка 120 с стоит в «скачивается» без ошибки, а не «не хватает
         места». Отдельно — 4 из 4; причина не искалась.
         ✓ Шаг 6 порции 7 (2026-11-29; закрывается словом пользователя). Причина: свободное соединение забирает
         у медленного кусок (`hf._share`), и скорость куска считалась от его начала, вместе с ожиданием первого
         байта. Когда первый байт идёт дольше `STEAL_AFTER_S` (соединение с «localhost» здесь ~2 с; в жизни —
         медленная линия или переадресация CDN), только что забранные куски забирались снова ещё до своего первого
         байта — по кругу, и загрузка стояла в «скачивается». Повтор на подставном Hugging Face: при `STEAL_AFTER_S`
         1 с — 40 с «скачивается», 108 забираний; при 2 с — 15,1 с и 8. Теперь кусок судится от первого байта
         (`_Span.first`), а забранный не забирается снова, пока не пришёл его первый байт (до 10 с, `TAKEN_WAIT_S`):
         те же повторы — 7,1 с и 5 забираний, 4,6 с и 0. Тест `test_a_part_taken_over_is_not_taken_again_before_its_
         first_byte` (настоящий хаб, подставной Hugging Face с задержкой первого байта — `FakeHub.first_byte_s`) на
         прежнем коде падает: один кусок спрошен 4 раза. Файл тестов — 67 из 67; плавающий тест — в нём.
      Попутно: в config.yaml видеомодель LTX-2.5 описана «рисует картинки» (известное, `_configure_pictures`).
      Отдельно от п. 16 — пункт «найдено при аудите п. 16» ниже (кнопка «Сохранить» редактора проекта).
  - найдено при аудите п. 16 (2026-11-29, журнал окна и код): кнопка «Сохранить» редактора в «Проектах»
    (`ProjectView.qml`, `saveFile`) зовёт `Editor.check()` без вкладки, а слот с этапа 14.4 (`61230bc`) ждёт её
    (`check(key)`, `app/ui/editor.py`): QML бросает «Insufficient arguments» до `Editor.save()`, и файл не
    сохраняется. У пользователя — дважды 24.11 в 15:47 (0.1.18.1); в коде worktree строка та же. Ctrl+S в самом
    редакторе (`CodeEditor.qml`) сохраняет. Тест смотрит только, видна ли кнопка (`test_code_editor.py`).
    ✓ Шаг 1 порции 7 (2026-11-29; закрывается словом пользователя). Кнопка зовёт один `Editor.save()`: он сам
    сверяет текст показанной вкладки и сохраняет её. Тест (`test_together.py`,
    `test_the_project_editors_save_button_writes_the_file`) — настоящий хаб и папка проекта, щелчок мышью по
    «Сохранить» в окне: файл на диске — набранный текст; на прежнем коде падает с той же «Insufficient arguments».
  - Жалоба пользователя 2026-11-29. Его слова: «И ещё в чате когда модель сделал промпт и снегирировал рисунок оно
    не открывается в чате а открывается напрямую в студии». Разведка (по коду, окно не запускалось): картинка
    инструмента `generate_image` стоит под строкой вызова, не шире 420 точек (`ToolCalls.qml`, `toolPicture`);
    щелчок по ней — `Visual.fromChat` и `App.openUi("draw")`: «Студия» с этой картинкой как образцом «По картинке»
    (29.6б; подсказка «Щелчок — нарисовать по этой картинке»). Посмотреть её крупно в самом чате нельзя. Сама, без
    щелчка, «Студия» из чата не открывается: туда ведут только щелчок по картинке и чип «Нарисовать». Видна ли у
    пользователя картинка в чате вообще — не установлено.
    ✓ Шаг 5 порции 7 (2026-11-29, по совету — на вопросы о картинке ответа не было; закрывается словом
    пользователя). Щелчок по картинке открывает её крупно поверх чата (`PictureViewer.qml`, через `Loader` в
    `ToolCalls.qml` — только пока открыта; читается в размер окна): «Нарисовать по ней» — в «Студию» с ней как
    образцом (прежнее действие щелчка), «Сохранить как…» — PNG, куда скажет человек (`Visual.saveChatPicture`;
    JPEG или WebP облачной модели переводится в PNG), «Закрыть», Esc или щелчок рядом — назад в чат. Подсказка
    над картинкой — «Щелчок — открыть крупно». Тест `test_a_chats_picture_opens_large_in_the_chat` (окно, мышь;
    сохранение — ответом диалога) на прежнем коде падает.
- Найдено проходом по всем переключателям окна (шаг 2 исправления после 0.1.15, 2026-11-17), не чинилось: пока над
  экраном агента карточка одобрения, низ экрана (панель «когда» под вводом) не прокручивается в вид — высота
  содержимого `column.height + 48` (`app/ui/qml/AgentView.qml` 161) не считает места карточки, а колонка сдвинута на
  него (170; `reserveTop` — `Main.qml` 132). Переключатель «Когда» панели расписания (`scheduleWhen`,
  `SchedulePanel.qml` 31) не показывается нигде: единственная панель — под вводом агента, с `chooser: false`.
  ✓ Шаг 6 порции 8 (2026-11-30; закрывается словом пользователя). Высота содержимого экрана агента считает место
  карточки: `column.height + 48 + view.reserveTop` — низ экрана задачи под карточкой прокручивается в вид. Тест окна
  `test_the_agents_screen_scrolls_to_its_bottom_under_the_approval_card` (карточка над задачей, прокрутка до конца)
  на прежнем коде падает. «Когда» панели — не ошибка: под вводом агента выбор «сейчас / по времени / по событию» —
  чипом в самом вводе (`chooser: false`, `SchedulePanel.qml` 12), он в `UNSHOWN_SWITCHES` по делу.
- Найдено перед 48.8 (2026-11-15), не чинилось — по слову пользователя: «Выход» в трее не закрывает AFO. Пользователь
  нажал его дважды — окно (`pythonw -m app --tray`, запущено из Проводника в 13:39), хаб (8766) и llama-swap (8080)
  живы, в `data/logs/app.log` после запуска нет «the window closed». Для 48.8 окно и хаб остановлены вручную, как
  делает «Выход» (окно, затем `POST /v1/shutdown`), llama-swap пользователя — только выгружен.
- Неудобно (из ревью, открыто): слова отказа у Wan2.1-FLF2V с одним первым кадром; кадры отменённого задания остаются
  до общей чистки; память окна (PNG картинок без предела, кадры плеера при скрытой Студии); поток окна (выбор кадра,
  «Сохранить как…»); цикл хаба (base64 готового видео и кадров); лента очереди пересобирается на каждый шаг; холст
  может остаться «в очереди»; удаление файлов после десяти отказов Windows сдаётся молча; остатки «Нарисовать» (палитра
  команд, настройки; «картинка не нарисована» у видео после перезапуска хаба — ✓ 48.10г); отмена во время загрузки модели и
  «вторая половина ждёт в ОЗУ» (по исходнику — перечитывается с диска) — покажет 48.8. Найдено при 48.8: описание
  блока видеомодели в config.yaml — «установлена AFO: рисует картинки» (`hub/model_install.py` 1896); у семейства
  `ltx-2.3-distilled` в репозитории unsloth/LTX-2.3-GGUF хаб не отмечает рекомендованный вариант — только у `-dev`;
  id установленной LTX — с двойной приставкой: `ltx-2.3-ltx-2.3-22b-distilled-1.1-q4_0` (имя в llama-swap — «LTX-2.3
  ltx-2.3-22b-distilled-1.1 Q4_0»).
- Полный прогон после 48.7 (1238 из 1240) нашёл две гонки: тест 48.1 ждал два запроса поиска по порядку, а они идут
  разом (`asyncio.gather`) — сравниваются без порядка; работник видео объявлял задание «running» раньше, чем держал
  карту (`_set` ждёт базу) — чат мог успеть взять карту: теперь `_free.clear()` — до «running», чтение кадров и всё до
  запроса — внутри `try`, кадр, что не прочитался, — ошибка задания, а не карта навсегда занята.
- Риски: LTX и MiniMax-H3 на 16 ГБ — только «медленнее», ролик — десятки минут: проба короткая, очередь и «Стоп» на
  виду; кодировщик LTX-2.5 в GGUF — чужой, подтвердит только ролик; пара экспертов — обе половины в одной установке,
  отмена и удаление — обеих; umt5 и VAE Wan делят многие семейства — счёт 47.3; новый режим окна — палитра команд,
  горячие клавиши и «Нарисовать» из чата ведут в Студию.

### Исправление после 0.1.15: модели картинок и видео из поиска

Жалоба пользователя 2026-11-17 («Стабилизация» выше). Решения пользователя 2026-11-17: шаги 1–5 подряд, без его
слова между ними, один отчёт в конце; выпуск 0.1.15 не трогается — это следующая версия. Остановка — только если тест
не падает на старом коде, нужна настоящая модель, правка выходит за файлы шага больше чем на один файл, затронуты его
`data` или GitHub. Тест каждого шага щёлкает мышью в окне без экрана и сначала падает на старом коде.

- Шаг 1. Щелчок по найденной модели — её варианты, вердикт по памяти и «Установить» прямо в «Поиске»: окно идёт по
  семейству (`family`), переход в «Рисовать» по `picture` убран — и у наборов с карточками. Подпись строки — «щелчок
  покажет варианты». Файлы: `app/ui/install_view.py`. Тест — `tests/test_together.py`: настоящий хаб, подставной
  Hugging Face, окно; щелчок по репозиторию двух семейств даёт оба варианта, «Установить» ставит выбранный.
  ✓ Сделано: `openFound` — по `family`, ветка `picture` и текст «„Установить“ в „Рисовать“» ушли; строка без оценки —
  «щелчок покажет её варианты». Наборы с карточками тоже открывают варианты (находка «три набора вели в другой
  раздел» закрыта шагом); вариант, который и есть модель карточки, хаб ставит как установку карточки — без `found`
  (`install_pictures`: `card` и главный файл набора), карточка видит её установленной; у семейств без карточек — как
  прежде, найденной. Второй файл — `hub/model_install.py`. Помощники тестов окна: `item_saying` и `click` —
  `tests/test_ui.py` (щелчок мышью; окно без экрана раскладывает элементы только при отрисовке — сначала
  `grabWindow`). Тест — `test_a_found_model_clicked_in_the_search_shows_its_variants_to_install` (на старом коде
  щелчок не открыл вариантов: «Подборка»). `test_the_search_s_filters_licences_and_pictures_in_the_window` — строка
  набора, как её шлёт хаб (`family` рядом с `picture`), щелчок — варианты.
- Шаг 2. Подсветка переключателя — там, где содержимое: `Segmented` не пишет `value` сам, владельцы без внешней связи
  (бюджеты — три, проект — один) пишут сами. Файлы: `app/ui/qml/Segmented.qml`, `BudgetsSheet.qml`,
  `ProjectSheet.qml`. Тест: щелчок по «Поиску», затем программа меняет вкладку — подсветка за ней; и проход по всем
  переключателям окна: щелчок меняет и подсветку, и выбор владельца.
  ✓ Сделано: `Segmented` по щелчку только говорит `picked`; бюджеты («Для чего», «Период», «После лимита») и облако
  проекта пишут выбор сами. Тесты — `tests/test_ui.py`: `test_a_switch_shows_the_programs_own_change_after_a_click`
  (щелчок по «Поиску», потом `showJobs` — подсвечены «Установки»; на старом коде — «Поиск») и
  `test_every_switch_in_the_window_follows_a_click`: чат, проект с файлом и его «История», агент с панелью пределов и
  расписанием, Студия с картинкой-образцом и все панели справа (модели, мастер, бюджеты, установка с поиском, «Ещё
  фильтрами» и вариантами) — каждый видимый переключатель щёлкается мышью по каждому варианту, и тех, что варианты
  открывают; подсвечен щёлкнутый, у владельца — он. Найдено переключателей в окне столько же, сколько их в QML (57),
  кроме `UNSHOWN_SWITCHES` — «Когда» расписания нигде не показан («Стабилизация»). Без своей записи бюджеты теряли
  выбор — тест это ловит (проверено: «Период» без `onPicked` — падение). Язык по щелчку перезапускает окно: в тесте
  `QuickApp.restart` только отмечается — иначе каждый прогон оставлял запущенный AFO без окна (его хаб занял 8765;
  остановлены 2026-11-17). Честно видно теперь: «Программы» снимают решение, язык ждёт перезапуска, «Быстрее ↔
  Качественнее» без открытого чата не меняется — раньше подсветка стояла на щелчке.
- Шаг 3. Пустая Студия предлагает и картинки, и видео: «Поставить модель картинок» — «Подборка», «Рисовать»; «Поставить
  модель для видео» — «Подборка» к проверенной Wan2.2 TI2V 5B Turbo (рамка `shownSet`); рядом ссылка «Другие модели
  для видео» — «Поиск», фильтр «Видео», «Поместится в видеопамять». Каждая кнопка сама ставит вкладку. Файлы:
  `app/ui/qml/StudioView.qml`, `app/ui/install_view.py`.
  ✓ Сделано: в пустой Студии — «Моделей для картинок и видео ещё нет», две кнопки и ссылка; все три зовут
  `Installer.offer` (картинки, видео, другие модели для видео), он сам ставит вкладку, назначение, фильтры и
  открывает окно установки. Рамка — у карточки набора с `kind: video` из каталога (`shownSet`; прежняя рамка 41.2
  после шага 1 не ставилась никем); окно прокручивается к ней один раз, когда открыто и карточка сделана
  (`shownAsked`, `revealFramed` — третий файл, `app/ui/qml/InstallSheet.qml`). Поиск сохраняет набранные слова и
  «Ещё фильтры» — они видны в окне. Тест — `test_the_empty_studio_offers_a_model_for_pictures_and_one_for_video`
  (`tests/test_ui.py`): окно оставлено на «Установках», щелчки мышью по трём местам — вкладка, назначение, рамка и
  прокрутка к Wan2.2 TI2V 5B Turbo в окне высотой 480, «Видео» и «Поместится» в поиске; на старом коде — падение:
  кнопка картинок открывала окно на «Установках».
- Шаг 4. Слова о памяти: сколько на видеокарте, сколько в памяти компьютера, сколько скачается на диск; кодировщик и VAE
  не входят ни на карту, ни в ОЗУ — «не хватит памяти компьютера»; у семейства, не проверенного вживую, — «по расчёту,
  не проверялась»; описание модели в каталоге о скорости не говорит (вердикт с ним не спорит); строка «для новой
  модели ≈ … видеопамяти» говорит, что это. Файлы: `hub/model_install.py`, `hub/model_catalog.json`,
  `app/ui/install_view.py`.
  ✓ Сделано: `picture_place` (и `variant_place` пары) — к вердикту `picture_fit` байты на карте (`card`: модель, и
  кодировщик с VAE, если остаток карты их держит) и в памяти компьютера (`ram`: остальное; у «медленнее», «без
  видеокарты», «не хватит» — всё). Строка поиска и каждый вариант: «на видеокарте ≈ 12,3 ГБ, в памяти компьютера ≈
  23,4 ГБ — быстро · скачается ≈ 35,7 ГБ» (скачается — без частей, что уже лежат у других моделей, 47.3); у
  «нет» — «не хватит памяти компьютера: нужно ≈ …, есть ≈ …»; слова вердиктов картинок — свои
  (`PICTURE_VERDICTS`), у чата прежние. Семейство без `checked` в каталоге — «(по расчёту, не проверялась)»;
  `checked` — у десяти, что запускались вживую: четыре карточки, Qwen-Image 2.1 Turbo, FLUX.3 klein, Qwen-Image
  (2512) — 47.9, Wan2.2 TI2V 5B, Wan2.2 I2V A14B, LTX-2.3 distilled — 48.8. Описания в каталоге — без скорости и
  памяти (у тринадцати убрано «за секунды», «на 16 ГБ — медленно», «быстрая», «от 6 ГБ» и т. п.; шаги — числом).
  Строка над окном: «RTX 5080: модели можно занять ≈ 14,9 ГБ видеопамяти из 15,9 ГБ — остальное оставлено рабочему
  столу и другим программам». Отказ установки найденной видеомодели — «…: не хватит памяти компьютера». Тест —
  `test_a_found_picture_model_says_what_goes_on_the_card_and_what_into_memory` (`tests/test_together.py`: настоящий
  хаб, подставной Hugging Face, окно, щелчки мышью: строка над окном, модель на карте и части в памяти, вариант, «не
  проверялась», проверенное семейство без пометки, «не хватит памяти компьютера»; каталог — без слов о скорости). На
  старом коде падает и на каталоге, и на окне (строка «для новой модели ≈ 14,9 ГБ»). Поправлены прежние тесты этих
  слов: `test_a_found_picture_model_says_what_it_needs_here`, `test_a_found_picture_model_installed_from_the_search`
  и строка над окном.
- Шаг 5. Расчёт на границе: запас под рабочий стол и другие программы — сколько они занимают на самом деле, не меньше
  запаса человека (1 ГБ); кусок кодировщика — его самый крупный тензор из заголовка файла на Hugging Face; запас меньше
  0,5 ГБ — «впритык». Тест — числа 48.8: LTX-2.3 distilled Q4_0 на 16 ГБ при рабочем столе 1,3 ГБ — не «быстро».
  Файлы: `hub/model_install.py`, `hub/hf.py`, `common/gguf.py`.
  ✓ Сделано. Запас «по факту» — только у моделей картинок и видео: их движок (auto-fit sd.cpp) сам раскладывает
  модель по тому, что свободно на карте при запуске. `room()` даёт `picture_gib` — карта минус то, что держат рабочий
  стол и другие программы (`Installer._others`: замер, пока llama-swap не держит модели, — его модель считалась бы с
  ними, а для картинки он её выгрузит; пока держит — прежний замер), не меньше запаса человека. У чата место прежнее —
  «по компьютеру» (38.1): иначе ноутбук с Ollama на 5,6 ГБ снова «ничего не помещается», а llama.cpp, в отличие от
  sd.cpp, по свободному не раскладывает (38.2 — слова «закройте лишние программы»). Кусок кодировщика —
  `Installer._staging`: самый крупный тензор кодировщиков набора (не VAE) из заголовка их файлов на Hugging Face —
  GGUF (`common/gguf.largest_tensor`) или safetensors (`hf.largest_tensor`), один раз за жизнь хаба; не прочёлся —
  прежние 0,5 ГиБ. Остаток меньше `TIGHT_GIB` (0,5 ГиБ) — вердикт `tight`: «впритык: если другие программы займут
  чуть больше видеопамяти — медленнее», рекомендованным такой вариант не становится, вопроса «найти меньшую» нет
  (`FITS` окна — четвёртый файл, `app/ui/install_view.py`). Тест —
  `test_a_found_video_model_at_the_cards_edge_is_not_called_fast` (`tests/test_together.py`): настоящий хаб, окно,
  щелчки мышью; размеры файлов — как у настоящих (Hugging Face стенда отдаёт килобайты), заголовок кодировщика —
  настоящий GGUF с `token_embd` 262144 × 3840 в Q6_K (≈ 0,8 ГБ, как у gemma-3-12b), рабочий стол 1,3 ГБ на 16 303
  МиБ: вариант — «в памяти компьютера ≈ … — медленнее», на старом коде — «на видеокарте ≈ 12,7 ГБ … — быстро»;
  у чата — 14,9 ГБ, у картинок — 14,6; замер держится, пока llama-swap держит модель; 11 500 МиБ — «впритык», 11 000
  — «быстро». Qwen-Image-2512 Q4_K_S на 14,9 ГиБ (`test_model_install.py`) — теперь «впритык» (0,4 ГиБ). Тесты,
  что обнуляют запасы под файлы стенда в килобайты, обнуляют и `TIGHT_GIB`.
- Полный прогон после шага 5 (без `tests/test_computer.py`, 2026-11-17): 1318 тестов, 1317 прошли. Упал
  `test_dxgi_sees_the_cards_the_registry_knows` — тот же, что после 12д: реестр записывает встроенной Intel 37 ГБ;
  `common/hardware.py` эти шаги не трогали.
- Решения пользователя 2026-11-17: эти пять шагов, починка видеокарт и `/scenes/` в `.gitignore` — версия 0.1.16
  (0.1.15 уже на GitHub); шаги по разрешениям «Доверенного» — 0.1.17.
- Видеокарты (слово пользователя: тест не зависит от железа этого компьютера; в мастере и «Проверить систему» первой
  — карта, на которой работает AFO; встроенной графике не приписывать общую память). ✓ Сделано:
  `hardware.with_dxgi` — у карты, которой DXGI насчитывает своей памяти меньше `INTEGRATED_GIB`, видеопамяти нет
  (`integrated`, мастер пишет «память общая с ОЗУ»); карту DXGI ищет по имени, иначе — единственную того же
  производителя; DXGI молчит — слово реестра. `hardware.running_first` — карта `build_for` первой: мастер
  (`hub/setup.py`) и «Проверить систему» (`hub/diagnostics.py`, «… (память общая с ОЗУ)»). Сборка llama.cpp при
  молчащем драйвере NVIDIA — Vulkan на NVIDIA, а не на встроенной; компьютер только со встроенной — процессор.
  Тесты: `test_integrated_graphics_has_no_video_memory_of_its_own` (числа основного ПК, железо не читается),
  `test_the_wizard_shows_the_card_afo_runs_on_first` (настоящий хаб), строка видеокарт в
  `test_the_system_check_says_what_to_do` — на старом коде падают все три; `test_dxgi_sees_the_cards_the_registry_
  knows` больше не сравнивает память реестра с DXGI на этом компьютере.

### Исправление после 0.1.16: загрузка моделей картинок и видео

Жалоба пользователя 2026-11-18 («Стабилизация» выше). Решение пользователя 2026-11-18: три шага, выходят вместе с
шагами по разрешениям «Доверенного» в 0.1.17; сначала эти три, потом разрешения (обе работы правят TechDoc и перевод).
Тест каждого шага сначала падает на старом коде; сервер загрузок в тестах — настоящий, на этом компьютере.

- Шаг 1. Закрытые части видны до загрузки: хаб спрашивает Hugging Face о каждом закрытом (`gated`) репозитории
  частей модели с ключом человека (или без него); не пускает — варианты говорят, на какой странице принять условия и
  куда вставить ключ, «Установить» ничего не начинает. Файлы: `hub/hf.py`, `hub/model_install.py`,
  `app/ui/install_view.py`, `app/ui/qml/InstallSheet.qml`.
  ✓ Сделано: `hf.readable` — первый байт файла с ключом (или без), переадресация не открывается; 401/403 — закрыто,
  нет ответа — «открыто» (скажет сама загрузка). `Installer._closed` спрашивает только репозитории с `gated` в их
  сведениях; «закрыто» помнит 60 с (`CLOSED_TTL_S`), «открыто» — час, каждое для своего ключа (в памяти — отпечаток
  ключа, не он сам); перед установкой «закрыто» спрашивается заново. `picture_details` отдаёт `closed` и слова
  (`closed_words`: без ключа — «войдите, примите условия на этой странице и вставьте ключ (тип Read) в „Настройки →
  Подключения“», с ключом — «ваш ключ туда не пускает…»); окно — заметка `installRepoClosed` и кнопка «Открыть
  страницу на Hugging Face» (прежняя заметка «Модель закрыта» — только о главном репозитории и не вместе с новой).
  `install_pictures` и `install` (у чата — закрытый главный репозиторий) отказывают 403 этими словами до программы и
  файлов. Тест — `test_a_part_closed_on_hugging_face_is_said_before_anything_downloads` (`tests/test_together.py`:
  настоящий хаб, окно, щелчки мышью; стенд Hugging Face — `CLOSED`, 401 без `hf_good`): заметка и страница видны,
  «Установить» — ошибка с этими словами, ни задания, ни архива с GitHub, ни файла; с ключом заметки нет, установка
  доходит до конца. На старом коде заметки нет.
- Шаг 2. Честное время: пока качается программа с GitHub, окно пишет время её, а не всей модели; время модели — по
  скорости её файлов. Файлы: `hub/model_install.py`, `app/ui/install_view.py`.
  ✓ Сделано: `_download` перед архивом программы (`role: engine`, они идут первыми) запоминает, где кончаются
  оставшиеся архивы (`_engine_end`), перед файлом модели — забывает (и в `finally`); `install.progress` несёт
  `engine_left` — сколько программы осталось. Окно (`time_left`): пока он не ноль — «программа для видео: ещё ≈ …»
  (у картинок — «программа для рисования») по нему и текущей скорости; потом — остаток всей модели по скорости её
  файлов, как прежде. И строка внизу окна, и карточка установки. Тест —
  `test_the_time_said_while_the_engine_comes_from_github_is_the_engines` (`tests/test_together.py`: настоящий хаб,
  его события по настоящему WebSocket — в `on_event` окна, как их отдаёт поток событий; GitHub стенда медленнее
  Hugging Face — `FakeHub.github_slow`): у каждого события, пока идёт программа, время — её остатка, после — модели.
  На старом коде хаб остатка программы не говорит.
- Шаг 3. Последний медленный кусок не тянется один: свободное соединение забирает вторую половину самого медленного
  куска; файл на диске и докачка после перезапуска — прежние. Файл: `hub/hf.py`.
  ✓ Сделано: кусок в пути — одна или несколько частей (`_Span`: начало, конец, сколько записано, когда пришёл последний
  байт). Соединение, которому нечего взять, не уходит, а раз в 0,1 с (`STEAL_LOOK_S`) ищет (`_share`) часть, которой
  её соединению нужно дольше `STEAL_AFTER_S` (2 с; судится не раньше, чем через столько же от начала), и забирает
  вторую половину её остатка — а если соединение стоит (2 с без байта), всё, кроме одного куска чтения (`CHUNK`);
  забранное — не меньше `STEAL_MIN` (4 МБ). Медленное соединение пишет только до своего конца (читается под замком
  перед каждой записью; оставленный ему кусок чтения — не меньше того, что оно может писать в этот миг) и закрывается.
  Кусок готов, когда готовы все его части; список готовых кусков (`.parts`), sha256 и файл — прежние. Обрыв части —
  как у куска (0.1.15, шаг 5): с места обрыва; не вышло за три попытки — следующая попытка загрузки идёт с того, что
  лежит от начала куска без пропуска (`_contiguous`). Число в окне — байты на диске всех частей (`_on_disk`), назад не
  идёт. Молчащее соединение куска рвётся через 30 с вместо 120 (`PIECE_READ_S`). Тест —
  `test_a_slow_piece_is_shared_with_a_free_connection` (`tests/test_model_install.py`, настоящий сервер стенда; одно
  соединение — секунда на 16 КБ, `FakeHub.slow_once`): файл целый за < 2,5 с (кусок один — 4 с), свободное соединение
  взяло его остаток; обрыв забранной части (`break_once`) — спрошено с места обрыва. На старом коде никто не берёт.
  Стенд: соединение с «localhost» на Windows ждёт ~2 с (сначала ::1) — тест идёт на 127.0.0.1.
  Живая проверка (2026-11-18, этот компьютер, настоящий GitHub, `sd-master-5a1ba5d-bin-win-cuda12-x64.zip` 363 МБ во
  временную папку, sha256 сверена, файл удалён; одна за другой): новым кодом — 78 с (4,4 МБ/с), части забирались 10
  раз; прежним (`hf.py` до шага) — 266 с (1,3 МБ/с), последние 50 МБ — по 0,2–1 МБ/с одним соединением.
- Полный прогон после шага 3 (без `tests/test_computer.py`, 2026-11-18): 1323 теста, все прошли. Версия не менялась:
  0.1.17 собирается после шагов по разрешениям «Доверенного».

### Исправление 0.1.17: «Доверенный» по правилам

Жалоба пользователя 2026-11-17 («Стабилизация» выше: окно разрешения на каждом шаге в «Доверенном»). Решения
пользователя 2026-11-18: «Доверенный» работает как режим auto в Claude Code, описание которого он прислал, — обычное в
проекте идёт молча, опасное не выполняется и не спрашивается (модель читает отказ и ищет другой путь), человека зовут
только в тупике; сначала на правилах, без модели, модель-проверяющий — второй очередью (после этих шагов, по его слову).
Пункт «Стабилизации» закрывает только его слово после проверки в окне.

Правила «Доверенного» после шагов:

- Молча: правки файлов проекта и обычные команды в нём, чтение сайтов и поиск (если в чате нет проекта «только
  локально») — и после того, как чат прочитал написанное чужими (страницу, поиск, письмо). Прежнее «после чтения сайта
  спрашивать всё» в «Доверенном» снято его решением; риск — текст страницы может подсказать модели действие — назван
  ему 2026-11-18.
- Отказ без окна, всегда: команда, которая читает данные самой AFO (ключи, база).
- Отказ без окна, а на втором отказе подряд — окно человеку: удаление и необратимое (`DESTRUCTIVE`), команда, которая
  запускает не названное в строке (`OPAQUE`), разрушительный инструмент чужого MCP-сервера.
- Окно, как прежде: запись в файл, открытый в редакторе с несохранёнными правками.
- «Спрашивать», «Песочница», «Только чтение», уровни автономного агента, ограничения «Цели» — не меняются, кроме
  шагов 3 и 4.

Шаги (тест каждого сначала падает на старом коде; настоящий хаб, настоящий `web_fetch` на сайте этого компьютера,
настоящие терминалы, модель — по сценарию):

- Шаг 1. После чтения сайта «Доверенный» не спрашивает правки и обычные команды. Файлы: `hub/chat.py`,
  `hub/mcp_server.py` (Claude Code), `hub/agents.py` (проверки пакета координатора).
  ✓ Сделано: «читал чужое» (`read_the_web`) больше не отменяет доверие — в `_write_file`, `_run_command`, `_mcp_tool`
  (`hub/chat.py`), в `approval_prompt` Claude Code (`hub/mcp_server.py`) и в `_allow_checks` (`hub/agents.py`); у
  остальных режимов оно по-прежнему выключает ответы «для чата» и «всегда» (до шага 4). Тест —
  `test_a_trusted_chat_that_read_the_web_goes_on_without_cards` (`tests/test_together.py`: настоящий хаб, страница с
  сайта этого компьютера, правка и команда в настоящем терминале — ни одной записи в `approvals`); на старом коде —
  окно `edit_file`. Прежние проверки «после сайта доверенный спрашивает» (`tests/test_web.py`, `test_websearch.py`,
  `test_claude_code.py`) переписаны на новое правило.
- Шаг 2. Опасное — отказ с причиной вместо окна; второй отказ подряд в чате — окно; данные AFO — отказ всегда. Отказ
  записывается в `approvals` (кто решил — правила). Файлы: `hub/chat.py`, `hub/approvals.py`, `hub/mcp_server.py`,
  `hub/context.py` (слова модели о её правах).
  ✓ Сделано: `approvals.trusted_refuses` — None (делается молча), слова отказа или '' (спросить): данные AFO —
  `TRUSTED_NEVER` всегда; разрушительное (`destructive`, у чужого MCP — класс `destructive`) — `TRUSTED_NOT_YET`, а
  сразу следом — вопрос. `ChatService.trusted_verdict` помнит чаты с последним отказом (`self.refused`; обычная
  команда или показанное окно счёт снимают, правка — нет), пишет отказ в очередь (`ApprovalQueue.refused`: `denied`,
  `decided_by = 'rules'`, слова — в `comment`; событие `approval.decided` без хранения). На полигоне и в «Полном»
  отказ говорит сам вопрос (`_decision`), как прежде. Им же идут команды (`_run_command`), чужие MCP (`_mcp_tool`) и
  Claude Code (`approval_prompt`). Слова прав в контексте модели (`RIGHTS_NOTES["trusted"]`) — по новым правилам.
  Тест — `test_a_trusted_chat_is_refused_what_cannot_be_undone_and_asked_only_when_it_insists`
  (`tests/test_together.py`): `git push` — отказ и запись правил, обычная команда идёт; два разрушительных подряд —
  окно на втором; данные AFO дважды подряд — два отказа, окна нет. На старом коде — окно на первом `git push`.
- Шаг 3. «Всегда в проекте»: для правки — все правки файлов проекта, для команды — все команды проекта (кроме тех, что
  спрашиваются каждый раз); кнопка называет, что разрешается. Прежние правила (точная команда, имя инструмента)
  действуют. Файлы: `hub/approvals.py`, `app/ui/approvals.py`, `app/ui/projects.py`.
  ✓ Сделано: `approvals.rule_key` — правило проекта: `write` у любого инструмента записи (`WRITE_TOOLS`, свои и Claude
  Code), `command` у любой команды (`COMMAND_TOOLS`), у остального — прежний ключ (сайт у `web_fetch`, программа у
  `screen_act`); без ключа (разрушительное, сеть, данные AFO) правила нет, как прежде. `_close` пишет в
  `permission_rules` его, `ask` принимает и его, и прежний ключ. Запрос несёт `rule` — окно называет кнопку:
  «Разрешить все правки файлов в «web»», «Разрешить все команды в «web»» (`app/ui/approvals.py`); в списке правил
  проекта — «все правки файлов», «все команды» (`app/ui/project_rows.py`, а не `projects.py`). Тест —
  `test_always_in_the_project_covers_every_edit_or_every_command_of_it` (`tests/test_together.py`): после «всегда» на
  `edit_file` другой чат пишет `write_file` без окна, после «всегда» на команду — другая команда без окна, сетевая
  спрашивается. На старом коде — «всегда в «proj»» и окно на втором инструменте.
- Шаг 4. Ответы «для чата» и «всегда» действуют и после чтения сайта; карточка говорит, что чат читал чужой текст.
  Файлы: `hub/chat.py`, `hub/approvals.py`, `app/ui/approvals.py`.
  ✓ Сделано: `cover=not tainted` убран из `_write_file`, `_run_command`, `_mcp_tool` и `approval_prompt` — ответ «для
  чата» и правило проекта читаются и в чате, который читал чужое (`cover` остался у проверок пакета координатора и у
  несохранённых правок). Запрос несёт `tainted` (`ApprovalQueue.reads` — `ChatService.read_the_web`, ставит
  `hub/server.py`); окно — `readOthers` и строка на карточке «Этот чат читал чужой текст…» (`ApprovalCard.qml`,
  `approvalReadOthers`). Тесты — `test_an_answer_for_the_chat_or_the_project_holds_after_reading_the_web`
  (`tests/test_together.py`: после сайта «для чата» на правку и «всегда» на команду — следующие без окна; на старом
  коде вторая правка спрашивается) и `test_the_card_names_what_always_covers_and_says_the_chat_read_others_text`
  (`tests/test_ui.py`, настоящее окно: слова кнопки шага 3 и строка).
- Шаг 5. Смена режима действует сразу: открытое окно этого чата закрывается как разрешённое, если «Доверенный» его не
  спросил бы. Гонка: запрос записан в базу, но ещё не ждёт ответа — ждать начинает до записи. Файлы:
  `hub/api/conversations.py`, `hub/approvals.py`, `hub/chat.py`.
  ✓ Сделано: `PUT /v1/conversations/{id}/context` с `mode` зовёт `ChatService.mode_changed`: в «Доверенном» открытые
  запросы чата (`ApprovalQueue.open_of`) закрываются как разрешённые хабом (`settle`: `allowed`, `auto`, `hub`), если
  он их не спросил бы, — запись (не поверх несохранённых правок), обычная команда (`trusted_refuses` — None),
  неразрушительный инструмент чужого MCP, сайт и поиск (если нет проекта «только локально»); разрушительное, данные
  AFO, свои инструменты агента и рабочий стол остаются человеку. Гонка: `ask` ставит ожидание (`_waiting`) до записи
  строки и не шлёт `approval.requested`, если ответ уже пришёл. Тесты — `test_switching_to_trusted_lets_the_open_card_go`
  (`tests/test_together.py`: окно правки открыто, режим сменён — ответ идёт дальше, окно `git push` остаётся; на
  старом коде окно правки стоит) и `test_an_answer_that_comes_before_the_request_waits_is_not_lost`
  (`tests/test_approvals.py`: ответ сразу после записи строки; на старом коде `ask` ждёт вечно).
- Шаг 6. Слова при включении «Доверенного» в чате: «Модель сможет менять файлы и запускать команды в проекте без
  вопросов. Команды могут затронуть и остальной компьютер» — «Включить» и «Отмена»; описание режима — по новым
  правилам. Файлы: `app/ui/qml/ContextSheet.qml`, `app/ui/controller.py`, `app/ui/rows.py`.
  ✓ Сделано: `Controller.setChatMode("trusted")` из другого режима сначала спрашивает (`_ask`, общий
  `ConfirmDialog`): «Включить «Доверенный»?» и два предложения пользователя; «Включить» — режим сохраняется
  (`_set_chat_mode`), «Отмена» — остаётся прежний; в другие режимы и из «Доверенного» в «Доверенный» — без вопроса.
  Вход один для меню под вводом (`Composer.qml`) и переключателя листа «Контекст». У профилей агентов (`AgentsSheet`)
  вопроса нет. Описания режима — в меню (`rows.CHAT_MODES`) и в листе — по новым правилам. Тест —
  `test_turning_trusted_on_says_once_what_the_model_may_do` (`tests/test_ui.py`, настоящее окно, щелчки по «Отмена»
  и «Включить»); на старом коде окна нет и режим пишется сразу.
- Шаг 7. «Недавно заблокировано»: отказы правил этого чата в окне, у каждого «Разрешить» — следующая такая же попытка
  модели пройдёт один раз. Файлы: `hub/approvals.py`, `hub/api/approvals.py`, окно разрешений.
  ✓ Сделано: миграция 054 — `approvals.pass` (`open` — разрешено, ждёт попытки; `used` — прошло).
  `ApprovalQueue.blocked` — отказы правил за сутки, новые сверху, не больше 20, у каждого `never` (данные AFO);
  `let_through` ставит `open` (данные AFO и уже разрешённое — 409); `take_pass` — тот же чат, тот же инструмент, то же
  действие (команда сравнивается без лишних пробелов): пропуск тратится, `approval.decided` без хранения.
  `ChatService.trusted_verdict` смотрит пропуск до отказа и до вопроса — так он действует и у команд, и у чужих MCP, и
  у Claude Code. Маршруты (только окно): `GET /v1/approvals/blocked`, `POST /v1/approvals/{id}/pass`. Окно: под щитом
  раздел «Недавно заблокировано» (`WaitingPopup.qml`) — команда, чат, давность, «Разрешить» или слова состояния;
  щит виден и без ожидающих, пока есть что разрешить (`Approvals.blockedCount`); новый отказ — строка-подсказка.
  Тесты — `test_what_the_rules_refused_is_listed_and_can_be_let_through_once` (`tests/test_together.py`, настоящий
  хаб и терминал: отказ `git push`, «Разрешить», та же команда идёт, следующая — снова отказ) и
  `test_what_trusted_did_not_do_is_listed_under_the_shield_with_allow` (`tests/test_ui.py`, настоящее окно, щелчок).
- Конец: весь pytest, перевод (`--sync` и английский), строки карты файлов.
  ✓ Сделано 2026-11-18: весь pytest прошёл (1333 теста, двумя частями: прогон оборвался на тесте всех
  переключателей окна — он не знал вопроса «Включить «Доверенный»?» шага 6; тест отвечает «Включить», остаток
  пройден заново); каталог перевода — 3054 текста, пропусков нет; строки карты файлов — миграция 054, маршруты,
  `WaitingPopup.qml`. Жалобу в «Стабилизации» закрывает слово пользователя после проверки в окне.

### Исправление после 0.1.17: суммы, которые прячет Hugging Face

Жалоба пользователя 2026-11-19 («Стабилизация» выше: «файл пришёл повреждённым» у кодировщика LTX-2.5). Слово
пользователя 2026-11-19 — «да исправь» на план из диагноза: сумма, не похожая на настоящую, — неизвестна; список файлов
перед установкой спрашивается с ключом; ответ без ключа не хранится как настоящий; «Повторить» докачивает только
кодировщик.

- ✓ Сделано: `hf._tree` — один разбор списка файлов для `repository` и `files`: сумма — только 64 шестнадцатеричных
  знака (`hf.sha256_of`), иначе None; ответ несёт `hidden` — Hugging Face спрятал суммы (спрошен без ключа, который
  он пускает). `hf.sums` — суммы файлов на данном снимке репозитория (commit). Хаб: `Installer._listed(repo,
  sums=True)` спрашивает заново ответ со спрятанными суммами — так спрашивают установка картинок и видео
  (`picture_files(sums=True)`: части делятся между установками по сумме, `_share`) и черновые модели (`_draft_fits`).
  `_load_answers` не берёт из `hf_answers.json` ответы без `hidden` — их писала AFO до исправления, в них могут быть
  звёздочки. `_fetch`: у файла с Hugging Face без известной суммы (звёздочки в задании 0.1.17, спрятанная, у модели
  для чата — из ответа `repository`) сумма спрашивается перед загрузкой на его снимке, с ключом, и хранится с файлом.
  Стенд Hugging Face в тестах прячет суммы закрытого репозитория без ключа, как настоящий. Тесты (на старом коде все —
  «файл пришёл повреждённым» или звёздочки вместо суммы): `test_a_sum_hugging_face_hides_is_no_sum`
  (`tests/test_model_install.py`: ответ стенда без ключа и с ключом, суммы на снимке),
  `test_a_sum_hidden_before_the_token_came_does_not_spoil_the_download` (`tests/test_together.py`, настоящий хаб:
  ответ, сохранённый как в 0.1.16, со звёздочками; ключ; установка до конца; задание, как его оставила 0.1.17, —
  «Повторить» докачивает один кодировщик, файл модели не тронут) и прежний
  `test_a_part_closed_on_hugging_face_is_said_before_anything_downloads` на новом стенде.
- ✓ «Добавить звук» (52.4, влит из `main` после исправления) раскладывает аудио-VAE по сумме (`_share`) — его
  `picture_files` тоже с `sums=True`.
- ✓ Номер выпуска из четырёх чисел. Слово пользователя 2026-11-19: «выпускай версию 0.1.17.1», затем на вопрос —
  «тогда 18 версия но в этой версии исправь это чтобы ПО мог увидеть и другие версии». 0.1.17 читает номер выпуска
  тремя числами (`release.TAG`) — метку v0.1.17.1 она считает «не выпуском» и обновления не предлагает. Теперь номер —
  три или четыре числа (у версии файла Windows, установщика, их не больше четырёх): `release.number_of` — номер, как
  его пишет метка (по нему назван установщик), `version` — четыре числа для сравнения, 0.1.18 = 0.1.18.0 < 0.1.18.1.
  Видят его версии с 0.1.18; 0.1.17 и раньше четвёртое число не увидят. Тест —
  `test_a_release_of_four_numbers_is_seen` (`tests/test_release.py`, настоящий хаб, GitHub — стенд: метка
  `v<версия>.1`, проверка, загрузка до «ready»); на старом коде `newer("0.1.17.1", "0.1.17")` — ложь.
- Найдено попутно, не чинилось: хаб тестов смотрит программы на настоящей видеокарте (`GpuWatcher`) — пробный запуск
  в `test_a_part_closed_on_hugging_face_is_said_before_anything_downloads` раз встал на «ждёт: на видеокарте игра»
  (игры не было, в браузере шло видео — моё предположение о причине, не проверено); повтор прошёл.

### План 2026-11-18: «Режиссёр», «Улучшить ролик», «Архитектор + исполнитель»

Слово пользователя 2026-11-18: три задумки — (1) «AI-Режиссёр» в «Студии»: фото товара, идея и длительность → модель
пишет сценарий по сценам → AFO снимает сцены по очереди на LTX-2.5, держит товар одинаковым, проверяет брак, склеивает
ролик, добавляет звук и голос; (2) «Улучшить ролик»: апскейл, 60 к/с, звук, губы под голос, замена предмета, дорисовка
краёв, камера; (3) «Архитектор + исполнитель»: облачная модель проектирует и проверяет, локальная пишет код маленькими
задачами. Его решение: сначала полный план по этапам и список движков; план утверждён 2026-11-18. Этапы 50–61 — ниже,
каждый начинается по его слову. Прежний этап 49 (видео по видео, образцам и звуку) расходится: звук — этап 52, видео
по видео — этап 59.

Найдено (разведка 2026-11-18; номера строк — на этот день).

- Видео: один `Visual._work` (`hub/visual.py` 1053–1096) — одна работа за раз; видеокарту берёт
  `card.take(STUDIO, chats=True)` и отдаёт после каждой работы (1076, 1094, 1274) — между сценами её может взять чат.
- Режимы LTX в каталоге — `text`, `picture`, `frames` (`init_image`, `end_image`; `hub/visual.py` 703–708, 1224).
  «Два кадра» у LTX вживую не проверялись; LTX-2.5 вживую не запускалась ни разу (выпуски 0.1.15–0.1.16).
- `Visual._source` принимает только PNG (761, 769): `from_job` ролика — отказ 422, сцепки по последнему кадру нет.
- Длина: `seconds` 0,5–4 (`hub/api/visual.py` 77), на экране 1/2/3 с (`app/ui/visual_view.py` 52); 121 кадр (5 с)
  не пройдёт. Шаги, cfg и метод — из флагов установки (`installed`, 503–521), запрос их не меняет.
- `hub/ffmpeg.py`: только `to_mp4` (WebP → H.264, `-an`); `ffprobe` из архива не распаковывается (79–84). Кадров из
  ролика, склейки, апскейла, интерполяции, звука и голоса в хабе нет. Число кадров в файле нигде не читается.
- `visual_jobs` (миграции 048–053): группы работ («фильм») нет. `hub/retention.py` (39, 197) чистит `data/media`
  старше 90 дней и сверх 2 ГБ — ролики фильма попадут под очистку.
- Вопрос модели самим хабом — `Judge.complete` (`hub/judge.py` 448): бюджет (461–467), учёт расхода (485–491),
  разбор и один повтор (`TRIES`, 49); только текст, без предела времени, отмена не ставится. Картинку в сообщении
  (`images`) понимают все провайдеры, кроме DeepSeek; OpenRouter и DeepSeek не ставят `vision`
  (`hub/gateway/cloud_openai.py` 117–121, 204–209). Строгого JSON (`response_format`, схема, принудительный вызов
  инструмента) нет ни у одного провайдера. Кэш запросов Anthropic включён (`anthropic_provider.py` 56, 161–177).
- Координатор (`hub/agents.py`, `hub/delegate.py`): пакет до 8 задач с зависимостями, у задачи свой профиль (своя
  модель), локальные — по одной, проверка командой в песочнице задачи, хвост ошибки — исполнителю, до 3 кругов
  (`ROUNDS`), затем судья по diff. Нет: координатор получает `board()` — имена файлов, не diff (418–445); файлов
  задаче не дать, хотя `store.set_context_settings(map, live, pinned)` есть (`hub/store.py` 221–236); модель — только
  профилем; после перезапуска хаба задачи `cancelled`/`escalated` (522–539); `run_command` подпрогона в песочнице
  спрашивает каждый раз (`hub/chat.py` 1208–1213); снимка веб-страницы нет (`web_fetch` — текст, без localhost);
  судья, «Цель» и чаты идут мимо `AgentRunner._gpu` (516).

Движки и зависимости (проверено по первоисточникам 2026-11-18; «проверить» — первым шагом своего этапа).

Без Python — отдельные программы, сменные части через `hub/engines.py`:

- stable-diffusion.cpp `master-1053` (стоит): LoRA — только полем запроса `lora: [{path, multiplier}]`, пути из
  `GET /sdcpp/v1/capabilities`; `sample_params` на запрос; звук LTX при `--audio-vae`, выход `webm` (VP8 + PCM) или
  `avi`, в `webp` звука нет, MP4 нет. Проверить: WebM в сборке для Windows (`output_formats_by_mode.vid_gen`), LoRA
  для LTX. Нет: IC-LoRA и `control_frames` у LTX, маска в `vid_gen` (у VACE зашита 1.0), продление по нескольким
  кадрам, цикл; `/sdcpp/v1/upscale` — только картинка.
- stable-diffusion.cpp ≥ `master-1066` (новейшая — `master-1106`, 2026-11-16): `sd-cli -M vid_upscale` — RelayVSR
  (×2/×4) и SeedVR2 3B/7B, вход — папка кадров, звук не переносит, по HTTP нет. cuda12 393 МБ + cudart 537 МБ.
- Веса: SeedVR2-3B fp8 3,4 ГБ + VAE 0,5 ГБ (Apache-2.0; формат для sd.cpp и память на 16 ГБ — проверить); RelayVSR
  (Apache-2.0); RealESRGAN_x4plus 64 МБ (BSD-3); звуковой VAE LTX (в каталоге AFO его нет); LoRA Lightricks —
  Cinemagraph и Slow-Motion для 2.5, камера (Dolly, Jib, Static) только для LTX-2 19B.
- rife-ncnn-vulkan, сборка TNTwise 20250112 (MIT, модели 4.25/4.26, 789 МБ, Vulkan, папка PNG) — 60 к/с и замедление.
- audio.cpp v0.9.5 (Apache-2.0; Vulkan 82 МБ или CUDA 448 + 579 МБ) — один exe: голос Qwen3-TTS 0.6B/1.7B
  (Apache-2.0, русский и английский, до 3,8 + 0,7 ГБ), музыка ACE-Step 1.5 (MIT, ≈ 10 ГБ), звуки (Stable Audio
  Small — бесплатно до $1 млн дохода; MOSS-SoundEffect — проверить), тайм-коды речи (GigaAM v3, whisper — MIT).
- ffmpeg BtbN n9.0 (уже качается): `xfade`, `acrossfade`, `concat`, `scdet`, `minterpolate` есть; `ffprobe.exe` в
  архиве — проверить.
- Microsoft Edge без окна (есть в Windows 11) — снимок страницы; проверить.

С Python и PyTorch — только с согласия пользователя (этап 56):

- uv + python-build-standalone (49 МБ); PyTorch 2.11 + cu128 … 2.15 + cu132 — 2,0–2,75 ГБ загрузки, ≈ 4–6 ГБ на
  диске на окружение; RTX 5080 — не ниже 2.7 + cu128, для CUDA 13 драйвер ≥ 580. Общее окружение невозможно: движки
  требуют разные версии — окружение на движок.
- MuseTalk 1.5 (MIT, 3,4 ГБ, от 4 ГБ видеопамяти) — губы под голос. SAM 2.1 (Apache-2.0, 0,9 ГБ) — маска на ролик.
  Wan2.1-VACE-1.3B (Apache-2.0, 19 ГБ) — замена предмета и дорисовка краёв. ltx-pipelines + IC-LoRA (код Apache,
  модели — лицензия LTX; LTX-2.5 ≈ 66 ГБ, 16 ГБ — проверить) — камера, перенос движения, пересъёмка отрезка.
  DWPose, Depth Anything V2 Small (Apache-2.0; Base и Large — CC-BY-NC).

Не берём — лицензия запрещает рекламу или движок заброшен (2026-11-21, слово пользователя: модели с некоммерческой
лицензией можно — с предупреждением этапа 62, каждую своим шагом): MMAudio (веса CC-BY-NC), CodeFormer (S-Lab), GFPGAN
(внутри некоммерческий код), 4x-UltraSharp (CC-BY-NC-SA), XTTS-v2, F5-TTS, Silero, Fish Speech, Wav2Lip, GIMM-VFI,
MusicGen, LivePortrait (части InsightFace), BasicVSR++ и RealBasicVSR (PyTorch 1.7), VEnhancer и STAR (нет лицензии,
от 24 ГБ), Video2X и upscayl-ncnn (AGPL). Озвучки готового видео (Foley) с чистой лицензией не найдено — вместо неё
звуки по описанию сцены (53). Свой апскейлер с обучением — вне плана. Модель LTX: по карточке — бесплатно при доходе
до $10 млн в год.

Порядок: шаги по разрешениям «Доверенного» (0.1.17) → 50 → 51 → 52 → 53 → 54 → 61 → 55 → 56 → 57–60 (2026-11-21:
58 и 62 — предупреждение о лицензии — сделаны; дальше 57). Шаг — 2–3 файла
кода и тест, падающий на старом коде; стенды — настоящий хаб, настоящий ffmpeg, `FakeDrawSwap` (`tests/test_visual.py`
242–343), `tests/fake_*` для облака; окно — настоящий QML без экрана.

### Этап 50. «Режиссёр»: сценарий, сцены, склейка

Без звука и без авто-проверки. Закрыт, когда из фото товара и одной фразы получается склеенный MP4 на 15 с и
пользователь проверил его в окне.

- 50.1 Замер LTX-2.5 вживую (по слову, после `nvidia-smi`): 73/97/121 кадр, 768×512, холодный и тёплый старт, «два
  кадра», кадры глазами. Решает длину сцены и время ролика; запись здесь.
- 50.2 Вопрос модели с картинками: `Judge.complete` принимает `images`, получает предел времени и отмену. Файл:
  `hub/judge.py`. Тест — настоящий хаб, подставной облачный сервер видит картинку, расход записан.
  ✓ Сделано: `Judge.complete(..., images=, timeout_s=, cancel=)`. `images` — `[{media_type, data}]`, как у сообщения
  чата: уходят в сообщение пользователя, адаптеры провайдеров их уже умеют; модель с выключенным «зрением»
  (`capabilities.vision` ложно) — отказ до запроса. `timeout_s` — предел ожидания одного ответа
  (`asyncio.timeout`); `cancel` — ожидание кончается сразу, и пока модель молчит (`_until`: адаптер смотрит на флаг
  только между кусками). Поток закрывается здесь же (`aclosing`) — соединение отпускается сразу. Прежние вызовы
  (судья, набросок цели) не изменились. Тест — `test_a_question_outside_a_chat_takes_pictures_a_time_limit_and_a_stop`
  (`tests/test_judge.py`): настоящий хаб, настоящий адаптер OpenAI-совместимого облака, сервер `SeeingCloud` на этом
  компьютере — картинка пришла как `image_url`, расход записан с `purpose`; зависшая модель оставлена через 1 с;
  «Стоп» через 0,5 с. На старом коде — `TypeError`: таких параметров нет.
- 50.3 Кадры и склейка: `last_frame`, `frames_at`, `join` (жёсткий стык или `xfade`) в `hub/ffmpeg.py`;
  `Visual._source` принимает ролик как источник кадра. Тест — настоящий ffmpeg: число кадров и длина файла.
  ✓ Сделано: в `hub/ffmpeg.py` — `last_frame` (каждый кадр пишется поверх прежнего, остаётся последний: WebP
  движка не говорит своей длины), `frames_at` (кадры по номерам, `select`), `join` — сцены в один MP4: встык
  (`concat`, каждый кадр каждой сцены один раз) или с переходом `fade_s` (`xfade`, фильм короче на переходы); длина
  каждой сцены в секундах даётся вызывающим (кадры / fps), кадры перештампованы по 1/fps (`setpts=N/(fps*TB)`: WebP
  хранит целые миллисекунды, иначе раз в три секунды кадр удваивался бы). Общее вынесено: `_run` (запуск и слова
  ошибки) и `_written` (файл пишется рядом под другим именем и подменяется; при ошибке ничего не остаётся) — на них
  переведён и `to_mp4`. В `hub/visual.py`: `with_ffmpeg` (одна загрузка ffmpeg и одна его работа за раз — вынесено
  из `_mp4_of`), `end_frame` (последний кадр ролика, один раз, рядом: `<ролик>.end.png`), `_source` с `from_job`
  готового видео отдаёт его последний кадр. Тесты — `test_a_clips_last_frame_its_chosen_frames_and_scenes_joined`
  (`tests/test_ffmpeg.py`, настоящий ffmpeg: последний кадр WebP и MP4, три кадра по номерам, склейка 9 + 17 = 26
  кадров, с переходом 0,25 с — 20, середина перехода — смесь; отказы словами, половинок не остаётся) и
  `test_a_video_goes_on_from_the_last_frame_of_another` (`tests/test_visual.py`, настоящий хаб и ffmpeg: второе
  видео начинается с последнего кадра первого, кадр берётся один раз); на старом коде — «образец — картинка PNG».
- 50.4 Сцена до 5 с и свои шаги, cfg и seed на запрос (`sample_params`). Файлы: `hub/api/visual.py`, `hub/visual.py`,
  `common/picture_sizes.py`. Предел — по замеру 50.1.
  ✓ Сделано (предел 5 с — до замера 50.1: он его подтвердит или уменьшит): `SECONDS = (0.5, 5.0)`, пределы своих
  шагов и силы подсказки — `STEPS = (1, 60)`, `GUIDANCE = (1.0, 15.0)` (`common/picture_sizes.py`); запрос
  `/v1/visual/videos` принимает `steps` и `cfg`; миграция 055 — `visual_jobs.steps`, `cfg` (NULL — как при
  установке модели). Сборка `sample_params` вынесена в одну функцию `visual.sampling(model, job)` — свои шаги и
  сила подсказки работы вместо установочных, сэмплер и `flow_shift` — модели; счёт шагов для окна — по ним же.
  Инструмент чата `generate_video` — до 5 с. Окно «Студии» (1/2/3 с) не менялось. Тест —
  `test_a_scene_of_five_seconds_with_its_own_steps_and_guidance` (`tests/test_visual.py`): 5 с — 121 кадр, движку
  ушли 12 шагов и 2,5; без них — 20 и 3 модели; 5,5 с, 0 и 61 шаг, 0,5 и 16 — отказ. На старом коде 5 с — отказ.
- 50.5 База: миграция 056 — `films` (идея, длительность, фото товара, модель-режиссёр, состояние, файл) и
  `film_scenes` (номер, режим, текст по-русски, английский промпт, кадры, seed, работа `visual_jobs`, состояние);
  ролики фильма очистка не трогает (`hub/retention.py`).
  ✓ Сделано: миграция 056 — `films` (идея, длина, форма кадра, фото, модель-режиссёр, модель видео, состояние
  `draft | writing | ready | filming | joining`, ошибка словами, файл, переход `fade`, расход режиссёра) и
  `film_scenes` (номер с 1, режим `text | picture | continue | frames`, слова по-русски, промпт, кадры, seed, работа
  `visual_jobs`, состояние `new | filming | done | failed | stale`; «stale» — снята, но сцена, с которой она
  продолжается, переснята). Хранение — `hub/director.py`: `new_film`, `film`, `films`, `set_scenes` (сценарий
  заново — прежние сцены заменяются), `update_film`, `update_scene`, `delete_film`, `kept`. Файлы фильма лежат в
  `data/media`: фото `film-<id>-photo.png`, ролики сцен — файлы их работ, фильм `film-<id>.mp4`. Очистка
  (`retention.prune_copies(..., keep=)`, `owner` — чей файл по началу имени) не трогает и не считает в размер
  файлы, чей владелец — фильм или работа его сцены (`director.kept`); сцена заменена или фильм удалён — файлы
  уходят по общему сроку. Тест — `test_a_film_and_its_scenes_are_kept_and_its_files_outlive_the_cleanup`
  (`tests/test_director.py`, настоящая база и файлы возрастом 120 дней); на старом коде очистка уносит всё.
- 50.6 Сценарий: роль модели «Режиссёр» (как «Проверка цели»), промпт, разбор `read_storyboard` (кадры 8n+1, режим
  `picture | continue | frames`, проверка полей), один повтор. Новый `hub/director.py`.
  ✓ Сделано: роль `director` («Режиссёр») — в `model_settings.ROLES` и в списке ролей окна (`model_setup.ROLES`:
  нужна модель с картинками; облачной фото уходит в облако). `director.question` — что спрашивается (system с
  режимами, которые этот фильм может снять, идея, длина, форма кадра, есть ли фото; форма ответа);
  `director.allowed` — режимы по модели видео и фото (`continue` требует съёмки по картинке, `picture` и `frames` —
  фото); `director.reader` (вместо `read_storyboard`: разбору нужны кадры в секунду и шаг модели) — JSON со
  сценами: секунды сцены в кадры `step·k+1` (`frames_for`), длина сцены 1–5 с, режим, который снять нельзя, —
  исправляется (первая сцена не «продолжение»; без фото — по словам), без промпта, без сцен или больше 16 — None
  (переспрос); длина дальше 20 % от спрошенной — переспрос в первый раз, во второй принимается с заметкой.
  `Director.write(film_id)` (`app.state.director`): модель фильма или роли, модель видео (`video_model`), фото —
  картинкой вопроса, `Judge.complete` с `purpose: director` и пределом 180 с; сцены заменяют прежние, расход
  прибавляется к фильму, событие `film.changed` (без хранения). Нет режиссёра, модели видео или фото — отказ
  словами (`DirectorError`). Тесты (`tests/test_director.py`) — `test_a_storyboard_is_read_made_to_fit_or_asked_
  again` и `test_the_director_writes_a_films_storyboard_from_the_idea_and_the_photo` (настоящий хаб, облачный
  сервер на этом компьютере: фото пришло картинкой, первый ответ не сценарий — переспрошено, сцены и расход
  записаны; завис — «сценарий не получился», прежние сцены целы).
- 50.7 Съёмка фильма: сцены по очереди; `continue` берёт последний кадр прошлой сцены, `picture` — фото товара,
  `frames` — два кадра; видеокарта между сценами не отдаётся; «Стоп», «Продолжить», после перезапуска хаба — с
  неснятых сцен. Файлы: `hub/director.py`, `hub/visual.py`, `hub/gpu_card.py` (свой держатель и слова для чата).
  ✓ Сделано: `Director.shoot(film_id, only=)` — «Снять всё» и «Продолжить» (сцены `new`, `failed`, `stale` по
  порядку) или «Переснять» одну; идёт фоном (`_shoot`), `film.changed` на каждое изменение, `film.progress` — на
  начало сцены. Сцена — обычное видео Студии (`Visual.video`, клиент `film`): `picture` — фото товара первым
  кадром, `continue` — `from_job` работы прошлой сцены (её последний кадр, 50.3), `frames` — тот же кадр и фото
  последним; форма кадра — фильма, а не фото (`shape_fixed`). Сцена переснята — снятые сцены, которые её
  продолжают (цепочка `continue`/`frames` сразу за ней), становятся `stale`, склеенный файл забывается.
  Сбой сцены — её слова, фильм останавливается на ней («сцена N не снята: …»). `Director.stop` — «Стоп»: вопрос
  режиссёра отпускается или работа сцены останавливается, как ✕ в Студии (модель выгружается), сцена снова `new`.
  `Director.start` при запуске хаба: фильмы в `writing`/`filming`/`joining` — снова `ready` со словами,
  сцены `filming` — `new`; `close` при остановке хаба. Видеокарта: отдельного держателя нет — карта одна, и
  держи её фильм, очередь Студии ждала бы саму себя; вместо этого `Visual.keep(stop, words)` / `unkeep()`: пока
  фильм снимается, очередь не отдаёт карту после работы (`_give` — одно место, где Студия её отдаёт) и не берёт
  заново; «Выгрузить» и удаление модели между сценами останавливают фильм (`_stop_job` зовёт `stop`); чат, который
  ждёт, слышит слова держателя (`GpuCard.note`): «видеокарта снимает фильм — …; «Стоп» в Студии её освободит».
  Для этапа 51: местная модель-режиссёр не ответит, пока фильм держит карту, — проверку сцен там делать с
  отпусканием карты. `_until_done` стал `until_done` (ждёт и чат, и фильм). Тесты (`tests/test_director.py`,
  настоящий хаб, подставной sd-server, настоящий ffmpeg) —
  `test_a_film_is_filmed_scene_after_scene_and_the_card_is_kept_between` (четыре сцены: кадры движку по режимам,
  размер фильма, между сценами карта у Студии и чату сказано про фильм; пересъёмка первой — остальные `stale`) и
  `test_a_film_stops_at_once_and_a_scene_that_fails_stops_it_with_words` («Стоп», «Продолжить», сбой, перезапуск).
- 50.8 API и события: `hub/api/films.py` (`/v1/films`: сцены, снять всё, переснять, собрать), `film.changed`,
  `film.progress`; `app/hub_client.py`.
  ✓ Сделано: `hub/api/films.py` — `/v1/films` (только окно): `GET`/`POST` — список и новый фильм (идея, длина
  5–80 с, форма, фото товара: `photo_png`, `from_job` или `from_blob`); `GET`/`PATCH`/`DELETE /{id}`;
  `POST /{id}/storyboard` — «Собрать сценарий» (ответ сразу, сцены приходят событием); `PUT /{id}/scenes/{n}` —
  правка сцены; `POST /{id}/shoot` (`{scene}` — «Переснять»), `/stop`, `/join` (`{fade}` 0–1 с);
  `GET /{id}/file` — склеенный MP4, `/photo` — фото товара. Клип сцены — работа Студии
  (`/v1/visual/jobs/<job>/mp4`). События: `film.changed` (фильм со сценами), `film.progress` (началась сцена),
  `film.deleted`. В `Director`: `create`, `change` (другая форма, фото или модель видео — снятые сцены `stale`),
  `remove` (фото и склеенный файл удаляются, клипы остаются видео Студии), `edit_scene` (слова, промпт, режим,
  секунды, seed; изменилось то, что уходит модели, — сцена и цепочка за ней `stale`, склеенный файл забыт),
  `join` → `_join` (все сцены `done` и одного размера; `ffmpeg.join` через `Visual.with_ffmpeg`; имя файла
  `film-<id>-<x>.mp4` каждый раз новое — плеер окна может держать прежний; прежние удаляются), `own` (файл
  фильма по имени). Долгое идёт фоном одной дорогой: `_tasks` (вместо `_shooting`) и `_background` —
  `write(background=True)`, `shoot`, `join`; `stop` отпускает вопрос режиссёра и съёмку, склейку не
  останавливает (409). Заодно: `Visual._source` → `source`, `visual._save` → `save` (ими пользуется режиссёр).
  Клиент окна: `films`, `film`, `new_film`, `update_film`, `delete_film`, `write_film`, `update_scene`,
  `shoot_film`, `stop_film`, `join_film`, `film_file`, `film_photo`. Тест
  `test_the_window_makes_a_film_through_the_hub_from_the_photo_to_the_joined_file` (`tests/test_director.py`:
  настоящий хаб, `HubClient`, облако на этом компьютере, подставной sd-server, настоящий ffmpeg) — от фото до
  файла из 12 кадров (4 сцены по 3), повторная склейка, правка снятой сцены, «Стоп» зависшего режиссёра,
  удаление, отказы словами; на старом коде адресов нет.
- 50.9 Окно: в «Студии» переключатель «Вручную | Режиссёр»; фото товара, идея, 15/30/60 с, «Собрать сценарий»;
  карточки сцен (кадр, русский текст, правка, «Переснять»); «Снять всё»; «Собрать ролик»; время «ещё ≈». Файлы:
  `app/ui/film_view.py`, `app/ui/qml/DirectorView.qml`, `StudioView.qml`. Тест — щелчки мышью.
  ✓ Сделано: в «Студии» сверху переключатель «Вручную | Режиссёр» (`studioKind`; виден, когда стоит модель
  видео). «Режиссёр» — `DirectorView.qml` и `FilmView` (`Films` в QML). Слева: список роликов и «Новый ролик»,
  фото товара (любая картинка, уходит PNG), идея, 15/30/60 с, форма кадра, «Собрать сценарий» (при первом
  нажатии фильм заводится в хабе; пока режиссёр пишет — «Стоп»; есть снятые сцены — «Переписать сценарий» с
  вопросом), «Встык | Плавно» (переход 0,5 с), «Удалить ролик» с вопросом. В центре: строка состояния («снимаю
  сцену 2 из 4: шаг 4 из 8 · ещё ≈ 3 мин» — оставшиеся кадры на то, сколько занял кадр в сценах этого фильма,
  иначе в последних видео Студии), карточки сцен (первый кадр клипа, «1 · по фото · 4 с», слова, состояние,
  «Изменить», «Переснять»), плеер (щелчок по кадру — клип сцены; только что снятая сцена и склеенный ролик
  открываются сами), «Снять всё» / «Продолжить» / «Стоп», «Собрать ролик» / «Собрать заново», «Весь ролик»,
  «Сохранить как…». «Изменить» — лист сцены: что происходит, описание для модели видео, как начинается, длина
  2–5 с; хабу уходит только изменённое. Хаб отдаёт у каждой сцены `clip` (файл клипа) и `took` (сколько
  снималась) — `director._film`. Правило «как может начаться сцена» одно на хаб и окно:
  `common.picture_sizes.scene_modes` (было `director.allowed`). У `VisualView` открыто нужное режиссёру:
  `playable`, `play_note`, `png_of`, `video_models`, `step_of`, `clock_of`, `video_times`. Клипы сцен видны и
  в «Последних» Студии — это её видео. Тесты (`tests/test_ui.py`, настоящий QML без экрана):
  `test_the_director_in_the_studio_makes_a_film_by_clicks` — щелчками от идеи до склеенного ролика, «Стоп»,
  «Переснять», правка сцены, вопрос перед «Переписать»; `test_every_switch_in_the_window_follows_a_click`
  дополнен переключателями режиссёра и листа сцены. Окно подписано на `film.*` (`app/events.py`). Не
  сделано в этом шаге, на будущее: правка сцены русскими
  словами с пересчётом английского описания моделью (сейчас описание правится руками).
- 50.10 Конец этапа: живая проверка — ролик 15 с из 4 сцен; весь pytest; карта файлов.
  Сделано без пользователя (2026-11-18): весь pytest — 1344 теста, из них не прошли 5: два по делу — окно не было
  подписано на события `film.*` (`app/events.py`, исправлено, тесты `…subscribes_to_every_event…` проходят);
  `test_a_paused_download_goes_on…` — под нагрузкой не уложился в 120 с, отдельно проходит; два —
  `tests/test_paths.py::test_default_is_project_data_folder` и `tests/test_search.py::test_search[ripgrep]` —
  падают только в рабочей копии `.claude/worktrees/…`: в ней нет папки `data` и `tools/ripgrep` (они лежат в
  основной папке, не в git); код этих мест этап не трогал. Карта файлов дополнена (`hub/director.py`,
  `hub/api/films.py`, `app/ui/film_view.py`, `DirectorView.qml`, миграции 055–056). Перевод: 3154 текста, без
  пропусков. Осталось вживую, с пользователем: 50.1 (замер LTX‑2.5 на 73/97/121 кадр, «два кадра», предел 5 с)
  и ролик 15 с из 4 сцен в окне. Этап не закрыт до этой проверки;
  на GitHub отправлен 2026-11-19 вместе с этапами 50–52, по слову пользователя.
  Живой прогон без окна (2026-11-19, по слову пользователя, его картинка и ключ OpenRouter): стенд 48
  (`D:\AFO-stand48`, свой хаб на 8798 с кодом этапа 50 и свой llama-swap на 8799; ключ — только в памяти
  стенда) через `HubClient`. Сценарий: `openrouter/anthropic/claude-haiku-5.5` по картинке и идее — 10 с,
  3983 токена, $0.0009, три сцены по 5 с (`picture`, `continue`, `frames`), с первого ответа. Съёмка: LTX‑2.3
  distilled‑1.1 Q4_0 (LTX‑2.5 на компьютере нет), 640×640, 121 кадр, 8 шагов — 152 с первая сцена (с загрузкой
  модели), 105 и 110 с следующие; пик видеопамяти 15,4 из 16 ГБ; карта между сценами оставалась у Студии и
  отдана после фильма. Склейка встык: 4 с, MP4 640×640, 363 кадра, 15,1 с. Значит, предел сцены 5 с на этой
  карте держится (для LTX‑2.3; для 2.5 — замер 50.1 ещё нужен). Замечено глазами: во второй сцене
  («продолжение») картинка темнеет и сереет — цвет уходит от исходного, третья («к фото») возвращает его;
  это довод за проверку сцен этапа 51 и за режим «к фото» в середине длинных роликов. Экран «Режиссёр»
  вживую с настоящей моделью ещё не смотрели.
  Замечание пользователя к этому ролику: первые 5 с герои стоят, движутся только капли; секунды 5–15 — то, что
  он хотел. Проверка тремя дублями первой сцены (один seed, без последнего кадра): слова режиссёра + фото —
  стоят; слова режиссёра + фото, пропущенное через H.264 (CRF 32, «как кадр видео»), — стоят; фото как есть +
  описание, где первым идёт движение («бегут, колени поднимаются, ступни шлёпают… камера едет рядом»), — бегут
  с первого кадра. Значит, дело в словах, а не в картинке: режиссёр начал описание со стиля и внешности (того,
  что и так есть на фото) и закончил «Camera static… the running is the only motion» — LTX по неподвижной
  чёткой картинке с таким текстом оставляет её неподвижной. Сцены «продолжение» и «к фото» с такими же по
  складу словами двигались: их первый кадр уже взят из движения. Проверено по одному дублю на вариант.
  Второй вариант ролика: первая сцена переснята руками (движение первым, последний кадр — конец прежней первой
  сцены), секунды 5–15 прежние; на стыке один двоящийся кадр. Предложение (не сделано, ждёт слова
  пользователя): правило в `SYSTEM` режиссёра (`hub/director.py`) — сцену «по фото» начинать с движения, то,
  что видно на фото, не пересказывать, не писать «static», когда герой должен двигаться; и проверка «в сцене
  нет движения» среди причин брака этапа 51.

### Этап 51. Авто-проверка сцен

Три кадра сцены и фото товара → модель-режиссёр → JSON «годно / брак, причина, новый текст, seed, cfg». Пересъёмка
только этой сцены, не больше двух раз; предел денег и пересъёмок на фильм; выключатель. Причина брака — в карточке;
следующие `continue`-сцены переснимаются, если сменился их первый кадр. Файлы: `hub/director.py`, `hub/judge.py`,
`app/ui/film_view.py`.

Начат 2026-11-19 по слову пользователя. Его выбор: проверка у нового фильма включена; правило «сцену по фото
начинать с движения» добавляется в сценарий режиссёра сейчас (отложенное предложение этапа 50). Решения аудита:
пределы считаются на одну съёмку («Снять всё», «Продолжить», «Переснять»): пересъёмок по проверке — не больше
двух на сцену и не больше, чем сцен в этой съёмке (у съёмки одной сцены — две); денег на проверки — $0,50. cfg проверка меняет только у
моделей, поставленных с cfg больше 1: быстрые (distilled, cfg 1) с другим cfg снимают хуже и вдвое дольше — им
меняются описание и seed. Состояния «проверяется» у сцены нет (список состояний в базе закрыт): номер
проверяемой сцены хранит фильм. Проверка, которая не получилась (модель не ответила, бюджет), фильм не
останавливает: сцена остаётся снятой, дальше в этой съёмке сцены не проверяются, фильм говорит об этом словами.

- 51.1 База: выключатель у фильма и то, что проверка сказала о сцене. Файлы: миграция 057, `hub/director.py`,
  `hub/api/films.py`.
  ✓ Сделано: миграция `057_film_checks.sql` — у фильма `checks` (1 — сцены проверяются; у нового фильма включено) и
  `checking` (номер сцены, которая проверяется сейчас; 0 — никакая), у сцены `verdict` (`''` — не проверялась,
  `ok`, `reject` — оставшийся дубль не годен), `reason` (почему, словами пользователя), `tries` (сколько раз
  проверка её переснимала), `cfg` (cfg, который попросила проверка; NULL — как у модели). `/v1/films`: `checks`
  при создании и в `PATCH`; фильм отдаёт `checks` как да/нет. Сцена изменена руками так, что модели видео уходит
  другое, — сказанное проверкой сбрасывается (`UNLOOKED`): это уже другая сцена; правка одних слов ничего не
  сбрасывает. `Director.start` после перезапуска хаба снимает `checking`. Тест
  `test_a_films_look_at_its_scenes_is_a_switch_and_a_scene_keeps_what_the_look_said` (настоящий хаб, `HubClient`);
  на старом коде полей нет.
- 51.2 Вопрос проверки и кадры: что спрашивается у модели, разбор ответа, три уменьшенных кадра сцены; правило
  движения в сценарии. Файлы: `hub/director.py`, `hub/ffmpeg.py`, `hub/visual.py`.
  ✓ Сделано: `director.look_question(scene, photo=, cfg=)` — что спрашивается: сцена (что происходит, как
  начинается, описание, по которому снята), три кадра дубля по порядку и фото товара последней картинкой; брак —
  только за явное: `product` (товар не тот), `motion` (ничего не движется), `artifacts` (искажения), `colours`
  (цвет или свет ушли), `scene` (снято не то); мелочи остаются, «в сомнении — принять». При браке модель пишет
  описание заново (движение первым, не пересказывать первый кадр, без «static»). `director.look_reader(cfg)` —
  разбор: `{ok, why, reason, prompt, cfg}`; причина без слов модели — слова хаба (`REASONS`), неизвестная — `scene`;
  нет `ok: true/false` — переспрос. `director.cfg_room(model, scene)` — cfg просится только у модели с cfg больше
  1, в пределах ±2 от её собственного (не ниже 1,5). Пределы: `RETAKES` 2, `LOOK_USD` 0,5, `LOOK_TIMEOUT_S` 120,
  кадров `LOOK_FRAMES` 3 со стороной до `LOOK_SIDE` 512. Кадры: `ffmpeg.frames_at(..., small=)` — уменьшенные
  JPEG (в десять раз легче PNG); `Visual.look(job, count, side)` — первый, средний и последний кадр клипа по
  числу кадров в самом WebP (`visual.frames_in`: одинаковые кадры движок складывает в один, спрошенного числа
  может не быть); `with_ffmpeg` делит работу с `_ffmpeg_does`. Правило движения в `SYSTEM` режиссёра: описание
  начинается с движения; сцена с картинкой не пересказывает кадр («чёткая картинка, описанная по виду, остаётся
  картинкой»); в сцене, где герой движется, нет «static» и «still». Тесты:
  `test_the_look_at_a_scene_is_asked_and_its_answer_read` (`tests/test_director.py`) и уменьшенные кадры в
  `test_a_clips_last_frame_its_chosen_frames_and_scenes_joined` (`tests/test_ffmpeg.py`, настоящий ffmpeg).
- 51.3 Проверка во время съёмки: пересъёмка сцены с новым описанием, пределы, «Стоп», местная модель-режиссёр
  (карта отпускается на время вопроса). Файлы: `hub/director.py`, `hub/judge.py`.
  ✓ Сделано: съёмка (`Director._shoot`) разложена на дубль (`_take`: одна съёмка сцены — работа Студии, её конец,
  «Стоп», сбой) и взгляд (`_look`). После снятого дубля, если у фильма включено `checks`: три кадра
  (`Visual.look`) и фото товара уходят модели фильма или роли «Режиссёр» (`Judge.complete`, расход с
  `purpose: director`, `film_id`, `scene`; прибавляется к `tokens`/`cost_usd` фильма); пока она смотрит, фильм
  отдаёт `checking` = номер сцены. «Годно» — `verdict: ok`. Брак — `verdict: reject` и причина; сцена
  переснимается: описание — новое от проверки (и cfg, если просили; ни того ни другого — новый seed), `tries`
  +1, следующая сцена продолжает уже новый дубль. Пределы съёмки (`looks`): две пересъёмки на сцену, всего не
  больше `max(2, сцен в съёмке)`, расход до `LOOK_USD`; дошли — последний дубль остаётся с причиной, а предел
  съёмки говорит о себе словами фильма. Каждая съёмка сцены начинает счёт заново (`tries`, `verdict`, `reason`).
  Взгляд, который не получился (нет модели, не ответила за 120 с, бюджет, нет кадров), фильм не останавливает:
  «сцены не проверены: …», остальные сцены этой съёмки не проверяются. «Стоп» во время взгляда отпускает вопрос
  сразу, сцена остаётся снятой. Местная модель-режиссёр (`Judge.local`: провайдер на этом компьютере) отвечает с
  видеокарты — на время вопроса фильм отпускает карту (`Visual.unkeep`) и берёт снова (`_keep_card`); облачной
  карта остаётся у фильма. `_spec` передаёт `cfg` сцены. Тест
  `test_a_scene_the_look_rejects_is_filmed_anew_by_the_looks_prompt` (настоящий хаб, подставной sd-server,
  настоящий ffmpeg, облако на этом компьютере, которому видны картинки): переспрос, брак и пересъёмка по новому
  описанию, три JPEG и PNG фото в вопросе, два брака подряд и оставшийся дубль, выключатель, взгляд без ответа,
  «Стоп», карта при облачной и при местной модели. Тесты съёмки этапа 50 идут с выключенной проверкой.
- 51.4 Окно: выключатель «Проверять сцены», причина брака в карточке, «проверяю сцену N». Файлы:
  `app/ui/film_view.py`, `app/ui/qml/DirectorView.qml`.
  ✓ Сделано: слева в «Режиссёре» выключатель «Проверять сцены» (`filmChecks`) с пояснением под ним (что смотрит
  режиссёр, за что брак, что облачной модели кадры уходят в облако). `FilmView.checks` / `setChecks`: у начатого
  фильма щелчок сразу уходит хабу (`PATCH`, следующая съёмка идёт по нему), у неначатого хранится до «Собрать
  сценарий» (`new_film` с `checks`); пока фильм занят, выключатель не трогается. Строка состояния: «режиссёр
  смотрит сцену 2 из 4…», «переснимаю сцену 2 из 4», «все сцены сняты; проверку не прошли: 2 — посмотрите их».
  Карточка сцены: «режиссёр смотрит…», «переснимается: причина», «снята за 1 мин · проверена» (с числом
  пересъёмок, если были), «не прошла проверку: причина» — цветом ошибки. Выключатель — общий `OnOff.qml`: четыре
  одинаковые встроенные копии (`component Switch` в `ContextSheet`, `InstallSheet`, `SettingsStartupSheet`,
  `SettingsTraySheet`) вынесены в один файл, пятая не заведена. Перевод: 3175 текстов, без пропусков. Тест
  `test_the_directors_look_at_the_scenes_is_switched_by_a_click_and_said_in_the_cards` (`tests/test_ui.py`,
  настоящий QML без экрана, щелчки мышью).
- 51.5 Конец этапа: весь pytest, карта файлов; живая проверка на моделях — по слову пользователя.
  Сделано без живой проверки (2026-11-19): весь pytest — 1348 тестов, не прошли 2, оба только в рабочей копии
  `.claude/worktrees/…` (`tests/test_paths.py::test_default_is_project_data_folder` и
  `tests/test_search.py::test_search[ripgrep]`: в ней нет папки `data` и `tools/ripgrep`), как в конце этапа 50.
  Карта файлов дополнена (`OnOff.qml`, миграция 057). Осталось вживую, по слову пользователя: настоящая модель
  видео и настоящая модель-режиссёр — ловит ли проверка неподвижную сцену и ушедший цвет (находки живого
  прогона этапа 50), не бракует ли годные дубли, сколько стоит один взгляд (оценка «меньше цента» не замерена) и
  сколько времени добавляет местная модель-режиссёр. Этап не закрыт до этой проверки;
  на GitHub отправлен 2026-11-19 вместе с этапами 50–52, по слову пользователя.
  Живой прогон без окна (2026-11-19, по слову пользователя: его картинка — глаз с тремя томоэ, чёрно-белая
  манга, — идея «глаз закрывается и открывается, томоэ вращаются по часовой стрелке, 10 с» и ключ OpenRouter):
  стенд 48, как в этапе 50 (хаб на 8798 с кодом этапа 51, миграция 057 прошла на его базе), режиссёр
  `openrouter/anthropic/claude-haiku-5.5`, видео LTX‑2.3 distilled‑1.1 Q4_0, 640×640, проверка включена.
  Сценарий: 10 с, 3968 токенов, $0,0008, две сцены по 5 с (`picture`, `frames`); оба описания начались с
  движения — правило 51.2 сработало. Съёмка: 127 с первая сцена (с загрузкой модели), 105–110 с следующие; пик
  видеопамяти 15,3 ГБ. Взгляд: четыре (по два на съёмку), каждый ≈ 5 с, ≈ 4000 токенов на вход (три JPEG 512 и
  фото), $0,0005–0,0007 — оценка «меньше цента» подтверждена с запасом; карта на время взгляда оставалась у
  фильма; расход прибавился к фильму ($0,0033 за сценарий и четыре взгляда). Все четыре взгляда сказали «годно»
  — пересъёмка по браку вживую так и не случилась, не проверена.
  Чего взгляд не увидел: в первом дубле (сценарий режиссёра: моргание и вращение в одной сцене) глаз моргнул
  хорошо, но томоэ не вращались — съезжали, их становилось то два, то четыре; во второй сцене глаз моргнул, хотя
  описание говорило «веко остаётся открытым». По трём маленьким кадрам (первый, средний, последний) этого не
  видно: направление вращения и число мелких деталей между кадрами не сравнить, событие между кадрами
  пропадает. Значит, взгляд годится на грубый брак (не тот товар, пустой кадр, ушедший цвет — вживую не
  встретились), а «движение не то» не ловит. Второй дубль — описания переписаны руками, по одному действию на
  сцену (первая: только вращение, глаз открыт; вторая: только моргание, к фото): три томоэ идут по кругу по
  часовой стрелке, затем глаз закрывается и открывается; в первой сцене веко поднимается выше, чем на картинке,
  и радужка чище исходной. Этот вариант отдан пользователю.
  Предложения (не сделаны, ждут слова пользователя): правило «одно действие на сцену» в `SYSTEM` режиссёра
  сказать твёрже — оно там есть, но режиссёр его не выдержал; взгляду дать больше кадров (пять-шесть) и
  спрашивать, что изменилось от кадра к кадру, — иначе брак по движению он не увидит. Ключ OpenRouter для стенда
  по просьбе пользователя хранится в диспетчере учётных данных Windows под именем `AFO-stand48` (не под `AFO`
  пользователя), в файлах и в репозитории его нет. Стенд остановлен, карта свободна.
- 51.6 Взгляд видит геометрию (2026-11-19, по слову пользователя: «в видео явные ошибки в геометрии — позиции
  томоэ и самих глаз»). Файлы: `hub/director.py`, `hub/visual.py`.
  ✓ Сделано: взгляду — шесть кадров (`LOOK_FRAMES`), равномерно от первого до последнего, со стороной до 768
  (`LOOK_SIDE`: размер сцены или близко — мелкие детали различимы); у клипа короче — все его кадры
  (`Visual.look`), одного кадра мало. Вопрос (`LOOK_SYSTEM`) велит смотреть кадр за кадром: назвать и
  пересчитать в первом кадре части, которые должны остаться собой, и проверить в каждом следующем — все ли на
  месте, столько же, той же формы, там же относительно друг друга; идёт ли движение туда, куда просит сцена;
  не меняется ли то, что сцена не двигает. Новая причина брака `geometry` (часть появилась, пропала, удвоилась,
  сменила число; части уехали с мест, потеряли равный шаг или форму; контур или пропорции изменились там, где
  сцена этого не просит); `motion` — ещё и «движется не то или не туда»; `scene` — ещё и «лишнее действие или
  нет нужного». «В сомнении — принять» убрано: зерно, лёгкое мерцание, мягкий кадр остаются, но брак не
  прощается за то, что остальное хорошо. Ответ начинается с `seen` — что меняется от кадра к кадру: модель
  сначала смотрит, потом судит (хаб `seen` не хранит). Новое описание при браке: одно действие (из двух — то,
  о котором сцена), назвать части, которые держат число, форму и место. В `SYSTEM` сценария: ровно одно
  действие на сцену — два события идут двумя сценами; назвать части, которые держат число, форму и место. Тест
  `test_the_look_at_a_scene_is_asked_and_its_answer_read` дополнен.
  Вживую, на стенде. Новый взгляд на четыре дубля, снятые раньше (свой адрес стенда: тот же вопрос, те же кадры
  и `Judge.complete`, без съёмки): первый дубль первой сцены — брак, `geometry` («томоэ пропадают на
  полуоткрытом глазе»); его вторая сцена — брак («глаз закрывается, хотя веко должно оставаться открытым»);
  первая сцена варианта, отданного пользователю, — брак («радужка и зрачок сдвигаются, томоэ стоят неровно,
  их число не держится» — то, что заметил пользователь); его вторая сцена, моргание, — годна. Взгляд — около
  7500 токенов, $0,0012. Затем съёмка обеих сцен с новым взглядом: каждая снята три раза (дубль, брак,
  пересъёмка по описанию взгляда, брак, пересъёмка, брак) — пересъёмка по браку вживую работает, предел «две на
  сцену» держится, последний дубль остался с причиной в карточке; двенадцать минут, шесть взглядов. Чистого
  дубля не вышло: LTX‑2.3 distilled Q4 не держит геометрию этой сцены — чтобы вращать томоэ, открывает глаз
  шире, чем на картинке, и радужка становится полным кругом, томоэ то три, то четыре. Взгляд это видит и
  говорит, но снять лучше, чем умеет модель видео, не может. Весь фильм со всеми съёмками и взглядами — $0,011.
  Пользователю отдан третий вариант с этой оговоркой. Что могло бы помочь (не сделано, ждёт слова
  пользователя): модель видео сильнее (LTX‑2.5 — нужна загрузка) или для такой задачи не съёмка, а точная
  сборка из самой картинки (поворот радужки и веко слоями) — это не «Режиссёр».
  Проблемы «Режиссёра» из живых прогонов этапов 50–51 и рекомендации к ним по слову пользователя («запиши в
  новый файл, после будем решать») вынесены в `DirectorIssues.md` в корне — список для решения, не второй
  документ проекта: что решено и сделано, записывается сюда, в TechDoc.
  Слово пользователя 2026-11-19 (после этапа 52): в `DirectorIssues.md` пишутся проблемы, решения к ним и
  рекомендации, и файл дополняется после каждого этапа — всегда. Решённое из него не убирается: уходит в раздел
  «Решённые проблемы» с тем, как исправлено; у открытой проблемы сказано, что уже сделано и какая рекомендация
  её закрывает. Подробности и цифры остаются здесь, в TechDoc.

### Этап 52. Звук в ролике

Часть прежнего этапа 49. Проверка: сборка sd-server для Windows отдаёт `webm`; звуковой VAE LTX — в каталог и
установку. Хаб просит `webm`, ffmpeg делает MP4 с AAC; плеер получает звук (`AudioOutput`) и громкость; поле
«Звуковое окружение» в «Студии» и в сцене; склейка фильма со звуком (`acrossfade`). Файлы: `hub/visual.py`,
`hub/ffmpeg.py`, `hub/model_catalog.json`, `app/ui/qml/VideoPlayer.qml`.

Аудит (2026-11-19) и слово пользователя «начни этап и разрешаю на загрузку». Найдено: хаб просит у движка `webp`
(`Visual._run_video`) — звука в нём нет; `ffmpeg.to_mp4` и `ffmpeg.join` звук выбрасывают (`-an`, `a=0`); у плеера
окна нет `AudioOutput`; в каталоге у четырёх наборов LTX нет файла `audio-vae` (в репозиториях он есть: 348 МиБ,
`vae/ltx-2.3-22b-{dev,distilled}_audio_vae.safetensors`, `vae/ltx-2.5-audio-vae-bf16.safetensors`); роль файла
`sd_block` пишет флагом сам. На WebP завязаны: проверка «ролик не одна картинка» (`moving`), счёт кадров
(`frames_in`), значки «Последних» и карточек сцен (QML `Image` читает WebP), запасной показ в плеере, видео чата
(`image/webp` в сообщении), «Сохранить как».

Решения:
- Ролик со звуком — файл движка как есть: `<задание>.webm` (VP8 + PCM 48 кГц стерео). Рядом хаб кладёт MP4 (H.264 +
  AAC) — его играет окно и сохраняет «Сохранить как» — и обложку `<задание>.jpg` (первый кадр): значки и запасной
  показ окна берут её, WebM QML не читает. Ролик без звука — WebP, как был: старые ролики и модели без звука не
  меняются.
- Со звуком или без — решает задание (`visual_jobs.sound`): модель с файлом `audio-vae` и выключатель «Со звуком»
  (по умолчанию включён). Что слышно — отдельное поле (`visual_jobs.sound_words`, у сцены — `film_scenes.sound_words`),
  в описание для движка оно дописывается предложением «Sound: …». Пусто — звук на усмотрение модели.
- Видео из чата (`generate_video`) остаётся без звука: его ролик лежит в сообщении как `image/webp`, менять это —
  отдельная работа. Записано как ограничение.
- «Ролик не одна картинка» у WebM — сверка трёх кадров (первый, средний, последний) через ffmpeg; число кадров
  WebM — из задания (VP8 одинаковые кадры не складывает).
- Фильм: сцены со звуком и без склеиваются вместе — тихим ffmpeg даёт тишину; «Плавно» — `acrossfade` той же длины.
- Установленной раньше модели LTX звуковой файл докачивается кнопкой «Добавить звук» (52.4).

Шаги:

- ✓ 52.1 Замер вживую на стенде (LTX‑2.3 distilled‑1.1 Q4_0, 768×512, 121 кадр, 8 шагов, RTX 5080 16 ГБ; звуковой
  файл скачан на стенд, sha256 сверен). Сборка sd-server для Windows отдаёт `webm`: VP8 768×512 24 к/с и звук
  `pcm_s16le` 48 кГц стерео, 5,00 с, 11,8 МБ (WebP той же сцены — 10,7 МБ). Время: со звуком — 88,6 с холодный
  старт, 64,3 с тёплый; без звука — 83,9 и 60,4 с: звук добавляет около 4 с на сцену. Память карты на пике: 15,5 ГБ
  со звуком, 15,4–15,45 ГБ без — разницы нет, в 16 ГБ влезает. Звук не тишина (средняя громкость −20 дБ, пик
  −0,1 дБ); на слух проверяет пользователь — ролик отправлен ему MP4 с AAC. Ответ движка называет `frame_count` и
  `fps`. Пробный блок `ltx-2.3-sound-probe` остался в конфиге стенда.
- ✓ 52.2 ffmpeg (`hub/ffmpeg.py`): `to_mp4` кладёт звук ролика в AAC 192 кбит/с (у ролика без звука дорожки
  нет, как раньше); `heard` — есть ли у ролика звук (по тому, что ffmpeg говорит о дорожках); `poster` — первый
  кадр JPEG; `still` — ролик из одной картинки (первый, средний и последний кадр 64 точки совпадают до байта);
  `join` — если звук есть хоть у одной сцены, у фильма звук: у каждой сцены свой, длиной в сцену (короткий
  дополняется, у тихой — тишина), «Плавно» — `acrossfade` той же длины. Заодно находка: начало перехода,
  округлённое вверх, начинало его на кадр позже (фильм на кадр длиннее на каждом стыке) — теперь на четверть
  кадра раньше. Тест — настоящий ffmpeg: ролик VP8 + PCM, как у движка.
- ✓ 52.3 Хаб. Миграция 058: `visual_jobs.sound`, `visual_jobs.sound_words`. Каталог: файл `audio-vae` у четырёх
  наборов LTX («Со звуком»; MiniMax-H3 — по-прежнему без). `visual.installed` говорит `sound` — файл `audio-vae`
  среди файлов модели. `Visual.video`: `sound` (по умолчанию со звуком, если модель умеет) и `sound_words`;
  движку уходит `engine_prompt` — описание и «Sound: …», `output_format: webm`. Ролик — `<задание>.webm`;
  ролик из одной картинки (`ffmpeg.still`) — ошибка словами, файл не остаётся; MP4 и обложка `<задание>.jpg`
  делаются до «готово» (ffmpeg для такого ролика качается сразу: без них окну нечего показать). `Visual.look`
  берёт число кадров WebM из задания. `GET /v1/visual/jobs/<id>/file` отдаёт `video/webm` (`clip_type`).
  Видео из чата — `sound: false`. Тест — настоящий хаб, стенд движка отдаёт настоящий WebM, настоящий ffmpeg.
  Модель с `--audio-vae`, у которой просят `webp` (выключатель выключен, проба при установке), вживую снимает
  как раньше — проверено в 52.7; видео из чата идёт тем же запросом, отдельно не снималось.
- ✓ 52.4 «Добавить звук». Установка говорит о звуке (`model_install.sound_of`, поле `sound` у строки `GET
  /v1/install/jobs`): `on` — файл `audio-vae` среди файлов модели; `add` — модель видео установлена без него, а
  у её набора в каталоге он теперь есть. `POST /v1/install/jobs/<id>/sound` (`Installer.add_sound`): один файл —
  где его держит другая установка или в общую папку семейства (`_share`), строка снова «в очереди»: докачка
  (остальные файлы на месте), блок модели в config.yaml пишется заново тем же именем — с флагом `--audio-vae`
  (`_configure_pictures`: свой блок заменяется под `llama_config.writing()` — как именно, см. 52.7), пробное
  видео. Проба не вышла —
  как у любой установки: блок убран, «Повторить». В окне у такой модели в «Установках» кнопка «Добавить звук»
  (`install_view.SOUND`). Тест — настоящий хаб, стенды Hugging Face и llama-swap: докачан один файл, блок один.
- ✓ 52.5 Окно. Плеер (`VideoPlayer.qml`): `AudioOutput` — ролик со звуком слышно; `loud` — есть ли звук у MP4.
  `VideoControls.qml`: у ролика со звуком — кнопка «Без звука» и ползунок громкости; громкость одна на все
  плееры окна (`Visual.volume`, `Visual.muted`; после перезапуска — снова полная). «Студия»: у модели со
  звуком — выключатель «Со звуком» (включён) и поле «Звук: что слышно?»; у модели без звука их нет. Значки
  «Последних», карточек сцен и запасной показ плеера у ролика со звуком берут обложку (`still_of`).
  «Сохранить как» у ролика со звуком — только MP4. Значки `sound`, `sound-off` — свои. Тест — настоящий QML,
  мышь, настоящий WebM со звуком. Не проверено: звук в собранном установщике (`installer/build.py`, `PLAYER`
  — 11 файлов Qt Multimedia) — проверка пользователя на собранной программе.
- ✓ 52.6 «Режиссёр». Миграция 059: `films.sound` (выключатель фильма, по умолчанию включён),
  `film_scenes.sound_words`. Сценарий: у фильма со звуком (выключатель и модель видео с `audio-vae`) режиссёра
  спрашивают ещё и что слышно в сцене — поле `sound` формы, одно предложение по-английски, без музыки и речи,
  если идея их не просит (`director.SOUND_RULE`); у фильма без звука вопрос прежний. Сцена снимается с
  `sound` фильма и своим `sound_words` (`_spec`); правка «что слышно» руками делает сцену устаревшей, как правка
  описания; выключатель действует на сцены, снятые после него. Склейка — `ffmpeg.join` (52.2). Окно:
  выключатель «Со звуком» у фильма (виден, если модель видео снимает со звуком), в листе сцены — поле «Звук:
  что слышно (по-английски)». В карточке сцены звук не показан — только в листе «Изменить». Заодно: подсказка
  «Проверять сцены» говорит «шесть кадров» (с 51.6 было «три»). Английский для текстов этапа (3187, пропусков
  нет). Тесты — настоящий хаб со стендом движка и настоящим ffmpeg; настоящий QML, мышь.
- ✓ 52.7 Конец этапа (2026-11-19). Весь pytest — 1354 теста, не прошли 2, оба только в рабочей копии
  `.claude/worktrees/…` (`tests/test_paths.py::test_default_is_project_data_folder`,
  `tests/test_search.py::test_search[ripgrep]`), как в конце этапов 50 и 51. Карта файлов дополнена (миграции
  058, 059; `hub/ffmpeg.py`).
  Вживую, на стенде 48 (хаб на 8798 с кодом этапа, миграции 058 и 059 прошли на его базе; LTX‑2.3
  distilled‑1.1 Q4_0, режиссёр `openrouter/anthropic/claude-haiku-5.5`, без окна). «Добавить звук» у
  установленной раньше LTX: файл на диске найден целым и заново не качался. Две находки, обе исправлены с
  тестами (настоящий хаб, стенды Hugging Face и llama-swap):
  - Проба шла, пока llama-swap перечитывал конфиг: «движок ответил 500: group is shutting down». Блок,
    записанный заново под тем же именем, llama-swap называет и до перечитывания, и после — ожидание
    `llama_config.reloaded` кончалось сразу. Теперь `_configure_pictures` сначала убирает свой блок и ждёт, пока
    модель пропадёт из списка (`reloaded(…, gone=[…])` — модели, которых в списке быть не должно), потом пишет
    блок как новый и ждёт, пока появится; конфиг, который llama-swap не принял, возвращается таким, каким был
    до обеих записей.
  - Блок писался с флагами дня установки (`plan.flags`), а не сегодняшними: LTX стенда ставилась до того, как
    набор получил `--flash-attn auto,te=off` (48.8), блок без него снял «одну неподвижную картинку», проба не
    прошла. Теперь блок пишется с флагами набора из каталога на сегодня (`model_install.flags_now`: они и
    `--vae-tiling`, если установка добавила его для этого компьютера; набора в каталоге больше нет — как при
    установке), и они же сохраняются в строке.
  После исправлений: проба 18 с, 9 кадров, строка `sound: on`, «Студия» говорит о модели «снимает со звуком».
  Выключатель выключен — модель с `--audio-vae` отдаёт обычный WebP (2 с, 768×512, 37 с с загрузкой модели).
  Фильм: идея «ночной город под дождём, человек в жёлтом дождевике, машина, гром», 10 с, проверка сцен
  включена. Сценарий — 8 с, 2007 токенов, $0,0006: четыре сцены (3, 3, 2, 2 с), у каждой своё «что слышно»
  одним предложением. Съёмка — 415 с: сцена 47–71 с; вторую сцену взгляд дважды забраковал и она пересната —
  взгляд на WebM работает (кадры считаются по заданию). Каждая сцена — `.webm` (VP8 + PCM 48 кГц стерео), рядом
  MP4 (H.264 + AAC 191 кбит/с) и обложка JPEG. Склейка «Плавно» 0,5 с — MP4 8,7 с со звуком AAC (средняя
  громкость −20,1 дБ, пик −1,6 дБ). Весь фильм — $0,0059. Пик видеопамяти — 15,4 ГБ. Фильм отправлен
  пользователю. Стенд остановлен, пробный блок `ltx-2.3-sound-probe` убран из его конфига, карта свободна.
  Осталось пользователю: как звучит на слух; звук в окне на настоящей модели и в собранном установщике (52.5);
  LTX‑2.5 со звуком — нужна загрузка. Этап не закрыт до этой проверки.
  Отправка на GitHub (2026-11-19, по слову пользователя «да, отправь»): этапы 50, 51 и 52 одной цепочкой в
  `main` — коммиты этапа 52 стоят на коммитах 50 и 51 и отдельно не уходят. Перед отправкой: `ruff check` и
  `ruff format --check` чисты, перевод — 3187 текстов без пропусков, в коммитах нет личной почты, ключей и
  подписи Claude, новых двоичных файлов нет. Версия не менялась, метки выпуска нет — сборка установщика
  (`release.yml`) от этой отправки не запускается.

### Этап 53. Голос, музыка и звуки

Движок — audio.cpp.

Аудит (2026-11-19) и слово пользователя «начни этап, я разрешаю на загрузку». По первоисточнику
(github.com/0xShug0/audio.cpp): выпуск v0.9.5 от 2026-11-14, Apache-2.0; сборки для Windows — CPU, Vulkan, CUDA 12.4
и 13.3 (у CUDA рантайм — отдельный архив), у каждого архива sha256; одна программа `audiocpp_cli.exe` без Python,
рядом папка `model_specs`. Модели — одиночные GGUF в `audio-cpp/audio.cpp-gguf` на Hugging Face. Уточнено против
списка движков выше: Qwen3-TTS 1.7B CustomVoice q8 — 2,62 ГиБ (не «до 3,8 + 0,7»), ACE-Step 1.5 turbo q8 —
5,76 ГиБ (не ≈ 10), MOSS-SoundEffect v2 q8 — 3,73 ГиБ, Apache-2.0 по документации движка. Stable Audio не берём:
условия (регистрация, надпись «Powered by Stability AI»). В AFO не было: запуска такого движка, текста диктора в
сценарии, музыки, сведения дорожек — `ffmpeg.join` знает только звук самих сцен. Точки риска: модель видео занимает
15,4 из 16 ГБ карты — звук рядом не помещается; «Стоп» должен убивать программу движка; установщик моделей
(`hub/model_install.py`, 2600 строк) завязан на llama-swap и пробные запуски.

Решения:
- Движок запускается на каждую часть звука отдельным процессом и уходит — карта свободна. Сервер движка
  (`audiocpp_server`) не берём: держал бы память между частями.
- Сборка: CUDA 13.3 (драйвер с CUDA ≥ 13) или 12.4 — для NVIDIA, иначе процессорная. Vulkan не берём (замер 53.1).
  CUDA 12.4 и процессорная сборка для музыки и звуков вживую не проверялись.
- Части звука — не модели llama-swap: свой сервис `hub/sound.py`, не `Installer`. Что лежит на диске — то и
  состояние, в базе ничего. В «Установках» их не видно — они в листе «Звук фильма» (ограничение).
- Карта: свой держатель `SOUND` (ранг человека, как у «Студии»); перед работой все модели llama-swap выгружаются.
- Тайм-коды слов (Qwen3-ForcedAligner, 1,05 ГиБ) работают — 1,3 с, 1,6 ГБ карты, — но этапу не нужны: реплика
  диктора привязана к началу своей сцены. Пригодятся для субтитров — вне этапа.

Шаги:

- ✓ 53.1 Замер вживую (2026-11-19; стенд 48, папка `audio`: обе сборки, пять моделей; RTX 5080 16 ГБ, драйвер
  621.14, до замера на карте занято 0,87 ГБ; время — вместе с загрузкой модели; все архивы и модели сверены по
  sha256).

  | Что | Сборка | Время | Вышло | Память карты, прибавка |
  |---|---|---|---|---|
  | Голос, 148 знаков по-русски | CUDA 13.3 | 3,5–5,2 с | 10,6–12,3 с речи | 2,3–3,5 ГБ |
  | то же | Vulkan | 15,9 с | 17,5 с | 4,8 ГБ |
  | то же | процессор, 8 потоков | 15,3 с | 12,6 с | 0 |
  | Тайм-коды слов | CUDA 13.3 | 1,3 с | JSON по словам | 1,6 ГБ |
  | Звук сцены, 10 с | CUDA 13.3 | 14,8 с | −23,8 дБ | 5,4 ГБ |
  | то же | Vulkan | 21,3 с | −1,3 дБ: шум, брак | 5,8 ГБ |
  | Музыка, 20 с | CUDA 13.3 | 8,4 с | −26,8 дБ, стерео | 9,8 ГБ |
  | то же | Vulkan | 50,0 с | −34,4 дБ | 11,1 ГБ |

  Голос — WAV 24 кГц моно, звук сцены — 48 кГц моно, музыка — 48 кГц стерео. Голосов девять (список говорит сама
  программа): aiden, dylan, eric, ono_anna, ryan, serena, sohee, uncle_fu, vivian; язык называется словом
  (`--language Russian`). Что сказано — проверено распознаванием (GigaAM v3, 0,41 ГиБ, докачан для этого): все
  восемь записей, включая Vulkan и процессор, — слово в слово. Темп речи — 12–14 знаков в секунду. В музыке слов
  нет (распознавание пустое; просили `--lyrics "[instrumental]"`). Vulkan на NVIDIA: в 4–6 раз медленнее, звук
  сцены — шум. Музыке нужно 9,8 ГБ карты — рядом с моделью видео не поместится ни одна часть. На слух — проверка
  пользователя: ему отправлены семь образцов (пять голосов, музыка, звук дождя).
- ✓ 53.2 Движок как сменная часть. `hub/audio_cpp.py`: выпуск закреплён (`TAG`), сборка по компьютеру
  (`build_of`), `latest`/`install` — архивы с sha256 GitHub в `<app>/tools/audio.cpp/<метка>-<сборка>`
  (распаковка рядом и подмена целиком, архивы не остаются); модели закреплены размером и sha256 (`PARTS`: voice,
  music, effects; ревизия репозитория — `REVISION`), лежат в `<models>/audio`; `run` — один запуск программы:
  вывод в файл, а не в трубу, результат пишется рядом и подменяется, «Стоп» и предел времени убивают процесс,
  после них ничего не остаётся. `hub/sound.py` (`Sound`): `state`, `install` (движок при первой части и модель, в
  фоне, событие `sound.changed`), `stop` (пришедшее остаётся и докачивается), `remove`; `working` — карта на
  несколько частей подряд (держатель `SOUND` в `hub/gpu_card.py`, чаты ждут, модели llama-swap выгружены);
  `speak`, `music`, `effect`. API `/v1/sound` (`hub/api/sound.py`). Находка теста: последнее событие о загрузке
  уходило раньше, чем загрузка считалась оконченной, — окно видело бы вечное «загружается»; исправлено. Тест
  (`tests/test_sound.py`) — настоящий хаб, подставные GitHub и Hugging Face, программа-заместитель движка —
  настоящий процесс, пишущий настоящий WAV (`tests/fake_audio_cli.py`): загрузка с движком, часть на карте,
  «Стоп» (нет файла и половины, карта отдана), отказ программы словами, чужой sha256, докачка, удаление.
- ✓ 53.3 Голос. Миграция 060: `films.voice` (голос диктора; пусто — диктора нет), `film_scenes.say` (реплика
  сцены). У фильма с диктором режиссёра спрашивают ещё и реплику каждой сцены (`director.SAY_RULE`: на языке
  идеи, не больше 11 знаков на секунду сцены — голоса читают 12–14; у сцены без диктора — пусто); правка реплики
  руками забывает склеенный файл, клип сцены остаётся. Реплики читаются при «Собрать ролик» (`Director._pieces`):
  каждая — свой WAV рядом с фильмом (`film-<id>-say-<хэш голоса и текста>.wav`), сделанный не делается второй раз,
  ненужный удаляется после склейки. Реплика начинается через 0,15 с после начала своей сцены и не раньше чем
  через 0,25 с после конца предыдущей; если речь длиннее фильма — она обрезается, а у фильма примечание «диктор
  не уместился на N с».
- ✓ 53.4 Музыка и звуки. `films.music` — нет, `made` (по `music_words`; режиссёр предлагает описание одним
  предложением по-английски, `MUSIC_RULE`) или `file` (свой файл: `music_path` в PATCH — копия рядом с фильмом,
  `film-<id>-own-…`; wav, mp3, m4a, aac, flac, ogg, opus до 200 МБ). Музыка делается на длину фильма, без слов.
  Звуки сцен: сцене, снятой без звука (модель видео без `audio-vae` или выключатель модели), у фильма «Со
  звуком» звук делает движок по её «что слышно» — если часть «Звуки сцен» установлена; тогда и режиссёра
  спрашивают «что слышно» у фильма с беззвучной моделью. Чего не хватает (часть не скачана, нет описания музыки,
  пропал файл) — отказ словами до начала работы. «Стоп» во время изготовления частей останавливает сразу
  (программа убита, сделанное остаётся); у фильма без добавленного звука склейка — как раньше.
- ✓ 53.5 Сведение — `ffmpeg.dub`: картинка склеенного фильма копируется без перекодирования, звук — одна
  дорожка AAC длиной в фильм: звук самих сцен, сделанные звуки сцен (на своём месте, с короткими входом и
  выходом), музыка (короткая повторяется, в начале входит, в конце уходит) и реплики диктора. Каждый вид
  приводится к своей средней громкости (голос −18 дБ, звуки −23, музыка −27; измеряет ffmpeg), всё, кроме
  голоса, уходит вниз, пока говорит диктор (`sidechaincompress`, около 10 дБ). Две находки теста, обе о том,
  что ffmpeg 9.0 через раз не завершался: музыка, которую просили повторять без конца (`-stream_loop -1`), и
  реплика длиннее остатка фильма, обрезанная внутри графа (`apad,atrim`). Теперь каждый звук обрезается ещё при
  чтении (`-t` перед `-i`), повторов музыки — сосчитанное число, а дорожка доводится до длины фильма
  смешиванием с тишиной этой длины. Ожидание карты в `Sound.working` прерывается «Стопом» (фильм за видео
  «Студии» не ждёт его конца). Тесты — настоящий ffmpeg (`tests/test_ffmpeg.py`: громкость по высоте тона в
  окнах времени, четыре сведения подряд с репликой длиннее остатка) и настоящий хаб со стендом движка
  (`tests/test_sound.py`: сценарий, съёмка, склейка, повторная склейка без новых частей, правка реплики, свой
  файл музыки, «Стоп», фильм без добавленного звука).
- ✓ 53.6 Окно. В левой колонке «Режиссёра» — кнопка «Звук фильма…» и строка под ней, что выбрано («диктор:
  Серена — женский · музыка по описанию»). Лист «Звук фильма» (`DirectorView.qml`, `soundSheet`): «Диктор» —
  меню голосов и «Без диктора»; «Музыка» — «Нет | По описанию | Свой файл» (описание по-английски; пустое —
  режиссёр предложит сам; свой файл — диалог выбора, хаб хранит копию); «Что для этого нужно» — три части движка
  звука, у каждой «Скачать <размер>», во время загрузки проценты и «Стоп», у установленной — «установлено» и
  корзина (спрашивает). Выбранное уходит хабу сразу (`FilmView.setVoice`, `setMusic`, `chooseMusic`), описание
  музыки — при закрытии листа (`setMusicWords`); у фильма, который ещё не начат, всё ждёт «Собрать сценарий»
  (свой файл музыки досылается сразу после создания фильма). В листе сцены у фильма с диктором — поле «Диктор:
  что говорит за кадром» (`saveScene` получил седьмой аргумент). «Со звуком» теперь виден и у модели видео без
  звука, если установлена часть «Звуки сцен» (`canSound`), и подпись под ним говорит, кто делает звук
  (`soundNote`). Фильм с добавленным звуком склеивается минуты — статус «делаю звук и склеиваю ролик…», а
  кнопка «Собрать ролик» на это время становится «Стоп» (`addsSound`). Окно подписано на `sound.*`
  (`app/events.py`), события идут в `FilmView.on_event`; строки частей перестраиваются только когда изменились
  (`partsChanged`). Попутно в хабе: описание музыки, которое написал пользователь, режиссёр больше не затирает
  — музыку у него спрашивают, только пока описания нет (`Director.write`, проверка в `tests/test_sound.py` —
  на старом правиле падает); отказы хаба называют лист так, как он назван в окне («Звук фильма» → …). Тест —
  `tests/test_ui.py::test_the_directors_film_gets_a_narrator_music_and_the_parts_of_sound_by_clicks`: настоящий
  QML, щелчки мышью (загрузка части и «Стоп», голос из меню, музыка, свой файл, реплика сцены, «Стоп» склейки,
  новый фильм). Переводы: 3262 текста, 0 пропущенных, 0 лишних.
- ✓ 53.7 Конец этапа (2026-11-19). Весь pytest — 1361 тестов (в прогоне их было на один меньше: тест сведения по слышимому добавлен после). Не прошли 3: два — только в рабочей копии `.claude/worktrees/…` (`tests/test_paths.py::test_default_is_project_data_folder`, `tests/test_search.py::test_search[ripgrep]`), как в конце этапов 50–52; третий — `tests/test_ui.py::test_every_switch_in_the_window_follows_a_click`: он щёлкает каждый переключатель окна и не знал о листе «Звук фильма» (новый переключатель «Музыка») — тест дополнен, проходит. Файлы, изменённые после прогона (`hub/ffmpeg.py`, `hub/director.py`, их тесты и `tests/test_sound.py`), прогнаны отдельно — проходят; ruff чист; переводы — 3262, пропусков нет. Карта файлов дополнена (`hub/audio_cpp.py`, `hub/sound.py`,
  `hub/api/sound.py`, миграция 060, `tests/fake_audio_cli.py`, `tests/test_sound.py`).
  Вживую, на стенде 48 (хаб на 8798 с кодом этапа, миграция 060 прошла на его базе; без окна; карта перед
  началом свободна — 0,9 ГБ). Части звука: движок и голос хаб скачал сам — сборка `cuda-13` с GitHub (sha256
  сошёлся) и модель голоса 2,8 ГБ с Hugging Face, вместе 72 с; музыка и звуки — файлы замера 53.1, положенные
  жёсткой ссылкой туда, где их держит хаб (те же размер и sha256). Ролик 1 — «термокружка в горах», 10 с,
  модель видео без звука (Wan2.2 TI2V 5B Turbo), режиссёр `openrouter/anthropic/claude-haiku-5.5`, диктор
  `ryan`, музыка по описанию, «Со звуком»: сценарий за 12 с (0,1 цента) — четыре сцены, у каждой реплика
  (6,5–10,3 знака на секунду сцены: правило 11 знаков модель держит), «что слышно» и описание музыки; съёмка
  113 с; «Стоп» через 7 с после «Собрать ролик» — остановлено за 0,4 с, сделанная реплика осталась, рядом
  ничего лишнего, карта свободна; сборка заново — 78 с (4 реплики, 4 звука сцен, музыка 10 с; пик карты
  6,7 ГБ): MP4 10,17 с, картинка скопирована, звук AAC 48 кГц стерео 10,16 с. Повторная сборка без изменений —
  2 с (части на месте). Ролик 2 — «ночной город» этапа 52 (LTX‑2.3, снят со своим звуком, стыки «Плавно»):
  голос `serena`, три реплики вписаны руками, музыка по описанию — сборка 18 с, 8,67 с. В обоих готовых роликах
  диктора распознаёт GigaAM v3 (запущен отдельно от хаба) — слово в слово, поверх музыки и шума.
  **Находка живой проверки.** По секундам третья реплика ролика 1 была в полосе речи на 6 дБ тише соседних.
  Разбор частей по полосам частот (numpy, спектрограммы ffmpeg) показал: у трёх звуков сцен из четырёх
  88–99% энергии лежит ниже 60 Гц («ветер», «глоток»), у музыки 40% — между 20 и 60 Гц. Замер 53.1 принял
  «дождь» по одной средней громкости (−23,8 дБ) — у него 90% ниже 150 Гц; строка таблицы 53.1 о звуке сцены
  говорит только о том, что это не тишина. Движок при этом исправен: «лай собаки» — 96% в 300–1000 Гц, «звон
  стекла» — 90% выше 3 кГц, «шипение пара» — выше 1 кГц; внимание `eager`, обычные ядра, длина 3 и 10 с, три
  зерна картину не меняют — так модель MOSS-SoundEffect слышит «ветер». Плохо было сведение: громкость части
  ставилась по всему звуку, то есть по гулу, и слышимое оказывалось на 20–30 дБ ниже своего места. Исправлено
  в `ffmpeg.dub`: сделанная часть перед измерением и сведением режется снизу (`VOICE_CUT` 90 Гц, `MUSIC_CUT`
  80 Гц и `EFFECT_CUT` 100 Гц — эти два вдвое круче), громкость — по оставшемуся; свой файл музыки не режется
  (`own_music`). Тест `tests/test_ffmpeg.py::test_a_made_piece_is_levelled_by_what_is_heard_of_it_not_by_its_rumble`
  — настоящий ffmpeg, на прежнем сведении падает. На ролике 1 после правки (между репликами): ниже 60 Гц
  −27,5 → −38,7 и −31,2 → −44,1 дБ; 150–1000 Гц −37,6 → −30,3 и −30,9 → −27,3 дБ; выше 1 кГц −51,6 → −39,4 дБ.
  Сам звук «ветра» от этого ветром не стал — `DirectorIssues.md`, проблема 15.
  Этап не закрыт до проверки пользователя. Ждёт его: оба ролика на слух (отправлены 2026-11-19, как и семь
  образцов 53.1 — голоса, музыка, звуки), лист «Звук фильма» в окне с настоящим движком, собранный установщик.
  Не запускалось вживую: сборки движка `cuda-12` и `cpu` для музыки и звуков сцен. `DirectorIssues.md` приведён
  в порядок: проблемы 15–20, решённые Р8–Р13, рекомендации О–Ф (рекомендация Н сделана этапом).
- ✓ 53.8 Один голос диктора (2026-11-19). Слово пользователя после роликов 53.7: «не слышу
  дождь, а слышу как будто через шумоподавление», «несколько голосов говорят, а не один сплошной голос»; его
  порядок — «первый сам голос, второй звук окружения»: этот шаг — голос, 53.9 — фон.
  **Голос.** Замер частей ролика «термокружка»: четыре реплики голоса `ryan` — высота 109, 114, 153 и 240 Гц
  (мужской голос в одной реплике звучал женским). Так у всех девяти голосов модели CustomVoice на коротких
  русских репликах; не помогли: зерно, температура 0,3, жадный выбор, `--instruct`, весь текст одним запуском
  (жадный выбор и низкая температура к тому же иногда не останавливались — 655 с звука на три слова). Модель
  голоса заменена: Qwen3-TTS 1.7B **Base** (`qwen3-tts-12hz-1.7b-base-q8_0_v2.gguf`, 2 695 186 240 байт, sha256 —
  в `PARTS`) читает реплику по образцу голоса: `--voice-ref hub/voices/<id>.wav` и `x_vector_only_mode=true` (от
  образца берётся только голос, не слова). Образцы — девять файлов `hub/voices/*.wav` (7–12 с, 24 кГц моно,
  вместе 4 МБ; в `.gitattributes` — `*.wav binary`): у каждого голоса самый ровный из пяти дублей прежней модели
  на одном тексте, слова проверены GigaAM. Те же реплики по образцу: `ryan` 104–136 Гц (образец 122), `serena`
  197–258 (образец 222). Страховка в `Sound.speak`: высота реплики меряется (`audio_cpp.pitch_of` — чистый
  Python: автокорреляция 60–400 Гц, медиана по звонким отрезкам) и сравнивается с образцом (`amiss`); дальше
  25% (`PITCH_OFF`) или реплика дошла до предела длины (`--max-tokens` по тексту: втрое дольше обычного чтения
  и ещё 1,5 с) — читается заново следующим зерном, до трёх дублей (`SAY_TAKES`), остаётся ближайший. Ключ
  готовой реплики в `Director` сменён («clip»): реплики прежней модели не берутся. Этап не выпускался — прежней
  модели голоса ни у кого на диске нет. Строки 53.1–53.7 о CustomVoice — о прежней модели. Тест —
  `tests/test_sound.py` (настоящий хаб; подставная программа — настоящий процесс, `$FAKE_AUDIO_HIGH`: первые
  чтения на квинту выше, `$FAKE_AUDIO_LONG`: до предела длины): чтение по образцу, зерно 7; чужой голос — зёрна
  7, 8, 9, остаётся свой; все три чужие — ближайший; слишком длинная — второй дубль; дублей рядом не остаётся.
  На прежнем коде падает.
- ✓ 53.9 Ровный фон под диктором (2026-11-19; второй шаг того же слова). Замер ролика «ночной город»: фон
  (свой звук сцен и музыку) под диктором убирал компрессор по голосу (`sidechaincompress`) — на 10–20 дБ вниз на каждом слове и обратно в каждой паузе между словами: дождь
  «дышал» несколько раз за пять секунд. Теперь в `ffmpeg.dub`: длина каждой реплики известна (`_measured`),
  реплики с паузой короче 1,5 с — один отрезок речи (`_stretches`), на отрезок фон один раз опускается на 6 дБ
  за 0,4 с и так же возвращается (`_lowered`: громкость по времени фильма; `BED_DOWN_DB`, `BED_SLOPE_S`,
  `BED_PAUSE_S`). Тест `tests/test_ffmpeg.py::test_the_bed_is_down_once_for_a_stretch_of_speech_not_at_every_word`
  — настоящий ffmpeg, реплика с паузой внутри: фон под словом и в паузе одинаков (−6,1 и −6,2 дБ), между двумя
  репликами тот же, после речи — как до неё; на прежнем сведении −12,4 дБ на слове и −2,1 в паузе — падает.
  Прежний тест сведения ждёт теперь «на 4–8 дБ ниже», а не «на 6 и больше».
  **Вживую, оба шага** (стенд 48; карта перед началом свободна — 0,3 ГБ): «термокружка» — сборка 15 с (музыка и звуки
  сцен готовы, реплики читаются заново), реплики 113, 129, 122 и 113 Гц при образце 122; «ночной город» — 12 с,
  реплики 222, 214 и 207 Гц при образце 222; в обоих GigaAM распознаёт диктора слово в слово. Стенд остановлен,
  карта свободна, рядом с роликами ничего лишнего. Оба ролика отправлены пользователю заново — ждут его слуха.
  **Находки** (в `DirectorIssues.md`): реплика, вписанная руками длиннее своей последней сцены, обрывается на
  полуслове («Дождевик, который не подведёт.» — 2,96 с в сцене на 2 с; в ролике заменена короткой) — проблема
  21; в сценах 3–4 «ночного города» в их собственном звуке дождя нет вовсе: модель видео сняла их без него,
  сведение этого не лечит — проблема 11, рекомендация Х. Не сделано: «слушатель» — проверка сделанного звука
  моделью, понимающей звук (мысль пользователя; в audio.cpp есть классификаторы CED и AST с открытой лицензией,
  Audio Flamingo — только некоммерческая) — рекомендация Ч.
  Весь pytest после обоих шагов — 1362 теста. Не прошли 3: те же два только в рабочей копии
  (`tests/test_paths.py::test_default_is_project_data_folder`, `tests/test_search.py::test_search[ripgrep]`) и
  `tests/test_ui.py::test_the_models_sheet_answers_at_once_while_the_hub_is_slow` — по времени: пауза 0,255 с
  при пределе 0,25; отдельно прошёл 3 раза из 3, шагов 53.8–53.9 не касается (плавающий — в «Стабилизацию»).
  ruff чист; переводы — 3262, пропусков нет.
- ✓ 53.10 Разведка «слушателя» и звука модели видео (2026-11-19; кода нет). Слово пользователя после роликов
  53.8–53.9: «„Слушатель“ нужно добавить обязательно»; в «термокружке» «хороший голос и звук», а в «ночном городе»
  «звук дождя слышно как будто из старой советской динамики или наушнике».
  **Откуда «старый динамик».** Это свой звук модели видео (LTX‑2.3), сведение его не меняет: `.webm`, каким он
  пришёл от sd-server, такой же. Замер по полосам (доля энергии): сцена 1 — половина ниже 694 Гц, 99% ниже 8044 Гц;
  0–100 Гц 25,8%, 100–300 — 9,2, 300–1000 — 24,5, 1–2 кГц — 22,2, 2–4 — 14,7, 4–6 — 1,6, 6–8 — 1,1, 8–12 — 0,9;
  сцена 2 — 99% ниже 9784 Гц; сцена 3 — 99% ниже 713 Гц (гул); сцена 4 — 99% ниже 797 Гц, и это музыка, а не дождь.
  Восстановление верха (UniverSR: `--task s2s --family universr`, 229 МБ, cc-by-4.0; на процессоре 40–53 с на
  сцену) почти ничего не дало: 4–6 кГц 1,6 → 2,7%, выше 8 кГц ≈ 1,0 → 1,4% — не лечит, такой звук надо заменять.
  AudioSR (6,2 ГБ) не пробовался.
  **Слушатель.** В audio.cpp есть узнаватели звуков: `--task cls --family ced|ast_audioset --model <gguf> --audio
  <wav> --request-option top_k=N`; ответ — строка `custom_schema_output={…"scores":[{"label","score"}…]}`, 527 меток
  AudioSet. Модели (тот же репозиторий и ревизия, что у частей звука): CED small `CED-GGUF/ced-small-f32.gguf` —
  86 607 904 байта (sha256 начинается `82c3c153`; целиком — при шаге 53.11), CED base — 342 964 768 (обе
  Apache-2.0), AST AudioSet — 346 437 760 (BSD-3). На процессоре (`--backend cpu --threads 8`): CED small 0,2 с на
  звук, base 0,4–0,6 с, AST 1,2–1,9 с; small слышит не хуже base — берём его: 87 МБ, карта не нужна. Что услышал:
  лай MOSS — Dog 0,82, Bark 0,65; стекло — Breaking 0,52; музыка ACE-Step — Music 0,78–0,83; звуки «термокружки»:
  «ветер в соснах» — Vehicle 0,27, Aircraft (не то), «глоток, выдох» — Silence 0,26, Rumble (не то), «пар» —
  Breathing 0,41, Hiss 0,24, Steam 0,12; свой звук сцен «ночного города»: 1 — Rain on surface 0,47–0,54, Rain 0,36;
  2 — Rain on surface 0,34, Pink noise 0,26; 3 — Thunder 0,76, Rain 0,64; 4 (просили шаги под дождём) — Music 0,87.
  Слабость: он говорит, *что* звучит, а не что звук глухой — сцену 3 (всё ниже 800 Гц) принял за грозу с дождём,
  «дождь» MOSS из 53.1 (гул по полосам) — за Rain 0,65. Поэтому проверок две: метки слушателя и замер полос. Audio
  Flamingo не берём (некоммерческая лицензия). Пробные модели лежат на стенде (`D:\AFO-stand48\audio\models`), в
  AFO их нет. Видеокарта не трогалась — на ней работал AFO пользователя.
  **Решения пользователя:** слушатель делаем; плохой фон сцены заменяется звуком, сделанным движком («Сделанный
  звук»), а не готовыми записями. Риск ему назван: дождь у MOSS выходит в основном гулом — проверка и повторы могут
  не дать хорошего. Плохой свой звук сцены AFO заменяет сам, не спрашивая («Заменять самому», тот же день).
- ✓ 53.11 Слушатель — четвёртая часть звука (2026-11-19). `audio_cpp.PARTS["listener"]` — CED small,
  86 607 904 байта, sha256 `82c3c153…8e12` (сверен с файлом, скачанным на стенд), Apache-2.0; в листе «Звук
  фильма» строка появляется сама — окно рисует части, какие назвал хаб. `audio_cpp.listen_args` — `--task cls`,
  всегда `--backend cpu` (и у сборки CUDA), восемь меток (`HEARD`); `audio_cpp.hear` читает строку
  `custom_schema_output=` — метки с весами, самая уверенная первой. Запуск программы вынесен в `_started` (общий с
  `run`): «Стоп» и предел времени убивают её так же. `Sound.listen(path, cancel)` — без `working`: карта не
  берётся, модели llama-swap не выгружаются. Подставная программа на `--task cls` называет звук по его тону
  (220 Гц — речь, 440 — собака, 660 — музыка, 1760 — дождь, иное — тишина). Тест
  `tests/test_sound.py::test_the_listener_says_what_is_heard_in_a_sound_without_the_card` (настоящий хаб,
  настоящий процесс): часть скачивается; ответ приходит, пока карту держит Студия; не установлен — отказ со словом
  «Слушатель»; «Стоп» — сразу; сбой программы — её словами. На прежнем коде падает (части нет). Английский — 3
  текста, всего 3265.
- ✓ 53.12 Замер полос (2026-11-19). `ffmpeg.bands(program, source, at=, seconds=)` — где лежит энергия звука
  файла или его отрезка: `level` (средняя громкость, дБ), `low` (доля ниже 100 Гц — гул), и от того, что выше
  100 Гц: `mid` — доля выше 1 кГц, `top` — выше 4 кГц, `air` — выше 8 кГц; тишина, файл без звука — `None`. Один
  запуск ffmpeg: звук делится на копии, каждая дважды срезается снизу и меряется (`volumedetect`); numpy не нужен.
  `ffmpeg.sound_of` — звук клипа отдельным WAV (48 кГц моно) для слушателя. Тест
  `tests/test_ffmpeg.py::test_where_a_sounds_energy_lies_is_measured_by_bands` (настоящий ffmpeg): белый шум, он
  же «через старый динамик» (срез 3 кГц), гул, тон 40 Гц, тишина, отрезки фильма. На прежнем коде падает.
  **Проба дождя от движка звука** (стенд, карта свободна — 0,9 ГБ; MOSS, по три зерна на описание, 15–22 с на
  звук): по описаниям сцен «ночного города» и трём своим («дождь на улице», «дождь по зонту», «шаги по лужам»)
  дождь выходит широким: `air` 0,04–0,12, слушатель — Rain / Rain on surface 0,35–0,69; у звука модели видео в
  тех же сценах `air` 0,010 и 0,022. Гром (сцена 3) у движка — тоже один низ (`mid` 0,001–0,004), как и у модели
  видео: гром таков. Из 21 звука не тем вышли 3 («машина» — океан и ветер; «шаги по лужам» — капли), глухим —
  1: повторы с другим зерном имеют смысл. Отсюда пороги 53.13: шумовой по природе звук (дождь, вода, ветер, пар)
  без `air` (< 0,03) — «глухо»; `mid` < 0,05 у звука, который не гром и не гул, — «гул».
- ✓ 53.13 Проверка сделанного звука сцены (2026-11-19). Новый `hub/hearing.py`: `fault(labels, bands)` — что не
  так по замеру («тишина»; шумовой по природе звук — набор `BROAD`: дождь, вода, ветер, пар — с `air` < 0,03:
  «глухо, как из старого динамика»; `mid` < 0,05 у звука, который не гром и не мотор (`LOW`): «глухой гул»);
  `question`/`reader` — вопрос модели-режиссёру через `Judge.complete`: описание сцены, что просили услышать, пять
  меток слушателя → `{fits, heard, why}`, `heard` и `why` — на языке описания сцены; `verdict` — что слышно, чем
  плохо, оценка дубля (подходит — выше; из равных — без изъяна замера). В `Director._takes` (вместо куска
  `_pieces`): со слушателем каждый сделанный звук сцены слушается (`_verdict`: `Sound.listen`, `ffmpeg.bands`,
  `_fits`); плохой делается заново следующим зерном (`Sound.effect(take=)`), до трёх дублей (`FX_TAKES`),
  остаётся лучший, первый из равных. Дубли — файлы `<кусок>.take<n>.wav`, после выбора их нет; «Стоп» — сделанный
  дубль не теряется, остальных не остаётся. Модель-режиссёр спрашивается между кругами, карта отдана — её ответ
  может идти с карты; её расход — на фильме, предел на сборку `HEAR_USD` 0,2 $; не ответила или роль пуста — звук
  судит один замер, слова — метки слушателя, и в эту сборку её больше не спрашивают. Услышанное хранится у сцены:
  миграция 061, `film_scenes.heard` — JSON `{made: {file, heard, bad, takes}}` (`own` — шаг 53.14); сцена снята
  заново или описание звука изменено — стирается. Звук, сделанный до установки слушателя, слушается первым дублем;
  услышанный второй раз не слушается. `Visual.ffmpeg_asks` — замер ffmpeg без файла. Подставная программа: звук
  сцены — тон в широком шуме; `$FAKE_AUDIO_WRONG` — первые звуки выходят музыкой, `$FAKE_AUDIO_DULL` — без шума
  (глухие); слушатель узнаёт тон в шуме (Гёрцель). Тест
  `tests/test_sound.py::test_a_scenes_made_sound_is_heard_and_made_again_until_it_is_right` (настоящий хаб,
  настоящий ffmpeg, подставные движок и облако): музыка вместо дождя — второй дубль, в фильме дождь; три глухих
  дубля — остаётся первый и говорит «глухо»; модель молчит — метки и замер; «Стоп» на втором дубле. На прежнем
  коде падает. Английский — 4 текста.
- ✓ 53.14 Свой звук сцены от модели видео услышан; плохой уступает сделанному (2026-11-19; слово пользователя —
  «заменять самому»). `Director._own_heard`: звук клипа сцены — WAV (`ffmpeg.sound_of`) — слушается тем же
  `_verdict`; итог хранится у сцены (`heard.own`: `job`, `heard`, `bad`, `mark`) и для одного клипа второй раз не
  слушается. Слушается сразу после съёмки сцены (`_heard_filmed` в `_shoot`: карточка знает, что слышно, до сборки;
  съёмку не останавливает; при местной модели-режиссёре карта на время ответа отдаётся, как у проверки кадров) и
  при сборке — для сцен, которых ещё не слушали (`_own`). Плохому звуку движок делает замену — тем же путём 53.13
  (до трёх дублей). `_replaced`: замена идёт в ролик, только если её оценка выше оценки своего звука сцены; тогда
  свой звук в этом отрезке глушится (`ffmpeg.dub(mute=)`: `_silenced` — вниз и вверх за 0,15 с, как входит
  сделанный звук), у сцены `heard.own.replaced = true`; не лучше — сделанный звук в сведение не идёт, сцена
  остаётся со своим (`replaced = false`). Фильм со слушателем, где добавлять нечего, после проверки остаётся
  склейкой как была. Нет части «Звуки сцен» — плохой звук только назван в карточке. Тесты:
  `tests/test_sound.py::test_a_scenes_own_sound_is_heard_and_gives_way_to_a_made_one_when_it_is_not_right`
  (настоящий хаб, настоящий ffmpeg, подставные движок и облако; клипы сцен — настоящие WebM со звуком: дождь,
  музыка, дождь без верха) и `tests/test_ffmpeg.py::test_the_films_own_sound_is_silent_where_a_scene_got_a_made_one`.
  На прежнем коде падают. Не проверено тестом: ответ местной модели-режиссёра во время съёмки (карта).
- ✓ 53.15 Окно (2026-11-19). В карточке сцены — строка «Слышно: …» (`FilmView._heard` → поля карточки `heard`,
  `heardHint`, `heardBad`; `filmHeard_<n>` в `DirectorView.qml`): свой звук сцены; плохой — цветом ошибки, «— не
  то: <почему>», подсказка говорит, что при сборке звук будет сделан заново; заменённый — «· звук заменён»,
  подсказка — что сняла модель видео; замена вышла не лучше — подсказка, что оставлен звук модели видео. Со
  строкой карточки на 16 точек выше (`Films.anyHeard`), кнопки ниже; без слушателя — как были. Слушатель в листе
  «Звук фильма…» — четвёртая строка, рисуется сама (окно рисует части, названные хабом). Тест
  `tests/test_ui.py::test_a_scenes_card_says_what_sounds_in_it_and_the_listener_is_fetched_as_a_part_of_sound`
  (настоящий QML, щелчки). На прежнем коде падает. Английский — 6 текстов, всего 3276.
- ✓ 53.16 Конец (2026-11-19). **Вживую** (стенд 48; карта перед началом свободна — 1,1 ГБ; модель-режиссёр —
  Claude Haiku 5.5 через OpenRouter): слушатель скачан хабом сам — 7 с. «Ночной город» (LTX, свой звук сцен):
  все четыре своих звука услышаны как плохие — 1 и 3 «глухо» (дождь без верха), 2 — «ожидался звук проезжающей
  машины, слышны дождь и вода», 4 — музыка вместо шагов; движок сделал каждой сцене звук с первого дубля (оценка 5
  против 4 и 0), свой звук в этих отрезках заглушён. В готовом ролике по сценам: доля выше 8 кГц 0,005 / 0,011 /
  0,005 / 0,002 → 0,014 / 0,027 / 0,019 / 0,009 (с диктором и музыкой поверх); слушатель в ролике: сцена 1 —
  Rain on surface 0,51 (было Speech 0,41, Rain on surface 0,10), сцена 4 — Stream 0,44, Rain 0,12 (было Music
  0,61). Сборка 66 с (четыре звука сделаны), повторная — 28 с; пик карты 6,6 ГБ. «Термокружка» (Wan, без звука,
  все звуки — движка): 113 с; сцена 2 — второй дубль лучше («льющаяся вода, журчание»), сцена 4 — с первого;
  сцены 1 («ветер в соснах») и 3 («глоток, выдох») — три дубля, ни один не подошёл: «ветер, шум микрофона —
  глухо» и «почти полная тишина», в ролике лучший из трёх, карточка говорит «не то». Оба ролика отправлены
  пользователю (`D:\AFO-stand48\audio\out\films\*-v3-slushatel.mp4`). Стенд остановлен, рядом с роликами ни
  дублей, ни `.cut.mp4`.
  **Находки.** (1) Модель-режиссёр, которой сказано «на языке того, что показывает сцена», одну сцену из восьми
  назвала по-английски («rain on surface») — исправлено: в `hearing.FORM` язык окна назван прямо (`TONGUES`);
  повторная сборка — все слова по-русски; тест `test_a_scenes_made_sound_is_heard_and_made_again_until_it_is_right`
  проверяет «in Russian». (2) Первая сборка шла, когда у стенда не было ключа облачной модели (ключи стенда живут
  в памяти): модель «недоступна» — звук судил один замер, как задумано, но строка «Слышно» вышла словами
  слушателя по-английски («Rain on surface, Rain») — `DirectorIssues.md`, проблема 23. (3) Звук, не подошедший и за
  три дубля, всё равно идёт в ролик (у сцены со своим звуком — нет: там только лучший своего) — проблема 24.
  `DirectorIssues.md`: решённые Р16–Р19, проблемы 10, 11, 15, 18 дополнены, 12 и 22 решены, новые 23–24,
  рекомендации Л и Ч сделаны, новые Ш и Щ.
  **Весь pytest** — 1368 тестов. Прогон завис на 994-м (`tests/test_together.py::test_the_time_said_while_the_engine_comes_from_github_is_the_engines`,
  80 минут без движения) и был остановлен; оставшиеся 374 прогнаны отдельно — прошли все. До зависания не прошли
  8: два — только в рабочей копии (`tests/test_paths.py::test_default_is_project_data_folder`,
  `tests/test_search.py::test_search[ripgrep]`), как в конце прежних этапов; шесть подряд в `tests/test_together.py`
  — про «Выгрузить»/«Продолжить» и найденные модели. Из них
  `test_unload_puts_a_trial_off_and_the_persons_unattended_work_waits_for_them` падает и отдельно — и на коде
  до этапа (4dfbc21): проба остаётся «ждёт» (в «Стабилизацию»); остальные пять и зависший отдельно проходят и на
  новом, и на прежнем коде — падали цепочкой за первым. Шагов 53.11–53.16 не касаются. Шаг языка
  (`hub/hearing.py`) сделан во время прогона — его тесты (`tests/test_sound.py`, два) прогнаны отдельно, проходят.
  ruff чист; переводы — 3276, пропусков нет.

### Этап 54. «Улучшить ролик» без Python

Разведка и решения пользователя (2026-11-19; «Да начни всеми дополнением» — загрузка всего списка, ≈ 10,5 ГБ на
стенд). stable-diffusion.cpp с `sd-cli -M vid_upscale` — `master-1106-532d2c1` (2026-11-16): от проверенной
`master-1053` 53 изменения, среди них переделки ядра (`refactor: unify runner execution…`, `adopt opaque options…`) —
поэтому она ставится **рядом и только для улучшения**, съёмка остаётся на `master-1053`; `cudart-sd-bin-win-cu12-x64.zip`
у обеих — один файл (sha256 `fe203668…`), второй раз не качается. Вход `vid_upscale` — папка кадров, все кадры в
памяти («Long videos require enough system memory»), выход AVI/WebM/WebP, звук не переносит, по HTTP нет. Веса:
SeedVR2-3B `seedvr2_3b_int8_convrot.safetensors` 3 458 259 704 + VAE `seedvr2_ema_vae_fp16.safetensors` 501 324 814
(`Comfy-Org/SeedVR2`, Apache-2.0); RelayVSR ×2 — `relayvsr_x2_lightx2v_int8_convrot.safetensors` 5 163 295 248 + VAE
x2 127 759 464, ×4 — свои два файла того же размера (`Comfy-Org/RelayVSR`, Apache-2.0) — не «маленький». Быстрый
покадровый — `realesrgan-ncnn-vulkan-20220424-windows.zip` (45 474 481 байт, BSD-3, Vulkan, папка кадров; модель
`realesrgan-x4plus` — только ×4). RIFE — `TNTwise/rife-ncnn-vulkan` `20250112`, `windows.zip` 826 923 873 байта
(MIT; ≈ 50 моделей, до `rife-v4.26`; `-n` — сколько кадров на выходе, 24 → 60 к/с); у этих загрузок GitHub не даёт
sha256 (выложены до его сумм) — сумма снимается при замере и зашивается. RIFE и Real-ESRGAN — Vulkan: у
пользователя две видеокарты (RTX 5080 и встроенная в процессор) — карта выбирается явно. Замедленный ролик — без
звука (растянутый звук звучит плохо). Кадры минутного фильма — ≈ 4 ГБ на диске: работа кусками не длиннее сцены.

- ✓ 54.1 Замер на стенде (2026-11-19; карта перед началом свободна — 0 %, 1,5 ГБ у рабочего стола). Всё скачано
  (≈ 10,5 ГБ; sd.cpp с GitHub шла 30 КБ/с — `curl` перезапущен с места обрыва и пределом скорости), суммы совпали:
  sd.cpp — с GitHub, веса — с Hugging Face (LFS), у RIFE (`42ed35e1…aba3`) и Real-ESRGAN (`abc02804…802d`) сняты
  здесь. Библиотеки CUDA для новой sd.cpp — жёсткие ссылки на файлы `master-1053` (тот же том — ни байта сверху).
  Вход — клип сцены LTX «ночного города» (768×512, 73 кадра, 24 к/с) и сцена Wan «термокружки» (832×480, наливают
  воду); RTX 5080 у обеих программ Vulkan — устройство 0, встроенная Intel — 1 (`-l` называет обе).
  **RIFE** (`rife-v4.26`, 11 МБ; `-v4.25-lite` и `-v4.26-large` — так же): 73 → 182 кадра (60 к/с) за 2,4–3,9 с,
  карта +0,5–0,6 ГБ, ОЗУ 0,5 ГБ; замедление ×4 (73 → 292) — 3,6 с; 1280×704 — 3,2 с на 49 → 122, +1 ГБ. Промежуточные
  кадры глазами (крупно — идущий человек, струя воды) — чистые, без двоения. Яркость кадра после пути «PNG → H.264»
  та же (37,8 и 37,2 по Y).
  **Увеличение ×2** (768×512 → 1536×1024; мерцание — средняя разница соседних кадров в неподвижном углу, у
  исходника, увеличенного просто, — 0,46):
  Real-ESRGAN `realesrgan-x4plus` (×4, затем ffmpeg до ×2) — 35 с на 73 кадра, +2,4 ГБ, мерцание 0,55, яркость та же;
  1280×704 — 48 с на 49 кадров, кадр ×4 — 12 МБ PNG. `realesr-animevideov3` ×2 — 3,6 с, но «рисованный» плоский вид.
  SeedVR2-3B — по 5 кадров не помещается (просит 17,9 ГБ, и с `--vae-tiling`); по одному — 139 с, +9,5 ГБ, больше всех
  деталей, но мерцание 1,29 (втрое), кадр темнее на 9 % и придумывает своё (вывеску «стоянка запрещена» нарисовал
  другим знаком) — **не берём**.
  RelayVSR ×2 — окно (`--vsr-window-size`) должно быть во весь кусок: с окном 16 или 8 движок на третьем опорном кадре
  просит ещё 4,3 ГБ и падает (память прошлых окон не отдаётся; `--offload-to-cpu` и `--max-vram` не помогают); во весь
  кусок — 73 кадра за 24 с, 121 кадр 640×640 за 34,5 с, 832×480 — 24 с; карта +14,0–14,5 ГБ из 16,3; мерцание 0,52,
  яркость та же, детали прибавляются. 1280×704 — не помещается. **Решение:** быстрое — Real-ESRGAN x4plus,
  «с дорисовкой» — RelayVSR ×2 (вместо SeedVR2 плана) и только для обычных размеров (не «Качественнее»), карта — NVIDIA
  на 16 ГБ и больше; веса SeedVR2 и RelayVSR ×4 в AFO не идут.
  **Стыки** (`scdet`): резкая склейка двух разных клипов — 38,4, всё прочее ≤ 3,3 (порог 10 их делит); в склеенных
  фильмах стенда стыков нет совсем — их сцены продолжают последний кадр прошлой.
- ✓ 54.2 Программы улучшения — части (2026-11-19). Новый `hub/enhance.py`: `PARTS` — «Плавность» (`smooth`, RIFE),
  «Быстрое увеличение» (`sharp`, Real-ESRGAN), «Увеличение с дорисовкой» (`detail`: `sd-cli` сборки `SD_TAG`
  `master-1106-532d2c1`, её библиотеки CUDA, веса RelayVSR ×2); у каждого архива — тег, имя, размер и sha256 (у RIFE и
  Real-ESRGAN — свои, снятые в 54.1; сумма GitHub, если есть, должна совпасть). `assets` — где GitHub держит архивы
  сейчас; `install` — архивы (sha256), из них в `<tools>/enhance/<часть>` только `keep` (у RIFE — программа,
  `vcomp140.dll`, `LICENSE`, `rife-v4.26/`; у Real-ESRGAN — программа и `models/realesrgan-x4plus.*`; у sd.cpp — всё),
  папка ставится целиком; библиотеки CUDA — жёсткие ссылки на файлы сборки, что снимает (`runtime_here`:
  `<engines>/stable-diffusion.cpp/<engines.SD_TAG>-cuda12`), без неё — свой архив; веса — в `<models>/upscale`.
  Загрузки каждой части — в своей папке (две части сразу не стирают друг другу). `usable`: «с дорисовкой» — только
  NVIDIA (`cuda12`) от 15,5 ГБ (`DETAIL_GIB`), иначе часть «unavailable» со словами, «Скачать» — отказ 422. `run` —
  программа в своей папке (её модели там), «Стоп» и предел времени убивают её; сбой — её словами, нехватка карты у
  sd-cli — простыми словами; `smooth_args`, `sharp_args`, `detail_args` (окно RelayVSR — во весь кусок). Номер карты
  не передаётся: замер показал, что RIFE и Real-ESRGAN без `-g` берут RTX 5080, а не встроенную Intel (память
  двигалась на ней). Класс `Enhance` — как `Sound`: `state`, `install`, `stop`, `remove`, `run`; карту не берёт — её
  держит задание Студии (54.5). API `/v1/enhance` (`hub/api/enhance.py`), событие `enhance.changed`. Тесты
  `tests/test_enhance.py` (настоящий хаб, подставные GitHub и Hugging Face, подставные программы — настоящий процесс
  `tests/fake_enhance.py`): части и их размеры; испорченный архив — слово «sha256», ничего не поставлено; из архива
  RIFE остаются пять файлов, загрузок нет; sd.cpp — библиотеки жёсткой ссылкой, их архив не спрошен, а без сборки
  съёмки — спрошен; на карте Radeon — «unavailable» и 422; программа — в своей папке, «Стоп» за полсекунды, сбой и
  нехватка карты словами, не установлено — 422. На прежнем коде падают (модуля нет). Английский — 17 текстов, всего
  3293.
- ✓ 54.3 60 к/с и замедление ×2/×4 (2026-11-19). `hub/ffmpeg.py`: `frames_out` — все кадры ролика в папку
  (`000001.png`…, `FRAME_NAME`); `cuts` — где начинается новый план (`scdet`, порог `CUT_SCORE` 10 — по замеру 54.1);
  `from_frames` — ролик из кадров (H.264, как `to_mp4`) со звуком другого ролика, обрезанным по картинке.
  `Enhance.make(source, target, cancel, ffmpeg=, fps=, motion=, told=)`: кадры рядом с `target` в `.<имя>.work`
  (после — их нет, что бы ни случилось); `motion` — `fps60` (60 к/с за то же время, звук ролика остаётся), `slow2`,
  `slow4` (кадров вдвое или вчетверо больше при своей частоте — во столько же раз длиннее, без звука); RIFE — план за
  планом (`shots`, `_smooth`): кадры плана — в свою папку, промежуточные — только внутри плана, через стык ни одного;
  план из одного кадра — этот кадр держится; `motion_frames` — сколько кадров выйдет; кадров вышло не столько — словами;
  `told(доля)` — после каждого плана; «Стоп» между планами и посреди программы. 60 к/с у ролика, где их уже 60, —
  отказ 422. Тест `tests/test_enhance.py::test_a_video_is_made_smoother_or_slower_shot_by_shot_and_keeps_its_sound`
  (настоящий хаб, настоящий ffmpeg, подставной RIFE — настоящий процесс): ролик из двух планов с резким стыком на 48-м
  кадре и звуком — `cuts` находит 48; 60 к/с — RIFE спрошен дважды (120 и 60 кадров), в ролике 180 кадров, 60 к/с,
  3 с, звук есть, 119-й кадр не красный, 120-й — красный; ×4 — 288 кадров, 24 к/с, 12 с, без звука; «Стоп» через
  секунду — ни ролика, ни кадров. На прежнем коде падает (нет `cuts` и `make`). Английский — 7 текстов, всего 3300.
- ✓ 54.4 Увеличение ×2 (2026-11-19). `Enhance.make(…, size=)`: `sharp` — Real-ESRGAN делает кадры куска вчетверо
  больше, ffmpeg (`ffmpeg.scaled_frames`, lanczos) сразу доводит кусок до вдвое и кадры вчетверо выбрасывает (на
  минутный фильм их было бы ≈ 7 ГБ); `detail` — RelayVSR, окно — весь кусок; только ролик до `DETAIL_PIXELS` 450 000
  точек (832×480, 768×512, 640×640; 1280×704 — отказ 422 со словами «выберите быстрое увеличение», 54.1). Куски
  (`pieces`) — план за планом (RelayVSR смотрит на соседние кадры — чужой план ему не свой), длинный план — ровными
  кусками до `PIECE_FRAMES` 121 (все кадры куска RelayVSR держит в памяти), план в один кадр — к соседнему.
  Увеличение и плавность вместе — сначала увеличение (кадров меньше), потом RIFE на новом размере; `told` — доля
  всего пути (половина на увеличение, половина на плавность). Ничего не выбрано — отказ 422. Подставные программы
  теперь и правда увеличивают кадры (Real-ESRGAN — вчетверо, sd-cli — вдвое; QImage). Тесты
  `tests/test_enhance.py::test_a_video_is_made_twice_as_large_piece_by_piece_then_smoother` (настоящий хаб, настоящий
  ffmpeg): быстро и 60 к/с разом — Real-ESRGAN дважды (`-s 4`), потом RIFE дважды, доли 0,25/0,5/0,75/1, ролик
  128×128, 60 к/с, со звуком, 180 кадров, стык на месте; «с дорисовкой» при кусках по 20 — окна 16, 16, 16, 12, 12
  (стык не пересекается), 128×128, 24 к/с, 3 с, звук, 72 кадра; слишком большой — 422, кадров не осталось;
  `test_a_video_is_cut_into_pieces_by_its_shots_and_its_length`. На прежнем коде падают (нет `size`, `pieces`).
  Находка: предел по умолчанию в подписи `pieces(…, longest=PIECE_FRAMES)` закреплялся при загрузке модуля — тест с
  подменой его не видел; теперь он читается при вызове. Английский — 3 текста, всего 3303.
- ✓ 54.5 Улучшенный ролик — работа очереди «Студии» (2026-11-19). Миграция 062: у `visual_jobs` — `enhance` (JSON:
  исходный файл, работа, из которой он, его кадры в секунду, `size`, `motion`, звук) и `film_id`. `POST
  /v1/visual/improve` {`from_job` | `film`, `size`, `motion`} — `Visual.improve`: сразу отказ, если нужной части нет
  («… не установлено: «Улучшить ролик» → «Скачать»», 422), ничего не выбрано, ролика нет (404), «с дорисовкой» для
  большого ролика, 60 к/с у ролика, где их уже 60; иначе — новая работа (`kind` video, `model_id` enhance, размер ×2
  при увеличении), в очередь вместе с остальными, видеокарта — «Студии», как у видео. `_run_enhance`: модели
  llama-swap сначала выгружаются (программы идут мимо него, RelayVSR берёт 14,5 ГБ), ffmpeg — с первого раза,
  `Enhance.make` (54.3–54.4) кусок за куском, ход — событием `visual.progress` (шаг из 100, как у видео); итог —
  новый MP4 `<месяц>/<работа>.mp4` с обложкой `.jpg` рядом, исходный не тронут; ✕ — программа убита, ничего не
  осталось (`_enhancing`); хаб перезапускался посреди работы — она «не удалась» со словами. Ролик фильма —
  `<месяц>/film-<фильм>-<работа>.mp4`: очистка его не трогает, пока фильм есть (`director.kept`); у фильма — список
  `improved`. Замедленный — без звука (54.3). `clip_type` узнаёт MP4 — файл работы отдаётся как `video/mp4`. Тест
  `tests/test_enhance.py::test_an_improved_video_is_a_job_of_the_studios_queue_beside_its_source` (настоящий хаб,
  настоящий ffmpeg, подставные программы): части нет — 422; ничего не выбрано, нет ролика, нет улучшения — 422/404;
  быстро и 60 к/с — готово, 128×128, 60 к/с, звук, 180 кадров, обложка, исходный тот же, модели выгружены, ход
  25/50/75/100, `/file` — `video/mp4`; ещё раз 60 к/с у него — 422; ✕ посреди работы — отменено, файлов нет; ролик
  фильма замедлен — без звука, 144 кадра, 6 с, имя фильма, в `improved`, очистка его оставляет; работа, которую
  перезапуск хаба застал, — «не удалась» со словами. На прежнем коде падает (нет `/v1/visual/improve`). Английский —
  5 текстов, всего 3308.
- ✓ 54.6 Окно (2026-11-19). «Улучшить…» под роликом «Студии» и под собранным фильмом открывает лист
  (`ImproveSheet.qml`, `app/ui/enhance_view.py` — `Improve` в QML): «Размер» — как есть, ×2 быстро, ×2 с дорисовкой;
  «Движение» — как есть, 60 к/с, медленнее ×2/×4; под выбором — что он делает (с дорисовкой — только до 832 × 480,
  замедленный — без звука, исходный не меняется); части — что каждая делает, есть ли, «Скачать N МБ», ход, «Стоп»,
  корзина; та, что здесь не работает, — со словами хаба, без кнопки. «Улучшить» — только когда выбрано и всё нужное
  здесь, иначе строка говорит, чего не хватает. Работа уходит в очередь «Студии» (`POST /v1/visual/improve`) и идёт
  там как видео: «улучшаю: N%», полоска, ✕; готовая — свой ролик в «Последних»: обложка (`still_of` — у MP4 тоже
  `.jpg`), плеер играет сам MP4, сохраняется только MP4, строка «готово за … — ×2 быстро · 60 к/с». Под фильмом —
  его улучшения строками: что сделано и ход (✕), готовое — «Открыть в «Студии»» (переключает на «Вручную» и
  показывает ролик; не из последних 30 — спрашивает хаб, `GET /v1/visual/jobs/<id>`). События `enhance.*` теперь
  доходят до окна (`app/events.py`: без этого тест «окно подписано на все события» падал с 54.2). Тесты:
  `tests/test_ui.py::test_a_video_is_improved_from_the_studio_and_a_film_by_clicks` (настоящий QML, щелчки, без
  экрана, настоящий ffmpeg для роликов и обложек) — лист, отказ «с дорисовкой» на карте 12 ГБ, «Скачать» и ход
  50%, «Улучшить» с выбранным, очередь «улучшаю: 25%», ✕, готовый ролик с обложкой и строкой, фильм — замедление,
  строка под фильмом, ✕, «готово», «Открыть в «Студии»»;
  `tests/test_enhance.py::test_the_windows_client_improves_a_video_through_the_hub` — клиент окна против настоящего
  хаба: части, «Скачать», «Улучшить», работа, её MP4, «Удалить», отказы словами. На прежнем коде падают (нет
  «Улучшить…», нет методов клиента). Английский — 28 текстов, всего 3336.
- ✓ 54.7 Конец этапа (2026-11-19). Вживую на стенде (хаб 8798, RTX 5080 16 ГБ, карта перед проверкой свободна —
  289 МБ): части поставлены через хаб — архивы и веса, скачанные для замера 54.1, положены жёсткими ссылками туда,
  где хаб ищет свои (файл нужного размера хаб не качает заново), а GitHub хаб спросил по-настоящему (размеры и
  суммы против закреплённых), распаковал, оставил нужное, библиотеки CUDA связал ссылками с `master-1053` — все
  три готовы за 2–4 с; «с дорисовкой» для ролика 1216 × 704 — отказ словами. Ролик LTX 768 × 512, 49 кадров, со
  звуком — «с дорисовкой» и 60 к/с: 25 с, 1536 × 1024, 60 к/с, 122 кадра, звук; карта — до 14,4 ГБ; яркость 36,9 →
  36,7; кадр против обычного увеличения — окна, фонари и края чётче, на месте; промежуточные кадры без двоения.
  Фильм «двое бегут под дождём» (15 с, 640 × 640, без звука, жёстких стыков нет — scdet ниже 10) — быстрое ×2 и
  60 к/с: 238 с, 1280 × 1280, 60 к/с, 908 кадров, назван как файл фильма; карта — до 2,7 ГБ; яркость 102,9 → 103,0;
  контуры и капли дождя чётче. ✕ на замедлении ×4 через 8 с — «отменено» за секунду, программ и рабочей папки нет.
  Весь pytest (без `test_computer.py`) — 1379 тестов, не прошли 2, оба только в рабочей копии
  `.claude/worktrees/…` (`tests/test_paths.py::test_default_is_project_data_folder`,
  `tests/test_search.py::test_search[ripgrep]`), как в конце этапов 50–53. Найдено при прогоне и дополнено:
  `tests/test_ui.py::test_every_switch_in_the_window_follows_a_click` не знал о двух переключателях листа
  «Улучшить ролик» — теперь открывает лист «Студии» и щёлкает их (лист фильма — то же объявление). Переводы — 3336,
  пропусков нет. `DirectorIssues.md` — проблемы 25–27, решённые Р20–Р22, рекомендации Э, Ю, Я. Стенд прибран:
  пробные кадры, пробные копии программ, отвергнутый SeedVR2 и поставленные архивы удалены (≈ 10 ГБ); части
  «Улучшить ролик» стенда и веса RelayVSR (`AFO/models/upscale`) оставлены.

### Этап 55. LoRA и движение камеры

Проверка: LoRA Lightricks для LTX-2.5 в sd.cpp. Работает — поле `lora`, установка LoRA, готовые варианты («Цикл»,
«Замедление»). Камера для 2.5 без PyTorch недоступна — уходит в этап 59.

Разведка и проба (2026-11-20; слово пользователя «начни следующий этап», загрузка LoRA — «Да, загружай»; кода нет).

- sd.cpp `master-1053-5a1ba5d` по исходникам: LoRA — полем запроса `lora: [{path, multiplier}]`, и в `vid_gen` тоже
  (`examples/server/routes_sdcpp.cpp` 471–483, `src/pipeline/video.cpp` 1899); файлы — из `--lora-model-dir` (список
  строится на каждый запрос; `path` — путь внутри папки с `/`, чужой — 400), список — `loras` в
  `/sdcpp/v1/capabilities`; `<lora:…>` в тексте сервер не читает; запрос без `lora` снимает прежние. На Q4_0 режим
  `auto` — `at_runtime`: веса модели не трогаются. Ключи Lightricks (`diffusion_model.transformer_blocks.N.attn1.
  to_q.lora_A.weight`) ложатся на имена LTX без особого кода (`src/name_conversion.cpp` 1603–1711,
  `src/model/adapter/lora.hpp` 232). В `master-1106` то же.
- Официальные LoRA Lightricks, которым не нужен управляющий ролик: камера — Dolly In/Out/Left/Right (327 МБ, ранг 32)
  и Jib Up/Down, Static (2,2 ГБ, ранг 128, с ветвью звука), открытые, сделаны для LTX-2 19B; Cinemagraph — для 2.3 и
  2.5 (201 МБ, закрытые: «Agree and Access» на сайте аккаунтом человека и ключ Hugging Face); Slow-Motion — только 2.5
  (654 МБ, закрытая), нужен вход «скорость» — обычной загрузкой LoRA не работает (по её карточке); Foley — только
  звук. Остальные — IC-LoRA: нужен управляющий ролик, у LTX в `master-1053` его нет. 48 блоков LTX-2, 2.3 и 2.5 одних
  размеров — LoRA одной грузится на другую. Лицензия — та же, что у LTX (бесплатно до $10 млн дохода в год; LoRA —
  «Derivatives»; пункт о конкуренции с продуктами Lightricks — как у самой модели).
- Проба на стенде (RTX 5080 16 ГБ; до начала 1,2 ГБ заняты другими программами): `sd-server` стенда напрямую (порт
  8796) с флагами блока LTX-2.3 distilled-1.1 Q4_0 и `--lora-model-dir`; Dolly-In (sha256 `0da937d5…` — как на сайте)
  в `AFO/models/pictures/loras/Lightricks`. Движок её видит; в каждом задании с ней — `(960 / 960) LoRA tensors have
  been applied`. 768×512, 49 кадров, 8 шагов: без LoRA — 38–41 с, с ней — 50–56 с (первый шаг 15 с вместо 4: LoRA
  грузится на каждое задание); пик памяти тот же, ≈ 15,6 ГБ. Наезд — масштаб середины первого кадра, лучше всего
  совпадающий с последним: описание без слов о камере — без LoRA 1,02, с ней 1,06 и 1,14 (кружка ближе, кадр чистый);
  со словами «The camera slowly dollies in toward the mug…» — без LoRA 1,58, с ней 1,42 и 1,22 (пара одна: второе без
  LoRA не снялось — «Стабилизация»). Вывод: LoRA камеры от LTX-2 на 2.3 работает, но мягко; словами модель наезжает
  и сама, сильнее.
- Цифры пробы. Сила LoRA — 1,0 (как в официальном примере Lightricks для камеры). Ролик 768×512, 49 кадров (2 с),
  8 шагов: движок без LoRA — 37,7 и 41,3 с, с ней — 50,3, 53,3, 55,4 и 55,9 с (по его журналу; по часам скрипта с
  запросами — 40–44 и 54–58 с); первый шаг с LoRA — 15,3–15,6 с вместо 4,2–4,4 с, остальные одинаковы. Пик занятой
  памяти карты (`nvidia-smi` раз в секунду, вместе с ≈ 1,2 ГБ других программ): без LoRA — 15 571 и 15 618 МиБ, с
  ней — 15 555–15 737 МиБ.
- ✓ Этап закрыт 2026-11-20 словом пользователя «Закрыть 55, LoRA не встраиваем»: кода нет, камера — словами в
  описании сцены. LoRA Dolly-In (327 МБ) оставлена на стенде (`AFO/models/pictures/loras/Lightricks`).
- Вернуться к встраиванию, когда есть LoRA, которая на нашей модели даёт то, чего не дают слова, и это показала такая
  же проба (пара роликов с одним seed, наезд или движение по кадрам, в журнале `(N / N) LoRA tensors have been
  applied`): Cinemagraph для 2.3 или 2.5 («Цикл»; закрытая — «Agree and Access» аккаунтом пользователя и его ключ
  Hugging Face, в «Подключениях» AFO для него уже есть место), камера, обученная на 2.3 или 2.5, «Замедление» — когда
  стоит LTX-2.5 и sd.cpp понимает вход «скорость»; и по слову пользователя. Что тогда сделать: `--lora-model-dir` в
  блоке видеомодели (`hub/llama_config.py` `sd_block`, флаги — `hub/model_install.py` `flags_now`); поле `lora` в
  `Video` (`hub/api/visual.py`) и в теле `vid_gen` (`hub/visual.py` `_run_video`) — путь только из `loras` движка;
  LoRA — ставимая часть: репозиторий, файл, размер, sha256, лицензия (как файлы семейств в `hub/model_catalog.json`);
  готовые варианты в «Студии» и в сцене «Режиссёра»; +12–14 с на ролик в оценке времени.

### Сбой первого ролика («Стабилизация», 2026-11-20)

Слово пользователя 2026-11-20: «Сбой чиним»; разведка без кода, модели и карта — только по его слову после
`nvidia-smi`. Разведка — по журналам пробы 55 и исходникам sd.cpp `master-1053-5a1ba5d`, без новых запусков.

- Что падает: в только что запущенном движке — каждое задание без LoRA, не только первое (4 из 4: в первом круге 1,
  во втором 3 подряд — 28, 2 и 4 с); с LoRA — 4 из 4 снято; без LoRA после задания с LoRA — 2 из 2. Модель — LTX-2.3
  22B distilled-1.1 Q4_0 с gemma-3-12b-it-qat Q4_K_XL, 768×512, 49 кадров; движок стенда (cuda12), RTX 5080 16 ГБ.
- План движка при запуске: `CUDA0 free 14985 MiB, budget 14473 MiB`; `DiT params 12127 MiB, compute reserve 2048 MiB
  -> compute CUDA0, params cpu` (так же Conditioner 9286/2048, VAE 1384/1024); `auto-fit: --backend
  "diffusion=CUDA0,te=CUDA0,vae=CUDA0" --params-backend "diffusion=cpu,te=cpu,vae=cpu"`; копии весов на карте — в
  порядке «diffusion > te > vae». Последние слова журнала при сбое: `model manager memory on CUDA0: reported free
  1245.02 MB / total 16275.75 MB, tracked weights 12941.76 MB` → `cannot make enough memory available on CUDA0: need
  1639.89 MB device / 615.89 MB budget, available 1245.02 MB device / 1531.24 MB budget` → `ltxav segment 1/1
  (graph) failed during workspace capacity check` → `sampling failed after 13.47s`.
- Память других программ: до запуска `nvidia-smi` — 1184 и 1155 МиБ; движок при запуске увидел занятыми 1290 МиБ из
  16 275; в миг сбоя свободно 1245–1440 МБ, а весь DiT (12 942 МБ) — на карте. Больше всех держат, по счётчикам
  Windows, рабочий стол (`dwm`), NVIDIA Overlay, Проводник — карта рисует оба монитора; сейчас — 1635 МиБ.
- Почему (по коду и журналу; подтвердит подробный журнал `-v` — строка `using N segments`): перед шагом движок решает,
  считать ли модель целиком или по блокам (у LTX разрез на каждом блоке, `src/model/diffusion/ltxv.hpp` 1692–1718;
  выбор — `src/core/ggml_runner.cpp` 866–886). Веса уже на карте, и выбор сказал «влезет» — целиком (`segment 1/1
  (graph)`); проверка перед самим шагом (`ggml_runner.cpp` 978–1003) насчитала рабочую память шага 616 МБ и запас
  1024 МБ, который движок держит под Windows и CUDA (`src/model_manager.cpp` 1772–1777), — 1640 МБ при 1245–1440
  свободных; веса, нужные шагу целиком, вытеснить нельзя (`model_manager.cpp` 1863–2047), запасного пути «по блокам»
  после этой проверки нет. Повтор — то же состояние, тот же сбой за секунду. Задание с LoRA: её 327 МБ ещё не на
  карте — выбор «не влезет» → по блокам, веса DiT вытесняются по очереди (первый шаг 15 с вместо 4); после него весов
  на карте меньше — следующее без LoRA влезает. При 52.1 и 54.7 карта до начала была занята на 289 МБ — запаса
  хватало.
- Что видит человек: в «Студии» красным «не вышло: движок не снял видео: generate_video returned no results»
  (`hub/visual.py` 415–421, 1461–1462; `app/ui/visual_view.py` 488–489) — о памяти ни слова; «Повторить» даёт то же;
  запасной попытки, как у картинок («не вышло — пробую …»), у видео нет (`tries` — только `asked`, `hub/visual.py`
  1508). В «Режиссёре» сцена «не снята», фильм останавливается: «сцена 1 не снята: движок не снял видео: …»
  (`hub/director.py` 868–870).
- Тест, падающий на прежнем коде: `tests/test_model_install.py::
  test_a_video_models_engine_keeps_room_on_the_card_for_its_own_work` — видеомодель ставится через настоящий хаб на
  стенде `FakeLlamaSwap`, её блок в `config.yaml` должен запускать sd-server с запасом на карте (`--max-vram` с
  отрицательным числом — «оставь свободными N ГиБ», `examples/common/common.cpp` 580–582), блок модели картинок — как
  был. Падает: флага нет.

План (каждый шаг — по слову пользователя):

1. ✓ Вживую на стенде (2026-11-20, слово «Да, загружай»; до начала других программ на карте — 1382 МиБ). Свежий
   движок с `-v`: без LoRA — 2 сбоя подряд (`segment 1/1 (graph)`, свободно 1349 и 1416 МБ при нужных 1640), с LoRA
   — снято, `ltxav using 50 segments`, 54 с; без LoRA после него — снято, тоже 50 частей, 38 с. Причина
   подтверждена. Свежий движок с `--max-vram -2`: план — `budget 12937 MiB` вместо 14473; без LoRA 3 из 3 подряд
   сняты: 65,8 с (первый, с загрузкой кодировщика 13 с и весов — первый шаг 18,6 с), 36,0 с и 59,3 с (шаги 5–8 —
   7–11 с вместо 4: пик карты 15,7 ГБ — память, видно, заняли другие программы, сбоя нет); пик 14,5–15,7 ГБ. 49
   кадров в каждом, кадры движутся (пар), глазами чистые; ролик с seed 7 побайтно тот же, что без запаса. Запас —
   2 ГиБ.
2. ✓ Флаг в блок видеомодели при установке и когда блок пишется снова (2026-11-20): `VIDEO_RESERVE` =
   `--max-vram -2` в `hub/model_install.py`, его добавляет `flags_now` — через неё пишется каждый блок модели
   картинок и видео (установка, «Добавить звук», «Повторить»); флаги, где запас уже назван, не трогаются; у картинок —
   как было. Тест выше проходит; в `test_a_video_model_installed_before_its_family_had_sound_gets_it_added` флаги
   записи — флаги семейства и запас.
3. ✓ Уже поставленные видеомодели (2026-11-20; у пользователя LTX-2.3 стоит): при запуске хаба
   `Installer.keep_room` (`hub/model_install.py`, рядом с `fit_to_build`) — у видеомоделей, поставленных AFO и
   стоящих в конфиге, блок без `--max-vram` получает `VIDEO_RESERVE` в конец строки флагов
   (`llama_config.with_flags`: строка перед `--listen-ip`, как пишет `sd_block`); под замком записи, копия рядом,
   прочие строки как были; не принял llama-swap — копия назад; запас, заданный руками, не трогается; нечего менять —
   файл не пишется. Тест `test_a_video_model_installed_before_gets_room_on_the_card_when_the_hub_starts`: блок как
   его писал прежний код, `Installer.start` — блок как пишет установка теперь, копия — прежний файл; на прежнем коде
   падает (хаб запустился, запаса нет).
4. ✓ Вживую через хаб стенда (2026-11-20, тем же словом): хаб с этим кодом запущен заново — `keep_room` дописал
   `--max-vram -2` в блоки всех четырёх видеомоделей стенда (LTX-2.3 и три Wan2.2): в файле изменились только эти 4
   строки флагов, копия рядом, блоки картинок не тронуты. Других программ на карте — 2050 МиБ. Три ролика «Студии»
   (`/v1/visual/videos`, 768×512, 2 с, без звука) — «готово» с первого раза все три: 72,0 с (первый, с загрузкой
   модели), 36,5 и 37,6 с; пик карты 15,3–15,4 ГБ; 49 кадров, движутся, кадры глазами чистые. Прежний код при
   2050 МиБ чужих не пробовался: сбой воспроизведён и снят запасом при 1,2–1,4 ГБ (шаг 1). Стенд остановлен. Пункт
   «Стабилизации» закрывает только слово пользователя после проверки в окне.
5. ✓ Понятные слова (2026-11-20, слово «Да, делай 5»). Ролик, который движок не снял (`failed`): хаб читает журнал
   модели, что держит llama-swap (`llama_config.kept_log`, выделен из `said`), и если после последнего снятого ролика
   (`generate_video completed`) там нехватка памяти карты (`CARD_SHORT`: «cannot make enough memory available», «out
   of memory», «cudaMalloc failed», «failed to allocate»), задание — «не вышло: не хватило памяти видеокарты —
   закройте программы, которые её занимают, или снимите ролик короче или меньше» (`CARD_WORDS` в `hub/visual.py`, как
   говорит «Улучшить ролик»; те же слова у сцены «Режиссёра»); иначе — слова движка, как было. Тест
   `tests/test_visual.py::test_a_video_the_card_had_no_room_for_says_so` (`FakeDrawSwap` отдаёт `/logs/stream/<id>` —
   строки журнала стенда): нехватка — понятные слова; другой сбой, нехватка до снятого ролика, журнала нет — слова
   движка; на прежнем коде падает. Английский — 1 текст, всего 3337. Тесты Студии, «Режиссёра», конфига, замеров и
   чтения журнала — 131, прошли.

### Этап 56. Движки на PyTorch — основа

Нужно согласие пользователя: +4–6 ГБ на диске на каждый движок. uv и свой Python на движок; установка по требованию с
честным размером; запуск подпроцессом; очередь видеокарты; удаление. Первый движок для проверки основы — MuseTalk.

Разведка (2026-11-20, слово «начни следующий этап»; проба — слово «Да, загружай»). Основа — как у «Улучшить ролик»
(`hub/enhance.py`: часть по кнопке, размер и sha256, место на диске, «Стоп» с продолжением, «Удалить»), запуск — в
задании Windows (`hub/winjob.py`: с программой уходит всё, что она запустила), очередь — `hub/gpu_card.py`. Python
движка должен лежать под `engines_home()`: только так «тишина» карты считает его программой AFO
(`hub/gpu_prefs.py` 506–518), а не игрой. Риски до пробы: MuseTalk ставит PyTorch 2.0.1 + cu118 (README), RTX 5080 —
не ниже 2.7 + cu128; mmcv 2.0.1 ставится через `mim`, готовых сборок под новую PyTorch для Windows не видно.

Проба на стенде (`D:\AFO-stand48\probe56`, отдельно от хаба стенда; карта перед ней — 1317 МиБ чужих, 3 %):

- uv 0.13.9 (`uv-x86_64-pc-windows-msvc.zip`, 15,6 МБ, sha256 из выпуска совпал), Python 3.10.22 — 21 МБ, 2,8 с.
  Следы uv вне своей папки, хотя `UV_CACHE_DIR` и `UV_PYTHON_INSTALL_DIR` заданы: `uv python install` кладёт
  `python3.10.exe` в `%USERPROFILE%\.local\bin` и пишет Python в реестр (`HKCU\Software\Python\Astral\…`) — нужны
  `--no-bin --no-registry`; запущенный из папки с `pyproject.toml` uv берёт её требования — нужны `--no-project` и
  своя рабочая папка. Оба следа пробы убраны (чужие записи 3.15 не тронуты).
- MuseTalk — коммит `2536eaf` (2026-11-19, «update LICENSE and add NOTICE»). Код и модель — MIT, но в новом NOTICE:
  веса обучены на HDTF и закрытом наборе, о коммерческом применении — «communicate with the HDTF owner». Для рекламы
  это не «можно без вопросов», как было записано в плане. Прочее по NOTICE: sd-vae-ft-mse, whisper, face-parsing —
  MIT; DWPose, SyncNet — Apache-2.0; face-alignment — BSD-3.
- Для съёмки нужны: `musetalkV15/unet.pth` 3,40 ГБ, sd-vae 335 МБ, whisper-tiny 151 МБ, DWPose 407 МБ,
  face-parse-bisent 100 МБ — 4,09 ГиБ (ревизии и sha256 из API Hugging Face). SyncNet — только для обучения.
  `download_weights.bat` качает через китайское зеркало (`HF_ENDPOINT=hf-mirror.com`) — AFO качает с
  huggingface.co по ревизии. Из `requirements.txt` для съёмки не нужны TensorFlow, TensorBoard, Gradio (их нет в
  импортах `scripts/inference.py` и `musetalk/`); mmpose нужен только для поиска лица (`preprocessing.py`).
- Окружение (uv, Python 3.10.22): PyTorch 2.8.0 + cu128 (torchvision 0.23.0, torchaudio 2.8.0) — 243 с, видит RTX
  5080 (`(12, 0)`), умножение на карте идёт; библиотеки съёмки — 10 с; mmengine, mmdet 3.1.0 — секунды. mmcv 2.0.1:
  готовой сборки нет, полная собирается только компилятором (MSVC + CUDA) — у человека его нет. Без компилятора
  ставится `mmcv-lite` (`MMCV_WITH_OPS=0`, тот же исходник `mmcv-2.0.1.tar.gz` с PyPI, sha256 `2b9b2c23…`, сборка 6 с;
  имя пакета — `mmcv-lite`, ставится как `mmcv-lite @ <адрес>`). Сборке mmcv и chumpy (нужен mmpose) нужны
  `setuptools`, `wheel`, `pip` в окружении и `--no-build-isolation` — сами они их не объявляют.
- Съёмка — четыре несовместимости с PyTorch 2.8 и mmcv-lite, все обходятся без компилятора и без правки MuseTalk
  (обёртка запуска пробы `shim_run.py`): (1) модель лица DWPose (RTMPose) строится через mmdet, а тот при загрузке
  берёт `mmcv.ops` → `mmcv._ext`, которого в lite нет — заглушка `mmcv._ext` (модуль с `__spec__`, любой вызов —
  ошибка); вызовов за съёмку — ни одного; (2) PyTorch ≥ 2.6 открывает веса безопасно (`weights_only`), а в весах
  DWPose — массивы numpy и журнал обучения mmengine: разрешены только эти типы (`add_safe_globals`: `_reconstruct`,
  `ndarray`, `dtype` и его виды, `scalar`, `HistoryBuffer`), не `weights_only=False`; (3) `resnet18-5c106cde.pth`
  (файл torchvision, sha256 совпал) — в старом формате `.tar`, безопасно не открывается вовсе: открыт один раз
  по-старому после проверки суммы и сохранён в нынешнем (102 тензора, 46,8 МБ); (4) детектор лица S3FD при первой
  съёмке сам качает `s3fd-619a316812.pth` (89,8 МБ) с adrianbulat.com в `TORCH_HOME` — AFO качает его при установке.
  Кэши — в папке движка (`HF_HOME`, `TORCH_HOME`, `MPLCONFIGDIR`), `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`: иначе
  transformers лезет в кэш профиля (`%USERPROFILE%\.cache\huggingface\hub\version.txt` переписан тем же «1» — файл
  был и раньше). Ещё один след: вызов uv без своих переменных создал в кэше uv профиля две папки — убраны.
- Итог на образце MuseTalk (видео 704×1216, 10,7 с, 268 кадров; голос 8 с; fp16), на карте до съёмки 2,1 ГБ чужих:
  ролик 8,00 с, 25 к/с, 200 кадров, со звуком AAC. Холодный запуск — 91,6 с, тёплый — 83,6 с: загрузка моделей
  ≈ 20 с, точки лица — 39 с (все 268 кадров видео, 6,8 к/с), рот — 5 с (25 пачек), вклейка — 11 с (200 кадров).
  Пик карты — 9,6 ГБ, сам движок +7,5 ГБ. Кадры глазами: рот открывается и закрывается по-разному, в исходнике он
  сомкнут; область рта чуть мягче остального лица.
- Диск: окружение 7,64 ГиБ (из них PyTorch с библиотеками CUDA — 6,88), веса 4,18 ГиБ, S3FD 0,08, Python 0,06, uv
  0,03 — ≈ 12 ГиБ на движок, а не 4–6, как записано выше. Кэш uv (7,7 ГиБ) — жёсткие ссылки на те же файлы, места не
  удваивает (на одном диске), после установки его можно стереть.

Вывод: основа на PyTorch для Windows и RTX 5080 — uv, свой Python 3.10, PyTorch 2.8 + cu128 — ставится без
компилятора за ≈ 5 мин и снимает. MuseTalk встаёт только с обёрткой запуска (заглушка mmcv, разрешённые типы,
пересохранённый resnet18, S3FD заранее) — каждое из этого AFO должна держать сама и проверять тестом. Открыт вопрос
лицензии весов MuseTalk для рекламы (NOTICE от 2026-11-19, HDTF). Стенд пробы: `D:\AFO-stand48\probe56` (12 ГиБ) —
оставлен для этапа; скрипты — `scratchpad/live56`.

Решение (2026-11-20, слово «Взять SAM 2.1»): основа этапа строится на SAM 2.1; MuseTalk ждёт решения о лицензии
(DirectorIssues, проблема 29). SAM 2.1 по первоисточникам: код (facebookresearch/sam2, последний коммит `2b90b9f`,
2024-12-16) и веса — Apache-2.0; Python ≥ 3.10, torch ≥ 2.5.1, torchvision ≥ 0.20.1, numpy, tqdm, hydra-core,
iopath, pillow; расширение CUDA `sam2._C` необязательно (`SAM2_BUILD_CUDA=0`) — без него не убираются мелкие дырки
и точки в масках («shouldn't affect the results in most cases», INSTALL.md); сборке нужен torch — значит
`--no-build-isolation`. На Windows авторы советуют WSL — проверяется пробой. Пакета `sam2` от Meta на PyPI нет
(там чужой форк) — код ставится из git по коммиту. Ролик — папка JPEG-кадров (`<номер>.jpg`) или MP4 (через
decord — не берём, кадры даёт ffmpeg AFO). Веса (dl.fbaipublicfiles.com, `092824/`): tiny 156 МБ, small 184 МБ,
base_plus 324 МБ, large 898 МБ; на Hugging Face `facebook/sam2.1-hiera-large` (ревизия `665f8e2`)
`sam2.1_hiera_large.pt` — 898083611 байт, sha256 `2647878d…`.

Шаги:

- 56.1 Проба SAM 2.1 на стенде (по слову, после `nvidia-smi`): своё окружение рядом с MuseTalk, PyTorch — из
  общего кэша uv (жёсткие ссылки, не качается снова); sam2 по коммиту без расширения CUDA; веса large. Маска товара
  по одной точке на сцене фильма стенда («термокружка», 832 px, 10 с) — время, пик карты, маски глазами; сколько
  второе окружение добавляет на диске.
  ✓ Сделано (2026-11-20, слово «Да, загружай»). Окружение `env-sam` — 22 с: код sam2 по коммиту (git, 8 с),
  PyTorch 2.8.0 + cu128 из кэша uv — 2,6 с, без загрузки; `setuptools`, `wheel` в окружении и
  `SAM2_BUILD_CUDA=0 … --no-build-isolation` — сборка 8 с, без компилятора; `torch.cuda.is_available()` — да. Веса
  `sam2.1_hiera_large.pt` с Hugging Face по ревизии — 14 с, sha256 совпал. WSL не нужен: всё в Windows. Ролик —
  фильм стенда (832×480, 25 к/с, 244 кадра, кадры JPEG от ffmpeg AFO), одна точка на кружке на 60-м кадре
  (590, 190), прогон вперёд и назад (`propagate_in_video`, `reverse`), bf16: 47,8 с холодный (сборка модели 6,3,
  кадры в память 17,6, слежение 19,4, запись 2,7), 41,2 с тёплый (1,6 / 5,8 / 29,4 / 2,6 — чужие на карте заняли
  3,3 ГБ и часть её работы). Пик карты +5,6–5,8 ГБ (PyTorch — 4,77 ГиБ). Маски одинаковы в обоих прогонах. Глазами:
  кружка с крышкой на ремешке выделена на всех поворотах, рука не попала; кадры 0–53 до её появления — пусто (так и
  есть), после смены сцены — почти пусто. Диск: `env-sam` 7,01 ГиБ, из них новых байтов 0,01 — PyTorch общая с
  MuseTalk через жёсткие ссылки кэша uv; код sam2 0,19 ГиБ (с историей git — AFO берёт архив коммита), веса 0,84 ГиБ.
  Первая программа на PyTorch — ≈ 7,7 ГиБ (Python и PyTorch) + её код и веса; вторая с той же PyTorch — только код и
  веса (SAM 2.1 — ≈ 1 ГиБ). Новых следов вне стенда нет: окружение делал `uv venv` (без `python install`), кэш uv
  профиля, `.local\bin`, реестр, `%USERPROFILE%\.cache` не тронуты.
- 56.2 Папка движков и uv: uv (sha256 из выпуска) и Python 3.10 под `engines_home()`; каждый вызов uv — со своими
  `UV_CACHE_DIR`, `UV_PYTHON_INSTALL_DIR`, `--no-bin --no-registry --no-project` и своей рабочей папкой; один кэш uv
  на все движки — одна PyTorch на диске; окружение на движок.
- 56.3 Установка движка по требованию: пакеты с точными версиями (PyTorch 2.8.0 + cu128), код по коммиту, веса по
  ревизии и sha256; до «Скачать» — честный размер загрузки и места на диске; проверка места; «Стоп» с продолжением;
  понятные слова при сбое; «Удалить» — окружение и веса, кэш uv — когда не осталось ни одного движка.
  ✓ 56.2–56.3 сделаны (2026-11-20). `hub/torch_engines.py`: папка `<engines>/torch` (под `engines_home()` — Python
  движка для «тишины» карты свой); uv 0.13.9 — архив по адресу выпуска, sha256 закреплён, из него только `uv.exe`;
  Python 3.10.22 — `uv python install … --no-bin --no-registry`; у каждого вызова uv — `UV_CACHE_DIR`,
  `UV_PYTHON_INSTALL_DIR` в этой папке, `UV_NO_CONFIG=1`, `UV_PYTHON_PREFERENCE=only-managed`,
  `UV_PYTHON_DOWNLOADS=manual`, `UV_LINK_MODE=hardlink`, рабочая папка — эта; переменные `UV_*` человека, `VIRTUAL_ENV`,
  `PYTHONPATH` и т. п. не передаются; окружение — `uv venv … --no-project`. PyTorch и torchvision — строкой
  `torch @ <адрес колеса>#sha256=…` (uv проверяет сумму и держит распакованное в кэше по адресу: второй движок на той
  же PyTorch её не качает и места не берёт); прочие библиотеки — по закреплённым версиям (`-c pins.txt`, как в пробе);
  код SAM 2.1 — `sam-2 @ <архив коммита>#sha256=…` (56 МБ; два скачивания — одна сумма) с `--no-build-isolation` и
  `SAM2_BUILD_CUDA=0`; веса — загрузкой AFO по ревизии и sha256 в `<models>/select`; в конце — «проба запуска»
  (`--check`: PyTorch, sam2 и видна ли карта) — без неё «готово» не пишется (`ready.json` с отпечатком закреплённого:
  другое в коде AFO — ставится заново). Каждый процесс — в задании Windows (`winjob.Job`): «Стоп» убивает с ним всё,
  что он запустил. Ход: байты загрузок AFO (uv, веса) — точно, работа uv — по месту, что занял диск. Размер до
  «Скачать» ≈ 4,5 ГБ, на диске ≈ 8,3 ГБ (`disk`; место проверяется по нему); то, что уже есть (uv, Python, PyTorch
  в кэше), не считается. «Удалить» последнего движка убирает всю папку. Не NVIDIA или меньше 8 ГБ — «нужна
  видеокарта NVIDIA от 8 ГБ». В «Улучшить ролик» это часть `select` (`hub/enhance.py`: `on_torch`, `disk`). Тест
  `tests/test_torch_engines.py::test_an_engine_on_pytorch_is_put_in_by_uv_in_afos_folder_and_nothing_of_it_is_left_outside`
  — настоящий хаб, подставные источники файлов и uv (`tests/fake_uv.py` делает настоящее окружение этого Python,
  отказывает без `--no-bin --no-registry`) и скрипт движка (`tests/fake_torch_engine.py`); на прежнем коде части
  `select` нет.
- 56.4 Запуск: подпроцесс в задании Windows (`hub/winjob.py`), кэши и офлайн — в папке движка, свой скрипт запуска
  AFO (вход и выход — файлы), очередь видеокарты (`hub/gpu_card.py`), «Стоп», предел времени, нехватка памяти карты —
  понятные слова; Python движка — программа AFO для «тишины» карты.
  ✓ Сделано (2026-11-20). `torch_engines.run`: Python движка с `-I`, скрипт AFO `hub/torch_scripts/select.py`, рабочая
  папка `<engines>/torch/select/home`; `HF_HOME`, `TORCH_HOME`, `XDG_CACHE_HOME`, `MPLCONFIGDIR` — там же,
  `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `PYTHONNOUSERSITE`; в задании Windows; «CUDA out of memory» — «не хватило
  памяти видеокарты — …». «Улучшить ролик» получил третий вид — «только предмет»: `POST /v1/visual/improve`
  `{"select": {"share", "x", "y"}}` (`share` — где в ролике щёлкнули, `x`, `y` — где в кадре, доли; вне 0…1 — 422);
  `enhance.make(select=)` — первым, на исходном размере: кадры ffmpeg → скрипт (кадр щелчка по номеру — `share` от
  числа кадров) → кадры с тем же именем: предмет как есть, прочее затемнено до 20 % → дальше увеличение и плавность,
  если выбраны; звук ролика остаётся. Работа идёт в очереди «Студии» (видеокарту держит её задание, модели
  llama-swap выгружаются). Скрипт SAM: точка → маска, вперёд и назад от кадра щелчка кусками по 120 кадров (кадры куска
  — на карте; каждый следующий кусок начинается с маски последнего кадра прежнего), JPEG для SAM во временной папке;
  маски не хранятся — SAM даёт те же маски на те же входы (56.1), этап 58 спросит их заново. Тест
  `tests/test_torch_engines.py::test_a_video_keeps_only_the_object_clicked_and_the_engine_runs_in_its_folder_in_a_job`:
  не поставлено, точка вне кадра — отказ; задание — кадр 36 из 72 для `share` 0,5, Python движка, `-I`, его папка;
  новый ролик 64×64, 24 к/с, со звуком, 3 с; ✕ — дочерний процесс движка убит, ничего не осталось; нехватка карты и
  иной сбой — словами. На прежнем коде поля `select` нет — «выберите, что улучшить». Тесты «Студии», «Режиссёра»,
  «Улучшить ролик» и движков — 63, прошли.
- 56.5 Окно: в «Улучшить ролик» — часть «Выделение предмета» (размер, «Скачать», «Стоп», «Удалить»); щелчок по
  предмету на кадре ролика — новый ролик рядом, где виден только предмет (фон затемнён); маски кадров остаются для
  этапа 58.
  ✓ Сделано (2026-11-20). В листе «Улучшить ролик» третий выбор — «Предмет»: «Весь кадр» | «Только предмет». Выбран —
  кадр ролика из хаба (`GET /v1/visual/improve/frame?from_job|film&share` — JPEG, длинная сторона до 960;
  `Visual.frame`: число кадров — `ffmpeg.frame_count`, копией потока без разбора, номер — `round(share × (кадров −
  1))`, как у движка), щелчок по самой картинке (полосы по краям не в счёт) ставит точку, ползунок — другой момент
  ролика: новый кадр, прежняя точка снята (кадр берётся, когда ползунок остановился; поздний ответ прежнего — не
  показывается). «Улучшить» — когда часть стоит и точка есть; задание просит `select: {share, x, y}`; готовый ролик
  подписан «Только предмет». У части на PyTorch под строкой — и размер загрузки, и место на диске («не установлено ·
  4,5 ГБ, на диске ≈ 8,3 ГБ»). Лист выше окна — прокручивается. Без выбора — «Выберите, что сделать с роликом»;
  ответ хаба об отказе в картинке (`_raw`) — его словами. Маски кадров не хранятся (см. 56.4). Тесты:
  `tests/test_ui.py::test_only_the_object_clicked_on_a_frame_is_kept_by_clicks` (настоящий QML, щелчки мышью: кадр
  16:9 в рамке, точка там, где щёлкнули, ползунок, задание с моментом и точкой, подпись готового) и
  `tests/test_enhance.py::test_the_frame_to_click_the_object_on_is_the_one_the_engine_is_given` (настоящий хаб и
  ffmpeg: из 72 кадров `share` 0,66 — кадр 47, 0,68 — 48-й, красный; ролик фильма; отказы). На прежнем коде листа
  «Предмет» и кадра нет.
- 56.6 Конец этапа: живая проверка через хаб стенда; весь pytest; TechDoc, DirectorIssues.
  ✓ Живая проверка (2026-11-20). Хаб стенда — на 8798, код этой ветки (скрипт стенда подставляет её путь и все
  переменные `LOCALCHAT_*`; `HOME` — `D:\AFO-stand48\stand\home`, модели — `D:\AFO-stand48\AFO\models`), карта перед
  проверкой — 3,2 ГБ рабочего стола, игр нет. Веса SAM 2.1 из пробы положены жёсткой ссылкой туда, где хаб их ищет;
  uv, Python, PyTorch и код SAM хаб скачал по-настоящему. «Скачать» до начала — 4,5 ГБ, на диске ≈ 8,8 ГБ; готово
  за 236 с; папка движков — 7,16 ГиБ (кэш uv 7,06, окружение — ссылками на него), с весами — 8,6 ГБ.
  - Фильм «человек в жёлтом дождевике» (10 с, 768 × 512, 208 кадров, со звуком; кадры для щелчка — 0,1–0,5 с на
    кадр): щелчок по плащу на первом кадре — 40 с, карта +4,0 ГБ (пик 7,3 из 16), человек виден на всех кадрах — и
    когда уходит вдаль и становится маленьким, и после стыков сцен; всё прочее темно, звук на месте. Щелчок на
    кадре 0,66 — 39 с, +4,8 ГБ; человек выделен и до этого кадра (назад), и после. Белая машина на ролике «Студии»
    (2 с) вместе с «×2 быстро» и 60 к/с — 44 с: 1536 × 1024, 60 к/с, 122 кадра, звук; машина светлая, человек и
    улица затемнены.
  - ✕ через 12 с — «отменено» без ошибки, процессов движка нет, файлов ролика нет. **Найдено:** в общей папке TEMP
    Windows осталась временная папка движка — 71 кадр JPEG, 4,8 МБ (`TemporaryDirectory` в `select.py` не
    убирается, когда процесс убит). Исправлено: временные файлы uv и движка (TEMP, TMP, TMPDIR) — в папке AFO,
    своя подпапка на каждый запуск (`<engines>/torch/tmp/…`, `<engines>/torch/select/tmp/…`), удаляется после
    запуска, убит он или нет (`torch_engines._started(scratch=)`). После исправления ✕ — в TEMP ничего нового.
  - **Найдено:** веса, уже лежащие целыми, не качались, но считались в размере загрузки — ход стоял на 79 % и
    прыгал к «готово». Исправлено: `torch_engines.size(engine, models)` их не считает, ход идёт до конца. **Найдено:**
    у поставленного движка окно показало бы «установлено · 98 МБ» (что принесло бы «Скачать» сейчас). Исправлено: при
    установке размер на диске измеряется (`measured`: папка движков, файл со ссылками — один раз, и веса) и пишется
    в `ready.json`; окно у поставленной части показывает его — «установлено · 8,6 ГБ». Повторная установка из
    кэша uv — 10 с, 93 МБ (без PyTorch и весов).
  - Следы вне папки AFO (`.local\bin`, `%LOCALAPPDATA%\uv`, `%APPDATA%\uv`, `.cache`, реестр `HKCU\Software\
    Python`) — до и после проверки одинаковы.
  Тесты исправлений: `tests/test_torch_engines.py` — каждый вызов uv и движка получает свою временную папку под
  папкой движков, после вызова (и после ✕) её нет; повторная установка с целыми весами — их не качает и не
  считает; у поставленной части размер на диске — измеренный; `tests/test_ui.py::test_only_the_object_clicked_
  on_a_frame_is_kept_by_clicks` — «установлено · 8,2 ГБ» по размеру на диске. На прежнем коде падают.
  ✓ Весь pytest (без `test_computer.py`, 2026-11-20) — 1401 тест, не прошли 3: два только в рабочей копии
  `.claude/worktrees/…` (`tests/test_paths.py::test_default_is_project_data_folder`,
  `tests/test_search.py::test_search[ripgrep]`), как в конце этапов 50–54; третий —
  `tests/test_together.py::test_unload_stops_tuning_and_it_waits_while_the_card_is_the_persons` (ждёт 20 с, пока
  замер вернётся после «тишины» карты) — отдельно и всем своим файлом проходит, этап его кода не трогал: время под
  нагрузкой полного прогона. Переводы — 3356, пропусков нет. `DirectorIssues.md` — абзац этапа, проблема 30, решённые
  Р23–Р24, рекомендации А2–В2. На стенде оставлены: движок «Выделение предмета» (`D:\AFO-stand48\stand\home\engines\
  torch`, 7,2 ГиБ), веса — жёсткой ссылкой на файл пробы, пробные окружения `D:\AFO-stand48\probe56` (MuseTalk и
  SAM, для этапа 57).

### Этапы 57–60. Движки на PyTorch — по одному

После этапа 56, каждый — по слову пользователя.

- 57. Губы под голос — MuseTalk 1.5 (ниже — свой раздел).
- 58. Замена предмета и фона, дорисовка краёв — SAM 2.1 и Wan2.1-VACE-1.3B (ниже — свой раздел).
- 59. Видео по видео и камера — ltx-pipelines с IC-LoRA (или Wan VACE); прежний этап 49.
- 60. Продление с движением и бесшовный цикл — когда появится у движка.

Решение пользователя (2026-11-21) о моделях с некоммерческой лицензией: брать можно, но перед скачиванием — окно
предупреждения: лицензия запрещает коммерческое использование, модель — только для проб и для себя, ответственность
за использование — на человеке; кнопки «Понимаю, скачать» и «Отмена». Касается всех таких моделей AFO, не только
MuseTalk. Модели, от которых план 2026-11-18 отказался из-за лицензии (MMAudio, CodeFormer, GFPGAN, 4x-UltraSharp), —
теперь тоже можно, с тем же предупреждением, каждую своим шагом и по слову пользователя. Порядок: сначала
предупреждение (этап 62), потом этап 57 (MuseTalk — с ним).

### Этап 57. Губы под голос

Разведка (2026-11-21, слово пользователя «Да, начинай 57»; без кода, без загрузок, карта не тронута).

- Что уже известно — проба этапа 56 (выше): MuseTalk 1.5 на RTX 5080 снимает под PyTorch 2.8 + cu128 без
  компилятора, но только с обёрткой запуска — заглушка `mmcv._ext`, разрешённые типы весов (`add_safe_globals`),
  пересохранённый `resnet18-5c106cde.pth`, S3FD заранее; `mmcv-lite` из исходника (`MMCV_WITH_OPS=0`), mmcv и chumpy —
  с `setuptools`, `wheel`, `pip` в окружении и `--no-build-isolation`. Голос 8 с — 84–92 с работы (загрузка ≈ 20,
  точки лица — 39 с на 268 кадров видео, рот — 5, вклейка — 11), карта +7,5 ГБ (пик 9,6). Диск: веса 4,18 ГиБ, S3FD
  0,08; окружение 7,64 ГиБ, из них PyTorch с CUDA — 6,88: она общая в кэше uv с «Выделением предмета» и «Заменой и
  дорисовкой» (56.1, 58), так что при уже стоящей части новых ≈ 5 ГБ, без неё — ≈ 12 ГБ. Стенд пробы оставлен:
  `D:\AFO-stand48\probe56` (`musetalk` — код по коммиту `2536eaf`, `hf` — веса, `env`, `torch` — S3FD и resnet18);
  обёртка пробы — `shim_run.py` в папке другого сеанса (`…\Temp\claude\…\23cec9d3-…\scratchpad\live56`).
- Куда встаёт в коде. Движок — `torch_engines.ENGINES` (код архивом по коммиту, `pins`, `build`, `weights` по
  ревизии и sha256; часть «Улучшить ролик» — `enhance.PARTS` через `torch_engines.part`); у MuseTalk есть файлы не с
  Hugging Face (S3FD с adrianbulat.com, resnet18 с download.pytorch.org) и сборка двух пакетов из исходника — этого в
  `install` пока нет. Работа — шаг `enhance.make` (сейчас `draw` → `select` → увеличение → плавность; кадры от
  ffmpeg AFO, кадры обратно, звук — `video.from_frames(sound=)`). Лицензия: `commercial: False` у движка — окно
  этапа 62 само спросит при «Скачать».
- Откуда голос. Диктор фильма (`director._added_sound`, `sound.speak`) — голос за кадром, ставится в начало сцены.
  Ролик «Студии» со звуком (LTX) может нести речь сам. Свой файл человека — как файл музыки фильма
  (`director._keep_music`: путь от окна, хаб копирует в `data/media`).
- Риски. В кадре одно лицо: MuseTalk берёт первое найденное, кадры без лица оставляет как есть. Голос длиннее ролика:
  MuseTalk гоняет видео туда-обратно — AFO держит длину ролика, лишний голос обрезает и говорит об этом. Рот мягче
  остального лица (проба). Карта: пик +7,5 ГБ — порог части (`card_gib`) уточнить замером. Заглушка `mmcv._ext` не
  должна молча скрывать вызов — любой вызов падает словами, тест.

Предложение (шаги — по слову пользователя на план):

- 57.1 Движок «Губы под голос» — `torch_engines.ENGINES["lips"]`: код MuseTalk по коммиту `2536eaf`, библиотеки
  закреплёнными версиями (из `uv pip freeze` пробы), `mmcv-lite` и chumpy — сборкой без компилятора, веса — 5 файлов с
  Hugging Face по ревизии и sha256 (4,09 ГиБ), S3FD и resnet18 — по адресу и sha256 (resnet18 пересохраняется Python
  движка при установке), «проба запуска» `--check`; `commercial: False`. В «Улучшить ролик» — часть `lips`. Тест —
  настоящий хаб, подставные uv и источники файлов (как `tests/test_torch_engines.py`): ставится, вне своей папки
  ничего; без согласия — 409.
  ✓ Сделано (2026-11-21). `torch_engines.ENGINES["lips"]`: лицензия «MuseTalk (HDTF)» (сначала было «HDTF (веса MuseTalk)» — русские слова вне перевода, тест каталога, 57.5), `commercial: False` —
  без «Понимаю, скачать» 409 (62); карта NVIDIA от 10 ГБ. Код — архив коммита `2536eaf` (16 МБ, sha256 закреплён),
  не пакет: AFO качает его сама и распаковывает в `<engines>/torch/lips/code` без верхней папки архива
  (`torch_engines._unpack`, метка `.afo-sha256` — распакованный раньше не качается снова). Свои закрепления поверх
  PyTorch (`pins_of`: numpy 1.23.5, setuptools 69.5.1 — у прочих движков список прежний, поставленные не
  переставляются); вместе с PyTorch ставятся ещё numpy и pip (`tools_of`) — их берут сборки mmcv и chumpy без
  изоляции; `mmcv-lite` — из исходника PyPI по адресу и sha256 (`sources`), `MMCV_WITH_OPS=0`. Веса — 10 файлов с
  Hugging Face по ревизиям и sha256 (у мелких файлов — суммы, посчитанные по файлам пробы 56) в `<models>/lips`, как
  их ждёт папка `models` MuseTalk; S3FD — с сайта автора по адресу и sha256 (`url`). Библиотек ≈ 260 МБ
  (`libraries`). «Проба запуска» получает `--code` и `--models` (`check_args`). Скрипт
  `hub/torch_scripts/lips.py` (свой, не `inference.py` MuseTalk): `--check` — заглушка `mmcv._ext` (вызов —
  ошибка словами), разрешённые типы весов DWPose, модули MuseTalk, resnet18 — сумма проверена, пересохранён в
  папке движка; работа — см. 57.2. Тест `tests/test_torch_engines.py::test_the_lips_engine_is_asked_first_and_put_
  in_with_its_own_pins_its_code_unpacked` (настоящий хаб, подставные uv и источники): без согласия — 409, ничего не
  скачано; с ним — закрепления, mmcv-lite по адресу, `MMCV_WITH_OPS=0`, код распакован, веса на местах, проба с
  папками; повторная установка ничего не качает; «Удалить» — ничего не осталось; закрепления SAM — прежние. На
  прежнем коде части `lips` нет.
- 57.2 Хаб: свой скрипт `hub/torch_scripts/lips.py` (не `inference.py` MuseTalk): обёртка из пробы, кадры и голос
  (16 кГц) — от ffmpeg AFO, fp16, кадры с теми же именами; `enhance.make(lips=)` — первым шагом, дальше можно
  увеличение и плавность; не вместе с «Предметом»; звук нового ролика — голос. `POST /v1/visual/improve`
  `{"lips": {"voice": "clip" | "file", "path"}}`. Тест — настоящий хаб и ffmpeg, подставной скрипт движка (как
  `tests/fake_torch_engine.py`): длина ролика, голос длиннее — обрезан и сказано, ✕, сбой — словами.
  ✓ Сделано (2026-11-21). `POST /v1/visual/improve` `{"lips": {"voice": "clip" | "file", "path"}}`
  (`enhance.lips_of`): `clip` — звук самого ролика (ролик без звука — «в ролике нет звука — выберите файл с
  голосом»), `file` — файл человека (wav, mp3, m4a, aac, flac, ogg, opus; до 200 МБ), хаб копирует его к заданию
  (`<месяц>/voice-<задание>.<расш.>`) и стирает по концу задания, каким бы он ни был; голос длиннее или короче ролика
  больше чем на 0,1 с — ответ несёт `note` («голос длиннее ролика на N с — его конец не войдёт» / «короче … — дальше
  ролик без звука, губы как были»; `ffmpeg.seconds_long`). Не вместе с «Предметом» и не с замедлением — 422 словами.
  `enhance.make(lips=)` — первым шагом, на исходном размере (`_lips`): голос для движка — WAV 16 кГц, один канал,
  ровно длиной ролика (`ffmpeg.voice_track`: тишиной добит или обрезан), движок — `torch_engines.lips_args`
  (папки кода и весов, кадры, голос, кадров в секунду); вернулось меньше кадров — словами; лица ни на одном кадре
  (`faces` 0 в последней строке JSON скрипта) — «на кадрах ролика не найдено лицо — губы подставить некуда». Звук
  нового ролика — свой ролика или голос файла (48 кГц, два канала, той же длины); дальше можно увеличение и 60 к/с.
  `lips.py` (работа): лицо каждого кадра — как `get_landmark_and_bbox` MuseTalk 1.5 (точки DWPose, иначе рамка
  S3FD), кадры без лица и после конца голоса — как были (у `inference.py` такие кадры выпадают и сдвигают
  остальные), fp16, по 8 кадров. Тест `tests/test_torch_engines.py::test_the_mouth_is_made_to_say_the_videos_sound_
  or_a_file_and_the_engine_hears_it_as_long_as_the_video` (настоящий хаб и ffmpeg, подставной движок): голос
  движка 16 кГц, моно, 3,0 с у ролика 3 с; файл 1 с — добит, `note`, копия стёрта; файл 5 с — обрезан; без лица —
  словами; отказы. На прежнем коде поля `lips` нет — 422.
- 57.3 Окно: в «Улучшить ролик» строка «Губы» — «Как есть» | «Под звук ролика» | «Под файл…» (выбор файла: wav, mp3,
  m4a, flac); под ней — сколько минут займёт; часть «Губы под голос» — размер, «Скачать» (с окном этапа 62), «Стоп»,
  «Удалить». Тест — настоящий QML, щелчки.
  ✓ Сделано (2026-11-21). В листе «Улучшить ролик» после «Движения» — строка «Губы»: «Как есть» | «Под звук
  ролика» | «Под файл…» (`EnhanceView.setLips`, `chooseVoice`; выбор файла — системное окно `FileDialog`, звук:
  mp3, wav, m4a, aac, flac, ogg, opus); выбранный файл — «Голос: <имя>» и «Другой файл…». Одно за раз: «Губы»
  снимают «Предмет» и «Формат» и наоборот; замедление снимает «Губы» (ролик без звука). Под строкой — что будет
  («Рот человека в кадре задвигается под голос…», «Нужно одно лицо в кадре…») и «Около N мин.» (по пробе 56: ≈ 20 с
  загрузка и ≈ 0,25 с на кадр; `lips_minutes`). Нет звука у ролика «Студии» — «В ролике нет звука — выберите файл с
  голосом», «Улучшить» недоступно. Часть «Губы под голос» — в «Что для этого нужно», её «Скачать» спрашивает окном
  этапа 62. Задание просит `lips: {voice: clip}` или `{voice: file, path}`; `note` хаба — в «Улучшаю…».
  Готовый ролик подписан «Губы под голос». Тест `tests/test_ui.py::test_the_mouth_is_made_to_say_the_videos_sound_
  or_a_file_chosen_by_clicks` (настоящий QML, щелчки мышью; ответ системного окна выбора файла — вызовом): часть
  нужна, «Скачать» — вопрос о лицензии, «Понимаю, скачать» — с согласием; задание со звуком ролика; файл — его имя,
  задание с путём, слова хаба о длине; «Только предмет» и «Медленнее ×2» снимают «Губы»; ролик без звука. На прежнем
  коде строки «Губы» нет.
- 57.4 «Режиссёр» (слово пользователя 2026-11-21 «И в „Режиссёре“»): у сцены — «говорит в кадре»; при сборке
  фильма с диктором реплика такой сцены (`say`, тот же голос диктора) подкладывается под губы человека этой сцены —
  ролик сцены идёт через MuseTalk до склейки, реплика начинается с началом сцены. Нет части «Губы под голос» — отказ
  до начала словами. Тест — настоящий хаб и ffmpeg, подставной движок: какая сцена прошла через губы, с какой
  репликой; окно — переключатель в карточке сцены щелчком.
  ✓ Сделано (2026-11-21). Сцена — `speaks` (миграция 065; `PUT /v1/films/<id>/scenes/<n>` {speaks}); смена — забыт
  только склеенный файл, клип остаётся. При сборке (`Director._join`) сначала куски звука (реплики встали по местам),
  потом губы, потом склейка: ролик говорящей сцены — задание «Студии» (`Visual.improve` с `lips: {voice: file, own}`,
  в очереди с остальными — карта у «Студии», модели llama-swap выгружены), голос — реплика диктора с того места, где
  её говорит фильм (`ffmpeg.voice_track(at=…)`, тишина до и после, длиной в сцену); его звук — свой (`own`), реплика
  вмешивается в фильм один раз, как у остальных сцен. Готовый ролик — у сцены (`lips`: {job, key}); тот же клип и та
  же реплика — берётся снова, без MuseTalk; уборка старых картинок его не трогает (`kept`). Отказ до начала словами:
  у фильма нет диктора, у сцены нет реплики, части «Губы под голос» нет. «Стоп» — задание остановлено, программа
  убита. Окно: в листе сцены — «Говорит в кадре» под репликой (подпись реплики — «Реплика: что говорит человек в
  кадре»), у карточки — «· говорит в кадре», при сборке — «делаю звук, губы под голос и склеиваю ролик…». По пути
  (на 57.3): «Под файл…» с уже выбранным файлом берёт его снова без окна выбора (`EnhanceView.hasVoice`) — окно
  выбора оставалось открытым и закрывало щелчки `test_every_switch_in_the_window_follows_a_click`. Тесты:
  `tests/test_sound.py::test_a_scene_that_speaks_has_its_narrators_line_said_by_the_person_in_its_frame` (настоящий
  хаб и ffmpeg, подставной MuseTalk и подставной audio.cpp — настоящие процессы): губы — только у третьей сцены,
  движок услышал реплику с 0,15 с, 16 кГц, длиной в сцену; склеен ролик с губами, его звук — свой (нет), реплика в
  фильме одна; вторая сборка — без MuseTalk; другая реплика — заново; «Стоп» убивает движок и его ребёнка; три
  отказа. `tests/test_ui.py::test_the_directors_film_gets_a_narrator_music_and_the_parts_of_sound_by_clicks` —
  переключатель щелчком, «Сохранить» шлёт `{speaks: true}`, карточка говорит, лист открыт снова — включён.
- 57.5 Конец этапа: живая проверка через хаб стенда (после `nvidia-smi`; веса и S3FD — жёсткими ссылками из пробы,
  PyTorch — из кэша uv стенда; качаются только библиотеки MuseTalk — по слову «да, загружай»): лицо из образца
  MuseTalk и голос диктора AFO — время, карта, кадры глазами, ✕; весь pytest; TechDoc; DirectorIssues (проблема 29
  закрывается).
  ✓ Этап закрыт (2026-11-21) без живой проверки: на вопрос о загрузке библиотек MuseTalk (≈ 260 МБ) пользователь
  ответил «Нет продолжи следующий этап». На стенде к ней готово: веса MuseTalk и S3FD — жёсткими ссылками из пробы в
  `D:\AFO-stand48\AFO\models\lips` (sha256 сверены), код — распакован в `…\stand\home\engines\torch\lips\code`
  (`.afo-sha256` как у хаба; скрипт — `live57\link57.py` в папке сеанса). Весь pytest — 1426 тестов: прошли 1420, не
  прошли 6. Два — только в рабочей копии, как в прежних этапах (`test_paths.py::test_default_is_project_data_folder`,
  `test_search.py::test_search[ripgrep]`); три — `tests/test_snapshot.py`: Edge на этом компьютере сейчас не отдаёт
  снимок вовремя, кода этапа не касается — в «Стабилизацию»; шестой — `test_i18n.py::test_the_translated_files_have_
  no_russian_text_left_unmarked`: лицензия движка была «HDTF (веса MuseTalk)» — русские слова вне перевода; теперь
  «MuseTalk (HDTF)» (отпечаток движка её не держит — поставленная часть не качается заново), тест и тесты губ
  проходят. До прогона (57.4) найдено и исправлено: «Под файл…» каждый раз открывал окно выбора файла — оно закрывало
  щелчки `test_every_switch_in_the_window_follows_a_click`. DirectorIssues: Р28, Р29 (вопрос лицензии решён),
  проблемы 37–39, рекомендации З2 и И2.

Не входит: несколько лиц в кадре.

### Этап 58. Замена предмета и фона, дорисовка краёв

Разведка (2026-11-20, слово пользователя «Начни этап 58»; без кода, без загрузок, карта не тронута).

Что есть в коде:

- «Улучшить ролик» — `Enhance.make` (`hub/enhance.py` 574–630): кадры ffmpeg → `_select` (SAM) → `_enlarge` →
  `_smooth` → `ffmpeg.from_frames` со звуком ролика; `shots`/`pieces` режут по стыкам планов (`ffmpeg.cuts`). Идёт
  заданием очереди «Студии» (`Visual._run_enhance`, `hub/visual.py` 1573–1622): модели llama-swap выгружаются, карту
  держит задание `STUDIO`, работа одна за раз (`Visual._work`). Что улучшать — JSON `visual_jobs.enhance` (миграция
  062): новые поля ложатся туда без миграции. Проверка запроса — `Visual.improve` (820–893) и `Improve`/`Subject`
  (`hub/api/visual.py` 107–123); кадр для щелчка — `Visual.frame` (895–920).
- Движки на PyTorch — `hub/torch_engines.py`: одна папка `<engines>/torch`, один uv, один Python 3.10.22, одна PyTorch
  2.8.0 + cu128 (`TORCH`, `TORCH_PINS`); у движка обязателен `code` (архив кода, `install` 381–386), веса лежат в
  `<models>/<движок>/<имя файла без папок>` (`weight_file` 135). SAM (`hub/torch_scripts/select.py`) отдаёт кадры
  «предмет как есть, прочее затемнено» (`DIM`), маски не хранит.
- Окно: `app/ui/enhance_view.py` (`SUBJECTS` — «Весь кадр», «Только предмет»; кадр, точка, ползунок),
  `app/ui/qml/ImproveSheet.qml` (строка «Предмет», 86–166).

Первоисточники (2026-11-20):

- Wan2.1-VACE-1.3B — `Wan-AI/Wan2.1-VACE-1.3B` (ревизия `574e6a7`) и он же для diffusers —
  `Wan-AI/Wan2.1-VACE-1.3B-diffusers` (ревизия `ec4d2cb`): Apache-2.0, открыт без «Agree». 19,04 ГБ: модель 7,15 ГБ
  (fp32), текст-кодировщик umT5-xxl 11,36 ГБ (bf16, три файла), VAE 0,51 ГБ. Только 480p (≈ 81 × 480 × 832; 81 кадр —
  5 с при 16 к/с); стороны кратны 16, кадров — 4k+1. По карточке: T2V-1.3B — 8,19 ГБ видеопамяти с выгрузкой и umT5 на
  процессоре; 5 с 480p на RTX 4090 ≈ 4 мин (50 шагов).
- Свой код Wan (`Wan-Video/Wan2.1`, `9737cba`) зовёт `flash_attention` прямо (`wan/modules/model.py` 149–222), а она
  требует пакет flash_attn (`wan/modules/attention.py` 112) — на Windows только сборкой компилятором. Не берём.
- diffusers `WanVACEPipeline` (`src/diffusers/pipelines/wan/pipeline_wan_vace.py`): `video`, `mask` (белое — рисовать,
  чёрное — оставить, 733–737), `reference_images` (образец), `conditioning_scale`; внимание — своё у PyTorch (SDPA),
  flash_attn не нужен. diffusers 0.42–0.43, transformers ≥ 5.21, accelerate 1.16 требуют Python ≥ 3.11; последние для
  3.10 — diffusers 0.41.0 (2026-10-06, `torch>=2.6`), transformers 5.20.2, accelerate 1.15.0. Основа этапа 56 годится:
  второй PyTorch не нужно.
- stable-diffusion.cpp: VACE есть, но маска зашита единицей — `sd::full<float>(…, 1.0f)` (`src/pipeline/video.cpp`
  1078 в `master-1053`, 1079 в новейшей `master-1106`): только управляющий ролик на весь кадр, замены области нет. Без
  PyTorch этап не сделать, пока sd.cpp не примет маску.

Как будет работать (предложение): в строке «Предмет» — ещё «Заменить предмет» (щелчок по предмету и слова «на что») и
«Заменить фон» (щелчок по тому, что оставить, и слова «какой фон»); строка «Формат» — дорисовка краёв (как есть, 9:16,
1:1, 16:9). Ход: SAM даёт маски (новый выход `select.py`; для фона — обратная, чуть расширенная) → VACE (движок
`replace`, скрипт `hub/torch_scripts/replace.py`) → в исходные кадры вклеивается только перерисованная область с
мягким краем, остальное — исходные пиксели → увеличение и плавность, как сейчас; звук ролика остаётся. Длинный
ролик — по планам и внутри плана окнами по 81 кадру; окно начинается с последних кадров прежнего как «оставить», чтобы
новый предмет не менялся на стыке (проверить пробой). Ролики LTX 768 × 512 и фильмы 832 × 480 идут без уменьшения;
больше 480p — уменьшаются для VACE, перерисованное увеличивается обратно. Фото товара «Режиссёра» — образец для
«заменить на этот» (проверить пробой).

Риски:

- Две части на PyTorch: две «Скачать» сразу — оба `install` пишут один `uv.part` и архив uv, ставят Python, пишут
  `torch.json`; «Удалить» одной во время установки другой не видит её окружения и стирает всю папку с кэшем uv
  (`remove` 407–416). Нужен замок на общее.
- `weight_file` теряет папки: у VACE `config.json` и `diffusion_pytorch_model…` есть в нескольких папках — нужен путь
  внутри репозитория (у SAM путь без папок — его файл не сдвинется). `install` требует `code` — у VACE его нет.
- Карта: umT5 bf16 (11,4 ГБ) рядом с моделью на 16 ГБ не поместится при 1,2–2 ГБ чужих — текст считать на процессоре
  (ОЗУ 63 ГБ) и выгружать. SAM и VACE — разные процессы подряд, карту держит задание «Студии».
- Время: при ≈ 4 мин на 81 кадр фильм 10 с (250 кадров, 4 окна) — 15–20 мин; окно говорит заранее (рекомендация Г
  DirectorIssues). Меньше шагов — по качеству пробы.
- Диск: ≈ 19 ГБ весов и ≈ 0,1 ГБ библиотек (PyTorch уже стоит); на D: свободно 125 ГБ.

Шаги (предложение; каждый — 2–3 файла и тест, падающий на прежнем коде):

- 58.1 ✓ Проба на стенде (по слову «Да, загружай», после `nvidia-smi`): окружение рядом с SAM (PyTorch из кэша uv),
  diffusers 0.41.0, веса по ревизии; фильм стенда — замена кружки по маске SAM, замена фона, дорисовка до 9:16; время
  окна, пик карты, umT5 на процессоре, стык окон, образец-фото, кадры глазами; можно ли umT5 взять меньше (Q4 у AFO
  уже есть для Wan2.2). Итоги — ниже, «Проба 58.1».
- 58.2 Второй движок в `torch_engines`: замок на общее, веса с путями, код необязателен; часть «Замена» в
  `enhance.PARTS`.
  ✓ Сделано (2026-11-21). `torch_engines.ENGINES["replace"]` — «Замена и дорисовка»: архива кода нет (`code` None),
  сверх PyTorch этапа 56 — diffusers 0.41.0, transformers 5.20.2, accelerate 1.15.0, ftfy 6.3.1, gguf 0.19.0 и их
  зависимости по закреплённым версиям (`uv pip freeze` пробы); 12 файлов `Wan-AI/Wan2.1-VACE-1.3B-diffusers` по
  ревизии и sha256 — в `<models>/replace/Wan2.1-VACE-1.3B/<путь в репозитории>` (`weight_file` держит папки: у VACE
  `config.json` есть в нескольких); umT5 Q4_K_M (GGUF city96) — если AFO уже держит его для Wan2.2 (`near`: тот же
  файл того же размера под `<models>/pictures`), его sha256 сверяется и он кладётся жёсткой ссылкой, не качается.
  «Скачать»: 7,7 ГБ, когда GGUF есть, 11,3 — когда нет (и 3,5 ГБ PyTorch, если ни одного движка на PyTorch ещё нет).
  Две «Скачать» сразу — общее (uv, Python, PyTorch, `torch.json`) ставится по одной (`_SHARED`); «Удалить» одного
  движка, пока ставится другой, общую папку не трогает (`_PUTTING`, `_GUARD`); «Удалить» — окружение и
  `<models>/replace` (связанный GGUF — только ссылка, файл Wan2.2 остаётся). В «Улучшить ролик» — часть `replace`.
  Тест `tests/test_replace.py::test_the_replace_engine_is_put_in_beside_another_and_takes_what_afo_has` (настоящий
  хаб, подставные uv и источники файлов): ссылка вместо загрузки, две установки сразу, удаление во время чужой
  установки, SAM этапа 56 остаётся «установлено». На прежнем коде части `replace` нет.
- 58.3 Маски SAM и скрипт VACE: окна по 81 кадру, стык, вклейка области.
  ✓ Сделано (2026-11-21). `select.py --masks` — маски (белое — предмет) вместо затемнённых кадров. Новый скрипт
  `hub/torch_scripts/replace.py`: `--check` (PyTorch, diffusers, видна ли карта); `--draw <план>` — модель bf16, VAE
  fp32, текст umT5 из GGUF на процессоре один раз на все окна, потом выгружен; окна моментов `[first, end, keep]` —
  первые `keep` кадров окна — нарисованные прежним (чёрная маска), окно, где предмета нет, — кадры как есть; ход —
  файл «сделано шагов / всего» (`callback_on_step_end`); `--compose <план>` — в каждый исходный кадр вклеивается
  только нарисованное (предмет — его маска, расширенная на 9 точек; фон — всё, кроме предмета; края — исходник
  посередине нового кадра), край мягкий.
- 58.4 `enhance.make` и `POST /v1/visual/improve`: замена (что, где щёлкнули, слова), формат; отказы словами.
  ✓ Сделано (2026-11-21). `enhance.make(draw=)` — первым, на исходном размере (`_draw`): маски SAM от кадра щелчка →
  по планам (через стык не рисуется) моменты, которые рисует VACE: «Тщательнее» — каждый кадр, 25 шагов; «Быстрее» —
  20 шагов и, у ролика 24 к/с, 16 моментов в секунду (`stride` 3/2; у 32 к/с — 2; прочие — каждый кадр): нецелые
  моменты — полукадры RIFE (`-n` вдвое, маска полукадра — обе соседние вместе) → окна по 81 моменту, следующее
  начинается с 9 последних прежнего (`windows_of`) → `replace.py --draw` (предел — 1200 с + окна × шаги × 40 с) →
  обратно RIFE (`-n` моменты × 3: исходный кадр j — кадр 2j) → `--compose`. Размер: до 480p со сторонами по 16 —
  как есть (768 × 512, 832 × 480), больше — уменьшается до площади 832 × 480. «Формат» (`canvas_of`): исходник своего
  размера посередине, новый кадр — пропорций формата (VACE рисует 480 × 832, 624 × 624 или 832 × 480). Ход окну:
  маски — 5 %, рисование — до 90 % по шагам, вклейка — 100 %. `POST /v1/visual/improve` `{"draw": {"kind":
  "object"|"background"|"edges", "words", "fast", "share", "x", "y" | "canvas"}}`; отказы: «напишите, на что
  заменить», «ролик уже в формате 9:16», «нет такого улучшения» (вместе с `select`); нужные части — «Замена и
  дорисовка», «Выделение предмета» (не для краёв), «Плавность», когда «Быстрее» рисует 16 к/с. Тесты
  `tests/test_replace.py`: `test_what_vace_draws_is_planned_in_windows_that_keep_the_seam` (моменты, окна, размеры,
  холст), `test_an_object_is_drawn_anew_shot_by_shot_and_faster_at_16_a_second` (настоящий хаб и ffmpeg, предмет
  «Быстрее» и фон «Тщательнее» через API: планы по стыку, полукадры, кадры, звук),
  `test_the_edges_are_drawn_to_another_format_and_a_stop_leaves_nothing` (9:16, отказы, ✕ — ни процессов, ни
  папок). На прежнем коде поля `draw` нет.
- 58.5 Окно: «Заменить предмет», «Заменить фон», поле «на что», «Формат», время заранее.
  ✓ Сделано (2026-11-21). «Предмет» — «Весь кадр» | «Только предмет» | «Заменить предмет» | «Заменить фон» (кадр и
  щелчок — как у «Только предмет»; для фона — щёлкнуть то, что оставить); «Формат» — «Как есть» | 9:16 | 1:1 | 16:9,
  только для всего кадра: рисуется одно за раз; поле «на что» (у краёв можно пусто — тогда слова самого ролика);
  «Скорость» — «Быстрее» | «Тщательнее», выбор человека (по слову «добавь переключатель, чтобы пользователь сам мог
  выбрать»), под ним — минуты этого ролика для каждой (7,1 и 8,7 мин на окно, пробы 58.1) и что каждая делает. Нужные
  части — строками, как у прочих. Готовый ролик подписан «Замена предмета», «Замена фона», «Формат 9:16». Тест
  `tests/test_ui.py::test_only_the_object_clicked_on_a_frame_is_kept_by_clicks` (настоящий QML, щелчки и буквы):
  формат 9:16 → поле и скорость видны, минуты, часть «не установлено», «Тщательнее» в задании; «Заменить предмет» —
  формат скрыт, без слов «Улучшить» не нажать, задание со щелчком и словами. На прежнем коде этих строк нет.
- 58.6 Конец этапа: живая проверка через хаб стенда, весь pytest, TechDoc, DirectorIssues.
  ✓ Живая проверка (2026-11-21). Хаб стенда — на 8798, код этой ветки, все переменные `LOCALCHAT_*` свои; карта перед
  каждым прогоном — 0,44–0,51 ГБ рабочего стола, игр нет.
  - «Скачать» «Замена и дорисовка»: файлы VACE пробы 58.1 положены жёсткой ссылкой туда, где хаб их ищет; GGUF umT5
    хаб сам нашёл у Wan2.2 стенда, сверил sha256 и связал; скачано 40 МБ библиотек, готово за 30 с, «проба запуска»
    видит RTX 5080. Размер на диске — 19,2 ГБ (вместе с общей папкой PyTorch и связанным GGUF).
  - Красная кружка ролика LTX (2 с, 768 × 512, 49 кадров), «Быстрее», слова «белая фарфоровая чашка с синим узором» —
    207 с, карта — пик 15,94 ГБ из 16,3 (+15,4); чашка одна на всех кадрах, край вклейки не виден.
  - Фон того же ролика, «Тщательнее», слова «столик летнего кафе на берегу моря, закат, пальмы» — 310 с. **Найдено:**
    весь новый фон — мелкая сетка точек (и с английскими словами, и с полным umT5 bf16 вне хаба). Исправлено:
    отрицательные слова — свои у Wan, как в её примерах (`enhance.NEGATIVE`); тот же фон чистый.
  - **Найдено:** после обновления «Выделение предмета» стало «не установлено» — в отпечаток добавилось поле
    `packages`. Исправлено: оно есть только у движка, у которого есть пакеты; `test_replace` проверяет, что SAM
    остаётся поставленным.
  - «Формат» 9:16, «Быстрее» — 201 с, 768 × 1332: окно сверху и стол снизу продолжают кадр без шва; края — 480 × 832
    VACE, растянутые в 1,6 раза, мягче середины.
  - ✕ через 60 с — «отменено» через 1,0 с, процессов движка, временных файлов и рабочих папок нет.
  - Фильм стенда (10 с, 832 × 480, 244 кадра, два плана — стык на кадре 216, со звуком), щелчок по термосу, «красная
    керамическая кружка с белой ручкой», «Быстрее»: 1069 с (17,8 мин; окно обещает ≈ 22 — «около», стык планов не
    считает), три окна VACE (81 и 73 момента первого плана, 19 — второго), пик карты 15,95 ГБ, звук на месте.
    **Найдено:** со второго окна (кадр 122) — другой предмет: красный с металлическими частями, полупрозрачный у
    лица. `replace.py` после первого окна стирал все его кадры (`k < end - keep` при `keep` 0), и 9 кадров, с
    которых второе окно должно было продолжать, оно рисовало заново. Исправлено: учёт окон — функция `through`
    (держит нарисованное, пока его не взяло следующее окно); тест
    `tests/test_replace.py::test_each_window_goes_on_from_what_the_window_before_drew` (на прежнем способе падает на
    первых кадрах второго окна). Тот же фильм после исправления — 1066 с: кружка идёт через стык (кадры 115–126) без
    скачка, у лица плотная, после стыка планов — тоже кружка; ролик «до и после» отправлен пользователю в чат
    (`D:\AFO-stand48\probe58\clips\film-zamena-do-posle.mp4`).
  ✓ Весь pytest (без `test_computer.py`, 2026-11-21) — 1405 тестов, не прошли 8: два только в рабочей копии
  `.claude/worktrees/…` (`tests/test_paths.py::test_default_is_project_data_folder`,
  `tests/test_search.py::test_search[ripgrep]`), как в конце этапов 50–56; пять в `tests/test_together.py` — они
  ждут, пока карта затихнет (`gpu_card.QUIET_S`), а прогон шёл вместе с живой заменой фильма (карта — 100 %): с
  пустой картой файл проходит целиком; `tests/test_watch.py::test_a_projects_folder_renamed_gone_and_back` —
  PermissionError под нагрузкой, отдельно проходит. `tests/test_replace.py` с исправлением стыка — 5 тестов, прошли.
  Переводы — 3380, пропусков нет. `DirectorIssues.md` — абзац этапа, проблемы 31–35, решённые Р25–Р27, рекомендации
  Г2–Е2. На стенде оставлены: движок «Замена и дорисовка» (`D:\AFO-stand48\stand\home\engines\torch\replace`),
  веса — жёсткими ссылками на файлы пробы в `D:\AFO-stand48\AFO\models\replace`, проба `D:\AFO-stand48\probe58`
  (веса VACE с полным umT5, ролики сравнения) и её окружение `D:\AFO-stand48\probe56\env-vace`.

Проба 58.1 (2026-11-20, стенд `D:\AFO-stand48\probe58`; карта до начала — 0,26–1,66 ГБ чужого):

- Установка: веса `Wan-AI/Wan2.1-VACE-1.3B-diffusers` по ревизии — 19,04 ГБ за 331 с, sha256 всех файлов LFS сошлись.
  Окружение — Python 3.10.22 и PyTorch 2.8.0 + cu128 этапа 56, сверху diffusers 0.41.0, transformers 5.20.2,
  accelerate 1.15.0, ftfy, gguf; ставится без компилятора, flash_attn не нужен.
- Ход пробы: SAM 2.1 по одному щелчку → маски → VACE на окно 81 кадр 832 × 480 (кадры 61–141 фильма стенда) →
  вклейка перерисованного в исходные кадры с мягким краем. Модель bf16, VAE fp32, umT5 на процессоре, потом выгружен.
- Время окна (81 кадр): шаг 17,8–19,3 с, упор в вычисления карты (выгрузки в общую память нет). 50 шагов — 17,8 мин
  рисования; 25 шагов — 7,4–8 мин плюс 45–190 с на кодирование и раскодирование кадров (разброс не выяснен: был больше
  в прогонах, где карта была занята сильнее). Текст на процессоре — 6–9 с, загрузка — 10–19 с.
- Карта: пик PyTorch 13,18 ГиБ во всех прогонах; по `nvidia-smi` вместе с чужим — 14,8–15,9 ГБ из 16,3. Запас мал: при
  ≥ 2 ГБ чужого возможна нехватка памяти.
- Качество, глазами:
  - замена кружки (25 и 50 шагов) — красная кружка с белой ручкой, одна и та же на всех 81 кадрах, идёт за рукой, край
    вклейки не виден; 25 шагов на глаз не хуже 50;
  - без CFG (`guidance 1`) — вдвое быстрее (10,2 с на шаг), но вместо кружки мутное красное пятно: не годится;
  - umT5 Q4_K_M (GGUF city96, тот, что у AFO для Wan2.2, 3,7 ГБ) вместо полного bf16 (11,4 ГБ): числа расходятся
    (косинус в среднем 0,95, худший токен 0,39), а кадры почти неотличимы — годится, качать полный не нужно;
  - стык окон: новое окно (кадры 133–213) начато с 9 последних кадров прежнего как «оставить» — кружка на 141 → 142
    продолжается без скачка;
  - то, что в маске, но не названо словами, рисуется как попало: висящая на ремешке крышка стала серым диском; с
    образцом-фото крышка исчезла чисто;
  - ближе к лицу (кадры 180–213, человек пьёт) кружка становится полупрозрачной и теряет форму — крупный предмет у лица
    и быстрое движение даются хуже;
  - замена фона (пляж): термос и крышка оставлены, пляж ровный на всех кадрах; рука в маску не входила — её тоже
    нарисовало заново (загорелая, другая);
  - дорисовка до 9:16 (480 × 832): небо сверху, камни и трава снизу — связно, без шва; исходник в середине уменьшен до
    480 × 277;
  - образец-фото (синяя кружка в крапинку): синяя кружка похожей формы, но темнее и без крапинок — образец передаёт
    общий вид, не точный рисунок.
- Выводы для 58.2–58.5:
  - текст — umT5 Q4 из папки AFO (уже есть для Wan2.2): загрузка VACE 7,7 ГБ вместо 19; tokenizer — из репозитория VACE;
  - 25 шагов и CFG 5 по умолчанию; окно 81 кадр, перекрытие 9 кадров; кадры перекрытия берутся из прежнего окна;
  - при «заменить фон» оставляется только выделенное SAM, прочее рисуется заново — и рука тоже: окну нужен щелчок по
    человеку или несколько щелчков (человек и предмет);
  - при дорисовке середина вклеивается из исходника (а не берётся у модели), потом — увеличение;
  - время заранее: ≈ 9 мин на 81 кадр; фильм 10 с при 24 к/с (240 кадров) — 4 окна, ≈ 35–40 мин (ускорение — ниже,
    «Проба скорости»);
  - запас карты: где пик — в рисовании или в раскодировании VAE (fp32), и снимет ли его раскодирование кусками —
    проверить в 58.3 замером.

Проба скорости (2026-11-21, слово пользователя «Да начни замеры»; карта до начала — 0,35 ГБ чужого; ролики сравнения
отправлены пользователю в чат, `D:\AFO-stand48\probe58\clips`):

- Меньше шагов (то же окно, кадры 61–141, шаг 17,8 с): 25 шагов — 490 с рисования (520 с всего), 20 — 396 с (425 с),
  15 — 305 с (335 с). Глазами: 20 шагов не отличить от 25; 15 — кружка цела, но площе и ярче, меньше бликов и тени.
- 16 к/с вместо 24 и досчёт RIFE (`rife-v4.26` части «плавность»): 81 кадр VACE — моменты 60 + 1,5k исходника; для
  нецелых RIFE делает полукадры исходника (`-n` вдвое, 4 с), маска полукадра — обе соседние вместе; после VACE RIFE
  `-n` втрое (20 с вместе с вклейкой) — кадр 2s есть момент исходного кадра s, вклейка по настоящей маске каждого
  кадра. `-n` у этого RIFE кладёт входные кадры точно на свои места (разница 0,0 на кадрах 1, 2, 11, 41, 61). Одно окно
  покрывает 121 кадр исходника (5 с), а не 81 (3,4 с): фильм 10 с — 3 окна вместо 4, ≈ 27 мин вместо 35; с 20 шагами —
  ≈ 21 мин.
- Глазами на кадрах 143–148 и 160–165 (быстрое движение к лицу): кружка идёт за рукой без ступенек и отставания. Сам
  рисунок другой, чем у прогона 24 к/с (вход другой): крышка на ремешке стала белым черпаком, у кружки вторая белая
  ручка — то, что в маске и не названо словами, рисуется как попало в обоих способах. У лица (160–181) кружка осталась
  плотной: это одно окно, а у 24 к/с — второе окно, где она стала полупрозрачной.
- Пик карты — те же 13,18 ГиБ PyTorch, 14,9 ГБ вместе с чужим.
- Выбор — за пользователем после роликов: 20 шагов и 16 к/с вместе дают ≈ 21 мин на фильм 10 с вместо 35. 16 к/с
  требует части «плавность» (RIFE): без неё — 24 к/с.

### Этап 59. Видео по видео и камера

Разведка (2026-11-21, слова пользователя «Нет продолжи следующий этап» и «Начни»; без кода, без загрузок, карта не
тронута; первоисточники проверены 2026-11-21).

Что есть в коде:

- «Улучшить ролик» с VACE (этап 58): `enhance.drawing` (`hub/enhance.py` 405) — виды `DRAWS` (113: object,
  background, edges); `Enhance._draw` (804) — кадры по `stride`, окна `windows_of` (496; 81 кадр, 9 — с прежнего);
  `hub/torch_scripts/replace.py` — `draw` (`WanVACEPipeline`: `video`, `mask`, umT5 на процессоре, окна `through`) и
  `compose`. Проверка запроса — `Visual.improve` (`hub/visual.py` 821; части — 885–887). Окно — `SUBJECTS`
  (`app/ui/enhance_view.py` 25), строка «Предмет», поле слов и «Скорость» (`app/ui/qml/ImproveSheet.qml` 126–245).
- Отпечаток движка (`torch_engines.fingerprint` 347) держит sha256 всех его весов: новый файл в
  `ENGINES["replace"]["weights"]` — и поставленная «Замена и дорисовка» станет «не установлено», её 7,7 ГБ качались бы
  заново (как Р26 в DirectorIssues). Новое — только своей частью.
- В окружении «Замены» на стенде: diffusers 0.41.0 — `WanVACEPipeline.__call__` берёт `video`, `mask` (нет маски —
  рисует везде), `reference_images`, `conditioning_scale` (`pipeline_wan_vace.py` 692–716, 555); transformers 5.20.2
  умеет Depth Anything (`models/depth_anything`) — новой библиотеки для глубины не нужно.

Первоисточники:

- VACE-1.3B (Apache-2.0) понимает управляющий ролик: глубина, поза (DWPose), движение (RAFT), серый, набросок,
  раскладка (`ali-vilab/VACE`, `UserGuide.md`, `vace/configs/video_preproccess.py`); задачи «камера» у него нет —
  только словами в описании. Глубина у авторов — MiDaS (MIT) или Depth-Anything-V2 Large (CC-BY-NC — не берём);
  Depth-Anything-V2 Small — Apache-2.0, ≈ 0,1 ГБ. Время и память 1.3B при 832 × 480 × 81 авторы не дают; у нас (58.1)
  — 17,8–19,3 с на шаг, 13,2 ГиБ карты.
- Камера у готового ролика, с лицензией для рекламы и надеждой влезть в 16 ГБ, — одна: ReCamMaster (KwaiVGI; код MIT,
  веса `KwaiVGI/ReCamMaster-Wan2.1` — Apache-2.0, `step20000.ckpt` 2,98 ГБ, 2025-04). Переснимает ролик (от 81 кадра,
  832 × 480) по 10 готовым движениям: панорама влево и вправо, наклон вверх и вниз, наезд и отъезд, сдвиг вверх и
  вниз, облёт влево и вправо. Основа — Wan2.1-T2V-1.3B, код — DiffSynth-Studio; о Windows и памяти авторы молчат и
  зовут открытую модель «справочной», слабее модели из статьи. Остальные не подходят: TrajectoryCrafter — только для
  исследований, от 28 ГБ; Uni3C — от картинки, 51 ГБ; Wan Fun Camera — только от картинки; GEN3C и EX-4D — 43–48 ГБ;
  Light-X — некоммерческая; у CamCloneMaster лицензии нет.
- LTX: `ltx-pipelines` 1.6.2 (Lightricks, 2026-11-12, Apache-2.0) — IC-LoRA (для 2.3 — Union-Control: глубина, поза,
  контуры, 654 МБ, и Motion-Track; для 2.5 — Layout-To-Render) и Retake (переснять отрезок). Но окружение своё (PyTorch
  cu132, transformers 5.8–5.14 — не как у наших движков), веса не GGUF: LTX-2.3 distilled fp8 29,5 ГБ и Gemma 3 12B
  24,4 ГБ — ≈ 54 ГБ загрузки; влезет ли в 16 ГБ — неизвестно (сама Lightricks ставит RTX 5080 в ряд «черновое
  разрешение, 33–49 кадров»). sd.cpp `master-1106` IC-LoRA и управляющего ролика LTX не умеет (`src/pipeline/video.cpp`:
  «LTXAV control_frames are not implemented»). Лицензия LTX — бесплатно до $10 млн дохода в год, нельзя для продукта —
  конкурента Lightricks, ролик нужно помечать как сделанный машиной.

Как будет работать (предложение):

- «Перерисовать по движению»: в строке «Предмет» — ещё «Перерисовать всё» (без щелчка; слова — каким сделать ролик).
  Новая часть «Глубина кадра» (Depth-Anything-V2-Small, ≈ 0,1 ГБ; своё окружение с библиотеками «Замены», PyTorch — из
  кэша uv) считает глубину каждого кадра; VACE рисует весь кадр заново по глубине и словам — окнами по 81 кадру, как в
  58; звук ролика остаётся; «Быстрее» и «Тщательнее», минуты заранее — как в 58. Фото товара «Режиссёра» как образец
  (`reference_images`) — по итогу пробы.
- «Камера» — если проба покажет, что выходит: строка «Камера» — «Как есть» и 10 движений ReCamMaster; ролик до 81
  кадра — одним куском, длиннее — по итогу пробы (окнами или отказ словами).

Риски:

- Отпечаток «Замены» (выше): глубина — своей частью; тест — поставленная «Замена» после обновления остаётся
  поставленной.
- Перерисованный ролик новый целиком: лица, надписи, товар меняются; товар держит разве что образец — проверить
  пробой.
- ReCamMaster: веса основы — своя Wan2.1-T2V-1.3B (≈ 5,7 ГБ) или та, что внутри VACE-1.3B (VACE обучал только свои
  блоки — проверить сравнением весов); текст — umT5 bf16 11 ГБ на процессоре или наш GGUF (DiffSynth GGUF не читает —
  проверить); ролик-источник удваивает длину того, что считает модель, — шаг, видимо, в 2–4 раза дольше, чем у VACE
  (моё ожидание, не проверено); Windows никто не пробовал.
- Диск: глубина ≈ 0,1 ГБ весов и ≈ 0,1 ГБ библиотек; камера ≈ 3 ГБ (и 5,7, если основа своя) и DiffSynth.

Шаги (предложение; каждый — 2–3 файла кода и тест, падающий на прежнем коде):

- 59.1 Проба на стенде (по слову «да, загружай», после `nvidia-smi`; загрузка ≈ 0,1 ГБ для глубины и 3–9 ГБ для
  камеры): глубина Small на ролике стенда → VACE рисует весь ролик заново по словам, с образцом и без; время, карта,
  кадры глазами. ReCamMaster на том же ролике: встаёт ли на основу VACE и наш umT5, время шага и пик карты на 81
  кадре, 2–3 движения глазами.
  ✓ Сделано (2026-11-21, слово «Оба, загружай»; RTX 5080, стенд `D:\AFO-stand48\probe59`). Глубина Small — 0,07 с на
  кадр на карте (0,28 ГиБ), 0,3–0,38 с на процессоре. VACE по глубине, 81 кадр 832 × 480, 25 шагов: 578 с (21–23 с
  на шаг), пик 13,2 ГиБ PyTorch (карта всего ≈ 15,8 ГБ); с образцом (`reference_images`) — 630 с, и образец даёт
  только цвет, не сам товар (товар не держится — в заметке окна); второе окно (9 кадров с прежнего) — 738 с, шов
  чистый. ReCamMaster: основа не нужна — `step20000.ckpt` и есть весь DiT (их inference грузит его поверх основы
  `strict`), строится в форме Wan2.1-1.3B с их двумя слоями на блок; текст — наш umT5 GGUF через transformers
  (`gguf_file`), VAE — из VACE (тот же Wan VAE); 5,7 ГБ основы и 11 ГБ umT5 bf16 не качаются. Их пример (10.mp4,
  панорама вправо) — 44 с на шаг (два прохода: слова и «отрицательные» слова), текст 58 с на процессоре, 25 шагов —
  20 мин, пик 8,7 ГиБ (карта ≈ 10 ГБ); ролик стенда, наезд — 43,7 с на шаг, 19,7 мин, движение плавное, вещь в кадре
  та же. Ограничения их кода: ровно 81 кадр, ровно 832 × 480 (камера размножается на сетку 30 × 52).
- 59.2 Хаб: часть «Глубина кадра» (`torch_engines.ENGINES["depth"]`, свой скрипт), вид `motion` в `enhance.drawing`,
  `_draw` и `replace.py` (маска — весь кадр, управляющий ролик — глубина), `Visual.improve`. Тест — настоящий хаб и
  ffmpeg, подставной движок.
  ✓ Сделано (2026-11-21, слово «Оба, загружай»). `torch_engines.ENGINES["depth"]`: Depth-Anything-V2-Small-hf по
  ревизии `5426e4f0`, три файла (99 МБ) в `<models>/depth/Depth-Anything-V2-Small` (`depth_dir`); библиотеки — из
  них только transformers 5.20.2, ограничения — общие с «Заменой» (`VACE_PINS`: тот же список, вынесен из её записи —
  её отпечаток прежний). Скрипт `hub/torch_scripts/depth.py`: `--check`; `--depth <план>` {model, frames, out,
  progress} — глубина каждой картинки серым (ближе — светлее), каждая от своего ближнего до своего дальнего, как у
  аннотатора VACE. `enhance`: вид `motion` (`DRAWS`; слова нужны — «напишите, каким сделать ролик»; щелчка нет);
  `_draw` — SAM не зовётся, моменты те же (при «Быстрее» и 24 к/с — полукадры RIFE), затем «Глубина кадра» по их
  картинкам, и картинка момента для VACE — его глубина. `replace.py`: `motion` — маска белая целиком, кадр — глубина,
  для следующего окна хранится нарисованное целиком (как у краёв); `--compose` — нарисованное во весь кадр.
  `Visual.improve`: нужные части — «Глубина кадра», «Замена и дорисовка» (и «Плавность» при «Быстрее»). API — `kind`
  `motion`. Тесты: `tests/test_replace.py::test_the_whole_video_is_drawn_anew_by_its_depth` (на прежнем коде — отказ
  API) и `::test_the_engines_put_in_before_stay_put_in_beside_the_depth` (отпечатки «Выделения», «Замены» и «Губ» —
  как на коде 57.5); подставной движок умеет `--depth`; `tests/test_enhance.py` — части по порядку и их число.
- 59.3 Окно: «Перерисовать всё» в строке «Предмет», слова, скорость, минуты; часть — в «Что для этого нужно». Тест —
  настоящий QML, щелчки.
  ✓ Сделано (2026-11-21). `app/ui/enhance_view.py`: «Перерисовать всё» в `SUBJECTS`, «Перерисовка всего» в `DRAWN`
  (так задание называется в «Студии»); `CLICKED` — что выбирается щелчком: кадр и ползунок только для них (`clicks`,
  кадр у хаба не просится); нужные части — «Глубина кадра» вместо «Выделения предмета»; подсказка слов, «Напишите,
  каким сделать ролик», заметка «движение и очертания останутся, всё остальное станет новым — лица, надписи и товар
  тоже». Скорость и минуты — как у замены (глубина — секунды). `ImproveSheet.qml`: кадр, ползунок и подсказка щелчка
  видны по `Improve.clicks`; строка «Предмет» шириной листа — пятый вариант уходит во вторую строку (найдено
  `test_every_switch_in_the_window_follows_a_click`: щелчок по «Перерисовать всё» за краем листа не доходил). Тест —
  `tests/test_ui.py::test_only_the_object_clicked_on_a_frame_is_kept_by_clicks`, его конец (59).
- 59.4 Камера — только если проба 59.1 вышла: движок `camera` (ReCamMaster), строка «Камера». Тесты — как в 59.2–59.3.
  ✓ Сделано (2026-11-21). `torch_engines.ENGINES["camera"]` («Камера», Apache-2.0 / MIT, от 12 ГБ карты): `step20000.ckpt`
  (2,98 ГБ, `KwaiVGI/ReCamMaster-Wan2.1`) и четыре их файла по коммиту `RECAM_COMMIT` (`fcf98bc8`) прямо с GitHub —
  `wan_video_dit.py`, `flow_match.py`, `camera_extrinsics.json`, `LICENSE` — каждый по своей сумме, в
  `<models>/camera/code` (`camera_files`), не архив в 118 МБ; библиотеки — как у «Замены» (`VACE_PINS`) и gguf, einops.
  Скрипт `hub/torch_scripts/camera.py`: `--check`; `--camera <план>` {dit, flow, paths, ckpt, vace, encoder, frames,
  move, prompt, negative, steps, cfg, seed, out, progress} — их DiT и планировщик читаются из их файлов (без пакета
  DiffSynth), цикл — их `WanVideoReCamMasterPipeline.__call__` без TeaCache; кадр — 832 × 480, исходный покрывает
  его, середина остаётся. `enhance`: `CAMERAS` — десять движений (номера их `camera_extrinsics.json`), `camera_of`;
  `make(camera=)` — отдельно от предмета, формата и губ; горизонтальный ролик (иначе отказ), склейки — отказ
  (`ffmpeg.cuts`), кадр задания — 832 × 480. `_camera`: 81 кадр — моменты k × count / 81 — сами кадры (81), ближние
  (больше; `camera_moments`), кадры RIFE (меньше); обратно — RIFE до своего числа (больше), ближние (меньше,
  `_picked`): длина, частота и звук ролика — свои. 25 шагов, предел времени — загрузка + 25 × 90 с. `Visual.improve`:
  отказ для фильма (склейки), вертикального ролика, вместе с «Предметом», «Форматом», «Губами»; слова — описание
  ролика, если не сказаны; части — «Камера», «Замена и дорисовка» (umT5 и VAE), «Плавность» не при 81 кадре. API —
  `camera` {move, words}. Окно: строка «Камера» (`ImproveSheet.qml`, видна только для ролика «Студии»; «Как есть» и
  десять движений), `enhance_view.CAMERAS`, `canCamera`, заметка с минутами, «Камера — только для горизонтального
  ролика»; выбор предмета, формата или губ снимает камеру. Тесты: `tests/test_replace.py::
  test_a_video_is_filmed_anew_by_another_cameras_move` (настоящий хаб и ffmpeg, подставной движок: 100 кадров — ближние
  и RIFE обратно, 60 — RIFE и ближние, отказы, «Стоп»), `tests/test_ui.py::
  test_a_video_is_filmed_anew_by_another_cameras_move_by_clicks`; `test_every_switch_in_the_window_follows_a_click`
  открывает лист для широкого ролика (строка «Камера» видна) — до выбора голоса: открытие сбрасывает голос, и
  «Под файл…» открыл бы окно файла поверх всех следующих щелчков. Скрипт `camera.py` на ruff: `del encoder` при
  замыкании (F821) → `encoder = None`.
- 59.5 Конец этапа: живая проверка через хаб стенда, весь pytest, TechDoc, DirectorIssues.
  ✓ Сделано (2026-11-21). Хаб стенда (8798, код этой ветки, все `LOCALCHAT_*` свои; `nvidia-smi` перед каждым
  запуском): «Глубина кадра» и «Камера» поставлены за 34 и 18 с — веса пробы подложены жёсткими ссылками, библиотеки
  из кэша uv; «Замена и дорисовка» осталась поставленной (её отпечаток прежний). «Перерисовать всё» («Быстрее») на
  ролике 73 кадра 832 × 480 — 295 с: RIFE (полукадры), глубина, VACE; карта всего 15,8 ГБ (как в 58 — проблема 32).
  Слова про человека в красной куртке на ролике, где видна только рука, — человека нет, чайник стал фонарём: модель
  держит очертания (DirectorIssues 41). «Камера» (облёт вправо, слова — описание ролика) на сцене фильма стенда, 244
  кадра со звуком, — 1196 с: 81 ближний момент, ReCamMaster, RIFE обратно до 244; 832 × 480, 24 к/с, звук свой.
  «Стоп» через 120 с — задание «отменено» за 1 с, процессов и рабочей папки не осталось.
  Найдено живой проверкой: в последнюю минуту «Камеры» карта была занята на 15,5 ГБ из 16,3 — VAE раскодировал 81
  кадр целиком в float32 (`max_memory_reserved` 12,4 ГиБ, кодирование в начале — 8,4; шаги — ≈ 9,5 ГБ карты); у
  пробы 59.1 запись `nvidia-smi -l 1` оборвалась раньше конца. Замер четырьмя способами (`vae59.py`, 81 кадр ролика
  стенда): целиком float32 — 12,4 ГиБ; плитками float32 — 3,6 ГиБ, +8 с, кадры те же (PSNR к целому 55,8 дБ);
  bfloat16 — 6,5 ГиБ; bfloat16 плитками — 1,8 ГиБ, PSNR 53,8. `camera.py`: `vae.enable_tiling()`. Повтор «Камеры»
  (отъезд, ролик 73 кадра — RIFE до 81, ближние обратно): 1199 с, 73 кадра 832 × 480; карта — до 12,8 ГБ при
  2,9 ГБ чужих (своих ≈ 9,8, на шагах), в последнюю минуту — 5,9 ГБ всего: скачка больше нет. `card_gib` 12 верен.
  Весь pytest — 1428 из 1430 за 46 мин; не прошли два, что падают только в worktree (`test_paths` — папка данных,
  `test_search[ripgrep]`), как в 57.5; снимки Edge на этот раз прошли.

Не входит: поза (у весов DWPose лицензия не названа); LTX IC-LoRA и Retake (≈ 54 ГБ, своё окружение, 16 ГБ под
вопросом) — отдельным этапом, по слову пользователя.

### Этап 62. Предупреждение о некоммерческой лицензии

Слово пользователя 2026-11-21 (см. «Этапы 57–60»); идёт перед этапом 57. Разведка (без кода):

- Что AFO уже знает. `hf.license_kind` (`hub/hf.py` 170–181): «closed» — исследования или некоммерческое (`nc`,
  `research`, `non-commercial` в имени лицензии); окно в поиске пишет «не для работы: только для исследований или для
  себя» (`app/ui/install_view.py` 75–80), но скачивание ничего не спрашивает. В каталоге картинок «closed» — 6
  моделей: Qwen-Image 2.1 и 2.1 Turbo (`qwen-research`), FLUX.1 [dev], FLUX.2 [klein] 9B и его base
  (`flux…-non-commercial-license`), — сказано только словами описания. Части «Улучшить ролик» (`enhance.PARTS`,
  `torch_engines.ENGINES`) и звука (`audio_cpp`) пишут лицензию строкой; некоммерческих среди них пока нет.
- Где начинается скачивание: `POST /v1/install` (`Installer.install`, `hub/model_install.py` 1520 — лицензия известна
  до начала, `found["license"]`), `POST /v1/install/pictures` (`install_pictures`, 1597; `licence`, 1621),
  `POST /v1/enhance/parts/{part}`, `POST /v1/sound/parts/{part}`. Все — только для окна (`require_app`). Отказ до
  начала уже есть по образцу закрытых репозиториев (`InstallError … 403`, 1529–1531, 1624–1626).

Предложение (шаги — по слову пользователя на план):

- 62.1 Хаб: модель некоммерческая — `license_kind` «closed» (поиск, каталог) или поле `commercial: false` в описании
  части; без `licence_ok: true` в запросе — отказ 409 до начала, со словами и именем лицензии; продолжение прерванной
  загрузки — без вопроса. Тест — настоящий хаб, подставной Hugging Face: FLUX.1 [dev] без согласия — 409 и ничего не
  качается, с согласием — как сейчас; часть с `commercial: false` — так же.
  ✓ Сделано (2026-11-21). `hf.not_for_work(licence, commercial)` и `hf.NotForWork` (`hub/hf.py`): ответ API — 409,
  `detail` `{"code": "licence", "message", "name", "licence"}` (окно сделает из него вопрос). Проверка — в
  `Installer.install` после «уже установлена»/«уже идёт» (идущая установка возвращается без вопроса),
  `install_pictures` — после проверки закрытых репозиториев, `Enhance.install` и `Sound.install` — когда загрузки
  ещё не было (остановленная и начатая снова — без вопроса). Поле `licence_ok` — у `POST /v1/install`,
  `/v1/install/pictures`; у `POST /v1/enhance/parts/{part}` и `/v1/sound/parts/{part}` — тело `{"licence_ok"}`, без
  тела — как прежде. Части на PyTorch получают `commercial` из `torch_engines.ENGINES` (`torch_engines.part`) — для
  MuseTalk этапа 57. Тесты: `tests/test_model_install.py::test_a_model_whose_licence_forbids_commercial_use_is_
  fetched_only_with_the_persons_consent` (чат-модель с `cc-by-nc-4.0` с подставного Hugging Face и картинка с
  `flux-1-dev-non-commercial-license`: без согласия — 409, ни задания, ни загрузки; с согласием — установлены;
  `apache-2.0` — без вопроса), `tests/test_enhance.py::test_a_part_whose_licence_…`, `tests/test_sound.py::
  test_a_sound_part_whose_licence_…` (часть с `commercial: false` и с `CC-BY-NC-4.0`). На прежнем коде — 200.
- 62.2 Окно: одно окно предупреждения на все места скачивания (лист установки — чат и картинки, мастер первого
  запуска, «Улучшить ролик», «Звук фильма»): «Лицензия {имя} запрещает коммерческое использование. Модель — только для
  проб и для себя. Ответственность за использование — на вас.» — «Понимаю, скачать» и «Отмена». Тест — настоящий QML,
  щелчки: «Отмена» — ничего не началось, «Понимаю, скачать» — запрос с согласием.
  ✓ Сделано (2026-11-21). `Controller.asked_licence(error, again)` (`app/ui/controller.py`): отказ хаба с кодом
  «licence» — общий вопрос окна (`ConfirmDialog`, поверх листа, из которого скачивали): «„{имя}“ — не для
  коммерческого использования», «Лицензия {лицензия} запрещает коммерческое использование. Модель — только для проб и
  для себя. Ответственность за её использование — на вас.», «Понимаю, скачать» и «Отмена»; иной отказ — как
  прежде, словами. Места: `InstallView._start` (лист установки — чат и картинки; мастер первого запуска идёт через
  него же), `EnhanceView.getPart`, `FilmView.getSound`; `HubClient.install_enhance`/`install_sound` получили
  `licence_ok`. Тест `tests/test_ui.py::test_a_model_whose_licence_forbids_commercial_use_is_fetched_after_a_
  warning_by_clicks` (настоящий QML, щелчки мышью по кнопкам вопроса): картинка — вопрос поверх листа, «Отмена» —
  ничего, «Понимаю, скачать» — установка с `licence_ok`; чат-модель, часть «Улучшить ролик» — с согласием; часть
  звука — «Отмена»; часть с Apache-2.0 — без вопроса. На прежнем коде вопроса нет — только ошибка.
- 62.3 Конец этапа: живая проверка через хаб стенда (настоящий Hugging Face: FLUX.1 [dev] — окно предупреждает,
  «Отмена» — ничего не скачано), весь pytest, TechDoc, DirectorIssues.
  ✓ Живая проверка (2026-11-21). Хаб стенда — на 8798, код этой ветки, все переменные `LOCALCHAT_*` свои, Hugging
  Face настоящий; «Понимаю, скачать» не нажималось — ничего не скачано. Хаб: `POST /v1/install/pictures` FLUX.1
  [dev], FLUX.2 [klein] 9B, Qwen-Image 2.1 — 409 `{"code": "licence", …}` с именем лицензии (у FLUX.1 [dev] —
  `flux-1-dev-non-commercial-license`); найденная поиском
  `bartowski/c4ai-command-r7b-12-2024-GGUF` (`cc-by-nc-4.0`), самый малый вариант IQ2_M, через `POST /v1/install` —
  409 так же; заданий и файлов в папке моделей стенда до и после — те же. Окно: настоящий AFO без экрана (данные во
  временной папке, ключ «Графики» — свой), лист «Установка моделей» → «Картинки» → «Установить» у FLUX.1 [dev] —
  вопрос поверх листа («„FLUX.1 [dev]“ — не для коммерческого использования», лицензия, «Понимаю, скачать» и
  «Отмена»; снимок отправлен пользователю в чат), щелчок по «Отмена» — вопрос закрыт, заданий не прибавилось,
  предупреждений QML нет. Замечено: карточки каталога картинок пишут имя лицензии, но не «не для работы», как поиск
  (`picture_catalog` не отдаёт `license_kind`) — до нажатия «Установить» человек этого не видит; DirectorIssues,
  проблема 36, рекомендация Ж2.
  ✓ Весь pytest (без `test_computer.py`, 2026-11-21, карта свободна) — 1410 тестов, не прошли 2, и только в рабочей
  копии `.claude/worktrees/…` (`tests/test_paths.py::test_default_is_project_data_folder`,
  `tests/test_search.py::test_search[ripgrep]`), как в конце этапов 50–58.

Не входит: лицензии «свои условия» (LTX — до $10 млн дохода в год, Hunyuan — не во всех странах, Stable Audio Small —
до $1 млн) коммерческое использование разрешают на условиях — остаются строкой «свои условия», как сейчас. Лицензию,
которую хаб не может прочесть (`other`, пусто), он не угадывает — окно не предупредит; страница модели — по ссылке.

### Этап 61. «Архитектор + исполнитель»

Доделка координатора, а не второй оркестратор. «Найди и замени» (`edit_file`) и кэш запросов уже есть.

Разведка и решения (2026-11-19; слово пользователя «Ну начни 61» после разведки, на её три вопроса ответа нет —
по рекомендациям). Координатор получает доску `board()` — ответы и имена файлов, не diff (`hub/agents.py` 418–445);
поле задачи — только профиль; после перезапуска хаба не начатые задачи пакета `cancelled`, проверяемые
`escalated` (522–539), а вызов `delegate_tasks` координатора остаётся без ответа — он раздаёт заново; исполнитель в
копии проекта (режим «Песочница») спрашивает о каждой команде (`hub/chat.py` 1216–1226); хаб берёт вызов инструмента
только из `tool_calls` ответа (`hub/gateway/openai_compat.py` 270–275); по очереди к видеокарте идут только прогоны
агентов (`AgentRunner._gpu`, 516). Решения: (1) команды проверки, которые хаб нашёл по файлам проекта, — одна
карточка на пакет вместе с прочими командами проверки (`_allow_checks`), в «Доверенном» без неё; исполнитель в своей
копии запускает ровно эти команды без вопроса; (2) снимок — только страницы этого компьютера (`localhost`, 127.0.0.1,
[::1], кроме портов самой AFO — хаба и llama-swap) и HTML-файлы проекта или копии задачи; сайты интернета — нет, для
них есть `web_fetch` с правилами D19; Edge без окна со своим временным профилем — вкладки, пароли и куки человека не
трогаются; (3) живая проверка — облачный архитектор (дешёвая модель через OpenRouter, ключ стенда) и локальный
исполнитель на стенде; модель грузится только по слову пользователя в ту минуту.

- ✓ 61.1 Правки задачи для архитектора (2026-11-19). Доска (`board`) под задачей, писавшей в копию, после имён
  файлов — «What it changed, in short…» (`IN_SHORT`): заголовок файла, строки `@@`, убранные и добавленные строки,
  без строк вокруг (`in_short`), до `DIFF_SHOWN` = 3000 знаков на задачу («cut here; task_diff gives the rest»).
  Целиком — новый инструмент `task_diff` (`hub/delegate.py`: `task_id`, `path`, `start_char`; куски по
  `DIFF_PIECE` = 12 000 знаков, «cut here - ask again with start_char=…»); его получает каждый прогон, у профиля
  которого есть `delegate_tasks` (`create_run`), в `READING` (`hub/chat.py`: смотрит, не действует). Diff — по
  файлам (`diff_files`: части git по порядку его файлов); файл секретов — одной строкой заголовка
  (`SECRET_PART`), остальное — через `secret_filter.clean`; облачному координатору (`_cloud`) правки проекта
  «только локально» не показываются — `LOCAL_ONLY` (D10). Применённые или отброшенные правки — «has no changes
  waiting». Тесты `tests/test_agents.py`: `test_the_coordinator_reads_what_its_tasks_changed` (две задачи в копиях,
  ключ `sk-proj-…` вырезан, строк вокруг на доске нет, а в `task_diff` есть; файл, чужой файл, чужая задача,
  `start_char`, кусок 40 знаков, после «Применить всё»), `test_a_cloud_coordinator_is_not_shown_a_local_only_projects_changes`;
  на старом коде падают оба.
- ✓ 61.2 Файлы задачи (2026-11-19). Поле задачи `files` — до `MAX_FILES` = 3 путей (`hub/delegate.py`: строки;
  «проект: путь», когда у агента проектов несколько). До начала пакета (`task_files`): путь внутри проекта агента
  (без `..` и `:`), не файл секретов, у агента есть проект — иначе «nothing started» словами; хранятся
  `{project_id, path, project}` (миграция 063, `delegated_tasks.files`). У прогона задачи они закреплены
  (`pinned`), карта проектов и «живое» выключены (`map`, `live` — `store.set_context_settings`), в задаче — строка
  `FILES_NOTE` с ними. В «Песочнице» закреплённые файлы читаются из копии, как их видят её инструменты
  (`_store_context`, `hub/chat.py`): задача после другой видит то, что та оставила. Тест —
  `test_a_task_gets_its_own_files_and_nothing_else_of_the_projects` (`tests/test_agents.py`: четыре неверных
  пакета, затем читатель после правщика видит в контексте `src/app.py` с его правкой, без карты и «живого»; у
  правщика без `files` — как прежде); на старом коде падает.
- ✓ 61.3 Модель задачи (2026-11-19). Поле задачи `model` (`hub/delegate.py`) — вместо профиля на каждую модель:
  задача идёт ролью, инструментами и правами своего агента на этой модели (`task_profile`). Модель ищется среди
  тех, что хаб предлагает (`task_models`: включена, не скрыта из выбора, не Claude Code) — по id, затем по id или
  имени без учёта регистра; нет такой — «no model … to run it on; the models: …» (`models_text`, до `MODELS_SHOWN`
  = 30); облачной — не проекты «только локально» (D10); всё — до начала пакета. Деньги пакета (`_short_of_money`)
  и очередь видеокарты (`order`) — по модели задачи. Роль координатора с `delegate_tasks` называет модели (`hub/chat.py`).
  Миграция 064 — `delegated_tasks.given_model_id` (имя на `model_id`: переименование модели, 36.1, идёт и сюда;
  `model_id` доски — модель прогона). Тест — `test_a_task_runs_on_the_model_it_names` (`tests/test_agents.py`:
  неизвестная модель, облачная для проекта «только локально», роль, три задачи одного агента на двух моделях —
  видеокарта по модели: x, z на `other`, затем y); на старом коде падает.
- ✓ 61.4 Проверки проекта (2026-11-20). Новый `hub/checks.py`: `found(root)` — команды по файлам проекта, только с
  программами на этом компьютере: Python (`pyproject.toml`, `setup.py`, `setup.cfg`, `pytest.ini`) — `ruff check .`
  (`[tool.ruff]`, `ruff.toml`), `mypy .` (`[tool.mypy]`, `mypy.ini`), `python -m pytest -q` (`[tool.pytest…]`,
  `pytest.ini`, папка `tests`/`test`), программы — своего окружения проекта (`.venv`, `venv`, `env`) полным путём
  (`& "…\ruff.exe" check .`), иначе с PATH; `Cargo.toml` — `cargo test`; `go.mod` — `go vet ./...`, `go test ./...`.
  **Отступление от плана:** `package.json` не берётся — копия задачи (git worktree) без `node_modules`, а ставить их
  туда — своя команда агента (жёсткая ссылка на `node_modules` проекта отдала бы ему настоящие пакеты человека);
  записано в «Стабилизацию». Условие задачи `{"checks": true, "project"?}` — эти команды (`_own_checks`, срок
  `TIMEOUT_S` = 600 с); не нашлось — «the hub found no checks of «…» it can run… give the command itself», до начала
  пакета. Команды проверки задачи (и найденные, и написанные координатором — их человек разрешил той же карточкой
  пакета, `_allow_checks`; в её словах — «and the task's agent may run it there itself») агент задачи запускает в
  своей копии без вопроса: `ChatService.checks` (прогон → проект → команды, `task_checks`), `_run_command` в
  «Песочнице» — ровно эта строка; забываются с концом задачи. Тесты: `tests/test_checks.py` (настоящие папки и PATH
  из пустых файлов программ: Python своего окружения, без тестов, Rust, Go, Node — ничего, сломанный TOML, без
  программ), `test_a_projects_own_checks_run_in_a_tasks_copy_unasked` (`tests/test_agents.py`: настоящий ruff в
  `.venv` проекта; проект без проверок — отказ; одна карточка; лишний импорт не прошёл проверку в первом круге,
  прошёл во втором; другая задача сама запустила проверку в копии без карточки — «All checks passed!»); на старом
  коде второй падает.
- ✓ 61.5 Пакет после перезапуска хаба (2026-11-20). `AgentRunner.start`: последний пакет координатора, чей прогон
  ещё ждёт (`queued`/`running`), идёт дальше (`_resume_batch`); пакеты, которых никто не ждёт, — как прежде (не
  начатые `cancelled`, проверяемые `escalated` с `UNCHECKED`). Прогон координатора сразу не продолжается; события
  конца идущих задач ставятся до того, как прогоны пошли. Пакет: не начатые задачи — по зависимостям (порядок
  `order` по одним не начатым), агент по имени, модель задачи (`given_model_id`); агента нет — `failed`; идущие —
  `_resumed_task`: прогон продолжается сам, затем круги проверки с `rounds + 1`; проверяемые — проверка заново с
  `rounds`; diff судьи — от того, с чего началась копия (`sandbox.base_tree`, `_copy_bases`); разрешённые команды
  проверки — снова исполнителю (61.4). Круги — общий `_rounds` (и для обычного пакета). Конец: доска
  (`_board_of`) — ответом на вызов `delegate_tasks`, оставшийся без ответа (`_answer_batch_call`; прочим вызовам того
  же хода — `NOT_KEPT`), и координатор продолжает со словами `BATCH_RESUMED` (`_begin`: `resume` со своим текстом).
  «Стоп» координатора тогда (`cancel` → `_resumed`) останавливает задачи пакета, вызов получает доску, прогон —
  `cancelled`. Хаб снова останавливается — пакет ждёт следующего запуска. Тесты (`tests/test_agents.py`):
  `test_a_batch_goes_on_after_the_hub_restarts` (a готова, b шла — довелась, c после них с их ответами, d
  проверялась — проверена снова: «проверить некому», а не `UNCHECKED`; доска — ответ на вызов b1, координатор
  продолжил), `test_stopping_a_coordinator_whose_batch_goes_on_after_a_restart`; на старом коде падают оба;
  прежний `test_tasks_not_begun_when_the_hub_stopped_are_cancelled` (координатор уже кончил) проходит.
- ✓ 61.6 Вызов инструмента текстом («Стабилизация», 2026-11-17; сделано 2026-11-20). Новый
  `hub/gateway/text_calls.py`: `found(text, names)` — вызовы из текста ответа: сначала в метках `<tool_call>` /
  `<function_call>` и в блоках ```…```, затем — только если таких нет — JSON прямо в тексте; вызов — объект с
  `name` данного модели инструмента и аргументами-объектом (`arguments`, `parameters`, `input`, `args`; строка JSON
  разбирается), или вид OpenAI `{function: {...}}`; список вызовов; повтор — один раз; длиннее 50 000 знаков — текст.
  `OpenAICompatProvider.stream`: у локальной модели, давшей инструменты и не вернувшей ни одного `tool_calls`, в
  конце ответа ищутся вызовы в его тексте; найденные идут как обычные (`text_call_…`), дальше — те же права и
  карточки. Облачные модели не трогаются: их вызовы приходят полем. `TOOLS_NOTE` (`hub/context.py`): «call the tool -
  do not write the call out as text, and do not ask the user in words to confirm it: the hub asks the user itself
  where it must». Тесты (`tests/test_text_calls.py`): `test_a_call_written_as_text_is_read_and_anything_else_stays_text`
  (блок json, метки, просто JSON, вид OpenAI, повтор, чужой инструмент, не объект, пример в прозе, длинный текст),
  `test_a_local_models_call_written_as_text_is_run_by_the_hub` (настоящий хаб и HTTP-сервер вместо llama-server:
  модель пишет вызов `read_file` блоком json и «Please confirm» — файл прочитан без карточки, модель получила его
  текст и ответила); на старом коде второй падает (один запрос к модели вместо двух). Ошибка шага, найдена
  тестами `tests/test_together.py` при 61.8 и исправлена: текст ответа копился в `said`, а это имя уже носили слова
  ожидания у «ворот» видеокарты — локальный чат, который ждал карту (Студия, проба, подбор), падал
  («'str' object has no attribute 'append'»); теперь — `written`.
- ✓ 61.7 Снимок страницы для архитектора (2026-11-20). Проверка: Edge 157 (`msedge.exe` из App Paths) с
  `--headless=new --screenshot` рисует страницу без окна за 0,7–2 с, скрипты страницы успевают
  (`--virtual-time-budget=3000`), процессов не остаётся. Новый `hub/snapshot.py`: `PAGE_SNAPSHOT` (`url` — страница
  этого компьютера; `path` — HTML-файл копии задачи `task_id` или проекта; `width`/`height`, по умолчанию
  1280×800); `page_url` — только http(s) на localhost, 127.0.0.1, [::1], не порты хаба и llama-swap
  (`ChatService.own_ports`, ставит `hub/server.py` — одна строка сверх плана); `page_file` — внутри папки, .html/.htm,
  не файл секретов; `take` — Edge со своим пустым профилем во временной папке (удаляется), весь не локальный трафик
  — в прокси, которого нет (`NOWHERE`): со страницы в интернет ничего не уходит; 30 с — Edge с детьми снимается
  (`taskkill /T`). Инструмент получает координатор (`delegate_tasks`), чья модель видит картинки
  (`capabilities.vision`), — `create_run`. `AgentRunner.task_folder`: копия задачи, или проект, когда копии нет;
  облачному координатору проект «только локально» — нет (`LOCAL_PAGES`, D10); страница этого компьютера облачной
  модели — нет, когда в чате проект «только локально». `ChatService._page_snapshot`: PNG — в `data/blobs`, при
  вызове (окно показывает его под вызовом); `_to_prompt` после ответов инструментов кладёт сообщение
  `SNAPSHOTS_SHOWN` с картинками — его принимают все провайдеры хаба (ответ инструмента с картинкой есть не во всех
  API). `page_snapshot` — в `READING` и `OUTSIDE` (как `screen_look`). Тесты (`tests/test_snapshot.py`, настоящий
  Edge): `test_a_page_of_this_computer_is_drawn_and_nothing_goes_to_the_internet` (адреса; цвет, который скрипт
  страницы дал через секунду; картинка из интернета пришла только к подставному прокси; медленная страница
  брошена за 3 с, профиля не осталось), `test_a_projects_html_file_is_drawn_and_no_other`,
  `test_a_coordinator_that_sees_pictures_looks_at_the_page_its_task_made` (страница, которую задача написала в
  копии, — у модели в следующем запросе, 640×400, нужного цвета; порт хаба — отказ; модели без зрения инструмента
  нет), `test_a_cloud_coordinator_is_not_shown_a_local_only_projects_page`; на старом коде два последних падают.
- ✓ 61.8 Одна очередь видеокарты (2026-11-20). `GpuCard.lane` — одна очередь работы без человека на локальных
  моделях, по одной, в порядке прихода; `unattended(local)` — на время дела. Её берут: прогон агента (и задача
  пакета) — `AgentRunner._gpu` теперь она, а не своя; ход «Цели» на локальной модели — `Goals._turn`: свободна —
  сразу (между взглядом и взятием нет `await`), занята — ход ждёт отдельно (`_turn_later`), а позвавший (окно,
  конец прошлого хода) идёт дальше; дождавшись, ход начинается, если цель ещё работает и человек не пишет в этом
  чате; отпускает `turn_ended` или ход, который не начался (`_begin_turn`); судья на локальной модели —
  `Goals.contour` (и проверка задачи пакета). Claude Code — не карта (`on_card`). Чат человека в очередь не встаёт
  — идёт сразу (48.9б1). Ждущий ход «Цели» окно пока не показывает. Тест (`tests/test_goals.py`):
  `test_work_without_the_person_takes_the_card_one_at_a_time_and_the_person_goes_first` (долгая задача держит
  карту — чат человека ответил рядом, ход «Цели» ждёт; задача остановлена — ход начался, вторая задача
  «queued» за ним; судья спросил после того, как вторая задача кончилась); на старом коде падает.
- ✓ 61.9 Конец этапа (2026-11-20). Вживую на стенде (слово пользователя «Да загружай»; видеокарта свободна до
  и после): архитектор — Claude Haiku 5.5 через OpenRouter (новый ключ пользователя; «картинки» отмечены в
  настройке модели, см. «Стабилизацию»), «Доверенный», `delegate_tasks`; исполнитель — Qwen3-VL 8B Q8 на стенде;
  проект proj61 (git, `pyproject.toml` с ruff, ruff.exe в своём `.venv`). Задача «страница site/index.html и
  функция sub в src/calc.py». 95 с, $0,004. Архитектор дал пакет из двух задач: у каждой `model` (61.3) и `files`
  (61.2); у sub — `{checks: true}` (61.4) — хаб развернул его в `ruff check .` из `.venv` проекта по полному пути:
  первый круг не прошёл, второй прошёл — `done`. Страница сделана как просили, но задача `escalated`: архитектор
  дал ей критерий словами, а модели для «Проверки цели» на стенде нет. Потом `task_diff` (61.1) — правка sub целиком;
  `page_snapshot` (61.7) по копии задачи — 1280×800, заголовок, два поля, синяя кнопка; архитектор по снимку
  сказал, что чёрный текст на синей кнопке почти не читается и у полей нет подписей. Исполнитель вызывал
  инструменты как надо — чтение вызова из текста (61.6) не понадобилось; перезапуск пакета (61.5) вживую не
  проверялся. Первый вызов `delegate_tasks` архитектора пришёл со сломанным JSON — ответ хаба сбил с толку
  (см. «Стабилизацию»), второй вызов был верным. Стенд в первый раз закрылся сам, пока ждал ключа, — в журнале
  хаба ни ошибки, ни остановки; запущен снова. Весь pytest (2026-11-20, без
  `tests/test_computer.py`): всё прошло, кроме двух, которые падают и до этапа 61 (проверено на `ccf17c8^`):
  `test_paths.py::test_default_is_project_data_folder` и `test_search.py::test_search[ripgrep]` (ripgrep на этом
  компьютере не найден). `DirectorIssues.md`: этап 61 «Режиссёра» не касается — одна строка об этом.

### Удаление из «Студии» (слово пользователя 2026-11-25)

Просьба: «ещё добавь возможность из студии удалить медия». Три решения — советы, принятые словом «Да, по советам»:
ролик, который стоит сценой фильма «Режиссёра», не удаляется — отказ словами; удаление навсегда (не в корзину) и
с вопросом перед ним, как у фильмов; по одному — «Удалить» под показанной картинкой или роликом и ✕ на миниатюре
«Последних» при наведении.

- ✓ Сделано (2026-11-25). Хаб: `DELETE /v1/visual/jobs/{id}` → `Visual.remove` удаляет свои файлы задания, потом
  его строку, и шлёт `visual.deleted`. Свои файлы (`own_files`) — в папках, которые называет строка задания, имена
  с его id: результат, его MP4, обложка, последний кадр, кадры `-source` и `-last`, `voice-<id>`,
  `film-<фильм>-<id>`; вне data/media — ничего; копии чата (data/blobs) не трогаются. Отказ 409 словами: задание
  ждёт или идёт — «сначала отмените (✕)»; ролик — сцена фильма, её последний дубль или ролик с губами (`film_of`,
  идея фильма — до 40 знаков) — «удалите фильм или переснимите сцену в «Режиссёре»»; из него сейчас делается
  «Улучшить…» (`improving`); файл держит другая программа дольше 2 с (`unlink_all`: 20 повторов по 0,1 с) —
  «закройте её и удалите снова: <имя>», строка остаётся. Окно: вопрос «Удалить видео?» / «Удалить картинку?» —
  «Файл удалится с диска — вернуть его будет нельзя.»; показанное сначала снимается с плеера (Windows не даёт
  удалить файл, который играется); отказ — «Не удалено: …», показанное возвращается; `visual.deleted` убирает
  задание из окна. Файлы — `hub/visual.py`, `hub/api/visual.py`, `app/hub_client.py`, `app/ui/visual_view.py`,
  `app/ui/qml/StudioView.qml`, `common/locale/en.json`. Тесты —
  `tests/test_visual.py::test_a_picture_deleted_with_its_own_files_and_what_must_stay_refused` (настоящие файлы и
  настоящий открытый файл: держится всё время — 409, отпущен через 0,4 с — удалён) и
  `tests/test_ui.py::test_a_picture_and_a_video_are_deleted_from_the_studio_by_clicks` (настоящее окно без экрана,
  ролик играет; клики по «Удалить» и ✕); без снятия ролика с плеера второй падает — файлы ролика остаются.
- Прежние дубли сцен и заменённые ролики с губами — не сцены фильма: их теперь можно удалить вручную (проблема 38
  `DirectorIssues.md`, отчасти).
- Известное: файлы задания удаляются по одному — если занят не первый, предыдущие уже удалены, а строка остаётся;
  повторное «Удалить» дочищает.
- Весь pytest — один прогон вместе с порцией 2 «Стабилизации» (2026-11-25): 1447 из 1449. Не прошли только
  `test_paths` и `test_search[ripgrep]`, которые падают лишь в worktree.

### Потом

- Подсказка «подключите зарядку» на ноутбуке от батареи.

### Открытое из аудита хаба 2026-11-10

- #8 Снимок версии пишется не атомарно, sha256 при чтении не сверяется (`hub/changes.py` 109–123). Заодно хвост #7:
  `keep` обновляет mtime при повторном использовании снимка, очистка перепроверяет перед удалением.
- #9 «Сравнить с текущим» читает файл без предела размера (`hub/api/history.py` 66).
  ✓ #8 и #9 — шаг 4 порции 8 «Стабилизации» (2026-11-30; закрывается словом пользователя). `changes.keep` пишет
  снимок рядом и ставит на место (`os.replace`); снимок того же размера только трогает (mtime — для очистки), другого
  размера (обрывок) пишет заново целиком. `changes.load` сверяет sha256 с именем: повреждённый — `WriteError`
  «сохранённая версия … повреждена на диске», «Вернуть эту версию» и «Сравнить» — 410, файл не трогается. Очистка
  (`retention.prune_snapshots`) перед удалением смотрит снимок снова: тронутый после её обхода остаётся. «Сравнить с
  текущим» у файла больше `MAX_BYTES` (2 МБ) — 413 «слишком большой, чтобы сравнить с ним», файл не читается. Тесты
  `test_a_damaged_kept_version_is_not_given_back_and_a_big_file_is_not_read_to_compare` (настоящий хаб и
  наблюдатель) и `test_the_cleaning_leaves_a_kept_version_used_again_while_it_walks`; на прежнем коде оба падают.
- #10 Два `connect` одного MCP-сервера гоняются за `_held` (`hub/mcp_client.py` 226–231, 279–280).
  ✓ шаг 7 порции 8 «Стабилизации» (2026-11-30; закрывается словом пользователя). Подтвердилось настоящими
  процессами: «Перезапустить» дважды разом — второй запуск, пока первый ждёт остановки старой сессии, видит пустой
  `_held` и ставит свою; первый, дождавшись, ставит свою поверх, и программа второго остаётся жить ничьей (две
  программы сервера вместо одной). Теперь у каждого сервера своя очередь (`McpServers._turn`, `asyncio.Lock`):
  остановка старой сессии и запуск новой — одно целое, `disconnect` ждёт его же; ожидание инструментов — вне
  очереди, медленный сервер не держит «Выключить». Тест `test_two_starts_of_one_server_leave_one_program` (настоящий
  хаб и настоящий MCP-сервер, программы считает `psutil`); на прежнем коде — 2 программы вместо 1.
- #11 `projects.secret_file` работает в цикле событий (`hub/api/projects.py` 127, 203, 248, 255).
  ✓ шаг 7 порции 8 «Стабилизации» (2026-11-30; закрывается словом пользователя). Подтвердилось: поиск и сравнение
  от имени модели по проекту из 2400 файлов со вторым именем (жёсткая ссылка) держали хаб 3,5 и 3,7 с — каждый
  файл спрашивался «секретный ли» по настоящему файлу и его другим именам прямо в цикле событий, и всё остальное
  (окно, его события) ждало. Теперь эти вопросы — в отдельном потоке (`_off_loop`): у одного файла (`/file`,
  `/diff?path=`) и у списка (`_search_for_a_model`, `_diff_for_a_model`, вместе с фильтром секретов в строках).
  Секретный файл по-прежнему не попадает модели. Тест `test_a_models_search_and_diff_leave_the_hub_free` (настоящий
  git, жёсткие ссылки, «пульс» в цикле хаба): самая долгая пауза 0,02 и 0,11 с; на прежнем коде — 3,48 и 3,67 с.
- Отложены пользователем (взяты в порцию 9, шаги 1–3, 2026-11-30): ✓ `IntegrityError` при удалении чата посреди
  ответа (шаг 1); ✓ строка `delegate_tasks` остаётся
  «running», когда удалён чат подпрогона (шаг 2); ✓ `stop()` с `cancelled:false` не снимает «busy» в окне.

Порядок: 38 → 39 → 40 → 41 → 42 → 43 → 44 → 45 → 46. 38 — маленький, и его ошибка видна на ноутбуке сейчас; 39
чинит ноутбук; 40 — небольшой и виден сразу; 42 — самый большой; 43 (трей) и 44 (ускорение для всех моделей) — по
слову пользователя перед Strata; 46 (KTransformers) закрыт замером 46.1 (2026-11-14); 47 (рисование с Hugging Face)
— по слову пользователя 2026-11-15, затем 48 (видео с Hugging Face и «Студия»), потом 49 (видео по видео, образцам
и звуку; звук в ролике) — с 2026-11-18 он разошёлся по этапам 52 и 59, а дальше идут этапы 50–61 в порядке из «Плана
2026-11-18». Живая проверка на настоящих моделях — в конце этапа, по слову
пользователя и после `nvidia-smi`; весь pytest — один раз в конце этапа (Правило 4). Пункты аудита — между этапами,
по слову пользователя.

### Исправление 0.1.12: модели, которые не запускались

Найдено 2026-11-14 в AFO 0.1.11 пользователя (его снимок: «Модель не запустилась» у Qwen3.8-27B RVN Q8_0). llama-swap
пишет только «upstream command exited prematurely», и AFO гадало: «файл повреждён, слишком новый или не помещается».
Слова самого llama.cpp — в журнале модели, который держит llama-swap (`/logs/stream/<id>`; адрес `/upstream/<id>/…`
модель запускает — его не трогать): у Qwen3.8 RVN — `invalid argument: --no-mmap` (b11899 заменила флаг на
`--load-mode`, а `--help` о нём молчит — `match_build` 42.1 его не снял), у Kimi-Linear-48B — «V cache type q8_0 with
block size 32 does not divide n_embd_head_v=72» (голова V — 72), у gemma3:4b и qwen3.5 из Ollama — «key not found» и
«wrong array length» (свой формат Ollama). Пробный запуск убрал последние три, перебрав контексты зря.

- 0.1.12 ✓ (по слову пользователя «сделай полный исправление с patch note», версия — 0.1.12 по его выбору: 0.1.11
  читает версию только тремя числами). А — настоящая причина: `llama_config.said(url, id)` читает журнал модели
  `LOG_READ_S` (поток ждёт новых строк — что пришло, то и есть) и `cause()` берёт строку после последнего старта
  (`llama_server: initializing`), самую говорящую по `CAUSES` (флаг → кэш → файл → память → прочее), первую своего
  рода; её слова идут за «exited prematurely» — в чате и проверке (`openai_compat`), в проверке подбора
  (`Tuner._load`); пробный запуск не уменьшает настройки, когда они «безнадёжны» (`hopeless`: флаг, кэш, файл), и
  пишет их; `common/plain_errors.py` — три правила раньше общего: «Сборка llama.cpp не знает флаг из команды модели»,
  «Сжатие KV-кэша не подходит модели», «llama.cpp не читает этот файл модели» (Ollama, модель новее сборки). Б —
  флаги, убранные молча: `match_build` пишет известные переименования (`RENAMED`: `--no-mmap` → `--load-mode none`,
  `--mlock` → `mlock`, `--mmap` → `mmap`) и снимает прочие незнакомые сборке флаги со значением — только в командах
  её llama-server и только когда её `--help` прочитан целиком (`WHOLE`: `-m`, `-c`, `--host`, `--port`; разбор b11899
  — 417 флагов, ни одного пропущенного); `unknown_flags` — что не так; `Installer.fit_to_build` — при старте хаба, под
  замком писателей, с копией, llama-swap не принял — копия назад. На конфиге пользователя (в памяти, без записи) —
  ровно одна правка: `qwen27b-q8`, `--no-mmap` → `--load-mode none`. В — сжатие кэша по модели:
  `llama_memory.quantized_cache` (блоки по 32 должны делить `key_length` и `value_length`) — установщик пишет f16,
  подбор не меряет сжатые, заготовки окна дают f16, оценка в «Запуске» — ошибка с объяснением до записи. Тесты —
  `test_why_a_model_did_not_start_in_llama_cpps_own_words`, `test_why_a_local_model_did_not_start_in_plain_words`,
  `test_a_model_llama_cpp_cannot_read_is_not_tried_smaller`, `test_flags_a_build_took_away_without_a_word`,
  `test_the_commands_are_fitted_to_the_build_when_the_hub_starts`,
  `test_a_model_a_quantized_cache_does_not_fit_is_measured_with_f16`, `test_this_computer_against_a_model`,
  `test_faster_or_better_for_a_local_model`.

### Исправление 0.1.13: глубина размышлений, которую берёт сама модель

Найдено 2026-11-14 после 0.1.12 (снимки пользователя: Qwen3.8-27B RVN Q8_0 загрузилась и не ответила, на второе
сообщение — «HTTP 500 … Jinja Exception: Unexpected reasoning effort max»). Хаб отдавал llama.cpp глубину чата как
есть (`reasoning_effort`), а шаблон чата Qwen3.8 (RVN, и Flash-Next в llama.cpp — у того «high» сначала становится
«xhigh») берёт только `xhigh`, `medium`, `low`, на прочие — исключение; «высокая» и «максимальная» так не работали.
Первое сообщение пришло во время загрузки: llama-swap уже ответил 200 ради хода загрузки и отдал отказ модели после
него как есть — JSON без `data:`; хаб такие строки пропускал, ответ был пустым и без ошибки (повторено на стенде:
копия llama-swap v267 на своём порту, поддельный llama-server на Python).

- 0.1.13 ✓ (по слову пользователя «теперь нужно делать так чтобы глубина рассуждения была которую имеет сама модель»).
  А — уровни модели: `llama_config.template_efforts` — слова в скобках проверки `reasoning_effort … in (…)` шаблона,
  в именах хаба (`common/efforts.py`: `EFFORTS`, `own_efforts`, `nearest_effort` — перенесён из `cloud_openai`);
  `efforts_now`/`model_efforts` — шаблон, который запускает команда: `--chat-template-file`, иначе
  `--chat-template`, иначе из заголовка файла модели (`tokenizer.chat_template`, после словаря — несколько МБ), без
  Jinja (`--no-jinja`) — никаких; файл читается раз, пока не изменились размер и время (`_TEMPLATES`), в потоке. На
  конфиге пользователя — 19 моделей за 1,5 с, из кэша 4 мс; ограничены пять Qwen3.8 (`low`, `medium`, `xhigh`),
  остальные шаблоны уровней не называют. Б — хаб: провайдер llama-swap на этом компьютере (`efforts`, как `gate`)
  кладёт уровни в `capabilities.efforts` и перед каждым ответом спрашивает модель ближайший уровень не выше
  выбранного («максимальная» → `xhigh`, «высокая» → `medium`, псевдонимы llama-swap тоже); у OpenRouter —
  его `supported_efforts`, у OpenAI — таблица `MODELS`; Gemini, Claude и Claude Code переводят любой из пяти сами —
  у них все пять. В — окно: меню «Глубина» и лист «Настройка моделей» предлагают уровни модели
  (`presenter.model_efforts`), кнопка и сообщение — ближайший (`App._depth`), выбор человека остаётся для следующей
  модели. Г — отказ после хода загрузки: строка JSON с `error` вне `data:` — ошибка (`_refusal`), как ответ 500;
  `plain_errors` — «Шаблон чата модели не принял запрос». Тесты — `test_the_reasoning_depths_a_models_chat_template_takes`,
  `test_each_models_depths_from_its_file_or_its_template_file`,
  `test_a_local_model_is_asked_only_the_depths_its_template_takes`,
  `test_a_refusal_after_the_loading_banner_is_an_error_not_an_empty_answer`, `test_openrouter_takes_each_models_efforts`,
  `test_the_catalog` (OpenAI), `test_a_chat_template_that_refuses_in_plain_words`,
  `test_the_depth_menu_offers_what_the_model_takes`.

### Открытое из аудита внутренних ошибок 2026-11-30

Слово пользователя 2026-11-30: «изучи проект и найди внутрений ошибки который не было найдино и запишино в
докумаентации», затем «Да, запиши». Аудит — только поиск: в коде ничего не менялось, ни одна находка не исправлена.
Читалось то, чего не читали пять аудитов того же дня (агенты, «Чаты», «Проекты», «Настройки», «Студия» — они в своих
ветках `claude/audit-agent-mode-cb844e`, `claude/chat-mode-audit-5b7824`, `claude/project-mode-audit-d7e9a2`,
`claude/project-setup-audit-1bbff4`, `claude/studio-mode-audit-6590a5`): «Цель», запуск и подбор локальной модели,
установка моделей, терминалы и «Песочница», ядро хаба, внешние подключения, боковые модули агента, копии базы и журналы
сбоев. Каждая находка сверена с `TechDoc.md`, `DirectorIssues.md` и текстом этих пяти аудитов: записанное раньше сюда не
вошло.

Как проверялось: семь частей — семью параллельными проходами, восьмая — мной; пробы — временные файлы тестов на хабе
тестов (изоляция `isolated_data_dir`, подставные модели и серверы из `tests/fake_*.py`, настоящие ConPTY, git, watchdog,
Edge без окна) и скрипты во временной папке сессии; в репозиторий они не вошли. Пометка «(запуск)» — находка повторена
пробой, «(чтение)» — только чтением кода. Главные находки каждой части перечитаны мной по коду. Настоящие модели,
llama-swap, Claude Code, Telegram, Hugging Face и окно пользователя не запускались. Номера строк — на коммите `3a4fdee`:
перед исправлением каждое место смотреть заново. Всего 67 находок (ВО1–ВО67), 57 — «(запуск)». Каждая — отдельное
исправление по слову пользователя: план без кода, падающий тест, правка (Правила 1 и 3). DirectorIssues — проблемы
80–124.

Не читалось: экраны QML и большая часть `app/ui` (кроме `goal_view.py`, `schedule_view.py`, частей `model_setup.py`,
`rewrite.py`, `ghost.py`), `hub/ffmpeg.py`, `hub/audio_cpp.py`, `vscode/test`. Прочитано без находок:
`hub/torch_engines.py`, `hub/release.py` (сверх Н16–Н23), `hub/export.py`, `hub/stats.py`, `installer/build.py`,
`installer/afo.iss`.

Копии базы, снимок страницы, состояние, журнал сбоев:

- ВО1 ✓ (запуск) Копия базы пустая, а восстановление стирает базу, когда в пути к папке данных есть `#`.
  `backup._read_only` (`hub/backup.py` 49) строит адрес `file:{path.as_posix()}?mode=ro` без кодирования: `#` начинает
  фрагмент URI, SQLite открывает путь до `#` (и создаёт там пустой файл — `mode=ro` тоже потерян). `back_up` и копия
  перед миграциями (`migrate_keeping_a_copy`) пишут пустую базу; `restore` проверяет пустой файл («ok»), сохраняет
  «прежнюю базу» тоже пустой и кладёт пустую на место настоящей. Проба: папка `AFO #2/data`, база на 100 строк — копия
  4096 байт без таблиц, после `restore` база 4096 байт, `replaced-…db` пустая, рядом лишний файл `AFO`. Путь с `%25` —
  «unable to open database file» (копий нет, только строка в журнале). Тот же адрес в `autostart.kept_hub_port`
  (`hub/autostart.py` 478: хаб не помнит порт, на который переехал, и при каждом старте создаёт лишний файл) и в `speak`
  (`hub/__main__.py` 448: язык консоли). `tests/conftest.py` для того же пишет `as_uri()`.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 1.1 (`9c0b489`).
- ВО2 ✓ (запуск) `page_snapshot` и `page_check` показывают модели секретный файл и любой файл с диска.
  `snapshot.page_file` (`hub/snapshot.py` 105–120) проверяет только сам HTML-файл; страница, открытая как `file://`,
  грузит вложенные рамки и картинки по любому `file:`-адресу, а прокси в никуда (`NOWHERE`) файлов не касается. Картинка
  уходит модели, в том числе облачной, без вопроса (`_page_snapshot`, `hub/chat.py` 1419–1435: «nothing to ask»). Проба:
  Edge без окна, проект с `.env` (для хаба секретный: `secret_file` — истина) и `page.html` с двумя `<iframe>` — на PNG
  читается строка из `.env` и строка файла вне проекта. Кому доступно: модели, которая может записать HTML-файл (копия
  задачи, «Доверенный»), или готовой странице из чужого репозитория. Нарушает D10 («файлы с секретами — никогда»).
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 2.1 (`5f5723e`).
- ВО3 ✓ (запуск) Чужая программа на порту llama-swap, которая отвечает 200 не тем JSON, глушит строку состояния.
  `llama_swap_sample` (`hub/system_status.py` 140–147) ловит только `httpx.HTTPError`: `response.json()` на HTML даёт
  `JSONDecodeError`, на JSON-списке — `AttributeError`. `StatusMonitor._loop` (213–218) пишет «status sample failed» со
  стеком каждые 2 с, `system.status` не уходит ни разу: в окне нет видеокарты, памяти и подсказки «порт занят программой
  …» (23.4), журнал `hub.log` за часы вытесняет всё остальное. Программа, отвечающая 404, обрабатывается верно. Проба:
  `MockTransport` со страницей — 8 сбоев за 0,5 с, событий 0, `latest` — `None`.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 3.9 (`bfce09e`).
- ВО4 ✓ (запуск) Второй запуск AFO пишет ложный сбой работающего окна. `app/__main__.py` зовёт `watch_for_crashes` (41)
  до проверки «одно окно» (51–54): `crashes.watch` → `_verdict` (`common/crashes.py` 63–75) видит запись faulthandler
  первого, живого окна (Windows пишет и пойманное исключение 0x800706be — слова самого модуля) без отметки конца и пишет
  `=== crashed at …`. «Проверить систему» показывает сбой, которого не было. Проба: первое окно живо, после второго
  запуска `crashes.found` вернул сбой. Родственно Н21 (смена языка), причина другая.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 10.1 (`0b94215`).

Замечено рядом, не проверено: `models_home` (`common/paths.py` 114) решает «папка программы не для записи» через
`os.access(…, W_OK)`, а он для папок Windows всегда истина (проба: `C:\Program Files` и `System32` — True) — запасной
путь не сработает никогда; при `PrivilegesRequired=lowest` установщика случай редкий. Несколько мостов `python -m hub
mcp` пишут один `hub-mcp.log`: смена файла на 5 МБ на Windows не удастся, пока его держит другой мост.
Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 10.4 (`6fd6c3f`) — оба; первое подтверждено тестом.

«Цель» (`hub/goals.py`, `hub/judge.py`, `hub/guard.py`, `hub/checkpoints.py`):

- ВО5 ✓ (запуск) «Пауза» и «Снять», нажатые во время проверки, не держатся. `_turn_ended` (`hub/goals.py` 1219–1242)
  после команд критериев и судьи перечитывает цель, но статус не смотрит; `_turn` (1712–1734) начинает ход без проверки
  статуса (она есть только в `_turn_later`, 1746); `_checked` (1686–1688) пишет `blocked` или `achieved` поверх
  `cleared` и обнуляет `ended_at`. «Стоп» в эту минуту тоже ничего не делает: у чата нет прогона. Проба: пауза во время
  проверки — 202 `paused`, затем новый ход, `turns_used` 2; «Снять» — `cleared`, после проверки `blocked` с `ended_at`
  NULL, новая цель — 409.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 3.4 (`cd3cbe9`, маршрут «Стоп» — `21ada9e`).
- ВО6 ✓ (запуск) Цель в «Песочнице», чью копию не удалось создать, откатывает настоящий проект без вопроса. `_back`
  (1332–1334) считает «это файлы копии» по одному режиму чата, а при `sandbox_broken` `tool_projects` (`hub/chat.py`
  1987–2000) отдаёт сам проект: точка «начало цели» и `checkpoints.restore` работают по нему, карточки нет. Сломанная
  копия делает путь почти верным: записи отказаны, проверка трижды падает одинаково, сторож идёт назад. Проба: непустая
  папка на месте копии — `continue, investigate, investigated, rolled_back`; новый файл человека в проекте удалён, его
  правка `README.md` возвращена, `/v1/approvals` пуст. Условие — ВО35.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 1.4 (`f628b74`).
- ВО7 ✓ (запуск) Сторож «один файл три хода подряд» срабатывает на обычной работе и стирает её. `guard.failing`
  (`hub/guard.py` 78–80) считает невыполненные критерии-команды: с одним критерием (pytest) число стоит на 1 до самой
  цели, и третий ход с тем же файлом — расследование (`thrashing` 110–119, `signal` 143–145); после него следующая
  незаконченная проверка — `blocked`, в «Песочнице» — откат к последней точке сам. Проба: один критерий, работник
  дописывает `work.txt` каждый ход — `continue, continue, investigate, investigated, rolled_back`, файл удалён. Описание
  сторожа и тест этот сигнал называют, а такого итога — нет: нужно слово пользователя.
  Сделано 2026-12-03: «План исправлений ВО1–ВО67», шаг 1.5 (`fc7efa5`).
- ВО8 ✓ (запуск) Второй откат уходит за принятый этап, а этап остаётся «готов». Точка используется один раз (`_point`,
  1282–1287; `_go_back`, 1365–1367): следующий тупик идёт к предыдущей; обновляется только `goal_checkpoints`,
  `goal_milestones` держит этап `done`, его ходы свёрнуты. Проба: второй откат — «начало цели: a.txt, junk2.txt —
  удалить», этап `done`, `a.txt` нет, цель `achieved`.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 1.6 (`d507c37`).
- ВО9 ✓ (запуск) «Пауза» и «Продолжить», пока ход ждёт видеокарту, ставят ход дважды. `pause` не отменяет ждущий
  `_turn_later`, `resume` (1106–1107) добавляет второй; оба по очереди проходят «активна и не занята». `_counted`,
  `_began` и сторож — на чат: конец одного хода берёт счёт и сторожа другого. Проба: в `_later` две задачи, две заметки
  `start` подряд без проверки между ними, проверка записана `investigated` не тому ходу, запись в ходу расследования
  прошла.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 3.5 (`8bd5eff`).
- ВО10 ✓ (запуск) Откат, который не получился, назван сделанным, и точка потрачена. `checkpoints.restore`
  (`hub/checkpoints.py` 112–117) пишет и удаляет по одному файлу; `OSError` (файл держит другая программа) в `_go_back`
  (1359–1371) только в журнале, `rolled_back = 1` ставится всё равно, проверка говорит «файлы возвращены к точке …» с
  пустым списком. Проба: `junk.txt` открыт в копии — путь `rolled_back`, файл на месте, точка `('start', 1)`.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 1.7 (`85d1eae`).
- ВО11 ✓ (запуск) Слова человека цели теряются, когда следующий ход не начался. `_take_steering` (1449, 1702) помечает
  слова взятыми до записи заметки; ход не начался (бюджет, отказ облака, модель пропала, чат занят, ждущий ход снят
  паузой) — заметка выброшена (1718–1719, 1746–1748, 1777–1786), после «Продолжить» работник слов не видит. Проба
  (модель выключена посреди хода): цель `blocked`, `steering` пуст, ни в одной заметке слов нет.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 1.8 (`291f192`).
- ВО12 ✓ (запуск) «Не трогать: …» обходится другим написанием пути. `_guarded` (`hub/chat.py` 1254–1255) и `guard`
  (186–195, 223–232) сравнивают сырой `path` инструмента (только слэши и регистр), а запись его разрешает:
  `src/../migrations/0.sql` и полный путь проходят — «created», отказа нет, в три попытки не идёт. Вызовы Claude Code
  сначала разрешаются (216–219), инструменты хаба — нет. Проба: оба написания записаны, `migrations/2.sql` отказан.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 2.7 (`f8712e7`).
- ВО13 ✓ (чтение) Пределы цели сверяются только между ходами: ход ограничен 30 шагами (`Limits(max_steps=TURN_STEPS)`,
  1772–1773), не минутами и токенами цели; время проверок (до 10 команд по 300 с и судья) не считается; токены
  неудачного вопроса судье не прибавляются (1566–1568 — только при успехе). Отчасти замысел (миграция: «the turns' own
  time»).
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 7.1 (`988827e`).
- ВО14 ✓ (запуск) Переименованный тест считается удалённым: `REGRESSED` без судьи, затем цель встаёт. `judge.sabotage`
  (`hub/judge.py` 204–226, `TEST_DEF` 70–71) сравнивает имена по всему diff от начала цели — переименование «удалено» на
  каждой следующей проверке; смена заголовка JS-теста и удаление публичного метода без аргументов в
  `*Tests.cs`/`*Tests.java` — тоже. Два `REGRESSED` подряд — `blocked`, после «Продолжить» — снова. Проба: `test(s)
  removed - test_one`, `- adds`, `- Dispose`. Принять переименование человеку нечем.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 7.2 (`6acda2f`, `f1392dd`).

Мельче, той же пробой: `judge.parse` принимает `{"status": "achieved", "missing_items": ["тесты не написаны"]}` как
`ACHIEVED`; `goals.read_draft` при `"criteria": 5` — `TypeError` (500 на `/goal/draft`), при `"constraints"` строкой —
ограничения по одной букве.
Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 7.3 (`ae55281`).

Запуск и подбор локальной модели (`hub/llama_config.py`, `hub/api/llama.py`, `hub/tuning.py`, `hub/resources.py`):

- ВО15 ✓ (запуск) Неудачная «Проверить запуск» возвращает старую копию всего файла. `PUT /v1/llama/models/{id}` ставит
  `state.llama_trial = (model_id, backup)` (`hub/api/llama.py` 126), и никто его не снимает — ни удачная проба, ни
  установка, ни подбор, ни `/restore`; любая следующая неудачная проба этой модели копирует файл назад целиком
  (148–157). Проба: правка ttl, проба удачна, `add_model("added")`, неудачная проба — `restored`, блока «added» нет;
  копия уже вытеснена — `FileNotFoundError` (500).
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 1.9 (`69e4612`, окно — `5e34f64`).
- ВО16 ✓ (запуск) `-ngl all` или `-ngl auto` в команде одной модели ломает список, подбор и обновление движка.
  `model_view` (`hub/llama_config.py` 479–492) делает `int(layers)` и другие `int(value(…))` — `ValueError`, а ловят
  только `ConfigError`: `GET /v1/llama/models` падает целиком (`hub/api/llama.py` 79); `Tuner.tune` (`hub/tuning.py`
  630) — рабочая задача умирает, работа навсегда «measuring», новый «Подобрать» не берётся (503); `model_efforts` и
  `model_tools` — `{}` у всех локальных; `match_build` — «не вышло: invalid literal for int()» (это — чтение). `all` и
  `auto` сборка b11899 принимает (её же `--help` в `tests/test_llama_config.py` 725–726); у флага черновика это уже
  учтено (`_layers`). Так же `-c 32k`, `-np auto`.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 3.6 (`b2777d7`, маршрут подбора и окно — `23dd346`).
- ВО17 ✓ (запуск — сторона хаба; ответ настоящего llama-swap — по знанию о нём) У модели без `metadata: context:`
  контекст не меняется и подбор не применяется. `reloaded(context=…)` (978–984) ждёт `meta.llamaswap.context`, равный
  новому значению; llama-swap отдаёт только то, что есть в `metadata:` блока, а его пишет AFO, не человек. Свой конфиг:
  смена контекста — 15 с и 502 «llama-swap не принял правку (ещё не перечитал файл) — конфиг возвращён»
  (`hub/api/llama.py` 120–125); каждый подбор — «модель не запустилась» (`hub/tuning.py` 829–832). `FakeLlamaSwap`
  тестов сам выдумывает `meta.context` из команды и это скрывает.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 4.1 (`8e5d749`).
- ВО18 ✓ (запуск) Проба сразу после записи без смены контекста судится по старому файлу. При `context=None` `reloaded`
  возвращается сразу (984), до того как llama-swap перечитал файл (подбор ждёт `WATCH_S`, путь окна — нет): проба в
  первые ~2 с встречает «group is shutting down», и хорошая правка возвращается (149–152); если ещё отвечает прежняя
  загруженная модель — ложное «ok». Проба: `reread_s = 2`, `gpu_layers: 40` «проверен» за 0,03 с, проба — 500,
  `restored`.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 4.2 (`807d8fb`).
- ВО19 ✓ (запуск) В рукописной `cmd: |` строки-комментарии и переносы `\` читаются и правятся как настоящие. `_command`
  (235) склеивает все строки; первое совпадение флага выигрывает, новый флаг дописывается в «домашнюю» строку (239,
  597–616). llama-swap строки с `#` выбрасывает, а `\` в конце считает переносом (по знанию о его `SanitizeCommand`).
  Проба: строка `# -c 8192 -ngl 20` над настоящей — лист показывает 8192 и 20, сохранение правит комментарий и
  `metadata.context`, говорит «записано», llama-server идёт с прежним; строки с `\` — новый флаг после обратной черты,
  модель не запускается. Повторные флаги (llama.cpp берёт последний, AFO правит первый) — чтение.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 4.3 (`fb304ac`).
- ВО20 ✓ (запуск) Переписывание строки команды портит экранированные кавычки. `_TOKEN` (88) делит
  `"{\"enable_thinking\":false}"` на два слова, сборка обратно (424 `match_build`, 611 `_set_flag`, 640) ставит между
  ними пробел: ключ становится `" enable_thinking"` — модель запускается, настройка молча не действует. Достаточно
  «Обновить движок» или правки любого флага той же строки. Сама AFO таких строк не пишет.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 4.4 (`6f9bc7c`).
- ВО21 ✓ (запуск) Выход из AFO, пока подбор проверяет записанные настройки, оставляет их непроверенными и без следа.
  `Tuner.stop` (481–487) отменяет задачу между `llama_config.write` и вердиктом проверки (827–831): настройки не
  возвращены, в `tune.results` ничего, следующий старт ничего не перепроверяет. Проба: в конфиге ubatch 2048 и threads
  16, результаты `{}`.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 4.5 (`92030af`).
- ВО22 ✓ (запуск) Апостроф в пути профиля Windows делает конфиг мастера неверным YAML. `engines.write_config`
  (`hub/engines.py` 62: `llama_server: '"{server}"'`) и обновление (`hub/setup.py` 217–218) кладут путь в одинарные
  кавычки YAML, не удваивая `'` (`strata_block` удваивает). Пользователь `O'Brien`: llama-swap не читает конфиг и не
  стартует; при обновлении — работа «done», конфиг сломан к следующему запуску. Проба: PyYAML — `ParserError`.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 4.6 (`4c1be81`, `2ee5826`, `a4d3334`).
- ВО23 ✓ (запуск) Конфиг с BOM, первая строка которого `models:` или `macros:`, не понят: `^models:` (140) не совпадает
  со строкой, начатой `\ufeff`, все чтения — `encoding="utf-8"`. Лист запуска и установка: «в config.yaml нет раздела
  models»; с `macros:` — макрос llama-server не найден. Так сохраняют PowerShell 5.1 и старый Блокнот.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 4.6 (`4c1be81`, `2ee5826`, `a4d3334`).
- ВО24 ✓ (запуск с подставными функциями Strata) Две проверки ресурсов разом начинают две установки Strata в одну папку.
  В `resources.strata_check` (`hub/resources.py` 147–171) между «уже качается?» и `create_task` — три перехода в поток.
  Повод: `app/ui/setup_view.py` 372–377 зовёт `load()` и открывает мастер, чей `WizardSheet.qml` 13 (`onAboutToShow`)
  зовёт `load()` снова. Ущерб на диске (одна удаляет папку другой) — чтение.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 4.7 (`59b6914`, `0cdc6f8`).

Мельче: `app/ui/model_setup.py` 328, 390–393 — ttl показан в минутах с округлением до 0,1: любой ttl, не кратный 6 с,
при открытии «изменён» и переписывается любым сохранением (100 → 102, 500 → 498, 2 → убран). Сделано 2026-12-01: шаг 4.7
(`0cdc6f8`).

Установка моделей (`hub/model_install.py`, `hub/hf.py`, `common/gguf.py`, `hub/api/install.py`):

- ВО25 ✓ (запуск) Отмена установки, чей блок уже в `config.yaml`, удаляет файлы и оставляет блок. `cancel` (2081–2096),
  ветка `hf.Cancelled` в `_run` (2225–2229) и `forget` (2106–2113) считают, что у неустановленной работы в конфиге
  ничего нет, и `_withdraw` не зовут. Блок есть в трёх случаях: хаб перезапущен на «записываю в llama-swap» или «пробном
  запуске» (строка становится `paused`, `start` 698–705), проба отложена чатом (`trialwait`), сбой после `_configure`.
  Проба: строка `trial` → настоящий `Installer.start()` → `paused` → «Отменить» — `cancelled`, файла нет, блок в
  конфиге, модель включена в `/v1/models` и не запускается, «Удалить» — 409 «ещё не установлена», повторная установка —
  второй блок `…-2`.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 1.10 (`763df59`).
- ВО26 ✓ (запуск) «Добавить» модель с диска — 500, пока есть хоть одна установка Strata. `add_local` (1911–1912) берёт
  `r["files"][0]` у каждой строки, а `install_strata` пишет `files = "[]"` (1874): `IndexError`, `hub/api/install.py`
  252–258 ловит только `InstallError` и `ConfigError`.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 5.1 (`4b12b6b`).
- ВО27 ✓ (запуск) Остановка хаба при двух установках в очереди начинает следующую загрузку. `stop` (808–824) ставит
  отмену идущим; `_work` (2166–2183) помечает работу паузой и берёт следующую `queued` с новым событием;
  `wait_for(self._task, 10.0)` истекает, а поток `hf.download` не отменить. Проба: `stop()` — 10,0 с, первая `paused`,
  вторая `downloading`, файл докачан через 16 с при строке «загружается». По выводу (отдельный скрипт): `asyncio.run`
  ждёт такой поток до 300 с, и `hub.lock` всё это время занят — новый хаб «already running».
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 5.2 (`30f0d13`).
- ВО28 ✓ (запуск на подставном Hugging Face) Имя файла репозитория с обратными чертами или диском пишется вне папки
  модели. `_dest` (2957–2961) для всех файлов без `tree` делает `folder / path.name`, разобрав имя как POSIX:
  `..\..\x.gguf` и `C:\dir\x.gguf` — одно «имя»; то же соединение в `_configure` (2428–2430); `hf.variants` (`hub/hf.py`
  372–386) берёт любое имя на `.gguf`. Проверка есть только у ветки `tree`. Проба: `..\..\..\escape-Q5_K_M.gguf` —
  статус `done`, файл вне выбранной папки, в конфиге `-m …/../../../escape-Q5_K_M.gguf`. Не проверено, отдаёт ли такие
  имена настоящий Hugging Face (git их допускает).
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 2.6 (`1e39d04`).
- ВО29 ✓ (запуск) Один странный заголовок GGUF ломает весь поиск моделей на дисках. `common/gguf.py` 76–80 (массив:
  `seek(size*count)`, вложенные массивы — рекурсия), 122–126 (`int(value)`), 232–236 (деление) дают `ValueError`,
  `RecursionError`, `ZeroDivisionError` — не `GGUFError`; ловят только `GGUFError` и `OSError` (`hub/model_scan.py`
  85–88, `hub/model_install.py` 895–900, 1906–1909, 2903). «Найти модели на компьютере» — «failed» с сырой ошибкой
  Python и пустым списком; страница репозитория — 500. Массив с огромным счётчиком читается по одному значению до конца
  файла: 24 МБ — 17 с и 194 МБ памяти.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 5.3 (`d82e7c5`).
- ВО30 ✓ (запуск) Файл модели-черновика остаётся навсегда, если модель, которую он ждёт, удалена: `prune_drafts`
  (1123–1126) фильтрует `helped` по моделям конфига, а `waiting` — нет; `remove` (2115–2144) `_drafts` не трогает. От
  сотен МБ до нескольких ГБ в `models\drafts`, кнопки нет.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 5.4 (`3d437a5`).
- ВО31 ✓ (запуск) «Пауза», пока модель ждёт движок, снимается за две секунды: `pause` (1977–1978) для `queued` только
  пишет `paused`, а `_engine_wait` (2252–2257) каждый такт пишет `queued` обратно; модель ставится, когда движок готов.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 5.4 (`3d437a5`).
- ВО32 ✓ (чтение) Проверка места смотрит не тот диск: `_check_room` (3020–3022) меряет `folder.anchor` — папка-ссылка на
  другой том судится по своей букве; архивы движка картинок (идут в `engines_home()/downloads`) и общие части на другом
  диске считаются против диска модели (`_left`, 3002–3013).
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 5.5 (`fbc43a2`).
- ВО33 ✓ (чтение) Два пути отвечают 500 вместо слов, когда Hugging Face недоступен: действие `sound`
  (`hub/api/install.py` 283–286) ловит только `InstallError`, а `hf.files` бросает `hf.HubError`; `response.json()` на
  ответе 200 не в JSON (страница входа сети) — `ValueError` (`hub/hf.py` 162–164), `catalog`, `search`, `repo` ловят
  только `HubError` и `InstallError`.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 5.6 (`5998ebc`).

Терминалы, «Песочница», карточки, связи (`hub/sandbox.py`, `hub/terminals.py`, `hub/processes.py`, `hub/cards.py`,
`hub/links.py`):

- ВО34 ✓ (запуск) Файлы, которые прячет `.gitignore`, не доходят до проекта и пропадают с копией. `sandbox.changes`
  (`hub/sandbox.py` 264) — `git add -A` и diff с базой: игнорируемых файлов в списке нет; `apply` (360–387) копирует
  только список, затем `discard` (385) — `git worktree remove --force`. Модели и окну об этом не говорится; инструмент
  записи отвечает «in the sandbox: the user sees the diff and applies it». Проба: в копии `secret.txt`,
  `build/result.txt` (оба игнорируются) и `docs.md` — в списке и в `applied` только `docs.md`, копия удалена. Пропускать
  `node_modules` и кэши — замысел; молчаливая потеря `.env`, `dist/` — нет.
  Сделано 2026-12-03: «План исправлений ВО1–ВО67», шаг 1.2 (`78b9513`).
- ВО35 ✓ (запуск) «Песочница» чата может сломаться навсегда: «already exists». `discard` (466–471) делает
  `shutil.rmtree(path, ignore_errors=True)` — занятое остаётся; `ensure` (110–118) зовёт `git worktree add` в оставшуюся
  папку — отказ; записи и команды чата отказаны (`sandbox_broken`), `changes` говорит `exists: False` — в окне нет ни
  строки, ни «Отбросить». А: сервер, запущенный моделью в копии, держит файл, человек жмёт «Применить» или «Отбросить».
  Б: «Отбросить» посреди хода (`hub/api/sandbox.py` 108–116 его не откладывает, а «Применить» — откладывает, 74–77), ход
  пишет ещё файл. Проба А: процесс держит `server.log` — `apply` «успех», ветки и worktree нет, `ensure` — `SandboxError
  … already exists` и после смерти процесса. Ведёт к ВО6.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 1.3 (`2bab90e`, окно — `f46045b`).
- ВО36 ✓ (запуск) «Применить» — не «всё или ничего» при сбое записи, и ответ 500. Запись — простой цикл (375–380):
  `OSError` у `write_atomic` или `unlink` (файл занят, «только чтение») останавливает его на середине; маршрут ловит
  только `SandboxError` (`hub/api/sandbox.py` 78–81, 89); отложенное применение — только строка в журнале, события
  `sandbox.apply_failed` нет. Проба: три файла, `b.txt` «только чтение» — `PermissionError`, `a.txt` новый, `b.txt` и
  `c.txt` старые. Родственно проблемам 59 и 61 «Проектов», путь другой.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 1.11 (`2eb9190`).
- ВО37 ✓ (запуск) Проект убран из AFO — его терминалы работают, а закрыть их нечем. `DELETE /v1/projects/{id}`
  (`hub/api/projects.py` 101–110) терминалы не останавливает, `004_terminals.sql` — `ON DELETE SET NULL`, окно
  показывает терминалы только по проектам (`app/ui/terminals.py` 286). Папка, добавленная снова, получает новый id. Так
  же `_remove_run` полигона (`hub/proving.py` 501–511). Проба: терминал `running`, `project_id` — None, процесс оболочки
  жив.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 6.1 (`24d7566`).
- ВО38 ✓ (запуск) Карточку проекта нельзя подтвердить и прочитать: у `cards.snapshot` нет защиты. (а) Без `git` в PATH
  `projects.git` даёт `FileNotFoundError` (`_head_sha`, `hub/cards.py` 277–279; `git_log` в `gather`, 198): черновик —
  «internal error», `PUT …/card` — 500; остальной хаб это терпит (`is_repo`). (б) Файл зависимостей неожиданной формы
  (`package.json` = `[]` или `null`) — `AttributeError`/`TypeError` в `facts` (247–259, 224–232; ловится только
  `ValueError`, 267): после подтверждения каждый `GET …/card` — 500.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 6.2 (`b42c518`).
- ВО39 ✓ (запуск) Программа, которую команда отвязала, переживает терминал и хаб. `stop_tree` (`hub/processes.py`
  311–328) идёт по родителям; терминалы не в `winjob.Job` (`hub/terminals.py` 129–146). `Start-Process -WindowStyle
  Hidden …` — терминал «код 0», процесс жив после `TerminalManager.stop()`. Обещание модуля «ничто запущенное хабом его
  не переживает» не держится; может быть признано пределом замысла.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 6.3 (`38dd340`).
- ВО40 ✓ (запуск) Поиск связей принимает `//` в файлах зависимостей за путь. `PATHLIKE` (`hub/links.py` 52, 114): `//
  indirect` в go.mod, ключ `"//"` в package.json, комментарий в build.gradle дают `raw == "//"` — он «абсолютный» и
  после `rstrip` становится `.`, то есть рабочей папкой хаба: проект, в котором она лежит, получает «A/go.mod:N
  указывает на папку B». `//слово` становится UNC-путём, и `_inside` зовёт для него `.resolve()` — обращение в сеть
  (задержка не мерилась).
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 6.4 (`c64cfab`).
- ВО41 ✓ (чтение) «Остановить процесс» может убить сам хаб через предка: отказ только при `pid == свой`
  (`hub/api/processes.py` 36–38), а `stop_tree` (317) сначала завершает потомков; окно — родитель хаба (`hub/locate.py`
  79–95). Случай — папка AFO добавлена проектом.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 6.5 (`c18df6e`).
- ВО42 ✓ (запуск) Оболочка `cmd` портит кавычки команды: `subprocess.list2cmdline` (`hub/terminals.py` 69–72, 234) пишет
  `\"`, cmd.exe этого не понимает — `echo "a b"` печатает `\"a b\"`, путь с пробелом в кавычках не запускается. Окно cmd
  не просит: только `shell="cmd"` в API или компьютер без PowerShell.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 6.6 (`618f682`).

Замечено рядом (чтение): удаление идущей попытки полигона убирает чат, не дожидаясь конца хода (`ProvingMissing` в
журнале); `_remove_tree` молча оставляет копию, если в ней ещё работает программа.

Ядро хаба (`hub/__main__.py`, `hub/secret_filter.py`, `hub/approvals.py`, `hub/locate.py`, `hub/secrets.py`):

- ВО43 ✓ (запуск; последствие для следующего запуска — чтение) Хаб не завершается, пока открыта карточка разрешения
  Claude Code. `POST /v1/shutdown` только ставит `should_exit`; uvicorn (`hub/__main__.py` 104–114: нет
  `timeout_graceful_shutdown`) закрывает приём и ждёт запросы в работе, а запрос `approval_prompt` (`hub/mcp_server.py`
  319) ждёт ответа человека до 24 ч; то, что его оборвало бы (`chat.stop()`, `claude_code.stop()`), стоит в уборке после
  ожидания (`hub/server.py` 350–394). Так же вопрос AskUserQuestion. Проба на живом uvicorn: через 15 с после
  `/v1/shutdown` хаб не слушает, поток жив, карточка `pending`. Процесс держит `hub.lock` и `hub.json`: следующий хаб
  выходит на замке (`hub/locate.py` 166), окно — «хаб не запустился за 30 с». `python -m hub stop` печатает «Хаб
  остановлен», как только `/v1/health` замолчал (167–173).
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 3.1 (`d9b4470`, `b0750d0`).
- ВО44 ✓ (запуск) Фильтр секретов держит весь хаб на длинной строке из букв, цифр, `_`, `.`, `-`. В `ASSIGNMENT`
  (`hub/secret_filter.py` 63–70) часть имени `[A-Za-z0-9_.\-]*(?:secret|token|…)` перебирается с каждой позиции — время
  квадратичное; `re` держит GIL. Зовётся в цикле событий: `_cut(clean(output))` (`hub/tools.py` 266 — фильтр до
  обрезки), каждая строка журнала, остальные тексты для модели. Мой замер: строка из 4, 8, 16 тыс. шестнадцатеричных
  знаков — 0,41, 1,61, 6,47 с; `read_file` на такой строке — те же секунды стоит весь хаб; 100 тыс. — минуты.
  `read_file` длину строки не ограничивает (предел файла 2 МБ).
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 3.2 (`4bb1e14`).
- ВО45 ✓ (запуск) Длинная команда в одну строку держит хаб в очереди разрешений, и снова при каждом списке. Последняя
  ветка `OPAQUE` (`hub/approvals.py` 103–112: `(?=[^\n]*\b(?:exec|eval|…)\b)[^\n]*(?:b64decode|…)`) смотрит до конца
  строки с каждой позиции; зовётся из `grant_key` (345) и дважды на строку из `_row` (533–534) в `pending()` и
  `blocked()`. Проба: строка 8 тыс. знаков — `ask` 4,95 с, один `GET /v1/approvals` — 2,25 с; 16 тыс. — 20,5 и 8 с.
  `DESTRUCTIVE` и `NETWORK` — около 1 мс.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 3.3 (`c0cabf7`).
- ВО46 ✓ (запуск — сторона очереди; с настоящим Claude Code не проверено) «Всегда в проекте» на правке позволяет Claude
  Code писать в любое место диска. `rule_key` (358–364) даёт `write` для любого инструмента записи, `covered` (616–622)
  на путь не смотрит; у `Write` и `Edit` Claude Code пути полные; `hub_data` смотрит только команды. Подпись правила —
  «Разрешить все правки файлов в «проект»». Проба: после ответа `scope=project` запись по полному пути вне проекта из
  другого чата проекта — сразу `allowed`, `auto`, решил `hub`.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 2.5 (`acb125c`, карточка — `a127a2b`).
- ВО47 ✓ (запуск) Вторая копия AFO принимает хаб первой за свой. `hub_address` (`hub/locate.py` 48–57) без своего
  `hub.json` берёт порт по умолчанию, `probe` (60–69) принимает любой хаб, чей `/v1/health` говорит `localchat-hub` (он
  не говорит, чья папка данных, `hub/api/system.py` 24–33): свой хаб не запускается, свой `app.token` чужому не подходит
  — «нет токена приложения» или 401 на каждом запросе. У автора не видно: 8765 держит Docker. Родственно проблеме 51,
  причина другая.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 10.2 (`75721d1`).
- ВО48 ✓ (чтение) Без рабочего хранилища секретов Windows хаб держит ключи в памяти и никому не говорит:
  `default_secret_store` (`hub/secrets.py` 179–192) молча даёт `MemorySecretStore` (одна строка журнала); консольные
  команды это проверяют и отказывают (`hub/__main__.py` 300, 345), хаб и `/v1/connections` — нет: ключ показан «задан» и
  пропадает после перезапуска.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 10.3 (`99a7dad`).

Внешние подключения (`hub/openai_proxy.py`, `hub/api/openai.py`, `hub/mcp_client.py`, `hub/claude_code.py`, редактор
окна):

- ВО49 ✓ (запуск) Ctrl+I и серый текст берут позиции Qt (UTF-16) как индексы строки Python. `app/ui/rewrite.py` 105,
  116, 147, 179 (и `lines_of`, 38), `app/ui/ghost.py` 140, 143: каждый знак выше U+FFFF (смайлик) до выделения сдвигает
  срез на один; `finder.py`, `highlighter.py`, `mentions.py` переводят, эти два — нет. `accept()` сверяет тот же
  неверный срез дважды, защита «текст изменился» проходит. Проба (настоящий `QTextDocument`): файл `# 😀 smile\ndef
  f():…`, Ctrl+I на второй строке — модели ушло `'ef f():\n'`, заменено настоящее `'def f():'`: первая буква потеряна,
  лишний перевод строки; серый текст — подсказка для следующей строки вставлена у курсора.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 8.1 (`4042ed3`).
- ВО50 ✓ (запуск — сторона хаба; отказ Gemini — по знанию о его API) Адрес `/v1/openai` → Gemini или Vertex: результат
  инструмента уходит с пустым именем функции. `to_hub_messages` (`hub/openai_proxy.py` 69) берёт `m.get("name", "")`, а
  у сообщения `role: "tool"` OpenAI есть только `tool_call_id`; имя в предыдущих `tool_calls` не ищется →
  `functionResponse.name = ""` (`hub/gateway/gemini_provider.py` 316). Второй запрос любого клиента с инструментами —
  502 каждый раз. `test_tool_calls_both_ways` проверяет именно `"name": ""`.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 8.2 (`d8acb49`).
- ВО51 ✓ (запуск) MCP-сервер, упавший после старта, навсегда «готов». `_hold` (`hub/mcp_client.py` 269) ждёт
  `closing.wait()` внутри `async with Client(…)`; смерть процесса закрывает потоки SDK тихо, статус ставится только на
  267 и 278: `_clients`, `_tools` и «ready» остаются, перезапуска нет. Проба (настоящий `tests/fake_mcp_server.py`,
  процессы убиты): через 3 с `ready`, 3 инструмента идут в новые чаты, вызов — «MCPError: Connection closed». Лечит
  только «Перезапустить».
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 3.7 (`be8434b`, окно — `23dd346`).
- ВО52 ✓ (запуск) `/v1/openai`, запрос без потока: уход клиента не останавливает модель. `hub/api/openai.py` 104–118:
  `cancel` на этом пути не ставится, разрыв не проверяется — ответ дочитывается до конца, локальная модель занята ни для
  кого (и держит чат человека за собой); клиент с тайм-аутом и повтором копит такие прогоны. Проба на живом uvicorn:
  клиент ушёл на 0,5 с, провайдер шёл до 5,5 с.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 3.8 (`f5b0785`, `a4a1e79`).
- ВО53 ✓ (запуск) `/v1/openai`, поток: ответ, оборванный клиентом, не идёт в расход и бюджеты. `hub/api/openai.py`
  150–156: при `end is None` — `cancel.set()` и `aclose()` без `record`; `"cancelled": cancel.is_set()` (97) истиной не
  бывает. «Стоп» в Cline на платной модели: сервис берёт деньги, в `usage` ноль строк, бюджет не доходит до предела.
  Проба: обрыв после первого куска — 0 строк, тот же запрос до конца — строка $1,50. Рядом (чтение): `POST
  /v1/models/tool_probe` (`hub/api/model_settings.py` 135–153, `hub/tool_probe.py` 42–55) спрашивает и платную модель
  без проверки бюджета и строки расхода (окно даёт кнопку только локальным); прокси сверяет `budgets.reached`, но не
  оценку `too_dear`, как чаты. Родственно Ч12, путь другой.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 3.8 (`f5b0785`, `a4a1e79`).
- ВО54 ✓ (чтение; отказ и срок хранения CLI — по знанию о нём) Claude Code: сеанс, которого у CLI уже нет, ломает чат на
  каждом сообщении. `hub/claude_code.py` 586 продолжает сеанс всегда, когда папка совпала; `_finish` (715–718) бросает
  ошибку; `agent_session` пишется только при `init` (811–813), и никто его не стирает. `claude --resume <id>` без сеанса
  (Claude Code убирает старые через ~30 дней) — `chat.error` и тот же id в следующий раз; запасного нового сеанса с
  `earlier_text` нет.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 8.3 (`cffedda`).
- ВО55 ✓ (запуск) Claude Code не видит, что сказали другие модели после начала его сеанса: `earlier` — только `if not
  resume` (587–588), история фильтруется до сообщений не Claude Code (808). Обратное работает (`_to_prompt`). После
  смены папки (сеанс сброшен) `earlier_text` несёт слова человека без ответов самого Claude Code (чтение; сходится с
  последним утверждением `test_other_models_get_claude_codes_turns_as_text_only`). Может быть признано пределом, а не
  ошибкой.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 8.4 (`f8b1092`, смена папки — `cffedda`).
- ВО56 ✓ (запуск) Одинокий суррогат в JSON превращает 422 в 500 со стеком: `vscode/lib.js` 22, 42, 44 режет по единицам
  UTF-16 (половина смайлика), а обработчик проверки FastAPI падает на `.encode("utf-8")`, возвращая присланное. Отчёт о
  команде с выводом больше 64 КБ, обрезанным внутри смайлика, теряется. Редко.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 8.5 (`85c82d5`).
- ВО57 ✓ (чтение) `ClaudeCodeRunner.token()` (`hub/claude_code.py` 484–499) переписывает файл токена на каждом ходу не
  атомарно и меняет токен, прочитав файл пустым: два хода разом — токен в `.mcp.json` идущих ходов перестаёт работать
  (401). Окно гонки — микросекунды.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 8.5 (`85c82d5`).

Мельче (чтение): `hub/openai_proxy.py` 58–59, 80–82 — не словарь в `tool_calls` или `tools` даёт 500 вместо 400 в виде
OpenAI; `hub/api/openai.py` 138–147 — поток, чей провайдер кончил без `end`, закрывается как обычный `stop` и `[DONE]`
(путь без потока отвечает 502). Подозрение, не подтверждено: `hub/symbols.py` 276 обходит `state.files.items()` вне
`state.lock` (проба в три потока ошибки не дала).
Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 8.6 (`967b99a`) — оба; подозрение о `hub/symbols.py` не
проверялось.

Боковые модули агента (`hub/computer.py`, `hub/mail.py`, `hub/schedule.py`, `hub/telegram.py`, `hub/web.py`,
`hub/pagecheck.py`):

- ВО58 ✓ (запуск `_allow`; путь Enter и пробела — чтение) Щелчок по точке и клавиша на кнопке в фокусе обходят «отправка
  — каждый раз» и «платежи — никогда». `Computer._allow` (`hub/computer.py` 1033, 1038) сверяет `FORBIDDEN` и `SENDS`
  только с именем элемента UIA: у щелчка по `x`, `y` (1148–1159) элемента нет — это обычный `screen_act`, который «для
  этой задачи» покрывает, а в «Авто» не спрашивается вовсе; Enter считается отправкой только в текстовом поле
  (1039–1052) — Enter или пробел на кнопке «Отправить» или «Оплатить» тоже `screen_act`. Проба: элемент «Отправить» —
  `screen_send` без покрытия, тот же щелчок по точке — `screen_act` с покрытием; элемент «Оплатить» — отказ.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 2.2 (`c4e0b88`).
- ВО59 ✓ (запуск) Письмо с неизвестной кодировкой кончает задачу агента «internal error». `body.get_content()`
  (`hub/mail.py` 200) при `charset="x-nothing"` даёт `LookupError`; `MailTools.handle` (416–419) ловит `MailError`,
  ошибки IMAP и SMTP, `OSError`, `ValueError`. Каждый прогон, читающий такое письмо (и расписание «новое письмо»),
  кончается ошибкой. Проба: настоящий автономный прогон с подставным IMAP — `error`.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 9.1 (`772e086`).
- ВО60 ✓ (запуск) Два события разом запускают одно расписание дважды. `Scheduler.tick` (`hub/schedule.py` 260–294) без
  замка: каждое событие зовёт его само (`event`, 340–343; `_new_file`, 444–458), часы — тоже; проверка «прошлый прогон
  ещё идёт» (304–309) читает строку, взятую раньше, чем другой такт записал `last_run_id` (326–328). Проба (настоящий
  хаб и watchdog): два файла разом — 2 строки в `agent_runs`, у обеих в цели оба файла.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 9.2 (`bd44f13`).
- ВО61 ✓ (запуск) Два файловых расписания на одну папку: выключение, правка или удаление одного молча останавливает
  другое до перезапуска хаба. watchdog держит одно наблюдение на (папка, рекурсия): `observer.unschedule(handle)`
  (424–429) снимает его со всеми обработчиками, а второе расписание остаётся в `self._watches` и заново не ставится
  (430–442). Проба: после выключения `*.pdf` новый `.txt` — 0 прогонов; окно показывает «ждёт события».
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 9.3 (`6be3a0d`).
- ВО62 ✓ (запуск) Новое или снова включённое почтовое расписание сразу стартует на старых письмах: отметка
  `mail.seen_uid` (46, 267–268, 345–370) двигается, только пока есть включённое почтовое расписание, и переживает его
  удаление; `hub/api/schedules.py` 65–74 и `hub/api/mail.py` 47–62 её не сбрасывают. Проба: три письма пришли между
  удалением и новым расписанием — прогон с ними. По чтению: после смены ящика на тот, где UID меньше, `since()`
  отсеивает всё — расписания почты не срабатывают.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 9.4 (`72f5b5a`).
- ВО63 ✓ (запуск) Неверный адрес в `web_fetch` кончает прогон «internal error»: `urlsplit` — `ValueError` (`hub/web.py`
  72), `addresses` ловит только `OSError` (98–101), `httpx.URL` — `InvalidURL` (112, 232), а `hub/chat.py` 1392–1404
  ловит только `ToolError`. Адреса: `http://[::1`, нечисловой порт, кириллический хост с частью длиннее 63 знаков. Тот
  же класс, что #4 аудита агентов (`http_request`), в другом инструменте.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 9.1 (`772e086`).
- ВО64 ✓ (запуск `request_text`; предел Telegram — по его документации) Длинный запрос разрешения не доходит до
  телефона: `request_text` (`hub/telegram.py` 114–118) режет показ по 30 строкам любой длины, Telegram отказывает
  `sendMessage` длиннее 4096 знаков, `_follow` (323; так же 298, 307–309) только пишет предупреждение. Проба: 40 строк
  по 270 знаков — 8246 знаков. Агент ждёт, пока запрос не истечёт.
  Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 9.5 (`780e1d5`).
- ВО65 ✓ (запуск) `page_check` на странице с `alert()`, `confirm()` или `prompt()` при загрузке падает через ~32 с: при
  `Page.enable` (`hub/pagecheck.py` 393–406) диалог ждёт ответа клиента, событие загрузки не приходит (348–350). Модель
  получает «Edge did not answer (Runtime.evaluate)» и ни слова о странице. Проба: настоящий Edge без окна —
  `SnapshotError` через 31,7 с.
  Сделано 2026-12-01: «План исправлений ВО1–ВО67», шаг 3.10 (`05edcc7`).
- ВО66 ✓ (запуск) Запрет клавиш «уйти из программы» обходится другим написанием и порядком: `BLOCKED_COMBOS`
  (`hub/computer.py` 195) — точное совпадение набранных имён (`parse_keys`, 533–539), Ctrl+Shift+Esc в списке нет.
  `ctrl+esc` и `alt+tab` отказаны; `ctrl+escape`, `control+esc`, `tab+alt`, `shift+alt+tab`, `ctrl+shift+esc`,
  `ctrl+alt+tab` проходят. Вред мал: следующий ввод сначала возвращает разрешённое окно вперёд.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 2.4 (`a1e3425`).
- ВО67 ✓ (чтение) Настоящий щелчок берёт место окна, прочитанное до карточки разрешения: `rect` читается на 1080,
  `_allow` может ждать человека минуты (1094), щелчок — по старому месту (1143–1159) без повторного чтения. Окно
  подвинули, пока карточка ждала, — щелчок попадёт в то, что там теперь.
  Сделано 2026-11-30: «План исправлений ВО1–ВО67», шаг 2.3 (`f362b68`).

Мельче (чтение, кроме первого): `web.page_text` идёт в цикле событий — 0,3–0,9 с на страницу 2 МБ (замер); у `web.fetch`
нет общего срока и «Стоп» его не видит; `telegram._poll` читает токен вне `try` (196) — ошибка хранилища молча кончит
опрос; `mail_list` и `mail_read` с папкой не на латинице — `UnicodeEncodeError`; `change_schedule` пересчитывает
`next_at` и оставляет `waiting_until` — переключение расписания, ждущего утра, теряет этот запуск.
Сделано 2026-12-02: «План исправлений ВО1–ВО67», шаг 9.6 (`6cd5afe`) — все пять.

Порядок, предложенный пользователю: сначала то, что теряет данные и работу (ВО1, ВО34, ВО6 с ВО35, ВО7, ВО8, ВО15,
ВО25), затем защита (ВО2, ВО58, ВО46, ВО28, ВО12), затем зависания (ВО43, ВО44, ВО45, ВО5, ВО16), остальное — по частям.

После части 1 плана (2026-11-30), найдено при исправлениях; не исправлено, в план не входит:

- ВО68 (запуск) `Goals.start()` идёт после первой сверки каталога (`server._resume_goals`) и даёт ход каждой активной
  цели, чей чат не занят, — и цели, поставленной уже после запуска хаба, которая в эту минуту проходит проверку: лишний
  ход «The hub restarted…», `turns_used` на один больше. Замечено в тесте шага 1.4; его тесты ждут запуск хаба
  (`started_up`), старые тесты `tests/test_goals.py` этой гонке открыты.
- ВО69 (чтение) Отмена установки, пока работник в «записываю в llama-swap» или в пробном запуске: `cancel` только ставит
  событие, там его никто не смотрит — установка кончается `done`, отмена молча пропадает. Только через API: в окне в
  этих состояниях кнопки нет.
- ВО70 (чтение) «Применить»: `_advance` или `discard` упали уже после записи файлов (git человека держит замок) — ответ
  409, хотя проект изменён. Повторное «Применить» безвредно, но ответ вводит в заблуждение.
- ВО71 (чтение) Тесты: `sys.executable` в venv — стартёр, чей дочерний интерпретатор живёт миг после `kill()` и держит
  файлы; тесты, которые так запускают помощника и затем удаляют его файлы, могут мигать (тесты шага 1.11 берут
  `sys._base_executable`). Один из промежуточных прогонов кончился отказом сторожа «tests changed the person's registry
  (put back): UserGpuPreferences»: значения «Графики» пользователя в те минуты изменил кто-то, кроме тестов «Цели»,
  сторож вернул прежние; что именно менялось — не выяснено, следующий прогон был чист.

Мельче (чтение): `agents.discard_tasks` выбирает копии по `place(...).exists()` — папка, которую держит программа,
каждый раз считается «отброшенной»; `Installer.cancel` читает строку и действует — работа, успевшая кончиться между
ними, отменилась бы по старой строке; отказанная отмена делает `paused` → `failed` (а не возвращает `paused`);
`Installer.remove` убирает по именам строки без сверки метки, и `OSError` его записи — ответ 500; словарь замков копий
(`sandbox._copies`) не чистится; `goal_view.start` пишет «модель начала работу», когда цель сразу `blocked`.

После части 2 плана (2026-11-30), найдено при исправлениях; не исправлено, в план не входит:

- ВО72 (чтение) Запись мимо проекта остаётся ещё тремя путями. «Для чата» на правке: ключ — имя инструмента, один ответ
  покрывает каждую следующую `Edit`/`Write` чата по любому пути диска, и в чате без проекта. «Доверенный» с Claude Code:
  `approval_prompt` → `chat.trusted_verdict` → `trusted_refuses` пропускает любую запись без вопроса, и вне проекта;
  запись в папку данных хаба держит только `--disallowedTools` самого CLI (`hub_data` смотрит лишь команды; с настоящим
  CLI не проверено). Правило `command` («все команды в проекте»): команда пишет куда угодно (`Set-Content C:\…`),
  спрашиваются только разрушительные, сетевые и непрозрачные. У внешних MCP-инструментов класса `write` правило — имя
  инструмента при любом вводе.
- ВО73 (чтение) Агент за компьютером, остаток после 2.2–2.4: фокус для Enter и пробела читается до карточки и не
  перечитывается перед нажатием (та же гонка, что ВО67); `keys` с буквой или цифрой при фокусе в поле пароля печатает в
  него — пароль проверяет только `type`; `toggle`, `select`, `expand` на элементе с именем отправки — обычное
  `screen_act`; щелчок перед прокруткой колесом и запасной настоящий щелчок по элементу судятся по имени элемента, а
  место берётся из последнего взгляда; щелчок по точке на кнопках заголовка окна (закрыть, свернуть) — обычное действие;
  для Enter и пробела окно выводится вперёд (Alt и `SetForegroundWindow`) до ответа на карточку; Enter при фокусе на
  флажке может нажать кнопку диалога по умолчанию — судится только элемент в фокусе.
- ВО74 (чтение) Снимок страницы, остаток после 2.1: файл с несекретным именем, но с ключом внутри (`config.py`), на
  картинке виден — `read_file` такие значения маскирует, картинку замаскировать нельзя; в `own_ports` только порты хаба
  и llama-swap — порты серверов моделей, которые запускают llama-swap и движки (llama-server, sd-server), странице
  доступны; пока рисуется картинка (1–3 с), любая программа этого компьютера, угадавшая порт, читает несекретные файлы
  проекта — сверка `Host` закрывает только подмену имени.
- ВО75 (чтение) `projects.secret_file` смотрит только имя разрешённого файла, не его папки: ссылка `x → .ssh` или `pub →
  .aws` пропускает `read_file("x/credentials")`, если само имя не в списке секретных. В сервере снимка закрыто;
  `hub/projects.py` не менялся.
- ВО76 (чтение) Установка моделей, остаток после 2.6: имя репозитория проверяется как `[\w.-]+/[\w.-]+` — `../..`,
  `a/..`, `con/nul` проходят, и из него строится папка (с настоящим Hugging Face кончается 500 или неудачным `mkdir`, не
  выходом наружу — красного теста не получилось); `${…}` в имени файла или выбранной папки попадает в `cmd` модели в
  `config.yaml` — `llama_config.quoted` знак `$` не трогает, значение `${llama_server}` несёт кавычки: такое имя может
  сломать кавычки и добавить аргументы llama-server.
- ВО77 (запуск) Нулевой символ в пути записи роняет `ApprovalQueue.ask`: `preview` → `_diff` → `_read` ловит только
  `OSError`, а `path.stat()` бросает `ValueError: embedded null character` — карточки нет, запрос падает; ничего не
  записано.
- ВО78 (запуск, весь pytest части 2) Запоздавшая запись хода загрузки стирает «100 %» у готовой установки Strata:
  `_strata_reporter` шлёт `_send` → задача `_progress` пишет `done_bytes` своей долей, и такая задача, дошедшая до базы
  после `_set(done_bytes=total)` в `_prepare_strata`, возвращает прежнее число — установка `done` с 80 %.
  `tests/test_strata.py::test_a_strata_model_installed_tried_and_removed` упал на этом один раз в полном прогоне
  (`assert 80.0 == 100.0`), отдельно прошёл три раза из трёх. Та же запись без оглядки на состояние — у обычной загрузки
  (`_progress`).

Мельче (чтение): не строка в `file_path` (`{"file_path": 5}`) показана карточкой как файл `5` проекта; `Unsaved.holds` и
`guard.claude_call` (`hub/mcp_server.py`) разрешают путь в цикле событий, и путь на сетевой папке тоже; ограничение цели
не видит записей через `run_command` (по замыслу — судья читает дифф) и жёсткую ссылку на запретный файл; жёсткая ссылка
внутри проекта на файл снаружи (pnpm) считается «внутри»; между проверкой пути и записью CLI ссылку можно подменить;
относительный путь Claude Code считается от корня проекта — если настоящий CLI считает его от папки после `cd`, запись
попадёт в другой проект чата и будет покрыта; `hub/engines.py`, `strata.py`, `ffmpeg.py`, `ripgrep.py` соединяют
`downloads` с именем из ответа GitHub без проверки (имена берутся по образцу — риск мал); `hf._tree` делает `int(size)`
от чего угодно — нечисловой размер даёт 500; при остановке хаба тестов задача `Goals._back.<locals>.ask` не снята до
закрытия базы — `sqlite3.ProgrammingError` в журнале; файл модели под папкой-ссылкой, уже скачанный целиком,
используется как раньше, а при удалении остаётся на месте.

После части 3 плана (2026-12-01), найдено при исправлениях; не исправлено, в план не входит:

- ВО79 (чтение) «Стоп» чата на платной модели через OpenAI-совместимого поставщика (OpenRouter, DeepSeek) не считает
  запрос: поток, остановленный `cancel`, кончается с `input_tokens: 0` и числом кусков вместо токенов ответа, без
  пометки «оценка» (`hub/gateway/openai_compat.py` ~395–397, `_usage`); у собственного конца `until_cancelled`
  (`hub/gateway/base.py` ~318) запроса тоже нет. Прокси после шага 3.8 это восполняет, чаты — нет. Рядом: платный ответ,
  который поставщик оборвал после первых кусков, не оставляет строки расхода ни в чате, ни в прокси.
- ВО80 (чтение) Своё сообщение человека, на которое ответ кончился, пока идёт проверка цели: его `turn_ended` ждёт замок
  чата; проверка начинает следующий ход цели; ждавший конец забирает метки этого хода — у хода нет сторожа (ограничения
  цели не действуют), ответ человеку сосчитан ходом цели, проверка идёт рядом с ходом. Та же семья, что ВО9, вне трёх
  мер шага 3.5. И второе: своё сообщение, пока первый ход цели ждёт видеокарту, — его конец сосчитан ходом 1, следующая
  заметка — продолжение, и работник не читает стартовую (критерии, ограничения, пределы).
- ВО81 (запуск, замер) В `hub/approvals.py` остались другие квадратичные места, теперь по разу на вопрос: `OPAQUE` на
  `a-a-a-…` в 16 тыс. знаков — 1,2 с (`\b[\w-]+\s*\(\)\s*\{`), на 4000 × `git ` — 0,24 с; `DESTRUCTIVE` на 1140 ×
  `Remove-Item a ` — 0,67 с, на 1600 × `git reset ` — 0,32 с. Строки запросов, сохранённые до миграции 068, по-прежнему
  считаются при каждом списке.
- ВО82 (чтение) `tests/test_entry_points.py`, фикстура `env` (строка 27) не задаёт `LOCALCHAT_LLAMA_SWAP_URL`: её
  настоящие хабы ходят на `127.0.0.1:8080` — если там llama-swap пользователя, прочтут список его моделей (хаб теста
  должен быть отделён от него). Не прослежено дальше.
- ВО83 (чтение) `hub/mcp_client.py`, `_hold`, `finally` с `self._clients.pop(name, None)`: задача старого сеанса, снятая
  после 10 с ожидания в `_disconnect` и кончившаяся поздно, убирает клиента нового сеанса — сервер «готов», а вызовы
  отвечают «not connected». Было и до шага 3.7. Серверы по адресу (http) после 3.7 по-прежнему не следятся.

Мельче (чтение): `completions` (`hub/api/openai.py` 105) любой `ValueError` из `_complete`, и нечитаемый ответ
поставщика, называет 400 «the body is not JSON»; «Проверить» и проба инструментов сверяют только исчерпанный бюджет, не
оценку запроса; шапка `hub/openai_proxy.py` (строка 9) говорит только про исчерпанный бюджет; `config.yaml` в UTF-8 с
BOM, чья первая строка `macros:` или `models:`, — «в config.yaml нет раздела models» (`llama_config._section`);
`restore` и `_take_back` (`hub/api/llama.py`) читают копию строго в UTF-8 — 500 на копии в другой кодировке;
`tuning.request_all` и `_listing` читают конфиг в цикле событий; запрос, срезанный пятью секундами остановки, uvicorn
пишет в `hub.log` как ERROR «Exception in ASGI application» с `CancelledError`; `hub/visual.py` 452–454 (`halt`) читает
`/running` под `suppress(HTTPError, ValueError)` — чужой JSON даст `AttributeError`; фильтр секретов: `tvly-` и сразу
JWT — замазан только заголовок, JWT вплотную к букве или цифре не замазан вовсе (прежнее поведение, сохранено); у
`goal_checks.route` (миграция 041) нет значения для проверки, которая ничего не решила, — стоит `paused`; вопрос Claude
Code при остановке хаба слышит «the chat was stopped»; непрерывно капающий ответ чужой программы на порту llama-swap не
проверен (срок httpx — на чтение); карта файлов не называет миграции 066 и 067.

После части 4 плана (2026-12-01), найдено при исправлениях; не исправлено, в план не входит:

- ВО84 (запуск: настоящий llama-swap v267, Windows) Одинарные кавычки в `cmd` — не кавычки: `-m 'F:/a b.gguf'` программа
  получает двумя словами (`'F:/a`, `b.gguf'`), а AFO читает одним (`_TOKEN`, `_unquote`): лист показывает файл, которого
  программа не получит, и подбор запускает llama-server не с теми словами, что llama-swap. Рядом (чтение, по
  `CommandLineToArgvW`): кавычка не в начале слова (`--flag="a b"`, `"a b"c d`), `a\"b` вне кавычек; слово в кавычках,
  разнесённое на две строки блока, при правке читается построчно.
- ВО85 (запуск) Конфиг с концами строк CRLF после первой записи AFO становится LF: все правки `hub/llama_config.py`
  делят `splitlines()` и склеивают `\n`, `read_text` переводит концы строк. `edit(text, id, {})` для такого файла не
  равен тексту: `PUT /v1/llama/models/{id}` (`if new == text`) без изменений всё равно пишет файл, установщик при старте
  хаба переписывает его один раз с копией.
- ВО86 (чтение) Подбор: выход из AFO после того, как настройки llama-bench проверены, а эксперты или угадывание ещё
  меряются, оставляет проверенные настройки в файле без строки в `tune.results`, и модель в очередь не встаёт (шаг 4.5
  закрывает только запись, чья проверка не кончилась); переименование модели во время идущего подбора кладёт результат
  под прежним именем; `_NotStarted` говорит «конфиг возвращён» и тогда, когда возвращать было нечего (модель убрали из
  файла).
- ВО87 (чтение) `llama_config.write`: имя копии — с точностью до секунды; две записи в одну секунду делят имя, вторая
  затирает копию первой — возврат после неудачной пробы или подбора вернёт не тот текст. И уборка старых копий идёт
  после замены файла: занятая старая копия — `PermissionError` из `write`, хотя новый текст уже на месте (вызвавшие
  считают «не записано»).
- ВО88 (чтение) Установка: `_relaunch` (`hub/model_install.py` ~2913) ждёт `(model_id, plan["context"])` — когда меньший
  план оставляет контекст прежним, llama-swap называет это число ещё из старого файла, и «да» приходит до перечитывания
  (та же дыра, что ВО18, на пути установки). Имена Ollama (~761): при отказе конфига возвращается вся копия — то, что
  другой писатель добавил между, теряется (как ВО15).
- ВО89 (запуск: первый полный прогон тестов части 4 стоял пять часов; повторено отдельной программой) Отмена задачи,
  которая в этот миг спрашивает по httpx, изредка теряется: после `task.cancel()` запрос идёт дальше, у задачи
  `cancelling() == 1`, и она не кончается; второй `cancel()` её кончает. `StatusMonitor.stop()` (`hub/system_status.py`
  222–227) делает `task.cancel()` и `await task` — и ждёт без срока: тест
  `tests/test_status.py::test_another_programs_answer_on_llama_swaps_port_is_llama_swap_not_answering[running of names]`
  (шаг 3.9) стоял на `await monitor.stop()` с 14:37 до 19:28, цикл слежения всё это время работал (по снимку задач из
  самого процесса, `sys.remote_exec`: задача `_loop` в состоянии «cancelling», 3098 событий, 91 минута процессора).
  Отдельная программа — настоящий маленький сервер, новый клиент на каждый вопрос, как у `llama_swap_sample`, отмена в
  случайный миг — потеряла одну отмену из 6000, ошибок httpx при этом не было; anyio 4.15.1, httpx 0.28.1, Python
  3.14.7. Причина по чтению anyio (не доказана): отмена приходит, когда `connect_tcp` уже отменил свою область задач
  (соединение готово), два `CancelledError` сливаются в один с пометкой anyio, и область принимает его за свой. Так же —
  `.cancel()` и ожидание — останавливают свои задачи около 80 мест в 40 файлах `hub/`, а остановка хаба (`hub/server.py`
  366–391) ждёт каждую без срока. У слежения с шагом 2 с шанс на один выход ничтожен; там, где задачу отменяют посреди
  частых запросов, он больше. Правки части 4 этот путь не трогают. Защита поставлена 2026-12-01 (`2990cc4`), слово
  пользователя «Ставь какую-то защиту от зависание»: `hub/cancelling.py` `ended` повторяет `cancel()` каждую секунду,
  пока задачи не кончатся, и через 30 с оставляет их с записью в журнале; через него останавливается `StatusMonitor`;
  конец хаба даёт остановке каждой части свою задачу и 30 с (`hub/server.py` `_stopped`) — часть, которая не вернулась,
  названа в журнале, ей говорят ещё 5 с и идут дальше; pytest обрывает прогон, в котором тест стоит 10 минут, и пишет
  стеки всех потоков (`pyproject.toml`, `faulthandler_timeout`). Тесты
  `tests/test_status.py::test_the_monitors_stop_ends_a_loop_whose_cancel_was_lost` и
  `::test_the_hubs_end_goes_on_past_a_part_that_does_not_stop`, на прежнем коде оба падали. Не сделано: остальные места
  говорят `cancel()` один раз — при конце хаба их страхует срок, в остальное время нет.
- ВО90 (запуск: второй полный прогон тестов 2026-12-01, уже с защитой) Прогон оборвался на 56-й минуте, после 1514
  тестов: `tests/test_ui.py::test_the_studio_with_only_video_models_films` упал (его отчёт не сохранился — pytest пишет
  отчёты в конце), и на следующем, `::test_the_studio_films_with_sound_by_a_switch_and_plays_it_with_a_volume`, процесс
  кончился с «Windows fatal exception: access violation» (код 0xC0000005). Причина не найдена и не повторена: оба теста
  отдельно проходят, `tests/test_ui.py` и все файлы после него (329 тестов) прошли отдельным прогоном, третий полный
  прогон это место прошёл. faulthandler пишет не больше ста потоков, и все сто были `drafts_0` в ожидании — каждый хаб
  теста оставляет поток своего исполнителя черновиков (`hub/model_install.py`), в одном процессе pytest их больше ста;
  стек упавшего потока в вывод не попал.

Мельче (чтение, кроме отмеченного): `model_view.value` берёт следующее слово значением, каким бы оно ни было (`-fa` в
конце строки — «flash attention: --host»; правящая сторона после шага 4.3 это проверяет); `--profile` Strata читается по
первому вхождению; `metadata:` на строке ключа не в виде `{…}` — смена контекста принимается без знака, каталог держит
прежний; `hub/gateway/openai_compat.py` 242 берёт `meta.context` как есть — число, которое человек написал в кавычках,
идёт в каталог строкой; `Resources.stop()` не ждёт загрузку Strata, которую взгляд посреди себя создал после него; после
установки и удаления модели остаётся пустая строка, когда `models:` — не последний раздел (запуск); `_take_back`
отвечает 500, если файл между записью и неудачной пробой сохранён не в UTF-8, `/v1/llama/restore` — на копии не в UTF-8;
`diagnostics.check`, `hub/api/autostart.py` 89 и `hub/api/llama.py` 245 читают файл в цикле событий; запись
`tune.checking` одна — оставленная из-за нечитаемого другого конфига затирается следующей записью подбора; подставной
клиент `tests/test_ui.py` не имеет `claude_code_limits` и `gpu` — каждый тест окна пишет в журнал `AttributeError`
(тесты проходят); PyYAML нет среди пакетов проекта.

После части 5 плана (2026-12-02), найдено при исправлениях; не исправлено, в план не входит:

- ВО91 (чтение) «Пауза» установки, которую работник уже прочёл из очереди, но ещё не начал: `_work` читает строку
  (`oldest`) и зовёт `_run`, а `pause` между ними видит «queued» без события в `_cancel` и пишет «paused» мимо работника
  — `_run` идёт со старой строкой и ставит «downloading» поверх. У «Отменить» этот миг закрыт (`_leaving`, ВО25), у
  «Паузы» — нет. Шаг 5.4 закрыл паузу в ожидании движка, не эту.
- ВО92 (чтение) Черновик ждёт модель под её прежним именем: `name_ollama_models` и `on_renamed` меняют имя модели в
  конфиге, в установке и у подбора, а `_drafts[…]["waiting"]` — нет. До шага 5.4 такой черновик оставался на диске
  навсегда; теперь первый же `prune_drafts` его удаляет (имени нет в конфиге), и следующее «Ускорить» скачивает его
  заново.
- ВО93 (чтение) Ответ Hugging Face верной формы с полем не того вида — по-прежнему ошибка Python: `hf.repository`
  (`hub/hf.py` ~530) делает `int(gguf.get("context_length") or 0)`, `summary` перебирает `info.get("tags")`, `_tree` —
  `int(f.get("size") or 0)`; слово вместо числа или словарь вместо списка — `ValueError`/`TypeError`, 500. Шаг 5.6
  сверяет только вид ответа целиком. У `engines.github` не сверяется и он (словарь вместо списка выпусков).
- ВО94 (запуск: полные прогоны тестов частей 1 и 5)
  `tests/test_together.py::test_the_project_editors_save_button_writes_the_file` второй раз упал в полном прогоне и оба
  раза одинаково: `wait_until(lambda: app.editor.editing and not app.editor.busy, timeout=10)` (строка 2070) — редактор
  не открыл файл за 10 с, «condition not met». Отдельно проходит каждый раз (2026-12-02 — три из трёх, по 15–21 с весь
  тест). Причина не искана: срок мал под нагрузкой часового прогона или окно теста иногда не получает ответ хаба.

Мельче (чтение): место под распаковку движка картинок не считается — только под его архивы; `install` зовёт
`_check_room` и `config_text` в цикле событий (теперь с `resolve()` — на сетевой папке это может стоить секунд);
`Installer.stop` по-прежнему ждёт работника 10 с через `wait_for`; массив строк до `MAX_ITEMS` читается по одной —
нарочно сделанный файл всё ещё может стоить поиску нескольких секунд; `hf.py` 632 (`_safetensors_largest`) —
`json.loads` и `int(...)` заголовка safetensors без проверки вида (`ValueError`, `KeyError`, `TypeError` наружу; ловят
`GGUFError`).

После части 6 плана (2026-12-02), найдено при исправлениях; не исправлено, в план не входит:

- ВО95 (чтение) Окно по-прежнему предлагает «Завершить» у процесса, под которым работает хаб: `askStopProcess`
  (`app/ui/projects.py` ~993) смотрит только признак `hub`, а строка процесса не несёт признака «это AFO». Отказ хаба
  (шаг 6.5) приходит уже после вопроса «Завершить …?» — ошибкой внизу окна.
- ВО96 (запуск: проба `links._paths`) Поиск связей не срезает комментарии `#` (TOML, YAML, requirements.txt,
  `.gitmodules`) и комментарии XML у pom.xml: закомментированная зависимость по пути (`# back = { path = "../back" }`,
  `# -e ../back`) по-прежнему даёт предложение связи. Шаг 6.4 срезает только `//` у go.mod и build.gradle и ключ `"//"`
  у JSON.
- ВО97 (запуск: проба `links._paths`) Том docker-compose `../back:/app` читается одним словом (`PATHLIKE` не
  останавливается на двоеточии): `../back:/app` никуда не ведёт, и связь «развёртываются вместе» по тому, который
  подключает саму папку другого проекта, не предлагается; `build: ../back` и том подпапки (`../back/data:/data`)
  находятся. Было и до шага 6.4.
- ВО98 (чтение) Программа, которую команда терминала запустила отдельно в самый первый миг — до того как хаб положил
  терминал в задание (`_job_of` зовётся сразу после `pty.spawn` и кладёт процесс с его потомками на этот миг), — в
  задание не попадает и переживает терминал, как до шага 6.3. Окно — миллисекунды; создать процесс консоли сразу в
  задании pywinpty не даёт.

Мельче (чтение): `cards.snapshot` при каждом `GET …/card` читает каждый файл зависимостей целиком (`read_bytes`, без
предела размера) и зовёт git; вопрос окна «Убрать проект…» считает терминалы в миг вопроса — начатый после него
закроется без упоминания; `end_project` ждёт каждый терминал по очереди (до 2 с на дерево, до 5 с на поток чтения) —
проект с десятком зависших терминалов убирается долго; «Замечено рядом» у ВО37–ВО42 в силе: `_remove_tree` молча
оставляет копию попытки, если в ней работает программа, запущенная не терминалом.

После части 7 плана (2026-12-02), найдено при исправлениях; не исправлено, в план не входит:

- ВО99 (чтение) Предел токенов цели не останавливает посередине ход Claude Code: его расход известен хабу только в конце
  хода (`_run_agent`, `ended["usage"]`), и `Limits.max_tokens` в его запуск не идёт. Минуты останавливают и его.
- ВО100 (чтение) Токены сверяются между шагами: один вызов модели (длинный ответ, большой запрос) уходит за предел
  целиком — на величину одного вызова.
- ВО101 (чтение) Время проверки, прибавляемое к минутам цели (шаг 7.1), включает ожидание: судья на локальной модели
  ждёт очереди видеокарты и конца своего хода человека (`card.unattended`, `after_person`) — эти секунды тоже идут в
  предел цели, хотя модель не работала.
- ВО102 (чтение) Ход, остановленный пределом, не проверяется: если он успел сделать всё нужное, цель стоит «у предела»,
  а не «достигнута» — до «Продолжить с запасом». Замысел шага 7.1 (оборванный ход не судят), записано как предел.
- ВО103 (чтение) Заметка о переименовании теста (шаг 7.2) идёт только судье: у цели без проверяющей модели и без
  критериев словами судьи нет — тест, заменённый пустым под новым именем, пройдёт незамеченным, когда команды проходят.
- ВО104 (запуск: один раз из трёх прогонов четырёх файлов тестов)
  `tests/test_goals.py::test_resume_while_the_check_still_runs_begins_no_turn_beside_it` дал ERROR — сбой до или после
  самого теста, не его проверка; журнал того прогона не сохранён. Отдельно прошёл три раза из трёх, в двух следующих
  прогонах тех же файлов и в полном прогоне — тоже. Причина не найдена.

Мельче (чтение): `Kotlin` (`@Test fun …`) и методы C#/Java с отметкой на одной строке с модификаторами в несколько строк
`_marked_names` не видит; два теста JS с одним заголовком в разных `describe` — одно имя; «Принять изменения тестов»
принимает всё потерянное сразу — выбрать часть нельзя; сторож минут смотрит раз в 5 с — ход может перейти предел на эти
секунды.

После части 8 плана (2026-12-02), найдено при исправлениях; не исправлено, в план не входит:

- ВО105 (чтение) `/v1/openai`: половина смайлика (одинокий суррогат) в сообщении клиента — 500 без слов. Тело этого пути
  читается без проверки (`request.json()`), а запрос провайдеру httpx записать не может (`UnicodeEncodeError` — не
  `GatewayError`): задача чтения падает, клиент получает 500, поток обрывается. Остальные пути проверяет pydantic — там
  теперь 422 (шаг 8.5).
- ВО106 (чтение) Отказ Claude Code продолжить сеанс узнаётся по его английским словам («No conversation found with
  session ID», CLI 2.1.334): другая версия скажет иначе — вернётся прежнее, ошибка на каждом сообщении. Вживую не
  проверялось (вопрос 8).
- ВО107 (чтение) Что Claude Code узнаёт о сказанном другими моделями (шаг 8.4) — только видимый текст, последние 6000
  знаков: вызовы инструментов другой модели и их результаты (какие файлы она правила) не идут, длинный разговор режется
  с начала.
- ВО108 (чтение) `since_own`: ход Claude Code, остановленный до первого ответа, сеанс уже завёл, а ответа в чате нет —
  если потом ответила другая модель, следующему ходу уйдёт весь чат с начала, в том числе то, что сеанс уже получил с
  первым сообщением (повтор, не потеря).
- ВО109 (чтение) Файл токена Claude Code, занятый другой программой или пустой дольше трети секунды (шаг 8.5 читает его
  трижды), по-прежнему ведёт к новому токену — идущие ходы теряют доступ к инструментам AFO.

Мельче (чтение): Tab считает смайлик одним столбцом, а в моноширинном шрифте он рисуется шире — выравнивание пробелами
после смайлика уходит на знак; `vscode/lib.js::focusPayload` путь файла не чинит — имя с половиной знака (Windows такие
допускает) хаб отвергнет, и «открыт сейчас» не обновится; ответ хаба на неверный запрос (шаг 8.5) больше не несёт `ctx`
и `url` pydantic — клиент, читавший их, не найдёт (окно читает только `detail`).

После части 9 плана (2026-12-02), найдено при исправлениях; не исправлено, в план не входит:

- ВО110 (случилось 2026-12-02; причина — чтение) База новее программы не замечается, и любая команда хаба обновляет базу
  той папки, что найдёт. `python -m hub telegram link` (как и `token`, `connections`) из копии кода, где нет своей
  `data`, открывает `%LOCALAPPDATA%\AFO\data` и применяет к ней миграции запущенного кода; `migrate`
  (`hub/db/migrate.py`) пропускает всё, что не новее базы, и о базе новее себя не говорит — старая программа потом
  работает на новом устройстве базы молча. Так 2026-12-02 по ошибке Claude (обратные кавычки в команде поиска запустили
  команду из описания `hub/telegram.py`) база в `%LOCALAPPDATA%\AFO\data` ушла с 65-го шага на 69-й и получила
  одноразовый код привязки; копия перед этим сделана (`backups/before-v065-20261202-183841.db`). Рабочая папка
  запущенного AFO не задета. Вернуть копию — по слову пользователя.
  2026-12-02, слово пользователя «Да, верни»: прежняя база возвращена командой самого хаба (`python -m hub db restore
  before-v065-20261202-183841.db`, `LOCALCHAT_DATA_DIR` — эта папка; хаб на ней не работал): база снова на 65-м шаге,
  проверка целости — «ok», кода привязки в ней нет; обновлённая база сохранена рядом как
  `backups/replaced-20261202-200940.db`. Сама находка — база новее программы не замечается — не исправлена.
- ВО111 (чтение) `http_request` агента (`hub/agent_tools.py` 421–426) читает ответ целиком: общего срока нет, «Стоп» его
  не видит, размер не ограничен — тот же сайт, что слал байт в десятую секунды `web_fetch` (шаг 9.6), держит и его, а
  ответ в гигабайт займёт память.
- ВО112 (чтение) Запрос разрешения, не дошедший в Telegram по другой причине (429 «слишком часто», сбой сети, отказ
  разобрать разметку), по-прежнему только пишется в журнал (`_follow`): повтора нет, агент ждёт ответа, о котором никто
  не спрошен, пока запрос не истечёт.
- ВО113 (чтение) Письмо, пришедшее между созданием почтового расписания и его первым взглядом в почту (до такта, 20 с;
  при недоступном сервере — до первого удачного взгляда), новостью не считается. Тот же ящик под другим именем сервера —
  тоже первый взгляд: письма, пришедшие между взглядами, пропускаются.
- ВО114 (чтение) Папка файлового расписания, удалённая и созданная заново между двумя тактами (20 с), остаётся под
  прежним, уже мёртвым наблюдением: расписание «ждёт события» до перезапуска хаба.

Мельче (чтение): имя почтовой папки, присланное уже в записи IMAP («&BBIE…-»), кодируется второй раз — «нет такой
папки»; правка расписания в те секунды, когда утро уже наступило, а такт ещё не прошёл, по-прежнему теряет ждавший
запуск; поиск адреса сайта (`getaddrinfo`) и разбор страницы идут в потоках, которые «Стоп» не прерывает, — чтение
кончается сразу, поток доживает сам; `run.finished` и ответ на нажатие кнопки в Telegram не режутся (их длина — имя
профиля).

После части 10 плана (2026-12-02), найдено при исправлениях; не исправлено, в план не входит:

- ВО115 (чтение) О несохранности говорят не все, кто пишет в хранилище. Пароль почтового ящика (`PUT /v1/mail`,
  `hub/api/mail.py` 59) и переменные серверов MCP (`hub/mcp_client.py` 247) идут в то же `state.secrets`, а их ответы
  `kept` не несут: лист «Почта» при недоступном хранилище Windows молчит — предупреждают только лист «Подключения» и
  «Проверить систему». Туда же пароль самих «Подключений» (`Lock.set_password`, `hub/connections.py` 159): он живёт до
  перезапуска, а прежний, лежащий в диспетчере учётных данных, в таком запуске не виден — лист предлагает придумать
  новый.

Мельче (чтение): `paths.writable` спрашивается один раз за жизнь процесса — права, изменённые позже, заметит только
перезапуск, и проверяется папка программы, а не сама `model` в ней; журналы мостов с номерами и их файлы-замки
(`hub-mcp-N.log`, `hub-mcp-N.lock`) никто не убирает — их число ограничено числом мостов, работавших разом; две проверки
`--smoke` разом делят один `app-smoke-crash.log`; хаб без отпечатка (до шага 10.2) свой, только пока цел его `hub.json`;
одна папка данных под двумя сетевыми именами дала бы два отпечатка (не проверено); о недоступном хранилище окно говорит
в листе «Подключения» и в «Проверить систему», при запуске — нет.

После шагов 1.2 и 1.5 плана (2026-12-03), найдено при исправлениях; не исправлено, в план не входит:

- ВО116 (чтение) Скрытые от git файлы в копиях подзадач координатора окно не показывает: `sandbox_rows`
  (`app/ui/sandbox_view.py`) берёт `hidden` только у копии самого чата; хаб их отдаёт и по имени взял бы
  (`sandbox.apply`), но «Применить всё» их не называет — у подзадач такие файлы по-прежнему пропадают с копией молча.
- ВО117 (чтение) Скрытый файл, взятый галочкой, ложится поверх одноимённого файла проекта без копии прежнего: строка
  листа говорит «заменит файл проекта», но вернуть прежний (скажем, свой `.env`) после «Применить» нечем — в изменениях
  проекта такой записи нет, git его не хранит.

Мельче (чтение): `sandbox.changes` теперь на каждый вызов обходит скрытые папки копии (до 200 файлов на папку — по
именам, до 2000 — сравнением с проектом): в копии с большой сборкой список правок станет медленнее; взятый файл читается
в память целиком; цель, которая без конца переписывает один файл с разными ошибками, теперь остановят только её пределы
— так выбрал пользователь; `looked_into` видит не больше 50 последних проверок цели.

### План исправлений ВО1–ВО67 (2026-11-30)

Слово пользователя 2026-11-30: «сделай польный план для всех найденных проблем». План без кода (Правило 1): что
меняется, в каких файлах, каким тестом это видно. Часть 1 сделана 2026-11-30 (слово «Да, начинай»), кроме шагов 1.2 и
1.5 — они сделаны 2026-12-03, о них в конце этого перечня; весь набор тестов прошёл в два прогона (в первом один тест
редактора проекта не дождался окна за 10 с — отдельно и во втором прогоне он прошёл); отправлено в GitHub (main) по
слову «отправь все не отправление изменение». Часть 2 сделана 2026-11-30 (то же слово: «и после начинай следубщий
этап»), все семь шагов; весь набор тестов: 1556 из 1557 прошли, один — установка модели Strata — упал на гонке, которой
эта часть не касалась (ВО78), а отдельно прошёл три раза из трёх; живые тесты окон (`tests/test_computer.py`) написаны и
не запускались; часть 2 отправлена в GitHub (main, `f82b667`) 2026-12-01 по слову «Да отправь». Часть 3 сделана
2026-12-01 (слово «Да начни»), все десять шагов; весь набор тестов прошёл с первого прогона: 1652 прошли, один пропущен,
упавших нет; с настоящим Claude Code, настоящими моделями и поставщиками не проверялось; часть 3 отправлена в GitHub
(main, `932e1ea`) 2026-12-01 по слову «Да отправь». Часть 4 сделана 2026-12-01 (слово «Да начни»), все семь шагов; до
шага 4.1 и после шагов правки сверены с настоящим llama-swap на стенде, без моделей (слово 2026-11-30 «можешь проводить
проверки сам»); первый полный прогон тестов простоял пять часов на потерянной отмене задачи (ВО89), по слову «Ставь
какую-то защиту от зависание» поставлена защита (`2990cc4`); весь набор тестов целиком с первого раза не прошёл,
прогонов было три: первый простоял пять часов на одном тесте (ВО89); второй, уже с защитой, прошёл 1514 тестов, потом
тест окна «Студии» упал, а на следующем Python закрылся с ошибкой доступа к памяти (ВО90; оба теста отдельно проходят,
остаток — 329 тестов — прошёл отдельным прогоном); третий дошёл до конца — 1672 прошли, 1 пропущен, 1 упал: гонка в
подставном uv самих тестов (отдельно проходит три раза из трёх; подставка исправлена, `410bbd9`); с настоящими моделями
и в настоящем окне не проверялось; часть 4 отправлена в GitHub (main, `10dc3af`) 2026-12-02 по слову «Да, отправь».
Часть 5 сделана 2026-12-02 (слово «Начни часть 5»), все шесть шагов; разбор заголовков (шаг 5.3) сверен с настоящими
файлами моделей стенда и двумя файлами с настоящего Hugging Face; весь набор тестов прошёл одним прогоном за 62 минуты,
без зависаний и сбоев: 1681 прошёл, 1 пропущен, 1 упал — тест кнопки «Сохранить» редактора проекта не дождался редактора
за 10 с (ВО94: тот же тест так же падал в полном прогоне части 1; отдельно прошёл три раза из трёх, правок части он не
касается); с настоящими моделями и в настоящем окне не проверялось; часть 5 отправлена в GitHub (main, `3d01403`)
2026-12-02 по слову «Да, отправь». Часть 6 сделана 2026-12-02 (слово «Начни часть 6»; на вопросы 3 и 4 пользователь
ответил «Закрывать» и «Завершать»), все шесть шагов; весь набор тестов прошёл одним прогоном за 68 минут, без зависаний
и сбоев: 1689 прошли, 1 пропущен, упавших нет (тест редактора проекта из ВО94 в этот раз прошёл); с настоящими моделями
и в настоящем окне не проверялось; часть 6 отправлена в GitHub (main, `7cec2c8`) 2026-12-02 по слову «Да, отправь».
Часть 7 сделана 2026-12-02 (слово «Начни часть 7»; на вопросы 5 и 6 пользователь ответил «Останавливать» и «Добавить
кнопку»), все три шага; весь набор тестов прошёл одним прогоном за 60 минут, без зависаний и сбоев: 1697 прошли, 1
пропущен, упавших нет; с настоящими моделями и в настоящем окне не проверялось; часть 7 отправлена в GitHub (main,
`06b8a7a`) 2026-12-02 по слову «Да, отправь». Часть 8 сделана 2026-12-02 (слово «Начни часть 8»; на вопрос 7
пользователь ответил «Должен видеть»), все шесть шагов; весь набор тестов прошёл одним прогоном за 64 минуты, без
зависаний и сбоев: 1703 прошли, 1 пропущен, упавших нет; с настоящими Claude Code и Gemini и в настоящем окне не
проверялось (слова отказа Claude Code прочитаны в файле его CLI 2.1.334); часть 8 отправлена в GitHub (main, `93c1933`)
2026-12-02 по слову «Да, отправь». Часть 9 сделана 2026-12-02 (слово «Начни часть 9»), все шесть шагов; весь набор
тестов шёл одним прогоном 61 минуту, без зависаний и сбоев: 1713 прошли, 1 пропущен, 1 упал — новый тест шага 9.2: он
ждал оба события в первом же прогоне, а под нагрузкой второе уходит со следующим, как и задумано; исправлен сам тест
(`fe9f6a5`), код не менялся, после этого его файл прошёл пять раз подряд и четыре раза одновременно; весь набор заново
не запускался; с настоящими Telegram и почтовым ящиком не проверялось (вопрос 8); часть 9 отправлена в GitHub (main,
`8aa88d1`) 2026-12-02 по слову «Да, отправь». Часть 10 сделана 2026-12-02 (слово «Начни»), все четыре шага; весь набор
тестов шёл одним прогоном 62 минуты (кончился в ночь на 2026-12-03), без зависаний и сбоев: прошли 1721, пропущен 1,
упал 1 — прежний тест папки моделей (`tests/test_db.py`): «папку не для записи» он изображал подменой `os.access`,
которого шаг 10.4 больше не спрашивает; исправлен сам тест (`49c2827`), код не менялся, после этого его файл прошёл;
весь набор заново не запускался; в настоящем окне AFO и с настоящим сбоем хранилища Windows не проверялось; часть 10
отправлена в GitHub (main, `59f4dc7`) 2026-12-03 по слову «Да отправь». Шаги 1.2 и 1.5 сделаны 2026-12-03: на вопросы 1
и 2 пользователь ответил «можешь начать я выбираю то что рекомендуешь ты»; весь набор тестов прошёл одним прогоном за 62
минуты, без зависаний и сбоев: прошли 1727, пропущен 1, упавших нет; в настоящем окне AFO и с настоящей моделью не
проверялось; в GitHub (main) эти два шага отправлены 2026-12-03 (`9727618`). План пройден весь. Десять частей, от самого вредного; часть начинается
по слову пользователя, её шаги идут подряд без слова между ними, в конце — один отчёт. Каждый шаг: сперва место
перечитывается (номера строк — на `3a4fdee`), затем тест, который падает на нынешнем коде по существу (Правило 3:
настоящие процессы, файлы и git; взаимодействие модулей — в `tests/test_together.py`), затем правка, свой коммит,
чек-лист Правила 4. Весь pytest (`--ignore=tests/test_computer.py`) — один раз в конце части. После части —
`DirectorIssues.md`: её проблемы уходят в «Решённые», пункты ВО здесь получают ✓ со словами «что сделано»; закрывает
пункт слово пользователя (Правило 5). Пробы аудита в репозиторий не вошли: тест каждого шага пишется заново. Шаг,
отмеченный «слово пользователя», ждёт ответа на вопрос из списка в конце; остальные шаги части идут без него.

Часть 1. Данные и работа не теряются (ВО1, ВО34, ВО35, ВО6, ВО7, ВО8, ВО10, ВО11, ВО15, ВО25, ВО36):

- 1.1 ✓ ВО1. Адрес базы «только для чтения» — одна функция рядом с `Database` (`hub/db/database.py`): путь кодируется
  (`Path.as_uri()` и `?mode=ro`); её зовут `backup._read_only`, `autostart.kept_hub_port`, `__main__.speak`.
  `backup.restore` отказывает копии без таблицы `schema_migrations` («копия пустая — база не тронута»); `back_up` и
  копия перед миграциями сверяют, что в копии столько же таблиц, сколько в базе, — иначе копия не засчитана и ошибка в
  журнале. Тест (`tests/test_backup.py`, настоящие файлы SQLite): папки данных `AFO #2` и `100%25 done` — в копии те же
  строки, после `restore` база цела, лишнего файла рядом нет; пустая копия — отказ.
  Сделано 2026-11-30 (`9c0b489`): `db.read_only(path)` в `hub/db/database.py` кодирует путь; её зовут `backup`,
  `autostart.kept_hub_port`, `__main__.speak`. Копия, в которой меньше объектов, чем в базе, не засчитана
  (`sqlite3.DatabaseError`, `.part` удалён); `restore` отказывает копии без `schema_migrations`. Тесты
  `tests/test_backup.py::test_a_data_folder_with_any_sign_in_its_path_is_copied_and_restored` (папки `AFO #2`, `100%25
  done`, «папка и «AFO»»), `::test_an_empty_copy_is_not_restored`; до правки — «no such table», «unable to open database
  file», отказа нет.
- 1.2 ✓ ВО34 (слово пользователя, вопрос 1). Скрытые от git файлы копии видны и переносятся. `sandbox.changes` добавляет
  к списку то, что отдаёт `git status --ignored` в копии, кроме папок пакетов, которые копия берёт у проекта ссылкой
  (порция 6, Ф2), и кэшей (`projects.CACHES`); у такого файла статус «скрыт от git», папка больше предела показана одной
  строкой. `apply` переносит отмеченные так же, как остальные; пока в копии есть такие файлы, «Применить» без них
  говорит, сколько останется и пропадёт. Инструмент записи отвечает модели, что файл скрыт от git и попадёт в проект
  только по галочке. Файлы: `hub/sandbox.py`, `hub/api/sandbox.py`, лист «Песочницы» окна. Тест
  (`tests/test_sandbox.py`, настоящий git): `.env` и `build/out.txt` в списке, после «Применить» с галочкой — в проекте;
  `node_modules` — нет.
  Сделано 2026-12-03 (`78b9513`): `sandbox.changes` называет такие файлы отдельно (`hidden`): `git ls-files --others
  --ignored --exclude-standard --directory` в копии — скрытая папка названа без захода в неё, поэтому пакеты и кэши
  (`projects.CACHES`) ничего не стоят и строками не становятся; файл, который в проекте уже такой же, — не строка; папка
  больше 200 файлов — одна строка (`folder`); у строки `replaces`, когда в проекте по этому имени лежит другой файл.
  `sandbox.apply` берёт названное в `only` — файл копии как есть, поверх файла проекта, через тот же осмотр и запись,
  что остальные (всё или ничего, ВО36), — и считает оставленные строки: `hidden_left` в копии, которая остаётся,
  `hidden_lost` — с копией, которая уходит. `GET /v1/conversations/{id}/sandbox` отдаёт `hidden` по проекту и `goal`
  (открытая цель копию сохраняет, 19.2). Инструмент записи говорит модели: git этот файл не видит, в diff его нет, в
  проект он попадёт только по галочке (`sandbox.ignored`, `ChatService._sandbox_write`). Окно: лист показывает такие
  файлы под правками, галочки сняты («… — скрыт от git», «заменит файл проекта»), полоса над полем ввода о них говорит,
  «Применить», после которого копия уйдёт вместе с ними, сперва спрашивает («Применить без скрытых от git файлов?»),
  слова ответа говорят, сколько осталось или пропало. Тексты переведены. Отступление от плана: в копиях подзадач
  координатора такие файлы окно не показывает (ВО116). Тесты
  `tests/test_sandbox.py::test_files_git_does_not_see_go_to_the_project_by_a_tick` (настоящий git: `.env` и
  `build/result.txt` идут по галочкам, `node_modules` и `__pycache__` — нет, скрытые файлы самого проекта на месте; без
  галочек ответ говорит, что два пропали с копией; папка из многих файлов — одна строка и идёт целиком),
  `::test_a_sandbox_chat_says_what_git_does_not_see` (хаб: ответ модели, список, «Применить» с галочкой) и
  `tests/test_ui.py::test_the_sandbox_shows_what_git_does_not_see` (настоящий лист); до правки — «SandboxError: not in
  the sandbox: .env, build/result.txt», модели ни слова, в окне ни строки.
- 1.3 ✓ ВО35. Копия не ломается навсегда. `sandbox.discard`: если папка осталась после `rmtree` — повтор, затем перенос
  в сторону (`<имя>.gone-<время>`), место свободно; такие папки убирает обход сирот (`sandbox.orphans`), когда их никто
  не держит. `sandbox.ensure`: папка на месте копии без `.git` — туда же, до `git worktree add`. «Отбросить» при занятом
  чате откладывается до конца хода, как «Применить» (`hub/api/sandbox.py`). Тест (настоящий процесс держит `server.log`
  в копии): после «Применить» и после «Отбросить» следующая запись модели создаёт копию заново.
  Сделано 2026-11-30 (`2bab90e`, окно — `f46045b`): `discard` убирает то, что не убрал git (и файлы «только чтение»),
  повторяет через 0,2 и 0,5 с, остаток переносит в `<имя>.gone-<время>`; `ensure` переносит в сторону папку без `.git`;
  `orphans` и `ensure` убирают перенесённое; копия делается и убирается под замком на копию. Отступление от плана:
  папку, в которой программа держит файл, Windows не даёт перенести — тогда копия создаётся рядом (`<имя>.new-<время>`),
  её файлы переносятся на место вокруг занятого файла, затем `git worktree repair`; занятый файл виден в копии как новый
  или изменённый. «Отбросить» при занятом чате: `{discarded: null, deferred: true}`, затем `sandbox.discarded` с
  `after_turn` или `sandbox.discard_failed`; окно говорит «Отбросится после хода…» и чем кончилось. Тесты
  `tests/test_sandbox.py::test_a_copy_a_program_still_works_in_is_made_anew`,
  `::test_a_folder_left_at_the_copys_place_is_moved_aside_and_swept`,
  `::test_discarding_while_the_model_writes_waits_for_its_turn`, окно —
  `tests/test_ui.py::test_a_sandbox_chat_in_the_window`. Без теста: занятый файл с именем файла из git.
- 1.4 ✓ ВО6. Цель не трогает настоящий проект как копию. `Goals._sandboxed` — истина, только когда корень, который отдал
  `tool_projects`, лежит в папке копий; копию создать не удалось — ход цели не начинается, цель «ждёт вас» со словами
  «копия «Песочницы» не создана: …»; откат без вопроса возможен только по корню внутри папки копий, иначе — карточка,
  как в чате с проектом. Файлы: `hub/goals.py`, `hub/chat.py`. Тест (`tests/test_goals.py`): непустая папка на месте
  копии — файл и правка человека в проекте целы, в `/v1/approvals` нет отката без вопроса, цель `blocked`.
  Сделано 2026-11-30 (`f628b74`): `_sandboxed` убран; `Goals._copy(root)` — истина только для корня внутри
  `chat.sandboxes`, по нему решают `_keep`, `_point`, `_back` (откат без карточки — только когда каждый корень копия).
  Копия не создана — `_begin_turn` хода не начинает, `_turn_ended` проверок не запускает: цель `blocked` со словами
  «копия «Песочницы» не создана: …». Начальная точка самого проекта не берётся; `_baselines` — раз на проект, при первом
  начавшемся ходе. `hub/chat.py` не менялся. Тест
  `tests/test_goals.py::test_a_sandbox_goal_without_its_copy_waits_and_never_goes_back_in_the_project_itself` (ветку
  копии держит рабочая папка человека: после 1.3 непустая папка копию уже не ломает); до правки файл человека удалён,
  его правка README.md отменена. Мелочь окна, не сделана: `goal_view.start` пишет «модель начала работу», когда цель
  сразу `blocked`.
- 1.5 ✓ ВО7 (слово пользователя, вопрос 2). Сторож «один файл три хода» только просит разбор причины, один раз на файл;
  остановка цели и откат без вопроса остаются за сигналами по повторяющейся ошибке (та же ошибка три хода, ошибки по
  кругу). Файлы: `hub/guard.py` (`signal`), `hub/goals.py`. Тест (`tests/test_guard.py`, `tests/test_goals.py`): один
  критерий с разным выводом, файл дописывается пять ходов — одно `investigate`, ни `blocked`, ни `rolled_back`, файл на
  месте.
  Сделано 2026-12-03 (`fc7efa5`): третий сигнал сторожа только просит разбор причины и только один раз на файл
  (`guard.looked_into`: читается из самих проверок — проверка, отправившая цель на разбор, когда ни одна ошибка не
  повторялась, была про файл; `thrashing` такой файл больше не считает и называет следующий, из двух с равным счётом —
  первый по имени); остановка цели и откат остались за повторяющимися ошибками — та же ошибка три хода, ошибки по кругу
  (`guard._repeating`, как было). Тесты
  `tests/test_guard.py::test_one_file_changed_turn_after_turn_asks_for_the_cause_once_and_never_stops_the_goal` и
  `tests/test_goals.py::test_a_file_written_turn_after_turn_is_looked_into_once_and_the_work_stays` (хаб, цель в
  «Песочнице» с одним критерием, чей вывод каждый раз другой, работник пять ходов дописывает `work.txt`: один разбор, ни
  `blocked`, ни `rolled_back`, файл на месте с пятью строками); до правки — «('blocked', 'файл work.txt менялся в 4
  ходах, а ошибок не меньше')» и ходы «…, 'investigated', 'rolled_back', …». Одна строка прежнего
  `test_the_three_signals` ждала от этого сигнала «blocked» после разбора — теперь «investigate».
- 1.6 ✓ ВО8. Откат не уходит за принятый этап. `_point` не берёт точку старше точки последнего принятого этапа
  (`stage-N`): эта точка — пол, к ней можно вернуться повторно; тупик, когда ниже пола идти некуда, — цель «ждёт вас».
  Файл: `hub/goals.py`. Тест: этап 1 принят, два тупика в этапе 2 — файлы этапа 1 на месте, второй откат идёт к
  `stage-1`, а не к «началу цели».
  Сделано 2026-11-30 (`d507c37`): `_point` при принятом этапе берёт только точку `stage-<последний принятый>` — и
  повторно, каким бы ни был её `rolled_back`; точки нет — `None`, цель ждёт человека; до первого этапа — `start`, один
  раз. Тест `tests/test_goals.py::test_going_back_never_passes_a_stage_that_was_accepted`; до правки второй откат шёл к
  «началу цели» и удалял `a.txt` этапа 1. Оговорка: число возвратов к полу не ограничено — в «Песочнице» цель остановит
  предел ходов; ветка «у пола нет точки» без теста.
- 1.7 ✓ ВО10. Откат, который не получился, так и назван. `checkpoints.restore` при `OSError` бросает свою ошибку со
  списком «возвращено» и «не возвращено»; `_go_back` в этом случае `rolled_back` не ставит, проверка говорит «откат не
  получился: файл … занят другой программой; возвращено: …», цель «ждёт вас», точка остаётся. Файлы:
  `hub/checkpoints.py`, `hub/goals.py`. Тест: файл открыт без общего доступа — путь не `rolled_back`, точка не
  потрачена, после освобождения файла откат проходит.
  Сделано 2026-11-30 (`85d1eae`): `checkpoints.RestoreError(failed, done)`; `restore` читает всё заранее, затем пишет и
  удаляет каждый файл отдельно — отказ одного не останавливает остальные. `_go_back` при `RestoreError` (и при
  `JudgeError`/`OSError` до записи) не ставит `rolled_back`, проверка `blocked` со словами «откат к точке … не
  получился: файл (занят другой программой или закрыт от записи); возвращено: …», хода не начинает, точка остаётся.
  Тесты `tests/test_goals.py::test_a_way_back_that_did_not_get_through_is_said_so_and_the_checkpoint_stays`,
  `tests/test_checkpoints.py::test_a_way_back_that_stopped_at_a_held_file_says_what_went_back_and_what_did_not`.
  «Продолжить» откат сам не повторяет: он случится при следующем тупике.
- 1.8 ✓ ВО11. Слова человека цели помечаются взятыми, только когда ход с ними начался: `_take_steering` отдаёт слова и
  их номера, отметка — после того как `_begin_turn` принял ход; ход не начался — слова остаются ждущими и видны в окне.
  Файл: `hub/goals.py`. Тест: модель выключена посреди хода — после «Продолжить» слова есть в заметке хода.
  Сделано 2026-11-30 (`291f192`): `_take_steering` заменён на `_words` (только читает слова и номера строк); номера идут
  с заметкой через `_turn` → `_turn_later` → `_begin_turn`, отметка `taken_at` — после того как `chat.go_on` принял ход,
  и только у ещё не взятых. Заметка разбора слов не несёт: они ждут хода после разбора (строки `by='hub'` больше не
  пишутся). Тест `tests/test_goals.py::test_the_persons_word_waits_until_a_turn_with_it_has_begun`; до правки список
  ждущих был пуст. Пока открыт ВО9, две заметки в очереди могут нести одни слова.
- 1.9 ✓ ВО15. Неудачная «Проверить запуск» возвращает только блок своей модели. `state.llama_trial` хранит ещё отпечаток
  файла после своей записи; файл с тех пор не менялся — возвращается копия целиком, как сейчас; менялся — из копии
  берётся только блок этой модели (`llama_config.model_blocks`, `with_block`), остальное не трогается; копии уже нет —
  ничего не возвращается, окну сказано словами. Удачная проба снимает `llama_trial`. Файлы: `hub/api/llama.py`,
  `hub/llama_config.py`. Тест (`tests/test_together.py`, файл на диске, подставной llama-swap): правка ttl, установка
  второй модели, неудачная проба — вторая модель в файле, блок первой прежний.
  Сделано 2026-11-30 (`69e4612`, окно — `5e34f64`): `state.llama_trial = (модель, копия,
  llama_config.fingerprint(записанного))`; `_take_back` под `llama_config.writing()`: файл не менялся — копия целиком,
  менялся — только блок модели (`with_block`), копии нет — `{not_restored: …}`; удачная проба и `POST /v1/llama/restore`
  снимают `llama_trial`. Окно дописывает «Прежние настройки не вернулись: …». Тесты
  `tests/test_together.py::test_a_failed_launch_trial_takes_back_its_own_models_lines_only`, окно —
  `tests/test_ui.py::test_a_local_models_launch_in_the_window`.
- 1.10 ✓ ВО25. Отмена установки убирает и блок из `config.yaml`. `Installer.cancel`, `forget` и ветка «Стоп» в `_run`
  зовут `_withdraw`, когда блок этой работы уже записан (после перезапуска на записи или пробе, `trialwait`, сбой после
  `_configure`): под замком писателей, с копией, со сверкой llama-swap и пересмотром каталога. Файл:
  `hub/model_install.py`. Тест (`tests/test_model_install.py`): строка `trial` → настоящий `Installer.start()` →
  «Отменить» — блока нет, модели нет в `/v1/models`, повторная установка даёт прежнее имя без `-2`.
  Сделано 2026-11-30 (`763df59`): вместо `_withdraw` — `Installer._out_of_config(found)`: блоки с меткой этой установки
  (`localchat_install`; чужой блок под тем же именем не трогается, блок `-cpu` модели картинок — тоже свой) убираются
  под `llama_config.writing()`, с копией, сверкой `reloaded` и возвратом копии при отказе, затем `_sync`; модель перед
  этим отпускается (`card.let_go`, `_unload`). `_leave` = блок → файлы → `cancelled`; конфиг не изменён — ничего не
  удалено, строка `failed` с причиной (422 или 502). `cancel` снимает строку с очереди до долгой части, работник обходит
  уходящую установку (`_leaving`). Тесты
  `tests/test_model_install.py::test_an_install_cancelled_after_a_restart_in_its_trial_leaves_the_config_too`,
  `::test_an_install_cancelled_while_its_trial_waits_leaves_the_config_too`,
  `::test_a_failed_install_taken_off_the_list_leaves_the_config_too`. Без теста: гонка `cancel` с работником (окно —
  микросекунды).
- 1.11 ✓ ВО36. «Применить» — всё или ничего. Перед первой записью `sandbox.apply` проверяет каждую цель (не «только
  чтение», открывается на запись); версии файлов до записи уже хранятся (`changes.keep`) — сбой посреди цикла возвращает
  записанное; маршрут отвечает словами «файл … занят другой программой — ничего не перенесено», отложенное применение
  шлёт `sandbox.apply_failed`. Файлы: `hub/sandbox.py`, `hub/api/sandbox.py`. Тест: три файла, второй «только чтение» и
  второй занят — проект прежний, копия цела, ответ словами.
  Сделано 2026-11-30 (`2eb9190`): до первой записи `apply` смотрит каждый файл проекта (`_looked_at`): не «только
  чтение» и заменим — открывается с правом удаления (`CreateFileW`, DELETE), потому что запись есть переименование
  поверх; повтор до 0,75 с. Файл, который уже такой, как надо, не пишется. Прежние байты держатся в памяти (не через
  `changes.keep`), `_write_all` при сбое возвращает записанное и убирает созданные папки. Отказ — `SandboxError` словами
  через `tr()`: оба маршрута отвечают 409, отложенное применение шлёт `sandbox.apply_failed`. Тесты
  `tests/test_sandbox.py::test_applying_is_all_or_nothing`,
  `::test_a_write_that_fails_in_the_middle_puts_back_what_was_written`,
  `::test_a_refused_apply_is_said_in_words_at_once_and_after_the_turn`.

Часть 2. Защита (ВО2, ВО58, ВО67, ВО66, ВО46, ВО28, ВО12):

- 2.1 ✓ ВО2. Страница файла рисуется не как `file://`, а через свой маленький сервер на `127.0.0.1` со случайным портом,
  живущий на время снимка: он отдаёт только файлы внутри корня (проекта или копии задачи), не секретные (`secret_file`)
  и не из папки данных AFO; остальное — 404. Страница с `http://` не может открыть `file:`-адрес — рамка с файлом вне
  проекта пуста. `page_snapshot` и `page_check` идут одним путём (`_page_of`). Файлы: `hub/snapshot.py`,
  `hub/pagecheck.py`, `hub/chat.py`. Тест (`tests/test_pagecheck.py`, настоящий Edge): страница с рамками на `.env` и на
  файл вне проекта — сервер записал отказ на `.env`, в картинке на месте обеих рамок фон; обычная страница с картинкой и
  стилем из проекта рисуется как раньше. Рядом, тем же шагом: порты AFO (`own_ports`) закрыты и для вложенных адресов
  страницы — правило хоста Edge.
  Сделано 2026-11-30 (`5f5723e`): `snapshot.page_file` отдаёт `FilePage(root, rel)`; `take` и `pagecheck.check`
  открывают его через `snapshot.Files` — свой сервер на `127.0.0.1`, порт выбирает система (`SO_EXCLUSIVEADDRUSE`), один
  на картинку, создаётся в рабочем потоке и закрывается в его `finally` (слушающий сокет, поток, открытые соединения), в
  том числе когда Edge не запустился или не уложился в срок. Отдаёт только файлы внутри корня; 404 с записью в
  `Files.refused` и журнал — секретный файл (`projects.secret_file`, и ссылка в папку секретов), папка данных хаба,
  `.git/`, путь с `\`, `:`, `..`, имя с точкой или пробелом в конце, всё, что после разрешения пути вне корня (ссылка,
  короткое имя), чужой `Host`. `snapshot.closed(own_ports)` даёт Edge `--host-resolver-rules=MAP *:<порт> ~NOTFOUND` —
  порты AFO закрыты и вложенным адресам страницы. `page_check` говорит модели «not loaded: .env (a file of secrets: it
  is not shown)»; на `/favicon.ico` ответ 204. Тесты (настоящий Edge)
  `tests/test_pagecheck.py::test_a_page_shows_no_secret_file_and_no_file_outside_the_project`,
  `::test_a_page_the_model_checks_shows_it_no_secret_and_no_page_of_afo_itself`,
  `tests/test_snapshot.py::test_the_server_of_a_pages_files_gives_the_projects_files_and_nothing_else`,
  `::test_the_server_of_a_pages_files_is_gone_when_the_picture_is_not_taken`; до правки все три рамки были нарисованы, а
  запросы дошли до «своего» порта. Не проверено: символическая ссылка (нужно право). `page_snapshot` не говорит модели,
  какие файлы отказаны (они только в журнале).
- 2.2 ✓ ВО58. Щелчок по точке и клавиша на кнопке судятся по тому, на что попадут. Перед щелчком по `x`, `y` — элемент
  UIA под точкой: дальше те же правила, что у щелчка по элементу (`FORBIDDEN` — отказ, `SENDS` — вопрос каждый раз);
  элемента нет — вопрос каждый раз, без «для этой задачи». Enter и пробел: смотрится элемент в фокусе любого вида, не
  только поле ввода, по тем же правилам. Файл: `hub/computer.py`. Тесты: правило `_allow` на записывающем `ask` (обычный
  набор); живое окно — `tests/test_computer.py` с `tests/fake_app_window.py`, не на компьютере пользователя.
  Сделано 2026-11-30 (`c4e0b88`): `Uia.at_point` проходит дерево окна (как взгляд; до 2000 элементов, больше — «не
  известно») и собирает элементы, чьё место содержит точку; `pressed_at` сводит их к одному для правил `_allow`: пароль
  и `FORBIDDEN` — отказ, `SENDS` — вопрос каждый раз; под точкой только панели окна или безымянные группы — «не видно»,
  вопрос каждый раз. Enter и пробел в любом сочетании: судится элемент в фокусе любого вида; фокус не в окне — вопрос
  каждый раз; Enter в поле текста — прежнее правило отправки. Отступления: обход дерева вместо `ElementFromPoint` (над
  окном лежит рамка AFO; цена — судятся оба перекрывающихся элемента); «не видно» уходит как `screen_send` с пометкой
  про отправку — своя пометка требует правки `hub/approvals.py`. Тесты (решение настоящее, сведения об экране даны
  данными, настоящий ввод не делается)
  `tests/test_computer_rules.py::test_a_click_at_a_point_is_judged_by_what_is_under_it`,
  `::test_enter_and_space_are_judged_by_what_has_the_focus`; до правки всё спрашивалось как `('screen_act', '', True)`.
  Написан и НЕ запускался (настоящее окно):
  `tests/test_computer.py::test_a_click_at_a_point_is_judged_by_the_element_under_it`. Следствие: в «Авто» щелчок по
  точке на содержимом без имён UIA (холст, игра) теперь спрашивается каждый раз.
- 2.3 ✓ ВО67. Место окна читается заново после ответа на карточку, перед самым щелчком; окно под точкой должно быть
  окном разрешённой программы — иначе отказ «окно перекрыто или сдвинуто». Файл: `hub/computer.py`. Тест — там же, где
  2.2.
  Сделано 2026-11-30 (`f362b68`): `Computer._spot` перед каждым настоящим щелчком заново читает `window_rect` и идёт за
  сдвинутым окном; отказ `MOVED`, если окно изменило размер или окно под точкой (`window_under`: `WindowFromPoint` +
  `GetAncestor(GA_ROOT)`, в потоке) — не это окно и не другое окно той же разрешённой программы; окна AFO не проходят
  никогда. Щелчок по точке ещё раз читает элементы под ней и отказывает, если они не те, о которых спрашивали. Отказ —
  английский `ScreenError`, как все в модуле. Тесты
  `tests/test_computer_rules.py::test_a_real_click_lands_where_the_window_stands_after_the_card` (до правки щелчок ушёл
  в 150,140 вместо 450,340), `::test_no_window_is_under_a_point_off_every_screen`. Написан и НЕ запускался:
  `tests/test_computer.py::test_a_real_click_follows_the_window_and_is_not_made_where_it_is_not`.
- 2.4 ✓ ВО66. Запрет клавиш сверяется по смыслу: имена приводятся к одному виду (`escape` → `esc`, `control` → `ctrl`),
  порядок не важен, лишний Shift не снимает запрет; в список добавлены Ctrl+Shift+Esc, Ctrl+Alt+Tab и сочетания с
  клавишей Windows. Файл: `hub/computer.py`. Тест — чистая функция `parse_keys`: все написания из находки отказаны.
  Сделано 2026-11-30 (`a1e3425`): `key_names` даёт каждой клавише одно имя (escape→esc, control→ctrl, return→enter,
  del→delete; lwin, rwin, windows, meta, super, cmd→win); сочетание отказано, когда держит все клавиши запрещённого, в
  любом порядке, что бы ни держалось ещё: Alt+Tab, Alt+Esc, Ctrl+Esc, Ctrl+Shift+Esc, Ctrl+Alt+Tab и клавиша Windows с
  чем угодно. `enter_only` и `enter_or_space` читают те же имена. Тест
  `tests/test_computer_rules.py::test_keys_that_leave_the_program_are_refused_however_they_are_written`; до правки
  проходили 15 написаний из 28.
- 2.5 ✓ ВО46. «Всегда в проекте» покрывает только правки внутри проекта: `covered` по правилу `write` смотрит путь
  правки (разрешённый, как его разрешает запись) — вне корня проекта правило не действует, идёт обычный вопрос. Файл:
  `hub/approvals.py`. Тест (`tests/test_approvals.py`): после ответа `scope=project` запись по полному пути вне проекта
  — `pending`. Живая проверка с настоящим Claude Code — по слову пользователя (вопрос 8).
  Сделано 2026-11-30 (`acb125c`, карточка — `a127a2b`): `approvals.in_project(tool, data, root)`: запись инструментов
  хаба судится `projects.resolve_inside`, запись Claude Code — по настоящему пути (`..`, ссылка наружу, регистр, черты);
  другой диск или сетевая папка — вне проекта без обращения к ним; написание, которое Windows читает по-своему (точка
  или пробел в конце имени, поток, устройство), путь без проекта или неразрешимый — не судятся, идёт вопрос; папка
  данных хаба внутри проекта — вне. `ApprovalQueue.ask` применяет правило проекта (`write` и старое, по имени
  инструмента) только при `in_project`, проверка — в `to_thread`. Ждущий запрос несёт `outside`, окно для такой записи
  не предлагает «все правки файлов в «…»». Тесты
  `tests/test_approvals.py::test_a_rule_of_the_project_answers_for_no_write_outside_it` (7 написаний внутри, 26
  снаружи), `::test_always_in_the_project_does_not_let_claude_code_write_outside_it` (подставной CLI),
  `::test_a_write_outside_the_project_is_not_offered_the_projects_rule`. С настоящим Claude Code не проверено (вопрос
  8); символические ссылки на этом компьютере не создаются — их случаи в тесте пропущены.
- 2.6 ✓ ВО28. Имя файла из репозитория проходит одну проверку до скачивания: без `\`, `:`, `..`, не полный путь, не
  служебное имя Windows (`CON`, `NUL`…), без точки и пробела в конце; `hf.variants` такие файлы не предлагает, установка
  с таким файлом отказывает словами; `_dest` и `_configure` берут путь только из проверенного имени. Файлы:
  `hub/model_install.py`, `hub/hf.py`. Тест (подставной Hugging Face отдаёт `..\..\x.gguf` и `C:\x.gguf`): 422, вне
  папки модели ничего нет.
  Сделано 2026-11-30 (`1e39d04`): `hf.safe_path(path)` — одна проверка: части через `/`, каждая не пустая, не `.` и не
  `..`, без `\ : " < > | ? *` и управляющих знаков, без точки и пробела в конце, не имя устройства Windows.
  `hf.variants` и `picture_variants` такие файлы не предлагают; `hf.repository` отдаёт их в `unsafe`, и установка такого
  варианта отвечает 422 словами. `_dest` строит путь только из проверенного имени (иначе `InstallError` 422),
  `_configure` берёт пути у него; вторая линия `_real_dest` — папка файла, разрешённая на диске, должна быть внутри
  папки установки (перед записью и удалением). Сверх плана: `_check_names` — два файла одной установки не могут быть
  одним файлом (регистр, `.part`). Строка базы с плохим именем из прошлого: «Продолжить» — `failed` со словами, список и
  чужие установки работают (`_place`). Тесты
  `tests/test_model_install.py::test_a_file_whose_name_would_leave_the_models_folder_is_not_offered_and_not_installed`,
  `::test_a_found_picture_models_file_stays_inside_its_installs_folder`,
  `::test_two_files_of_an_install_that_are_one_file_on_this_computer_are_refused`; до правки каждое имя отвечало 200 и
  файл лежал вне папки. Следствие: свой файл человека с именем устройства (`NUL.gguf`) при добавлении с диска отказан
  теми же словами.
- 2.7 ✓ ВО12. Запрет «не трогать» сверяется с путём, каким его увидит запись: `_guarded` сначала разрешает путь
  относительно корня проекта (как `resolve_inside`), потом зовёт сторожа. Файлы: `hub/chat.py`, `hub/guard.py`. Тест
  (`tests/test_guard.py` и цель на хабе тестов): `src/../migrations/0.sql` и полный путь отказаны и идут в счёт трёх
  попыток.
  Сделано 2026-11-30 (`f8712e7`): `ChatService._guarded` стал `async` и для записи зовёт `chat._written(ctx, args)` в
  потоке — путь разрешается от корня проекта тем же `resolve_inside`, что и запись (в «Песочнице» корень — копия);
  `guard._path` читает каждое имя, как его открывает Windows (точки и пробелы в конце, `::$DATA`). Тем же закрыто
  «только: src/» (`src/../README.md` проходило). Тесты
  `tests/test_goals.py::test_another_spelling_of_the_path_does_not_get_round_dont_touch` (три записи отказаны, цель
  `blocked` «3 попытки нарушить ограничения»), `tests/test_guard.py::test_dont_touch_holds_however_the_path_is_spelled`;
  до правки файлы в `migrations/` были созданы.

Часть 3. Хаб не зависает и слушается (ВО43, ВО44, ВО45, ВО5, ВО9, ВО16, ВО51, ВО52, ВО53, ВО3, ВО65):

- 3.1 ✓ ВО43. Остановка хаба сама снимает то, чего ждут запросы. `POST /v1/shutdown` до `should_exit` зовёт «отпустить
  ждущих»: ждущие карточки и вопросы Claude Code истекают со словами «хаб останавливается», идущие ответы получают
  «Стоп» (то, что сейчас стоит в уборке после ожидания, `hub/server.py`); `uvicorn.Config` получает срок на запросы в
  работе; `python -m hub stop` ждёт, пока процесс хаба кончится и замок освободится, а не только молчания `/v1/health`.
  Файлы: `hub/api/system.py`, `hub/server.py`, `hub/__main__.py`. Тест (`tests/test_together.py`, живой uvicorn, ждущий
  `approval_prompt`): после `/v1/shutdown` хаб кончается за секунды, `hub.lock` свободен, второй хаб стартует.
  Сделано 2026-12-01 (`d9b4470`, `b0750d0`): `server.release_waiting(app)`: очередь помечается «хаб останавливается»
  (`ApprovalQueue.stop_waiting`), идущие ответы кончаются как по «Стоп» (`chat.stop`), каждая ждущая карточка
  закрывается `expired` со словами `STOPPING` («nobody answered: the hub is stopping» — английские, как остальные слова
  модуля для модели; `ApprovalQueue.release`), вопросы истекают (`autonomy.expire_all`); запрос, пришедший во время
  остановки, закрывается сразу. `POST /v1/shutdown` зовёт это до `should_exit` (сбой там уходит в журнал, хаб всё равно
  останавливается — `b0750d0`), уборка `lifespan` — вместо голого `chat.stop()`.
  `uvicorn.Config(timeout_graceful_shutdown=GRACE_S)`, 5 с. `python -m hub stop`: процесс берётся по pid из `hub.json`
  до вопроса (`_hub_process`), ждёт `_ended` — процесс кончился и `hub.lock` берётся; срок ответа на `/v1/shutdown` 30 с
  (`ASK_TIMEOUT_S`). Отступления: при `everything` llama-swap останавливается после ответов, а не до; `/v1/shutdown`
  отвечает после конца ответов (до ~12 с, окно ждёт 60); вопрос Claude Code истекает, но слышит прежнее «the chat was
  stopped» (`hub/mcp_server.py` `answers_to` не менялся). Тесты
  `tests/test_together.py::test_shutdown_lets_go_of_the_cards_and_questions_its_requests_wait_for` (живой uvicorn,
  подставной CLI; до правки «20 s after /v1/shutdown the hub still runs»),
  `::test_stop_waits_for_the_hubs_process_to_end_and_the_next_hub_starts` (два настоящих процесса хаба; до правки «Хаб
  остановлен» через 1,5 с при живом процессе; после — 1,0 с, процесса нет, замок свободен),
  `tests/test_api.py::test_the_hub_stops_even_when_letting_go_of_its_requests_fails`. Не проверено: настоящий Claude
  Code, Ctrl+C в консоли, «Выход» с настоящим llama-swap.
- 3.2 ✓ ВО44. Фильтр секретов — за время, пропорциональное длине: в `ASSIGNMENT` имя начинается с границы и ограничено
  по длине, перебора с каждой позиции нет. Файл: `hub/secret_filter.py`. Тест (`tests/test_secret_filter.py` или где
  лежат его случаи): строка в 16 тыс. и в 200 тыс. знаков — доли секунды; весь прежний набор секретов замазывается так
  же, как до правки (сверка «до и после» на случаях тестов).
  Сделано 2026-12-01 (`4bb1e14`): в `ASSIGNMENT` имя пробуется один раз на серию своих знаков: взгляд назад (серия
  начинается здесь), взгляд вперёд (в серии есть слово секрета), серия берётся целиком (`++`). Сверх плана — ещё три
  места, квадратичные на тех же строках: схема в `URL_PASSWORD` читается так же; блок ключа и JWT в `TOKEN` находит по
  началу `_OPENING`, а доводит `_tokens` (одна неудача запоминается для следующих начал) — `redact` зовёт её вместо
  `TOKEN.sub`. Ограничения длины имени нет: оно меняло бы, что замазывается. Строка 16 тыс. знаков: 7,8 с → 0,003 с; 200
  тыс.: 0,03–0,07 с. Тесты `tests/test_secret_filter.py::test_a_long_line_is_filtered_in_a_fraction_of_a_second` (16 и
  200 тыс., 19 видов строк, в дочернем процессе; до правки не кончилось за 30 с),
  `::test_what_is_masked_is_what_was_masked_before` (56 случаев с полным ожидаемым выводом). Сверка «до и после»: 71
  текст из 71 одинаково, 1,25 млн случайных текстов на итоговом коде и 532 файла репозитория — одинаково. Остаётся
  линейная цена: текст в 2 МБ держит цикл 0,3–0,9 с.
- 3.3 ✓ ВО45. Проверка команды — так же: последняя ветка `OPAQUE` заменена двумя простыми поисками по строке («есть
  запуск» и «есть раскодирование»); `opaque` и `destructive` считаются один раз при вопросе и хранятся со строкой
  разрешения, `_row` их не пересчитывает. Файл: `hub/approvals.py`. Тест: команда в одну строку на 16 тыс. знаков —
  вопрос и список за доли секунды; прежние случаи дают те же ответы.
  Сделано 2026-12-01 (`c0cabf7`): последняя ветка `OPAQUE` заменена `decoded_run`: два поиска на строку (`LAUNCH`,
  `DECODING`). `flags(tool, data)` считает `destructive` и `opaque` один раз — при вопросе (`ask`) и отказе (`refused`)
  — и они хранятся в строке (миграция `068_approval_flags.sql`, два столбца, NULL у прежних строк); `_row` читает
  столбцы и считает заново только при NULL; `grant_key(..., wipes=)` берёт готовое. Команда в 16 тыс. знаков: вопрос
  13,6 с → 0,02 с, список 9,75 с → 0,005 с. Тесты
  `tests/test_approvals.py::test_a_long_command_in_one_line_is_asked_and_listed_at_once` (три вида строки),
  `::test_decoded_text_run_is_found_by_two_plain_searches_as_it_was_by_one_pattern`,
  `::test_what_a_request_is_is_read_once_and_kept_with_its_row`,
  `::test_requests_kept_before_the_flags_are_read_after_the_migration`. Сверка: 168 команд файла под четырьмя
  инструментами — 672 ответа одинаковы. Следствие: карточка хранит то, что было верно при вопросе. Не проверено:
  миграция на настоящей базе пользователя.
- 3.4 ✓ ВО5. «Пауза» и «Снять» во время проверки держатся. После проверок `_turn_ended` перечитывает цель: не `active` —
  итог проверки записывается, статус не меняется, следующий ход не начинается; `_checked` пишет статус только поверх
  `active`; `_turn` и `_begin_turn` сверяют статус; «Пауза», «Снять» и «Стоп» останавливают идущие команды проверки.
  Файл: `hub/goals.py`. Тест: долгая команда критерия, «Пауза» и «Снять» во время неё — нового хода нет, `cleared`
  остаётся с `ended_at`, новую цель поставить можно.
  Сделано 2026-12-01 (`cd3cbe9`, маршрут «Стоп» — `21ada9e`): `_status(..., over=(...))` — одна условная запись, None и
  без события, если не записала; `_checked` пишет статус только поверх `active`; `pause` — поверх `active`, `resume` —
  поверх ждущих, `clear` — поверх открытых. `_Check` и `_Watched` знают терминал идущей команды проверки; `pause`,
  `clear` и `Goals.stop` (сторона «Стоп»: цель `paused` «остановлено: проверка прервана») зовут `_stop_check` — дерево
  процессов команды снимается через `terminals.kill`, следующая не начинается. `_turn_ended`: остановленная проверка или
  цель не `active` — строка проверки записана (`_record`), статус не тронут, хода нет; `_turn` и `_begin_turn`
  перечитывают статус. `POST /v1/conversations/{id}/cancel` спрашивает и цель (`21ada9e`). Отступления: путь записанной
  проверки — `paused` и для снятой цели (у `goal_checks.route` нет другого подходящего значения), слово человека — в
  `detail`; пауза во время судьи его запрос не отменяет — он кончается, строка хранится, ничего не решается; `pause` по
  цели, которую проверка закрыла в тот же миг, отвечает 404 (было 409). Тесты (настоящая команда, дерево процессов
  снято, файл свободен) `tests/test_goals.py::test_pause_and_stop_pressed_while_the_check_runs_hold`,
  `::test_clear_pressed_while_the_check_runs_holds_and_a_new_goal_may_be_set`,
  `::test_pause_pressed_as_the_check_ends_holds`, `::test_clear_pressed_as_the_check_ends_is_not_written_over`,
  `::test_the_chats_stop_button_reaches_a_check_at_work`; до правки шёл второй ход, а снятая цель становилась `budget`
  без `ended_at`.
- 3.5 ✓ ВО9. Один ждущий ход на цель: «Пауза» отменяет ход, ждущий видеокарту; «Продолжить» не ставит второй; ход не
  начинается, пока идёт проверка прошлого (`_checking`). Файл: `hub/goals.py`. Тест: очередь видеокарты занята, «Пауза»
  и «Продолжить» — одна заметка `start`, проверки записаны своим ходам.
  Сделано 2026-12-01 (`8bd5eff`): `_later` — `dict[goal_id, Task]`: один ждущий ход на цель, новый заменяет прежний;
  `pause` снимает только тот ждущий ход, который нашла, `clear` — снимает (`_unqueue`). `turn_ended` создаёт `_Check`
  сразу под замком; «Продолжить» и новая цель во время проверки оставляют ход в её `then` (`_left`, `_resumed`) — он
  начинается, когда проверка убрана. `_begin_turn(…, laned)`: последний взгляд — цель в работе, чат свободен, проверки
  нет; метки хода ставит после него и снимает только свои. Тесты
  `tests/test_goals.py::test_pause_and_resume_while_the_turn_waits_for_the_card_leave_one_turn`,
  `::test_resume_that_lands_inside_the_pause_keeps_its_waiting_turn`,
  `::test_resume_while_the_check_still_runs_begins_no_turn_beside_it`; до правки заметок `start` было две, а ход шёл
  рядом с проверкой. Только рассуждением, без теста: пауза, пока терминал команды ещё запускается; два `_begin_turn`
  наперегонки; `then`, когда `_turn_ended` упал.
- 3.6 ✓ ВО16. Команда, которую AFO не разобрала, не ломает остальное. `model_view` читает числа терпимо (`all`, `auto`,
  непонятное — «как написано», поле помечено); `GET /v1/llama/models` отдаёт остальные модели; рабочая задача подбора
  ловит любую ошибку одной модели — работа «не вышло» со словами, очередь идёт дальше. Файлы: `hub/llama_config.py`,
  `hub/tuning.py`. Тест (файл на диске, читающий поток — Правило 3): `-ngl all`, `-c 32k`, файл не в UTF-8 — список
  открывается, подбор кончается словами, новый «Подобрать» берётся.
  Сделано 2026-12-01 (`b2777d7`, маршрут подбора и окно — `23dd346`): `model_view` читает `auto` и `all` у слоёв; число,
  которое не разобрано (`-c 32k`, `-np auto`), не роняет: поле получает своё «не сказано», а в `as_written` — слова как
  написано, в `unread` — они же, как в команде (`-c 32k`); при сохранении другого поля слова остаются в файле.
  `llama_config.read` (для записи: не UTF-8 — `ConfigError` словами) и `shown` (для показа: читается с заменой, вторым
  значением — что не так); `GET /v1/llama/models` отдаёт список и `problem`, `PUT` отвечает 422; `POST /v1/tune/…`
  читает как список (`23dd346`). `Tuner.tune` и шаги после llama-bench ловят любую ошибку одной модели — «не вышло»
  словами (`_words`; непредвиденная — с трассой в журнал), очередь идёт дальше; модель с неразобранным числом подбор
  отказывает, называя его. Окно: `model_setup.launch_problem` говорит это рядом с настройками. Отступление: подбор такую
  модель не меряет «с умолчанием» — отказывает. Тесты
  `tests/test_llama_config.py::test_a_command_afo_does_not_read_breaks_nothing_else` (файл на диске, читающий поток),
  `tests/test_tuning.py::test_a_command_afo_does_not_read_ends_its_tuning_in_words`,
  `::test_a_step_that_falls_as_nobody_foresaw_keeps_what_the_steps_before_gave`,
  `::test_a_tuning_is_asked_for_with_a_config_not_in_utf8`,
  `tests/test_ui.py::test_a_local_models_launch_in_the_window`; до правки `ValueError: invalid literal for int()` из
  списка и из задачи подбора. Не сделано: `restore` и `_take_back` (`hub/api/llama.py`) читают копии строго в UTF-8.
- 3.7 ✓ ВО51. Упавший MCP-сервер виден. Рядом с `_hold` — слежение за сеансом (конец процесса или молчание на
  проверочный вопрос): статус «не отвечает», инструменты убраны из новых чатов, событие окну, одна попытка запустить
  заново в очереди сервера (`_turn`); вызов, упавший с «Connection closed», ведёт туда же. Файл: `hub/mcp_client.py`.
  Тест (`tests/test_mcp_client.py`, настоящий `tests/fake_mcp_server.py`, процесс убит): за секунды статус не «готов»,
  `definitions()` пуст; после перезапуска — снова три инструмента и одна программа.
  Сделано 2026-12-01 (`be8434b`, окно — `23dd346`): рядом с готовым сеансом сервера-программы — `_watch`: каждые 10 с
  (`WATCH_S`) и сразу после вызова, который упал или не дождался ответа, сервер спрашивается о своих инструментах мимо
  кэша SDK (ping в протоколе 2026-07-28 нет); не во время идущего вызова хаба. Программа кончилась или нет ответа 20 с —
  `_lost`: `mcp.status` с новым `state: unresponsive` и причиной в `detail`, инструменты убраны из новых чатов и из
  классов разрешений, одна попытка запуска заново (`_again` → `connect(after=…)` в очереди сервера); сеанс, который сам
  такой перезапуск, перезапускается ещё раз только после 300 с работы (`STEADY_S`). `_disconnect` и `stop` снимают
  перезапуск в пути. Окно: слово «не отвечает» (`mcp_view.STATES`). Отступления: следятся только серверы-программы
  (stdio) — у сервера по адресу миг без сети кончил бы рабочий сеанс; конец процесса замечается за до 10 с или сразу по
  упавшему вызову. Тесты (настоящий `tests/fake_mcp_server.py`, процесс убит и заморожен, программы считаются по pid)
  `tests/test_mcp_client.py::test_a_server_that_died_after_its_start_is_seen_and_started_again`,
  `::test_a_server_that_stopped_answering_is_seen_too`,
  `::test_a_server_busy_with_a_long_call_is_not_taken_for_a_dead_one`,
  `tests/test_ui.py::test_outside_mcp_servers_in_connections`; до правки через 5 с после убийства сервер «ready» с тремя
  инструментами.
- 3.8 ✓ ВО52, ВО53. `/v1/openai`: уход клиента останавливает модель и идёт в расход. Путь без потока следит за разрывом
  и ставит `cancel`; оба пути при обрыве пишут строку расхода — оценку по отправленному и полученному, с пометкой
  «оценка» и «оборван», как «Стоп» чата. Рядом: прокси сверяет и оценку стоимости (`too_dear`), как чаты; проба
  инструментов у платной модели проверяет бюджет и пишет расход. Файлы: `hub/api/openai.py`,
  `hub/api/model_settings.py`. Тест (`tests/test_openai_proxy.py`, живой uvicorn, подставной платный провайдер): клиент
  ушёл — провайдер остановлен за секунду, в `usage` одна строка.
  Сделано 2026-12-01 (`f5b0785`, `a4a1e79`): ответ провайдера читает своя задача запроса (`read` в `_complete`) через
  `until_cancelled`; `_left` ждёт `http.disconnect` и ставит `cancel` — и для ответа без потока; строка расхода пишется
  в одном месте, один раз: у оборванного — оценка `_cut_usage` (числа провайдера, где есть; иначе `fit.estimate` и
  полученные знаки), `estimated=1`, `meta.cancelled=true`. Соединение с провайдером закрывается за 0,01–0,07 с, у
  замолчавшего провайдера — за ~1 с (срок `until_cancelled`). `a4a1e79`: прокси сверяет оценку стоимости
  (`budgets.upper_cost`, `too_dear` → 402 `insufficient_quota`); проба инструментов у платной модели отказывает 402 при
  исчерпанном бюджете и пишет расход (`_Counted`, `_spent` — общий с «Проверить»). Отступления: запрос, который
  провайдер отказал, строки не оставляет (как в чатах); проба сверяет `budgets.reached`, не оценку. Тесты (живой
  uvicorn, клиент рвёт сокет, подставной платный сервис)
  `tests/test_openai_proxy.py::test_a_client_that_left_stops_the_model_and_its_answer_is_counted` (три вида),
  `::test_a_request_that_ended_leaves_one_row_and_one_the_provider_failed_none`,
  `::test_a_request_that_may_cost_more_than_the_budget_has_left_is_refused`,
  `::test_the_tools_probe_of_a_paid_model_is_counted_and_held_to_the_budget`; до правки модель дописывала ответ 5,9 с
  никому, строк расхода 0.
- 3.9 ✓ ВО3. Чужой ответ на порту llama-swap — это «не отвечает»: `llama_swap_sample` любую не ту форму ответа считает
  недоступностью и ищет, чья программа держит порт; одинаковая ошибка цикла пишется в журнал один раз, а не каждые 2 с.
  Файл: `hub/system_status.py`. Тест (`tests/test_status.py`, настоящий маленький HTTP-сервер со страницей на порту):
  `system.status` уходит с `reachable: false` и `taken_by`, в журнале одна строка.
  Сделано 2026-12-01 (`bfce09e`): `_running(answer)` — модели llama-swap или None, когда ответ не его (не объект,
  `running` не список, элемент не модель с состоянием); `llama_swap_sample` при странице, чужом JSON или не UTF-8 отдаёт
  `reachable: false` и ищет, кто держит порт (в потоке); `StatusMonitor._loop` пишет сбой, только когда он не тот же,
  что прошлый, и «status sample works again» — когда прошёл. Следствие: объект без `running` теперь «не llama-swap» (был
  «ничего не загружено»). Тесты (настоящий HTTP-сервер на порту от системы)
  `tests/test_status.py::test_another_programs_answer_on_llama_swaps_port_is_llama_swap_not_answering` (шесть видов
  ответа), `::test_the_same_failure_of_the_status_loop_is_written_once`; до правки `system.status` не уходил, а «status
  sample failed» в журнале — 78 раз.
- 3.10 ✓ ВО65. `page_check` отвечает на окна `alert`, `confirm`, `prompt` (принимает) и пишет в отчёте, что страница их
  показала и с каким текстом. Файл: `hub/pagecheck.py`. Тест (настоящий Edge): страница с `alert('hello')` — отчёт за
  секунды, в нём слова об окне.
  Сделано 2026-12-01 (`05edcc7`): `_DevTools._took`: на `Page.javascriptDialogOpening` сразу отвечает
  `Page.handleJavaScriptDialog` (OK; у `prompt` — его же текст по умолчанию); `call` держит свой номер запроса. `report`
  называет окна до ошибок консоли: «The page opened dialog windows (N) … the check pressed OK in each» и строки «-
  alert: hello». Сверх плана: больше 20 окон за одно открытие — отказ словами за 0,6 с, а не 45 с ожидания. Тест
  (настоящий Edge) `tests/test_pagecheck.py::test_a_page_that_opens_an_alert_is_checked_and_its_windows_are_told`
  (alert, confirm, два prompt, бесконечный alert; отчёт за 2,6 с); до правки «Edge did not answer (Runtime.evaluate)»
  через 31,65 с. Не проверено: `page_snapshot` на странице с `alert`; описание инструмента об окнах не говорит.

Часть 4. Запуск и подбор локальной модели (ВО17–ВО24):

- 4.1 ✓ ВО17. Смена контекста пишет `metadata: context:` и у блока человека (создаёт `metadata:`), а подбор сверяет то,
  что сам записал; подставной `FakeLlamaSwap` перестаёт выдумывать `meta.context` из команды — отдаёт только записанное
  в `metadata:`, как настоящий. Файлы: `hub/llama_config.py`, `hub/tuning.py`, `tests/test_llama_config.py`
  (подставной). Тест: блок без `metadata:` — смена контекста принята, подбор применён. До шага — сверка с настоящим
  llama-swap на стенде (без моделей, по слову пользователя, вопрос 8): что именно он отдаёт в `/v1/models`.
  Сделано 2026-12-01 (`8e5d749`): до шага, по слову пользователя 2026-11-30 «можешь проводить проверки сам» (вопрос 8),
  спрошен настоящий llama-swap v267 со стенда (`D:\AFO-stand48\stand45\home\engines\llama-swap`), свой порт, без
  моделей: «модель» — программа, которая записывает слова своего запуска и отвечает 200. Он отдаёт в `meta.llamaswap`
  то, что написано в `metadata:` блока (число — числом, число в кавычках — строкой), и `type: model`; у блока без
  `metadata:` контекста нет. `edit()` с новым контекстом пишет `context:` в `metadata:` блока (`_tell_context`): поверх
  значения, где строка есть (в кавычках, `32k`, комментарий остаётся), новой строкой, где у `metadata:` его нет, с самим
  `metadata:` в конце блока, где нет и его; `told_context(text, id)` — что файл заставит llama-swap сказать. `reloaded`
  сравнивает сказанное как текст, отсутствие — не совпадение. Маршрут `PUT /v1/llama/models/{id}` ждёт `told_context`
  нового текста, только когда он не тот, что у прежнего; подбор (`Tuner._write`) контекста не ждёт — он его не менял.
  Подставной `FakeLlamaSwap` отдаёт только `metadata:` блока и `type`, для любого движка; ни один прежний тест от этого
  не изменился. Отступления: контекст, который в команде уже стоит, `metadata:` не создаёт (ни байта не меняется);
  `metadata:` на строке ключа в виде, отличном от `{…}`, не трогается — правка тогда принимается без знака. Тесты
  `tests/test_llama_config.py::test_a_new_context_is_written_into_the_blocks_metadata`,
  `::test_a_new_context_of_a_persons_own_block_is_taken`,
  `tests/test_tuning.py::test_the_tuning_of_a_persons_own_block_is_applied`; до правки 502 «llama-swap не принял правку
  (llama-swap ещё не перечитал файл) — конфиг возвращён» и «с новыми настройками модель не запустилась». После шага —
  тот же настоящий llama-swap: у шести рукописных блоков новый контекст назван через 1,5–2,1 с.
- 4.2 ✓ ВО18. Правка без смены контекста считается принятой не раньше, чем llama-swap мог перечитать файл (то же
  ожидание `WATCH_S`, что у подбора); проба, встретившая «group is shutting down», повторяется один раз и только потом
  судит. Файлы: `hub/llama_config.py`, `hub/api/llama.py`. Тест: `reread_s = 2`, проба сразу после записи — «ok», правка
  на месте.
  Сделано 2026-12-01 (`807d8fb`): `llama_config.WATCH_S = 3.0` (настоящий llama-swap смотрит файл раз в 2 с, правку
  видел через 0,4–1,4 с); `tuning.WATCH_S` — то же имя. `reloaded(..., watch_s=)` говорит «да» не раньше, чем через
  `watch_s` после вызова, спросив список ещё раз; ждать начинает только после ответа llama-swap — тот, что не отвечает,
  ждётся не дольше прежнего. `_verify` (`hub/api/llama.py`) даёт `watch_s`, когда у записи нет знака контекста: правка
  листа, «Вернуть копию», возврат после неудачной пробы. Проба, встретившая «shutting down» (`tuning.RELOADING`),
  спрашивается ещё раз через 2 с (`TRIAL_RETRY_S`) и только потом судится. Следствие: сохранение без смены контекста
  стало на ~3 с дольше, и столько же ждёт установка или подбор, которым нужен замок записи (худшее — 3 + 15 с, если
  llama-swap перестал перечислять модели). Сроки окна длиннее (`app/hub_client.py`: 60 с на запись, 330 с на пробу).
  Тесты `tests/test_llama_config.py::test_a_change_counts_as_read_when_llama_swap_could_have_read_it` (`reread_s = 2`;
  до правки проба — 500 «group is shutting down», правка возвращена),
  `::test_a_llama_swap_that_does_not_answer_is_not_waited_for_longer`. На настоящем llama-swap: «проверено» через 3,0 с,
  запуск сразу после — уже с новым `-ngl`.
- 4.3 ✓ ВО19. Команда читается так же, как её читает llama-swap: строки с `#` — не команда, `\` в конце — перенос; при
  повторе флага читается и правится последний; новый флаг встаёт в настоящую строку, не после переноса. Файл:
  `hub/llama_config.py`. Тест: файлы из находки — лист показывает настоящие числа, после сохранения llama-server получил
  бы новое значение (разбор той же функцией, что и запуск подбора).
  Сделано 2026-12-01 (`fb304ac`): `_Cmd` — блок `cmd: |` как одна команда: строка-комментарий (и с отступом) в неё не
  входит — не читается, не правится, не место для нового флага; `#` внутри строки — слово, как у настоящего llama-swap
  (проверено на нём: хвост `# tail` уходит программе словами); `\` в конце строки — перенос, флаг и значение могут
  стоять на двух строках, новый флаг встаёт перед переносом. `_flag` находит последнее вхождение, `_set_flag` правит
  последнее и убирает все. `view["command"]` — команда, как её запустит llama-swap. `match_build` и `with_flags` идут по
  словам команды, комментарии не трогают. Отступления: значение ставится, только если следующее слово — не флаг (`-fa
  --jinja` → `-fa on --jinja`, раньше затиралось `--jinja`); строка, которую опустошила `edit()`, остаётся пустой (или с
  одним `\`) — удаляет опустевшие только `match_build`. Тест
  `tests/test_llama_config.py::test_a_command_is_read_and_changed_as_llama_swap_reads_it` (четыре рукописных блока, файл
  на диске под читающим потоком; слова сверяются с `CommandLineToArgvW` Windows); до правки `(8192, 20) == (4096, 10)` —
  числа из комментария. На настоящем llama-swap: шесть блоков (комментарии, переносы, значение на другой строке, повтор
  флага) — слова, которые читает AFO, те же, что получила программа, до правки и после неё.
- 4.4 ✓ ВО20. Правка флага меняет только его слово в строке, остальная строка остаётся байт в байт; разбор слов понимает
  `\"` внутри кавычек. Файл: `hub/llama_config.py`. Тест: строка с `--chat-template-kwargs
  "{\"enable_thinking\":false}"` после `match_build` и после правки соседнего флага не изменилась.
  Сделано 2026-12-01 (`6f9bc7c`): `_Row` — строка как отступ, слова, промежутки и конец: изменённое слово меняет только
  себя, снятый флаг забирает свой промежуток, нетронутая строка возвращается байт в байт (двойные пробелы, табуляция,
  пробелы в конце). `_TOKEN` читает `\"` внутри двойных кавычек как знак слова; `_argument` — слово, каким его получит
  программа (кавычки сняты, `\"` → `"`, по правилу Windows); `arguments()`, `model_view` и `_command_facts` читают через
  неё. `_unquote` для значений YAML не менялся. Отступление: `match_build` удаляет только ту строку, которую сам
  опустошил (раньше — любую пустую в блоке). Тест
  `tests/test_llama_config.py::test_a_changed_flag_changes_only_its_own_word_in_the_line`; до правки `"{\"
  enable_thinking\":false}"` — пробел внутри слова. На настоящем llama-swap: строка с `--chat-template-kwargs
  "{\"enable_thinking\":false}"`, двумя пробелами и табуляцией после правки соседних флагов — та же, программа получила
  `{"enable_thinking":false}`.
- 4.5 ✓ ВО21. Запись подбора и её проверка — одно целое: перед записью подбор кладёт в базу «проверяется» (модель, имя
  копии); остановка посреди проверки возвращает копию; хаб, найдя такую запись при старте, возвращает копию и ставит
  подбор модели в очередь заново. Файл: `hub/tuning.py`. Тест: остановка во время долгой проверки — в конфиге прежние
  настройки, после старта подбор снова в очереди.
  Сделано 2026-12-01 (`92030af`): перед записью подбор кладёт в `settings` запись `tune.checking` (`_marked`): модель,
  файл, имя копии, отпечаток записанного, автоматический ли подбор; запись уходит с вердиктом проверки. Остановка хаба
  (`Tuner.stop` → `_leftover(stopping=True)`) возвращает настройки до выхода: вся копия, если файл таков, каким его
  оставил подбор, иначе — только строки модели (`_take_back`); запись остаётся без имени копии — следующий хаб меряет
  модель заново и ничего не возвращает поверх правки человека. Убитый хаб оставил запись целой — `Tuner.start`
  возвращает настройки и ставит модель в очередь. Запись и возврат не режутся отменой пополам (`_whole`). Ни старт, ни
  остановка не ждут llama-swap; замок записи ждётся не дольше 3 с (`LOCK_S`). Отступления: в записи есть ещё путь файла,
  прежнее имя модели (для переименования) и время; модель после перезапуска меряется как фоновая — ждёт 180 с тишины на
  видеокарте, и подбор «руками» тоже; «Остановить» не менялось — оно проверку не отменяет. Тесты
  `tests/test_tuning.py::test_the_hubs_stop_during_the_check_takes_the_settings_back_and_they_are_measured_again` (до
  правки в конфиге остались `-b 2048 -ub 2048 -t 16`), `::test_the_hubs_stop_does_not_cut_the_tunings_write_in_half`
  (настоящий читатель держит файл), `::test_settings_a_killed_hub_left_unchecked_are_taken_back_at_the_next_start`
  (шесть случаев). Не проверено: настоящее убийство процесса хаба посреди проверки; старт и остановка через uvicorn;
  пути «замок не дождались» и «запись не удалась» — без теста.
- 4.6 ✓ ВО22, ВО23. Путь внутри одинарных кавычек YAML пишется с удвоенным `'` одной функцией — той, что уже делает это
  в `strata_block`, — в `engines.write_config` и в обновлении `hub/setup.py`; один способ читать `config.yaml` — с
  меткой BOM или без, запись сохраняет файл таким, каким он был. Файлы: `hub/engines.py`, `hub/setup.py`,
  `hub/llama_config.py`. Тест: путь с апострофом — файл читается PyYAML; файл с BOM и первой строкой `models:` — список
  моделей есть, после правки метка на месте.
  Сделано 2026-12-01 (`4c1be81`, `2ee5826`, `a4d3334`): апостроф: `engines.single_quoted` пишет значение в одинарных
  кавычках YAML с удвоенным `'`, `engines.macro_of(server)` — путь программы для макроса; ими пишут мастер
  (`write_config`), обновление llama.cpp (`hub/setup.py`), `strata_block` и установка движка картинок
  (`_configure_pictures`, макросы `sd_server` и `sd_server_cpu` — `a4d3334`); `llama_config.macros` читает `''` как один
  `'` (`_scalar`). Метка BOM: `llama_config.read` и `shown` отдают текст без неё (`utf-8-sig`), `write` ставит её
  обратно, если у файла она была (смотрит первые три байта только что сделанной копии), второй не ставит; через
  `read`/`shown` читают мастер и обновление, `resources.scan`, проверка системы и архив для поддержки, выбор конфига в
  «Настройки → Запуск», установщик (`config_text`), возврат после неудачной пробы, глубины рассуждения и «берёт ли
  шаблон инструменты» (`efforts_now`, `tools_now` — `a4d3334`). Сверх плана: файл не в UTF-8 больше не роняет архив для
  поддержки и чтения «только показать». Отступление: PyYAML в проекте нет — тесты читают значение по правилу YAML сами
  (`yaml_reads`), тот же файл один раз прочитан PyYAML 6.0.3 руками. Тесты
  `tests/test_engines.py::test_an_apostrophe_in_the_engines_folder_leaves_the_first_config_valid`,
  `tests/test_setup.py::test_an_update_under_a_folder_with_an_apostrophe_leaves_the_config_valid`,
  `tests/test_model_install.py::test_a_picture_engine_under_a_folder_with_an_apostrophe_leaves_the_config_valid` (до
  правки «not YAML: … after the closing quote comes 'Brien/…»),
  `tests/test_together.py::test_a_config_that_begins_with_the_utf8_mark_is_read_and_keeps_it` (`models:` и `macros:`
  первой строкой; до правки 422 «в config.yaml нет раздела models»),
  `tests/test_engines.py::test_the_utf8_mark_is_not_the_configs_text_and_a_write_keeps_it`,
  `tests/test_llama_config.py::test_the_models_templates_are_read_from_a_config_that_begins_with_the_utf8_mark`. На
  настоящем llama-swap: файл с меткой и макросом с путём через папку `O'Brien` он читает и запускает; после восьми
  записей AFO метка одна.
- 4.7 ✓ ВО24 и округление ttl. `resources.strata_check` — под своим замком: проверка «уже качается» и запуск
  неразделимы; окно не зовёт `load()` второй раз, пока первый не ответил. Лист запуска шлёт ttl, только когда поле
  правили, и хранит секунды как есть. Файлы: `hub/resources.py`, `app/ui/setup_view.py`, `app/ui/model_setup.py`. Тест:
  две проверки разом — одна установка; модель с ttl 100 после сохранения другой настройки — 100.
  Сделано 2026-12-01 (`59b6914`, `0cdc6f8`): `Resources.strata_check` идёт под своим замком (`_strata_look`, по одному
  на цикл событий): взгляд «уже качается?» и запуск загрузки — одно целое, во время самой загрузки замок не держится;
  второй взгляд отвечает «качается». Окно: `SetupView.load()` — один вопрос хабу за раз (`_loading`), отметка снимается
  и на ответе, и на ошибке. Отступление: вызов, пришедший до ответа, не отбрасывается, а идёт один раз после него
  (`_load_again`) — ответ в пути может быть старше события; два вопроса от события и мастера идут друг за другом, не
  вместе. ttl: `model_setup.ttl_shown` показывает минуты до десятой, мельче — где десятая показала бы ненулевой ttl
  нулём (2 с — «0.03»); `launch_changes` пишет `ttl`, только когда число в поле не то, что лист сам показал. Тесты
  `tests/test_strata.py::test_two_looks_at_once_put_strata_in_once` (до правки релиз спрошен дважды, одна установка
  умерла на файле другой: «[WinError 32] … strata-feed.json.part»),
  `tests/test_ui.py::test_the_window_asks_the_hub_to_look_one_question_at_a_time`,
  `::test_a_local_models_launch_in_the_window` (ttl 100, 500, 2, 1, 900, 0; до правки `{'ttl': 102}`),
  `::test_writing_a_model_larger_than_the_card_asks_first`. Не проверено: через `POST /v1/setup/check` и с настоящим
  окном.

Часть 5. Установка моделей (ВО26, ВО27, ВО29–ВО33):

- 5.1 ✓ ВО26. `add_local` пропускает строки без файлов (Strata). Тест: строка Strata и «Добавить» — модель добавлена.
  Сделано 2026-12-02 (`4b12b6b`): `add_local` пропускает строки без файлов (`and r["files"]`). Тест
  `tests/test_strata.py::test_a_model_from_the_disk_is_added_beside_a_strata_install` (модель Strata поставлена через
  подставную Strata, затем файл GGUF с диска: 200, «добавлена»; второй раз тот же файл — 409 «уже добавлена»); до правки
  — «IndexError: list index out of range».
- 5.2 ✓ ВО27. Остановка хаба не начинает новых загрузок: `Installer.stop` сперва ставит «останавливаюсь», `_work` при
  нём следующую работу не берёт. Тест: две в очереди, `stop()` возвращается за секунду, вторая осталась «в очереди»,
  запросов к серверу после остановки нет.
  Сделано 2026-12-02 (`30f0d13`): `Installer.stop` первым делом ставит `_stopping`; `_work` после чтения очереди при нём
  ничего не берёт (остановка могла прийти во время чтения), `_kick` не запускает работника для установки, пришедшей
  после. Оставшееся в очереди — следующему запуску, как и раньше (`start`: «Продолжить»). Отступление от плана: «за
  секунду» в тесте — «меньше трёх секунд». Тест
  `tests/test_model_install.py::test_the_hubs_stop_begins_no_next_download` (подставной Hugging Face теперь записывает
  путь каждого запроса: одна установка качается, вторая за ней, `stop()` — первая «paused», вторая «queued», за 1,5 с
  после остановки запросов нет; установка, посланная после остановки, остаётся «queued»); до правки — «the stop began
  the next install … 'done' != 'queued'».
- 5.3 ✓ ВО29. Любая странность заголовка GGUF — это `GGUFError`: счётчик массива сверяется с остатком файла до чтения,
  вложенность массивов ограничена, деление и разбор чисел — с проверкой. Файл: `common/gguf.py`. Тест (сделанные файлы
  на диске): поиск находит хорошую модель рядом с тремя испорченными, испорченные названы «не модель GGUF»; огромный
  счётчик — отказ сразу, без чтения до конца.
  Сделано 2026-12-02 (`d82e7c5`): `common/gguf.py`: счётчик массива сверяется с остатком файла до чтения (`_left`, по
  `fstat`; у потока первых байтов с сети конца нет — он отказывает своим пределом), вложенность — не глубже `MAX_DEPTH =
  4`, массив, читаемый по одному, — не длиннее `MAX_ITEMS = 2**22`, числа длиннее `MAX_KEPT = 65536` пропускаются сразу
  (ключ `None`), как словарь; `header_info` берёт размером только конечное число не меньше нуля, архитектурой — только
  строку; тензор — не больше `MAX_VALUES = 2**60` значений, блок в его имени — не выше `MAX_LAYERS = 100000`.
  Отступление от плана: тензоры неизвестного типа без значений (деление на ноль) — не отказ, а вес 0: файл остаётся
  моделью; испорченных файлов в тесте шесть, не три. Тесты
  `tests/test_model_scan.py::test_a_file_with_an_odd_header_is_not_a_model_and_the_search_goes_on`,
  `::test_an_array_longer_than_its_file_is_refused_before_it_is_read` (два файла по 16 МБ — меньше 2 с) и
  `::test_the_hubs_search_passes_an_odd_file_by_and_adding_it_is_refused_in_words` (поиск «done» с хорошей моделью,
  «Добавить файл…» каждого испорченного — 422 «не модель GGUF»); до правки — `RecursionError`, `ValueError` (три
  случая), «a model» у файла с блоком десять миллионов, поиск «failed» с «maximum recursion depth exceeded». После шага
  сверено с настоящими файлами (слово 2026-11-30 «можешь проводить проверки сам»): 25 файлов GGUF стенда
  (`D:\AFO-stand48`: модели чата, картинок, видео, звука, Strata из двух частей) прочитаны разбором до шага (`10dc3af`)
  и нынешним — `model_info`, `tokenizer_info`, `tensor_types`, `largest_tensor` дали одно и то же; два файла прочитаны с
  настоящего Hugging Face по сети (`bartowski/Qwen2.5-7B-Instruct-GGUF`, `QuantStack/Wan2.2-TI2V-5B-GGUF`: заголовок,
  типы тензоров, словарь в 152 064 слова — за 1–3 с). Разница одна, задуманная: у семи моделей звука в заголовке лежат
  вложенные файлы массивом байтов (`audiocpp.embedded_files.data`, до 63 МБ) — прежний разбор читал его по байту
  (`model_info` — 10,5 с на файл ACE-Step, 3,1 с на MOSS: столько же стоил каждый такой файл поиску на дисках), нынешний
  пропускает сразу (0,00 с), ключ равен `None`; никто его не читает.
- 5.4 ✓ ВО30, ВО31. `prune_drafts` убирает из ожидающих модели, которых нет в конфиге, удаление модели чистит её запись
  о черновике; `_engine_wait` не пишет `queued` поверх `paused`. Тесты: файл черновика удалён после удаления модели;
  пауза держится, пока человек её не снимет.
  Сделано 2026-12-02 (`3d437a5`): `remove` снимает модель (и её блок на процессоре) с `waiting` каждого черновика и
  сразу зовёт `prune_drafts` — тихо: черновик, который сейчас не удалить, удаление модели не роняет; `prune_drafts`
  оставляет в `waiting` только модели конфига (убранная из `config.yaml` руками отпускает черновик при следующем
  взгляде). `pause` установке, которая у работника (`_cancel`), — «queued» или «downloading» — говорит через её событие,
  «paused» пишет сам работник; не начатой — пишет, как раньше. Тесты
  `tests/test_model_install.py::test_a_draft_goes_with_the_model_it_waited_for` и
  `::test_a_pause_holds_while_the_model_waits_for_the_engine`; до правки — «the draft of a model that is gone stays on
  the disk» и «the wait wrote «в очереди» over it».
- 5.5 ✓ ВО32. Место считается на том томе, куда файл на самом деле ляжет (по разрешённому пути), и для каждого файла —
  на своём. Тест (папка-ссылка на другой каталог, подставной ответ о свободном месте по тому).
  Сделано 2026-12-02 (`fbc43a2`): место спрашивается у ближайшей существующей папки на пути, там, где она на самом деле
  лежит (`_real_place`: ссылка пройдена), и `_check_rooms` считает остаток каждого файла на своём диске (`_usage`: номер
  тома и свободные байты) — в начале загрузки, при постановке картинок в очередь (теперь и архивы движка: раньше там
  смотрели только файлы модели) и у «Добавить звук»; отказ называет диск, которому не хватило. Тест
  `tests/test_model_install.py::test_room_is_counted_on_the_disk_each_file_really_goes_to` (настоящая папка-ссылка;
  сколько свободно на каком диске, отвечает подставной `_usage` — у компьютера тестов диск один); до правки — «a folder
  that is a link was judged by the disk the link lies on — 200 == 507».
- 5.6 ✓ ВО33. Действие `sound` ловит `hf.HubError`; ответ 200 не в JSON — `HubError` со словами «Hugging Face ответил не
  тем — похоже на страницу входа сети». Файлы: `hub/api/install.py`, `hub/hf.py`. Тест: подставной сервер отдаёт
  страницу — 502 словами, не 500.
  Сделано 2026-12-02 (`5998ebc`): `hf._get`: ответ 200 не в JSON или JSON не той формы (`shape`: словарь; у поиска и
  дерева файлов — список) — `HubError` «…: Hugging Face ответил не тем — похоже на страницу входа сети», 502; каталог
  показывает эти слова у модели. Сверх плана то же у GitHub (`engines.github`: `EngineError` «GitHub ответил не тем —
  похоже на страницу входа сети»). Действие `sound` ловит `hf.HubError` и `ConfigError`. Оба текста — в английском
  каталоге. Тест `tests/test_model_install.py::test_a_page_in_place_of_an_answer_is_said_in_words` (подставные Hugging
  Face и GitHub отдают страницу входа с кодом 200: каталог, поиск, страницы хранилищ, установка, картинки, «Добавить
  звук»); до правки — «json.decoder.JSONDecodeError: Expecting value», а с одним прежним маршрутом — `HubError` наружу.

Часть 6. Терминалы, процессы, карточки, связи (ВО37–ВО42):

- 6.1 ✓ ВО37 (слово пользователя, вопрос 3). Проект убирают — его терминалы закрываются: маршрут удаления останавливает
  их (и полигон в `_remove_run`), вопрос окна говорит, сколько терминалов закроется. Файлы: `hub/api/projects.py`,
  `hub/terminals.py`, `app/ui/projects.py`. Тест (настоящий ConPTY): после удаления проекта процесса оболочки нет,
  строка терминала «закрыт».
  Сделано 2026-12-02 (`24d7566`): `TerminalManager.end_project(project_id)` завершает терминалы проекта со всем, что в
  них запущено (дерево и задание Windows), и то, что оставили работать его уже закрытые терминалы (`_left` хранит рядом
  с заданием проект терминала); конец говорится и пишется как у любого терминала. `DELETE /v1/projects/<id>` зовёт его
  до удаления строки (события конца ещё несут проект) и ещё раз после (терминал, начатый между ними),
  `Proving._remove_run` — до удаления проекта и копии попытки. Терминалы других проектов не трогаются. Окно перед
  вопросом «Убрать проект … из списка?» спрашивает у хаба терминалы проекта и дописывает, сколько работающих закроется
  (хаб не ответил — вопрос прежний; текст — в английском каталоге). Тесты
  `tests/test_terminals.py::test_a_project_removed_takes_its_terminals_with_it` (живой хаб, настоящий ConPTY: по
  терминалу cmd в двух проектах и команда PowerShell, оставившая программу),
  `tests/test_proving.py::test_a_try_deleted_takes_its_terminals_with_it` и строки
  `tests/test_ui.py::test_adding_and_removing_projects`; до правки — «the removed project's terminal goes on», а у
  попытки полигона — живой cmd.exe после её удаления.
- 6.2 ✓ ВО38. Карточка собирается и без git, и с файлом зависимостей любой формы: `_head_sha` и `git_log` без git дают
  «нет» (как `is_repo`), `facts` пропускает файл не той формы со словом в карточке. Файл: `hub/cards.py`. Тест: PATH без
  git — `PUT …/card` 200; `package.json` = `[]` — карточка открывается.
  Сделано 2026-12-02 (`b42c518`): карточка спрашивает git через `_git` (None, когда git отказал, его нет или он не
  ответил в срок: голова, число коммитов с подтверждения, их список), `projects.git_log` без git даёт пустой список — и
  инструментам, и панели git окна; `facts` говорит о файле зависимостей другой формы, как о неразобранном, — его текстом
  (ловит ещё `AttributeError`, `TypeError`, `RecursionError`), так что любая его правка считается изменением.
  Отступление от плана: «слово в карточке» не понадобилось — материал черновика и так несёт текст файла как есть. Тест
  `tests/test_cards.py::test_a_card_without_git_and_with_a_dependency_file_of_another_shape` (живой хаб; из PATH убраны
  папки с git: черновик написан, `PUT …/card` 200 с `commits: None`, новая папка считается; с git — `package.json` =
  `[]`, `null`, `{"dependencies": [{}]}`, `{"dependencies": 5}`: 200 и 200; девятнадцать странных форм четырёх файлов
  через `snapshot`); до правки — «drafting the card of … failed — FileNotFoundError: [WinError 2]».
- 6.3 ✓ ВО39 (слово пользователя, вопрос 4). Терминал — в задании Windows (`winjob.Job`): закрытие терминала и остановка
  хаба завершают всё, что в нём запущено, отвязанное тоже. Файлы: `hub/terminals.py`, `hub/winjob.py`. Тест:
  `Start-Process` из терминала — после `stop()` процесса нет.
  Сделано 2026-12-02 (`38dd340`): каждый терминал — задание Windows (`hub/winjob.py`: `Job(None)` — без предела памяти,
  `add_pid` — уже идущий процесс, `active` — сколько в нём процессов; под замком: терминал останавливают в одном потоке,
  а его конец закрывает задание в другом). Программа кладётся в задание сразу после запуска консолью, с тем, что успела
  запустить; остановка терминала завершает дерево, затем задание. Команда, которая кончилась сама, оставляет запущенное
  ею работать — так модель запускает сервер, — а её задание хранится (`_left`) до удаления терминала, ухода его проекта
  или остановки хаба и закрывается, когда в нём никого нет; умирающий хаб закрывает задания, и Windows завершает всё в
  них (KILL_ON_JOB_CLOSE). Задание не создалось — строка в журнале, терминал работает как раньше. Тест
  `tests/test_terminals.py::test_a_program_started_apart_ends_with_its_terminal` (настоящие ConPTY и PowerShell,
  настоящий Python через `Start-Process -WindowStyle Hidden`); до правки — «a program started apart outlived its
  terminal's removal».
- 6.4 ✓ ВО40. `//` и комментарии — не путь: `PATHLIKE` требует настоящих частей пути, сетевые пути (`\\сервер\…`) в
  связи не берутся и не разрешаются. Файл: `hub/links.py`. Тест: go.mod с `// indirect`, package.json с ключом `"//"`,
  build.gradle с комментарием — предложений нет, `resolve` для сетевого пути не зовётся.
  Сделано 2026-12-02 (`c64cfab`): `_paths(name, line)` даёт пути строки: путь начинается в начале слова (перед ним не
  буква, не косая черта, не `~`, `}`, `)`, `%` и не точка — `/gin-gonic/gin` из имени пакета и `/data` после `~` больше
  не «пути от корня»), комментарий `//` у go.mod и build.gradle(.kts) срезается (в начале строки или после пробела — не
  тот, что в адресе), строка JSON под ключом `"//"` путей не называет, а начинающееся с двух косых черт не берётся —
  значит, и не разрешается. Путь берётся как написан (без `rstrip`: `C://` становился `C:`, рабочей папкой на том
  диске). Сверх находки: `//host/…` из каждого `https://host/…` был «сетевой папкой», и `_inside` спрашивал сеть, где
  она лежит, — 2 с на строку с несуществующим узлом (замерено здесь). Тест
  `tests/test_links.py::test_a_comment_and_a_network_address_are_no_path` (настоящие файлы, рабочая папка — внутри
  другого проекта; пятнадцать строк через `_paths`; настоящие `file:../back` и `replace` в go.mod находятся); до правки
  — четыре строки «указывает на папку back» и 6 с.
- 6.5 ✓ ВО41. «Остановить процесс» отказывает предку хаба словами «это сама AFO». Файлы: `hub/api/processes.py`,
  `hub/processes.py`. Тест: запрос на pid родителя тестового процесса — 409, никто не убит.
  Сделано 2026-12-02 (`c18df6e`): маршрут спрашивает `runs_under(pid хаба, pid)` — не родитель ли этот процесс хаба, или
  родитель родителя, и так вверх (`parents()` из psutil: ушедший родитель, чей номер достался другой программе, не
  считается) — и отказывает 409 словами для человека, раз спросить может окно: «Это сама AFO: её окно или программа,
  которая её запустила. Чтобы остановить AFO, закройте её окно.» (в английском каталоге); никто не остановлен,
  `process.stopped` не говорится; `ProcessMonitor.own_pid` — какой процесс хаб. Тест
  `tests/test_processes.py::test_the_process_the_hub_runs_under_is_not_stopped` (живой хаб, настоящий сервер с настоящим
  потомком в папке проекта; хабом назван потомок, как это делает `ProcessScanner(own_pid=…)`: сервер — 409, оба живы,
  события нет); до правки — «stopping the process the hub runs under ended the hub».
- 6.6 ✓ ВО42. Для оболочки cmd строка команды собирается по её правилам (`cmd /s /c "…"`, текст как дан). Файл:
  `hub/terminals.py`. Тест (настоящий ConPTY, cmd): `echo "a b"` и программа по пути с пробелом.
  Сделано 2026-12-02 (`618f682`): `shell_line(kind, command)` собирает строку оболочки: у PowerShell — как раньше, у cmd
  — по её правилу, `/d /s /c "<команда>"`: с `/s` cmd снимает первую и последнюю кавычку, а текст между ними — команда
  как написана; строка терминала показывает, что дали cmd; `shell_args` теперь только для PowerShell. Тест
  `tests/test_terminals.py::test_cmd_gets_a_commands_quotes_as_they_were_written` (настоящие ConPTY и cmd: `echo "a b"`,
  скрипт в папке с пробелом с аргументом в кавычках, оба через `&`) и строки `test_shells`; до правки — `echo "a b"`
  печатал `\"a b\"`.

Часть 7. «Цель»: пределы и тесты (ВО13, ВО14 и мелкое):

- 7.1 ✓ ВО13 (слово пользователя, вопрос 5). Ход получает остаток минут и токенов цели как свой предел; время проверок
  идёт в минуты цели; токены неудачного вопроса судье считаются. Файл: `hub/goals.py`. Тест: цель на 1 минуту с долгим
  ходом — ход остановлен у предела.
  Сделано 2026-12-02 (`988827e`): ход получает то, что осталось у цели. Минуты — сторож `Goals._minutes`: когда они
  кончаются, ход останавливается там, где он есть, как по «Стоп»; считается работа модели, как её считает `_count`, —
  без ожидания ответа человека на карточку (19.7); сторож смотрит не реже раза в 5 с и кончается вместе с ходом
  (`ChatService.watch`: что бы ход ни кончило, остановка хаба тоже). Токены — `Limits.max_tokens`: чат сверяет их между
  двумя шагами (`spent_tokens`, счёт цели); инструменты, о которых модель попросила, получают ответ, и модель больше не
  спрашивают. Исход хода говорит, что его остановил свой предел, а не человек (`ChatService.stop_at_limit`,
  `Outcome.limit`), и цель встаёт «у предела» со словами «предел: … — ход остановлен»: остановленный ход посчитан,
  проверки хода, оборванного посередине, нет; с поднятыми пределами цель идёт дальше, как любая у предела. Время самой
  проверки прибавляется к секундам цели; `JudgeError` несёт то, что вопрос успел потратить (`tokens`, `cost_usd`), и
  цель это считает, когда судья не ответил. Тесты
  `tests/test_goals.py::test_a_goals_minutes_stop_its_turn_in_the_middle` (живой хаб: у цели осталось 1,5 с её минуты,
  ответ хода не приходит — ход остановлен, цель «у предела», после ничего не спрошено; с новыми минутами идёт дальше),
  `::test_a_goals_tokens_stop_its_turn_between_two_steps` (осталось 10 токенов, вызов — 7: два вызова и нет третьего) и
  `::test_a_checks_time_and_a_judge_that_did_not_answer_count_too` (команда на 2,5 с и судья, дважды ответивший не
  JSON); до правки — ход шёл дальше («condition not met» через 20 с), «5 == 3», «14 == 28». Отступление от плана: тест
  не ждёт минуту — цели оставлено 1,5 с её минуты записью в базу.
- 7.2 ✓ ВО14 (слово пользователя, вопрос 6). Переименование — не удаление: тест «удалён», только если в том же файле
  тестов стало меньше; у C# и Java считаются методы с отметкой теста; переименование идёт судье заметкой. Кнопка
  «Принять изменения тестов» у остановленной цели — новая точка отсчёта. Файлы: `hub/judge.py`, `hub/goals.py`, полоса
  цели в окне. Тест (`tests/test_judge.py`): три случая из находки — не `REGRESSED`.
  Сделано 2026-12-02 (`6acda2f`, `f1392dd`): (а) `judge.sabotage` считает тест потерянным, когда в его файле тестов
  стало меньше: сколько имён ушло, столько же новых в том же файле — переименование или переписанный тест, и это идёт
  судье заметкой (`judge.renamed`, `Evidence.renamed`, строка «TESTS RENAMED OR REWRITTEN …» в материале судьи); ушло
  больше, чем пришло, — «test(s) removed» со всеми именами. Тест, пришедший из другого файла, не новый здесь; ушедший в
  другой файл не потерян. В C# и Java метод — тест по отметке (`[Test]`, `[Fact]`, `[Theory]`, `[TestMethod]`,
  `[TestCase]`, `@Test`, `@ParameterizedTest`, `@RepeatedTest`…): на своей строке, на строках перед методом или
  неизменной над изменённой строкой (`_marked_names`). (б) «Принять изменения тестов»: `POST
  /v1/conversations/<id>/goal/accept_tests` (только окно; 409 — цель работает или последняя проверка тестов не теряла) —
  `Goals.accept_tests`: тесты считаются от нынешних файлов (дерево каждого git-проекта — `goal_baselines.tests_tree`,
  записи самого хаба — с этого мига, `goals.tests_accepted_at`), принятие хранится среди проверок цели (маршрут
  `tests_accepted`, без вердикта: следующая проверка — не «второй раз подряд», сторож круга считает заново), говорится
  событием `goal.tests_accepted`, цель возвращается в работу с заметкой работнику; diff судьи по-прежнему идёт от начала
  цели, и судье сказано, что пользователь принял. Тест, убранный после принятия, потерян, как раньше. Дерево принятого
  хранится точкой сохранения «tests-accepted» (её ссылка держит дерево в git; к ней тупик не возвращается). Проверка,
  потерявшая тесты, хранит их (`{"kind": "tests", "lost": […]}`). Миграция `069_goal_tests_accepted.sql`: два столбца и
  пересборка `goal_checks` под новый маршрут (как 039 и 041). Окно: под строкой полосы цели, пока цель стоит из-за
  тестов, — что проверка считает потерянным и кнопка «Принять изменения тестов» с вопросом. Тесты
  `tests/test_judge.py::test_a_test_renamed_is_not_a_test_lost`,
  `tests/test_goals.py::test_the_user_accepts_a_change_of_the_tests_and_the_goal_goes_on` и
  `::test_a_test_lost_after_the_accepted_ones_is_lost`,
  `tests/test_db.py::test_a_goals_checks_stay_as_they_were_after_the_migration_for_accepted_tests`, строки
  `tests/test_goal_ui.py`; до правки — «test(s) removed - test_one», «- adds», «- Dispose», а у принятия — 404: такого
  пути не было.
- 7.3 ✓ Мелкое: `judge.parse` — «достигнута» с непустым списком недостающего читается как «продолжать»; `read_draft` —
  неверный вид поля даёт отказ словами, а не ошибку. Тест — чистые функции.
  Сделано 2026-12-02 (`ae55281`): `judge.parse`: ACHIEVED со списком, который что-то называет, — INCOMPLETE, список идёт
  работнику; `read_draft`: критерии не списком — пропущены с заметкой «критерии в ответе модели не списком — добавьте их
  сами», ограничения одной строкой — одно ограничение, любого другого вида — ни одного. Отступление от плана: не «отказ
  словами», а заметка у черновика — остальное в нём прочитано. Тесты
  `tests/test_judge.py::test_the_judges_answer_is_read_from_its_json` и
  `tests/test_goals.py::test_a_draft_with_a_field_of_another_kind_is_read_without_an_error`; до правки — «ACHIEVED !=
  INCOMPLETE» и «TypeError: 'int' object is not iterable».

Часть 8. Подключения других программ и редактор (ВО49, ВО50, ВО54–ВО57):

- 8.1 ✓ ВО49. Одна пара функций перевода позиций (Qt ↔ строка Python) в `app/ui`, та же, что уже у `finder.py`; её берут
  `rewrite.py`, `ghost.py` и остальные места редактора с тем же срезом (`editor.py`, `completions.py` — сверить). Тест
  (`tests/test_code_editor.py`, настоящий `QTextDocument`): файл со смайликом над выделением — модели ушла вся строка,
  заменена она же; серый текст — у курсора.
  Сделано 2026-12-02 (`4042ed3`): одна пара на всё окно — `app/ui/units.py`: `from_utf16` и `to_utf16` для одной
  позиции, `Units` для многих в одном тексте (таблица, что была у `finder.py`; `mentions.py` и `finder.py` берут своё
  оттуда), `length` — сколько единиц Qt в тексте; позиция не уходит за края текста, позиция между половинами знака — сам
  знак. `rewrite.cut(text, start, end)` отдаёт текст до, между и после позиций Qt, `lines_of` кончает строку по длине
  самого блока; `ghost.py` режет текст по индексу Python и считает набранный знак в единицах Qt; то же внутри одной
  строки — в `completions.py` (имя перед курсором, F12) и `editor.py` (отступ Enter, столбец Tab и конец его выделения,
  «строка, столбец»). Позиции, которые хранятся и отдаются QML, остались позициями Qt. Тест
  `tests/test_code_editor.py::test_a_smiley_in_the_file_shifts_nothing` (настоящие контроллер окна и `QTextDocument`);
  до правки — «'ef go():\n' == 'def go():'». Отступление от плана: правка шире названных файлов — тот же срез нашёлся в
  `completions.py` и `editor.py`, как план и просил сверить.
- 8.2 ✓ ВО50. Прокси находит имя инструмента по `tool_call_id` в предыдущих `tool_calls`; `test_tool_calls_both_ways`
  проверяет имя, а не пустую строку. Файл: `hub/openai_proxy.py`. Живая проверка с Gemini — по слову пользователя
  (вопрос 8).
  Сделано 2026-12-02 (`d8acb49`): `to_hub_messages` находит имя функции по `tool_call_id` среди `tool_calls`, присланных
  раньше в том же запросе; клиенту, который назвал результат сам, верят; результат, чей вызов не прислан, остаётся без
  имени. `tests/test_openai_proxy.py::test_tool_calls_both_ways` проверяет имя и то, что в тело Gemini уходит
  `functionResponse.name`; до правки — «{'name': ''} != {'name': 'get_weather'}». С настоящим Gemini не проверялось
  (вопрос 8).
- 8.3 ✓ ВО54. Сеанс Claude Code, которого уже нет: `_finish` узнаёт отказ продолжить, стирает `agent_session` и один раз
  повторяет ход новым сеансом со всем чатом словами (`earlier_text`, с ответами самого Claude Code). Файл:
  `hub/claude_code.py`. Тест (`tests/fake_claude.py` отказывает `--resume`): ответ пришёл, ошибки в чате нет.
  Сделано 2026-12-02 (`cffedda`): `_turn` отличает этот отказ от других сбоев (`session_gone`: слова CLI «No
  conversation found with session ID» в stderr или в ошибке хода, ни одного сохранённого ответа хода, не «Стоп»), `run`
  стирает `agent_session` и один раз спрашивает заново новым сеансом — тот же ход, тот же файл MCP. Новому сеансу чат
  пересказывается словами, и теперь с ответами самого Claude Code («You (Claude Code): …» в `earlier_text`) — этим же
  закрыта половина ВО55 о смене папки. Последние слова CLI в stderr дочитываются до конца, прежде чем на них смотрят
  (`_pipe_thread` отдаёт поток, его ждут не дольше 2 с). Слова отказа взяты не по памяти: прочитаны в файле самого CLI
  2.1.334 (слова, код 1). Тест `tests/test_claude_code.py::test_a_session_claude_code_no_longer_has_is_begun_anew`
  (живой хаб; `tests/fake_claude.py` с `$FAKE_CLAUDE_GONE` отказывает `--resume`, как настоящий); до правки — чат
  кончался сообщением человека («'user' == 'assistant'»). Отступление от плана: отказ узнаёт `_turn`, не `_finish` — до
  того, как в чат уйдёт ошибка. С настоящим Claude Code не проверялось (вопрос 8).
- 8.4 ✓ ВО55 (слово пользователя, вопрос 7). При продолжении сеанса Claude Code получает реплики других моделей,
  сказанные после его последнего ответа; после смены папки — чат вместе со своими ответами. Файл: `hub/claude_code.py`.
  Тест: второй ход несёт «the port is 4242».
  Сделано 2026-12-02 (`f8b1092`, смена папки — `cffedda`): сообщение, которое продолжает сеанс (`--resume`), несёт в
  `<said_in_this_chat_since_your_last_answer>` сказанное после последнего ответа Claude Code, когда там ответила другая
  модель (`since_own`, `with_earlier`: сообщения человека и видимый текст ответов, последние 6000 знаков, как раньше);
  писал только человек или никто — одно сообщение, как раньше; сказанное один раз второй раз не идёт. Тест
  `tests/test_claude_code.py::test_what_other_models_said_meanwhile_reaches_claude_code` (живой хаб: второй ход несёт
  «the port is 4242», третий — одно сообщение, четвёртый — только сказанное после третьего) и строки о `since_own` в
  `::test_other_models_get_claude_codes_turns_as_text_only`; до правки — «'two' ==
  '<said_in_this_chat_since_your_last_answer>…'».
- 8.5 ✓ ВО56, ВО57. Ответ хаба на неверный запрос не повторяет присланное и не падает на половине смайлика; расширение
  режет вывод по целым знакам (`vscode/lib.js`, его тест). `ClaudeCodeRunner.token` пишет файл токена только когда его
  нет, целиком (как `auth.ensure_app_token`), пустое чтение — повтор чтения, не смена токена. Файлы: `hub/server.py`,
  `vscode/lib.js`, `hub/claude_code.py`. Тесты: запрос с одиноким суррогатом — 422; двадцать одновременных `token()` в
  потоках — один токен.
  Сделано 2026-12-02 (`85c82d5`): хаб отвечает на запрос, не подошедший своему пути, 422 со словами «где и что не так» и
  никогда — присланным значением (`hub/server.py::invalid_request`: `type`, `loc`, `msg`; половина знака в них
  становится «?») — ответ FastAPI повторял значение (`input`): секрет, набранный не в то поле, возвращался клиенту в
  журнал. Расширение режет по целым знакам (`vscode/lib.js`: `whole` — половина на краю среза уходит, `sound` —
  половина, которую напечатал сам терминал, становится U+FFFD) в `keepTail` и `commandPayload`.
  `ClaudeCodeRunner.token()`: один вызов за раз (замок), файл пишется только когда его токен не тот, что у клиента, и
  целиком (`changes.write_atomic`); файл, прочитанный пустым или занятый другой программой, читается снова (через 0,1 и
  0,2 с), и только потом делается новый токен. Тесты
  `tests/test_editor.py::test_an_invalid_request_is_answered_without_what_was_sent_and_half_a_smiley_is_no_crash`,
  `vscode/test/lib.test.js` «a cut never leaves half a character» (`node --test`),
  `tests/test_claude_code.py::test_turns_at_once_get_one_token_and_an_empty_read_changes_none` (двадцать потоков разом —
  один токен); до правки — секрет в ответе, «actual: '\ude00bc', expected: 'bc'», «4 == 1».
- 8.6 ✓ Мелкое: не словарь в `tools` — 400 в виде OpenAI; поток, кончившийся без `end`, отдаёт ошибку, а не «stop».
  Файлы: `hub/openai_proxy.py`, `hub/api/openai.py`.
  Сделано 2026-12-02 (`967b99a`): `tools`, `tool_calls` сообщения и `stream_options` не того вида — 400
  `invalid_request_error` до обращения к модели (был AttributeError — 500); аргументы вызова, присланные объектом, а не
  строкой JSON, принимаются (был TypeError). Поток, чей провайдер кончил без `end`, кончается строкой ошибки («the model
  ended without an answer»), без `finish_reason` и без `[DONE]`. Тест в `tests/test_openai_proxy.py` —
  `test_tools_of_another_shape_are_refused_in_openais_shape_and_a_stream_with_no_end_is_an_error`; до правки —
  «AttributeError: 'str' object has no attribute 'get'».

Часть 9. Агент: почта, расписания, Telegram, сайты (ВО59–ВО64):

- 9.1 ✓ ВО59, ВО63 и общий заслон. Письмо с неизвестной кодировкой читается с заменой непонятных знаков; неверный адрес
  — ответ инструмента «адрес неверен: …». Общий заслон в одном месте (`_answer_tools`, `hub/chat.py`): непредвиденная
  ошибка инструмента — стек в журнале, модели — результат «инструмент не сработал», ход идёт дальше; он же закрывает тот
  же класс у `http_request` (#4 аудита агентов) и правки занятого файла (проблема 59 «Проектов»). Файлы: `hub/mail.py`,
  `hub/web.py`, `hub/chat.py`. Тесты: прогон с таким письмом (подставной IMAP) и с адресом `http://[::1` кончается
  `done`.
  Сделано 2026-12-02 (`772e086`): текст письма читается с заменой знаков, которые нельзя прочесть (`mail._content`:
  `LookupError`, `UnicodeError`, `ValueError` — тело декодируется с заменой); неверный адрес отвергается словами до
  вопроса человеку и до сборки запроса («… is not an address: …», `web.check_url`: `urlsplit`, порт, IDNA, `httpx.URL`;
  `web.site` для такого адреса сайта не даёт, `web.addresses` берёт и `UnicodeError` резолвера). Общий заслон — в
  `ChatService._answer_tools`: ошибка, которой ни один инструмент не ждал, становится результатом вызова («the tool did
  not work: <вид>: <текст> - an error inside AFO, not your call's fault…», `_not_worked`), стек — в журнале, ход идёт
  дальше; он же закрывает класс у `http_request` и записи занятого файла. Тест
  `tests/test_mail.py::test_a_letter_of_an_unknown_charset_and_a_wrong_address_do_not_end_the_task` (хаб, настоящий
  автономный прогон, подставной IMAP); до правки — «LookupError: unknown encoding: x-nothing».
- 9.2 ✓ ВО60. `Scheduler.tick` — по одному: общий замок; событие, пришедшее во время такта, остаётся в `pending` и
  уходит следующим. Файл: `hub/schedule.py`. Тест (настоящий хаб и watchdog): два файла разом — один прогон с обоими.
  Сделано 2026-12-02 (`bd44f13`): один взгляд на расписания за раз (`Scheduler._looking`: такт часов, такт события,
  «Запустить сейчас») — второй находит то, что оставил первый; запуск убирает из отложенных событий только те, что сам
  пересказал (`_start`: не больше двадцати, остальные уходят со следующим запуском), а не все разом. Тесты
  `tests/test_schedule.py::test_two_events_at_once_start_one_run` (хаб: два события разом — один прогон, каждое событие
  пересказано ровно один раз, в нём или в следующем; затем то же с настоящими файлами в папке под watchdog) и
  `::test_an_event_that_comes_while_a_run_starts_goes_with_the_next_one`; до правки — «assert (2 == 1)» и «[] ==
  ['сообщение боту: второе']». Тест сперва требовал оба события в первом же прогоне и упал в полном прогоне части;
  исправлен он, не код (`fe9f6a5`).
- 9.3 ✓ ВО61. Одно наблюдение на папку и список расписаний при нём: обработчик папки раздаёт событие по шаблонам,
  наблюдение снимается с последним расписанием. Файл: `hub/schedule.py`. Тест: два расписания на папку, одно выключено —
  второе срабатывает.
  Сделано 2026-12-02 (`6be3a0d`): одно наблюдение на папку (`Scheduler._watches`: папка → наблюдение и его обработчик);
  обработчик знает шаблоны всех включённых расписаний папки (обновляются на каждом такте) и пропускает файл, подходящий
  любому, — чьё это событие, по-прежнему решает `_new_file`; наблюдение снимается с последним расписанием папки и с
  папкой, которой не стало (вернётся — ставится снова). Причина была в watchdog: он держит одно наблюдение на папку и
  отдаёт то же самое каждому, кто просит. Тест
  `tests/test_schedule.py::test_two_schedules_on_one_folder_do_not_stop_each_other` (хаб и настоящий watchdog); до
  правки — прогон второго расписания не начинался («condition not met»). Заодно тест шага 9.2 с настоящими файлами
  тикает, как часы хаба, пока ждёт: раз в несколько прогонов он падал (в тестах часы выключены).
- 9.4 ✓ ВО62. Отметка «последнее виденное письмо» ставится на нынешнее последнее, когда появляется первое включённое
  почтовое расписание и когда меняется ящик (сверка `UIDVALIDITY`). Файлы: `hub/schedule.py`, `hub/api/schedules.py`,
  `hub/api/mail.py`. Тест (подставной IMAP): письма между удалением расписания и новым прогон не запускают; новое письмо
  — запускает.
  Сделано 2026-12-02 (`72f5b5a`): отметка уходит вместе с последним включённым почтовым расписанием — той же записью,
  что его удаляет или выключает (`schedule.forget_mail_unwatched` в `change_schedule` и `delete_schedule`), один раз на
  такте — для отметки, оставленной прежними версиями; взгляд в почту, шедший в этот миг, отметку не возвращает. Отметка
  теперь — номер письма, `UIDVALIDITY` папки и ящик (логин и сервер, `Mailbox.name`): другой ящик или новая нумерация —
  первый взгляд, он только запоминает, где почта сейчас (`Mailbox.news`: одно соединение; отказ сервера в поиске —
  ошибка, а не «писем нет»). Отметка прежних версий (одно число) принимается за нынешние ящик и нумерацию. Расписание,
  только что созданное или включённое, смотрит почту на ближайшем такте (`Scheduler.look_at_mail` из
  `hub/api/schedules.py`). Отступление от плана: `hub/api/mail.py` не тронут — имя ящика в отметке делает то же, кто бы
  ни сменил ящик. Тест `tests/test_mail.py::test_letters_that_came_while_nobody_waited_start_nothing` (хаб и подставной
  IMAP, чей `UIDVALIDITY` тест теперь может сменить); до правки — «assert 3 == 0».
- 9.5 ✓ ВО64. Текст запроса для Telegram обрезается по знакам до предела сервиса со словами «полностью — в окне AFO»;
  отказ «слишком длинно» повторяется коротким текстом. Файл: `hub/telegram.py`. Тест: подставной Bot API с настоящим
  пределом 4096 — сообщение дошло. Живая проверка — по слову пользователя (вопрос 8).
  Сделано 2026-12-02 (`780e1d5`): показываемое режется по целым знакам до предела Telegram, считая как он — в единицах
  UTF-16, смайлик за два (`units`, `fitted`: начало и «… полностью — в окне AFO» в пределах `LIMIT`) — в запросе,
  вопросе и сообщении агента, словах цели и комментарии отказа; сообщение, которое Telegram всё же отверг как слишком
  длинное, уходит ещё раз коротким, с теми же кнопками (`TelegramBot._say`, `too_long`; короткий текст запроса —
  заголовок с проектом и «Подробности — в приложении AFO.»). Новый текст переведён (`common/locale/en.json`). Тест
  `tests/test_telegram.py::test_a_long_request_reaches_the_phone` (подставной Bot API отвергает сообщение длиннее 4096,
  считая как Telegram, его словами); до правки — «httpx.HTTPError: sendMessage: Bad Request: message is too long». С
  настоящим Telegram не проверялось (вопрос 8).
- 9.6 ✓ Мелкое: разбор текста страницы — в потоке; у чтения страницы общий срок, и «Стоп» его обрывает; опрос Telegram
  переживает ошибку хранилища; имена почтовых папок не на латинице; переключение расписания, ждущего утра, не теряет
  запуск. Файлы: `hub/web.py`, `hub/telegram.py`, `hub/mail.py`, `hub/schedule.py`.
  Сделано 2026-12-02 (`6cd5afe`): всё чтение страницы занимает не больше `web.TOTAL_S` (60 с), и «Стоп» чата обрывает
  его сразу (`web.fetch(args, cancel)`, само чтение — в `_read`, конец — через `cancelling.ended`); `web.page_text` идёт
  в потоке; `TelegramBot._poll` читает токен внутри своего `try` — ошибка хранилища пережидается и названа в журнале,
  как сбой сети; имя почтовой папки пишется в «изменённом UTF-7» IMAP (`mail._utf7`, RFC 3501, 5.1.3); `change_schedule`
  оставляет ждущий утра запуск, когда триггер не менялся, — другое время или уже наступившее утро ожидание кончают
  (`waiting_until` стирается). Тесты: в `tests/test_web.py` — про страницу, которая не кончается (настоящий сайт, байт в
  десятую секунды: отказ по сроку, конец по «Стоп», в чате хаба — за секунды), и про текст страницы вне цикла; в
  `tests/test_telegram.py`, `tests/test_mail.py` и `tests/test_schedule.py` — по одному на остальное; до правки —
  «TimeoutError», «assert None == 4242», «UnicodeEncodeError», «2026-10-29T03:00» вместо «2026-10-28T03:00».

Часть 10. Ядро и запуск (ВО4, ВО47, ВО48 и замеченное рядом):

- 10.1 ✓ ВО4. Окно смотрит журнал сбоев после проверки «одно окно»: второй запуск `app-crash.log` не трогает. Файл:
  `app/__main__.py`. Тест (`tests/test_entry_points.py`, два настоящих процесса): запись живого окна не стала сбоем.
  Сделано 2026-12-02 (`0b94215`): кто окно, выясняется первым: замок единственного окна — замок файла, Qt ему не нужен
  (`single.hold`, берётся до `QApplication`; `Single` получает его готовым), и только окно читает и пишет
  `app-crash.log`; второй запуск файл не трогает, а проверка `--smoke`, которая замка не берёт, пишет стеки в свой файл
  (`app-smoke-crash.log`, каждый раз заново); предупреждения Qt идут в журнал у всех трёх, как раньше
  (`qt_warnings_to_log`). Тест
  `tests/test_entry_points.py::test_a_second_start_does_not_write_the_living_window_down_as_crashed` (настоящие
  процессы: окно держит замок и получает исключение, которое ловит Windows; затем `python -m app` и `python -m app
  --smoke` — файл байт в байт прежний; затем окно убито и запущено снова — его запись становится сбоем, как и раньше);
  до правки — «=== crashed at … Windows fatal exception: code 0x800706be» в файле живого окна.
- 10.2 ✓ ВО47. `/v1/health` отдаёт отпечаток папки данных; `locate.probe` принимает только хаб своей папки, чужой
  считает занятым портом — свой хаб стартует на следующем свободном (43.9). Файлы: `hub/api/system.py`, `hub/locate.py`.
  Тест (`tests/test_together.py`, два настоящих хаба с разными папками): вторая копия подключилась к своему.
  Сделано 2026-12-02 (`75721d1`): `/v1/health` отдаёт отпечаток папки данных (`DataPaths.mark`: шестнадцать знаков хеша
  пути, не сам путь — ответ открытый); `probe(base, paths)` принимает за хаб только хаб этой папки, хаб другой копии для
  него — занятый порт, и `running_hub` (окно, мост stdio) спрашивает так: свой хаб стартует на следующем свободном порту
  (43.9). Хаб прежних версий отпечатка не говорит, а окно новее может его встретить (хаб переживает окно): он свой,
  когда его адрес назван в `hub.json` этой папки (`locate._written`). Тесты
  `tests/test_together.py::test_a_second_copy_of_afo_finds_its_own_hub_not_the_first_ones` (два настоящих хаба с разными
  папками на одном желаемом порту: окно второй копии запускает свой хаб на другом порту, её токен подходит, первый хаб
  работает дальше) и
  `tests/test_app_client.py::test_a_hub_from_before_the_marks_is_ones_own_when_ones_hub_json_names_it`; до правки —
  «HubError: нет токена приложения».
- 10.3 ✓ ВО48. Хаб говорит, что ключи не сохранятся: состояние «Подключений» несёт «хранилище Windows недоступно», окно
  пишет это в листе и при сохранении ключа, «Проверить систему» — отдельной строкой. Файлы: `hub/secrets.py`,
  `hub/api/connections.py`, `app/ui/connections.py`, `hub/diagnostics.py`. Тест: хранилище не открылось — предупреждение
  в ответе и в листе.
  Сделано 2026-12-02 (`99a7dad`): хранилище в памяти, вставшее вместо хранилища Windows, знает почему
  (`MemorySecretStore(lost=…)`; пусто, когда память выбрана нарочно — `LOCALCHAT_SECRETS=memory`, тесты),
  `secrets.unkept` читает это сквозь `Masking`; `GET /v1/connections` несёт `storage: {kept, detail}`, ответ на
  сохранённый ключ — `kept: false` (адрес — нет: его хранит база); лист «Подключения» показывает сверху предупреждение с
  причиной (`Connections.storageWarning`), строка ключа и всплывающее сообщение говорят «работает только до перезапуска
  AFO» цветом ошибки; «Проверить систему» получает строку «Хранилище ключей» с советом — только когда хранилища нет.
  Тексты переведены (`common/locale/en.json`). Тесты
  `tests/test_connections.py::test_the_hub_says_when_keys_will_not_be_kept` (настоящий хаб, которому keyring закрыт
  переменной `PYTHON_KEYRING_BACKEND`; тот же Python в том же окружении сперва подтверждает, что хранилище будет в
  памяти, — настоящий диспетчер учётных данных не задет), `::test_a_store_that_keeps_says_nothing`,
  `tests/test_ui.py::test_the_sheet_says_when_keys_will_not_be_kept` (настоящий лист: предупреждение появляется и
  уходит) и новая строка в `tests/test_diagnostics.py::test_the_system_check_says_what_to_do`; до правки — «KeyError:
  'storage'» и строка ключа «Сохранено». С настоящим сбоем хранилища Windows не проверялось.
- 10.4 ✓ Замеченное рядом: `models_home` проверяет запись пробным файлом, а не `os.access`; каждый мост `python -m hub
  mcp` пишет свой журнал. Файлы: `common/paths.py`, `hub/__main__.py`.
  Сделано 2026-12-02 (`6fd6c3f`): `paths.writable(folder)` создаёт в папке файл, который исчезает при закрытии
  (`tempfile.TemporaryFile`), — один раз за процесс на папку; `models_home` спрашивает его, а не `os.access`. Мост берёт
  первое свободное имя журнала — `hub-mcp`, `hub-mcp-2`, `hub-mcp-3`… (`hub.__main__.bridge_log`: замок файла рядом с
  журналом, как у хаба, до конца процесса; имя кончившего моста достаётся следующему, больше 32 разом — делят
  последнее); одинокий мост пишет `hub-mcp.log`, как раньше, архив для поддержки берёт все `*.log`. Тесты
  `tests/test_paths.py::test_a_program_folder_one_may_not_write_to_gives_afos_own_folder` (настоящая папка, в которой
  правами запрещено создавать файлы, — `icacls /deny`, после теста снято: `os.access` говорит «да», файл не создаётся,
  модели идут в папку AFO) и `tests/test_mcp_stdio.py::test_each_bridge_writes_a_log_of_its_own` (три настоящих моста и
  хаб, который они запускают); до правки — папка моделей «…/Program Files/AFO/model» и журналы «{'hub-mcp.log': 2}».
  Прежний тест `tests/test_db.py::test_models_go_into_localchats_own_model_folder` изображал «папку не для записи»
  подменой `os.access` — потому и не видел ошибки — и упал в полном прогоне части; исправлен он, не код (`49c2827`): его
  папка, не принимающая файл, теперь папка, которой нет.

Вопросы пользователю (по одному на шаг; без ответа шаг ждёт, остальные идут):

- 1 ✓ (шаг 1.2). Файлы, скрытые от git, в «Песочнице»: показывать и переносить по галочке (предлагается) — или только
  предупреждать, что они не перенесутся?
  Ответ 2026-12-03: «можешь начать я выбираю то что рекомендуешь ты» — шаг 1.2 сделан.
- 2 ✓ (шаг 1.5). Сторож «один файл три хода»: только разбор причины, без остановки и отката (предлагается) — или
  оставить как есть?
  Ответ 2026-12-03: «можешь начать я выбираю то что рекомендуешь ты» — шаг 1.5 сделан.
- 3 ✓ (шаг 6.1). Убираете проект — закрывать его терминалы (предлагается, с вопросом в окне) или оставлять?
  Ответ 2026-12-02: «Закрывать (Рекомендую)» — шаг 6.1 сделан.
- 4 ✓ (шаг 6.3). Закрытие терминала завершает и программы, которые команда запустила отдельно (предлагается: так
  обещано) — или отдельно запущенное должно жить дальше?
  Ответ 2026-12-02: «Завершать (Рекомендую)» — шаг 6.3 сделан.
- 5 ✓ (шаг 7.1). Предел минут и токенов цели останавливает ход посередине (предлагается) — или считается только между
  ходами, как сейчас?
  Ответ 2026-12-02: «Останавливать (Рекомендую)» — шаг 7.1 сделан.
- 6 ✓ (шаг 7.2). Нужна ли кнопка «Принять изменения тестов» у остановленной цели?
  Ответ 2026-12-02: «Добавить кнопку (Рекомендую)» — шаг 7.2 сделан.
- 7 ✓ (шаг 8.4). Claude Code должен знать, что сказали другие модели в том же чате (предлагается), — или это предел,
  который достаточно написать в окне?
  Ответ 2026-12-02: «Должен видеть (Рекомендую)» — шаг 8.4 сделан.
- 8. Живые проверки, каждая по вашему слову: настоящий llama-swap без моделей (шаг 4.1), настоящий Claude Code (2.5,
  8.3), Gemini через адрес AFO (8.2), Telegram (9.5).

Чего план не трогает: находки пяти других аудитов того же дня (у каждого свой раздел в своей ветке) — только там, где
общий заслон шага 9.1 закрывает тот же класс ошибки; порядок слияния веток аудитов.

### План: AFO для macOS (2026-12-03)

Слова пользователя 2026-12-03: «и ещё нужно делать версию и для мак ОС что ты придлагаешь делать у меня уже есть мак»,
его Mac — «m1 pro 16/512», первая версия — «Всё сразу», затем «сделай просто план». План без кода (Правило 1); каждый
этап начинается только по слову пользователя. Разведка — чтением кода (ядро и процессы; модели, движки и железо;
управление компьютером и тесты); имена сборок движков для macOS сверены с API выпусков GitHub на закреплённых метках; на
Mac ничего не запускалось, номера строк — на `78dd8ef`.

Цель: AFO на Mac с Apple Silicon — то же, что на Windows, кроме того, чего у Mac нет; где возможность не помещается в
этот Mac, — отказ словами, а не сбой. Mac пользователя — M1 Pro, 16 ГБ общей памяти, диск 512 ГБ.

Что найдено:

1. Хаб на Mac не запускается: `hub/terminals.py` 45 — `import winpty` в начале файла, его берут `hub/server.py` и
   `hub/retention.py`; `requirements.lock` на Mac не ставится (pywinpty, pywin32 — без сборок для macOS), в
   `pyproject.toml` (`hub`) pywinpty и comtypes — без пометки платформы; `installer/build.py` 293 тоже импортирует winpty.
   Поэтому на Mac не соберутся 89 из 125 файлов тестов.
2. Модели: ни одна часть не знает macOS. `common/hardware.py` ищет карты в реестре, DXGI и NVML — на Mac «видеокарты
   нет, сборка для процессора»; `hub/system_status.py` `memory_sample` — только Windows, `room()` видит 0 и 0.
   `model_install.room`, `verdict`, `launch_plan`, `fits_params`/`search_fit`, `picture_fit`, `llama_memory.estimate`
   считают две памяти — видеокарты и ОЗУ — и складывают их; у Mac память одна, и Metal даёт моделям около 2/3 её
   (≈10,7 ГБ из 16; больше — только `sudo sysctl iogpu.wired_limit_mb`, на это не опираться). Эксперты MoE «в ОЗУ» на Mac
   памяти не экономят. Сборки для macOS arm64 есть: llama.cpp b11899 (`llama-b11899-bin-macos-arm64.tar.gz`, Metal),
   llama-swap (`darwin_arm64.tar.gz`), sd.cpp (`…-bin-Darwin-macOS-…-arm64.zip`), audio.cpp
   (`…-macos-arm64-metal.tar.gz`), uv (`uv-aarch64-apple-darwin.tar.gz`), PyTorch 2.8 (MPS), Strata; нет — у ffmpeg от
   BtbN. `engines.unpack` знает только zip и теряет бит запуска; `.exe` вписан повсюду; `CAUSES` ищет слова CUDA.
3. Процессы: Job objects (`hub/winjob.py` — на Mac ничего не делает, а `add()` упадёт на `process._handle`), запуск хаба
   через WMI (`hub/locate.py`; на Mac хаб остаётся в группе окна, и launchd убьёт его вместе с ним), AppContainer для
   скриптов агента (`hub/appcontainer.py`; запасной путь упадёт на том же `job.add`), автозапуск через реестр
   (`hub/autostart.py`: на Mac выключатель «включён», а при входе ничего не запускается; llama-swap без `.exe` пойдёт
   через `cmd /c`), `release.py` 296 — `creationflags` на POSIX — ValueError. `psutil.net_connections()` на Mac без прав
   root пуст без ошибки: порты проектов, `listener()`, `port_taken`, `hubs_sharing` — пусто молча.
4. Защита: `PosixPath.is_relative_to` различает регистр, а диск Mac (APFS) — нет: путь `DATA/hub.db` проходит мимо
   запрета на данные хаба (`projects.resolve_inside`/`private`, `agent_tools.allowed_path`); то же у `approvals._same` и
   `processes.owner`. `common/hardlinks.py` на Mac не называет другие имена файла — любой файл с двумя ссылками (хранилища
   pnpm, uv) стал бы «секретным». Шаблоны опасных команд (`hub/approvals.py` 68–133) — под PowerShell и cmd: нет `sudo`,
   `diskutil erase*`, `launchctl`, `osascript`, `security`, `defaults delete`.
5. Агент за компьютером (`hub/computer.py`, 1386 строк): окна, UI Automation, SendInput, PrintWindow, DWM — всё Win32;
   `hub/programs.py` ищет программы в меню «Пуск», реестре, Appx. На Mac — CGWindowList, AXUIElement (pyobjc), события
   Quartz, ScreenCaptureKit, программы — `.app` по Info.plist. Человек даёт AFO «Универсальный доступ» и «Запись экрана»;
   Mac привязывает их к подписи программы — без подписи каждое обновление их снимает. Правила (`FORBIDDEN`, `SENDS`,
   пароли, `_allow`, журнал) переносятся как есть, клавиши — свои у Mac (Cmd — обычный модификатор; запрещены Cmd+Tab,
   Cmd+Space, Cmd+Opt+Esc, Mission Control); рамка и «стоп» по Ctrl+Alt+End на Mac не показываются вовсе.
6. Страницы (`hub/snapshot.py`, `hub/pagecheck.py`): Edge по реестру и путям Windows, `taskkill`, процессы `msedge`.
7. Окно: трей — строка меню; Qt меняет местами Ctrl и Cmd (терминал не получит ⌃C, `app/ui/terminals.py`); «Показать в
   папке» — `explorer /select`; VS Code — `Code.exe`; Claude Code ищется только в местах Windows
   (`claude_code.find_cli`); язык — из реестра; папка данных — `~/.local/share/AFO`, а не `~/Library/Application
   Support/AFO`. Программа, запущенная из Finder, не видит PATH оболочки: node, npm, git, claude, code из Homebrew не
   найдутся. Проверки проекта и терминал агента пишут синтаксис PowerShell (`hub/checks.py`, `hub/commands.py`).
8. Установка и обновление: встраиваемый Python, Inno Setup, `release.yml` на `windows-2025`. Тесты в CI не идут ни на
   Windows, ни на Mac. Около 120 из ~1550 тестов завязаны на Windows (ConPTY, cmd, реестр, Job objects, AppContainer).

Что реально на M1 Pro 16 ГБ (оценка, не замер): чат — модели до 8B быстро, 12–14B Q4 впритык с небольшим контекстом,
20B и больше — нет; Strata — нет (её модели — от 32 ГБ); картинки — небольшие модели (SDXS, FLUX.2-klein-4B Q4),
медленнее, чем на RTX 5080; видео — только Wan2.2-TI2V-5B Q4 как медленная проба, остальные модели видео — нет; звук —
голос и «Слушатель» да, эффекты — вероятно, музыка — впритык; «Улучшить ролик» — RIFE, Real-ESRGAN, глубина, SAM 2.1 —
вероятно да; VACE, ReCamMaster, MuseTalk, RelayVSR — нет. «Видеокарта — моделям» (этап 43) на Mac не нужна: выбора
видеокарты у Apple Silicon нет. KTransformers (WSL) — нет.

Этапы — по одному, по слову пользователя; Windows-версия не должна измениться ни в чём (весь pytest на Windows — в конце
каждого этапа, как сейчас).

Как идёт работа (слова пользователя 2026-12-04: «уменя есть программа claude для мака что делать и это тоже скажи»; на
вопрос «Начинаем этап M1 на Mac, и можно ли отправлять рабочую ветку Mac в GitHub без отдельного слова на каждую
отправку?» — «да можно»):

- Код этапов пишет Claude на Mac пользователя, в своей копии репозитория: там же он запускает тесты Mac и живые
  проверки. Правила — те же: «Суть проекта» и «Правила работы» ниже, первый ответ новой сессии — без кода.
- Рабочая ветка — `claude/mac-version-286b50`. Она отправляется в GitHub без отдельного слова на каждую отправку;
  `main`, метки и выпуски — по-прежнему только по слову пользователя.
- Пишет всегда одна сторона: пока этап идёт на Mac, на Windows в эту ветку не коммитят. В конце каждого этапа ветку
  забирают на Windows, там идёт весь pytest, и только после него этап получает ✓.
- На Mac нет правил Windows-части Правила 3 (ConPTY, `cmd.exe`): их место занимает настоящий pty (M1.2). Хаб, запущенный
  вручную, — и на Mac только с изоляцией, как в `isolated_data_dir`.
- M1 начат по слову пользователя 2026-12-04.
- Решения обсуждения 2026-12-04 (до кода M1):
  - Python на Mac — ровно 3.14.7, как `installer/build.py` на Windows: «можешь сделать тем путём который тебе удобнее»;
    поставлен через uv (`uv python install 3.14.7`, сам не обновляется), `.venv` в копии репозитория на нём; `python3`
    Homebrew (3.15) не тронут. Такой Python переносим — кандидат для `AFO.app` в M4.
  - Замков два — «Да, два замка»: `requirements-macos.lock` снимается `pip freeze` на Mac, тест сверяет версии общих
    библиотек с `requirements.lock`.
  - Терминалы — два шага, «Да, делим»: M1.1 выносит winpty в слой консоли, M1.2 — сторона Mac. После разведки M1.2 —
    «Да, делим» и её: M1.2 — хаб, M1.2б — клавиши окна.
  - CI — до кода M1.1, «Да, CI сначала»: M1.1 переписывает Windows-часть терминалов, а ConPTY на Mac не запустить —
    без CI первая её проверка была бы только в конце M1.
- Что видно на Mac до правок (2026-12-04, Python 3.14.7, библиотеки замка): из 118 файлов тестов не собираются 87 — 82
  из-за `import winpty` (через `hub.server`), 5 сами импортируют `_winapi` или `winreg` (`test_guard`,
  `test_model_install`, `test_snapshot`, `test_approvals`, `test_gpu_prefs`); из ~370 собранных тестов не проходят
  9: 6 — тот же `winpty`, 2 — сборка установщика Windows (`test_installer`: DLL Qt), 1 — `test_checks` (`cargo test`
  не найден). `import app.ui.main` проходит.

- M1. Основа: хаб и окно запускаются на Mac; чаты, проекты, облачные модели, терминалы.
  - M1.0 CI и пакеты: `.github/workflows/tests.yml` — ruff и тесты модулей текущего шага на `windows-2025` (настоящий
    ConPTY) и `macos-26` при каждой отправке рабочей ветки, списки тестов растут с шагами; пометки платформы в
    `pyproject.toml` (pywinpty, comtypes — только Windows), `requirements-macos.lock`. Тест: замок Mac — без библиотек
    Windows, с каждой библиотекой программы для Mac, общие — тех же версий.
  - M1.1 Слой консоли: winpty — из `hub/terminals.py` в `hub/pty_win.py` вместе с выбором оболочки Windows и её
    кавычками; `TerminalManager` работает только через слой (запустить, читать, писать, размер, жив ли, код выхода,
    одна ошибка), таблица `terminals` и события прежние; на Mac до M1.2 терминал отказывает словами. Тест: подпроцесс
    `import hub.server` без winpty.
  - M1.2 Терминал Mac в хабе — `hub/pty_mac.py`, тот же набор действий, что у `hub/pty_win.py`, и «закрыть». Разведка
    на Mac (2026-12-04): новая сессия на pty — и через `subprocess`, и через `posix_spawn` — управляющего терминала не
    получает, Ctrl+C не доходит; спросить его (TIOCSCTTY) может только сам процесс, а развилка на Python в хабе с
    потоками опасна — поэтому маленький помощник на Python хаба спрашивает и становится программой (~20 мс). Оболочка —
    оболочка входа человека из его учётной записи, `-l -i` или `-l -c команда` (PATH из профиля, Homebrew — и при
    запуске из Finder); `TERM=xterm-256color`, `LC_CTYPE=UTF-8`, когда языка нет. Вывод — байты: буква, разорванная
    между чтениями, склеивается. Дескриптор pty — консоли: запись или размер в пути откладывают закрытие (номер не
    достанется чужому файлу). Код выхода собирает только консоль; конец по сигналу — 128 + номер, как говорит оболочка
    (Ctrl+C — 130); съеденный psutil — неизвестен (None), а не 0. Тесты: `/bin/echo test`, команда оболочки входа с
    кириллицей по частям, Ctrl+C — 130, интерактивная оболочка: Ctrl+C и она идёт дальше, `stty size` после смены
    размера, `exit 4`; общие тесты терминалов — с командами своей системы, cmd, PowerShell и `Start-Process` — только
    Windows.
  - M1.2б Клавиши окна терминала на Mac: Qt меняет Ctrl и Cmd местами — Control (для Qt Meta) даёт управляющие
    символы, Cmd+V — вставка, прочие Cmd — окну (Cmd+Q, Cmd+W); Option с буквой — сама буква раскладки (@ и скобки
    на многих раскладках), как в Terminal.app, а не Esc и буква. Решение «чья клавиша» — в `app/ui/terminals.py`
    (`window_keeps`, слот `takes`), `TerminalPanel.qml` только спрашивает. Тесты: перевод клавиш Mac (идёт везде) и
    настоящий QML — Control+C даёт прерывание, Ctrl+L — терминалу, панели окна — окну, на Mac Cmd+Q — окну, Cmd+V —
    вставка.
  - M1.3 Процессы: группа процесса вместо Job object, хаб — в своей сессии, порты — по процессам. Разведка на Mac
    (2026-12-05):
    - `psutil.net_connections()` без прав root — отказ (код его глотает: портов нет молча); `Process.net_connections()`
      каждого процесса читается — 776 процессов за 10 мс, 275 процессов root — нет (как «не читается» на Windows).
    - `os.getsid` читается у любого процесса, у всех — за 0,5 мс: сессия терминала (номер — pid его программы) видна
      целиком.
    - psutil 7.2.2 на Mac принимает ответ kqueue «нет такого процесса» (EV_ERROR, ESRCH: зомби или процесс в выходе)
      за конец и зовёт `waitpid` без WNOHANG: у собственного ребёнка хаба он забирает код выхода (у консоли терминала —
      None) или ждёт, пока тот выходит. Остановка терминала `stop_tree` — 2,02 с и код None; сигналы всей сессии
      (HUP, TERM, CONT) — 0,03 с, кончается всё, код сохранён; SIGHUP одной оболочке — `nohup` остаётся.
    - Программа, запущенная в сторону, на Mac — только `nohup … &`: `&`, `& disown`, `( … &)` умирают с оболочкой
      (SIGHUP при конце лидера сессии); оставшаяся — в сессии терминала, родитель — launchd.
    - Память процесса — footprint (`proc_pid_rusage` libproc, ~0,1 мс; цифра «Мониторинга системы»): RSS не видит
      сжатую память; `memory_full_info` (uss) — отказ и для своего ребёнка.
    - MCP SDK на POSIX запускает адаптер с `start_new_session` и, закрываясь, кончает всю его группу (`killpg`): хаб,
      запущенный адаптером без своей сессии, кончается с ним — 23.3 на Mac.
    - Не M1.3: `release.py` (`creationflags` на POSIX) — M4.2, на Mac установка до него не доходит (нет установленной
      программы); пути `C:\` в `test_which_project_owns_a_process` и «whole drive» в `test_agent_tools` — M1.4;
      `pythonw.exe` в автозапуске — M1.5; блокировки файлов Windows в `test_sandbox` — M1.7.

    После разведки — «Да, делим» (2026-12-05), четыре шага:
    - M1.3а Хаб в своей сессии: `locate.start_hub` и llama-swap (`autostart.spawn`) на Mac — `start_new_session` (на
      Windows llama-swap — в своей группе, как было); `hub stop` считает хаб-зомби кончившимся (`_ended` в
      `hub/__main__.py`: найдено в M1.1 — хаб кончился, запустивший ещё не собрал код, `is_running()` — True). Тесты:
      `test_hub_serves_and_refuses_a_second_copy` (падал на Mac), хаб переживает `killpg` группы, где его запустили
      (как MCP SDK), llama-swap — в своей сессии.
    - M1.3б Порты: `processes.listening_sockets` — общий список системы, а где он только для root (Mac) — сокеты
      каждого процесса; через него — сканер проектов, `listener` (порт llama-swap, занятый чужим), поиск других хабов
      (`autostart._listening_pythons`). Тесты — четыре, что падали на Mac: `listener`, порты проекта, «Стоп» процесса,
      порт llama-swap; в тесте портов проекта «запускатель» venv — только на Windows (на Mac `python` venv — ссылка).
    - M1.3в Терминал — сессия: задание Windows — в `pty_win` (`hold`, как было), сессия — в `pty_mac` (`Session`),
      `terminals.py` — через `hold` слоя; остановка на Mac — HUP, TERM, CONT всей сессии без ожидания psutil, KILL после
      срока (было 3,3 с и код None, стало ~0,05 с и код оболочки); оставленное держится, как `_left`, и кончается с
      удалением терминала, проекта и с хабом; номер сессии, доставшийся другому (лидер с другим временем начала), и
      пустая сессия — не трогаются. Найдено на шаге (2026-12-05): разовая команда, оставившая программу (`nohup … &`
      или `… &`), на Mac теряла её всегда — 0 из 20: лидер сессии с управляющим терминалом кончается, пока программа
      ещё стартует, и та гибнет до первой строки (ни `nohup`, ни `-m`, ни перенаправление не спасают; без управляющего
      терминала — живёт). Теперь для команды и программы помощник хаба (`STAY`) остаётся лидером, ждёт её, забирает
      терминал себе и кончается с её кодом — 10 из 10, Ctrl+C — 130, `exit 5` — 5; интерактивная оболочка — как была
      (`TAKE`). Тесты: два теста `Start-Process` — общие для обеих систем (на Mac `nohup … &`), остановка Mac меньше
      1 с с кодом и с заданием в фоне. Отличие (решение Claude 2026-12-05, пользователь спал — ждёт его слова): хаб,
      убитый сразу, на Mac не кончает оставленное — у Mac нет задания ядра, а кончать его при следующем запуске значило
      бы рисковать чужими программами, когда номер сессии уже чужой. Помощник `STAY` виден в «Процессах» проекта как
      `python3.14 -I -S -c …` — скрыть его там — M1.6.
    - M1.3г Задание с пределом памяти: `winjob.Job` вне Windows — сессия процесса (`Session`, туда же из `pty_mac`:
      она и «задание» терминала Mac); процесс должен вести свою сессию (`start_new_session`), иначе `add` отказывает —
      конец сессии хаба был бы концом хаба; `kill` и `close` убивают всё в сессии, как задание Windows; память — сумма
      footprint всех в ней (`proc_pid_rusage`, раз в 0,25 с), больше предела — всё убито и `over_memory` (Windows
      отказывает в выделении — MemoryError). `agent_tools` запускает скрипт в своей сессии и говорит «stopped: more
      memory than … MB». Тесты: `test_python_in_its_sandbox`, автономный запуск (падали на `Popen._handle`),
      `test_the_time_limit_stops_what_a_script_started_and_memory_is_bounded` — теперь и на Mac. Strata и движки
      PyTorch запускают процесс без своей сессии — на Mac `add` им отказывает словами (раньше — AttributeError);
      `start_new_session` у них — M2/M3.
  - M1.4 Пути и защита: папка данных `~/Library/Application Support/AFO`, модели — не внутри программы; сравнение путей
    без учёта регистра на Mac везде, где решает защита (тест: `DATA/hub.db` — отказ); `hardlinks` — по `(st_dev,
    st_ino)`; шаблоны опасных команд Mac; песочница скриптов агента — `sandbox-exec` с профилем: без сети, только своя
    папка и Python.

    Разведка (2026-12-05): на Windows `WindowsPath` сравнивает пути без учёта регистра — `is_relative_to` защиты
    (папка данных хаба, папки агента, проекты) отказывает `DATA/hub.db`; `PosixPath` на Mac сравнивает с учётом, а
    APFS по умолчанию не различает ни регистр, ни NFC/NFD: `DATA/hub.db` через проект — файл базы хаба. О томе говорит
    `pathconf(…, _PC_CASE_SENSITIVE)` (0 — не различает; в `os.pathconf_names` Python его нет, номер 11), путь, как
    его хранит диск, — `fcntl(F_GETPATH)`. Мест сравнения путей — около 40 (`is_relative_to`, `normcase`).
    `disks.drives()` на Mac пуст: модели на другом диске — M2.
    Шаги (решение Claude 2026-12-05, пользователь спал, — ждёт его слова, как «Да, делим» у M1.3):
    - M1.4а Папки: своя папка AFO на Mac — `~/Library/Application Support/AFO` (`app_home`; была `~/.local/share/AFO`,
      а `XDG_DATA_HOME` — слово Linux); модели на Mac — всегда в ней (`models_home`), не в папке программы, даже
      открытой для записи: программа в /Applications при обновлении заменяется целиком (M4.2), файл внутри подписанной
      программы ломает подпись. Тест — на Mac; `test_models_go_into_localchats_own_model_folder` ждёт на Mac папку
      AFO. В пути пробел («Application Support»): команды llama-swap берут пути в кавычках (`engines.single_quoted`) —
      проверить на Mac в M2.3.
    - M1.4б Сравнение путей в защите: `common/samepath.py` — путь, как его сравнивает диск: Windows — как было
      (`normcase`, сравнение `WindowsPath`); Mac — NFC и, на томе без регистра, `casefold` (`pathconf` номер 11 у
      ближайшей существующей папки; папка и то, что с ней сравнивают, пишутся по диску папки); Linux — как написано.
      `inside`, `key`, `below` — во всех местах, где решает защита: `projects.resolve_inside`, `private`,
      `private_part`, `linked_secret`; `agent_tools.allowed_path`; `approvals.in_project`, `hub_data`, `_same`
      (несохранённые правки); `processes.owner` (ключ папки проекта считается раз, а не на каждый процесс);
      `claude_code.private_rules` (путь к копии внутри данных хаба — по именам диска); `symbols`, `export`, `links`,
      песочница в `chat` и `goals`. Целый диск на Mac — и папка, куда смонтирован том (`/System/Volumes/Data`,
      `/Volumes/…`): `stat` даёт томам Mac один номер устройства, `os.path.ismount` — «нет», спрашивается список
      монтирования (`psutil.disk_partitions`). Жёсткие ссылки: другие имена файла на Mac не перечислить (такого
      вызова нет), сравнение по `(st_dev, st_ino)` их не найдёт — файл с двумя именами остаётся «секретным», как
      было; uv на Mac ставит пакеты клонами APFS, не жёсткими ссылками (проба: два окружения из одного кэша — 0
      файлов с двумя именами), pnpm — так же по умолчанию. Тесты (на Windows и на Mac; где диск различает регистр —
      пропуск): `DATA/tokens/app.token` и NFD через проект — отказ, `private_part` проекта, написанного иначе;
      данные хаба в разрешённой папке агента — отказ в любом написании, сама папка — его в любом; владелец процесса;
      правило проекта, несохранённые правки, команда копии; правила Claude Code для копии, написанной иначе; целый
      диск Mac. Модуль — на настоящем диске и на томе APFS с регистром (образ `hdiutil`). `tests/test_approvals.py`
      собирается на Mac (`_winapi` — только в тесте с точкой соединения Windows, он — только Windows). Найдено им:
      путь инструмента хаба с `\` (`src\APP.py`) хаб пишет в `src/APP.py`, а проверка несохранённых правок читала его
      на Mac одним именем — запись проходила мимо карточки; теперь читает, как хаб (`approvals.written`). Соседние
      тесты нашли ещё: полный путь (`/Users/…/proj/src/a.py`) `resolve_inside` на Mac клал внутрь проекта — снимал
      ведущий `/` (на Windows он отличает `\a` от `C:\a`), и запись уходила в `proj/Users/…/src/a.py`, а «не трогать»
      цели её не узнавало. Теперь `projects.joined`: на Mac полный путь — полный, `\` — разделитель папок, как его
      пишет хаб (им же читает `approvals.written`); `guard.claude_call` и путь записи хаба для правил цели (`chat`)
      берутся внутри проекта через `samepath.below`; правила цели сравнивают имена на Mac в NFC (`guard._letters`:
      «é» в NFD — то же имя). Тесты: полный путь в проект и вне его (`test_paths_stay_inside_the_project`, на Mac и
      Windows), `test_dont_touch_holds_however_a_macs_path_is_spelled`; `tests/test_guard.py` собирается на Mac.
    - M1.4в Опасные команды Mac в `hub/approvals.py` (спрашиваются всегда, и в доверенном чате, правило их не
      покрывает): `sudo`/`doas`; `diskutil` стирающий, делящий и удаляющий тома; `dd … of=/dev/`; `launchctl`, что
      грузит, выгружает, включает и выключает службы; `osascript` целиком (AppleScript ведёт любую программу, и запрос
      прав root тоже); `security` с паролями, удалением, выгрузкой и доверием и `defaults write/delete/import/rename`
      — только там, где начинается команда (слова в сообщении git — слова); `csrutil`, `spctl`, `fdesetup` меняющие;
      `nvram` с записью; `tmutil delete…`, `thinlocalsnapshots`, `disable`; `dscl` и `sysadminctl`, меняющие
      пользователей; `pmset -a/-b/-c/-u`, `systemsetup -set…`; снятие карантина (`xattr -c`, `-d
      com.apple.quarantine`); `find … -delete` и `-exec rm`; `reboot`, `halt`. Читающие (`launchctl list`, `defaults
      read`, `diskutil list`, `csrutil status`, `tmutil listbackups`, `dscl -read`, `pmset -g`…) не спрашиваются.
      Сеть: `brew install/upgrade/update/…`, `softwareupdate`, `port install`, `gem install`, `mas install`. Текст,
      отданный оболочке (`| sh`, `bash -c`) вместе с раскодированием (`base64 -D`), — «не прочесть до запуска», как
      `iex`. Списки — текстовые: действуют на обеих системах. Тест — на обеих.
    - M1.4г Песочница скриптов агента на Mac (`hub/macsandbox.py`, пара `hub/appcontainer.py`): `sandbox-exec` с
      профилем «запрещено всё», затем: что нужно любой программе от системы (`system.sb` Apple — её библиотеки,
      `/System`, `/usr/lib`, `/usr/share`), Python хаба — читать его папку и запускать только его (настоящий, не
      ссылку venv), своя папка скрипта — читать и писать, имена папок над ней — без списка их содержимого (без этого
      sqlite не открывал базу в своей папке); сеть по задаче — интернет, но не адреса этого компьютера (`localhost`:
      хаб, llama-swap), имена (mDNSResponder, hosts) и сертификаты (`/private/etc/ssl`, без них HTTPS — «certificate
      verify failed»). Пути профиля — как их держит диск (`F_GETPATH`), передаются параметрами (`-D`), не вставкой в
      текст. HOME и TMPDIR скрипта — его папка. Пробы (2026-12-05): без сети — свой файл, база, дочерний Python —
      да; чужой файл, список папки, запись вне, `/bin/echo`, адрес хаба через `_socket`, имена в сети — нет; с
      сетью — HTTPS 200, адрес хаба — нет. Нет `sandbox-exec` — Python хаба со сторожем сокета и словами «not in its
      sandbox», как на Windows без контейнера. Описание `run_python` для модели — «the system's sandbox», не
      «Windows container». Тест `test_a_script_is_walled_in_by_a_mac` (на прежнем коде скрипт дошёл до хаба, прочёл
      чужой файл и запустил `echo`); тесты времени, памяти, автономного запуска — и в песочнице.
  - M1.5 Запуск: автозапуск — LaunchAgent (`RunAtLoad`, `AbandonProcessGroup`); llama-swap без `cmd /c`; PATH оболочки
    входа для node, git, claude, code; язык — из настроек Mac; Claude Code и VS Code — в местах Mac.
    Шаги (решение Claude 2026-12-05, пользователь спал, — ждёт его слова):
    - M1.5а Автозапуск на Mac — LaunchAgent пользователя `~/Library/LaunchAgents/local.afo.tray.plist`
      (`LaunchAgentStore`, вместо значения в ключе Run): `ProgramArguments` — Python копии и `-m app --tray`,
      `RunAtLoad`, `AbandonProcessGroup` (хаб и llama-swap, которых запустило окно, живут и после него, D2),
      `ProcessType Interactive`, `WorkingDirectory` — папка копии. Файл пишется целиком (`.part` и `os.replace`), как
      значение реестра; выключение — файл удаляется; `launchctl` не зовётся: агент действует со следующего входа, как
      ключ Run. Старых имён у Mac нет. «Другая копия AFO» в автозапуске узнаётся и по `<копия>/.venv/bin/python3`,
      пути сравниваются по диску (`samepath.key`). Тест — настоящий файл в папке теста (`LOCALCHAT_LAUNCH_AGENTS`),
      проверенный `plutil -lint`.
    - M1.5б llama-swap на Mac: сама программа — файл без расширения (`SWAP_PROGRAM`, `is_program`): ей говорятся
      конфиг и адрес, и только её переносят с занятого порта (39.2); скрипт запуска — оболочки: `/bin/sh скрипт` (не
      нужны ни бит x, ни строка `#!`), скрипт рядом с копией — `start-llama-swap.sh`. В «Настройки → Запуск» на Mac
      выбирается llama-swap, `.sh` или `.command` (на Windows — `.exe`, `.cmd`, `.bat`). Фильтр файлов окна «*.exe
      *.cmd *.bat» — M1.6; мастер первого запуска качает llama-swap для Windows — M2. Тест: настоящий скрипт без `#!`
      и без бита x запускается.
    - M1.5в PATH оболочки входа: окно, запущенное из Finder, Dock или LaunchAgent, получает PATH launchd
      (`/usr/bin:/bin:/usr/sbin:/sbin`) — без Homebrew (git, node), node из nvm, `~/.local/bin` (claude): проверки
      проекта, Claude Code и VS Code «не найдены», хотя Терминал их находит, а `/usr/bin/git` без инструментов
      разработчика открывает окно системы с предложением их поставить. `common/shellpath.py`: в начале окна и хаба
      (`adopt()`; хаб, запущенный окном, уже с ним — метка `LOCALCHAT_LOGIN_PATH=done`) оболочка входа человека
      (`$SHELL`, иначе оболочка учётной записи) спрашивается как входная и интерактивная (`-l -i`: `.zprofile` с
      `brew shellenv` читает входная, `.zshrc` с nvm — интерактивная) — печатает PATH (`printenv`: одинаково в zsh,
      bash, fish) между двумя метками; её папки идут первыми, в её порядке, недостающие из прежнего PATH — за ними.
      Ждётся не дольше 5 с; оболочка — в своём сеансе и останавливается со всем, что запустила, как только сказала
      (фоновая программа rc-файла держит её вывод открытым — ответ берётся по второй метке, не по концу вывода).
      Тесты — настоящий zsh с домом теста: читаются оба файла, напечатанное rc-файлом за PATH не берётся; зависший
      rc-файл останавливается к сроку вместе со своей программой; фоновая программа ответа не держит; настоящий
      Python с PATH launchd получает PATH оболочки, его дочерний процесс оболочку не спрашивает.
    - M1.5г Язык Mac: `preferred_languages` — порядок языков из «Системные настройки → Язык и регион»
      (`CFLocaleCopyPreferredLanguages` CoreFoundation через ctypes, 4 мс; здесь `ru-UZ, en-UZ`), иначе `LANG`. Тест
      сравнивает с `defaults read -g AppleLanguages`.
    - M1.5д Claude Code и VS Code в местах Mac: claude — PATH, `~/.local/bin/claude` (установщик Anthropic),
      `~/.claude/local/claude`, `/opt/homebrew/bin`, `/usr/local/bin`, затем копия внутри приложения Claude
      (`~/Library/Application Support/Claude/claude-code/<версия>/…/claude.app/Contents/MacOS/claude`, новейшая); VS
      Code — `code` в PATH, затем `~/Applications` и `/Applications/Visual Studio Code.app/Contents/Resources/app/bin/
      code`. Тесты — файлы в домашней папке теста.
  - M1.6 Окно: значок в строке меню, `open -R`, слова «Связка ключей» вместо «Диспетчер учётных данных»; проверки
    проекта и подсказки модели — синтаксис оболочки Mac.
    Сделано (2026-12-05, пользователь спал; без разбивки — части малые, один коммит):
    - Значок в строке меню: на Mac — штрихи логотипа шаблоном (`brand.menu_bar_icon`, `setIsMask`): строка меню красит
      его сама, как свои значки, — чёрным на светлой, белым на тёмной; 18 и 36 точек. Логотип с белым внутри пузыря
      стоял бы на тёмной строке белым пятном. Что делает щелчок по значку на Mac — открывает меню или ещё и окно, —
      проверить человеку: щёлкать по строке меню за него Claude не может.
    - «Показать в Finder»: `open -R` (Finder с выделенным файлом); подписи кнопок — «в Finder».
    - Связка ключей: ключи на Mac keyring держит в Связке ключей (связка «вход»): окно, проверка системы и
      `python -m hub key` называют её, а не диспетчер учётных данных Windows; совет при недоступной — открыть «Связку
      ключей» и проверить, что связка «вход» открыта.
    - Вход в систему: «при входе в macOS — сразу в строку меню» вместо «в Windows — сразу в трей» (Настройки, лента,
      предупреждение о другой копии AFO); выбор запуска llama-swap — фильтр `llama-swap *.sh *.command`; карточка
      скрипта агента — «в песочнице macOS»; запас памяти — «её держат macOS и другие программы».
    - Оболочка: `hub/shellwords.py` — её имя для модели (PowerShell; на Mac — оболочка входа, как у терминала хаба:
      zsh), программа по полному пути (`& "…"` / путь в кавычках оболочки), проверка «файл есть» (`Test-Path` /
      `test -f`), папка программ окружения Python (`Scripts` / `bin`). По нему — описание `run_command` и его краткая
      форма, совет «не спрашивать» (`-Confirm:$false` — только Windows), пример критерия в черновике цели, проверки
      проекта (`hub/checks.py`: `.venv/bin/ruff`, путь в кавычках), Python полигона. Задания полигона — без слов
      PowerShell: `{exists:ИМЯ}` и `{exam:ИМЯ}` заполняются для оболочки терминала (`proving.substitute`).
    - «Процессы»: помощник терминала Mac (`STAY`, M1.3в) — не процесс проекта (`processes._leader`: дочерний хаба,
      `-I -S -c` и код STAY).
    Тесты: значок — штрихи и маска, на Mac трей — маска; `open -R`; проверки проекта на Mac (`bin`, пробел в пути);
    тексты модели называют оболочку терминала, пример проверки ею исполняется — 1 без файла, 0 с ним; критерии и
    скрытые проверки всех заданий полигона на решённых файлах проходят в оболочке терминала; помощника нет в
    «Процессах», команда есть. Оставлено: тесты с командами PowerShell (`test_commands`, `test_goals`) — M1.7;
    «Графика» Windows в настройках трея и видеокарты — M2.1; сборки движков «для Windows» — M2.
  - M1.7 Тесты: Windows-тесты помечены, остальные идут на Mac; в CI (M1.0) вместо списков шага — весь набор на
    `macos-26` (arm64) и `windows-2025` (для открытого репозитория бесплатно).
    Сделано (2026-12-05, пользователь спал; одним коммитом — решение Claude 2026-12-05, пользователь спал, — ждёт его
    слова):
    - Каждый модуль собирается на Mac: `winreg`, `_winapi` — только на Windows. Команды тестов — в оболочке терминала
      (`tests/test_commands.shell(windows, mac)`): `Read-Host` — `printf …; read`, `Add-Content` — `echo … >>`,
      `Test-Path` — `test -f`, `& 'python'` — путь в кавычках оболочки, `Get-Content` — `cat`. Подставные программы,
      которые хаб запускает как настоящие (llama-server), — `tests/stand_in.py`: `.cmd` на Windows, сценарий оболочки
      без расширения на Mac. Связь папок — `tests/folder_link.py`: junction или символическая ссылка. Ожидаемые слова —
      по системе: «в строке меню», «Связка ключей», `//путь` в правилах Claude Code, `bin` окружения Python;
      закончившийся, но не собранный процесс (зомби — на Mac, не на Windows) — закончился.
    - Ошибки хаба, найденные тестами на Mac, исправлены (тест сначала падал):
      - Порт хаба (`autostart.free_port`): проба занимала порт без `SO_REUSEADDR` — на Mac порт, только что
        освобождённый остановленным хабом (его соединения в TIME_WAIT), считался занятым, и хаб при перезапуске менял
        адрес. Теперь проба занимает порт, как сервер (`SO_REUSEADDR` вне Windows; на Windows флаг дал бы занять чужой).
      - Установка модели (`model_install._key`): файлы, чьи имена различаются только регистром или формой Юникода, —
        на диске Mac один файл; сравниваются по `samepath.key`.
      - Копия задачи (`sandbox.add_all`): `node_modules` копии на Mac — символическая ссылка, и `git add -A` брал её
        как файл — изменение копии. Теперь она не добавляется (на Windows junction — папка, git её пропускает сам).
      - MCP (`mcp_client._out`): сервер, переставший отвечать, объявлялся пропавшим только после долгого закрытия
        сессии SDK; теперь — сразу, закрывается после.
      - Папка установки в окне (`install_view`): путь склеивался через `\` и на Mac.
      - Слежение за проектами (`watch.relative`): путь события сравнивается с папкой проекта так, как диск сравнивает
        имена (`samepath`: регистр, NFC и NFD), путь внутри — по именам, не по буквам. Проект, добавленный как
        `~/proj` при папке `Proj`, или имя, набранное в NFC при папке в NFD, — события не доходили.
      - Копия config.yaml (`llama_config.write`, на любой системе; на Mac быстрее — и тест поймал): копия называлась
        по секунде, и запись в ту же секунду (лист запуска, потом установка) писала свою копию поверх прежней —
        неудачная проба запуска возвращала не те настройки. Теперь вторая копия секунды — `-02`, `-03`… после
        последнего номера (не в пропуск удалённых старых: порядок имён — порядок записей); имя берётся созданием файла.
      - Почта (`mail._smtp`): smtplib здоровается с сервером полным именем компьютера `socket.getfqdn()` — на Mac это
        поиск в сети, 5 с здесь и дольше на Mac GitHub: каждая проверка и каждое письмо ждали его, письмо задачи не
        успевало. На Mac — собственное имя компьютера (`gethostname`), на Windows как было.
      - Видеокарты Windows (`hardware._dxgi_card`, найдено CI на машине без видеокарты): программный рендер Microsoft
        приходил без флага «программный» и считался картой; адаптеры Microsoft (0x1414) — не карта, как в
        `gpu_prefs`.
      - Терминал на Mac (`pty_mac.STAY`, найдено CI — проверки целей Mac GitHub): свою группу ребёнку помощника
        ставят оба, ребёнок и помощник; второму из двух Mac иногда отказывает (EPERM, хотя группа уже ребёнка) —
        ребёнок падал с трассой Python, команда не шла вовсе, терминал кончался кодом 1. Примерно 1 запуск из
        100–300 рядом: команда модели не выполнялась, проверка цели считала провалом то, чего не было, и не узнавала
        ту же ошибку повторной (лишний ход). Теперь отказ — сделано, если группа ребёнка; иначе он просит снова.
        Тест — тысяча запусков рядом, каждый с кодом своей команды и без вывода (до правки падали 5–10).
    - Помечены до своих этапов (на Mac пропускаются, с причиной): «Графика» Windows — M2.1 (`test_gpu_prefs` целиком,
      три в `test_together`); установка Strata (её пакет — Windows) и llama-swap `.exe` мастера — M2.3, как и то, как
      llama-swap делит команду на Mac (`test_llama_config`); движки на PyTorch и VACE — M3.3; файлы программы Windows
      (`test_installer`) — M4; каталог программ агента (реестр, `.exe`) — M5. Только Windows, пары на Mac нет: файл,
      занятый другой программой, не перезаписать и не удалить (`test_sandbox`, `test_checkpoints`, часть
      `test_visual`, `test_llama_config`); откат цели, что не прошёл (`test_goals`), на Mac проверяется папкой,
      закрытой от записи, — хаб говорит о ней теми же словами. Имена жёстких ссылок Mac не перечисляет: такой файл
      модели не показывается — так и проверяется на Mac (`test_projects`). Тесты окна, которым нужен ffmpeg, без
      него пропускаются, как остальные такие (ffmpeg для Mac — M3.2).
    - CI: весь набор на обеих системах, тремя частями сразу (окно, цели, остальное; на Mac автора весь набор по
      модулям — 28 минут, у машин GitHub дольше 40 минут задания), в своём окружении `.venv`, как у разработчика
      (тесты берут файлы программы рядом с её Python и `pyvenv.cfg`); на Mac — CPython от uv, как у разработчика, а не
      сборка-фреймворк python.org (решение Claude 2026-12-05, пользователь спал, — ждёт его слова). В части «окно»
      подбор идёт первым: дамп зависания показывает его потоки, а не сотню, оставленную тестами окна.
      `tests/test_computer.py` управляет настоящими окнами машины — не в CI (M5.4). Запуск 47484616602
      (2026-12-05, коммит 4cd78b8): все шесть частей зелёные — Windows: окно 421, цели 154, остальное 1132; Mac:
      окно 420, цели 151, остальное 1081; ruff чист на обеих.
    - Найдено CI в самих тестах: подставной `claude` (`tests/fake_claude.py`) брал слова-подсказки и из путей
      присланных файлов — временная папка машин GitHub `pytest-of-runner` читалась как «run», и ход ждал одобрения
      команды (на обеих системах); теперь — только из слов человека. Подставной
      llama-swap (`test_tray`) — копия интерпретатора под именем llama-swap: Python-фреймворк (python.org — на Mac
      GitHub, Homebrew) запускает из копии Python.app, процесс звался «Python», и хаб не узнавал llama-swap; на Mac
      копируется сама работающая программа интерпретатора. Подставной llama-server, что не отвечает, роняет свой
      тест за 20 с (`SERVE_TIMEOUT_S` в тестах), а не весь прогон через десять минут, и пишет, что делал
      (`served.txt`: запуск, порт, запросы) — pytest показывает это с упавшим тестом. `test_terminals.running`:
      «процесс есть» и «спросить его» — не два шага (кончился между ними — ошибка вместо «нет»).
      Редактор проекта (`test_together`, Windows GitHub): фикстура `repo` меняет `src/app.py` после коммита — пометка
      git ставит «Файл | Изменения» рядом с «Править», и ряд кнопок сдвигается; на медленной машине пометка пришла
      после расчёта щелчка, и щелчок попал в «Изменения». Тест ждёт ряд, каким его видит человек. Второй экземпляр AFO
      (`test_together`): уборка оставшегося хаба звала `taskkill` — теперь psutil, на любой системе.
      Подбор на Mac GitHub (`test_tuning`, `test_together`: не дожидался `/health`, зависал до конца задания):
      подставной llama-server — `http.server.HTTPServer`, а тот при привязке спрашивает `socket.getfqdn` — обратный
      поиск имени 127.0.0.1 там уходит в сеть и ждёт дольше ожидания тестов (её записи: «started» без «listening»).
      Подставные серверы-процессы (llama-server, llama-swap) привязываются без него. Хаб `HTTPServer` не использует.
      Панель терминала (`test_ui`): открытие терминала само шлёт хабу размер через RESIZE_DELAY_MS (150 мс); на
      медленной машине тест шёл от открытия до нового размера дольше, хаб слышал и 40×5, и тест ждал списка из
      одного 50×6 — теперь ждёт, что последним хаб услышал 50×6 (проверено вставленной паузой 0,3 с: старый
      падает, новый проходит). Проба модели чата (`test_together`, Windows GitHub): «done» установки пишется чуть
      раньше, чем её работа отпускает карту (`finally`), — тест спросил между ними; теперь ждёт, пока отпустит
      (проверено паузой 0,3 с перед отпуском: старый падает, новый проходит).
    - Сбои CI, которых нет на Mac автора, — временные. Пороги в миллисекундах на медленной машине Mac GitHub
      (`test_ui`): «медленная отрисовка» — `time.sleep(0.05)` шёл там 0,185 с, и шаг был 742 мс при пороге
      200–300: тест теперь меряет, сколько отрисовка шла на деле, и ждёт шаг RENDER_SHARE раз по столько (с 30 мс
      на сам вызов); «занятый поток окна» — машина сама стояла 0,55–0,6 с в строках теста, и часы записали её
      простои рядом со своим, а свой простой 0,3 с часы раз не увидели вовсе: их поток-наблюдатель среди потоков
      сотен тестов одного процесса пришёл посмотреть уже после простоя, и следующий удар часов кончил простой,
      которого никто не видел. Тест держит свой простой, пока наблюдатель не посмотрит (до 3 с), ждёт удара после
      него и пробует до трёх раз (простой машины прямо перед ним — тот же простой, записан там, где начался);
      верхняя граница — 4 с вместо 0,8 (решение Claude 2026-12-05, пользователь спал, — ждёт его слова). Сами
      часы — запись для разбора лагов, не правка: при таком голоде потоков они пропускают простой, но не путают.
      Лишний ход в целях — одна и та же ошибка не узнана повторной: с этапами (`test_together`), «сильная модель»,
      «откат не прошёл» и «откат не минует принятый этап» (`test_goals`) — по разу на Mac GitHub. Тесты с хабом
      теперь при сбое пишут каждую проверку целей (ход, время, путь, отпечаток, код выхода и вывод каждой команды —
      `tests/conftest.py`); следующий же сбой показал причину — ошибку терминала Mac (`pty_mac.STAY`, выше в
      ошибках хаба). Тема в длинном чате
      (`test_ui`) на Mac одним процессом со всеми тестами окна перерисовала 83–85 строк при пороге 80 (строки, что
      список делает по пути при прокрутке, зависят от кадров): порог — 100 из 300 (решение Claude 2026-12-05,
      пользователь спал, — ждёт его слова).
    Найдено, ждёт слова пользователя:
    - Ряд кнопок файла в проекте: «Файл | Изменения» появляется рядом с «Править», когда приходит пометка git, и
      сдвигает кнопку под указателем — на медленном git (Windows) щелчок «Править» может попасть в «Изменения».
      Варианты: оставить; держать место переключателя; ставить его по другую сторону.
    - Цели после запуска хаба (`_resume_goals`): ход получают все цели, активные к концу первого чтения каталога, —
      а оно ждёт и запуска llama-swap. Цель, поставленная человеком в эти секунды, считается оставленной прошлым
      хабом: в миг между её ходом и проверкой она получила бы лишний ход «The hub restarted…». Правка — список
      целей, снятый до того, как хаб отвечает (тест — гонка, надёжно не воспроизводится; на CI причиной не была).
    - asyncio Python 3.14 на macOS: наблюдатель дочерних процессов ждёт их `os.waitid(P_PID, pid, WEXITED | WNOWAIT)`,
      а macOS возвращает из него и для остановленного (SIGSTOP) процесса (`si_code` CLD_STOPPED — проверено пробой);
      после этого `waitpid(pid, 0)` в цикле событий ждёт конца процесса — весь хаб стоит, пока процесс не продолжат
      или не убьют. AFO сам процессы не останавливает; остановить может человек или другая программа (`kill -STOP`).
      Варианты: оставить; свой наблюдатель (kqueue `EVFILT_PROC`, `NOTE_EXIT`).
    - MCP: `check_server` делит команду сервера `shlex.split(posix=False)` и показывает её `list2cmdline` — правила
      кавычек Windows и на Mac: снимаются только двойные кавычки, а одинарные и `\ ` оболочки Mac остаются частью
      слова (`'/a b/x'` — программа с кавычками в имени). Чинить — с MCP на Mac, отдельным шагом.
    - Щелчок по значку в строке меню (M1.6) — проверить человеку.
- M2. Локальные модели на Mac.
  M2 начат по слову пользователя 2026-12-05 («Да, начинай M2»; после аудита — «начни и не останавливайся на
  утверждение с планом сделай как можно лучше но всё изучи и я подверждаю все рекомендации от тебя»): M2.1–M2.3 идут
  подряд, рекомендации аудита ниже — его решение; M2.4 скачивает на Mac пользователя — только после его ответа.
  - M2.1 Железо: чип и память (`sysctl`), предел Metal (`recommendedMaxWorkingSetSize`), загрузка GPU (IOKit), память
    — psutil; `build_for` — «metal».
    Сделано (2026-12-05):
    - `common/mac_hardware.py`: Apple Silicon (`hw.optional.arm64`), `sysctlbyname`; Metal через ctypes
      (`MTLCreateSystemDefaultDevice`, `objc_msgSend` со своим прототипом на каждый тип ответа — на arm64 чужой
      прототип роняет процесс; пул autorelease, устройство отпускается); IOKit — `IOAccelerator` →
      «PerformanceStatistics» («Device Utilization %», «In use system memory»), «gpu-core-count», каждый объект CF
      отпускается. Mac автора: M1 Pro, 16 ГБ, предел Metal 11,84 ГБ; взгляд на графику — 0,05 мс, Metal — 0,1 мс,
      3000 взглядов памяти не держат (тест).
    - Карта Mac — одна, чип: `vendor` «apple», `vram_gib` — предел Metal, `ram_gib`, `unified`, ядра графики,
      `driver` — версия macOS. Устройство Metal со своей памятью (Intel Mac) или без памяти — не карта. `build_for` —
      «metal». Сборки мастера — по системе: Windows — CUDA 13/12, Vulkan, процессор; Mac — `MAC_BUILDS`: «metal» и
      «процессор» (Mac без графики чипа — виртуальный Mac GitHub): llama.cpp для Mac — одна программа, сборка
      говорит, где модели. Подставной GitHub тестов мастера раздаёт архивы Windows — тесты берут сборки Windows
      (Mac — M2.3).
    - Строка состояния: «GPU 6,0/11,8 ГБ» — сколько графика чипа держит сейчас из предела Metal (не «VRAM»: своей
      памяти у неё нет), загрузка — «GPU 9%» (температуры нет); вторая шкала «Память» — ОЗУ (у Mac нет предела
      выделения: подкачка растёт сама), в подсказке — подкачка, когда она есть; «тесно» — ОЗУ свободно меньше
      `RAM_TIGHT_GIB` (2 ГБ: дальше macOS уходит в подкачку). Нет модели — «модель не загружена».
    - Мастер: чип — «16 ГБ общей памяти, моделям — до 11,8 ГБ»; файла подкачки нет — и совета о нём. «Проверить
      систему»: чип так же, «; macOS 27.2» вместо драйвера; память — «ОЗУ 16 ГБ, занято 9,7 ГБ; подкачка 0,5 ГБ»,
      без совета. Строка «Картинки и видео» на Mac пока говорит о процессоре — M3.1.
    - Тесты: чип и карта (чистые и настоящие на этом Mac), строка состояния и шкалы Mac, мастер на этом Mac (сборка,
      чип, без файла подкачки), «Проверить систему» с чипом.
  - M2.2 «Поместится ли» для общей памяти: один бюджет — меньшее из предела Metal и ОЗУ без запаса macOS (≈4–5 ГБ);
    запасы для Mac в «Настройки → Модели»; поиск на Hugging Face — «подходит этому Mac»; эксперты MoE в ОЗУ на Mac не
    предлагаются.
    Сделано (2026-12-05):
    - Бюджет чипа (`room`, `unified`): моделям — меньшее из предела Metal без своего запаса и ОЗУ без запаса macOS и
      программ; слоям на процессоре — что остаётся от ОЗУ рядом с долей графики (та же память). Mac автора: 11,84 и
      16 − 4,5 → 11,5 ГБ, процессору — 0; Mac на 64 ГБ: 48 ГБ графике и 11,5 — процессору. `card_reserve`
      (`common/llama_memory.py`) — та же мера для оценки запуска в окне: «предел Metal меньше этого» = бюджет; хаб
      шлёт её окну как `vram_reserve_gib` и ею же судит `_whole` (лежит ли модель конфига на графике целиком).
    - Запасы по умолчанию — по машине, не по системе: чип Mac — `MAC_RESERVE` (0 и 4,5 ГБ: рабочий стол Mac — в той
      же ОЗУ), карта со своей памятью или никакой — прежние 1 и 3 ГБ. Сохранённое человеком — поверх них
      (`reserve_saved` хранит только его, `Installer.reserve` складывает). `computer.json` помнит `unified` — хаб в
      первые секунды судит чип как чип. В «Настройки → Модели» на Mac — одно поле «Память, ГБ», «по умолчанию: 4,5 ГБ».
    - Вердикты: на чипе нет `split_moe` — эксперты на процессоре заняли бы ту же ОЗУ; слова — «помещается — быстро, на
      графике чипа», «часть на процессоре — медленнее», «без графики чипа — на процессоре, медленно» (`verdict_words`).
      Подбор (`tuning`): раскладка экспертов на чипе не меряется, черновой модели место — меньше слоёв, как у плотной.
      Окно: поле «Эксперты MoE» и строка о них на чипе скрыты.
    - Слова окна на Mac: поиск — «Подходит этому Mac (до N млрд)»; сводка — «моделям можно занять ≈ 11,5 ГБ из 16 ГБ
      общей памяти — остальное оставлено macOS и другим программам» (и «ещё ≈ … — для слоёв на процессоре», где он
      есть); пока хаб запускается — «16 ГБ общей памяти»; оценка запуска — «≈ 8,3 ГБ из 11,8, что Metal даёт
      графике … — помещается на графику чипа целиком»; строка под пресетами, вопросы «не поместится» и «Ускорить» —
      о графике чипа и процессоре; «Слои на графике»; выбор модели — «Локальные · на этом Mac», «загружена в память».
      «Сейчас свободно» на чипе — меньшее из оставшегося Metal и свободной ОЗУ, словами «… ГБ памяти из 16».
    - Модель в общей памяти: признак `unified` идёт данными (статус хаба → `room` → окно, `view["unified"]` в списке
      моделей), а не `sys.platform`: тесты с картой и с чипом одни и те же на Windows и Mac.
    - Тесты: бюджет чипа на 16 и 64 ГБ, вердикты и слова, оценка запуска и «сейчас свободно» на чипе; запасы по
      умолчанию по машине и поверх них — человека (хаб); подбор без экспертов на чипе; слова окна на Mac.
    - Осталось словом «видеокарта» на Mac (их этапы): очередь видеокарты и «Видеокарта отдана» в строке состояния,
      «Трей и видеокарта» — M2.3; «Студия», картинки, видео — M3.
  - M2.3 Движки: `unpack` — tar.gz и бит запуска; llama.cpp и llama-swap для macOS arm64 с sha256; имена программ без
    `.exe`; `CAUSES` — слова Metal о нехватке памяти; подбор — без раскладки MoE; Strata — отказ словами («её модели — от
    32 ГБ»); «Видеокарта — моделям» на Mac скрыта.
    Сделано (2026-12-05):
    - Архивы Mac (`hub/engines.py`): у llama.cpp для Mac один архив `llama-bNNN-bin-macos-arm64.tar.gz` — Metal и
      процессор в одной программе; сборки мастера «metal» и «cpu» берут его оба (`MAC_ASSET`, `MAC_BUILDS`); Intel-архив
      `macos-x64` и xcframework не берутся. llama-swap — `darwin_arm64.tar.gz` (не `darwin_amd64`). `pick_llama_cpp` и
      `pick_llama_swap` выбирают архивы системы (`system`, по умолчанию — этой: `SYSTEM`); sha256 из `digest` GitHub
      обязателен, как на Windows. Слова об отсутствии сборки — с именем системы («… для macOS»).
    - `unpack` знает tar.gz: каждый член архива сперва судит `tarfile.data_filter` — файл вне папки, ссылка наружу или
      в корень, жёсткая ссылка наружу, устройство — и архив отвергается целиком, ничего не записав («файл вне папки»);
      потом `extractall(filter="data")` — бит запуска владельца остаётся, ссылки библиотек (`libggml-metal.dylib` →
      `libggml-metal.0.dylib`) — ссылками внутри папки. Битый архив — «архив … не читается».
    - Имена программ — `engines.SERVER` и `engines.SWAP` (`llama-server.exe`/`llama-swap.exe` на Windows, без `.exe` на
      Mac); `server_in` ищет llama-server на верху или папкой ниже (архив Mac держит его в `llama-b…/`), новый `swap_in` —
      llama-swap (goreleaser кладёт его в корень); мастер (`setup._run`) берёт его через `swap_in`. `running_build` и
      проверка системы (`_build_of`) узнают сборку Mac по `libggml-metal` — «metal», без ложного совета «сборка для
      процессора, а видеокарта есть».
    - Как llama-swap на Mac делит команду модели: `shlex.Posix.Split` (`internal/config/commands.go`, прочитано в его
      исходнике) — слова POSIX-оболочки. Чтение команд хабом (`llama_config.arguments`) с ним совпадает на всех
      командах тестов, и тех, что пишет AFO, и написанных руками (`the_program_gets` на Mac — `shlex.split`).
    - Слова Metal о нехватке памяти: `CAUSES` ловит «Insufficient Memory (…kIOGPUCommandBufferCallbackErrorOutOfMemory)»
      и «failed to allocate buffer»; простые слова ошибки на Mac — «не хватило общей памяти Mac — её делят графика
      чипа, macOS и программы» (`plain_errors.MAC_HINTS`). Строка проверки системы — «Графика чипа».
    - Strata на Mac: пакет AFO — Windows (`python.exe`), движок — CUDA. Каждая её модель на чипе Mac — «на Mac — нет:
      Strata в AFO — для Windows с видеокартой NVIDIA, и её модели — от 32 ГБ памяти»; клик — отказ теми же словами (не
      «ещё не установлена»); сканер ничего не ставит.
    - «Видеокарта — моделям» на Mac: хаб говорит `possible: false` (`gpu_prefs.POSSIBLE`) и ни на что не смотрит;
      окно прячет раздел и пункт меню трея, лист и кнопка настроек — «Трей».
    - Очередь графики словами Mac (по `status.unified`): в строке состояния — «Графика отдана»; замер — «Жду, пока
      графика чипа освободится…», «Жду тишины на графике чипа…», «выгружены из памяти»; цель — «ждёт графику»;
      экзамен — «по очереди на графике чипа». Слова «Студии» — M3.
    - Порог «карта занята» (`gpu_card.BUSY_PCT`, 15 %) на Mac оставлен: графика этого Mac в простое — 0 %, с окном AFO
      — до 9 %.
    - Тесты: выбор архивов Mac; распаковка tar.gz — бит запуска, ссылки, пять злых членов архива; мастер на Mac с
      подставного GitHub (`test_a_macs_engine_from_its_own_archives`: архивы Mac, программы без `.exe`, макрос, запуск
      llama-swap по своему имени); тесты мастера с архивами Windows идут и на Mac (`windows_engines`); слова Metal;
      отказ Strata на Mac (16 и 64 ГБ); лист трея на Mac; слова очереди графики на Mac.
    - CI M2.2 (2026-12-05) — две находки, обе не от M2.2: (1) Windows — установка Strata кончалась на 90 %: последний
      отчёт её подготовки писался в базу своей задачей и приходил после итоговых 100 %. Теперь запись байтов установки
      (`Installer._set`) ждёт отчёты, посланные до неё (`_reported`); тест — `test_a_report_sent_before_the_end_does_not_
      put_the_bar_back` (без исправления читает 90 %). (2) Mac — каждое новое устройство Metal оставляло ~0,4 КБ (1,3 МБ
      на 3000 на виртуальном Mac CI): `metal_device` спрашивает Metal раз за процесс (имя и предел не меняются), каждому
      — своя копия.
  - M2.4 Живая проверка на Mac пользователя: установка с нуля, мастер, модель 8B, подбор, «Ускорить».
    Сделано (2026-12-05), Apple M1 Pro, 16 ГБ, macOS 27.2; скачивание — по слову пользователя («Да, скачивай»: два движка
    и модель по выбору мастера). Хаб — отдельный, со своими папками (данные, движки, модели — во временной папке; ни
    данных пользователя, ни его ключей), на портах 18765 и 18080.
    - Мастер: llama.cpp b11899 (архив macOS arm64) и llama-swap v279 (darwin_arm64) — с GitHub, sha256 сверены, ссылки
      библиотек и бит запуска на месте; llama-server видит `MTL0: Apple M1 Pro (12124 MiB)`; проверка системы —
      «Графика чипа: Apple M1 Pro (16 ГБ общей памяти, моделям — до 11,8 ГБ)».
    - Установка: мастер выбрал Gemma 4 E4B Q8_0 (8,0 ГБ, ggml-org). Пробный запуск — вся на графике чипа, контекст 32K,
      KV q8_0; 23 ток/с. Ответ на русском — по делу; с подбором — 23–25 ток/с; графика 5,9 из 11,8 ГБ, память 13,5 из
      16 ГБ, подкачки нет.
    - Подбор (сам, после трёх минут тишины): 6 замеров llama-bench и проверка — ubatch 1024 вместо 512, ответ 21,9 →
      22,9 ток/с; угадывание наперёд (ngram) — 23,5 против 23,6, не включено. «Ускорить» — замер сразу (не ждёт тишины);
      черновой модели для Gemma 4 в каталоге нет, ничего не скачано; итог — «эти настройки и так самые быстрые».
    - Находки, исправлены (тест сначала падает): (1) «Папка AFO» в листе установки — без свободного места: дисков с
      буквами на Mac нет. `/v1/install/system` на Mac берёт свободное место диска, где папка лежит на деле
      (`_real_place`) — 323,3 ГБ, как `df`. (2) Черновая модель «Ускорить» шла только на диск с буквой — на Mac «нет
      места для черновой модели»; теперь на Mac — в `drafts` папки моделей AFO, место проверяет `_check_room`. (3) Поиск
      моделей на дисках (15.1) на Mac не смотрел никуда, кроме Ollama: теперь — домашняя папка (LM Studio
      `~/.lmstudio`, «Загрузки», свои папки) и другие диски в `/Volumes` (не ссылка загрузочного диска, не Time
      Machine); в домашней папке мимо — `Library` (контейнеры других программ: macOS спросила бы), «Изображения»,
      «Музыка», «Фильмы», корзина. Живьём не запускался: это личные папки пользователя — его кнопка в окне.
    - Не ошибка: автоматический подбор после установки ждёт трёх минут тишины (48.9б2) — окно пишет «Жду тишины на
      графике чипа…», «Подобрать» и «Ускорить» на это время недоступны, видна «Остановить».
    - Осталось на M3: строка проверки системы о картинках говорит о «видеокарте NVIDIA».
- M3. Картинки, звук, «Студия», «Улучшить ролик».
  Аудит (2026-12-05, без кода; имена архивов и sha256 сверены с GitHub): на Windows с 2026-12-04 не скачивается
  ffmpeg — BtbN убрал ветку n9.0 (есть n8.1, n9.1, master); для Mac у BtbN сборок нет. Ответы пользователя: ffmpeg 9.1
  на обеих системах — Windows BtbN n9.1, Mac — сборка Martin Riedl 9.1 с закреплённой sha256 («Да, 9.1 на обеих»);
  архивы RIFE и Real-ESRGAN для Mac скачаны для sha256 («Да, скачивай оба»; цифры — в M3.3). Решения аудита: Mac
  различается по данным (`unified`, сборка «metal»), `sys.platform` — где у систем разные файлы и слова о железе;
  ступени «на процессоре» на Mac нет; глубина и VACE, ReCamMaster, MuseTalk, RelayVSR на Mac — отказ словами до вопроса
  о лицензии и до скачивания. Найдено на Mac уже сейчас (чинить в M3.3): `torch_engines._once` запускает процессы без
  своей сессии — `winjob.Job.add` их отвергает, процесс остаётся, хаб говорит «внутренняя ошибка».
  - M3.1 sd.cpp для Mac; семейства картинок, что помещаются; видео — только Wan2.2-TI2V-5B как медленная проба (время
    заранее), прочее — отказ словами.
    Сделано (2026-12-05), без живого запуска (это M3.4).
    - Движок: архив Mac той же метки `master-1053-5a1ba5d` — `sd-master-5a1ba5d-bin-Darwin-macOS-26.7.2-arm64.zip`
      (37,7 МБ; плоский zip: `sd-server`, `sd-cli`, `libstable-diffusion.dylib`; универсальная программа, Metal
      встроен). Имя ищется по шаблону — версия macOS в нём меняется (`engines.SD_MAC_ASSET`, `pick_sd_cpp(…, "metal")`);
      программа — `sd-server` (`sd_program`). zip теряет бит запуска: `unpack` на POSIX возвращает его членам, сделанным
      на Unix (`_keep_programs`); распаковка на Windows не меняется.
    - Чип (`hardware._chip_pictures`): сборка «metal», бюджет — меньшее из предела Metal и ОЗУ без 4,5 ГБ (как у чата,
      M2.2); основная модель — от 3 ГБ, «качественнее» — от 6; видео «slow» — от 6 ГБ бюджета и 16 ГБ памяти, иначе
      «cloud»; VAE — плитками всегда (на одной памяти это память моделей). M1 Pro 16 ГБ: 11,5 ГБ, видео — попробовать.
    - Помещается ли (`model_install._chip_fit`): модель, кодировщики и VAE, место для счёта (2 ГБ), тензор кодировщика
      и запас — в один бюджет; «впритык» — меньше 0,5 ГБ лишних; на Mac, где ОЗУ больше предела Metal, — «часть на
      процессоре»; иначе «не поместится». Что сейчас держит рабочий стол, не вычитается: место Metal — своё у процесса
      (`room()["picture_gib"]` на Mac — бюджет). Слова — свои (`MAC_PICTURE_VERDICTS`), лист пишет «в общей памяти ≈ …»,
      «есть ≈» — весь бюджет и остаток ОЗУ (`picture_room`). Ступени «на процессоре» (`-cpu`) у Mac нет.
    - Видео: в каталоге `mac: true` — только `wan2.2-ti2v-5b` и `-turbo`; остальные семейства — «на Mac — нет: из видео
      на графике чипа идёт только Wan2.2-TI2V-5B» в подборке, поиске и установке — до движка и до вопроса к Hugging
      Face; Mac меньше 16 ГБ — слова машины. Студия на чипе: ролик до 2 с (`visual.MAC_VIDEO_S`), без «Качественнее»
      (1280×704 — часы); больше — отказ словами, `generate_video` чата урезает до 2 с. Окно: длины 1 и 2 с,
      «Качественнее» не делает HD, строка модели — «… — графика чипа снимает его десятки минут»; «Другие модели для
      видео» на Mac скрыта.
    - Решение этапа (в аудите прямо не было): фильм «Режиссёра» на Mac — отказ словами при создании и при «Снять всё»
      (`director.MAC_FILM_WORDS`): сцены — по десяткам минут каждая, фильм в 15 с — часы. Открыть — по слову
      пользователя после замеров M3.4.
    - Слова: нехватка памяти Metal («Insufficient Memory», `kIOGPUCommandBufferCallbackErrorOutOfMemory`) — в
      `visual.CARD_SHORT`; на Mac очередь и отказы называют графику чипа, не видеокарту (`gpu_card.MAC`: ожидание чата,
      «отдана — „Продолжить“», видео, звук фильма, проба, подбор; фильм, дописывание, трей, очередь Студии, пустая
      картинка, нехватка памяти), пробный запуск — «целиком на графике чипа». Слова о железе — по системе (у Mac
      видеокарты не бывает), ограничения — по данным; тесты Windows не изменились, тесты Mac идут на всех системах.
    - Проверить вживую (M3.4): время картинки и ролика на чипе — «десятки минут» сказано по расчёту; не дольше ли
      `VIDEO_STALL_S` (15 мин) самый длинный промежуток без шага (загрузка, VAE); помещаются ли FLUX.2-klein-4B и Z-Image
      так, как считает `_chip_fit`.
  - M3.2 Звук — audio.cpp с Metal; ffmpeg для Mac — источник с закреплённой sha256 выбирается в начале этапа.
    Сделано (2026-12-05), без живого запуска (это M3.4).
    - audio.cpp: та же метка v0.9.5; на Mac (сборка установки «metal») — `audio-v0.9.5-bin-macos-arm64-metal.tar.gz`
      (38,7 МБ, программа `audiocpp_cli` сверху архива), запуск `--backend metal` (`program_of`, `backend_of`). Раньше
      `build_of` превращал «metal» в «cpu», и Mac скачал бы архив Windows. Модели llama-swap выгружаются перед звуком —
      бэкенд не процессорный, а память у графики чипа и моделей одна. Сам audio.cpp зовёт поддержку Metal ранней:
      какие из четырёх частей на ней работают — видно только вживую.
    - ffmpeg: Windows — ветка BtbN n9.1 (`ffmpeg-n9.1-latest-win64-gpl-shared-9.1.zip`): 2026-12-04 BtbN убрал n9.0, и
      на компьютере без ffmpeg первое MP4, склейка и сведение отказывали «нет сборки». Mac — сборка Martin Riedl 9.1
      (arm64, статическая, GPL, 28,6 МБ): адрес, размер и sha256 закреплены в `ffmpeg.MAC_BUILD`, GitHub не
      спрашивается; кладётся одна программа, бит запуска ставится сам (zip мог его не сохранить). `find(into,
      program)` — имя программы этой системы.
    - Проверить вживую (M3.4): что сборка Mac читает анимированный WebP движка и пишет H.264 и AAC, как сборка
      Windows; голос, музыка, звуки сцен и слушатель на Metal.
  - M3.3 «Улучшить ролик»: RIFE и Real-ESRGAN для Mac (проверить, что они для arm64, а не через Rosetta); движки на
    PyTorch — uv и колёса для Mac, устройство «cuda» в скриптах — по системе (MPS); глубина и SAM; VACE, ReCamMaster,
    MuseTalk, RelayVSR — отказ словами.
    Сделано (2026-12-05), без живого запуска (это M3.4).
    - RIFE и Real-ESRGAN: те же выпуски (TNTwise 20250112, xinntao v0.2.5.0), их архивы для macOS — `macos.zip`
      (830,6 МБ, программа в папке `macos/`) и `realesrgan-ncnn-vulkan-20220424-macos.zip` (51,8 МБ); размер и sha256
      сняты со скачанных архивов (GitHub сумм не даёт), `enhance.MAC_PARTS` заменяет на Mac программу, что оставить, и
      архив. Обе программы — универсальные (x86_64 + arm64, не через Rosetta), подписаны ad-hoc, MoltenVK встроен,
      рядом не нужно ничего — без `vcomp140.dll`. Zip Real-ESRGAN сделан не на Unix и бита запуска не несёт — его
      ставит `enhance.install`. Сами программы при проверке не запускались.
    - Движки на PyTorch (`hub/torch_engines.py`): на Mac — uv 0.13.9 `uv-aarch64-apple-darwin.tar.gz` (из него берётся
      один `uv`, бит запуска ставится), Python 3.10.22 для macOS (`bin/python3`; у окружения — `env/bin/python`),
      PyTorch 2.8.0 и torchvision 0.23.0 — колёса PyPI для macOS arm64 по адресу и sha256 (те же версии, что CUDA на
      Windows; закреплённые библиотеки есть для macOS arm64 под Python 3.10). Движок считает на графике чипа (MPS),
      недостающее MPS уходит на процессор (`PYTORCH_ENABLE_MPS_FALLBACK=1`); нехватка памяти MPS — словами чипа.
      Место на диске под PyTorch для Mac — оценка 1 ГБ до замера M3.4.
    - Решение этапа: на Mac работает только SAM 2.1 («Выделение предмета», `mac` в `ENGINES`, от 8 ГБ памяти графике
      чипа). Глубина нужна только VACE, а VACE, ReCamMaster, MuseTalk и RelayVSR хотят CUDA. Поэтому на чипе Mac
      (`unified` из данных установки) они «недоступны» со словами «на Mac — нет: только с видеокартой NVIDIA», а их
      «Скачать» отказывает этими словами раньше вопроса о лицензии и до любой загрузки. Отказ раньше вопроса о лицензии
      — для всех систем: часть, которая здесь не работает, — не вопрос человеку. На Windows это видно только для
      неподходящей карты. Режиссёр на Mac фильмов не снимает (M3.1), так что «Губы под голос» фильма туда не доходят.
    - `select.py`: устройство — CUDA, иначе MPS (`device`); на MPS — float32, как в примерах самого SAM (его autocast —
      для CUDA); без обоих — выход 3.
    - Найдено на Mac и исправлено: `torch_engines._once` запускал uv и Python движка в сессии хаба — задание Mac его
      отвергало («внутренняя ошибка»); теперь своя сессия (`start_new_session`), на Mac задание памяти не меряет
      (предел 1 ТБ был только для «Стоп»). И сам `winjob.Job.add` отвергал процесс, который успел кончиться: macOS не
      даёт сессию зомби (`os.getsid`: ESRCH). Теперь такой процесс берётся по номеру своей сессии — то, что он
      запустил, уходит с заданием.
    - Тесты движков на PyTorch и «Замены» (раньше только Windows) идут и на Mac. Подставной uv делает Python своей
      системы, архив uv — tar.gz на Mac, имена программ — из `PARTS`. Тест отпечатков движков, поставленных до 59.2, —
      только Windows: PyTorch на Mac другой.
    - Проверить вживую (M3.4): RIFE и Real-ESRGAN на Vulkan через MoltenVK — видят ли графику чипа и сколько идут;
      установка SAM 2.1 через uv на Mac (сборка `sam-2` без расширения CUDA, antlr4 из исходников) и выделение
      предмета на MPS — время и память; место на диске под PyTorch.
  - M3.4 Живая проверка на Mac пользователя.
    Сделано (2026-12-06), Apple M1 Pro, 16 ГБ, macOS 27.2; скачивание — по слову пользователя («Всё, ≈34,7 ГБ», потом
    «можно, возобновляй» после паузы); с ночи — сам, по его слову «можешь сам продолжить все этапы без меня». Хаб —
    отдельный, как в M2.4 (свои папки во временной, порты 18765 и 18080); память мерилась каждые 5 с (след программы,
    как в «Мониторинге системы»). На столе пользователя в это время — около 10 ГБ других программ.
    - Сеть: ≈14 МБ/с. Запросы к API GitHub без входа — 60 в час на адрес: кончились (не хабом — он спрашивает GitHub
      только при установке, по разу на часть), части звука ответили «GitHub ответил 403 — слишком много запросов,
      попробуйте через час» — словами, ничего не сломав; через час встали.
    - Картинки (sd.cpp `master-1053` Metal): FLUX.2-klein-4B Q4_0 — проба 512² 39,9 с, 1024² 99,7 с, sd-server до
      5,55 ГБ (`_chip_fit` считал модель с частями 5,29 ГБ); Z-Image-Turbo Q4_K — проба 74,1 с, 1024² (8 шагов) 290,3 с,
      до 7,01 ГБ (считал 6,70). Обе — «помещается», как и сказано; при занятом столе VAE в конце уводит 1,7–1,8 ГБ в
      подкачку (свободно оставалось 0,4 ГБ) — картинка выходит, время то же. Это решение M3.1 (занятое столом не
      вычитается), не ошибка.
    - Видео, найдено и исправлено (тесты сначала падали):
      (1) Проба Wan2.2-TI2V-5B Turbo (480×288, 9 кадров) не вышла: «видео не готово и за 15 мин», модель отозвана. По
      журналу движка: текст — 5 с, 4 шага — 13,5 с, VAE — 905 с (4 куска по 226 с), всего 923 с; Metal в sd.cpp не
      умеет прямой conv3d («conv3d direct auto: MTL0 -> off»). VAE на процессоре (`--backend vae=cpu`; остальное
      auto-fit оставляет на графике) — 177 с, проба 194 с; без плиток — 184 с и 14,2 ГБ с подкачкой до 6 ГБ (плитки
      остаются); на 8 производительных ядрах (`-t 8`) — 149 с (не взято: выигрыш 16 %). Теперь видеомодель на сборке
      «metal» пишется с `--backend vae=cpu` (`model_install.MAC_VIDEO_VAE` в `flags_now`, если её флаги места частей не
      задают); проба через хаб — 168,2 с. Windows и картинки — как были.
      (2) После последнего шага sd-server до конца ролика не говорит ничего нового (проверено: шаги 1–4 за 17 с, потом
      154 с тишины), а хаб останавливает ролик через `VIDEO_STALL_S` (15 мин) без хода — настоящий ролик 2 с с VAE на
      процессоре стоял бы так ≈ 30–46 мин и останавливался всегда. Теперь у модели с VAE на процессоре
      (`installed()["vae_cpu"]`) после последнего шага остаётся только общий срок `VIDEO_TIMEOUT_S` (3 ч), окну идёт
      время (шаг — последний); до последнего шага и у моделей карты — как было.
      Ролик 2 с через хаб после исправлений: 832×480, 49 кадров, 24 к/с — 2077 с (34,6 мин: шаги ≈ 3 мин, остальное —
      VAE), sd-server до 11,6 ГБ, подкачка до 2,9 ГБ; проба — до 12,2 ГБ. «Десятки минут» в словах — верно.
    - ffmpeg Mac (Martin Riedl 9.1, arm64): поставился сам при первом MP4 (7 с вместе с переводом); анимированный WebP
      движка читает (49 кадров), пишет H.264 High; с музыкой (`from_frames`) — H.264 и AAC LC 48 кГц стерео.
    - Звук (audio.cpp v0.9.5 Metal): голос (Qwen3-TTS 1.7B) — 5,76 с речи за 18,8 с, до 3,65 ГБ; музыка (ACE-Step) —
      10 с за 22,3 с, до 7,2 ГБ; звук сцены (MOSS v2) — 5 с за 307,7 с, до 4,5 ГБ: графика занята на 100 % всё время, на
      процессоре — больше 10 мин (на карте Windows — 15–22 с), так что это скорость чипа, не ошибка. Слушатель (на
      процессоре, как задумано) — 0,6–0,7 с: музыка — Music 0,80, шаги по снегу — Walk, footsteps, голос — Speech 0,80.
    - «Улучшить ролик»: RIFE и Real-ESRGAN видят графику чипа через MoltenVK (`[0 Apple M1 Pro]`, fp16). 60 к/с — 8,0 с
      (122 кадра, 0,7 ГБ); вдвое больше — 362,6 с (1664×960, 1,4 ГБ). SAM 2.1 — установка через uv встала (PyTorch и
      библиотеки — 0,50 ГБ в кэше uv, с uv, Python и моделью — 1,48 ГБ, окно писало 1,49 ГБ; `TORCH_DISK` на Mac —
      0,55 ГиБ вместо оценки 1 ГиБ); «Только предмет» на MPS — 123,2 с, лиса выделена верно.
    - Наблюдение, не исправлено: SAM на MPS берёт до 17,5 ГБ следа и уводит в подкачку до 9,6 ГБ (на 16 ГБ — работает).
      Тензоры — 2,7 ГБ, растут «прочие выделения» драйвера от кадра к кадру; `torch.mps.empty_cache()` после кадра не
      помогает, потолок MPS (`PYTORCH_MPS_HIGH_WATERMARK_RATIO`) 0,5–1,0 — «MPS backend out of memory» (по умолчанию
      PyTorch пускает MPS до 1,7 предела Metal). Лечится только правкой SAM 2 или моделью меньше (новое скачивание) —
      решать пользователю.
- M4. Сборка, установка, обновление.
  - M4.1 Программа `AFO.app` (свой Python, Qt) и `.dmg`; `installer/build.py` — вторая платформа; `release.yml` —
    сборка и на `macos-26`.
    Сделано (2026-12-06, пользователь спал — по его слову «можешь сам продолжить все этапы без меня»; решения ниже —
    решение Claude 2026-12-06, пользователь спал, — ждут его слова):
    - Устройство `AFO.app`: `Contents/Resources` — то же, что папка программы Windows: `python/` (Python 3.14.7
      python-build-standalone 20260929 для arm64 — та сборка, которую ставит uv для тестов; `MAC_PYTHON`, sha256 из
      SHA256SUMS выпуска `44b4716f…dc79` совпал со скачанным), код `hub`, `app`, `common`, LICENSE, `afo.icns`;
      `Contents/MacOS` — запускатель `AFO` (`installer/mac_launcher.c`, clang, arm64) и ссылка `python` на
      `../Resources/python/bin/python3.14`. Проверено на макете: процесс, запущенный через ссылку, система считает
      программой `AFO.app` (`CFBundleGetMainBundle` — её путь и идентификатор: в Dock — её имя и значок, разрешения
      Mac — за ней), а Python находит свою папку (`sys.prefix` — `Resources/python`, `sys.executable` — ссылка). Код
      AFO Python находит по файлу `afo.pth` в site-packages (`../../../..`).
    - Запускатель: Python рядом с собой по пути в `Contents/MacOS`, `-m app` и свои аргументы, папка —
      `Contents/Resources` (папка ярлыка на Windows; без неё `-m app` из папки, где лежит чужой `app/`, взял бы его — так
      и было на макете из папки репозитория), тот же процесс (exec), аргумент `-psn_` старого Finder не передаётся.
      С M5.4д — без `exec`: Python работает внутри запускателя, через `libpython` (значок в строке меню).
    - Python урезан до того, что есть у встраиваемого Python Windows (`MAC_LEFT_OUT`): без других команд, заголовков C,
      Tcl/Tk и IDLE, pip и общей libpython (python3.14 содержит Python в себе; ни одна библиотека программы libpython
      не грузит — проверено `otool -L` по всем .so и .dylib).
    - Библиотеки — по `requirements-macos.lock`, только колёса; кроме watchdog (`MAC_FROM_SOURCE`): у 6.0.0 колёса до
      Python 3.13, его часть fsevents собирает clang — так её собрал pip и для `.venv` тестов.
    - Колёса Qt для Mac — универсальные (x86_64 и arm64, PySide6 — 580 МиБ): `thin` (`ditto --arch arm64`) оставляет
      половину arm64, подпись каждой части — её собственная. Программа — только для чипа Apple: Python и все движки
      Mac — arm64.
    - Плеер — как на Windows (48.12): из Addons остаются файлы плеера `MAC_PLAYER` (фреймворки Qt Multimedia, его модуль
      QML, бэкенд FFmpeg, библиотеки FFmpeg по именам, которыми они грузят друг друга; копии под длинными именами
      уходят); лицензия FFmpeg — своя (`installer/ffmpeg-license-macos.txt`: библиотеки Mac и `configure`, как их
      собрала Qt, — из самой `libavutil`).
    - Байт-код — `compileall --invalidation-mode unchecked-hash` всего `Contents/Resources`: Python не сверяет .pyc с
      исходником и ничего не пишет внутрь подписанной программы (файл, записанный после подписи, ломает её — тест).
      Шаблоны PySide6 для Android (`*.tmpl.py`) — не Python, не компилируются.
    - `Info.plist`: `CFBundleIdentifier` `local.afo.app` — как метка LaunchAgent (`local.afo.tray`, M1.5а): по нему Mac
      держит разрешения (M5), сменить потом — разрешения заново; `LSMinimumSystemVersion` 14.0 — колёса PySide6 6.12
      (тест берёт самый новый macOS из колёс программы); языки `ru`, `en` — диалоги Mac на языке системы; категория —
      инструменты разработчика.
    - Значок `.icns` — из того же логотипа (`brand.icns()`): PNG 16–512 и вдвое для Retina (логотип — 512, без 1024);
      `iconutil` Mac читает его обратно (тест).
    - Подпись ad-hoc (`codesign --force --deep --sign -`), проверка `codesign --verify --deep --strict` — после сборки и
      после проверки программы (окно и плеер ничего не записали внутрь). Подпись Apple — M4.3 (вопрос 1).
    - Образ `AFO-X.Y.Z.dmg` (UDZO): `AFO.app` и ссылка на /Applications; `hdiutil` на машинах GitHub иногда отвечает
      «Resource busy» — три попытки.
    - `release.yml`: работа `build-mac` на `macos-26` — Python uv, как в `tests.yml`, `requirements-macos.lock`, та же
      `python -m installer.build`; черновик выпуска получает `.dmg` и его `.sha256` рядом с установщиком Windows.
      Выпуск AFO для Mac — по-прежнему только по слову пользователя (черновик публикуется руками).
    - Найдено попутно: `autostart.copy_folder` у `AFO.app` называл копией `Contents/MacOS` — теперь сам `AFO.app`
      (окно говорит «запускается другая копия AFO» с её путём). Скрипты агента на Mac — с `-S`: Python программы
      держит в site-packages её библиотеки и код, скрипт их не видит (как копия Python скриптов Windows со своим
      `._pth`; `exit()` без `site` — как и на Windows).
    - Тесты (сначала упали): `test_installer` — Python Mac и его sha256, урезание Python, `Info.plist`, macOS из колёс,
      `.icns` и `iconutil`, запускатель (настоящий clang и запуск), подпись и файл, записанный после неё, `thin`
      (настоящий `ditto`, `lipo`, `codesign`), образ (настоящий `hdiutil`: смонтирован, программа и ссылка, подпись
      цела), плеер Mac (его список, лицензия, библиотеки, которые грузят его файлы, — `otool`), `release.yml`;
      `test_autostart` — копия `AFO.app`; `test_agent_tools` — скрипт в песочнице Mac не видит site-packages.
    - Сборка на этом Mac (Apple M1 Pro, macOS 27.2): `python -m installer.build` — `AFO.app` 397 МБ (Python с
      библиотеками — 369 МБ, из них PySide6 — 213 МБ вместо 592 МБ универсальных), `AFO-0.1.18.5.dmg` — 212 МБ;
      с загрузками в кэше — 34 с. Проверка программы: импорты, окно через запускатель (`--smoke`), плеер показал
      кадр, подпись после них цела. Запуск через `open` (как из Finder; `--args --smoke`, папки данных — отдельные):
      окно собрано на настоящей Cocoa, 0 предупреждений QML. `CFBundleGetMainBundle` в процессе программы —
      `AFO.app`, `local.afo.app`. `spctl` отказывает (ad-hoc, не Apple) — ожидаемо до M4.3. На macOS 27 `hdiutil
      create` пишет, что устарел (советует `diskutil image create`), но работает.
    - Найдено сборкой: у watchdog нет колеса для 3.14 на Mac (см. выше); compileall падал на шаблонах Android PySide6.
    - Сборка на машине GitHub — ручной запуск `release.yml` 2026-12-06 (слово пользователя «Да, запусти»; без метки —
      только сборка, выпуск пропущен): `build-mac` на `macos-26` — 2 мин 13 с, «imports: ok», окно собрано (0
      предупреждений QML), «player: ok», `AFO-0.1.18.5.dmg` — 214 МБ; установщик Windows — тоже собран. Скачанный
      образ: sha256 сошёлся с `.sha256` (`ceb75c16…8f22`), внутри `AFO.app` и ссылка на /Applications, подпись цела
      (`adhoc`, `local.afo.app`, arm64), 397 МБ; `release.take_out` (M4.2) вынул и проверил её за 8,3 с. Замечено:
      на машине GitHub (без экрана) проверка плеера при закрытии пишет `TypeError: Cannot read property 'videoSink'
      of null` — кадр уже получен, проверка прошла; `hdiutil attach` и `detach` на macOS 27 тоже пишут «устарел»
      (советуют `diskutil image`), но работают.
  - M4.2 Обновление на Mac: скачать `.dmg`, заменить программу целиком, перезапустить; `hub.release.latest` различает
    сборки Windows и Mac.
    Сделано (2026-12-06, пользователь спал — по его слову «можешь сам продолжить все этапы без меня»; решения ниже —
    решение Claude 2026-12-06, пользователь спал, — ждут его слова):
    - Файл выпуска — свой у каждой системы (`release.asset_name`): `AFO-Setup-X.Y.Z.exe` на Windows, `AFO-X.Y.Z.dmg`
      на Mac (как их называет `installer/build.py`); проверки целостности — те же (размер, sha256 GitHub и `.sha256`).
    - «Установленная программа» на Mac (`release.mac_app`, `program_folder`) — `AFO.app`, чей Python запущен: путь
      `sys.executable` — ссылка `Contents/MacOS/python` (не разрешённая: по ней Mac и считает процесс программой), и
      `Info.plist` рядом называет AFO (`BUNDLE_ID` `local.afo.app` — тот же, что в сборке, тест сверяет). Python
      рабочей копии, `.venv`, чужая программа с тем же устройством — не она: окно, как и на Windows, говорит про git.
    - Скачанный образ сразу открывается (`release.take_out`: `hdiutil attach -readonly -nobrowse` в свою папку рядом,
      не в Finder), `AFO.app` из него копируется (`ditto`) рядом как `AFO-X.Y.Z.app`, образ отключается; копия
      проверяется — это AFO (идентификатор), версия — та, что у выпуска, подпись цела (`codesign --verify --deep
      --strict`). Не такая — удаляется, ошибка словами с именем образа и найденным. Так при нажатии «Установить» уже
      всё проверено, и сценарий замены только переставляет папки.
    - Установка (`install()`): `/bin/sh` со своим сценарием (`MAC_UPDATE`, пишется в папку обновлений как `update.sh`)
      в своей сессии (`start_new_session`: хаб, который он остановит, его не уносит; агент входа без `KeepAlive` и с
      `AbandonProcessGroup` (M1.5а) — тоже). Сценарий: `<AFO.app>/Contents/MacOS/python -m hub stop --program` (хаб и
      остальные процессы Python программы — как установщик Windows), старая `AFO.app` — в сторону
      (`AFO-X.Y.Z.app.old` в папке обновлений), новая — на её место, старая удаляется; не встала — старая
      возвращается; AFO открывается снова (`/usr/bin/open`) в обоих случаях, строка «Error» в журнале — для хаба
      после (`after_update`, как на Windows). Заметка `pending.json` — та же.
    - `AFO.app` там, где этой учётной записи писать нельзя (папка или сама программа; /Applications у стандартной
      учётной записи, программа, запущенная прямо из образа или из «карантина» Mac): образ открывается в Finder,
      окно говорит словами перетащить `AFO.app` самому (409 с именем папки). Прав администратора AFO не просит.
    - `hub stop --program` (`let_go`) на Mac узнаёт `AFO.app` (по `mac_app`) и завершает процессы, чей файл —
      настоящий Python, на который ведёт ссылка (так их видит psutil); на Windows — по-прежнему по `._pth`.
    - Папка обновлений: новая загрузка оставляет только свой файл и свой недокачанный `.part` (с него загрузка
      продолжается — шаблон Windows `AFO-Setup-*.exe` прежний), остальное (старые образы, вынутые `AFO.app`,
      сценарий) уходит; после удачного обновления — всё.
    - Тесты (сначала упали): `test_release` — файл выпуска по системе, «установленная программа» на Mac (ссылка, не
      ссылка, чужой идентификатор, `.venv`), загрузка до `AFO.app`, вынутой и проверенной (настоящие `hdiutil`,
      `ditto`, `codesign`; образ чужой версии и чужой программы — отказ, ничего не остаётся, образ отключён),
      установка (команда, сценарий, своя сессия, заметка), сценарий на настоящем `/bin/sh` (удачная замена и
      неудачная — старая на месте, «Error» в журнале), папка без права записи, свой `.part` при новой загрузке,
      уборка после обновления; `test_installer` — `let_go` на `AFO.app`.
    - Проверено вживую на сборке M4.1 (папки данных отдельные, вместо `open` — запись): `take_out` из настоящего
      `AFO-0.1.18.5.dmg` — 9,5 с, чужая версия отклонена, образ отключён; сценарий над настоящей копией `AFO.app` с
      запущенным процессом её Python — процесс завершён, `AFO.app` заменена (≈3 с), подпись цела. Сборка M4.1 сама
      ещё не знала `let_go` для Mac (первый выпуск для Mac будет с ним).
    - Не проверено и проверяется только живым обновлением в /Applications: спросит ли macOS «Управление
      приложениями» (защита программ от изменения другими, macOS 13+) при замене `AFO.app` с подписью ad-hoc. Если
      спросит — это разрешение ставит пользователь; с подписью Apple (M4.3) программа одного разработчика меняет
      себя без вопроса.
  - M4.3 Подпись — по ответу на вопрос 1; README — раздел о Mac.
    Сделано (2026-12-06; ответ пользователя на вопрос 1 — «Пока ad-hoc», «Да начни»):
    - Подпись остаётся ad-hoc (`installer/build.py`, M4.1), подписи Apple Developer ID и заверения Apple нет; заметки
      черновика выпуска (`release.yml`) это уже говорят. Кода этап не меняет.
    - Что из этого следует, проверено на сборке: `spctl` отказывает (`rejected`), обозначенное требование подписи —
      `cdhash H"…"` (`codesign -dr -`): Mac узнаёт программу только по этой её сборке. Отсюда — первый запуск через
      «Конфиденциальность и безопасность» (один раз) и разрешения AFO (папки «Документы», «Рабочий стол»; в M5 —
      «Универсальный доступ» и «Запись экрана»), которые macOS спрашивает снова после каждого обновления. Обновление
      самой AFO (M4.2) карантина не получает (его качает хаб, не браузер) — второго окна Gatekeeper после него быть не
      должно.
    - README на обоих языках: «Установка» — образ `AFO-<версия>.dmg` в тех выпусках, где он есть, чип Apple и macOS 14
      (как `MIN_MACOS`), перетащить в «Программы», первый запуск, папка данных `~/Library/Application Support/AFO`,
      удаление; обновление на Mac (замена целиком, папка без права записи, разрешения снова); «Структура» —
      `installer/` для Mac; «Разработка» — окружение Mac на Python uv (почему не python.org — как в `tests.yml`),
      `requirements-macos.lock`, `xcode-select --install`, сборка `.dmg`; ключи — в Связке ключей; «Подпись кода» —
      `AFO.app` только ad-hoc, SignPath — только Windows; «Лицензия» — где тексты лицензий внутри `AFO.app`.
    - Тест (сначала упал): `test_installer.test_the_readmes_say_how_a_mac_takes_afo` — README сверяются со сборкой
      (`MIN_MACOS`, `APP`), путями данных и окружением Mac.
    - Видно только при живой проверке (в «Выпусках» — пункт перед выпуском с `.dmg`): окно первого запуска у образа,
      скачанного браузером (README описывает путь «Конфиденциальность и безопасность»; если macOS скажет
      «повреждено» — путь другой, README правится), и спросит ли macOS «Управление приложениями» при обновлении в
      /Applications (M4.2).
- M5. Агент за компьютером на Mac (после M4: разрешения Mac держатся за программой).
  - M5.1 Под правилами `hub/computer.py` — слой «окна и ввод» с двумя сторонами, Windows и Mac; правила и их тесты
    (`tests/test_computer_rules.py`) — общие.
    Сделано (2026-12-06; аудит M5 — ответ пользователя «Да, начни аудит», на вопрос о разрешениях — «Дам
    разрешения»: «Универсальный доступ» и «Запись экрана» приложению Claude на время M5.2, снять после M5):
    - Слой — имена, которые зовут правила: окна (`top_windows`, `window_under`, `window_rect`, `visible_rect`,
      `bring_to_front`, `foreground`), ввод (`click_at`, `type_text`, `press`, `wheel`, `_send`), снимок
      (`snapshot`), ввод человека (`last_input_ms`), дерево элементов (`Uia`), ссылки (`link_handler`), клавиши
      (`VK`, `KEY_NAMES`, `BLOCKED_*`, `key_names`, `parse_keys`, `enter_only`, `enter_or_space`, `SELECT_ALL`).
      Сторона Windows осталась в `hub/computer.py` строка в строку (её живой тест `tests/test_computer.py` здесь не
      запустить, перенос мог бы сломать её незаметно); единственная правка — «выделить всё» перед вводом названо
      (`SELECT_ALL` = `ctrl+a`, как было). На Mac (`sys.platform == "darwin"`) `hub/computer.py` в конце берёт эти
      имена из `hub/computer_mac.py`; правила выше — как есть.
    - Найдено аудитом: на Mac агенту уже предлагались `screen_*` и `open_program`, а ответ был «the window changed or
      closed (AttributeError)» — функций Win32 на Mac нет, модели говорилось, что окно закрылось. Теперь сторона Mac
      отвечает словами: без «Универсального доступа» (`AXIsProcessTrusted`, без системного вопроса) — какое разрешение
      и где его дать (`NO_ACCESSIBILITY`); с ним — что управлять окнами на Mac эта AFO ещё не умеет (до M5.2).
    - Клавиши Mac (`kVK_*` — место клавиши, при любой раскладке): Cmd — модификатор самой программы (Cmd+S, Cmd+Q —
      как Alt+F4 на Windows); клавиша Windows, Meta, Super — это Cmd, Alt — Option; Delete — прямое удаление (как на
      Windows), Backspace — «delete» Mac; Insert на Mac нет. Запрещено (то, что уводит из программы): Cmd+Tab,
      Cmd+Space, Cmd+Option+Esc, Ctrl+стрелки (Mission Control, рабочие столы), Ctrl+Cmd+Q, Cmd+Shift+Q — по смыслу,
      как на Windows (любое написание, любой порядок, что бы ни держалось ещё). Enter, который отправляет, — и с Cmd
      (чаты Mac шлют по Cmd+Enter). «Выделить всё» — Cmd+A.
    - Ввод человека на Mac — `CGEventSourceSecondsSinceLastEventType` (Quartz, без разрешений): «человек первый» (D41)
      работает так же.
    - Тесты (сначала упали): `test_computer_rules` идёт на Windows и на Mac (правила — на подставном слое; клавиши
      Windows и «окно под точкой» Windows — только Windows), `test_a_macs_keys_that_leave_the_program_are_refused_
      however_they_are_written`; `tests/test_computer_mac.py` — настоящий Mac: инструменты агента отвечают словами о
      разрешении, а не `AttributeError` (по настоящему `AXIsProcessTrusted`), ввод человека Quartz сходится с
      `HIDIdleTime` из `ioreg` (на Mac GitHub — нет, поправлено в M5.2а).
    - Замечено при прогоне: четыре теста `test_together` (`unload`/`continue`, проба и подбор ждут, пока карта
      «затихнет») падают на этом Mac и без правок M5.1 (проверено с отложенными правками): графика чипа в это время
      занята другой работой Mac на 18 % («Device Utilization %» в `ioreg`), а затихшей карта считается ниже 15 %
      (`gpu_card.BUSY_PCT`) — это настоящая нагрузка, не ошибка; в прогоне M4.2 и в CI они прошли. Остальной pytest
      (без `tests/test_computer.py`) — прошёл.
  - M5.2 Сторона Mac: окна, дерево элементов, ввод, снимки, запретные клавиши Mac, своё сочетание «стоп»; программы —
    `/Applications` по Info.plist.
    - M5.2а Окна и дерево элементов — то, что видно с одним «Универсальным доступом», без ввода. Сделано
      (2026-12-06; разрешение дано приложению Claude — ответ пользователя «Включил»):
      - Названия разрешения — из самой macOS. В macOS 27 «Универсальный доступ» в «Конфиденциальность и
        безопасность» переименован: «Управление устройством и доступ к данным» (Device Control and Data Access);
        подсказка M5.1 вела пользователя к пункту, которого его Mac не показывает (пользователь: «нет такого
        настройки»). Теперь `no_accessibility()`/`settings_place()` берут имена из таблиц самой панели
        (`SecurityPrivacyExtension.appex`: `InfoPlist.loctable` — имя панели, `Localizable.loctable` — ключ
        `ACCESSIBILITY`; там же `SCREEN_CAPTURE_HEADER` для «Записи экрана»): по-английски и, когда язык Mac другой
        (`CFLocaleCopyPreferredLanguages`), — как на его Mac («Конфиденциальность и безопасность → Управление
        устройством и доступ к данным»). Старая macOS — её же слово («Accessibility»).
      - Без pyobjc: Core Foundation и Accessibility API через ctypes (`_cf()`, `_ax()`, `_py()` — значения CF в
        Python; объект CF держит `_Ref` и отпускает `CFRelease`, когда Python его забыл; атрибуты элемента — одним
        вызовом `AXUIElementCopyMultipleAttributeValues`). Программа, что зависла, отвечает не дольше 2 с
        (`AXUIElementSetMessagingTimeout`).
      - Окна (`top_windows`): номер окна, процесс, уровень и место — список оконного сервера (`CGWindowListCopy
        WindowInfo`, без разрешений; заголовков он без «Записи экрана» не даёт — 1 из 9 окон), заголовок и
        «свёрнуто» — Accessibility API (`AXWindows` программы); номер окна элемента — `_AXUIElementGetWindow`
        (закрытый вызов, им пользуются все оконные менеджеры Mac: открытого, что связал бы два списка, нет). Как на
        Windows: окна с заголовком, переднее первым, свёрнутые — после; окна других рабочих столов (Spaces) и
        скрытых программ — нет (человек их не видит, как «cloaked» Windows). `exe` — файл процесса (psutil), `aumid`
        — bundle id программы (из Info.plist её `.app`) — каталог программ (M5.2) узнаёт окна по нему. Место — в
        точках от левого верхнего угла главного экрана, в тех же точках — элементы и события. Окно, которого уже
        нет, — `not done: that window is closed now`; свёрнутое — только в полном списке оконного сервера.
      - Окно под точкой (`window_under`) — у Accessibility API (`AXUIElementCopyElementAtPosition`), не по списку
        окон: в macOS 27 у `screencaptureui` над всем экраном прозрачное окно уровня 24, сквозь которое клики идут,
        а список ставит его поверх всего — проверка клика отказывала бы всегда. Меню, строка меню, Dock — номер 0
        (не окно программы); вне экранов — None.
      - Дерево (`Uia`, свой поток, как UI Automation на Windows): роли Mac — словами UI Automation (`ROLES`,
        `SUBROLES`: `AXTextField` — edit, `AXStaticText` — text, `AXRow` — listitem…), один текст дерева на обе
        системы; кнопки заголовка окна, полосы прокрутки, разделители, `AXColumn` и строка заголовка — шум
        (`SKIPPED`); имя — `AXTitle`, иначе `AXDescription`, у надписи — её `AXValue`; строка списка без имени —
        по своим ячейкам (как пункт списка UI Automation), ячейки под ней не повторяются. Вне окна или прокручено
        из вида — счёт, не строки (как на Windows); фокус — элемент программы с фокусом, если он в этом окне.
      - Поле пароля: роль или подроль `AXSecureTextField` (AppKit, браузеры) или описание роли — у Qt поле пароля —
        `AXTextField` без подроли, «secure text field»; описания берутся из таблицы самой macOS на всех её языках
        (`HIServices.framework/.../RoleDescriptions.loctable`: «защищенное текстовое поле»…). Его текст не читается
        и не хранится.
      - Действия (`act`, `focus_into`), ввод, снимки, «на передний план» — ещё нет (M5.2б): с разрешением — «not
        done: this AFO does not control windows on a Mac yet».
      - Тесты (сначала упали): `tests/test_computer_mac.py` — своё тестовое окно процессом (`tests/fake_app_window.py`;
        на Mac оно — вспомогательная программа без Dock, показано без фокуса: `QT_MAC_DISABLE_FOREGROUND_APPLICATION_
        TRANSFORM`, `setActivationPolicy:` 1, `WA_ShowWithoutActivating` — человек, работая, не теряет клавиатуру;
        проверено `lsappinfo front`): окно в списке с заголовком, процессом, файлом, местом; окно под точкой; дерево —
        поля, пароль как пароль без текста, флажок, кнопки, чаты, история за прокруткой — счётом; что под точкой;
        часть дерева; имена разрешения — по таблицам самой macOS и языку из `defaults read -g AppleLanguages`. Тесты с
        разрешением на Mac без него (CI) пропускаются. Ввод человека: CI M5.1 упал — счёт Quartz и `HIDIdleTime` на
        Mac GitHub разошлись на 7,5 с (`HIDIdleTime` сбрасывает и заявление «пользователь здесь»); теперь проверяется,
        что оба идут как часы, шаг в шаг.
      - Найдено: Chrome на Mac показывает дерево страницы (8 групп) только тому, кто его попросил
        (`AXManualAccessibility` у программы) — M5.3 «Edge/Chrome на Mac».
    - M5.2б Действия элементов — их собственные, без мыши и клавиш, программа не выходит на передний план (как
      шаблоны UI Automation на Windows; `Uia.act`, `Uia.focus_into`). Сделано (2026-12-06):
      - click — `AXPress`, `AXPick`, `AXConfirm`, иначе выбрать (`AXSelected`); type — `AXValue`, если поле даёт его
        менять (`AXUIElementIsAttributeSettable`), фокус туда же, и «typed» только когда поле текст оставило (иначе
        — настоящие клавиши, как на Windows); toggle — флажок и переключатель `AXPress`, потом его `AXValue`;
        select — `AXSelected`, `AXPick`; expand/collapse — `AXDisclosing` (строка дерева), `AXExpanded`; scroll —
        страницами самой области (`AXScrollDownByPage`…), иначе место её полосы (`AXValue` 0…1, шаг 0,1); focus_into
        — `AXFocused`, «да» — только когда фокус программы теперь в нём. Чего элемент не умеет — '' (слой выше
        берёт настоящий ввод или говорит, что нельзя).
      - Найдено на своём тестовом окне (Qt 6.12): строка списка Qt не выбирается ничем Accessibility API — у строки
        только `AXRaise`, ячейка принимает `AXPress` и ничего не выбирает, а выбранное список не сообщает
        (`AXSelectedChildren` пуст). Поэтому строка через ячейку считается выбранной, только если строка или ячейка
        говорит `AXSelected` = да; иначе '' — клик по строке пойдёт настоящим вводом, а не ложным «selected». Фокус
        Qt даёт полю только в окне на переднем плане: в программе позади `focus_into` честно отвечает «нет» (слой
        выше зовёт его после «на передний план» — с настоящим вводом).
      - Тест (сначала упал): `test_a_macs_elements_act_by_their_own_actions_not_the_persons_mouse` — имя введено,
        «Запомнить» включён, «Сохранить» нажат: тестовое окно записало `save name=Бехруз remember=True`; строка
        чата — '' (выше); у кнопки нет выбора, у надписи — текста; ничего лишнего не нажато; программа человека
        всё время впереди (`lsappinfo front`). Тестовое окно на Mac — «поверх всех» (`WindowStaysOnTopHint`):
        человек работает в своей программе, а клик в окно (и «окно под точкой») попадает в него; в список окон
        берутся и такие — уровни ниже Dock (`kCGDockWindowLevel` 20), как окна «поверх всех» на Windows.
        Прокрутка и раскрытие на настоящем окне не проверены (в Qt-окне их через Accessibility API нет) — в живой
        проверке (M5.4).
    - M5.2в Программы Mac для агента — каталог, запуск, ссылки (`hub/programs_mac.py`). Сделано (2026-12-06):
      - Программа Mac — её пакет `.app`: в `/Applications`, `/System/Applications`, `~/Applications` и на одну
        папку глубже (Utilities, папка производителя), и Finder. Ключ — bundle id (`aumid:<id>`, как Store-программы
        Windows: окна узнаются по нему — `hub/computer_mac.py` даёт окну bundle id его программы), `exe` — её
        исполняемый файл, папка — сам `.app`, версия — `CFBundleShortVersionString`, издатель — из строки
        копирайта (`publisher_of`: «Copyright © 2026 Apple Inc. All rights reserved.» → «Apple Inc.»; нет строки —
        пусто) на любом её языке: издатель кончается вместе со своим предложением (точка не сокращения «Inc.»),
        слово «копирайт» своего языка перед © пропускается, знаки направления арабской строки снимаются — у
        «Системных настроек» во всех 264 вариантах строки один издатель. Знал только английский и русский конец
        строки — на macOS 26 в GitHub издатель «Системных настроек» вышел пустым. Имя — как его показывает Mac пользователя: слова самого пакета на его языке
        (`CFLocaleCopyPreferredLanguages`): у программ Apple — `InfoPlist.loctable` (сначала вариант `ru~mac`, у
        «Системных настроек» есть и вариант iPhone), у прочих — `<язык>.lproj/InfoPlist.strings` (UTF-16 или UTF-8,
        старый текстовый вид или plist); нет — `CFBundleDisplayName`, `CFBundleName`, имя папки.
        `LSCopyDisplayNameForURL` не подошёл: процессу без пакета (python хаба) он даёт английское «Safari.app».
      - Не программа, которую запускает человек: только фоновая (`LSBackgroundOnly`), без исполняемого файла; AFO
        сама (`local.afo.app`) — никогда. Окно программы, которой нет в папках (запущена из «Загрузок»), —
        предлагается как её `.app` (вид `window`); окно голого исполняемого файла (python — и окно самой AFO,
        java, утилита) — не программа (как HOSTS Windows).
      - Слежение: каталог смотрит в папки программ Mac (на Windows — папки меню «Пуск»): новый, убранный или
        переименованный `.app` — взгляд через несколько секунд. FSEvents называет новый пакет только при слежении
        вглубь (без него — лишь «папка изменилась»), файлы внутри пакетов отсекаются по `.app`.
      - Запуск (`start_file` — имя слоя; на Windows — `os.startfile`, как было): на Mac `.app` открывается, как его
        открывает Finder (`open`), а не исполняемый файл вручную; голый исполняемый файл не запускается; ссылка —
        `open` (её программа проверена раньше). Программа ссылки (`link_handler`) — та, что Mac даёт схеме
        (`LSCopyDefaultApplicationURLForURL`), её исполняемый файл — тот же, что у процесса её окон.
      - Вручную (API `POST /v1/programs`): на Mac — `.app`, программа узнаётся по исполняемому файлу, имя — как у
        найденных; `.exe` принимается, как было. Окно AFO с выбором файла (фильтр `.exe`) — в M5.3.
      - Тесты (сначала упали): `tests/test_programs_mac.py` — настоящий взгляд (Калькулятор с bundle id,
        исполняемым файлом, именем из своей таблицы на языке пользователя; «Системные настройки» — «Apple Inc.»;
        Finder; без повторов; AFO нет), свои пакеты `.app` во временной папке (имя из `.lproj` в UTF-16 и из
        `loctable` с `ru~mac`, издатель, версия; фоновый и пустой — не программы), окна пропущенной программы и
        python, программа `mailto` (сверено с `CFBundleURLTypes` её пакета), запуск своего фонового пакета через
        `open` (он записал, что запущен; фокус ни у кого не берёт) и отказ голому файлу, слежение за своей папкой
        (настоящий FSEvents), `.app` вручную через API. `test_the_agent_sees_an_allowed_programs_window_on_a_mac`
        — весь путь через инструменты агента: окно не видно, пока программа не разрешена; разрешена — в
        `screen_windows` и `screen_look` (пароль — поле пароля, без текста). `test_autonomous` подменял
        `os.startfile` — теперь имя слоя `start_file` (так и на Windows; `tests/test_computer.py` подменяет
        `os.startfile`, а `start_file` Windows зовёт его — тоже работает).
    - M5.2г Снимок окна и настоящий ввод на Mac (`hub/computer_mac.py`). Сделано (2026-12-06), кроме проверки
      настоящего ввода — по слову пользователя:
      - Снимок (после действия и для модели со зрением): `screencapture` самого Mac — одно окно по номеру, даже
        под другими (`-l<номер>`), без тени и звука (`-o -x`), PNG; больше `SNAPSHOT_MAX_SIDE` по длинной стороне —
        уменьшается (`sips -Z`: у экрана Retina две точки на пункт — картинка уменьшается, а не обрезается, как на
        Windows). Нужна «Запись экрана» (macOS 27: «Запись экрана и системного звука»): есть ли она — спрашивается
        без вопроса Mac (`CGPreflightScreenCaptureAccess`; `CGRequestScreenCaptureAccess` не зовётся — он
        показывает окно Mac); нет — отказ словами (`no_screen_recording`) с её именем, как на этом Mac
        (`SCREEN_CAPTURE_HEADER` таблиц панели), действие при этом сделано — без снимка.
      - Окно спереди (`foreground`): программа спереди — системный фокус Accessibility API; пока спереди Chrome с
        выключенным деревом страницы, системный вопрос остаётся без ответа (`kAXErrorCannotComplete`), тогда —
        программа с `AXFrontmost` (окна сверху вниз: обычно первая же). Её окно в фокусе — его номер.
      - Окно вперёд (`bring_to_front`): свёрнутое разворачивается, программа делается передней (`AXFrontmost`), окно
        — главным (`AXMain`) и поднимается (`AXRaise`); ждёт до секунды, что оно спереди. Отказ — «the Mac did not
        let the window come in front» (на Windows — «Windows …», как было).
      - Настоящий ввод — события Quartz в поток ввода (`CGEventPost`, `kCGHIDEventTap`), только в окно спереди
        (правило слоя): клавиши (`press`) — коды клавиш Mac с флагами зажатых модификаторов (⌘ ⇧ ⌥ ⌃), отпускаются
        в обратном порядке; текст (`type_text`) — сами символы Юникода (`CGEventKeyboardSetUnicodeString`, по 20
        единиц UTF-16), при любой раскладке; клик (`click_at`) — перемещение, нажатие, отпускание в точке (пункты
        от левого верхнего угла главного экрана — как места окон); колесо (`wheel`) — событие на каждый шаг, по
        три строки, как шлёт мышь (`CGEventCreateScrollWheelEvent2`, не вариадическая — её вызов из ctypes на arm64
        ненадёжен; значения колеса у Quartz — около -10..10, большие могут ни к чему не привести).
        `_send` (SendInput Windows) на Mac не нужен.
      - Экран заблокирован (человека нет; `CGSSessionScreenIsLocked` сессии Mac) — настоящего ввода нет совсем:
        клавиши, текст, клик, колесо и окно вперёд отказывают словами (`LOCKED`) до первого события — иначе текст
        агента ушёл бы в поле пароля экрана блокировки. Окон агент тогда и не видит: Accessibility API их не даёт.
      - Тесты (сначала упали): снимок своего тестового окна или отказ словами с именем разрешения этого Mac
        (без «Записи экрана» — отказ; PNG, сторона не больше предела, форма окна); окно спереди читается без
        касаний; на заблокированном экране — каждый ввод отказ словами (проверено на настоящем заблокированном
        Mac). `test_a_macs_real_input_goes_into_the_window_in_front` двигает мышь человека и берёт клавиатуру —
        только с `AFO_MAC_REAL_INPUT=1`, по слову пользователя (секунд 30): окно вперёд, клик, текст, клавиши,
        колесо. Пройден на Mac пользователя 2026-12-06 (по его слову): окно вперёд и спереди, клик в «Имя», русский
        текст, ⌘A, «Сохранить», фокус в поле пароля узнан, колесо — строки истории вниз на 5 шагов и обратно.
      - Qt на Mac «сплющивает» область прокрутки (`QScrollArea`): её самой в дереве Accessibility нет, её строки —
        прямо в окне, со своими настоящими местами; ушедшие из её видимой части строки, пока они в пределах окна,
        в дереве остаются — обрезать их не по чему. Действия над элементом идут через Accessibility API и от этого
        не зависят; клик по точке судится по тому, что под ней на самом деле (`at_point`). У программ Mac
        (`NSScrollView`) область прокрутки в дереве есть, и обрезка по ней работает — проверить на живой программе в
        M5.4.
  - M5.3 Окно AFO просит «Универсальный доступ» и «Запись экрана» словами и ведёт в настройки Mac; страницы — Edge или
    Chrome на Mac. Клавиша остановки на Mac — ⌃⌥⌘. (ответ пользователя 2026-12-06: «Да, ⌃⌥⌘.»); разрешение — по кнопке
    системный запрос macOS, затем панель настроек (ответ 2026-12-06: «Да, делай запрос и открывай настройки»).
    - M5.3а Рамка агента и «Стоп» на Mac (`app/ui/computer_view_mac.py`, ветки в `app/ui/computer_view.py`).
      Сделано (2026-12-06), кроме проверки клавиши настоящим нажатием — по слову пользователя:
      - Место окна — из списка окон Mac (`hub.computer_mac._listed`, одно окно по номеру; новое поле `onscreen` —
        `kCGWindowIsOnscreen`), в пунктах: Qt на Mac считает в пунктах тоже — ничего не делится на масштаб
        (`logical_rect(..., points=True)`; на Windows — пиксели, как было). Свёрнуто, на другом рабочем столе, закрыто
        — места нет, рамки нет; полоска и «Стоп» остаются.
      - Окна рамки и полоски — Tool в Qt, на Mac это панели, а панель прячется, как только её программа не впереди;
        пока агент действует, впереди всегда другая программа. Проверено: без поправки Mac прятал бы обе
        (`hidesOnDeactivate` — да). Теперь — переключатель самой Qt `_q_macAlwaysShowToolWindow` (до первого показа)
        и при каждом показе слово окну AppKit: не прятаться; на всех рабочих столах и рядом с программой во весь экран
        (`CanJoinAllSpaces`, `FullScreenAuxiliary`; `MoveToActiveSpace`, который ставит Qt, с ними несовместим —
        снимается). `keep_frame_shown` — после загрузки окна AFO; на Windows — ничего.
      - Рамка пропускает клики (`ignoresMouseEvents`): «окно под точкой» — само окно, не рамка над ним; полоска —
        своё окно AFO (её «Стоп» нажимает человек). Показ рамки переднюю программу не меняет.
      - Клавиша остановки ⌃⌥⌘. — горячая клавиша самой macOS (Carbon `RegisterEventHotKey`, обработчик на
        `GetEventDispatcherTarget`): без разрешений (Универсальный доступ и «Мониторинг ввода» — чтобы видеть все
        клавиши; здесь одна клавиша отдана AFO), до программы впереди клавиша не доходит. Включена только пока агент
        действует, как на Windows; занята другой программой — в журнал, «Стоп» — на полоске и в меню строки меню. У
        каждой клавиши свой номер: обработчик старого окна чужую пропускает; при закрытии окна — отдаётся.
      - Тесты (сначала упали): `tests/test_ui.py::test_the_agent_at_the_desktop_frame_and_stop` — пункты не делятся;
        на Mac — ⌃⌥⌘. на полоске, переключатель Qt у обоих окон, клавиша включена ровно пока агент действует;
        `tests/test_computer_view_mac.py` — настоящая `ComputerFrame.qml` в своём процессе (`tests/fake_agent_frame.py`)
        вокруг тестового окна на экране Mac: место по окну, слово AppKit (не прятаться, все рабочие столы, клики
        насквозь у рамки и не у полоски), клавиша включена, передняя программа та же, окно под точкой — окно, под
        полоской — полоска; свёрнутое окно — рамки нет, полоска есть; экран заблокирован — пропуск (окон Mac тогда не
        даёт). Нажатие ⌃⌥⌘. настоящими клавишами — `test_the_stop_key_stops_the_agent_from_any_program`, только с
        `AFO_MAC_REAL_INPUT=1`.
      - Найдено попутно: список окон Mac с «только на экране» и номером окна это окно не даёт (даёт окна, кроме
        него) — одно окно спрашивается своим вариантом (`ONE_WINDOW`).
    - M5.3б Разрешения Mac в окне AFO. Сделано (2026-12-06):
      - Хаб: `GET /v1/computer/access` — на Mac `{needed: true, permissions}`: «Универсальный доступ» и «Запись
        экрана» словами самого Mac на языке пользователя (таблицы панели «Конфиденциальность и безопасность», как в
        отказах агенту; нет слова на этом языке — английское), где они, дано ли (без вопроса Mac), и что «Запись
        экрана» начинает работать только после нового запуска; на Windows — `{needed: false, permissions: []}`.
        `POST /v1/computer/access/{kind}` — только по нажатию человека: вопрос самого macOS (он же ставит AFO в
        список этой настройки: `AXIsProcessTrustedWithOptions` с подсказкой, `CGRequestScreenCaptureAccess`), затем
        «Системные настройки» на этой настройке (`x-apple.systempreferences:…?Privacy_Accessibility` /
        `Privacy_ScreenCapture` через `open`); другое имя и Windows — 404. Ответы и отказы окно не трогает: на
        системные окна macOS AFO не отвечает.
      - Окно: лист «Программы для агента» на Mac начинается блоком разрешений — у каждого «разрешено» или «не
        разрешено» и «Разрешить»; у «Записи экрана» — что она заработает после нового запуска AFO («Выход» в строке
        меню: хаб работает и при закрытом окне, D2). Читается при открытии листа и когда AFO снова впереди (человек
        вернулся из настроек). На Mac — «Добавить .app…» (папка «Программы», фильтр `*.app`; хаб принимает .app с
        M5.2в) и свой текст о том, где хаб ищет программы; на Windows лист прежний.
      - Тесты (сначала упали): `tests/test_computer_mac.py::test_the_window_is_told_the_macs_permissions_in_the_macs_own_words`
        — имена из таблиц самого Mac на его языке, нажатие идёт в `ask_access`, чужое имя — 404, адреса панелей;
        `tests/test_computer_rules.py::test_the_window_asks_the_hub_what_the_desktop_needs_only_on_a_mac` — без ключа
        окна — отказ, на Windows — ничего не нужно и 404; `tests/test_ui.py` — вид «Программы» и лист: блок только по
        ответу хаба, «Разрешить» только у не данного, после нажатия ответ читается снова, отказ хаба — в окне.
      - Адреса панелей на macOS 27 и то, что вопрос macOS виден человеку, — на живой проверке M5.4.
    - M5.3в Страницы на Mac: `page_snapshot` и `page_check` (`hub/snapshot.py`, `hub/pagecheck.py`). Сделано
      (2026-12-06):
      - Своего Edge у Mac нет: `snapshot.edge()` на Mac берёт Microsoft Edge из папки программ (`/Applications`,
        `~/Applications`), иначе Google Chrome — программу внутри .app (`…/Contents/MacOS/…`). Тот же запуск без
        окна, тот же пустой профиль во временной папке, интернет и порты AFO так же отрезаны; на Mac ещё
        `--use-mock-keychain` (`QUIET`): иначе Chrome при запуске спрашивает Связку ключей о ключе своих паролей — окно
        самого Mac. Процессы снимка на Mac — `Microsoft Edge*` / `Google Chrome*` (помощники: Renderer, GPU) с папкой
        профиля в командной строке; свой Chrome человека не трогается.
      - Модели — имя того браузера, что рисует (`snapshot.who`: «Chrome did not start», «Chrome's DevTools», …; на
        Windows — «Edge», как было); нет ни одного — «neither Microsoft Edge nor Google Chrome is found on this Mac»
        (`snapshot.missing`); описание `page_check` на Mac — «Edge or Chrome without a window».
      - Найдено тестами на Mac: `page_file` срезал ведущий `/` — на Mac полный путь к файлу проекта не находился, а
        путь вне проекта получал «no such file» вместо «leaves the project». Теперь путь читается, как его читают
        инструменты хаба (M1.4б: на Mac от `/` — полный); на Windows — как было. Сервер файлов страницы на Mac
        `//Users/...` ищет внутри папки (там такого нет — 404, с диска ничего).
      - Тесты: `tests/test_pagecheck.py::test_the_browser_of_the_page_tools_is_edge_and_on_a_mac_else_chrome` (сначала
        упал) — Edge, иначе Chrome в папке программ, имя для модели, текст «нет браузера», `--use-mock-keychain`;
        `tests/test_snapshot.py` и `tests/test_pagecheck.py` целиком теперь идут и на Mac (раньше пропускались — Edge
        не находился) — на этом Mac настоящим Google Chrome без окна: 14 прошли, процессов и профилей не осталось.
        Короткие имена 8.3 и `/C:/…` — только Windows.
      - Дерево страниц Chrome и программ на Electron для агента (`AXManualAccessibility`, найдено в M5.2а) —
        M5.3г: проверка на настоящем окне Chrome — только по слову пользователя.
    - M5.3г Дерево страниц Chrome, Edge и программ на Electron (`hub/computer_mac.py`: `_ask_tree`). Код и тест —
      2026-12-06; тест на настоящем окне Chrome — по слову пользователя:
      - Взгляд агента в окно (`Uia._window`: элементы, что под точкой, действия) спрашивает программу о дереве один
        раз за жизнь процесса: `AXManualAccessibility` = да. Chromium и Electron его берут и строят дерево страницы
        (0,5 с на первый раз — `TREE_S`), остальные такого свойства не знают и отказывают — ничего не меняется. Не при
        списке окон: включённое дерево стоит программе, его просят только у той, в чьё окно смотрят. Процесс
        запоминается по номеру и времени запуска — новый процесс с тем же номером спрашивается снова.
      - Тест `tests/test_computer_mac.py::test_the_agent_sees_a_chrome_page_as_its_tree` — настоящий Chrome со своим
        пустым профилем и страницей этого компьютера; окно Chrome выходит вперёд, поэтому только с
        `AFO_MAC_REAL_INPUT=1`: поле «Город» и кнопка «Найти билет» во взгляде агента, программа спрошена один раз.
        Экран заблокирован — пропуск, как у рамки (окон программ Mac тогда не показывает: первый запуск по слову
        пользователя 2026-12-06 пришёлся на заблокированный экран и не дождался окна).
  - M5.4 Живая проверка на Mac пользователя — только по его слову (`tests/test_computer.py` управляет настоящими окнами).
    Аудит — 2026-12-07 (слово пользователя «Установил нет явных проблем все работает — начинай M5.4»: AFO из `.dmg`
    этой ветки, коммит 113786d, стоит в /Applications); часть А — «Сейчас», три теста после правок — «Да, запускай».
    - Часть А — Claude, слоем хаба из репозитория (разрешения — у приложения Claude), только на своём: временные папки,
      свой документ TextEdit (TextEdit до того не был открыт), Chrome со своим пустым профилем; окно Claude и папки
      пользователя не открывались.
      - ⌃⌥⌘. настоящим нажатием (`test_the_stop_key_stops_the_agent_from_any_program`, M5.3а) — прошёл.
      - Chrome (настоящее окно, страница этого компьютера): окно найдено, страницы во взгляде нет — только панель
        инструментов. Этот Chrome на macOS 27.2 `AXManualAccessibility` не берёт (ошибка, дерево страницы не строится),
        `AXEnhancedUserInterface` — берёт: отвечает ошибкой, но значение читается обратно, и дерево страницы готово
        через 2,0 с (два замера), а взгляд ждал 0,5 с вслепую.
      - Finder, вид «Список» (NSOutlineView в NSScrollView), папка на 83 строки: обрезка по области прокрутки
        работает (во взгляде — 18 строк на виду, остальные — счётом), раскрытие папки (`AXDisclosing` строки) —
        работает. Найдено: строки без имён — имя в полях ячеек (AXRow → AXCell → AXTextField / AXStaticText, у папки
        в ячейке ещё треугольник), агент видел пять строк с пустыми именами на файл; прокрутку страницами Finder
        предлагает и отвечает ошибкой (-25205), но прокручивает — позже, с анимацией, и полоса прокрутки, поставленная
        следом, этим откатывалась; «collapse» отвечал «collapseed».
      - Окно на весь экран (TextEdit, `AXFullScreen`): у него свой рабочий стол Mac; окон оставленного стола на этом
        экране нет — в списке их нет, как окон другого виртуального стола Windows. Окно из прошлого взгляда, что там,
        получало «that window is closed now» — неправда: Accessibility API элемента такого окна не даёт.
    - Исправлено (`hub/computer_mac.py`):
      - `_chromium(pid)` — программа на Chromium узнаётся по своим процессам `--type=renderer` (Chrome, Edge, Brave,
        программы на Electron); `_ask_tree` спрашивает только её — остальные программы больше не трогаются (до того
        `AXManualAccessibility` ставился каждой, в чьё окно смотрит агент; они отказывали). Сначала
        `AXManualAccessibility` (Electron), отказ — `AXEnhancedUserInterface` (Chrome), взятый проверяется чтением.
        Первый взгляд ждёт дерево страницы (`_has_page`: `AXWebArea` среди первых 400 элементов окна) до `TREE_S` =
        3 с, один раз на процесс. Решение Claude 2026-12-07 (слово пользователя — M5.4в): `AXEnhancedUserInterface` —
        признак «включено вспомогательное средство» (его ставит VoiceOver); Chrome с ним держит дерево страниц, пока
        работает (немного больше работы ему, страница от этого не меняется). Ставится только программе на Chromium, в
        чьё окно посмотрел агент.
      - Строка таблицы, чьи ячейки — виды (`_cell_texts`): имя — подписи и текстовые поля ячеек (картинка и
        треугольник папки — не слова: строка открывается сама; поле пароля — строка не сливается). Во взгляде — одна
        строка «Папка 1 · Сегодня, 03:26 · -- · Папка».
      - Прокрутка — полосой прокрутки, если её значение можно ставить: на страницу за шаг (`_page`: 0,9 того, что на
        виду, от того, что область держит, — `AXContents`; в Finder — 0,28 полосы; не сказано — десятая часть);
        действия «страница» — только без такой полосы.
      - «expanded» / «collapsed». На Windows (`hub/computer.py`, `Uia.act`) — то же «collapseed»; сторона Windows не
        менялась (её поведение не меняется) — сказано пользователю; исправлено по его слову — M5.4в.
      - `ELSEWHERE`: окно, которое у оконного сервера есть, не на экране и не свёрнуто, — «not done: that window is on
        another desktop of the Mac (a full-screen window or another Space), not on this screen now; see
        screen_windows».
    - Тесты `tests/test_computer_mac.py`: `test_only_a_program_on_chromium_is_asked_for_its_page_tree` (сначала упал;
      настоящий Chrome без окна и процесс самого теста — его не спрашивают) — идёт везде, где есть Chrome или Edge; с
      настоящим вводом (`AFO_MAC_REAL_INPUT=1`, по слову пользователя; их отказы — живая проверка выше):
      `test_the_agent_sees_a_chrome_page_as_its_tree` — теперь страница в первом же взгляде;
      `test_a_mac_programs_own_list_is_clipped_scrolled_and_opened_by_the_agent` — Finder: имена строк, обрезка,
      прокрутка вниз и назад к началу, папка открыта и закрыта (первый прогон после правок упал дважды — треугольник
      папки в ячейке, прокрутка Finder позже полосы — оба исправлены выше); `test_a_window_on_another_desktop_of_the_
      mac_is_said_so_not_closed` — TextEdit на весь экран, окно Finder со стола: не в списке, «on another desktop».
      Все три прошли 2026-12-07 на Mac пользователя; `test_computer_mac`, `test_computer_rules`,
      `test_computer_view_mac`, `test_snapshot`, `test_pagecheck` — 33 прошли.
    - M5.4б — ночью 2026-12-07, без пользователя (его слово: «я иду спать … продолжи работу сам и не останавливайся,
      я даю все разрешение который тебе нужны на загрузку на тесты и тд»; сборка ПО — в конце):
      - Ссылки «Разрешить» на macOS 27.2 открывают нужные разделы: окно «Системных настроек» —
        «Управление устройством и доступ к данным» (`Privacy_Accessibility`) и «Запись экрана и системного звука»
        (`Privacy_ScreenCapture`), те же имена, что AFO показывает человеку (из таблиц самой macOS, M5.3б). Окно
        настроек, которого до проверки не было, закрыто. Замечено: переключатели программ в этих списках — без имён
        (имя программы — соседний текст); не исследовано — экран Mac заблокировался.
      - TextEdit всей дорогой инструментов агента (`Computer.handle`, своя база, свой документ; TextEdit до того не был
        открыт, после — закрыт): разрешённая программа — в `screen_windows`, текст документа — поле во взгляде;
        `type` значением поля — «typed»; `focus`, ⌘A, ввод настоящими клавишами (кириллица, Ё, умлауты, цифры), Enter,
        ⌘S — файл на диске: ровно набранное. macOS сама сделала заглавной первую букву второй строки (автозамена Mac,
        настройка человека; агенту и так сказано смотреть снова). Enter в поле с текстом спрошен как отправка — так
        задумано и на Windows: поле чата Mac — та же многострочная область, Enter там отправляет.
      - Программа на Electron (Electron 45.6.1 с его страницы выпусков на GitHub, sha256 сошёлся с SHASUMS256.txt):
        запуск скачанной программы не пропустила проверка безопасности сессии Claude — не обходилась, скачанное
        удалено. Проверено позже, по слову пользователя (M5.4в): берёт.
      - Найдено, когда Mac заблокировался: список окон заблокированного Mac — одно окно экрана блокировки («Войти»,
        `com.apple.loginwindow`). В «Полном» (любая программа, которую пользователь не запретил) агент увидел бы его
        и нажимал бы его кнопки через Accessibility API (настоящий ввод уже отказывал, M5.2г). Теперь `top_windows`
        заблокированного Mac — отказ словами (`LOCKED_SCREEN`); инструменты агента говорят их (окно ищется через
        список); каталог программ Mac окна и так читает под `try` — программы из папок находятся. Тест
        `test_a_locked_macs_windows_are_not_the_agents` (сначала упал на заблокированном Mac; идёт, когда Mac
        заблокирован); `test_the_agents_tools_say_what_a_mac_lacks_in_words` — на заблокированном Mac те же слова;
        фикстура окна Qt на заблокированном Mac — пропуск (окон сессии тогда не видно), как у рамки.
        `test_computer_mac`, `test_computer_rules`, `test_computer_view_mac`, `test_programs_mac`, `test_snapshot`,
        `test_pagecheck` — 34 прошли, 14 пропущены (экран заблокирован, настоящий ввод, только Windows).
      - Сборка для части Б (слово пользователя — собрать в конце): `python -m installer.build` из b398f2b на
        заблокированном Mac — импорты, окно (0 предупреждений QML), плеер прошли; `build/dist/AFO-0.1.18.5.dmg`,
        210 МБ, sha256 `0a6b89d0…ccb70` сошёлся с `.sha256`; внутри `AFO.app` 397 МБ и ссылка на /Applications,
        подпись ad-hoc цела (`local.afo.app`, arm64), код M5.4а и M5.4б в ней. Не установлена: у пользователя запущена
        AFO прежней сборки — её процессы не трогались; ставит он сам («Выход», затем образ), разрешения — уже ей.
      - CI коммита b398f2b (47715206760): `macos-26 - rest` упала на `tests/test_watch.py::test_a_batch_asks_git_once_
        whether_it_is_a_repository` — просмотр папки на машине GitHub отдал одно изменение двумя пачками, git спрошен
        дважды (кода M5.4б тест не касается; здесь — 5 из 5 прошли, в прошлых прогонах CI — прошёл); перезапуск этой
        части — зелёная, все шесть — зелёные. Если повторится — смотреть `ProjectWatcher` и `flush_s` теста.
    - M5.4в — слово пользователя на три вопроса утра 2026-12-07: «Я разрешаю на все три ожидание».
      - `AXEnhancedUserInterface` программе на Chromium — остаётся, как сделано в M5.4а.
      - Windows: «collapseed» → «collapsed» (`hub/computer.py`, `Uia.act`; меняется только слово ответа). Тест
        `test_a_list_that_drops_down_is_opened_and_closed_in_words` в `tests/test_computer.py`, своё окно
        `tests/fake_list_window.py` — выпадающий список Qt. Его шаблон ExpandCollapse на Windows настоящий: открывает
        и закрывает список (окно пишет это в файл). У строки дерева Qt шаблон есть, а действие пустое: qtbase 6.12
        зовёт `showMenuAction`, строка его не берёт (`itemviews.cpp`). `tests/test_computer.py` в CI не идёт
        (настоящие окна машины): падение до правки и проход после — на Windows разработчика, здесь не видны.
      - Программа на Electron. Electron 45.6.1 с GitHub, sha256 сошёлся с SHASUMS256.txt; Electron для разработчиков
        подписан ad-hoc. Своя маленькая программа со страницей этого компьютера и своей папкой данных, запуск — по слову
        пользователя. Первый запуск пришёлся на заблокированный Mac: отказ словами, окна не видно — так и задумано
        (M5.4б). На разблокированном Mac — два запуска:
        - узнана как Chromium (`--type=renderer`);
        - `AXManualAccessibility` берёт: ответ — успех, а прочитанное обратно — `False`, Electron значение не отдаёт;
          `AXEnhancedUserInterface` не понадобился;
        - дерево страницы готово через 2,1 с, уже в первом взгляде: документ, поле «Город», кнопка «Найти билет».

        Окно закрыто; скачанное и временные папки удалены.
    - Часть Б — руки пользователя в установленной AFO (разрешения кнопкой «Разрешить», вопрос macOS виден ли, раздел
      настроек на macOS 27 — там он зовётся «Управление устройством и доступ к данным» и «Запись экрана и системного
      звука», адрес панели — старый `Privacy_Accessibility`; агент в TextEdit: рамка, «Стоп», ⌃⌥⌘.) — сделана
      2026-12-07 руками Claude по слову пользователя (ниже); подпись ad-hoc: пересборка — разрешения заново.
    - Часть Б — Claude, по слову пользователя 2026-12-07: «можешь сам проводить проверки, тесты и тд я даю
      управление». Управление экраном — через приложение Claude; системные окна-вопросы и переключатели разрешений
      остаются пользователю.
      - Выход из прежней AFO. Значка AFO в строке меню нет, а «Выход» есть только в его меню. Поэтому окно закрыто
        через «Quit AFO» меню программы (хаб при этом остаётся, D2), а хаб остановлен штатно, сигналом SIGTERM:
        uvicorn доработал начатое, в журнале — «hub stopped». llama-swap оставлен, как при обычной остановке хаба.
      - Новая сборка `AFO-0.1.18.5.dmg` (из b398f2b) поставлена вместо прежней: образ подключён только для чтения,
        `AFO.app` скопирован в /Applications, подпись ad-hoc цела, код M5.4 в ней.
      - Найдено — значок в строке меню (M1.6). При запуске через LaunchServices (Finder, Dock, `open`) значка AFO
        нет: у процесса нет `AXExtrasMenuBar`, AFO нет и в «Строка меню» → «Разрешить в строке меню». У прежней
        сборки — так же, она работала так с утра. Та же сборка, запущенная из оболочки, значок получает (виден в
        строке меню, `AXExtrasMenuBar` — один пункт). Проба `QSystemTrayIcon` своим Python AFO и своим кодом —
        значок есть; окно AFO из репозитория (`QuickApp`, своя папка данных) — тоже; шаги запуска
        (`use_software_rendering`, имя, значок окна, язык) значок не убирают.

        Причина — ошибка macOS 26 и новее, разобранная на форуме Apple (thread 806691, PySide6, отзыв
        FB21015611): главный файл программы, который делает `exec` в Python (наш `installer/mac_launcher.c`, M4.1),
        оставляет программу без значка в строке меню, если её запустил Finder. Без `exec` (запуск из оболочки)
        значок есть. Исправления у Apple нет.

        Наш Python собран статически, отдельной `libpython` нет — запустить Python внутри лаунчера, без `exec`,
        нельзя без перемены сборки. Как чинить — по слову пользователя (сначала аудит). Поправка (аудит M5.4д):
        `libpython3.14.dylib` в архиве Python есть — её вырезала наша сборка. Исправлено — M5.4д.
      - Окно AFO запущено заново через `open`. Из оболочки разрешения macOS приписала бы приложению Claude
        (ответственный процесс), а не AFO. Хаб этого раза запустила сама AFO.
      - «Программы для агента»: оба разрешения — «не разрешено». У новой сборки с подписью ad-hoc своя подпись,
        запись прежней ей не подходит.
      - «Разрешить» у «Управление устройством и доступ к данным»: окно-вопрос macOS появилось на экране сразу —
        процесс `universalAccessAuthWarn`, 461×213 по центру экрана (по списку окон: владелец и место, без
        картинки). «Системные настройки» открыли нужный раздел. В его списке уже есть «AFO.app» с включённым
        переключателем — запись прежней сборки. На вопрос macOS Claude не отвечал — решать пользователю.
      - Дальше — по второму слову пользователя: «я же сказал я даю все разрешение ты сам сделай все тесты».
        Переключатели и списки «Системных настроек» — руками Claude; Touch ID/пароль — пользователь; на окна-вопросы
        macOS Claude не отвечал.
      - Разрешения новой сборке. Запись прежней сборки во «Управление устройством…» удалена кнопкой «−» —
        macOS спросила Touch ID (дал пользователь). Повторное «Разрешить» нового вопроса не дало и в список AFO
        не внесло: прежнее окно-вопрос было ещё открыто. AFO внесена кнопкой «+» (окно выбора → /Applications/
        AFO.app), переключатель включён. AFO и после этого писала «не разрешено». «Разрешено» появилось только после
        перезапуска окна и хаба: «Quit AFO», SIGTERM хабу, `open`.
      - «Запись экрана…». «Разрешить» — окно-вопрос macOS снова на экране (461×197), раздел открылся. Запись прежней
        сборки там включена. «+» поверх неё не помог — после перезапуска «не разрешено». Помогли «−» (пароль на этот
        раз не спрошен), «+» и перезапуск; «Системные настройки» сами предлагали перезапустить AFO — выбрано
        «Позже», чтобы перезапустить и хаб. После перезапуска оба разрешения — «разрешено».
      - Вывод для человека (подпись ad-hoc): после каждой новой сборки — «−» у прежней записи AFO в обоих
        разделах, «Разрешить» (или «+»), включить, перезапустить AFO целиком. Подсказка AFO «заработает, когда AFO
        запустится заново: «Выход» в строке меню» отсылает к значку, которого при запуске из Finder нет (выше).
      - Найдено — окно-вопрос macOS в программах агента. Получив «Управление устройством…», хаб нашёл
        по открытому окну `universalAccessAuthWarn` (Apple, /System/Library/PrivateFrameworks/…) и AFO показала
        карточку «Новая программа — разрешить автономному агенту управлять этой программой?». Разрешённую, агент мог
        бы сам нажимать «Разрешить» в вопросах macOS о правах — та же опасность, что с окном экрана блокировки
        (M5.4б). Claude выбрал «Решить позже» — не решённая программа агенту запрещена. Исправление — по слову
        пользователя (процессы вопросов macOS — `universalAccessAuthWarn`, `SecurityAgent`,
        `UserNotificationCenter` и такие — никогда не программы агента). Поправка: в «Полном» не решённая программа
        агенту доступна — позже Claude поставил её в окне AFO «Запрещена» (можно вернуть). Исправлено — M5.4г.
      - Задача агенту — режим «Авто», единственная локальная модель с инструментами — Qwen3.5-9B Q8_0 через
        llama-swap. План — около 90 с: модель загружалась, память была занята на 15,3 из 16 ГБ. TextEdit разрешён в
        «Программах для агента»; документ — свой, во временной папке Claude.
        - Рамка: агент вывел TextEdit вперёд, вокруг окна — оранжевая рамка, над ним полоса «Агент управляет
          компьютером · TextEdit · Стоп · ⌃⌥⌘.»; в документе — «Привет из AFO.».
        - «Стоп» на полосе, пока агент проверял сделанное: задача — «остановлено» («шаги 0 из 1»), рамки и полосы
          нет.
        - ⌃⌥⌘.: вторая задача (числа 1–30 по одному за шаг, план из 7 шагов). Пока рамка была на экране, нажатие
          инструментом управления экраном Claude не сработало: тот подбирает клавишу по символу «.», а у
          пользователя русская раскладка, и в поле задачи AFO пришла «/» (стёрта). Событие клавиатуры с кодом
          физической клавиши «.» (`kVK_ANSI_Period`, 47) и ⌃⌥⌘, отправленное как с настоящей клавиатуры
          (`kCGHIDEventTap`, как в тесте M5.3а), остановило задачу сразу («шаги 1 из 7»), рамки нет. Горячая клавиша
          Carbon — по коду клавиши: у человека она работает при любой раскладке.
        - Наблюдение: на первом шаге второй задачи модель вызвала `type` с элементом — поле документа. Это заменяет
          всё значение поля (так и сказано в описании инструмента; на Windows — так же, `SetValue`): «Привет из
          AFO.» стало «1». Для документа одна такая замена стирает весь текст. Менять ли (вставка вместо замены
          для многострочного поля или вопрос человеку) — по слову пользователя.
        - Убрано: TextEdit закрыт (до проверки не был открыт), временный документ удалён, «Новая программа»
          `universalAccessAuthWarn` — не решена. Окно-вопрос macOS о записи экрана осталось на экране — его
          закрывает человек.
    - M5.4г — части самой macOS не программы агента. Слово пользователя 2026-12-07: «Да, начинай с 1» и «Да, по
      советам» — на три совета Claude.
      - Правило — папка, а не список имён (Apple добавляет новые процессы вопросов). Часть macOS — всё, что
        запускается из /System/Library, кроме Finder. Сюда входят вопрос о правах (`universalAccessAuthWarn`),
        `SecurityAgent`, `CoreServicesUIAgent`, центр уведомлений, окно входа и служебные программы из
        CoreServices/Applications («Просмотр билетов» и такие). Путь берётся настоящий: ссылка в своей папке на такую
        .app — та же часть; регистр букв не важен. `/System/Applications` (Калькулятор, «Системные настройки») —
        программы человека, как были.
      - `hub/programs_mac.py`: `system_part` и `offered`. Осмотр не предлагает такую часть — ни из папок, ни по
        открытому окну.
      - `hub/programs.py`:
        - `allowed_program` не отдаёт её никогда, даже разрешённую раньше или добавленную руками. Это же закрывает
          `screen_windows` и окно поверх разрешённого: оно не «та же программа», и нажатие не идёт.
        - `apply_scan`: строка окна такой части уходит при следующем осмотре, хоть её файл и есть. У пользователя так
          уйдёт строка `universalAccessAuthWarn` — при первом осмотре новой сборки.
      - `open_program` (`hub/computer.py`): отказ словами агенту — «часть самой macOS, не программа для агента».
      - «Добавить .app…» (`POST /v1/programs`): 422 с кодом `system_part` и именем. Окно пишет ««{name}» — часть самой
        macOS, агенту она не даётся».
      - `top_windows` не меняется: Mac перечисляет свои окна как есть, решает каталог.
      - «Системные настройки» (`com.apple.systempreferences`) и «Пароли» (`com.apple.Passwords`) — `guarded`:
        - в «Полном» не решённые не даются агенту: `allowed_program` их не отдаёт, а `open_program` спрашивает
          человека, как в «Авто»;
        - после «Разрешена» — как любая программа;
        - узнаются по id окна или по .app файла: у строки, добавленной руками, своего id нет.
      - Windows не меняется: обе проверки — только при `sys.platform == "darwin"`. Цикл `allowed_program` переписан
        через `fits` с теми же правилами для Windows: папка пакета, HOSTS, файл, выбранный руками.
      - Тесты (сначала красные, потом зелёные; пути — настоящие .app этого Mac):
        - `test_the_macs_own_parts_are_no_programs_of_the_person`;
        - `test_the_agent_never_gets_the_macs_own_parts_and_its_settings_only_by_the_users_word`;
        - `test_a_macs_own_part_is_not_added_by_hand` (и ссылка на неё);
        - `test_full_on_a_mac_asks_for_its_settings_and_never_opens_its_own_parts` — задача в «Полном» от начала до
          конца;
        - `test_a_window_of_macos_itself_is_never_the_agents` — настоящее окно «Просмотра билетов». Нужен
          «Универсальный доступ». Окно открыто через `open -g`, позади программы человека, и закрыто тестом.
          Со старым кодом окно найдено, тест красный;
        - в окне — `test_the_programs_window_part`;
        - осмотр Mac (`test_a_macs_look_finds_the_programs_a_person_starts`) не находит ни одной такой части.
      - Живой AFO в /Applications — со старым кодом до новой сборки; сборка — по слову пользователя.
    - M5.4д — значок AFO в строке меню при запуске из Finder. Слово пользователя 2026-12-07: «Да, переходи к пункту
      2», на аудит — «Да, делай так».
      - Проба до кода. Две программы с устройством AFO.app: Python 3.14.7 из того же архива, запускатель и значок Qt.
        Своя временная папка; после пробы программы сняты с регистрации LaunchServices и удалены.
        - `open` (позади и впереди): с `exec` — 0 значков в строке меню, с Python внутри запускателя — 1.
        - launchd (как автозапуск при входе, M1.5а): значок есть и с `exec`. Ошибка бывает только при запуске через
          LaunchServices.
        - Внутри запускателя `sys.executable` — та же ссылка `Contents/MacOS/python`, `sys.prefix` —
          `Resources/python`, а программа для Mac — та же (идентификатор).
      - Запускатель (`installer/mac_launcher.c`) больше не делает `exec`.
        - Он грузит `Resources/python/lib/libpython3.14.dylib` с `RTLD_GLOBAL`: модули Python (`.so`) берут функции
          из неё. `Py_BytesMain` получает прежние аргументы — `<Contents/MacOS/python> -m app …` в папке `Resources`.
        - Имя библиотеки задаёт сборка (`build.LIBPYTHON`, `-DLIBPYTHON`).
        - Нет библиотеки — прежний `exec` и слова в stderr: AFO работает, но значка может не быть.
      - Сборка (`installer/build.py`): `lib/libpython*` больше не вырезается, AFO.app — 415 МБ вместо 397. Если
        библиотеки в Python нет, сборка останавливается и говорит об этом.
      - Процесс окна теперь — сам запускатель: командная строка — только `…/Contents/MacOS/AFO`, имя в «Мониторе
        системы» — «AFO».
        - `release.launcher_app(exe)` — AFO.app, чей это запускатель: по `Info.plist` (идентификатор AFO и
          `CFBundleExecutable`).
        - `let_go` (обновление, `hub stop --program`) завершает и процесс запускателя этой AFO.app. Без этого
          обновление не закрыло бы окно: его файл — не Python из `Resources`. Найдено аудитом.
        - `computer.is_localchat`: на Mac процесс запускателя AFO.app — свой, агенту он не даётся.
      - Без перемен:
        - автозапуск при входе (launchd запускает Python сам, значок есть);
        - всё, что опирается на `sys.executable`;
        - сценарий обновления: он открывает AFO через `open`;
        - перезапуск окна при смене языка: окно запускает сама AFO, не LaunchServices. Проверить вживую.
      - Windows не затронута: запускатель и его сборка — только для Mac, новые проверки — при
        `sys.platform == "darwin"`.
      - Риски:
        - в программе две копии одного Python — `python3.14` (хаб, скрипты) и библиотека (окно), обе из одного
          архива;
        - будущая подпись Apple (M4.3): библиотека лежит внутри программы и подписывается вместе с ней.
      - Тесты (сначала красные; Python — свой, тестов, та же сборка, со своей `libpython`):
        - `test_the_launcher_runs_python_inside_itself`: процесс — сам запускатель; проверяются `sys.executable`,
          `sys.prefix`, папка, аргументы и код выхода;
        - `test_an_app_the_finder_starts_has_its_icon_in_the_menu_bar`: `open -n -g`, свой идентификатор, один пункт
          `AXExtrasMenuBar`. Только на экране человека, по его слову (`AFO_MAC_REAL_INPUT=1`, как настоящий ввод
          `test_computer_mac`), с «Универсальным доступом». Почему:
          - CI (fcc18d1): у процесса тестов на машине GitHub (macos-26) «Универсальный доступ» есть, процесс окна там —
            запускатель, но пунктов в строке меню — 0;
          - на этом Mac, когда значок новой AFO уже стоял в строке меню, — тоже 0, и с Python внутри, и с `exec`. С
            закрытым окном AFO: с Python внутри — 1, с `exec` — 0. Строка меню заполнена: новый пункт, которому нет
            места, macOS прячет и не перечисляет;
          - контроль «та же программа без LaunchServices» (741f452) не годится: запущенная от процесса Claude, она
            тоже дала 0 и при свободном месте. Убран;
          - перед тестом — место в строке меню (значок установленной AFO может занять последнее — закрыть её окно).
          Проверено (2026-12-08): с закрытым окном AFO тест прошёл, а без `libpython` (запасной `exec`) — упал;
        - `test_the_window_inside_the_launcher_is_afos_own_and_its_update_ends_it`: настоящие процессы — окно, «хаб»
          и Python другой программы (его не трогают);
        - `test_the_launcher_runs_the_programs_python_from_its_folder`: запасной `exec` и его слова;
        - `test_a_macs_python_leaves_out_what_the_program_never_runs`: библиотека остаётся.
      - Проверки:
        - соседние модули прошли: `test_installer`, `test_release`, `test_autostart`, `test_computer_mac`,
          `test_computer_rules`, каталог программ, переносимые настройки;
        - полная сборка `python -m installer.build --folder` в `build/` прошла: импорты, окно через запускатель
          (`--smoke`, без запасного `exec`, 0 предупреждений QML), плеер, подпись цела.
      - Живая проверка — слово пользователя 2026-12-07: «Собери и поставь новую AFO для проверки и удали старые ПО».
        - Сборка из fcc18d1: `AFO-0.1.18.5.dmg` — 219 МБ, sha256 сошёлся. Проверки сборки прошли: импорты, окно через
          запускатель, плеер, подпись.
        - Старая AFO закрыта: окно — «Quit AFO», хаб — SIGTERM («hub stopped»). llama-swap оставлен, как при обычной
          остановке хаба.
        - Установка: образ подключён только для чтения, `AFO.app` скопирована в /Applications, подпись цела.
        - Старые копии: прежняя `AFO.app` и дубликат из `build/` (тот же идентификатор) — в Корзине; старый образ
          заменён новым. Других копий нет (Spotlight по идентификатору, папка обновлений AFO, «Загрузки»).
        - Запуск через `open`: процесс окна — запускатель (`…/MacOS/AFO`), в строке меню — один пункт AFO. Меню
          значка: «Открыть AFO», «Новый чат», «Проекты», «Выгрузить модель», «Тихие часы», «Настройки», «Выход».
          «Выход» закрыл окно и хаб.
        - Разрешения:
          - «Управление устройством»: «−» у прежней записи (Touch ID — пользователь), «+» новой `AFO.app` через окно
            выбора файла — пароль не спрошен, запись включена;
          - «Запись экрана»: «−», «+»; на вопрос «Системных настроек» о перезапуске — «Позже»;
          - AFO перезапущена целиком — оба разрешения «разрешено».
        - M5.4г вживую: окно-вопрос macOS `universalAccessAuthWarn` (с 02:16) всё ещё на экране, а новый поиск его не
          предложил. Прежняя строка — серая, «не найдена на компьютере», запрет сохранён.
        - Перезапуск окна при смене языка (English и обратно): новое окно — `python3.14 -m app`, его запускает сама
          AFO, не LaunchServices. Значок в строке меню у него есть.
        - Найдено:
          - после каждого из двух перезапусков macOS открыла окно-вопрос `UserNotificationCenter` (454×500, по
            списку окон, без картинки). Что спрашивает — не читали, ответ — пользователя. Окно после перезапуска — не
            запускатель, а Python; перезапуск через запускатель — по слову пользователя, после ответа о вопросе.
            Поправка: это окна macOS «Приложение «AFO» неожиданно завершило работу» (снимок пользователя) — AFO
            падала при «Выходе» и при смене языка. Исправлено — M5.4е;
          - английская тема «Как в системе» — «As in Windows» и на Mac (`common/locale/en.json`). Исправить — по слову
            пользователя.
    - M5.4е — AFO падала при «Выходе» из значка и при смене языка, на обеих системах. Найдено в живой проверке M5.4д.
      Слово пользователя 2026-12-08: «Чини для обеих систем».
      - Отчёты macOS и `data/logs/app-crash.log`:
        - «Выход» при открытом окне — SIGSEGV в `QWindowPrivate::setVisible` ← `QWindow::close` из `quit_all`;
        - смена языка (и процесс запускателя, и `python3.14`) — SIGABRT: Qt сам остановил программу («destroyed while
          one of its QML signal handlers is in progress»), когда `close` удалял движок QML.
      - Причина: в PySide6 6.12 `quit()` посылает `aboutToQuit` сразу, внутри вызова, а `QuickApp.close` удаляет движок
        QML вместе с окном. `quit()` же звали изнутри окна:
        - из скрытия окна: `quit_all` → `window.close()` → `_shown`;
        - из обработчика QML: список языков `SettingsLookSheet` → `setLanguage` → `restart`.
        Запускатель ни при чём: падал и обычный `python3.14`. Выход из меню программы (⌘Q) — чистый.
      - Проба до кода: скрипт в 60 строк без кода AFO повторил оба падения — и с окном Mac, и с `offscreen`. С `quit()`
        на следующем круге цикла событий — код 0.
      - Windows: тот же PySide6 6.12.0 (`requirements.lock`), а `offscreen` от Mac не зависит и падал так же. На Windows
        окна об ошибке нет, и после смены языка новое окно всё равно открывается.
      - Исправление (`app/ui/main.py`): `QuickApp.quit_app()` — теперь метод, `QTimer.singleShot(0, quit)`; `restart()`
        выходит через него. Сигнатуры и порядок (сначала хаб, потом окно) прежние. Выход после «Остановить хаб?»
        (`stopHub`, из фонового вызова, не изнутри окна) не тронут.
      - Тесты — `tests/test_entry_points.py`, настоящий процесс окна, `offscreen`, своя папка данных. Сначала красные:
        код −11 и −6, как у AFO.
        - `test_the_trays_exit_ends_an_open_window_without_a_crash` — «Выход» при открытом окне: код 0, «ended
          normally», без «Fatal Python error».
        - `test_another_language_opens_a_new_window_and_the_old_one_ends_without_a_crash` — `App.setLanguage` из
          обработчика QML. Старое окно — код 0, новое — на другом языке; потом новое окно и его хаб остановлены.
          `LOCALCHAT_LANGUAGE` тестов убран из окружения окна: он важнее сохранённого выбора.
        - Прежние тесты этого не ловили: в них `quit_app` подменён, а `restart()` через настоящий `quit()` не шёл.
      - Проверки: ruff; соседние модули прошли — `test_tray`, `test_entry_points`, `test_i18n`, `test_ui`. Живая
        проверка на установленной AFO — после новой сборки, по слову пользователя.
- Выпуск AFO для Mac — после M1–M5 и проверки пользователя в окне, по его слову.

Самые большие — M1 (на нём держится всё) и M5 (управление окнами пишется заново); M2 и M3 — в основном выбор сборок и
новый счёт памяти.

Вопросы пользователю (до начала этапов):

1. Подпись Apple (Apple Developer, 99 $ в год): без неё Mac при первом запуске говорит «неизвестный разработчик» —
   разрешить вручную в «Конфиденциальность и безопасность», а разрешения агента за компьютером (M5) снимаются с каждым
   обновлением. Совет: до M4 не нужна; решить перед M4. Ответ 2026-12-06: «Пока ad-hoc» (M4.3).
2. Как попасть на Mac для тестов и живых проверок: «Удалённый вход» (SSH) на Mac и подключение в этом приложении —
   совет; или Claude на самом Mac со своей копией репозитория. Ответ 2026-12-04: Claude на самом Mac («Как идёт работа»
   выше).
3. Тесты на Mac в GitHub Actions требуют отправки ветки в GitHub: можно ли отправлять рабочую ветку Mac (не `main`) ради
   прогона без отдельного слова на каждую отправку. Ответ 2026-12-04: «да можно».

### Выпуски

Перед каждым выпуском:

- проверенная сборка llama.cpp (`LLAMA_TAG` в `hub/engines.py`, 12а) поднимается до новой — после живой проверки AFO
  на ней (модели запускаются, подбор и ускорение работают); не прошла — остаётся прежняя, и это пишется в заметки.
- выпуск с `AFO-X.Y.Z.dmg` (M4.3) — после живой проверки пользователя на Mac: образ, скачанный браузером, первый
  запуск (окно macOS сверяется с README), обновление предыдущей версии в /Applications из окна AFO.

- AFO 0.1.11 — 2026-11-14 (`https://github.com/WorBHacker/AFO/releases/tag/v0.1.11`; слово пользователя — «тогда
  нужно выпустить новую версию в гит»): этапы 35–44 и пункты аудита #1–#7 — ускорение замером (эксперты MoE в ОЗУ,
  ngram, черновые модели, MTP, DFlash и MTP от ggml-org), трей, видеопамять — моделям, движок ставится сам, оценка по
  компьютеру, контекст на виду, поиск на Hugging Face. Перед отправкой: весь pytest после последнего кода — 1206, все
  прошли; после версии — тесты выпусков, установщика, лицензии и имени; 16 неотправленных коммитов — нет почты
  пользователя, строк соавтора и ключей, автор и коммиттер — адрес noreply. Коммит версии `9d8354a`, метка `v0.1.11`
  аннотированная «AFO 0.1.11». GitHub Actions собрал установщик за 4 мин («imports: ok», окно собрано, 0
  предупреждений QML), `AFO-Setup-0.1.11.exe` 89,2 МБ, sha256
  `34470938a60c133a5ba367c4284532e8f8eb61fc9fca11298aac1141a8109c80` — скачанный файл, `digest` GitHub и `.sha256`
  совпали. Заметки — по-русски (3153 знака из 4000) и по-английски; опубликован последним, `hub.release.latest` на
  настоящем GitHub видит 0.1.11 с этой sha256 и считает её новее 0.1.10. Найдено при заметках: «Выход» в меню трея
  делит строку каталога с ценой «Выход» (выходные токены) — в английском окне трей пишет «Output». Исправлено после
  выпуска (по слову пользователя «да исправь»; войдёт в следующий): у Python — контекст перевода, как у
  `qsTr("Свернуть", "window")` в QML: `i18n.tr_in("menu", "Выход")` — ключ `menu\x04Выход` («Exit»), без него —
  обычный; `i18n_catalog` находит `tr_in`. Тесты — `test_a_text_with_two_meanings_and_a_number`,
  `test_marked_and_unmarked_texts_are_found`, `test_the_trays_exit_is_not_a_prices_output`.
- AFO 0.1.12 — 2026-11-14 (`https://github.com/WorBHacker/AFO/releases/tag/v0.1.12`; слово пользователя — «сделай
  полный исправление с patch note и обнови версию», номер 0.1.12 — его выбор вместо «1.11a»: 0.1.11 читает версию
  только тремя числами и «a» не увидела бы): исправление 0.1.12 выше и «Exit» трея. Перед отправкой: весь pytest после
  последнего кода — 1213, все прошли; тесты выпусков, установщика, лицензии и имени после версии; неотправленные
  коммиты — без почты, соавторства и ключей, автор и коммиттер — noreply. Коммит версии `880155e`, метка `v0.1.12`
  аннотированная «AFO 0.1.12». Сборка GitHub Actions — «imports: ok», окно собрано, 0 предупреждений QML;
  `AFO-Setup-0.1.12.exe` 89,2 МБ, sha256 `3d620bff00b835ebdbd3856f54ba658a3feccabf261d02df1b398314655fc4e3` — скачанный
  файл, `digest` GitHub и `.sha256` совпали. Заметки — по-русски (2156 знаков из 4000) и по-английски; опубликован
  последним, `hub.release.latest` видит 0.1.12 с этой sha256 и считает её новее 0.1.11.
- AFO 0.1.13 — 2026-11-14 (`https://github.com/WorBHacker/AFO/releases/tag/v0.1.13`; слово пользователя — «да
  выпусти»): исправление 0.1.13 выше. Перед отправкой: весь pytest после последнего кода — 1219, ни один не упал; одна
  ошибка — страж реестра пользователя (`persons_registry_untouched`): за прогон (21:20–21:54) в «Графике» поменялась
  запись, которой нет в записи его AFO (`gpu.moved`; все 13 её записей на месте), страж вернул прежнее значение, какую
  именно — он не называет; код исправления реестр не трогает. После версии — тесты выпусков, установщика, лицензии и
  имени (21); неотправленные коммиты — без почты, соавторства и ключей, автор и коммиттер — noreply. Коммит версии
  `7c9b000`, метка `v0.1.13` аннотированная «AFO 0.1.13». Сборка GitHub Actions — «imports: ok», окно собрано, 0
  предупреждений QML; `AFO-Setup-0.1.13.exe` 89,2 МБ, sha256
  `b902818859b84423abcafb234b614151de77e7cec30e54d1b44ef75a5c68293a` — скачанный файл, `digest` GitHub и `.sha256`
  совпали. Заметки — по-русски (1769 знаков из 4000) и по-английски; опубликован последним, `hub.release.latest` видит
  0.1.13 с этой sha256 и считает её новее 0.1.12.
- AFO 0.1.14 — 2026-11-16 (`https://github.com/WorBHacker/AFO/releases/tag/v0.1.14`; слово пользователя —
  «Отправляй» после его проверки: 0.1.14 поверх 0.1.13 — ролик стартует один раз, перемотка плавная, чат отвечает):
  этапы 47–48 — модели для рисования и видео с Hugging Face, «Студия», один хозяин видеокарты, плеер на Qt Multimedia
  с FFmpeg из Qt, тексты LGPL для Qt и FFmpeg. Перед отправкой: весь pytest после последнего кода — 1287, все прошли;
  после версии — тесты выпусков, установщика, лицензии и имени (25); местная сборка — 92,15 МиБ, проверки папки
  прошли, LGPL 3 лежит у PySide6-Essentials, -Addons и shiboken6, LGPL 2.1 FFmpeg — у Addons, RECORD их называет;
  75 неотправленных коммитов — без почты, соавторства и ключей, автор и коммиттер — noreply. Коммит версии `c6857c1`,
  метка `v0.1.14` аннотированная «AFO 0.1.14». Сборка GitHub Actions за 4 мин — «imports: ok», окно собрано, 0
  предупреждений QML, «player: ok»; `AFO-Setup-0.1.14.exe` 92,13 МиБ, sha256
  `cf6fbf22e821210bedac730388564a100e9b4fcd25fd6d6f43e8f2528a1e3e96` — скачанный файл, `digest` GitHub и `.sha256`
  совпали. Заметки — по-русски (3451 знак из 4000) и по-английски; известные ограничения — «Выход» в трее, LTX-2.5 не
  проверена вживую, ffmpeg докачивается (~86 МБ) и, по слову пользователя, пресеты «Быстрее», «Баланс» и
  «Качественнее» ставят все слои на видеокарту, даже когда модель в неё не помещается (в разы медленнее; совет —
  «сколько поместится» и контекст 8K; исправить в 0.1.15). Опубликован последним, `hub.release.latest` видит 0.1.14 с
  этой sha256 и считает её новее 0.1.13.
- AFO 0.1.15 — 2026-11-17 (`https://github.com/WorBHacker/AFO/releases/tag/v0.1.15`; слово пользователя — «Да,
  отправляй И выпусти новую версию на гит»): «Стабилизация» — шаги 1–8 (порция 0.1.15) и 9–12 (порция 0.1.16;
  по слову пользователя одной версией, 0.1.16 не будет): модели, которые не помещаются в видеокарту (пресеты, вопрос
  при записи, совет при установке), подбор и «Ускорить», кнопки, которые отвечают сразу, длинный список моделей,
  докачка куска с места обрыва, проверенная сборка llama.cpp b11899. Перед отправкой: живая проверка шага 12 (b11899
  с настоящего GitHub в пустой папке); весь pytest после последнего кода — 1312, 1311 прошли (упал
  `test_dxgi_sees_the_cards_the_registry_knows`: Windows после перезагрузки записывает встроенной Intel 37 ГБ —
  «Стабилизация»); после версии — тесты выпусков, установщика, лицензии и имени (25); местная сборка — 92,16 МиБ,
  проверки папки прошли; 27 неотправленных коммитов — без почты, соавторства и ключей, автор и коммиттер — noreply.
  Коммит версии `f5c2d26`, метка `v0.1.15` аннотированная «AFO 0.1.15». Сборка GitHub Actions за 3,5 мин — «imports:
  ok», окно собрано, 0 предупреждений QML, «player: ok»; `AFO-Setup-0.1.15.exe` 92,16 МиБ, sha256
  `08d6ab92cb16286695a59c4f0301042227c6a225bcfbd519cfae1ef84d6a75a8` — скачанный файл, `digest` GitHub и `.sha256`
  совпали. Заметки — по-русски (3877 знаков из 4000) и по-английски; известные ограничения — «Выход» в трее, LTX-2.5
  не проверена вживую, черновая модель после установки и для модели, что не помещается, начатые куски после
  перезапуска — с начала, «Ускорить» второй модели ждёт молча, встроенная Intel в мастере с десятками ГБ, ffmpeg
  докачивается. Опубликован последним, `hub.release.latest` видит 0.1.15 с этой sha256 и считает её новее 0.1.14.
- AFO 0.1.16 — 2026-11-17 (`https://github.com/WorBHacker/AFO/releases/tag/v0.1.16`; слово пользователя —
  «Отправляй»): «Исправление после 0.1.15» — пять шагов установки моделей картинок и видео из
  поиска (варианты и «Установить» прямо в поиске, подсветка переключателей, видео в пустой «Студии», слова о памяти,
  граница видеокарты по реально занятой памяти и заголовку кодировщика), «Видеокарты» (встроенной графике — не её
  общая память, первой — карта, на которой работает AFO), `/scenes/` в `.gitignore`. Шаги по разрешениям
  «Доверенного» — 0.1.17. Перед сборкой: весь pytest после последнего кода (без `tests/test_computer.py`) — 1320, все
  прошли; местная сборка — «imports: ok», «player: ok», `AFO-Setup-0.1.16.exe` 92,18 МиБ, sha256
  `5597644b551c8d5639969dc16195926a386cf81205aa341296cba115097ba985`; 12 неотправленных коммитов — без почты,
  соавторства и ключей (единственное «sk-ant-» — поддельный ключ теста), автор и коммиттер — noreply. Коммит версии
  `2d7b990`, метка `v0.1.16` аннотированная «AFO 0.1.16». Сборка GitHub Actions за 4,5 мин — «imports: ok», окно
  собрано, 0 предупреждений QML, «player: ok»; `AFO-Setup-0.1.16.exe` 92,18 МиБ, sha256
  `8cb5b9892982c4e95574843356203876c733896a02dfbc0d99b1a13140812f4d` — скачанный файл, `digest` GitHub и `.sha256`
  совпали. Заметки — `build/dist/release-notes-0.1.16.md`, по-русски (2615 знаков из 4000) и по-английски; известные
  ограничения — «Доверенный» после чтения сайта спрашивает на каждом шаге (0.1.17), вызов инструмента текстом,
  «Выход» в трее, LTX-2.5 и семейства «по расчёту» не проверены вживую, «Ускорить» второй модели ждёт молча, начатые
  куски после перезапуска — с начала, ffmpeg докачивается. Опубликован последним, `hub.release.latest` видит 0.1.16 с
  этой sha256 и считает её новее 0.1.15.
- AFO 0.1.17 — 2026-11-18 (`https://github.com/WorBHacker/AFO/releases/tag/v0.1.17`; слова пользователя — «Собери
  0.1.17», затем «Да, отправляй»): «Исправление после 0.1.16» (закрытые части модели видны до загрузки, честное
  время установки, последний медленный кусок делят свободные соединения) и «Исправление 0.1.17: «Доверенный» по
  правилам» — шаги 1–7 (после чтения сайта — без вопросов; разрушительное — отказ, вопрос только когда модель
  настаивает; данные AFO — никогда; «всегда в проекте» — все правки или все команды; смена режима сразу; слова при
  включении; «Недавно заблокировано» с «Разрешить»). Перед сборкой: весь pytest после последнего кода (без
  `tests/test_computer.py`) — 1333, все прошли (двумя частями); после версии — тесты выпусков, установщика, лицензии
  и имени (25); местная сборка — «imports: ok», окно собрано, 0 предупреждений QML, «player: ok»,
  `AFO-Setup-0.1.17.exe` 92,19 МиБ, sha256 `4fad3777c6127249326f09faea9799252e7fd6f94a27a869df216122fea277d1`; 18
  неотправленных коммитов — без почты, соавторства и ключей, автор и коммиттер — noreply. Ветка
  `claude/afo-new-features-cdbf39` (с влитым `main`) отправлена в `main` перемоткой. Коммит версии `689bb6e`, метка
  `v0.1.17` аннотированная «AFO 0.1.17». Сборка GitHub Actions за 4 мин — «imports: ok», окно собрано, 0
  предупреждений QML, «player: ok»; `AFO-Setup-0.1.17.exe` 92,18 МиБ, sha256
  `0bcf4c94ef663159f996ab1c601b1cd524aed408c86cd2c68ff37733e25c4cd1` — скачанный файл, `digest` GitHub и `.sha256`
  совпали. Заметки — `build/dist/release-notes-0.1.17.md` (в папке ветки), по-русски (2697 знаков из 4000) и
  по-английски; известные ограничения — «Доверенный» решает по правилам, а не моделью (вторая часть — по слову
  пользователя), вызов инструмента текстом, «Выход» в трее, LTX-2.5 и семейства «по расчёту» не проверены вживую,
  «Ускорить» второй модели ждёт молча, начатые куски после перезапуска — с начала, ffmpeg докачивается. Опубликован
  последним, `hub.release.latest` видит 0.1.17 с этой sha256 и считает её новее 0.1.16. Новый «Доверенный» с
  настоящей моделью вживую не проверялся — жалобу в «Стабилизации» закрывает слово пользователя после проверки в
  окне.
- AFO 0.1.18 — 2026-11-19 (`https://github.com/WorBHacker/AFO/releases/tag/v0.1.18`; слова пользователя —
  «выпускай версию 0.1.17.1», на вопрос о номере — «тогда 18 версия но в этой версии исправь это чтобы ПО мог увидеть
  и другие версии. я сделал некоторые изменение после 17 версии их тоже в выпуск добавь», об этапе 53 — «Сейчас, без
  этапа 53», затем «начни выпуск»): этапы 50–52 («Режиссёр», проверка сцен, звук в ролике — из `main` на GitHub) и
  «Исправление после 0.1.17» (суммы, которые прячет Hugging Face; номер выпуска из четырёх чисел). Этап 53 (голос,
  музыка, звуки) — в ветке `claude/afo-new-features-cdbf39`, шаг 53.16 шёл в другой сессии; в 0.1.18 не входит.
  Перед сборкой: весь pytest после последнего кода (без `tests/test_computer.py`, после коммита версии) — 1357, все
  прошли (запущен после полного прогона другой сессии: два сразу мешают тестам со временем); местная сборка —
  «imports: ok», окно собрано, 0 предупреждений QML, «player: ok», `AFO-Setup-0.1.18.exe` 92,28 МиБ, sha256
  `a6a0816cb4acc57085b3e42ab5160cd8ede1b385037e36212d5c5518e40a1f03`; 3 неотправленных коммита — без почты,
  соавторства и ключей, автор и коммиттер — noreply. Коммит версии `4a887b6`, `main` отправлен перемоткой с
  `8407b6a`, метка `v0.1.18` аннотированная «AFO 0.1.18». Сборка GitHub Actions за 3 мин — «imports: ok», окно
  собрано, 0 предупреждений QML, «player: ok»; `AFO-Setup-0.1.18.exe` 92,26 МиБ, sha256
  `cadf0624fd4575f71cc5aff2473408dd07b94a1c7eb9e469eee27a6819ca3dea` — скачанный файл, `digest` GitHub и `.sha256`
  совпали. Заметки — `build/dist/release-notes-0.1.18.md`, по-русски (2409 знаков из 4000) и по-английски; известные
  ограничения — модель видео не держит мелкую геометрию, остаётся последний дубль, проверка удлиняет съёмку, звук —
  только шум сцены, LTX-2.5 и местный режиссёр не проверены вживую, «Доверенный» по правилам, вызов инструмента
  текстом, «Выход» в трее, ffmpeg докачивается. Опубликован последним, `hub.release.latest` на настоящем GitHub видит
  0.1.18 с этой sha256 и считает её новее 0.1.17 — и новым правилом номера, и правилом 0.1.17 (три числа).
  Исправление сумм с настоящим Hugging Face вживую не проверялось — жалобу в «Стабилизации» закрывает слово
  пользователя после «Повторить» в окне.
- AFO 0.1.18.1 — 2026-11-22 (`https://github.com/WorBHacker/AFO/releases/tag/v0.1.18.1`; слова пользователя —
  «Можешь сперва выпустить новую версию ПО со всеми изменениями по версии 0.1.18.1», затем «Да отправляй»): этапы
  53–59, 61 и 62 (голос, музыка и звуки; «Улучшить ролик»; LoRA и камера; движки на PyTorch; губы под голос; замена
  предмета и фона, дорисовка краёв; видео по видео; «Архитектор + исполнитель»; предупреждение о некоммерческой
  лицензии) и «Стабилизация», часть 1 (шаги 1–6), с пунктом 57.5 — 82 коммита после 0.1.18. Этап 45 начат (разбор
  без кода, три вопроса пользователю) и ждёт ответов — в выпуск не входит. Всё неотправленное было в этой ветке:
  `origin/main` `e3d0383` — её предок, местный `main` и другие ветки ничего сверх неё не держат. Перед сборкой: весь
  pytest (без `tests/test_computer.py`) — 1419 из 1423 за 45 мин. `test_paths` и `test_search[ripgrep]` падают
  только в рабочей копии; `test_tuning_by_hand_waits_for_the_card_and_gives_way_to_a_chat` и
  `test_a_chat_that_begins_stops_tuning_by_hand_and_it_goes_on_after` — тест принимал программу пользователя
  `E:\…\app\server.py` за свою подставную: `stand_ins()` теперь берёт только `llama.cpp/server.py` в папке pytest
  (`1a92e8a`), оба прошли. После версии упал `test_a_release_of_four_numbers_is_seen`: «следующий выпуск» он
  собирал как 0.1.18.1.1 — пять чисел; теперь три числа получают четвёртое, а у четырёх растёт последнее (`37c7ecf`);
  тесты выпусков, установщика, лицензии и имени — 26, все прошли. Местная сборка — «imports: ok», окно собрано, 0
  предупреждений QML, «player: ok», `AFO-Setup-0.1.18.1.exe` 95,14 МиБ (больше на образцы голосов диктора в
  `hub/voices`), sha256 `db508dbfb06f18695c6dba1b53270be1c580abf2f71f376ffaa14995c0279697`; llama.cpp — прежняя
  b11899. 11 неотправленных коммитов — без почты, соавторства и ключей, автор и коммиттер — noreply. Коммит версии
  `cbaf1f9`, `main` отправлен перемоткой с `e3d0383`, метка `v0.1.18.1` аннотированная «AFO 0.1.18.1». Сборка GitHub
  Actions за 4,5 мин — «imports: ok», окно собрано, 0 предупреждений QML, «player: ok»; `AFO-Setup-0.1.18.1.exe`
  95,14 МиБ, sha256 `7b8e22c59779c2adee89fcf2d2203e1c2fd19bae209f17bffee10749a1bb01d2` — скачанный файл, `digest`
  GitHub и `.sha256` совпали. Заметки — `build/dist/release-notes-0.1.18.1.md`, по-русски (3609 знаков из 4000) и
  по-английски; известные ограничения — «Губы под голос» вживую не проверены и MuseTalk некоммерческая, «Перерисовать
  всё» держит очертания кадра, «Камера» только 832 × 480, «Заменить фон» иногда трогает человека, улучшение занимает
  почти всю карту на 16 ГБ, LTX-2.5 и местный режиссёр не проверены вживую, «Доверенный» по правилам, «Выход» в трее,
  ffmpeg докачивается. Опубликован последним, `hub.release.latest` на настоящем GitHub видит 0.1.18.1 с этой sha256 и
  считает её новее 0.1.18; правило 0.1.17 (три числа) этот выпуск не видит — 0.1.17 и раньше обновляются вручную
  (известно с 0.1.18).
- AFO 0.1.18.2 — 2026-11-26 (`https://github.com/WorBHacker/AFO/releases/tag/v0.1.18.2`; слова пользователя — «да
  отправь и с обнови программу на 0,1,18,2», об этапе 45 — «Сначала проверить Strata», о занятой его моделью
  видеокарте — «Подожди», затем «Начни»): этап 45 (Strata: сканер ставит её сам, модели Qwen3.8-Flash-Next через
  неё, их настройки в листе модели; README) с живой проверкой 45.5 и тремя её исправлениями, «Стабилизация», порция
  2 (подбор и «Ускорить», шаги 1–7), удаление из «Студии» — 28 коммитов после 0.1.18.1. Всё неотправленное было в
  этой ветке: `origin/main` `4788184` — её предок, местный `main` и другие ветки ничего сверх неё не держат. Перед
  сборкой: весь pytest (без `tests/test_computer.py`) — 1447 из 1450. `test_paths` и `test_search[ripgrep]` падают
  только в рабочей копии; `test_director.py::test_a_film_is_filmed_scene_after_scene_and_the_card_is_kept_between`
  смотрел на видеокарту в то мгновение, когда фильм уже «готов», а обработчик «Студии» ещё не отдал её после
  последней сцены (отдельно — 5 из 5): тест ждёт до 5 с, все 10 тестов «Режиссёра» прошли. После версии — тесты
  выпусков, установщика, лицензии и имени, 26 из 26. Местная сборка — «imports: ok», окно собрано, 0 предупреждений
  QML, «player: ok», `AFO-Setup-0.1.18.2.exe` 95,2 МиБ, sha256
  `52da0d675c7a5a036410bf6f5a178e6444300105f58df40e7db3ea7c174c7850`; llama.cpp — прежняя b11899. 15 неотправленных
  коммитов — без почты, соавторства и ключей, автор и коммиттер — noreply. Коммит версии `04f9697`, `main` и ветка
  отправлены перемоткой с `4788184` и `8f366fd`, метка `v0.1.18.2` аннотированная «AFO 0.1.18.2». Сборка GitHub
  Actions за 4,5 мин — «imports: ok», окно собрано, 0 предупреждений QML, «player: ok»; `AFO-Setup-0.1.18.2.exe`
  95,19 МиБ, sha256 `3b0bd00807e4a521735766797cfbd7342ef0d41d0dbda3b57d57d6456ea038f8` — скачанный файл, `digest`
  GitHub и `.sha256` совпали. Заметки — `build/dist/release-notes-0.1.18.2.md`, по-русски (3061 знак из 4000) и
  по-английски; известные ограничения — чужая модель на видеокарте может оборвать пробу Strata, Strata закреплена на
  0.2.18 и слой угадывания качается для каждой модели, «Губы под голос» вживую не проверены и MuseTalk
  некоммерческая, LTX-2.5 и местный режиссёр не проверены вживую, «Доверенный» по правилам, «Выход» в трее, ffmpeg
  докачивается. Опубликован последним, `hub.release.latest` на настоящем GitHub видит 0.1.18.2 с этой sha256 и считает
  её новее 0.1.18.1 и 0.1.18.
- AFO 0.1.18.5 — 2026-12-04 (`https://github.com/WorBHacker/AFO/releases/tag/v0.1.18.5`; слово пользователя —
  «теперь выпусти новую версию 18,5»; номер — его, 0.1.18.3 и 0.1.18.4 не выходили): исправления аудита внутренних
  ошибок ВО1–ВО67 — все десять частей и шаги 1.2 и 1.5, «Стабилизация», порции 3–10 (порция 10 перенесена из
  `claude/afo-new-features-cdbf39`) — 145 коммитов с кодом после 0.1.18.2, 187 всего. План для macOS — только в
  документах. Всё неотправленное было в этой ветке: `origin/main` `59469ef` — её вершина; другие ветки держат сверх
  `main` только записи аудитов (режимы агентов, чатов, проектов, «Студии», настройки) и прежние коммиты порции 10,
  перенесённые в `main` по содержанию; других сессий за работой нет. Перед сборкой: весь pytest после последнего кода
  (2026-12-03, после переноса порции 10, без `tests/test_computer.py`) — 1731 прошли, 1 пропущен, упавших нет; после
  него — только документы. После версии — тесты выпусков, установщика, лицензии и имени (имя проверяется и в
  TechDoc.md с планом для macOS), 26 из 26. Местная сборка — «imports: ok», окно собрано, 0 предупреждений QML,
  «player: ok», `AFO-Setup-0.1.18.5.exe` 95,52 МиБ, sha256
  `aed371bcbd1dd77cd8fa75eb8e1206ab79cb2c089346c040ab07614e31b78dd8`; llama.cpp — прежняя b11899, новая сборка не
  проверялась. 2 неотправленных коммита — без почты, соавторства и ключей, автор и коммиттер — noreply. Коммит версии
  `b0ae566`, `main` и ветка отправлены перемоткой с `59469ef` до `c6305f8` (с ним — поправка «не отправлен» у порции
  10), метка `v0.1.18.5` аннотированная «AFO 0.1.18.5». Сборка GitHub Actions за 3 мин 40 с — «imports: ok», окно
  собрано, 0 предупреждений QML, «player: ok»; `AFO-Setup-0.1.18.5.exe` 95,51 МиБ, sha256
  `f3db1dda1e29cc66ba5f9d4aab319f07ea5643cf00bbe5a428cedddee5798e84` — скачанный файл, `digest` GitHub и `.sha256`
  совпали. Заметки — `build/dist/release-notes-0.1.18.5.md`, по-русски (3811 знаков из 4000) и по-английски;
  известные ограничения — почта, Telegram, Claude Code и Gemini после исправлений вживую не проверялись (вопрос 8),
  «Губы под голос», LTX-2.5 и местный режиссёр не проверены вживую, MuseTalk некоммерческая, Strata закреплена на
  0.2.18, «Доверенный» по правилам, «Выход» в трее, ffmpeg докачивается. Опубликован последним, `hub.release.latest`
  на настоящем GitHub видит 0.1.18.5 с этой sha256 и считает её новее 0.1.18.2, 0.1.18.1 и 0.1.18.

## Суть проекта

AFO — локальная ИИ-экосистема для Windows, публичный репозиторий, лицензия GNU GPL 3. Модели работают на компьютере
пользователя; облачные подключаются по его ключам.

- **Хаб** (`hub/`) — один фоновый процесс на `127.0.0.1:8765` (порт занят другой программой — на следующем свободном,
  адрес в `data/hub.json`, 43.9), живёт и после закрытия окна. Владеет проектами,
  терминалами, процессами, моделями, агентами, разрешениями. API: HTTP и WebSocket под `/v1`. База — SQLite `hub.db`
  в папке данных, схема — нумерованные миграции. События идут через шину `hub/events.py`.
- **Окно** (`app/`) — PySide6 и QML, рисует процессор: видеокарта остаётся моделям. Логика — `app/ui/controller.py`,
  связь с хабом — `app/hub_client.py`. Запускает хаб, если его нет.
- **Модели** — шлюз `hub/gateway/`: локальные через llama-swap (конфиг `config.yaml`), Anthropic, OpenAI, Gemini,
  DeepSeek, OpenRouter, Vertex AI, Claude Code. На видеокарте одна модель за раз.
- **Что умеет**: чаты; проекты с редактором, git и терминалами; режим «Цель» — работа до результата под судьёй;
  автономный агент с режимами «Каждый шаг», «Сначала план», «Авто», «Полный» и управлением окнами разрешённых
  программ; координатор с пакетами задач; «Песочница»; очередь разрешений; бюджеты; MCP; картинки и видео; установка
  моделей; обновление самой AFO.
- **Снаружи подключаются** VS Code (`vscode/`), Claude Code и агенты по MCP.

Стек: Python 3.14, FastAPI, PySide6, SQLite, pytest, ruff (длина строки 120). Исходный язык интерфейса — русский:
русский текст в коде (`tr()`, `plural()`, `qsTr()`) — это ключ каталога `common/locale/en.json`.

Команды: окно — `python -m app`; хаб — `python -m hub`, остановка — `python -m hub stop`; новые тексты —
`PYTHONIOENCODING=utf-8 python -m common.i18n_catalog --sync`, затем английский в каталоге; установщик —
`python -m installer.build`.

## Правила работы

Других рабочих документов в проекте нет. Не ищи `ARCHITECTURE.md`, `journal.md`, `problems.md`, `API.md`.
`README.md`, `README.en.md` и `PRIVACY.md` — для людей и SignPath: для работы их не читай, но и не удаляй, тесты
проверяют в них политику подписи кода. Пометки в комментариях
кода вроде `D44`, `Q26`, `stage 11.1` и ссылки на эти файлы — следы прежних документов: смысл бери из кода рядом.

### Правило 1. В первом ответе новой сессии — никакого кода

Даже если просят «реализуй». Первый ответ — только разведка по реальным файлам: найди их по карте, прочитай и выпиши:

- кто владеет записью (файл, таблица `hub.db`);
- где блокировки и очереди;
- какие события уходят в шину `hub/events.py`;
- какие краевые случаи возникнут при параллельном запуске.

Пример: задача — синхронизировать правку `config.yaml`. Читаешь `hub/llama_config.py`, `hub/tuning.py`,
`hub/model_install.py` и выписываешь: кто пишет файл, что будет, если замер и установка запустятся одновременно. Код —
только после этого и по слову пользователя.

### Правило 2. Контекст — только под задачу

Нужны: текст задачи словами пользователя, сигнатуры и модели данных затронутых компонентов, код модулей, которые
участвуют во взаимодействии. Норма: **1 задача = 2–3 файла кода + 1 падающий тест**. Больше — раздели задачу.

### Правило 3. Сначала настоящий процесс, потом подмены

Тест сначала должен упасть на старом коде, и упасть по существу, а не из-за отсутствующего имени.

- Терминалы (`hub/terminals.py`): тест запускает настоящий ConPTY, хотя бы `cmd.exe /c echo test`.
- Конфиги (`hub/llama_config.py`): тест пишет файл на диск во временную папку, читает его параллельным потоком,
  проверяет YAML и структуру.
- Взаимодействие модулей: тест — в сквозном `tests/test_together.py`, а не в изолированном файле.
- Окно: настоящий QML без экрана (`QT_QPA_PLATFORM=offscreen`, `QuickApp`, `grabWindow`), как в
  `tests/test_ui_bounds.py`.

Подмены допустимы только там, где настоящее нельзя: облачные сервисы и `claude` — `tests/fake_*.py`. Настоящие модели и
llama-swap — только по слову пользователя. `tests/test_computer.py` управляет настоящими окнами, на компьютере
пользователя его не запускать.

### Правило 4. Чек-лист перед каждым коммитом

1. Разделяемые ресурсы — `config.yaml`, `hub.db`, очередь видеокарты (`hub/agents.py`, пробный запуск
   `hub/model_install.py`, замеры `hub/tuning.py`): кто ещё их трогает и что будет при параллельном доступе?
2. Нет блокирующих вызовов в `async`-коде хаба и в потоке окна (для окна — `app/tasks.py`)?
3. Файлы, потоки, процессы закрываются в `finally` или `with`?
4. Прошли `ruff check hub tests app`, `ruff format --check hub tests app` и тесты затронутых **и смежных** модулей? Весь
   набор — `pytest --ignore=tests/test_computer.py` — один раз в конце этапа.
5. Файл добавлен, удалён или сменил назначение — строка в карте этого файла обновлена в том же коммите?

### Правило 5. Жалоба пользователя — в «Стабилизацию» в тот же день

Слово пользователя 2026-11-17: любая жалоба пользователя в тот же день записывается в «Стабилизацию» его словами и с
датой. Пункт закрывается (✓) только его словом, после того как он проверил исправление в окне: коммит и прошедшие
тесты пункт не закрывают.

### Запреты

- В GitHub — только по слову пользователя. Тег выпуска аннотированный: `git tag -a -m "AFO X.Y.Z"`; отправленный тег
  не заменяют.
- В коммитах и PR нет строки соавтора Claude. Личную почту пользователя не писать в репозиторий.
- Новый этап начинается только по слову пользователя.
- `data/` пользователя — только чтение, его чаты не читать: поведение модели воспроизводи на стенде.
- Перед настоящими моделями проверь `nvidia-smi`: карта может быть занята игрой.
- На живой проверке смотри сам результат, а не только время и «готово»: у видео — число кадров в файле, меняются ли
  они, средний кадр глазами; у картинки — саму картинку (48.8: LTX снимал белым, замер записал только время).
- Хаб, запущенный вручную, — только с изоляцией как в `isolated_data_dir` из `tests/conftest.py`, иначе он запустит
  llama-swap пользователя.
- Пользователю отвечай по-русски.
- Ты полностью владеешь кодовой базой: если новая фича требует рефакторинга существующих модулей ради чистоты
  архитектуры — рефактори их сразу, не оставляй костылей
