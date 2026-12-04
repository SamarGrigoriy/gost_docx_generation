"""Данные главного окна: сторы, активные правила/профиль, каталог скриптов.

Вынесено из `app_window.py` по конвенции INTERFACES.md («файлы > 600 строк разбивать») и
чтобы слой «что приложение хранит» был отдельно от слоя «как окно выглядит». Миксин
используется только как `GostApp(AppDataMixin, ctk.CTk)` и обращается к атрибутам окна
(`self.app_state`, `self.dirs`, `self.log`, `self.status_labels`).
"""

from __future__ import annotations

import traceback
from typing import Any

from app import constants as C
from app.core import config, profile_store, rules_store, script_catalog, script_registry
from app.strings import t
from app.ui import dialogs


class AppDataMixin:
    """Загрузка и хранение общих данных, о которых знают все вкладки."""

    def init_stores(self) -> None:
        self.rules_store = rules_store.RulesStore(self.dirs)
        self.profile_store = profile_store.ProfileStore(self.dirs)
        self.script_registry = script_registry.ScriptRegistry(self.dirs)
        self.script_catalog = script_catalog.ScriptCatalog(self.dirs, self.script_registry)
        self.rules: dict = {}
        self.profile: dict = {}
        self.plugins: list[script_catalog.ScriptCard] = []

    # ------------------------------------------------------------------
    # Скрипты
    # ------------------------------------------------------------------
    def reload_plugins(self, notify: bool = True) -> None:
        """Пересобрать список: каталог пользователя, внешние пути реестра, штатные скрипты."""
        try:
            self.plugins = self.script_catalog.scan(
                scripts_dir=self.scripts_dir(), include_hidden=self.show_hidden_scripts())
        except Exception as exc:
            self.plugins = []
            self.log.log_sys(t("err_generic", why=exc))
        if notify:
            self._notify("plugins")

    def show_hidden_scripts(self) -> bool:
        return bool(self.app_state.get("show_hidden_scripts"))

    def set_show_hidden_scripts(self, value: bool) -> None:
        self.app_state["show_hidden_scripts"] = bool(value)
        self.save_state()
        self.reload_plugins()

    def find_script(self, token: str) -> Any | None:
        """Карточка по ключу реестра/имени файла; используется для восстановления выбора."""
        return self.script_catalog.restore(token, self.plugins)

    def remember_script(self, card: Any) -> None:
        token = card.key if card is not None else ""
        if self.app_state.get("selected_script") != token:
            self.app_state["selected_script"] = token
            self.save_state()

    def current_script(self) -> Any | None:
        return self.find_script(str(self.app_state.get("selected_script") or ""))

    def script_categories(self) -> list[str]:
        return self.script_catalog.categories(self.plugins)

    # ------------------------------------------------------------------
    # Правила и профиль
    # ------------------------------------------------------------------
    def reload_rules(self, key: str, notify: bool = True) -> None:
        try:
            self.rules = self.rules_store.load(key)
            self.app_state["active_preset"] = key
        except FileNotFoundError:
            self.rules = dict(rules_store.DEFAULT_RULES)
            self.app_state["active_preset"] = C.DEFAULT_PRESET_KEY
            self.log.log_sys(t("rules_reset_done"))
        except Exception as exc:
            self.rules = dict(rules_store.DEFAULT_RULES)
            dialogs.exception_dialog(self, t("err_generic", why=exc), traceback.format_exc())
        self.update_status()
        if notify:
            self._notify("rules")
        self.save_state()

    def reload_profile(self, key: str, notify: bool = True) -> None:
        try:
            self.profile = self.profile_store.load(key)
            self.app_state["active_profile"] = key
        except FileNotFoundError:
            self.profile = profile_store.default_profile()
            self.app_state["active_profile"] = C.DEFAULT_PROFILE_KEY
        except Exception as exc:
            self.profile = profile_store.default_profile()
            dialogs.exception_dialog(self, t("err_generic", why=exc), traceback.format_exc())
        self.update_status()
        if notify:
            self._notify("profile")
        self.save_state()

    def set_rules(self, rules: dict, notify: bool = True) -> None:
        """Обновить активные правила после правок вкладки «Правила»."""
        self.rules = rules
        if notify:
            self._notify("rules")

    def set_profile(self, profile: dict, notify: bool = True) -> None:
        self.profile = profile
        if notify:
            self._notify("profile")

    # ------------------------------------------------------------------
    # Пути и параметры раннера
    # ------------------------------------------------------------------
    def output_dir(self) -> str:
        return str(self.app_state.get("output_dir") or self.dirs.output)

    def scripts_dir(self) -> str:
        return str(self.app_state.get("scripts_dir") or self.dirs.scripts)

    def add_recent(self, path: str) -> None:
        """Недавние файлы в state (п. 7.3), не больше MAX_RECENT_FILES."""
        recent = [p for p in self.app_state.get("recent_files") or [] if p != path]
        recent.insert(0, path)
        self.app_state["recent_files"] = recent[: C.MAX_RECENT_FILES]
        self.save_state()

    def runner_kwargs(self) -> dict:
        """Параметры ScriptRunner из настроек (п. 3.2, 10.5)."""
        mode = "external" if self.app_state.get("interpreter_mode") == "external" else "internal"
        return {
            "timeout_s": int(self.app_state.get("script_timeout_s") or C.DEFAULT_SCRIPT_TIMEOUT_S),
            "mode": mode,
            "python_path": self.app_state.get("interpreter_path") if mode == "external" else None,
        }

    # ------------------------------------------------------------------
    # Статус-строка
    # ------------------------------------------------------------------
    def update_status(self) -> None:
        if not hasattr(self, "status_labels"):
            return  # статус-строка ещё не собрана (данные грузятся до layout)
        preset = self.app_state.get("active_preset") or C.DEFAULT_PRESET_KEY
        prof = self.profile.get("name") or self.app_state.get("active_profile") or C.DEFAULT_PROFILE_KEY
        self.status_labels["preset"].configure(
            text=t("status_preset", value=f"{preset}{' · strict' if self.rules.get('strict') else ''}"))
        self.status_labels["profile"].configure(text=t("status_profile", value=prof))
        self.status_labels["output"].configure(text=t("status_output", value=self.output_dir()))

    def config(self) -> Any:
        """Доступ к модулю config для оболочек (без повторного импорта в каждом модуле)."""
        return config
