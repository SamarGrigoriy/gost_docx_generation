# INTERFACES — внутренний контракт модулей (для согласованной сборки)

Корень проекта: `/home/gsamarin/docx_gen/gost-generator/`
Стиль: stdlib-only, аннотации типов на публичных функциях, docstrings на русском,
без TODO/заглушек, файлы > 600 строк разбивать. `app/core` и `app/cli.py` НЕ импортируют
`app.ui` / `customtkinter`.

Иерархия импортов: ui/cli -> core -> constants/units. Core не знает про Tk.

## app.constants, app.core.units — уже существуют (см. файлы)

## app.core.config (владелец: Agent A)

- `CorruptedConfigError(Exception)` c атрибутом `.path`
- `load_json(path, default=None, backup_on_corrupt=True) -> Any` — битый JSON: бэкап `<name>.corrupt`, возврат default
- `save_json(path, data) -> Path` — atomically-ish, UTF-8, ensure_ascii=False, indent=2, каталоги создаёт
- `migrate(data: dict, kind: str) -> dict` — доведение `schema_version` до `constants.SCHEMA_VERSION` с дозаполнением дефолтов
- `class DataDirs: __init__(self, override: Path|str|None=None)` — атрибуты `home, scripts, presets, profiles, output, logs, state_path, project_dir`; `ensure()`; `is_portable()`
  Порядок (п. 19.6): флаг `GOST_HOME` > `portable.flag` рядом с exe/repo > `./gost.json` > `~/.config/GostGenerator` (Linux) / `%APPDATA%\GostGenerator` (Windows)
- `load_state(dirs) -> dict` / `save_state(dirs, state)` / `default_state(dirs) -> dict` (п. 7.3)

## app.core.rules_store (Agent A)

- `class RulesStore:` `__init__(self, dirs, builtin_dir: Path|None = None)` (builtin_dir=репозитория `presets/`, внутри exe — `sys._MEIPASS/presets`)
  - `list() -> list[dict]` элементы `{"key","name","builtin","path"}` (ключ = имя файла без .json)
  - `load(key_or_path) -> dict` ; `save(rules, key=None) -> str` (builtin → `CannotEditBuiltinError` для записи под тем же ключом; сохраняй как пользовательский)
  - `save_as(rules, new_key) -> str` ; `delete(key)` (builtin → ошибка) ; `export(key, dest)` ; `import_from(src) -> key`
  - `resolve(name_or_path) -> dict` — имя пресета или путь к .json
- `CannotEditBuiltinError(Exception)`
- `DEFAULT_RULES: dict` — встроенная копия ГОСТ-пресета (fallback, если каталога нет)
- `merge_with_defaults(rules) -> dict`
- `validate_rules(rules) -> list[str]` — сообщения о проблемах, пустой список = ок
- `describe_rules(rules) -> str` — человекочитаемая сводка для кнопки «Предпросмотр»

## app.core.profile_store (Agent A)

- `class ProfileStore:` CRUD по той же схеме (`list/load/save/save_as/delete/export/import_from`, `use` — через state)
- `flat_meta(profile) -> dict` — плоский словарь: ключи `person`,`work`,`institution`,`extra` слиты + `"name"`; год по умолчанию = `datetime.date.today().year` (не хардкод)
- `default_profile() -> dict` (п. 7.2)
- `title_header_preview(profile) -> str` — текстовая шапка титульного листа

## app.core.plugin_loader (Agent B)

- `class PluginError(Exception)`
- `parse_meta(source: str) -> dict | None` — через `ast`, без исполнения
- `load_meta_for_path(path) -> dict | None` — SCRIPT_META или sidecar `<name>.meta.json` (sidecar приоритетнее)
- `class PluginInfo` (dataclass): `path, file_name, name, description, category, version, input, output_ext, arg_template, rules_hook, params, has_meta, error`
- `scan_dir(dir, extra_paths=()) -> list[PluginInfo]` — битый скрипт не ломает список (field `error`)
- `validate(path) -> tuple[bool, list[str]]`
- `build_argv(info, *, input_path, output_path, meta: dict, rules: dict, profile: dict, params: dict, tmp_dir: Path) -> list[str]`
  Подстановки `{input} {output} {meta_json} {rules_json} {profile_json} {param_id}`; JSON пишется в tmp_dir.
  Если `arg_template` пустой: `[output]` + (если input есть — input первым) + `json.dumps(params, ensure_ascii=False)` позиционным аргументом.
