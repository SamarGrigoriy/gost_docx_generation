"""Окно «Список скриптов» (п. 10.1, DECISIONS D50–D55).

Главная вкладка «Генерация» от этого окна отвязана: здесь и поиск, и карточка, и все
действия над списком (имя, категория, скрыть, отключить, добавить). Модификации идут
через `app.core.script_catalog`, который пишет пользовательские имена в реестр
`scripts_index.json` — имя файла при этом не меняется, поэтому CLI и файлы задач
продолжают находить скрипт по прежнему имени (D53).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import customtkinter as ctk

from app import constants as C
from app.core import plugin_loader, script_catalog as sc
from app.strings import t
from app.ui import dialogs, dir_actions
from app.ui.widgets import Badge, with_tip

DLG_W = 900
DLG_H = 620
LIST_W = 360
CARD_W = 420
BTN_H = 30
BTN_SM = 26
ROW_BTN_W = 150
WRAP = CARD_W - 40
ORIGIN_BADGES = {
    sc.ORIGIN_USER: ("ok", "scr_origin_user"),
    sc.ORIGIN_BUNDLED: ("info", "scr_origin_bundled"),
    sc.ORIGIN_EXTERNAL: ("warning", "scr_origin_external"),
}
NAME_SOURCE_KEYS = {
    "registry": "scr_name_source_user",
    "sidecar": "scr_name_source_sidecar",
    "script_meta": "scr_name_source_meta",
    "file_name": "scr_name_source_file",
}


class ScriptsDialog(dialogs.ModalDialog):
    """Модальное окно каталога: список по категориям + карточка скрипта + действия."""

    def __init__(self, app: Any, on_select: Callable[[Any], None] | None = None):
        super().__init__(app, t("scr_title"), DLG_W, DLG_H, resizable=True)
        self.app = app
        self.on_select = on_select
        self.cards: list[Any] = []
        self.current: Any | None = None
        self.minsize(MIN_W, MIN_H)

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._build_toolbar()
        self._build_body()
        self._build_footer()
        self.refresh(keep_selection=True)

    # ------------------------------------------------------------------
    # Компановка
    # ------------------------------------------------------------------
    def _build_toolbar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        bar.grid_columnconfigure(0, weight=1)

        self.search = ctk.CTkEntry(bar, placeholder_text=t("scr_search"))
        self.search.grid(row=0, column=0, rowspan=2, sticky="ew", padx=(0, 6))
        self.search.bind("<KeyRelease>", lambda _e: self._rebuild_list(), add="+")

        top = ctk.CTkFrame(bar, fg_color="transparent")
        top.grid(row=0, column=1, columnspan=2, pady=(0, 2))
        ctk.CTkButton(top, text=t("scr_add"), height=BTN_H, width=ROW_BTN_W,
                      command=self.app.safe(self.add_script)).pack(side="left", padx=3)
        ctk.CTkButton(top, text=t("scr_refresh"), height=BTN_H, width=BTN_SM * 2,
                      fg_color="gray40",
                      command=self.app.safe(lambda: self.refresh(True))).pack(side="left", padx=3)

        bottom = ctk.CTkFrame(bar, fg_color="transparent")
        bottom.grid(row=1, column=1, columnspan=2)
        self.hidden_cb = ctk.CTkCheckBox(bottom, text=t("scr_show_hidden"),
                                         command=self._toggle_hidden)
        self.hidden_cb.select(bool(self.app.app_state.get("show_hidden_scripts")))
        self.hidden_cb.pack(side="left", padx=3)
        ctk.CTkButton(bottom, text=t("scr_open_dir"), height=BTN_SM, width=BTN_SM * 3,
                      fg_color="gray40", command=self._open_scripts_dir).pack(side="left", padx=3)
        # Редкое действие: показываем кнопку, только когда в списке есть скрытые скрипты,
        # иначе полоса инструментов превращается в ряд одинаковых серых кнопок.
        self.unhide_btn = ctk.CTkButton(bottom, text=t("scr_unhide_all"), height=BTN_SM,
                                        width=BTN_SM * 3, fg_color="gray40",
                                        command=self._unhide_all)

    def _build_body(self) -> None:
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=8, pady=4)
        body.grid_columnconfigure(0, weight=0)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.list_frame = ctk.CTkScrollableFrame(body, label_text="", width=LIST_W)
        self.list_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.list_frame.grid_columnconfigure(0, weight=1)

        self.card_frame = ctk.CTkScrollableFrame(body, label_text="")
        self.card_frame.grid(row=0, column=1, sticky="nsew")
        self.card_frame.grid_columnconfigure(0, weight=1)

    def _build_footer(self) -> None:
        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.grid(row=2, column=0, sticky="ew", padx=8, pady=(4, 8))
        self.summary_lbl = ctk.CTkLabel(foot, text="", anchor="w")
        self.summary_lbl.pack(side="left")
        ctk.CTkButton(foot, text=t("dlg_close"), width=ROW_BTN_W, fg_color="gray40",
                      command=self.destroy).pack(side="right")
        self.use_btn = ctk.CTkButton(foot, text=t("scr_use"), width=ROW_BTN_W,
                                     command=self.app.safe(self._use_current))
        self.use_btn.pack(side="right", padx=6)

    # ------------------------------------------------------------------
    # Список
    # ------------------------------------------------------------------
    def refresh(self, keep_selection: bool = True) -> None:
        token = self.current.key if (keep_selection and self.current) else ""
        self.app.reload_plugins()
        self.cards = list(self.app.plugins)
        self.current = (self.app.script_catalog.restore(token, self.cards)
                        if token else None)
        self._rebuild_list()
        self._render_card()
        self._render_footer()

    def _visible(self) -> list[Any]:
        return self.app.script_catalog.search(self.cards, self.search.get())

    def _rebuild_list(self) -> None:
        for child in self.list_frame.winfo_children():
            child.destroy()
        visible = self._visible()
        if not visible:
            ctk.CTkLabel(self.list_frame, text=t("scr_empty"), wraplength=LIST_W - 40).grid(
                row=0, column=0, pady=8, padx=6)
            return
        groups = self.app.script_catalog.group_by_category(visible)
        row = 0
        for category, cards in groups.items():
            ctk.CTkLabel(self.list_frame, text=category, anchor="w",
                         font=ctk.CTkFont(weight="bold")).grid(
                row=row, column=0, sticky="w", padx=4, pady=(6, 0))
            row += 1
            for card in cards:
                self._list_row(row, card)
                row += 1

    def _list_row(self, row: int, card: Any) -> None:
        frame = ctk.CTkFrame(self.list_frame, fg_color="transparent")
        frame.grid(row=row, column=0, sticky="ew", pady=2, padx=2)
        frame.grid_columnconfigure(0, weight=1)
        label = self._row_label(card)
        btn = with_tip(
            ctk.CTkButton(frame, text=label, anchor="w", height=BTN_H,
                          fg_color="gray35" if card is self.current else "gray25",
                          command=lambda c=card: self.select(c)), label)
        btn.grid(row=0, column=0, sticky="ew")
        btn.bind("<Double-Button-1>", lambda _e, c=card: self._pick_and_close(c), add="+")
        badges = ctk.CTkFrame(frame, fg_color="transparent")
        badges.grid(row=1, column=0, sticky="w", pady=(2, 0))
        if card.hidden:
            Badge(badges, t("scr_hidden_mark"), kind="muted").pack(side="left", padx=(0, 3))
        if card.error:
            Badge(badges, t("gen_broken_badge"), kind="error",
                  tooltip_text=str(card.error)).pack(side="left", padx=(0, 3))
        elif not card.has_meta:
            Badge(badges, t("gen_no_meta_badge"), kind="muted").pack(side="left", padx=(0, 3))
        kind, key = ORIGIN_BADGES.get(card.origin, ("muted", "scr_origin_user"))
        Badge(badges, t(key), kind=kind).pack(side="left")

    def _row_label(self, card: Any) -> str:
        """Дубликаты имён различимы сразу: к подписи добавляем имя файла."""
        dupes = self.app.script_catalog.name_duplicates(self.cards)
        name = card.display_name
        return f"{name}  ({card.file_name})" if name in dupes else name

    def select(self, card: Any) -> None:
        self.current = card
        self._rebuild_list()
        self._render_card()
        self._render_footer()

    # ------------------------------------------------------------------
    # Карточка
    # ------------------------------------------------------------------
    def _render_card(self) -> None:
        for child in self.card_frame.winfo_children():
            child.destroy()
        card = self.current
        if card is None:
            ctk.CTkLabel(self.card_frame, text=t("scr_select_hint"),
                         font=ctk.CTkFont(weight="bold")).grid(row=0, column=0, pady=16)
            return
        row = 0
        ctk.CTkLabel(self.card_frame, text=card.display_name, anchor="w", justify="left",
                     wraplength=WRAP, font=ctk.CTkFont(weight="bold")).grid(
            row=row, column=0, sticky="w", padx=6, pady=(6, 0))
        row += 1
        source_key = NAME_SOURCE_KEYS.get(card.name_source(), "scr_name_source_file")
        ctk.CTkLabel(self.card_frame,
                     text=t("scr_name_from", source=t(source_key)),
                     anchor="w", wraplength=WRAP).grid(row=row, column=0, sticky="w", padx=6)
        row += 1
        info_lines = [
            t("scr_file", value=card.file_name),
            f"{t('scr_category')}: {card.display_category}",
            t("gen_version", value=card.version or "?"),
            t("scr_input_value", value=card.input) if card.has_meta and card.input != "none"
            else t("scr_input_none"),
            t("scr_output_value", value=card.output_ext or ".docx"),
            t("scr_params_count", n=len(card.params or [])),
        ]
        if not card.exists:
            info_lines.append(t("scr_missing", path=card.path))
        ctk.CTkLabel(self.card_frame, text="\n".join(info_lines), anchor="w", justify="left",
                     wraplength=WRAP).grid(row=row, column=0, sticky="w", padx=6, pady=4)
        row += 1
        ctk.CTkLabel(self.card_frame, text=str(card.path), anchor="w", justify="left",
                     wraplength=WRAP).grid(row=row, column=0, sticky="w", padx=6)
        row += 1
        ctk.CTkLabel(self.card_frame, text=card.description or t("scr_no_description"),
                     anchor="w", justify="left", wraplength=WRAP).grid(
            row=row, column=0, sticky="w", padx=6, pady=4)
        row += 1
        if card.error:
            ctk.CTkLabel(self.card_frame, text=t("scr_broken", why=card.error), anchor="w",
                         justify="left", wraplength=WRAP,
                         text_color="#e57373").grid(row=row, column=0, sticky="w", padx=6)
            row += 1
        self._card_actions(card, row)

    def _card_actions(self, card: Any, row: int) -> None:
        box = ctk.CTkFrame(self.card_frame, fg_color="transparent")
        box.grid(row=row, column=0, sticky="w", padx=4, pady=8)
        ctk.CTkButton(box, text=t("scr_rename"), height=BTN_SM, width=BTN_SM * 3,
                      fg_color="gray40",
                      command=self.app.safe(lambda: self._rename(card))).pack(side="left", padx=3)
        ctk.CTkButton(box, text=t("scr_set_category"), height=BTN_SM, width=BTN_SM * 3,
                      fg_color="gray40",
                      command=self.app.safe(lambda: self._set_category(card))).pack(side="left", padx=3)
        hide_key = "scr_unhide" if card.hidden else "scr_hide"
        ctk.CTkButton(box, text=t(hide_key), height=BTN_SM, width=BTN_SM * 3,
                      fg_color="gray40",
                      command=self.app.safe(lambda: self._set_hidden(card, not card.hidden))
                      ).pack(side="left", padx=3)
        row2 = ctk.CTkFrame(self.card_frame, fg_color="transparent")
        row2.grid(row=row + 1, column=0, sticky="w", padx=4, pady=(0, 8))
        ctk.CTkButton(row2, text=t("scr_remove"), height=BTN_SM, width=BTN_SM * 3,
                      fg_color="#8a3b3b",
                      command=self.app.safe(lambda: self._remove(card))).pack(side="left", padx=3)
        ctk.CTkButton(row2, text=t("gen_open_file"), height=BTN_SM, width=BTN_SM * 3,
                      fg_color="gray40",
                      command=self.app.safe(lambda: self._open_file(card))).pack(side="left", padx=3)

    # ------------------------------------------------------------------
    # Действия
    # ------------------------------------------------------------------
    def _rename(self, card: Any) -> None:
        name = dialogs.ask_text(self, t("scr_rename"), t("ask_rename"), card.display_name)
        if not name or name == card.display_name:
            return
        old = card.display_name
        fresh = self.app.script_catalog.rename(card, name)
        self.log(t("scr_renamed", old=old, new=fresh.display_name))
        self.current = fresh
        self._after_change(fresh.key)

    def _set_category(self, card: Any) -> None:
        prompt = f"{t('scr_category')} ({card.display_category})"
        value = dialogs.ask_text(self, t("scr_set_category"), prompt, card.display_category)
        if not value or value == card.display_category:
            return
        old = card.display_category
        fresh = self.app.script_catalog.rename(card, card.display_name, category=value)
        self.log(t("scr_category_set", name=fresh.display_name, old=old, new=value))
        self.current = fresh
        self._after_change(fresh.key)

    def _set_hidden(self, card: Any, hidden: bool) -> None:
        self.app.script_catalog.set_hidden(card, hidden)
        self.log(t("scr_hidden", name=card.display_name) if hidden
                 else t("scr_shown", name=card.display_name))
        self.current = None
        self._after_change(card.key)

    def _remove(self, card: Any) -> None:
        message = (t("scr_remove_external_confirm", name=card.display_name, path=card.path)
                   if card.origin == sc.ORIGIN_EXTERNAL else
                   t("scr_remove_confirm", name=card.display_name))
        if not dialogs.confirm(self, t("scr_remove"), message):
            return
        done, how = self.app.script_catalog.remove(card)
        if not done:
            self.log(t("err_generic", why=card.file_name))
            return
        self.log(t("scr_removed", name=card.display_name)
                 if how == "external" else t("scr_hidden", name=card.display_name))
        self.current = None
        self._after_change("")

    def _unhide_all(self) -> None:
        n = self.app.script_catalog.unhide_all()
        self.log(t("scr_unhidden_all") if n else t("scr_hidden_count", n=0))
        self.hidden_cb.select()
        self._after_change(self.current.key if self.current else "")

    def _open_scripts_dir(self) -> None:
        dir_actions.open_dir_logged(self.app, self.app.scripts_dir())

    def _open_file(self, card: Any) -> None:
        dir_actions.open_path_logged(self.app, str(card.path))

    def _toggle_hidden(self) -> None:
        self.app.set_show_hidden_scripts(bool(self.hidden_cb.get()))
        self._after_change(self.current.key if self.current else "")

    def _after_change(self, token: str) -> None:
        self.app.reload_plugins()
        self.cards = list(self.app.plugins)
        self.current = self.app.script_catalog.restore(token, self.cards)
        self._rebuild_list()
        self._render_card()
        self._render_footer()

    # ------------------------------------------------------------------
    # Добавление
    # ------------------------------------------------------------------
    def add_script(self) -> None:
        AddScriptDialog(self.app, self, categories=self.app.script_categories(),
                        on_done=self.app.safe(lambda card: self._after_add(card)))

    def _after_add(self, card: Any) -> None:
        self._after_change(card.key if card else "")

    # ------------------------------------------------------------------
    # Выбор для вкладки
    # ------------------------------------------------------------------
    def _use_current(self) -> None:
        if self.current is not None:
            self._pick_and_close(self.current)

    def _pick_and_close(self, card: Any) -> None:
        if not card.can_select():
            self.log(t("scr_broken", why=card.error or t("scr_missing", path=card.path)))
            return
        if self.on_select is not None:
            self.on_select(card)
        else:
            self.app.select_script(card)
        self.log(t("scr_selected", name=card.display_name))
        self.destroy()

    def log(self, message: str) -> None:
        self.app.log.log_sys(message)

    # ------------------------------------------------------------------
    # Нижняя строка
    # ------------------------------------------------------------------
    def _render_footer(self) -> None:
        hidden = sum(1 for card in self.app.script_registry.entries().values() if card.hidden)
        self.summary_lbl.configure(text=f"{t('scr_count', n=len(self.cards))}"
                                   + (f" · {t('scr_hidden_count', n=hidden)}" if hidden else ""))
        self.use_btn.configure(state="normal" if self.current is not None else "disabled")
        if hidden:
            self.unhide_btn.pack(side="left", padx=3)
        else:
            self.unhide_btn.pack_forget()


MIN_W = 720
MIN_H = 480


class AddScriptDialog(dialogs.ModalDialog):
    """Одно окно: файл, имя, категория, копирование (п. 10.1, DECISIONS D55)."""

    def __init__(self, app: Any, parent: Any, categories: list[str],
                 on_done: Callable[[Any], None]):
        super().__init__(parent, t("add_title"), 540, 340)
        self.app = app
        self.on_done = on_done
        self.categories = categories or [sc.UNCATEGORIZED_FALLBACK]
        self._auto_name = ""
        self.path: str = ""
        self._build()

    def _build(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        row = 0

        def label(text: str, r: int) -> None:
            ctk.CTkLabel(self, text=text, anchor="w", width=FIELD_LABEL_W).grid(
                row=r, column=0, sticky="w", padx=10, pady=6)

        label(t("add_file"), row)
        self.path_lbl = ctk.CTkLabel(self, text="—", anchor="w", justify="left", wraplength=300)
        self.path_lbl.grid(row=row, column=1, sticky="w", padx=6)
        ctk.CTkButton(self, text=t("add_browse"), width=BTN_SM * 3, height=BTN_SM,
                      fg_color="gray40", command=self.app.safe(self._browse)).grid(
            row=row, column=2, padx=8, pady=6)
        row += 1

        label(t("add_name"), row)
        self.name_entry = with_tip(ctk.CTkEntry(self), t("add_name_tip"))
        self.name_entry.grid(row=row, column=1, columnspan=2, sticky="ew", padx=6, pady=6)
        row += 1

        label(t("add_category"), row)
        values = list(self.categories) + [t("add_category_new")]
        self.cat_menu = ctk.CTkOptionMenu(self, values=values, width=BTN_SM * 5)
        self.cat_menu.set(values[0])
        self.cat_menu.grid(row=row, column=1, sticky="w", padx=6, pady=6)
        row += 1

        self.copy_cb = with_tip(ctk.CTkCheckBox(self, text=t("add_copy")), t("add_copy_tip"))
        self.copy_cb.select()
        self.copy_cb.grid(row=row, column=1, columnspan=2, sticky="w", padx=6, pady=8)
        row += 1

        self.hint = ctk.CTkLabel(self, text="", anchor="w", justify="left", wraplength=WRAP_ADD,
                                 text_color="#e57373")
        self.hint.grid(row=row, column=0, columnspan=3, sticky="w", padx=10)
        row += 1

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=row, column=0, columnspan=3, pady=14)
        ctk.CTkButton(bar, text=t("add_ok"), width=BTN_SM * 3,
                      command=self.app.safe(self._apply)).pack(side="left", padx=4)
        ctk.CTkButton(bar, text=t("dlg_cancel"), width=BTN_SM * 3, fg_color="gray40",
                      command=self.destroy).pack(side="left", padx=4)

    def _browse(self) -> None:
        path = dialogs.pick_file(self, t("add_browse"), filetypes=dialogs.FILETYPES_PY,
                                initialdir=self.app.scripts_dir())
        if not path:
            return
        self.path = path
        self.path_lbl.configure(text=path)
        info = plugin_loader.build_info(Path(path))
        self._auto_name = info.name or Path(path).stem
        self.name_entry.delete(0, "end")
        self.name_entry.insert(0, self._auto_name)
        self.hint.configure(text=str(info.error or ""))

    def _category_choice(self) -> str:
        value = self.cat_menu.get()
        if value != t("add_category_new"):
            return value
        fresh = dialogs.ask_text(self, t("add_category_prompt"), t("add_category_prompt"))
        if fresh:
            self.cat_menu.configure(values=list(self.categories) + [fresh, t("add_category_new")])
            self.cat_menu.set(fresh)
            self.categories.append(fresh)
            return fresh
        return sc.UNCATEGORIZED_FALLBACK

    def _apply(self) -> None:
        self.hint.configure(text="")
        if not self.path or not Path(self.path).is_file():
            self.hint.configure(text=t("add_err_no_file"))
            return
        if not dialogs.warn_external_script(self):
            return
        name = self.name_entry.get().strip()
        # Имя совпадает с автоподставкой — в реестр не пишем: источник имени остаётся скрипт.
        display_name = "" if name == self._auto_name else name
        result = self.app.script_catalog.import_script(
            self.path, display_name=display_name, category=self._category_choice(),
            copy_to_scripts=bool(self.copy_cb.get()), dest_dir=self.app.scripts_dir())
        if not result.ok:
            self.hint.configure(text=result.error or t("add_err_no_file"))
            return
        card = result.card
        message = (t("add_done_external", name=card.display_name, path=card.path)
                   if not result.copied else t("add_done", name=card.display_name))
        if result.renamed_dest:
            message += f" · {t('gen_add_renamed', path=card.file_name)}"
        if result.problems:
            message += f" · {t('add_warn', details='; '.join(result.problems))}"
        self.app.log.log_sys(message)
        # Каталог окна обновляем сами: вкладка может быть закрыта, а список — устареть.
        self.app.reload_plugins()
        self.on_done(card)
        self.destroy()


FIELD_LABEL_W = 150
WRAP_ADD = 320


def add_script_dialog(app: Any, parent: Any, on_done: Callable[[Any], None]) -> None:
    """Точка входа для вкладки: то же окно без предварительного открытия каталога."""
    AddScriptDialog(app, parent, app.script_categories(), on_done)
