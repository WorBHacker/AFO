# Базовый прогон тестов на Windows — 2026-12-11

Задача С1 из аудита 2026-12-11. Аудит шёл на Linux и дошёл до 27% набора: 564 прошли, 51 упал, 2 ошибки.
Падения пришлись на команды, агентов, цели, «Режиссёра» и ffmpeg. Здесь тот же набор прогнан целиком на Windows-ПК
владельца, чтобы отделить настоящие баги от особенностей системы. Код не менялся.

## Что и как прогнано

- Код: `main` на `81cf2fd0` (2026-12-11 02:37, «Д15.10: the whole run in the records…»), отдельная копия (git worktree)
  в ветке `claude/test-baseline-2026-12`.
- Команда — как в TechDoc, правило 4: `pytest --ignore=tests/test_computer.py`. Из `pyproject.toml` к ней добавлено
  `-q -m 'not stress'`: 19 тестов нагрузочного стенда не выбраны. Ещё добавлены `-p no:cacheprovider`, `-rfE`,
  `--junitxml`, `--durations=40` — на результат не влияют.
- Python 3.14.7, pytest 9.1.1, PySide6 6.12.0, fastapi 0.162.0 — `.venv` основной копии, версии из `requirements.lock`
  (он с тех пор не менялся).
- `PYTHONPATH` — на корень этой копии. В `.venv` AFO стоит «по ссылке» (`pip install -e`) на основную копию
  `D:\AI model\LocalChat`, а она на 886 коммитов позади `main`. Без `PYTHONPATH` процессы, которые тесты запускают
  сами (`python -c "from hub…"` с другой рабочей папкой), брали бы старый код оттуда.
- ПК: Windows 11 Pro 10.0.26300, Intel Core Ultra 9 285, 63 ГБ памяти.
- Во время прогона работали: окно AFO владельца с его хабом (из основной копии), его llama-swap на 8080, стенд другого
  сеанса (`D:\AFO-stand48\test1210\hub_test.py`, llama-swap на 8799, окно `-m app`). Полный прогон другого сеанса (ветка
  mac) закончился до начала этого: два прогона рядом дают ложные падения по времени.
- Время: 13:30–15:11, 1 ч 41 мин.

## Итог

| Прогон | Собрано | Прошли | Упали | Ошибки | Пропущены | Не выбраны (stress) |
|---|---|---|---|---|---|---|
| весь набор, 13:30–15:11 | 2412 | 2384 | 1 | 0 | 27 | 19 |
| весь `tests/test_ui.py` ещё раз, 15:14–15:26 | 420 | 419 | 1 | 0 | 0 | — |

`tests/test_computer.py` не запускался: он управляет настоящими окнами, на ПК владельца его не гоняют (TechDoc,
правило 3). Второй прогон — весь файл, где было падение: проверка, повторится ли оно среди соседних тестов. Оно не
повторилось, зато упал другой тест того же файла.

**Настоящих багов не найдено.** Оба падения — плавающие тесты окна, оба зависят от времени. Падений из-за окружения
нет (пропуски по окружению — ниже).

## Падения

| Тест | Причина (одна строка) | Тип | Где упал | Повторы отдельно |
|---|---|---|---|---|
| `tests/test_ui.py::test_the_sidebar_is_as_wide_as_dragged` | Ждёт фиксированные 400 мс, а ширина вкладки режима — анимация 200 мс; под нагрузкой анимация не успела. | плавающий | весь набор; во втором прогоне `test_ui.py` прошёл | 3 из 3 прошли |
| `tests/test_ui.py::test_some_of_a_list_is_chosen_by_one_tick_its_check_in_the_middle` | Галочку на карточке одобрения меряет сразу после показа карточки, не дождавшись её анимаций; середина галочки ушла на 0,36 точки при пределе 0,33. | плавающий, уже известен (`DirectorIssues.md`, проблема 223) | весь `test_ui.py`; в полном наборе прошёл | 3 из 3 прошли |

Повторы — три отдельных запуска pytest с одним упавшим тестом (время — всего запуска, со стартом pytest):

| Тест | 1 | 2 | 3 |
|---|---|---|---|
| `test_the_sidebar_is_as_wide_as_dragged` | прошёл, 27,2 с | прошёл, 11,7 с | прошёл, 11,0 с |
| `test_some_of_a_list_is_chosen_by_one_tick_its_check_in_the_middle` | прошёл, 7,0 с | прошёл, 7,2 с | прошёл, 7,4 с |

### `test_the_sidebar_is_as_wide_as_dragged`