- `save_sidecar(info, params/…overrides) -> Path`

## app.core.runner (Agent B)

Интерфейсы раннера (п. 3.2, 8.1, 9):
- modes: `internal` (по умолчанию; `[sys.executable, "--internal-run", script, params_json_path]`,
  где params_json = `{"argv": [...], "cwd": ...}`), `external` (`[python_path, script, *argv]`)
- `class RunResult` (dataclass): `argv, exit_code, lines: list[str], duration_s, cancelled, timed_out, error`
  + `ok` property; `stdout_text` property
- `class ScriptRunner:` `__init__(self, timeout_s=120, mode="internal", python_path=None, on_line=None, kill_grace_s=3)`
  - `run_script(info: PluginInfo|dict, *, meta, rules, profile, input_path=None, output_path=None, params=None, cwd=None) -> RunResult`
  - `run_argv(argv: list[str], *, cwd=None) -> RunResult`
  - отмена: `cancel()` — terminate → через 3 с kill; строки читаются в поток и кладутся в `queue.Queue` и `on_line`
  - после успешной генерации пост-хуки вызывает сам модуль вызывающий (раннер только запускает), НО обязан поддерживать `postprocess`-семантику: если rules_hook == "postprocess" и включена нормализация — раннер НЕ вызывает нормализатор напрямую; ответственность за sequence — `run_and_finalize()`.
- `run_and_finalize(...) -> dict` — оркестрация: run → (normalize по rules_hook/флагу) → (check по флагу) → структурированный результат `{"run": RunResult, "normalized": {...}|None, "check": {"summary","issues"}|None, "output": path}` (задел под журнал v2)
- `multiprocessing.freeze_support()` — в `app/main.py`, не в раннере

## app.core.job (Agent B)

- `class JobError(Exception)`
- `validate_job(job: dict) -> list[str]` (схема §19.7)
- `execute_job(job: dict, *, dirs, runner_kwargs=None, dry_run=False) -> dict` — конверт `{"ok", "output", "run", "normalize", "check"}`; ключ `post: {normalize, check, fail_on}`

## app.core.docx_inspector (Agent C)

- `class DocxError(Exception)` — битый zip/XML
- `class Issue` (dataclass): `code, severity, message, location: dict, hint`
  (`location` = `{"paragraph": int|None, "page": int|None, "snippet": str}`)
- `check_docx(path, rules: dict) -> list[Issue]` — strict из `rules["strict"]`; при strict=False error→warning
- `check_docx_result(path, rules) -> dict` — `{"file","preset","strict","summary":{"error":n,"warning":n,"info":n},"issues":[...],"read_error":str|None}`
- Реализовать ВСЕ коды из §9.1 ТЗ (PAGE_MARGINS … MANUAL)
- `_MANUAL_ITEMS: list[tuple[str,str]]` — для блока «Проверить вручную» (код `MANUAL`, severity info)
- Страницы — эвристика: деление объёма текста на ёмкость полосы (из правил), поля `page` могут быть `None`

## app.core.docx_normalizer (Agent C)

- `normalize_docx(path, rules: dict, backup: bool = True) -> dict`
  Результат: `{"changed": bool, "changes": list[str], "backup": str|None}`
- Идемпотентность (повторный прогон → идентичный XML); бэкап `<name>.orig.docx` (один раз, не перезаписывать при повторных запусках, если уже есть)
- Не трогать: Consolas-блоки, содержимое ячеек при отдельном кегле таблиц, media/relationships
- Структурные заголовки — список из `app.constants.STRUCTURAL_HEADINGS`

## app.core.report (Agent C)

- `render_markdown(result, rules) -> str` ; `render_text(result, rules) -> str`
- `save_report(result, rules, dest_path, fmt="md") -> Path`
- `render_batch_markdown(items) -> str`, `items = [{"file", "summary", "status", "result"?}]`
- `export_pdf(path)` — задел v2: docstring + raise NotImplementedError (архитектурный хук, не заглушка фичи v1)
- `_build_parser()` — задел модуля-парсера библиографии (v2) — НЕ реализовывать парсер

