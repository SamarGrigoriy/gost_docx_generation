"""Тесты app.core.script_registry: пользовательские имена, скрытие, внешние пути."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from app import constants
from app.core import config
from app.core import script_registry as reg


class RegistryTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self.dirs = config.DataDirs(override=self.home, project_dir=self.home / "project")
        self.dirs.ensure()
        self.registry = reg.ScriptRegistry(self.dirs)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def script(self, name: str = "mkdocx.py") -> Path:
        path = self.dirs.scripts / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text("SCRIPT_META = {'name': 'Штатное имя'}\n", encoding="utf-8")
        return path


class KeyTests(RegistryTestCase):
    def test_normalize_key_stable_across_spellings(self) -> None:
        path = self.script()
        roundabout = path.parent / "." / ".." / "scripts" / path.name
        self.assertEqual(reg.normalize_key(roundabout), reg.normalize_key(path))

    def test_unicode_path_key(self) -> None:
        path = self.script("моя_генерация.py")
        self.assertIn("моя_генерация", reg.normalize_key(path))

    def test_sidecar_exists(self) -> None:
        path = self.script()
        self.assertFalse(reg.sidecar_exists(path))
        path.with_name(path.stem + constants.SIDECAR_SUFFIX).write_text("{}", encoding="utf-8")
        self.assertTrue(reg.sidecar_exists(path))


class EntryTests(RegistryTestCase):
    def test_set_name_roundtrip_and_reload(self) -> None:
        path = self.script()
        self.registry.set_name(path, "Реферат по ГОСТ 7.32")
        self.registry.set_category(path, "Учебные работы")
        fresh = reg.ScriptRegistry(self.dirs)
        entry = fresh.get(path)
        self.assertIsNotNone(entry)
        assert entry is not None
        self.assertEqual(entry.name, "Реферат по ГОСТ 7.32")
        self.assertEqual(entry.category, "Учебные работы")
        self.assertEqual(entry.file_name, "mkdocx.py")

    def test_empty_name_resets_alias(self) -> None:
        path = self.script()
        self.registry.set_name(path, "Своё")
        self.registry.set_name(path, "")
        self.assertEqual(self.registry.get(path).name, "")

    def test_save_writes_utf8_and_schema_version(self) -> None:
        self.registry.set_name(self.script("карта.py"), "Техкарта занятия")
        raw = self.registry.path.read_text(encoding="utf-8")
        self.assertIn("Техкарта занятия", raw)  # ensure_ascii=False
        data = json.loads(raw)
        self.assertEqual(data["schema_version"], constants.SCHEMA_VERSION)
        self.assertEqual(len(data["entries"]), 1)

    def test_corrupt_registry_falls_back_to_empty(self) -> None:
        self.registry.set_name(self.script(), "Было")
        self.registry.path.write_text("{это не json", encoding="utf-8")
        with redirect_stderr(io.StringIO()):
            fresh = reg.ScriptRegistry(self.dirs)
            self.assertEqual(fresh.entries(), {})
        self.assertTrue(Path(str(self.registry.path) + ".corrupt").is_file())

    def test_idempotent_set_does_not_rewrite_file(self) -> None:
        path = self.script()
        self.registry.set_name(path, "Одно и то же")
        before = self.registry.path.read_bytes()
        self.registry.set_name(path, "Одно и то же")
        self.assertEqual(self.registry.path.read_bytes(), before)

    def test_idempotent_add_external(self) -> None:
        path = self.script("внешний.py")
        self.registry.add_external(path)
        self.registry.add_external(path)
        self.assertEqual(len(self.registry.external_paths()), 1)

    def test_hidden_keys_and_unhide(self) -> None:
        path = self.script()
        self.registry.set_hidden(path, True)
        self.assertEqual(self.registry.hidden_keys(), {reg.normalize_key(path)})
        self.registry.set_hidden(path, False)
        self.assertEqual(self.registry.hidden_keys(), set())

    def test_remove_external_forgets_entry(self) -> None:
        path = self.script("чужой.py")
        self.registry.add_external(path)
        self.registry.set_name(path, "Чужой генератор")
        self.assertTrue(self.registry.remove_external(path))
        self.assertIsNone(self.registry.get(path))
        self.assertFalse(self.registry.remove_external(path))

    def test_forget_missing_path_returns_false(self) -> None:
        self.assertFalse(self.registry.forget(self.home / "нет-такого.py"))

    def test_prune_removes_dead_entries_only(self) -> None:
        alive = self.script("живой.py")
        dead = self.script("мёртвый.py")
        self.registry.add_external(alive)
        self.registry.add_external(dead)
        dead.unlink()
        removed = self.registry.prune([alive])
        self.assertEqual(removed, [reg.normalize_key(dead)])
        self.assertIsNotNone(self.registry.get(alive))

    def test_categories_lists_user_categories(self) -> None:
        self.registry.set_category(self.script("а.py"), "Педагогика")
        self.registry.set_category(self.script("б.py"), "Учебные работы")
        self.registry.set_name(self.script("в.py"), "Без категории не задавал")
        self.assertEqual(self.registry.categories(), ["Педагогика", "Учебные работы"])


class WriteFailureTests(RegistryTestCase):
    def test_unwritable_home_raises_registry_error(self) -> None:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("под root права на каталог не ограничить")
        path = self.script()
        self.registry.path.parent.chmod(0o500)
        try:
            with redirect_stderr(io.StringIO()), self.assertRaises(reg.ScriptRegistryError) as ctx:
                self.registry.set_name(path, "Не сохранится")
            self.assertEqual(Path(ctx.exception.path), self.registry.path)
        finally:
            self.registry.path.parent.chmod(0o700)


if __name__ == "__main__":
    unittest.main()
