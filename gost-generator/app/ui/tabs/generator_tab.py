"""Вкладка «Генерация» (п. 10.1, DECISIONS D52).

Три вещи на экране всегда: какой скрипт выбран, его параметры и кнопка запуска.
Список генераторов, поиск и все действия со скриптами живут в модальном окне
`app/ui/scripts_dialog.py`, сюда приходит только выбранная карточка. Логика
наполнения формы — в `generator_form.py`, запуск — в `generator_run.py`.
"""

from __future__ import annotations

import os
import threading
from typing import Any

import customtkinter as ctk

from app import constants as C
from app.strings import t
from app.ui import dialogs, scripts_dialog
from app.ui.dir_actions import open_dir_logged
from app.ui.widgets import Badge, FilePickerRow, SectionAccordion, with_tip
from app.ui.tabs.generator_form import GeneratorFormMixin
from app.ui.tabs.generator_run import GeneratorRunMixin

# Метрики компоновки вкладки.
BTN_H = 40
BTN_H_SM = 28
SMALL_BTN_W = 150
CHIP_W = 300
WRAP = 520
HOOK_MENU_W = 200
LABEL_W = 240
PARAMS_TITLE_KEY = "gen_params"


class GeneratorTab(GeneratorFormMixin, GeneratorRunMixin, ctk.CTkFrame):
    def __init__(self, master: Any, app: Any):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.selected: Any | None = None
        self._param_fields: dict[str, Any] = {}
        self._runner: Any | None = None
        self._thread: threading.Thread | None = None
        self._busy = False
        self._rules_touched = False

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._build_header()
        self._build_body()
        self._build_actions()

        app.bind_observer(self._on_app_event)
        self.select(self.app.current_script())

    # ------------------------------------------------------------------
    # Шапка: выбранный скрипт
    # ------------------------------------------------------------------
    def _build_header(self) -> None:
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(4, 8))
        head.grid_columnconfigure(0, weight=1)

        row = ctk.CTkFrame(head, fg_color="transparent")
        row.grid(row=0, column=0, sticky="w")
        self.script_btn = with_tip(
            ctk.CTkButton(row, text=t("gen_scripts_btn"), width=CHIP_W, height=BTN_H,
                          anchor="w", command=self.app.safe(self.open_scripts)),
            t("gen_scripts_tip"))
        self.script_btn.pack(side="left")
        self.hook_badge = Badge(row, "", kind="muted")
        self.hook_badge.pack(side="left", padx=8)

        self.script_desc = ctk.CTkLabel(head, text="", anchor="w", justify="left",
                                        wraplength=WRAP)
        self.script_desc.grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.script_details = ctk.CTkLabel(head, text="", anchor="w", justify="left",
                                           wraplength=WRAP)
        self.script_details.grid(row=2, column=0, sticky="w")

    def open_scripts(self) -> None:
        scripts_dialog.ScriptsDialog(self.app, on_select=self.select)

    def select(self, card: Any) -> None:
        """Выбор скрипта: из окна каталога или при восстановлении состояния."""
        self.selected = card
        self.app.remember_script(card)
        self.render_script_chip()
        self._render_details()
        self.rebuild_form()
        if card is not None:
            self.reset_output_name()
        self.refresh_meta_summary()
        self.apply_default_post_flags()
        self.validate_ui()

    # ------------------------------------------------------------------
    # Тело: параметры + свёрнутые секции
    # ------------------------------------------------------------------
    def _build_body(self) -> None:
        scroll = ctk.CTkScrollableFrame(self, label_text="")
        scroll.grid(row=1, column=0, sticky="nsew")
        scroll.grid_columnconfigure(0, weight=1)
        self.right = scroll

        self.params_acc = SectionAccordion(scroll, t(PARAMS_TITLE_KEY), expanded=True)
        self.params_acc.grid(row=0, column=0, sticky="ew", padx=4, pady=4)
        self.params_box = ctk.CTkFrame(self.params_acc.body, fg_color="transparent")
        self.params_box.pack(fill="x")
        self.params_hint = ctk.CTkLabel(self.params_acc.body, text="", anchor="w",
                                        justify="left", wraplength=WRAP)
        self.params_hint.pack(fill="x")

        # -- универсальные поля для скриптов без меты (п. 8.2) -----------------
        self.uni_acc = SectionAccordion(scroll, t("gen_universal"), expanded=False)
        self.uni_acc.grid(row=1, column=0, sticky="ew", padx=4, pady=4)
        ub = self.uni_acc.body
        self.uni_input = FilePickerRow(ub, label=t("gen_input"), kind="file",
                                       on_change=self.validate_ui)
        self.uni_input.pack(fill="x", pady=3)
        self.uni_args = ctk.CTkEntry(ub, placeholder_text=t("gen_extra_args"))
        self.uni_args.pack(fill="x", pady=3)
        self.uni_args.bind("<KeyRelease>", lambda _e: self.validate_ui(), add="+")
        hook_row = ctk.CTkFrame(ub, fg_color="transparent")
        hook_row.pack(fill="x", pady=3)
        ctk.CTkLabel(hook_row, text=t("gen_rules_hook"), width=LABEL_W, anchor="w").pack(side="left")
        self.hook_menu = ctk.CTkOptionMenu(hook_row, values=list(C.RULES_HOOKS), width=HOOK_MENU_W)
        self.hook_menu.set(C.DEFAULT_RULES_HOOK)
        self.hook_menu.pack(side="left")
        ctk.CTkButton(ub, text=t("gen_save_desc"), width=SMALL_BTN_W, fg_color="gray40",
                      command=self.app.safe(self.save_description)).pack(anchor="w", pady=6)

        # -- метаданные ---------------------------------------------------------
        self.meta_acc = SectionAccordion(scroll, t("gen_meta_block"), expanded=False)
        self.meta_acc.grid(row=2, column=0, sticky="ew", padx=4, pady=4)
        mb = self.meta_acc.body
        self.use_profile = ctk.CTkCheckBox(mb, text=t("gen_meta_from_profile"),
                                           command=self._on_use_profile_toggle)
        self.use_profile.select()
        self.use_profile.pack(anchor="w", pady=3)
        self.meta_summary = ctk.CTkLabel(mb, text="", anchor="w", justify="left",
                                         wraplength=WRAP)
        self.meta_summary.pack(anchor="w", pady=3)
        ctk.CTkButton(mb, text=t("gen_meta_edit"), width=SMALL_BTN_W, fg_color="gray40",
                      command=lambda: self.app.show_tab("profile")).pack(anchor="w", pady=3)

        # -- пост-операции ------------------------------------------------------
        self.post_acc = SectionAccordion(scroll, t("gen_post_block"), expanded=False)
        self.post_acc.grid(row=3, column=0, sticky="ew", padx=4, pady=4)
        pb = self.post_acc.body
        self.cb_apply_rules = ctk.CTkCheckBox(pb, text=t("gen_check_apply_rules"),
                                              command=self.on_post_toggle)
        self.cb_check_after = ctk.CTkCheckBox(pb, text=t("gen_check_after"),
                                              command=self.on_post_toggle)
        self.cb_open_after = ctk.CTkCheckBox(pb, text=t("gen_check_open"),
                                             command=self.on_post_toggle)
        for cb in (self.cb_apply_rules, self.cb_check_after, self.cb_open_after):
            cb.pack(anchor="w", pady=2)

        self.out_row = FilePickerRow(scroll, label=t("gen_output"), kind="file_save",
                                     on_change=self.validate_ui)
        self.out_row.grid(row=4, column=0, sticky="ew", padx=4, pady=6)

    def _on_use_profile_toggle(self) -> None:
        self.rebuild_form()
        self.validate_ui()

    # ------------------------------------------------------------------
    # Действия (всегда видны под прокруткой)
    # ------------------------------------------------------------------
    def _build_actions(self) -> None:
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        self.run_btn = ctk.CTkButton(actions, text=t("btn_generate"), height=BTN_H,
                                     command=self.app.safe(self.generate))
        self.run_btn.pack(side="left")
        self.cancel_btn = ctk.CTkButton(actions, text=t("log_cancel"), width=SMALL_BTN_W,
                                        height=BTN_H, fg_color=C.CANCEL_COLOR_IDLE,
                                        state="disabled",
                                        command=self.app.safe(self.cancel))
        self.cancel_btn.pack(side="left", padx=8)
        ctk.CTkButton(actions, text=t("btn_open_output"), width=SMALL_BTN_W, height=BTN_H,
                      fg_color="gray40",
                      command=self.app.safe(self.open_output_dir)).pack(side="left")
        self.result_badge = Badge(actions, "", kind="muted")
        self._result_badge_packed = False
        self.errors_lbl = ctk.CTkLabel(self, text="", anchor="w", justify="left",
                                       text_color="#e57373", wraplength=WRAP)
        self.errors_lbl.grid(row=3, column=0, sticky="w", pady=(2, 4))

    def set_result_badge(self, text: str, kind: str = "muted") -> None:
        """Пустой бейдж не рисуется: Tk показывает вместо него серую заглушку."""
        if text and not self._result_badge_packed:
            self.result_badge.pack(side="left", padx=8)
            self._result_badge_packed = True
        elif not text and self._result_badge_packed:
            self.result_badge.pack_forget()
            self._result_badge_packed = False
        self.result_badge.set_text(text, kind)

    def open_output_dir(self) -> None:
        open_dir_logged(self.app, self.app.output_dir())

    def log(self, message: str) -> None:
        self.app.log.log_sys(message)

    def _on_app_event(self, topic: str) -> None:
        if topic == "plugins":
            self._sync_selected()
        elif topic == "profile":
            self.refresh_meta_summary()
            if self.selected is not None:
                self.reset_output_name()
        elif topic == "rules":
            self.apply_default_post_flags()
            self.render_script_chip()

    def _sync_selected(self) -> None:
        """После обновления каталога карточка могла исчезнуть или получить новое имя."""
        token = self.selected.key if self.selected is not None else ""
        fresh = self.app.find_script(token) if token else None
        self.selected = fresh
        self.render_script_chip()
        self._render_details()
        self.rebuild_form()
        self.validate_ui()

    # ------------------------------------------------------------------
    # Валидация до запуска (инлайн, п. 10.1)
    # ------------------------------------------------------------------
    def validate(self) -> list[str]:
        errors: list[str] = []
        card = self.selected
        if card is None:
            return [t("gen_pick_script", btn=t("gen_scripts_btn"))]
        if card.error:
            return [t("scr_broken", why=card.error)]
        if not card.can_select():
            return [t("scr_missing", path=card.path)]
        for field in self._param_fields.values():
            err = field.validate()
            if err:
                errors.append(err)
        needs_input = (card.has_meta and (card.input or "none") in
                       ("file_md", "file_docx", "folder")) or not card.has_meta
        input_path = self.uni_input.get()
        if needs_input:
            if not input_path:
                errors.append(t("gen_err_required", label=t("gen_input")))
            elif not os.path.exists(input_path):
                errors.append(t("gen_err_input_missing"))
        out = self.out_row.get()
        if not out:
            errors.append(t("gen_err_required", label=t("gen_output")))
        else:
            out_dir = os.path.dirname(os.path.abspath(out))
            if not os.path.isdir(out_dir):
                parent = os.path.dirname(out_dir)
                if not (os.path.isdir(parent) and os.access(parent, os.W_OK)):
                    errors.append(t("gen_err_output_dir"))
            elif not os.access(out_dir, os.W_OK):
                errors.append(t("gen_err_output_dir"))
            want_ext = card.output_ext or ".docx"
            if not out.lower().endswith(want_ext.lower()):
                errors.append(t("gen_err_ext", ext=want_ext))
        try:
            from app.core import job
            errors.extend(t("gen_err_job", details=x) for x in job.validate_job(self._job_dict()))
        except ImportError:
            pass  # job-модуль факультативен для UI-пути
        return errors

    def _job_dict(self) -> dict:
        """Конверт задачи по схеме §19.7 — используется и для валидации, и для запуска."""
        card = self.selected
        job = {
            "schema_version": C.SCHEMA_VERSION,
            # В конверт всегда имя файла, а не пользовательское имя (DECISIONS D53).
            "script": card.job_script() if card else "",
            "params": self.collect_params(),
            "rules": self.app.app_state.get("active_preset") or C.DEFAULT_PRESET_KEY,
            "profile": self.app.app_state.get("active_profile") or C.DEFAULT_PROFILE_KEY,
            "output": self.out_row.get(),
            "post": {
                "normalize": bool(self.cb_apply_rules.get()),
                "check": bool(self.cb_check_after.get()),
                "fail_on": "error",
            },
        }
        # Пустой input не передаём вовсе: null не проходит валидацию схемы (п. 19.7).
        if self.uni_input.get():
            job["input"] = self.uni_input.get()
        return job

    def validate_ui(self) -> None:
        if self._busy:
            return
        errors = self.validate()
        self.errors_lbl.configure(text="\n".join(errors))
        self.run_btn.configure(state="disabled" if errors else "normal")