## app/cli.py (Agent D)

Команды п. 19.3: `init doctor rules profile scripts run check fix batch job schema explain context`.
- `main(argv: list[str]|None=None) -> int`
- Конверт JSON п. 19.4; stdout только результат, stderr логи; коды возврата п. 19.5;
  приоритет настроек п. 19.6; `--dry-run` для run/fix; без `input()`.
- `gost init --agents` генерирует AGENTS.md, schemas/, examples/ (агенты-файлы — Agent F их подготовит как эталон; cli хранит их тексты в `app/cli_init.py` или аналоге и записывает).

## app/main.py, app/__main__.py (Agent D)

- `main()` — разбор `--internal-run <script> <params_json>` (без GUI!), иначе GUI
- internal-run: читает params_json `{"argv": [...]}`, ставит `sys.argv = [script, *argv]`,
  `runpy.run_path(script, run_name="__main__")`, перехват SystemExit/исключений (traceback в stdout), код возврата
- `multiprocessing.freeze_support()` первой строкой в `if __name__ == "__main__":`
- GUI импортируется лениво (внутри ветки GUI), чтобы `--internal-run` не тянул customtkinter

## app/ui (Agent E)

Строки только из `app/strings.py`; бизнес-логика в core; все операции в потоках через queue.
Точка входа: `class GostApp(ctk.CTk)` в `app_window.py`, `run_gui(state_dirs)` из `app/ui/app_window.py`.

## Контракт скриптов-плагинов (Agent F пишет scripts/*)

CLI mkdocx: `python3 -I scripts/mkdocx.py input.md output.docx '{"fio":...}' [--rules R.json] [--meta meta.json] [--no-verify]`
make_karta/make_games: `--out PATH [--rules R.json] [--meta meta.json]`, `SCRIPT_META` c `input:"none"`,
`rules_hook:"postprocess"`, контент — из `--meta`/параметров с разумными дефолтами (никакого выдуманного контента без параметров — дефолты помечать как примеры).
Каждый скрипт: `verify(path)` (самопроверка, отчёт в stderr, `--no-verify` отключает), путь к файлу в stdout,
exit 0/nonzero, экранирование `escape(t, {'"': '&quot;'})`, `xml:space="preserve"`, порядок детей pPr/rPr по §5 CHATBOT_TEMPLATE.

## app.core.script_registry (DECISIONS D50, D51)

Хранилище пользовательских имён/категорий/скрытия: `<dirs.home>/scripts_index.json`.
Не `state.json` — реестр переживает «Сбросить настройки».

- `normalize_key(path) -> str` — `realpath` с прямыми слэшами; ключ записи
- `sidecar_exists(script_path) -> bool` — есть ли `<stem>.meta.json` (источник имени для UI)
- `class ScriptEntry` (dataclass): `key, file_name, name, category, hidden, external, added_at`;
  `to_dict()` не пишет пустые поля, `from_dict()` читает обратно
- `class ScriptRegistryError(Exception)` — нет прав на каталог данных, `.path` = файл реестра
- `class ScriptRegistry(dirs)`: `load(force=False)`, `entries()`, `get(path)`, `get_for(file_name)`,
  `external_paths()`, `hidden_keys()`, `categories()`, `set_name(path, name)`,
  `set_category(path, category)`, `set_hidden(path, hidden)`, `add_external(path)`,
  `remove_external(path)`, `forget(path)`, `prune(alive) -> list[str]`
  Все сеттеры идемпотентны и пишут файл целиком; чтение битого JSON не роняет приложение
  (пустой реестр + предупреждение в лог).

## app.core.script_catalog (DECISIONS D53, D54)

Синтез «файлы на диске + реестр» в карточки для интерфейса и CLI.

- константы: `ORIGIN_USER | ORIGIN_BUNDLED | ORIGIN_EXTERNAL`, `UNCATEGORIZED_FALLBACK = "Без категории"`
- `class ScriptCard` (dataclass): `info: PluginInfo, key, origin, display_name, display_category,
  name_custom, hidden, exists, writable` + прокси-свойства к `PluginInfo`
  (`file_name, path, has_meta, error, description, version, params, input, output_ext,
  rules_hook, arg_template`)
  - `job_script() -> str` — **всегда имя файла** (контракт задачи §19.7 и CLI, D53)
  - `name_source() -> "registry" | "sidecar" | "script_meta" | "file_name"` — откуда имя, это показывают в карточке
  - `can_select() -> bool` — файл существует и без ошибок разбора
