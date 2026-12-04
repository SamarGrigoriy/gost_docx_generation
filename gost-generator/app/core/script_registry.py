"""Реестр пользовательских названий скриптов-генераторов (DECISIONS D50, D51).

Почему отдельный файл, а не sidecar рядом со скриптом: в собранном exe штатные скрипты
распакованы PyInstaller в `sys._MEIPASS` — каталог временный, запись в него живёт до конца
запуска и теряется при следующем старте. Sidecar остаётся контрактом ОПИСАНИЯ скрипта
(`params`, `arg_template`), а пользовательское имя/категория/скрытие — свойство конкретной
установки, поэтому они лежат в `<dirs.home>/scripts_index.json`.

Почему не `state.json`: «Сбросить настройки» вызывает `config.default_state(dirs)` и молча
потерял бы список добавленных скриптов. Активный элемент (выбранный скрипт) — это состояние,
он и живёт в state; сами скрипты — данные.
"""

from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from app import constants
from app.core import config

__all__ = ["ScriptEntry", "ScriptRegistry", "ScriptRegistryError",
           "normalize_key", "sidecar_exists"]


class ScriptRegistryError(Exception):
    """Реестр нельзя записать (нет прав на каталог данных). Атрибут `.path` — файл реестра."""

    def __init__(self, path: Path | str, cause: BaseException) -> None:
        self.path = Path(path)
        self.cause = cause
        super().__init__(f"Не удалось записать реестр скриптов {self.path}: {cause}")


