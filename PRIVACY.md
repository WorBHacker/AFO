# Privacy

English · [Русский](#по-русски)

AFO runs on your own computer. It has no account and no server of its own, and no telemetry or analytics: its author
receives nothing from it.

## What stays on your computer

- Chats, projects, settings, memory, logs and the database — in AFO's data folder (`%LOCALAPPDATA%\AFO\data` when
  installed). The uninstaller asks whether to delete them.
- API keys, tokens and passwords — in the Windows Credential Manager. The window only sees whether a key is set; keys
  and tokens are masked in what models see and in the logs.
- The hub listens on this computer only (`127.0.0.1`). Another program (VS Code, an MCP client) needs a token you
  create for it.

## What leaves it — to services you choose, with your own keys and accounts

Each of these services works under its own privacy policy.

- **Cloud models** — [Anthropic](https://www.anthropic.com/legal/privacy),
  [OpenAI](https://openai.com/policies/privacy-policy), [Google Gemini](https://policies.google.com/privacy),
  [DeepSeek](https://cdn.deepseek.com/policies/en-US/deepseek-privacy-policy.html),
  [OpenRouter](https://openrouter.ai/privacy). When you choose one, the conversation, the files you attach and what its
  tools read go to that provider. A project's files go to a cloud model only if you allowed it for that project (off
  by default); mail is read by local models only. With a key set, the hub also asks the provider for its list of
  models. With «Hide personal data from the cloud» on (off by default), names, addresses, phones, e-mail addresses
  and documents' and accounts' numbers go to a cloud model as labels and the table of what they stand for stays on
  your computer; names and addresses are found by a local model. It does not find everything, and pictures are not
  checked: the chat's inspector shows what went.
- **Claude Code** — AFO runs your own `claude` program, which talks to Anthropic under your subscription or key.
- **ChatGPT subscription** — when OpenAI's Codex is installed and you are signed in to it, AFO runs it and offers the
  models of your ChatGPT plan; what goes to a cloud model goes to OpenAI under that account. AFO does not read the
  sign-in. By default OpenAI may train its models on the conversations of personal accounts; you turn that off in
  ChatGPT, Settings → Data controls. The hub asks Codex for its models and your limits when it starts.
- **Web search and web pages** — when a model searches, the query goes to the engine you connected
  ([SearXNG](https://docs.searxng.org) at your address, [Tavily](https://www.tavily.com/privacy) or
  [Brave Search](https://search.brave.com/help/privacy-policy) with your key); when it reads a page, the address is
  fetched.
- **Telegram** ([privacy](https://telegram.org/privacy)) — if you link your own bot: requests for approval, an
  agent's questions and finished tasks go to your chat; what you write to the bot is a question to the chat
  «Telegram» in AFO, and its answer, with the pictures and videos it made, comes back; «/do» gives an agent a task and
  its plan and report come back. A file or a voice message you send is fetched from Telegram; a voice message is
  heard on your computer. Everything the bot says is on Telegram's servers: for a chat or a task with a project not
  allowed to the cloud — and for everything, with «Only notices to Telegram» on (Connections) — the message says
  only that something waits or is ready, without its words.
- **Mail** — if you connect a mailbox, AFO talks to your mail server (IMAP and SMTP). Letters are read only by a
  local model unless you open the mailbox to cloud models in «Каталог подключений».
- **Calendar** — if you paste your calendar's private iCal link (Google, Outlook, iCloud), AFO fetches that file from
  its address, at most once in five minutes. The link is kept in Windows Credential Manager; the events are read only
  by a local model unless you open the calendar to cloud models.
- **MCP servers you add** — whatever the models send to them. A server of «Каталог подключений» is fetched when you
  connect it, its version pinned: «Git» from PyPI by uv, «Браузер» from npm by Node.js's npx.
- **Hugging Face** ([privacy](https://huggingface.co/privacy)) and **GitHub**
  ([privacy](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement)) — the models,
  engines and tools you download, and «Check the system», which looks whether they can be reached.

## What AFO does by itself

- **Updates** — a minute after the hub starts and then every 12 hours, it asks GitHub for AFO's latest release.
  Nothing about you is sent beyond what any web request carries (your IP address). Turn it off in Settings → About:
  «Check for updates by itself».
- **ripgrep** — the search tool; if it is missing, the hub downloads it from GitHub once.

## Logs for support

«Collect logs for support» makes an archive on your computer, with keys and tokens taken out. It goes nowhere unless
you send it to someone.

## Questions

[GitHub issues](https://github.com/WorBHacker/AFO/issues).

---

## По-русски

AFO работает на вашем компьютере. У программы нет учётной записи и своего сервера, нет телеметрии и аналитики: её
автор не получает от неё ничего.

**Что остаётся на компьютере.** Разговоры, проекты, настройки, память, журналы и база — в папке данных AFO
(`%LOCALAPPDATA%\AFO\data` у установленной программы); при удалении программа спрашивает, удалить ли их. Ключи API,
токены и пароли — в диспетчере учётных данных Windows: окно видит только, задан ли ключ; в том, что видят модели, и в
журналах ключи и токены закрыты. Хаб слушает только этот компьютер (`127.0.0.1`); другой программе (VS Code, клиенту
MCP) нужен токен, который вы для неё создаёте.

**Что уходит — в сервисы, которые выбираете вы, с вашими ключами и учётными записями** (у каждого — своё заявление о
приватности, ссылки — выше):

- облачные модели — Anthropic, OpenAI, Google Gemini, DeepSeek, OpenRouter: когда вы выбираете такую модель, ей
  уходят разговор, приложенные файлы и то, что прочли её инструменты. Файлы проекта — только если вы разрешили облако
  этому проекту (по умолчанию нет); почту читают только локальные модели. С заданным ключом хаб ещё спрашивает у
  поставщика список его моделей;
- Claude Code — AFO запускает вашу программу `claude`, она работает с Anthropic по вашей подписке или ключу;
- подписка ChatGPT — если установлена программа Codex от OpenAI и вы в неё вошли, AFO запускает её и предлагает модели
  вашего плана: то, что уходит облачной модели, уходит в OpenAI под этой учётной записью. Вход AFO не читает. По
  умолчанию OpenAI может учить свои модели на разговорах личных учётных записей — это выключается в ChatGPT: Настройки →
  Управление данными. Список моделей и лимиты хаб спрашивает у Codex при запуске;
- поиск и страницы в интернете — запрос уходит в подключённый вами поисковик (SearXNG по вашему адресу, Tavily или
  Brave Search с вашим ключом); страница, которую читает модель, скачивается по её адресу;
- Telegram — если вы привязали своего бота: запросы подтверждения, вопросы агента и законченные задачи приходят в
  ваш чат; то, что вы пишете боту, — вопрос в чат «Telegram» в AFO, ответ с картинками и роликами, которые он сделал,
  приходит обратно; «/do» ставит задачу агенту, его план и отчёт приходят обратно. Файл или голосовое, которое вы
  прислали, AFO берёт у Telegram; голосовое распознаётся на вашем компьютере. Всё, что пишет бот, лежит на серверах
  Telegram: у чата или задачи с проектом без облака — и у всего, если включено «В Telegram только уведомления»
  («Подключения»), — только что что-то ждёт или готово, без слов;
- почта — если подключить ящик, AFO работает с вашим почтовым сервером (IMAP и SMTP); письма читает только
  локальная модель, пока вы не откроете почту облачным моделям в «Каталоге подключений»;
- календарь — если вставить закрытую ссылку календаря в формате iCal (Google, Outlook, iCloud), AFO скачивает этот
  файл по её адресу не чаще раза в пять минут; ссылка хранится в диспетчере учётных данных Windows, события читает
  только локальная модель, пока вы не откроете календарь облачным моделям;
- серверы MCP, которые вы добавили, — то, что им передают модели; сервер из «Каталога подключений» скачивается при
  подключении, с закреплённой версией: «Git» — из PyPI через uv, «Браузер» — из npm через npx от Node.js;
- Hugging Face и GitHub — модели, движки и инструменты, которые вы скачиваете, и «Проверить систему», которая смотрит,
  доступны ли они.

**Что AFO делает сам.** Обновления: через минуту после старта хаба и затем раз в 12 часов он спрашивает у GitHub
последний выпуск AFO; о вас не уходит ничего сверх того, что несёт любой запрос в интернет (ваш IP-адрес). Выключается в
«Настройки → О программе»: «Проверять обновления сами». ripgrep (инструмент поиска): если его нет, хаб один раз скачивает
его с GitHub.

**Журналы для поддержки.** «Собрать журналы для поддержки» делает архив на вашем компьютере, без ключей и токенов. Он
никуда не уходит, пока вы сами его кому-нибудь не отправите.

**Вопросы** — [GitHub issues](https://github.com/WorBHacker/AFO/issues).
