"""Форма вкладки «Генерация»: карточка скрипта, поля параметров, автоимя вывода.

Отделено от компоновки вкладки (`generator_tab.py`) по конвенции INTERFACES.md
«файлы > 600 строк разбивать»: здесь только «что показать и что собрать со
введённого», запуск и валидация остаются в остальных модулях.
"""

from __future__ import annotations

import datetime as dt
import os
import shlex
from typing import Any

from app import constants as C
from app.core import profile_store
from app.strings import t

NAME_TIME_FORMAT = "%Y-%m-%d_%H%M"  # автоимя выхода (п. 10.1)
_UNSAFE_FILENAME_CHARS = '<>:"/\\|?*'


def sanitize_filename(value: str) -> str:
    """Тема/название → безопасная основа имени файла (кириллица сохраняется)."""
    cleaned = "".join("_" if ch in _UNSAFE_FILENAME_CHARS else ch for ch in value).strip().strip(".")
    cleaned = cleaned.replace("\n", " ")[:80]
    return cleaned or "document"


class GeneratorFormMixin:
    """Методы наполнения правой колонки вкладки (общие атрибуты — в GeneratorTab)."""

    # ------------------------------------------------------------------
    # Шапка: выбранный скрипт
    # ------------------------------------------------------------------
    def render_script_chip(self) -> None:
        card = self.selected
        if card is None:
            self.script_btn.configure(text=t("gen_scripts_btn"))
            self.script_desc.configure(text=t("gen_pick_script", btn=t("gen_scripts_btn")))
            self.hook_badge.set_text("", "muted")
            return
        self.script_btn.configure(text=t("gen_script_chip", name=card.display_name))
        self.script_desc.configure(text=card.description or t("scr_no_description"))
        hook = card.rules_hook or (self.hook_menu.get() if not card.has_meta else "")
        kind = {"native": "ok", "constants": "info", "postprocess": "warning",
                "none": "muted"}.get(hook or "", "muted")
        self.hook_badge.set_text(f"rules_hook: {hook}" if hook else "", kind)

    def _render_details(self) -> None:
        """Строка «кто это»: файл, версия, путь, ошибка разбора (если есть)."""
        card = self.selected
        if card is None:
            self.script_details.configure(text="")
            return
        lines = [f"{card.file_name} · {t('gen_version', value=card.version or '?')}",
                 str(card.path)]
        if card.error:
            lines.append(t("scr_broken", why=card.error))
        self.script_details.configure(text="\n".join(lines))

    # ------------------------------------------------------------------
    # Форма параметров
    # ------------------------------------------------------------------
    def rebuild_form(self) -> None:
        for child in self.params_box.winfo_children():
            child.destroy()
        self._param_fields.clear()
        card = self.selected
        if card is None:
            self.params_hint.configure(text=t("gen_pick_script", btn=t("gen_scripts_btn")))
            self.uni_acc.set_expanded(False)
            return
        specs = list(card.params or [])
        meta = self.flat_meta()
        for i, spec in enumerate(specs):
            field = self._param_field_class()(self.params_box, spec, on_change=self._on_param_change)
            if self.use_profile.get() and field.param_id in meta and specs:
                preset = meta[field.param_id]
                if preset not in (None, ""):
                    field.set(preset)
            field.grid(row=i, column=0, sticky="ew", pady=3)
            self.params_box.grid_columnconfigure(0, weight=1)
            self._param_fields[field.param_id] = field
        show_input = (card.has_meta and (card.input or "none") != "none") or not card.has_meta
        self.uni_input.pack_forget()
        if show_input:
            self.uni_input.pack(fill="x", pady=3, before=self.uni_args)
        self.uni_acc.set_expanded(not card.has_meta)
        self.params_hint.configure(text="" if specs or not card.has_meta
                                   else t("gen_no_params_hint"))

    def _param_field_class(self) -> Any:
        from app.ui.widgets import ParamField  # лениво: миксин не тянет Tk-виджеты в core-тесты
        return ParamField

    def _on_param_change(self) -> None:
        self.sync_output_name()
        self.validate_ui()

    def on_post_toggle(self) -> None:
        self._rules_touched = True
        self.validate_ui()

    # ------------------------------------------------------------------
    # Метаданные / профиль
    # ------------------------------------------------------------------
    def flat_meta(self) -> dict:
        try:
            return profile_store.flat_meta(self.app.profile)
        except Exception:
            return {}

    def refresh_meta_summary(self) -> None:
        meta = self.flat_meta()
        if not meta:
            self.meta_summary.configure(text=t("gen_meta_summary_empty"))
            return
        pairs = "; ".join(f"{k}={v}" for k, v in sorted(meta.items()) if v not in (None, ""))
        self.meta_summary.configure(text=pairs or t("gen_meta_summary_empty"))

    def apply_default_post_flags(self) -> None:
        """Чекбокс нормализации включается при strict (п. 10.1), если юзер не трогал."""
        if not self._rules_touched:
            state = self.app.app_state
            if self.app.rules.get("strict"):
                self.cb_apply_rules.select()
            else:
                self.cb_apply_rules.deselect()
            for cb, key in ((self.cb_check_after, "check_after_generation"),
                            (self.cb_open_after, "open_after_generation")):
                if key in state:
                    cb.select() if state[key] else cb.deselect()

    def persist_post_flags(self) -> None:
        self.app.app_state["check_after_generation"] = bool(self.cb_check_after.get())
        self.app.app_state["open_after_generation"] = bool(self.cb_open_after.get())
        self.app.app_state["normalize_after_generation"] = bool(self.cb_apply_rules.get())

    # ------------------------------------------------------------------
    # Параметры запуска из формы
    # ------------------------------------------------------------------
    def collect_params(self) -> dict:
        params = {pid: f.get() for pid, f in self._param_fields.items()}
        card = self.selected
        if card is not None and not card.has_meta:
            extra = self.uni_args.get().strip()
            if extra:
                # Токены из свободной строки едут скрипту внутри JSON-параметров:
                # контракт build_argv (п. INTERFACES) не имеет отдельного канала argv.
                try:
                    params["_extra_args"] = shlex.split(extra)
                except ValueError:
                    params["_extra_args"] = extra.split()
            params["_rules_hook"] = self.hook_menu.get()
        return params

    # ------------------------------------------------------------------
    # Описание скрипта без SCRIPT_META (sidecar, п. 8.2)
    # ------------------------------------------------------------------
    def save_description(self) -> None:
        card = self.selected
        if card is None:
            return
        overrides = {
            "name": card.display_name or os.path.splitext(card.file_name)[0],
            "description": card.description or "",
            "category": card.display_category,
            "version": card.version or "1.0",
            "input": "none" if not self.uni_input.get() and not card.has_meta
            else (card.input or "file_docx"),
            "output_ext": card.output_ext or ".docx",
            "rules_hook": self.hook_menu.get() if not card.has_meta
            else (card.rules_hook or C.DEFAULT_RULES_HOOK),
            "params": [f.spec for f in self._param_fields.values()] or list(card.params or []),
        }
        path, reason = self.app.script_catalog.write_description(card, overrides)
        if path is None:
            self.log(t("gen_desc_readonly") if reason == "readonly"
                     else t("err_generic", why=reason))
            return
        self.log(t("gen_desc_saved", path=path))
        self.app.reload_plugins()

    # ------------------------------------------------------------------
    # Выходной файл (автоимя `<тема|name>_<дата_время>.docx`, п. 10.1)
    # ------------------------------------------------------------------
    def default_output_name(self) -> str:
        card = self.selected
        meta = self.flat_meta()
        # Тема из формы важнее профиля: тот же порядок, что у job._default_output (п. 19.7).
        theme = self._param_fields.get("theme")
        base = ((theme.get() if theme else "") or meta.get("theme") or meta.get("name")
                or (card.display_name if card else "")
                or (card.file_name if card else "") or "document")
        ext = (card.output_ext if card and card.output_ext else ".docx")
        stamp = dt.datetime.now().strftime(NAME_TIME_FORMAT)
        return f"{sanitize_filename(str(base))}_{stamp}{ext}"

    def reset_output_name(self) -> None:
        name = os.path.join(self.app.output_dir(), self.default_output_name())
        self._auto_output = name
        self.out_row.set(name)

    def sync_output_name(self) -> None:
        """Пересобрать автоимя, пока пользователь не вписал свой путь в поле вывода."""
        if self.selected is None:
            return
        if self.out_row.get() != getattr(self, "_auto_output", None):
            return
        self.reset_output_name()