@dataclass
class ScriptEntry:
    """Запись реестра об одном файле скрипта (ключ — нормализованный путь)."""

    key: str
    file_name: str
    name: str = ""
    category: str = ""
    hidden: bool = False
    external: bool = False
    added_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Словарь для JSON: пустые поля не пишем, файл остаётся читаемым глазами."""
        data: dict[str, Any] = {"file_name": self.file_name}
        if self.name:
            data["name"] = self.name
        if self.category:
            data["category"] = self.category
        if self.hidden:
            data["hidden"] = True
        if self.external:
            data["external"] = True
        if self.added_at:
            data["added_at"] = self.added_at
        return data

    @classmethod
    def from_dict(cls, key: str, data: dict[str, Any]) -> "ScriptEntry":
        return cls(
            key=key,
            file_name=str(data.get("file_name") or Path(key).name),
            name=str(data.get("name") or ""),
            category=str(data.get("category") or ""),
            hidden=bool(data.get("hidden")),
            external=bool(data.get("external")),
            added_at=str(data.get("added_at") or ""),
        )


def sidecar_exists(script_path: Path | str) -> bool:
    """Есть ли у скрипта sidecar `<stem>.meta.json` (нужен для подсказки «откуда имя»)."""
    from app.core import plugin_loader  # локальный импорт: цикл registry ↔ loader не нужен

    try:
        return plugin_loader.sidecar_path(Path(script_path)).is_file()
    except OSError:
        return False


def normalize_key(path: Path | str) -> str:
    """Ключ записи: абсолютный нормализованный путь (на Windows — без регистра).

    `resolve()` нужен из-за симлинков и `..`: пункт меню в Linux создаёт симлинк в
    `~/.local/bin`, и один и тот же скрипт не должен получить две записи.
    """
    p = Path(path)
    try:
        resolved = p.resolve()
    except OSError:  # путь может быть недоступен — ключ всё равно должен быть стабильным
        resolved = Path(os.path.abspath(str(p)))
    return os.path.normcase(str(resolved))


class ScriptRegistry:
    """CRUD над `scripts_index.json`; ничего не знает про Tk и про содержимое скриптов."""

    def __init__(self, dirs: Any) -> None:
        self.dirs = dirs
        self._entries: dict[str, ScriptEntry] | None = None

    @property
    def path(self) -> Path:
        return Path(self.dirs.home) / constants.SCRIPTS_INDEX_FILE

    # --- чтение ---
    def load(self, force: bool = False) -> dict[str, ScriptEntry]:
        """Прочитать реестр; битый JSON `config.load_json` уже сводит к `{}` (с бэкапом)."""
        if self._entries is not None and not force:
            return self._entries
        raw = config.load_json(self.path, default=None)
        entries: dict[str, ScriptEntry] = {}
        if isinstance(raw, dict):
            block = raw.get("entries")
            if isinstance(block, dict):
                for key, data in block.items():
                    if isinstance(data, dict):
                        entries[str(key)] = ScriptEntry.from_dict(str(key), data)
        self._entries = entries
        return entries

    def entries(self) -> dict[str, ScriptEntry]:
        return self.load()

    def get(self, path: Path | str) -> ScriptEntry | None:
        return self.load().get(normalize_key(path))

    def get_for(self, file_name: str) -> ScriptEntry | None:
        """Запись по имени файла — резервный канал, когда путь сменился (перенос data home)."""
        for entry in self.load().values():
            if entry.file_name == file_name:
                return entry
        return None

    def external_paths(self) -> list[Path]:
        return [Path(e.key) for e in self.load().values() if e.external]

    def hidden_keys(self) -> set[str]:
        return {e.key for e in self.load().values() if e.hidden}

    def categories(self) -> list[str]:
        """Категории, заданные пользователем (для меню в диалоге добавления)."""
        return sorted({e.category for e in self.load().values() if e.category})

    # --- запись ---
    def _touch(self, path: Path | str) -> tuple[str, ScriptEntry]:
        key = normalize_key(path)
        entries = self.load()
        entry = entries.get(key)
        if entry is None:
            entry = ScriptEntry(key=key, file_name=Path(path).name)
            entries[key] = entry
        return key, entry

    def _write(self) -> Path:
        data = {
            "schema_version": constants.SCHEMA_VERSION,
            "entries": {k: e.to_dict() for k, e in sorted(self.load().items())},
        }
        try:
            return config.save_json(self.path, data)
        except OSError as exc:
            raise ScriptRegistryError(self.path, exc) from exc

    def _set_field(self, path: Path | str, field_name: str, value: Any) -> ScriptEntry:
        """Идемпотентная правка: файл не перезаписывается, если значение уже такое же."""
        _, entry = self._touch(path)
        if getattr(entry, field_name) != value:
            setattr(entry, field_name, value)
            self._write()
        return entry

    def set_name(self, path: Path | str, name: str) -> ScriptEntry:
        return self._set_field(path, "name", str(name or "").strip())

    def set_category(self, path: Path | str, category: str) -> ScriptEntry:
        return self._set_field(path, "category", str(category or "").strip())

    def set_hidden(self, path: Path | str, hidden: bool) -> ScriptEntry:
        return self._set_field(path, "hidden", bool(hidden))

    def add_external(self, path: Path | str) -> ScriptEntry:
        """Запомнить скрипт вне каталога скриптов, чтобы он пережил перезапуск."""
        _, entry = self._touch(path)
        changed = not entry.external or not entry.added_at
        entry.external = True
        if not entry.added_at:
            entry.added_at = dt.datetime.now().isoformat(timespec="seconds")
        if changed:
            self._write()
        return entry

    def remove_external(self, path: Path | str) -> bool:
        """Снять пометку «внешний»: файл остаётся на месте, просто перестаёт показываться."""
        entry = self.get(path)
        if entry is None or not entry.external:
            return False
        return self.forget(path)

    def forget(self, path: Path | str) -> bool:
        """Удалить запись целиком (имя, категория, скрытие)."""
        key = normalize_key(path)
        entries = self.load()
        if key not in entries:
            return False
        del entries[key]
        self._write()
        return True

    def prune(self, alive: Iterable[Path | str]) -> list[str]:
        """Забыть записи о файлах, которых больше нет; возвращает удалённые ключи."""
        alive_keys = {normalize_key(p) for p in alive}
        removed = [k for k in self.load() if k not in alive_keys]
        for key in removed:
            del self._entries[key]  # type: ignore[index]
        if removed:
            self._write()
        return removed
