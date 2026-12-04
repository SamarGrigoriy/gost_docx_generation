# ГОСТ-Генератор

Desktop-приложение (GUI + CLI) для создания и проверки учебных `.docx` по ГОСТ 7.32
и методичке «Мультиворк»: рефераты, отчёты по практическим, лабораторные, курсовые, ВКР,
а также педагогические документы (технологические карты, конспекты, подборки игр).

Одно ядро `app/core`, две оболочки: `app/ui` (CustomTkinter) и `gost` (CLI для агентов).
Полностью офлайн; runtime-зависимости ровно две: `customtkinter`, `pillow`.
Работа с DOCX — только stdlib (`zipfile`, `xml.etree.ElementTree`).

![Скриншот](docs/screenshot.png)

## Три сценария

1. **Новый скрипт из чата** — положили `.py` в `scripts/`, заполнили форму, получили `.docx`.
2. **Смена правил** — правите пресет в GUI, генерация и проверка идут по этим же правилам.
3. **Проверка готового файла** — структурированный отчёт (ошибки/предупреждения/рекомендации)
   с указанием места и подсказкой; пакетный режим по папке.

## Скачать готовую сборку

Готовые архивы — в [Releases](https://github.com/SamarGrigoriy/gost_docx_generation/releases):
Windows (`GostGenerator-windows-x86_64.zip`) и Linux (`GostGenerator-linux-x86_64.tar.gz`).
Распакуйте в любой каталог и запустите `GostGenerator.exe` / `GostGenerator` (GUI) или
`gost.exe` / `gost` (CLI). Python ставить не нужно: в архиве лежит `portable.flag`, поэтому
настройки, пресеты и добавленные скрипты хранятся рядом с исполняемым файлом.
Контрольные суммы — `SHA256SUMS.txt` (`sha256sum -c SHA256SUMS.txt`).

Обновление ручное и намеренное: скачать новый архив и распаковать поверх старого.
В приложении «О программе → Проверить обновления…» показывает, вышла ли новая версия,
и даёт ссылки на готовые архивы — но ничего не скачивает и не запускает.

## Запуск на Debian

```bash
sudo apt install python3-tk            # tkinter для GUI
python3 -m venv venv && source venv/bin/activate
pip install -r requirements-dev.txt
python -m app                          # GUI
python -m app.cli context --json       # CLI без дисплея
python -m unittest discover -s tests -v
```

CLI работает headless и не импортирует GUI (`app/cli.py` → только `app/core`).

## Сборка exe

Собирает оба exe один и тот же `build.spec` — под Windows и под Linux (PyInstaller не
умеет кросс-сборку, поэтому каждая ОС собирается на своей). Локально на Windows:
`pyinstaller build.spec --noconfirm`. На Linux/Wine цель `make build-win-local` —
только для экспериментов.

Сам `build.spec` можно проверить под своей ОС, не собирая exe: PyInstaller строит архив по
статическому графу импортов, а ядро подключается динамически, поэтому модули `app.core.*`
обязаны быть в `hiddenimports` (берутся из `cli_core.CORE_MODULES`). Запускать надо ровно той же
командой, что и CI (`pyinstaller`, а не `python -m PyInstaller` — у них разный `sys.path`):

```bash
venv/bin/pyinstaller build.spec --noconfirm --distpath dist_local --workpath build_local
./dist_local/gost doctor --json | grep -A1 core.docx_inspector   # должен быть "ok"
./dist_local/gost check tests/fixtures/fixtures_good.docx --format json --fail-on error
```

Workflow лежат в корне репозитория (`.github/workflows/`), потому что GitHub не видит
`.github` во вложенных папках: `ci.yml` — тесты на Linux и Windows при каждом push,
`release.yml` — по тегу `v*` собирает Windows-`zip` и Linux-`tar.gz`, считает `SHA256SUMS.txt`
и публикует релиз, взяв описание секции `CHANGELOG.md` с этим номером версии.

## Пункт меню в Linux

`make desktop` (он же `sh packaging/install-linux-desktop.sh`) без прав суперпользователя
регистрирует «ГОСТ-Генератор» в `~/.local/share/applications`, кладёт лаунчер
`packaging/gost-generator` в `~/.local/bin` и иконку в `~/.local/share/icons/hicolor`.

## Как добавить свой скрипт-генератор

В графическом интерфейсе: кнопка со списком скриптов на вкладке «Генерация» (или `F5`) →
«Добавить скрипт…» → выбрать `.py`, при желании переименовать (имя файла не меняется,
поэтому уже сохранённые задачи и команды CLI остаются валидными) → выбрать категорию →
оставить включённым копирование в папку скриптов. Скрипт без `SCRIPT_META` тоже добавится —
форма будет универсальной (вход/выход/дополнительные аргументы).

В каталоге `scripts/` достаточно объявить метаданные — приложение построит форму само:

```python
SCRIPT_META = {
    "name": "Технологическая карта ООД",
    "description": "Генерация тех.карты занятия по развитию речи",
    "category": "Педагогика",
    "version": "1.0",
    "input": "none",              # none | file_md | file_docx | text | folder
    "output_ext": ".docx",
    "arg_template": ["--out", "{output}", "--rules", "{rules_json}", "--meta", "{meta_json}"],
    "rules_hook": "postprocess",  # native | constants | postprocess | none
    "params": [
        {"id": "theme", "label": "Тема занятия", "type": "text", "default": ""},
        {"id": "age_group", "label": "Возрастная группа", "type": "select",
         "options": ["2-3", "3-4", "4-5", "5-6", "6-7"], "default": "3-4"},
        {"id": "duration_min", "label": "Длительность, мин", "type": "int", "default": 15},
    ],
}
```

Требования к скрипту: только stdlib, без сети, без `input()`, без `shell=True`;
итоговый путь в stdout, диагностика в stderr, код возврата 0 при успехе.
Скрипт без `SCRIPT_META` тоже запускается — форма будет универсальной
(вход/выход/доп. аргументы), а кнопку «Сохранить описание» можно использовать
для sidecar-файла `scripts/<name>.meta.json`. Проверка: `gost scripts validate <name>`.

Стратегии применения правил (`rules_hook`):

| Хук | Как работают правила |
|---|---|
| `native` | скрипт получает правила и строит документ по ним |
| `constants` | раннер патчит модульные константы скрипта и вызывает `build` |
| `postprocess` | после генерации файл пропускается через нормализатор (по умолчанию) |
| `none` | правила не применяются (служебные скрипты) |

## Структура конфигов

```text
presets/*.json    пресеты правил (gost_732, multivork, pedagogical, free + пользовательские)
profiles/*.json   профили метаданных (плоский словарь meta уходит скриптам)
state.json        активный пресет/профиль, каталоги, тема, таймаут, recent files, геометрия,
                  выбранный скрипт и показ скрытых
scripts_index.json пользовательские имена, категории и скрытие скриптов (переживают сброс)
gost.json         конфигурация проекта (переопределяет пользовательскую)
```

Порядок приоритетов настроек: флаги → `GOST_RULES/GOST_PROFILE/GOST_HOME/GOST_OUTPUT` →
`gost.json` проекта → пользовательский конфиг (`~/.config/GostGenerator`, Windows: `%APPDATA%\GostGenerator`) → дефолты.
Portable-режим: файл `portable.flag` рядом с exe — данные живут рядом с ним.

## CLI для ИИ-агентов

```bash
gost context --json
gost job run task.json --json
gost check out.docx --rules gost_732 --format json --fail-on error
gost fix out.docx --rules gost_732 --json
```

stdout — только JSON-конверт `{"schema_version","ok","command","data","errors","warnings"}`,
stderr — логи. Коды возврата: 0 ок, 1 нарушения, 2 аргументы, 3 файл не найден,
4 скрипт упал, 5 таймаут, 6 конфиг, 7 нормализация. Подробности — `AGENTS.md`, примеры — `examples/README.md`.

## FAQ

**Почему для Windows и Linux разные архивы?**
PyInstaller собирает бинарь под ту ОС, на которой запущен: на Linux он даст Linux-исполняемый
файл, а не `GostGenerator.exe`. Поэтому каждый архив собирается на своём раннере в CI,
а кросс-сборки (Wine) — только эксперимент.

**Приложение под Windows берёт скрипты откуда?**
При первом старте встроенные `scripts/ presets/ profiles/` распаковываются в каталог данных
(рядом с exe при `portable.flag`, иначе в `%APPDATA%\GostGenerator`). Добавленные вами скрипты
копируются в каталог `scripts/` данных и лежат там между запусками, а ваши имена и категории —
в `scripts_index.json` рядом: в собранном виде каталог скриптов временный, поэтому sidecar-файл
имя не сохранит.

**Где логи?**
`logs/YYYY-MM-DD_HHMMSS.log`, хранится последние 30 сессий.

**Можно ли править OOXML вручную, чтобы починить оформление?**
Нет — используйте `gost fix` / кнопку «Проверить и исправить»: он идемпотентен и делает бэкап.

**Скрипт завис/падает** — в настройках включите «Использовать внешний Python» и укажите путь
к интерпретатору с нужными зависимостями; по умолчанию внутренний режим.

**Проверка находит «лишние» нарушения у педагогической тех.карты**
Не применяйте ГОСТ-пресет к педагогическим документам — используйте `pedagogical`.

## Лицензия и статус

Версия 1.1.0. История — `CHANGELOG.md`, решения — `DECISIONS.md`,
требования — `PROMT.md` (ТЗ), правила агентной работы — `AGENTS.md`.
