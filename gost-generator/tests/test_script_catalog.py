"""Тесты app.core.script_catalog: обход каталогов, имена, дедуп, добавление, скрытие."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core import config, script_catalog as sc, script_registry as reg

META = """SCRIPT_META = {{"name": "{name}", "description": "Описание", "category": "{cat}",
             "version": "1.0", "input": "file_md", "output_ext": ".docx",
             "rules_hook": "postprocess",
             "params": [{{"id": "theme", "label": "Тема", "type": "text", "default": ""}}]}}
"""
NO_META = "import sys\nprint(sys.argv)\n"


class CatalogTestCase(unittest.TestCase):
    """home — каталог данных пользователя, project/scripts — штатные скрипты (аналог _MEIPASS)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self.project = self.home / "project"
        (self.project / "scripts").mkdir(parents=True)
        self.dirs = config.DataDirs(override=self.home, project_dir=self.project)
        self.dirs.ensure()
        self.registry = reg.ScriptRegistry(self.dirs)
        self.catalog = sc.ScriptCatalog(self.dirs, self.registry)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def put(self, name: str, *, in_project: bool = False, meta: bool = True,
            label: str = "", body: str | None = None) -> Path:
        base = self.project / "scripts" if in_project else self.dirs.scripts
        base.mkdir(parents=True, exist_ok=True)
        path = base / name
        text = body if body is not None else (META.format(name=label or path.stem,
                                                          cat="Учебные работы") if meta
                                              else NO_META)
        path.write_text(text, encoding="utf-8")
        return path

    def card(self, name: str) -> sc.ScriptCard:
        found = [c for c in self.catalog.scan(include_hidden=True) if c.file_name == name]
        self.assertTrue(found, f"карточка {name} не найдена")
        return found[0]


class ScanTests(CatalogTestCase):
    def test_scan_reads_user_and_bundled(self) -> None:
        self.put("mkdocx.py", in_project=True, label="Markdown → DOCX")
        self.put("my_gen.py", label="Мой генератор")
        names = {c.file_name for c in self.catalog.scan()}
        self.assertEqual(names, {"mkdocx.py", "my_gen.py"})

    def test_dedup_user_script_wins_over_bundled(self) -> None:
        """Одинаковые имена в двух каталогах — одна строка, и это файл пользователя (D54)."""
        bundled = self.put("mkdocx.py", in_project=True, label="Штатный")
        user = self.put("mkdocx.py", label="Пользовательский")
        cards = [c for c in self.catalog.scan() if c.file_name == "mkdocx.py"]
        self.assertEqual(len(cards), 1)
        self.assertEqual(Path(cards[0].info.path), user)
        self.assertNotEqual(Path(cards[0].info.path), bundled)
        self.assertEqual(cards[0].origin, sc.ORIGIN_USER)

    def test_name_priority_registry_over_meta(self) -> None:
        path = self.put("mkdocx.py", label="Из SCRIPT_META")
        self.assertEqual(self.card("mkdocx.py").display_name, "Из SCRIPT_META")
        self.registry.set_name(path, "Реестр важнее")
        card = self.card("mkdocx.py")
        self.assertEqual(card.display_name, "Реестр важнее")
        self.assertTrue(card.name_custom)
        self.assertEqual(card.name_source(), "registry")

    def test_name_priority_over_sidecar(self) -> None:
        from app.core import plugin_loader
        path = self.put("novel.py", meta=False)
        plugin_loader.save_sidecar(plugin_loader.build_info(path), name="Из sidecar")
        self.assertEqual(self.card("novel.py").display_name, "Из sidecar")
        self.registry.set_name(path, "Из реестра")
        self.assertEqual(self.card("novel.py").display_name, "Из реестра")

    def test_script_without_meta_shows_stem(self) -> None:
        self.put("простой.py", meta=False)
        card = self.card("простой.py")
        self.assertFalse(card.has_meta)
        self.assertEqual(card.display_name, "простой")
        self.assertEqual(card.name_source(), "file_name")

    def test_hidden_excluded_and_restored_with_flag(self) -> None:
        path = self.put("mkdocx.py", label="Скрытый")
        self.registry.set_hidden(path, True)
        self.assertEqual([c.file_name for c in self.catalog.scan()], [])
        shown = self.catalog.scan(include_hidden=True)
        self.assertEqual([c.file_name for c in shown], ["mkdocx.py"])
        self.assertTrue(shown[0].hidden)

    def test_category_override_from_registry(self) -> None:
        path = self.put("karta.py", label="Техкарта")
        self.registry.set_category(path, "Педагогика")
        self.assertEqual(self.card("karta.py").display_category, "Педагогика")

    def test_scan_does_not_execute_script(self) -> None:
        marker = self.home / "marker.txt"
        self.put("bad.py", body=f"open(r'{marker}', 'w').write('x')\n")
        self.catalog.scan()
        self.assertFalse(marker.exists(), "сканирование не должно исполнять код скрипта")

    def test_broken_script_stays_in_list_with_error(self) -> None:
        self.put("broken.py", body="SCRIPT_META = 1 +\n")
        card = self.card("broken.py")
        self.assertTrue(card.error)
        self.assertFalse(card.can_select())