`AssertionError: {'chats': 68.48, 'projects': 54.15, 'agent': 65.21, 'studio': 54.15}` — проверка «невыбранные
вкладки одной ширины» (`max(others) - min(others) < 1`, `tests/test_ui.py:15725`) при выбранных «Чатах» сразу после
«Агента». Тест выбирает режим и ждёт `QTest.qWait(2 * MOVES["normal"])` = 400 мс (строка 15708). Ширина вкладки в
`app/ui/qml/Sidebar.qml` (строки 101–104) меняется анимацией `Behavior on width` за `Theme.move.normal` = 200 мс. На
снимке обе вкладки были в середине пути: «Агент» закрывалась (65,2, а должна 54,2), «Чаты» открывалась (68,5 — ещё не
на 20 шире остальных). Сам тест идёт 2–3 с. В полном прогоне ветки mac (другой сеанс, у ветки свой `Sidebar.qml`) в
тот же день упал и этот тест, так что падение под нагрузкой не единичное. В «Стабилизации» и в `DirectorIssues.md`
его нет. Как починить (не сделано, задача С1 код не меняет): ждать, пока ширины вкладок перестанут меняться, со
сроком, а не фиксированные 400 мс.

### `test_some_of_a_list_is_chosen_by_one_tick_its_check_in_the_middle`

`AssertionError: {'approvalHunk_0': (-0.03, 0.36), 'examJudge': (-0.08, 0.08), …}` — середина галочки первой правки на
карточке одобрения стоит на 0,36 точки ниже середины квадрата, предел — 0,33 (`tests/test_ui.py:23105`). Галочку тест
меряет (`tick_ink_offset`, снимок окна) сразу, как только строка правки появилась (строки 23052–23060). Карточка в это
время может ещё двигаться: баннер выезжает `Translate y` за 320 мс (`ApprovalBanner.qml:24`), блок правок растёт
`Behavior on height` за 200 мс (`ApprovalCard.qml:217`). Квадрат на дробной позиции даёт сдвиг до полуточки. Это
вероятная причина, по коду, а не замером. Тест уже записан как падающий от нагрузки: `DirectorIssues.md`, проблема
223 «Три теста окна падают от нагрузки, а не от ошибки». В TechDoc (этап 63, строка 11753) сказано, что она идёт «в
«Стабилизацию»», но в самом списке «Стабилизации» (строки 2508–4304) пункта о ней нет. Решение, записанное в проблеме
223, — «ждать события, а не времени».

## Пропущенные (27)

Все пропуски — по системе или окружению, не по коду:

- 20 — только для Mac: `test_agent_tools.py` (1), `test_autostart.py` (2), `test_claude_code.py` (1),
  `test_code_editor.py` (1), `test_guard.py` (1), `test_i18n.py` (1), `test_paths.py` (2), `test_processes.py` (1),
  `test_shellpath.py` (4), `test_terminals.py` (5), `test_watch.py` (1).
- 3 — варианты не для Windows, у Windows здесь свой путь: сессия и группа процессов POSIX
  (`test_autostart.py::test_llama_swap_starts_in_a_session_of_its_own`,
  `test_mcp_stdio.py::test_the_hub_outlives_the_process_group_it_was_started_in` — его Windows-пару, задание Windows
  (job), проверяет соседний тест, он прошёл), хаб без pywinpty
  (`test_entry_points.py::test_the_hub_imports_where_there_is_no_pywinpty` — на Windows терминалы идут через ConPTY,
  pywinpty там нужен всегда).
- 4 — `tests/test_search.py`, вариант с ripgrep: в новой копии нет `tools/ripgrep` (папка в `.gitignore`, в основной
  копии она есть). С ripgrep, скопированным из основной копии, `tests/test_search.py` прошёл целиком: 8 из 8.

## Сравнение с аудитом на Linux

Аудит дошёл до 27% — это примерно первые 650 тестов по порядку файлов, до `tests/test_goals.py` включительно. На
Windows эти файлы — 680 тестов — прошли все, кроме 7 пропусков по системе из списка выше:

| Область аудита | Файл | Windows |
|---|---|---|
| команды | `tests/test_commands.py` | 10 из 10 |
| агенты | `tests/test_agents.py` | 47 из 47 |
| агенты | `tests/test_agent_tools.py` | 22 из 22 (+1 пропуск: Mac) |
| цели | `tests/test_goals.py` | 60 из 60 |
| цели | `tests/test_goal_ui.py` | 6 из 6 |
| «Режиссёр» | `tests/test_director.py` | 32 из 32 |
| ffmpeg | `tests/test_ffmpeg.py` | 15 из 15 |

