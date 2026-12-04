"""Дымовые проверки GUI (п. 15.1): окно собирается, вкладки открываются, колбэки работают.

Пропускаются без X-дисплея. Класс регрессий, который они ловят: `app.safe()`
не пробрасывал аргументы, а вкладка «Генерация» зовёт рабочий поток через
`Thread(target=self.app.safe(self._worker), args=(...))` — из-за этого кнопка
«Сгенерировать» навечно оставалась в состоянии «занято».
"""

from __future__ import annotations

import tempfile
import unittest


def _make_app(home: str):
    """Собрать GostApp на временном каталоге данных; None, если GUI недоступен."""
    try:
        import customtkinter as ctk  # noqa: F401

        from app.core import config
        from app.ui import app_window
    except Exception as exc:  # pragma: no cover - окружение без GUI
        raise unittest.SkipTest(f"GUI недоступен: {exc}")
    try:
        return app_window.GostApp(config.DataDirs(override=home))
    except Exception as exc:
        raise unittest.SkipTest(f"Нет дисплея для Tk: {exc}")


def _pump(win, rounds: int = 20) -> None:
    """Прокрутить события: журнал и UI-очередь обновляются только в главном цикле."""
    for _ in range(rounds):
        win.update()


def _drain(win, seconds: float = 1.5) -> None:
    """То же во времени: строки журнала приходят через after-очередь с шагом 60 мс,
    без пауз между update() они не успевают вставиться в текстбокс."""
    import time

    end = time.time() + seconds
    while time.time() < end:
        win.update()
        time.sleep(0.02)


def _close_dialogs(win) -> int:
    """Закрыть висящие модальные окна (приветствие создаётся при каждом запуске).

    Нужно, чтобы счётчик модальности главного окна был нулевым до проверок хоткеев:
    `ModalDialog` увеличивает его при создании и уменьшает при `destroy()`.
    """
    from app.ui import dialogs

    closed = 0
    for child in win.winfo_children():
        if isinstance(child, dialogs.ModalDialog):
            child.destroy()
            closed += 1
    return closed


class UiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.win = _make_app(cls._tmp.name)
        _close_dialogs(cls.win)
        cls.win.update()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.win.destroy()
        cls._tmp.cleanup()

    def test_all_tabs_open(self) -> None:
        from app.ui import app_window

        for name in app_window.TAB_ORDER:
            self.win.show_tab(name)
            self.assertEqual(self.win.active_tab, name)

    def test_safe_forwards_arguments(self) -> None:
        received: list[tuple] = []
        self.win.safe(lambda *a, **k: received.append((a, k)))("info", key=1)
        self.assertEqual(received, [(("info",), {"key": 1})])

    def test_safe_reports_errors_without_raising(self) -> None:
        def boom() -> None:
            raise ValueError("нет данных")

        self.win.safe(boom)()  # не должно бросать в вызывающий код
        _pump(self.win)
        self.assertIn("нет данных", self.win.log.get_text())

    def test_generator_select_enables_run(self) -> None:
        tab = self.win.tabs["generator"]
        info = next((p for p in self.win.plugins if "make_games" in (p.file_name or "")), None)
        self.assertIsNotNone(info, "штатный make_games должен быть в списке скриптов")
        tab.select(info)
        self.assertEqual(tab.validate(), [])
        self.assertEqual(str(tab.run_btn.cget("state")), "normal")

    def test_output_name_follows_theme_param(self) -> None:
        tab = self.win.tabs["generator"]
        info = next((p for p in self.win.plugins if "make_games" in (p.file_name or "")), None)
        tab.select(info)
        tab._param_fields["theme"].set("Математическая мозаика")
        tab._on_param_change()
        self.assertIn("Математическая мозаика", tab.out_row.get())


    def test_sidebar_bottom_buttons_are_not_clipped(self) -> None:
        """Регрессия приёмки §15.1: на экране 768 px журнал отнимал место у «Тема».

        Кнопки «Настройки/О программе/Тема» прижаты к низу сайдбара; если высота
        строки меньше запрошенной, Tk их не рисует вовсе — молча, без ошибки.
        """
        _pump(self.win)
        sidebar = self.win._tab_btns["generator"].master
        btn_bottom = self.win._theme_btn.winfo_rooty() + self.win._theme_btn.winfo_height()
        self.assertEqual(str(self.win._theme_btn.winfo_ismapped()), "1", "кнопка темы не видна")
        self.assertLessEqual(btn_bottom, sidebar.winfo_rooty() + sidebar.winfo_height(),
                             "нижние кнопки сайдбара не влезают в окно")


    def test_mouse_wheel_over_foreign_widget_does_not_crash(self) -> None:
        """CustomTkinter 6.0 на CPython 3.14 отдаёт `event.widget` строкой — патч `app.ui`."""
        import types

        import customtkinter as ctk

        frame = ctk.CTkScrollableFrame(ctk.CTkToplevel(self.win))
        frame.pack()
        _pump(self.win, 3)
        foreign = types.SimpleNamespace(widget="!toplevel!frame!button", num=4, delta=-120)
        frame._mouse_wheel_all(foreign)  # не должно бросать AttributeError
        own = types.SimpleNamespace(widget=str(frame._parent_canvas) + "!inner", num=4, delta=-120)
        self.assertTrue(frame._check_if_valid_scroll(own.widget))
        frame.master.destroy()

    def test_add_script_dialog_copies_and_names(self) -> None:
        """Окно «Добавить скрипт»: файл → имя → копирование в каталог скриптов (п. 10.1)."""
        import os
        import shutil
        import tempfile

        from app.ui import dialogs, scripts_dialog

        src_dir = tempfile.mkdtemp()
        src = os.path.join(src_dir, "qa_added.py")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("SCRIPT_META = {'name': 'QA генератор', 'input': 'none'}\n")
        copied = os.path.join(str(self.win.scripts_dir()), "qa_added.py")
        done: list = []
        originals = (dialogs.pick_file, dialogs.warn_external_script)
        dialogs.pick_file = lambda *a, **k: src
        dialogs.warn_external_script = lambda *a, **k: True
        try:
            dlg = scripts_dialog.AddScriptDialog(self.win, self.win, [],
                                                 on_done=lambda card: done.append(card))
            dlg._browse()          # читает SCRIPT_META и подставляет имя
            self.assertEqual(dlg.name_entry.get(), "QA генератор")
            dlg.name_entry.delete(0, "end")
            dlg.name_entry.insert(0, "Мой генератор")
            dlg._apply()
            self.assertTrue(os.path.isfile(copied), "скрипт не скопирован в каталог скриптов")
            self.assertEqual(len(done), 1, "on_done не вызван")
            self.assertIn("qa_added.py", {p.file_name for p in self.win.plugins})
            card = next(p for p in self.win.plugins if p.file_name == "qa_added.py")
            self.assertEqual(card.display_name, "Мой генератор")  # имя — из реестра (D53)
            self.assertEqual(card.job_script(), "qa_added.py")    # в задачу уходит имя файла
        finally:
            dialogs.pick_file, dialogs.warn_external_script = originals
            if os.path.isfile(copied):
                os.remove(copied)
            shutil.rmtree(src_dir, ignore_errors=True)
            self.win.script_registry.forget(copied)
            self.win.reload_plugins()

    def test_scripts_dialog_renames_and_hides(self) -> None:
        """Окно каталога: переименование и скрытие скрипта без изменения имени файла."""
        from app.ui import dialogs, scripts_dialog

        card = next((p for p in self.win.plugins if "make_games" in (p.file_name or "")), None)
        self.assertIsNotNone(card)
        original = dialogs.ask_text
        try:
            dlg = scripts_dialog.ScriptsDialog(self.win)
            _pump(self.win, 3)
            dlg.select(card)
            dialogs.ask_text = lambda *a, **k: "Переименованный QA"
            dlg._rename(dlg.current)
            fresh = next(p for p in self.win.plugins if p.file_name == card.file_name)
            self.assertEqual(fresh.display_name, "Переименованный QA")
            self.assertEqual(fresh.file_name, card.file_name)

            dialogs.ask_text = lambda *a, **k: None      # отмена — имя не меняется
            dlg._rename(fresh)
            self.assertEqual(next(p for p in self.win.plugins
                                  if p.file_name == card.file_name).display_name,
                             "Переименованный QA")

            dlg.select(fresh)
            dlg._set_hidden(dlg.current, True)
            self.assertNotIn(card.file_name, {p.file_name for p in self.win.plugins})
            dlg.hidden_cb.select()
            dlg._toggle_hidden()
            self.assertIn(card.file_name, {p.file_name for p in self.win.plugins})
            dlg._set_hidden(next(p for p in self.win.plugins
                                 if p.file_name == card.file_name), False)
            self.win.script_registry.forget(card.path)   # не влияем на другие тесты
            self.win.reload_plugins()
            dlg.destroy()
        finally:
            dialogs.ask_text = original

    def test_selected_script_restores_from_state(self) -> None:
        """Выбор переживает перезапуск: selected_script в state.json → карточка на вкладке."""
        from app.ui import app_window

        card = next((p for p in self.win.plugins if "make_games" in (p.file_name or "")), None)
        self.win.select_script(card)
        self.assertEqual(self.win.app_state["selected_script"], card.key)
        second = app_window.GostApp(self.win.dirs)
        try:
            restored = second.current_script()
            self.assertIsNotNone(restored)
            self.assertEqual(restored.file_name, card.file_name)
            self.assertEqual(second.tabs["generator"].selected.file_name, card.file_name)
        finally:
            second.destroy()

    def test_hotkeys_blocked_while_modal_open(self) -> None:
        """Пока открыто модальное окно, Ctrl+G/F5 не должны трогать вкладку и плодить окна."""
        from app.ui import scripts_dialog

        tab = self.win.tabs["generator"]
        calls: list = []
        tab.generate = lambda: calls.append("generate")
        self.assertEqual(_close_dialogs(self.win), 0, "после setUpClass остались модальные окна")
        self.assertFalse(self.win.modal_open())
        dlg = scripts_dialog.ScriptsDialog(self.win)
        _pump(self.win, 3)
        try:
            self.assertTrue(self.win.modal_open())
            self.win._hotkey_generate()
            self.win._hotkey_refresh()
            self.assertEqual(calls, [])
        finally:
            dlg.destroy()
        _pump(self.win, 3)
        self.assertFalse(self.win.modal_open())

    def test_open_scripts_dir_reports_outcome_in_journal(self) -> None:
        """Кнопка «Открыть папку скриптов» отчитывается в журнале в обоих исходах.

        Без строки в журнале клик выглядит мёртвым: просмотрщик мог переиспользовать своё
        окно (нового не появляется) или отказаться открывать каталог — пользователю нечего
        читать на экране. Подменяем `xdg-open` на скрипт с нужным кодом возврата.
        """
        import os
        import shutil
        import sys
        import tempfile

        from app.strings import t
        from app.ui import scripts_dialog

        if not sys.platform.startswith("linux"):
            self.skipTest("механизм xdg-open проверяется на Linux")
        scripts = str(self.win.scripts_dir())
        old_path = os.environ["PATH"]
        dirs: list[str] = []

        def fake_handler(rc: int, note: str) -> str:
            d = tempfile.mkdtemp()
            dirs.append(d)
            script = os.path.join(d, "xdg-open")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(f"#!/bin/sh\nprintf '%s' '{note}' >&2\nexit {rc}\n")
            os.chmod(script, 0o755)
            return d

        dlg = scripts_dialog.ScriptsDialog(self.win)
        _pump(self.win, 3)
        try:
            os.environ["PATH"] = fake_handler(1, "нет метода") + os.pathsep + old_path
            self.win.log.clear()
            dlg._open_scripts_dir()
            _drain(self.win)
            text = self.win.log.get_text()
            self.assertIn(t("open_error", path=scripts,
                            why=t("open_failed", code=1, why="нет метода")), text)

            os.environ["PATH"] = fake_handler(0, "") + os.pathsep + old_path
            self.win.log.clear()
            dlg._open_scripts_dir()
            _drain(self.win)
            self.assertIn(t("open_done", path=scripts), self.win.log.get_text())
        finally:
            dlg.destroy()
            os.environ["PATH"] = old_path
            for d in dirs:
                shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