- `class ImportResult` (dataclass): `ok, card, dest, copied, already_there, renamed_dest, problems, error`
- `class ScriptCatalog(dirs, registry=None)`:
  - `scan(scripts_dir=None, include_hidden=False) -> list[ScriptCard]` — порядок слияния
    пользовательский каталог → внешние пути реестра → штатные скрипты, дедуп по имени файла
    (первый источник побеждает, как в `job._script_search_dirs`)
  - `search(cards, needle)`, `group_by_category(cards)`, `categories(cards)`,
    `name_duplicates(cards) -> set[str]`, `restore(token, cards)` — выбор карточки по ключу из `state`
  - `import_script(src, *, display_name="", category="", copy_to_scripts=True, dest_dir=None) -> ImportResult`
    (`dest_dir` берётся из настроек; при коллизии имени файла — `_unique_name`, флаг `renamed_dest`)
  - `rename(card, name, category=None)`, `set_hidden(card, hidden)`, `remove(card) -> (bool, str)`,
    `unhide_all() -> int`, `write_description(card, overrides) -> (Path | None, str | None)`
    (sidecar недоступен на запись в собранном exe → возвращает причину `readonly`), `prune_missing(cards)`

## app.core.updater (DECISIONS D57)

Единственный сетевой код приложения. Вызывается только по явной кнопке, никогда не бросает.

- `parse_version("v1.10.2+build") -> tuple[int, ...]`, `is_newer(candidate, current) -> bool` — строгое сравнение
- `class ReleaseInfo`: `tag, title, url, assets` + `asset_names()`
- `class UpdateCheck`: `ok, current, release, newer, error`
- `latest_release(repo=None, timeout_s=None) -> ReleaseInfo` — бросает `UpdateError`
- `check_for_update(current=None, repo=None, timeout_s=None) -> UpdateCheck` — вход для UI, ошибки в `.error`
- таймаут и адрес репозитория — `constants.UPDATE_TIMEOUT_S`, `UPDATE_REPO`, `UPDATE_API_URL`

## app/ui — миксины и модалка (DECISIONS D52, D56)

- `app/ui/app_data.py` — `class AppDataMixin`: `init_stores()`, `reload_plugins(notify=True)`,
  `show_hidden_scripts()/set_show_hidden_scripts()`, `find_script(token)`, `remember_script(card)`,
  `current_script()`, `script_categories()`, `reload_rules()/reload_profile()`, `output_dir()`,
  `scripts_dir()`, `runner_kwargs()`. Хранит `self.plugins: list[ScriptCard]`.
- `app/ui/app_window.py` — `class GostApp(AppDataMixin, ctk.CTk)`, счётчик модальности:
  `modal_open() -> bool`, `notify_modal_open(delta)`, `bind_observer/unbind_observer/notify`;
  вход в каталог — `open_scripts_dialog()`, выбор из него — `select_script(card)`.
  Хоткеи (`Ctrl+G`, `F5`) проверяют `modal_open()` и не срабатывают под модалкой.
- `app/ui/dialogs.py` — `class ModalDialog(ctk.CTkToplevel)` (публичный):
  `__init__(master, title, width, height, resizable=False)`; при создании увеличивает счётчик
  хоста, при `destroy()` уменьшает (страховка на `<Destroy>` — закрытие крестиком WM).
- `app/ui/scripts_dialog.py` — `ScriptsDialog(app, on_select=None)` (список по категориям,
  поиск, карточка, действия) и `AddScriptDialog(app, parent, categories, on_done)`
  (файл → имя → категория → копирование в одном окне).
- `app/ui/dir_actions.py` — `open_dir_logged(app, path)`, `open_path_logged(app, path)`:
  открытие каталога/файла с обязательной строкой в журнале в обоих исходах (D43, D48).
- `app/ui/tabs/generator_tab.py` разбит на `generator_form.py` (наполнение формы) и
  `generator_run.py` (запуск/отмена/результат); общий интерфейс вкладки: `select(card)`,
  `validate()`, `generate()`, `cancel()`.