Вывод: 51 падение и 2 ошибки аудита на Windows не повторяются. Значит, они связаны с Linux или с окружением
аудита, а не с ошибками `main` на Windows.
Поимённого списка падений аудита в этой задаче не было, поэтому сравнение идёт по файлам, а не по тестам. Linux не
входит в цели AFO (Windows и macOS). Касаются ли эти падения Mac, решает прогон ветки mac на самом Mac, не этот.

## Сравнение со «Стабилизацией» (TechDoc)

В этом прогоне прошли все тесты, которые открытые пункты «Стабилизации» называют упавшими или плавающими:

| Пункт «Стабилизации» (строка TechDoc) | Тест | Здесь |
|---|---|---|
| 2518 — второе «Добавить файл…» без задания | `test_an_ollama_model_is_named_by_ollama_not_by_its_file` | прошёл |
| 2521 — найдено при 53.9, пауза окна 0,255 с | `test_the_models_sheet_answers_at_once_while_the_hub_is_slow` | прошёл |
| 2524 — найдено при 53.16, проба остаётся «ждёт» | `test_unload_puts_a_trial_off_and_the_persons_unattended_work_waits_for_them` | прошёл |
| 3520, 3524 — плавающее 0.1.15, второй замер | `test_unload_stops_tuning_and_it_waits_while_the_card_is_the_persons` | прошёл |
| 3646 — полный прогон 0.1.16 | `test_dxgi_sees_the_cards_the_registry_knows` | прошёл |
| 3901 — плавающее, порция 3 | `test_a_paused_download_goes_on_where_its_part_already_took_the_room` | прошёл |
| 3907 — плавающее, порция 3 | `test_folders_and_sites_for_the_agent_in_the_window` | прошёл |
| 3912 — плавающее, порция 4 | `test_the_card_names_what_always_covers_and_says_the_chat_read_others_text` | прошёл |

Тесты, которые чинили или проверяли в остальных пунктах списка (порции 9 и 10, пункты аудитов, жалоба 2026-12-04 об
игре), тоже прошли. Три падения последнего полного прогона из Design.md (Д15.10) здесь тоже прошли:
`test_only_the_object_clicked_on_a_frame_is_kept_by_clicks`,
`test_the_trees_rail_drawn_by_direct3d_is_one_line_with_no_dot_at_the_rows_joints` и тест шага работы в `test_ui.py`
(Д15.9: в `test_ui.py` полного прогона упал только тест боковой панели).

Тесты, которые `DirectorIssues.md` называет плавающими, прошли:
`test_only_the_object_clicked_on_a_frame_is_kept_by_clicks` и
`test_a_long_answer_without_code_streams_a_piece_a_paragraph` (проблема 223; оба — в обоих прогонах),
`test_an_unlinked_chat_takes_its_requests_messages_with_it` (проблема 200, «падает через раз»; в полном прогоне). Третий тест проблемы
223, «одна галочка», упал во втором прогоне — см. «Падения».

Чего в «Стабилизации» нет:

- `test_the_sidebar_is_as_wide_as_dragged` — новый плавающий тест. Нет ни в «Стабилизации», ни в `DirectorIssues.md`;
  Design.md упоминает его только как тест пункта Д3.3 (строка 771).
- проблема 223 `DirectorIssues.md` (с тестом «одна галочка») — этап 63 в TechDoc говорит, что она идёт в
  «Стабилизацию», но пункта в списке нет.

## Замечено по пути (не чинилось)

- 15 предупреждений `StarletteDeprecationWarning: You should not use the 'timeout' argument with the TestClient` —
  `app/hub_client.py:109` и `:133`, в `test_app_client.py`, `test_director.py`, `test_enhance.py`, `test_sound.py`.
  Тестам не мешает. Если Starlette уберёт аргумент совсем, эти тесты сломаются.
- Новая копия (worktree) с общим `.venv` молча берёт код основной копии там, где тесты запускают процессы из другой
  папки. Обход — `PYTHONPATH`, как описано выше.

## Самые долгие файлы

`test_ui.py` 828 с, `test_together.py` 719 с, `test_goals.py` 473 с, `test_sound.py` 454 с, `test_tuning.py` 437 с,
`test_model_install.py` 379 с. Самый долгий тест —
`test_ui.py::test_every_popup_and_sheet_stays_inside_a_small_window`, 77,7 с.
