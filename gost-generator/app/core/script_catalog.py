"""Каталог скриптов-генераторов: файлы на диске + пользовательский реестр (DECISIONS D54).

Владеет всем, что нужно оболочкам для списка «Скрипты»: обход каталогов, дедупликация,
происхождение скрипта, разрешение отображаемого имени, добавление/переименование/скрытие.
Про Tk не знает — UI только вызывает эти методы и показывает результат.

Порядок источников в `scan()` совпадает с `job._script_search_dirs` и `cli_core.find_script`:
список в окне и файл, который реально запустится при генерации, обязаны быть одним и тем же.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from app import constants
from app.core import plugin_loader, script_registry

__all__ = ["ORIGIN_USER", "ORIGIN_BUNDLED", "ORIGIN_EXTERNAL",
           "ScriptCard", "ImportResult", "ScriptCatalog"]

ORIGIN_USER = "user"
ORIGIN_BUNDLED = "bundled"
ORIGIN_EXTERNAL = "external"

UNCATEGORIZED_FALLBACK = "Без категории"


@dataclass
class ScriptCard:
    """Скрипт в том виде, в котором его показывают пользователю.

    Прокси-свойства нужны, чтобы код вкладки (`select`, `validate`, `_job_dict`, раннер)
    продолжал работать с `PluginInfo`-интерфейсом и не переписывался под новую структуру.
    """

    info: plugin_loader.PluginInfo
    key: str
    origin: str
    display_name: str
    display_category: str
    name_custom: bool = False
    hidden: bool = False
    exists: bool = True
    writable: bool = True

    # --- прокси к PluginInfo ---
    @property
    def file_name(self) -> str:
        return self.info.file_name

    @property
    def path(self) -> Path:
        return self.info.path

    @property
    def has_meta(self) -> bool:
        return self.info.has_meta

    @property
    def error(self) -> str | None:
        return self.info.error

    @property
    def description(self) -> str:
        return self.info.description

    @property
    def version(self) -> str:
        return self.info.version

    @property
    def params(self) -> list[dict[str, Any]]:
        return self.info.params

    @property
    def input(self) -> str:
        return self.info.input

    @property
    def output_ext(self) -> str:
        return self.info.output_ext

    @property
    def rules_hook(self) -> str:
        return self.info.rules_hook

    @property
    def arg_template(self) -> list[str]:
        return self.info.arg_template

    def job_script(self) -> str:
        """Имя для конверта задачи и CLI: ВСЕГДА имя файла, а не пользовательское имя (D53)."""
        return self.info.file_name

    def name_source(self) -> str:
        """Откуда взялось показываемое имя: «реестр» / «описание скрипта» / «имя файла»."""
        if self.name_custom:
            return "registry"
        if self.info.has_meta:
            return "sidecar" if script_registry.sidecar_exists(self.info.path) else "script_meta"
        return "file_name"

    def can_select(self) -> bool:
        return self.exists and not self.info.error


@dataclass
class ImportResult:
    """Итог добавления скрипта: что сделали с файлом и что не так."""

    ok: bool
    card: ScriptCard | None = None
    dest: Path | None = None
    copied: bool = False
    already_there: bool = False
    renamed_dest: bool = False
    problems: list[str] = field(default_factory=list)
    error: str | None = None


def _same_bytes(a: Path, b: Path) -> bool:
    try:
        return a.read_bytes() == b.read_bytes()
    except OSError:
        return False


def _unique_name(dest_dir: Path, file_name: str) -> Path:
    """Свободное имя в каталоге: `mkdocx.py` → `mkdocx_2.py`, перезаписи чужого файла нет."""
    stem = Path(file_name).stem
    for i in range(2, 100):
        candidate = dest_dir / f"{stem}_{i}.py"
        if not candidate.exists():
            return candidate
    return dest_dir / f"{stem}_{dt.datetime.now():%Y%m%d%H%M%S}.py"


class ScriptCatalog:
    """Точка входа оболочек к списку скриптов. Хранит ссылки на каталоги и реестр."""

    def __init__(self, dirs: Any, registry: script_registry.ScriptRegistry | None = None) -> None:
        self.dirs = dirs
        self.registry = registry or script_registry.ScriptRegistry(dirs)

    # --- каталоги ---
    def scripts_dir(self, state: dict | None = None) -> Path:
        value = (state or {}).get("scripts_dir") or self.dirs.scripts
        return Path(str(value))

    def bundled_dir(self) -> Path | None:
        return self.dirs.bundled_scripts()

    def _in_bundled(self, path: Path) -> bool:
        base = self.bundled_dir()
        meipass = getattr(sys, "_MEIPASS", None)
        for candidate in (base, Path(meipass) if meipass else None):
            if candidate is not None and _is_within(path, candidate):
                return True
        return False

    def _origin_of(self, path: Path, scripts_dir: Path) -> str:
        if _is_within(path, scripts_dir):
            return ORIGIN_USER
        if self._in_bundled(path):
            return ORIGIN_BUNDLED
        return ORIGIN_EXTERNAL

    # --- список ---
    def scan(self, scripts_dir: Path | str | None = None,
             include_hidden: bool = False) -> list[ScriptCard]:
        """Собрать карточки: каталог пользователя → внешние пути реестра → штатные скрипты."""
        user_dir = Path(scripts_dir) if scripts_dir else self.scripts_dir()
        entries = self.registry.entries()
        hidden = self.registry.hidden_keys()
        seen: set[str] = set()
        cards: list[ScriptCard] = []
        sources: list[Path] = []
        if user_dir.is_dir():
            sources.extend(sorted(user_dir.glob("*.py")))
        sources.extend(p for p in self.registry.external_paths() if p.suffix == ".py")
        bundled = self.bundled_dir()
        if bundled is not None and bundled.is_dir():
            sources.extend(sorted(bundled.glob("*.py")))
        for path in sources:
            name = path.name
            if name in seen:  # дедуп по имени файла: побеждает первый источник (D54)
                continue
            seen.add(name)
            key = script_registry.normalize_key(path)
            entry = entries.get(key)
            if key in hidden and not include_hidden:
                continue
            cards.append(self._card_for(path, entry, user_dir))
        cards.sort(key=lambda c: (c.display_category, c.display_name.casefold()))
        return cards

    def _card_for(self, path: Path, entry: script_registry.ScriptEntry | None = None,
                  user_dir: Path | None = None) -> ScriptCard:
        info = plugin_loader.build_info(path)
        user_dir = user_dir or self.scripts_dir()
        origin = self._origin_of(path, user_dir)
        custom = bool(entry and entry.name)
        display_name = (entry.name if entry and entry.name else info.name) or path.stem
        display_category = (entry.category if entry and entry.category else info.category) \
            or UNCATEGORIZED_FALLBACK
        writable = origin != ORIGIN_BUNDLED and _dir_writable(path.parent)
        return ScriptCard(
            info=info,
            key=script_registry.normalize_key(path),
            origin=origin,
            display_name=display_name,
            display_category=display_category,
            name_custom=custom,
            hidden=bool(entry and entry.key in self.registry.hidden_keys()),
            exists=path.is_file(),
            writable=writable,
        )

    def search(self, cards: Sequence[ScriptCard], needle: str) -> list[ScriptCard]:
        """Фильтр по подстроке: имя, имя файла, описание, категория (как в старом списке)."""
        text = (needle or "").strip().casefold()
        if not text:
            return list(cards)
        result = []
        for card in cards:
            haystack = " ".join((card.display_name, card.file_name, card.description,
                                 card.display_category)).casefold()
            if text in haystack:
                result.append(card)
        return result

    def group_by_category(self, cards: Sequence[ScriptCard],
                          uncategorized: str = UNCATEGORIZED_FALLBACK) -> dict[str, list[ScriptCard]]:
        groups: dict[str, list[ScriptCard]] = {}
        for card in cards:
            groups.setdefault(card.display_category or uncategorized, []).append(card)
        return {key: groups[key] for key in sorted(groups)}

    def categories(self, cards: Sequence[ScriptCard]) -> list[str]:
        """Категории списка + сохранённые пользователем — для меню диалога добавления."""
        found = {card.display_category for card in cards if card.display_category}
        found.update(self.registry.categories())
        return sorted(found)

    def name_duplicates(self, cards: Sequence[ScriptCard]) -> set[str]:
        """Имена, встречающиеся в списке дважды — UI добавляет к подписи имя файла."""
        counter: dict[str, int] = {}
        for card in cards:
            counter[card.display_name] = counter.get(card.display_name, 0) + 1
        return {name for name, n in counter.items() if n > 1}

    def restore(self, token: str, cards: Sequence[ScriptCard] | None = None) -> ScriptCard | None:
        """Вернуть карточку по сохранённому ключу: путь → имя файла → имя без расширения."""
        if not token:
            return None
        cards = list(cards) if cards is not None else self.scan()
        needle = script_registry.normalize_key(token)
        for card in cards:
            if card.key == needle:
                return card
        base = Path(token).name
        for card in cards:
            if card.file_name == base:
                return card
        stem = Path(token).stem
        for card in cards:
            if card.file_name == f"{stem}.py":
                return card
        return None

    # --- изменения ---
    def import_script(self, src: Path | str, *, display_name: str = "", category: str = "",
                      copy_to_scripts: bool = True,
                      dest_dir: Path | str | None = None) -> ImportResult:
        """Добавить скрипт: (копия в каталог скриптов) + имя/категория в реестр (п. 8.2).

        `dest_dir` — куда копировать; оболочка передаёт значение из настроек
        (`state["scripts_dir"]`), иначе берётся штатный каталог данных.
        """
        source = Path(src)
        if not source.is_file():
            return ImportResult(ok=False, error="Файл скрипта не найден")
        ok, problems = plugin_loader.validate(source)
        if not ok:
            return ImportResult(ok=False, problems=problems,
                                error=problems[0] if problems else "Скрипт не пригоден")
        dest = source
        copied = False
        already = False
        renamed = False
        if copy_to_scripts:
            target_dir = Path(dest_dir) if dest_dir else self.scripts_dir()
            try:
                target_dir.mkdir(parents=True, exist_ok=True)
                candidate = target_dir / source.name
                if candidate.exists() and not _same_bytes(source, candidate):
                    candidate = _unique_name(target_dir, source.name)
                    renamed = True
                if candidate.exists():
                    already = True
                else:
                    shutil.copy2(source, candidate)
                    copied = True
                dest = candidate
            except OSError as exc:
                return ImportResult(ok=False, problems=problems,
                                    error=f"Не удалось скопировать скрипт: {exc}")
        if dest == source:
            self.registry.add_external(dest)
        if display_name:
            self.registry.set_name(dest, display_name)
        if category:
            self.registry.set_category(dest, category)
        entry = self.registry.get(dest)
        return ImportResult(ok=True, card=self._card_for(dest, entry), dest=dest,
                            copied=copied, already_there=already, renamed_dest=renamed,
                            problems=problems)

    def rename(self, card: ScriptCard, name: str, category: str | None = None) -> ScriptCard:
        """Сменить отображаемое имя (и, опционально, категорию); имя файла не трогаем (D53)."""
        self.registry.set_name(card.path, name)
        if category is not None:
            self.registry.set_category(card.path, category)
        return self._card_for(card.path, self.registry.get(card.path))

    def set_hidden(self, card: ScriptCard, hidden: bool) -> None:
        self.registry.set_hidden(card.path, hidden)

    def remove(self, card: ScriptCard) -> tuple[bool, str]:
        """Убрать из списка: внешние пути забываем, остальные скрываем (файл не удаляем, п. 12)."""
        if card.origin == ORIGIN_EXTERNAL:
            return self.registry.remove_external(card.path), "external"
        self.registry.set_hidden(card.path, True)
        return True, "hidden"

    def unhide_all(self) -> int:
        count = 0
        for key in sorted(self.registry.hidden_keys()):
            self.registry.set_hidden(key, False)
            count += 1
        return count

    def write_description(self, card: ScriptCard, overrides: dict[str, Any]) -> tuple[Path | None, str | None]:
        """Сохранить описание скрипта: sidecar, если каталог доступен; иначе — «readonly» (D50)."""
        if not card.writable:
            return None, "readonly"
        try:
            return plugin_loader.save_sidecar(card.info, **overrides), None
        except OSError as exc:
            return None, str(exc)

    def prune_missing(self, cards: Sequence[ScriptCard] | None = None) -> list[str]:
        """Забыть записи реестра об исчезнувших файлах (явный вызов из окна «Скрипты»)."""
        cards = list(cards) if cards is not None else self.scan(include_hidden=True)
        return self.registry.prune([card.path for card in cards if card.exists])


def _is_within(path: Path, base: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
        return True
    except (ValueError, OSError):
        return False


def _dir_writable(directory: Path) -> bool:
    try:
        return os.access(str(directory), os.W_OK)
    except OSError:
        return False