class SearchGroupTests(CatalogTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.put("a_games.py", label="Подборка игр", body=META.format(
            name="Подборка игр", cat="Педагогика"))
        self.put("b_mkdocx.py", label="Markdown → DOCX", body=META.format(
            name="Markdown → DOCX", cat="Учебные работы"))

    def test_search_by_name_and_file(self) -> None:
        self.assertEqual([c.file_name for c in self.catalog.search(self.catalog.scan(), "подборка")],
                         ["a_games.py"])
        self.assertEqual([c.file_name for c in self.catalog.search(self.catalog.scan(), "MKDOCX")],
                         ["b_mkdocx.py"])
        self.assertEqual(len(self.catalog.search(self.catalog.scan(), "")), 2)

    def test_group_by_category_sorted(self) -> None:
        groups = self.catalog.group_by_category(self.catalog.scan())
        self.assertEqual(list(groups), ["Педагогика", "Учебные работы"])

    def test_categories_include_registry_values(self) -> None:
        self.registry.set_category(self.put("c.py", label="C"), "Свои")
        self.assertIn("Свои", self.catalog.categories(self.catalog.scan()))

    def test_name_duplicates_detected(self) -> None:
        self.put("d.py", label="Подборка игр")
        cards = self.catalog.scan()
        self.assertEqual(self.catalog.name_duplicates(cards), {"Подборка игр"})


class RestoreTests(CatalogTestCase):
    def test_restore_by_key_then_by_file_name(self) -> None:
        path = self.put("mkdocx.py", label="Markdown → DOCX")
        cards = self.catalog.scan()
        self.assertEqual(self.catalog.restore(reg.normalize_key(path), cards).file_name,
                         "mkdocx.py")
        # Путь сменился (перенос каталога данных) — срабатывает резервный канал по имени файла.
        self.assertEqual(self.catalog.restore("/other/place/mkdocx.py", cards).file_name,
                         "mkdocx.py")
        self.assertEqual(self.catalog.restore("mkdocx", cards).file_name, "mkdocx.py")

    def test_restore_unknown_returns_none(self) -> None:
        self.put("mkdocx.py", label="X")
        self.assertIsNone(self.catalog.restore("", self.catalog.scan()))
        self.assertIsNone(self.catalog.restore("нет-такого.py", self.catalog.scan()))


class ImportTests(CatalogTestCase):
    def test_import_copies_and_sets_name_and_category(self) -> None:
        src = self.home / "чужая_генерация.py"
        src.write_text(META.format(name="Чужая", cat="Чужие"), encoding="utf-8")
        result = self.catalog.import_script(src, display_name="Моя генерация",
                                            category="Мои работы")
        self.assertTrue(result.ok)
        self.assertTrue(result.copied)
        self.assertEqual(Path(result.dest).parent, self.dirs.scripts)
        card = result.card
        assert card is not None
        self.assertEqual(card.display_name, "Моя генерация")
        self.assertEqual(card.display_category, "Мои работы")
        self.assertEqual(card.origin, sc.ORIGIN_USER)
        # Имя для задачи остаётся именем файла: контракт CLI/job не ломается (D53).
        self.assertEqual(card.job_script(), "чужая_генерация.py")

    def test_import_same_content_is_idempotent(self) -> None:
        src = self.home / "gen.py"
        src.write_text(META.format(name="Ген", cat="Тест"), encoding="utf-8")
        first = self.catalog.import_script(src, display_name="Ген")
        second = self.catalog.import_script(src, display_name="Ген")
        self.assertTrue(second.ok)
        self.assertTrue(second.already_there)
        self.assertFalse(second.copied)
        self.assertEqual(first.dest, second.dest)
        self.assertEqual(len(self.catalog.scan()), 1)

    def test_import_name_collision_creates_suffix(self) -> None:
        self.put("gen.py", label="Занятый")
        src = self.home / "gen.py"
        src.write_text(META.format(name="Другой", cat="Тест"), encoding="utf-8")
        result = self.catalog.import_script(src, display_name="Другой")
        self.assertTrue(result.ok)
        self.assertTrue(result.renamed_dest)
        self.assertEqual(Path(result.dest).name, "gen_2.py")

    def test_import_without_copy_keeps_external_path(self) -> None:
        src = self.home / "вне.py"
        src.write_text(META.format(name="Вне", cat="Тест"), encoding="utf-8")
        result = self.catalog.import_script(src, copy_to_scripts=False)
        self.assertTrue(result.ok)
        self.assertFalse(result.copied)
        self.assertEqual(Path(result.dest), src)
        self.assertEqual(self.catalog.scan()[0].origin, sc.ORIGIN_EXTERNAL)
        # Внешний путь переживает «пересканирование»: он в реестре, а не в памяти вкладки.
        fresh = sc.ScriptCatalog(self.dirs, reg.ScriptRegistry(self.dirs))
        self.assertEqual([c.file_name for c in fresh.scan()], ["вне.py"])

    def test_import_missing_file_fails(self) -> None:
        result = self.catalog.import_script(self.home / "нет.py")
        self.assertFalse(result.ok)
        self.assertTrue(result.error)

    def test_import_broken_script_reports_problems(self) -> None:
        src = self.home / "broken.py"
        src.write_text("SCRIPT_META = (\n", encoding="utf-8")
        result = self.catalog.import_script(src)
        self.assertFalse(result.ok)
        self.assertTrue(result.problems)


class RemoveAndDescriptionTests(CatalogTestCase):
    def test_remove_external_forgets_path_only(self) -> None:
        src = self.home / "вне.py"
        src.write_text(META.format(name="Вне", cat="Т"), encoding="utf-8")
        self.catalog.import_script(src, copy_to_scripts=False)
        card = self.catalog.scan()[0]
        ok, kind = self.catalog.remove(card)
        self.assertTrue(ok)
        self.assertEqual(kind, "external")
        self.assertTrue(src.is_file(), "файл удалять нельзя (п. 12)")
        self.assertEqual(self.catalog.scan(), [])

    def test_remove_user_script_hides_it(self) -> None:
        self.put("mkdocx.py", label="Markdown")
        card = self.catalog.scan()[0]
        ok, kind = self.catalog.remove(card)
        self.assertTrue(ok)
        self.assertEqual(kind, "hidden")
        self.assertEqual(self.catalog.scan(), [])
        self.assertEqual(len(self.catalog.scan(include_hidden=True)), 1)

    def test_unhide_all_returns_scripts(self) -> None:
        self.put("mkdocx.py", label="Markdown")
        self.catalog.remove(self.catalog.scan()[0])
        self.assertEqual(self.catalog.unhide_all(), 1)
        self.assertEqual(len(self.catalog.scan()), 1)

    def test_bundled_script_is_not_writable(self) -> None:
        """Штатный скрипт (в exe — `_MEIPASS`): sidecar туда не пишем, имя уходит в реестр (D50)."""
        self.put("mkdocx.py", in_project=True, label="Штатный")
        card = self.catalog.scan()[0]
        self.assertEqual(card.origin, sc.ORIGIN_BUNDLED)
        self.assertFalse(card.writable)
        path, reason = self.catalog.write_description(card, {"name": "X"})
        self.assertIsNone(path)
        self.assertEqual(reason, "readonly")

    def test_rename_bundled_script_keeps_file(self) -> None:
        bundled = self.put("mkdocx.py", in_project=True, label="Штатный")
        card = self.catalog.scan()[0]
        renamed = self.catalog.rename(card, "Реферат по ГОСТ 7.32")
        self.assertEqual(renamed.display_name, "Реферат по ГОСТ 7.32")
        self.assertEqual(bundled.read_text(encoding="utf-8"),
                         META.format(name="Штатный", cat="Учебные работы"))

    def test_write_description_for_user_script_makes_sidecar(self) -> None:
        from app.core import plugin_loader
        path = self.put("novel.py", meta=False)
        card = self.card("novel.py")
        self.assertTrue(card.writable)
        saved, reason = self.catalog.write_description(
            card, {"name": "Описанный", "rules_hook": "native"})
        self.assertIsNone(reason)
        assert saved is not None
        self.assertTrue(saved.is_file())
        meta = plugin_loader.load_meta_for_path(path)
        assert meta is not None
        self.assertEqual(meta["name"], "Описанный")
        self.assertEqual(self.card("novel.py").display_name, "Описанный")

    def test_prune_missing_drops_dead_external(self) -> None:
        src = self.home / "вне.py"
        src.write_text(META.format(name="Вне", cat="Т"), encoding="utf-8")
        self.catalog.import_script(src, copy_to_scripts=False)
        src.unlink()
        removed = self.catalog.prune_missing()
        self.assertEqual(len(removed), 1)
        self.assertEqual(self.catalog.scan(include_hidden=True), [])


if __name__ == "__main__":
    unittest.main()
