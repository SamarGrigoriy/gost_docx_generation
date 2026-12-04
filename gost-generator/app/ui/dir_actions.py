"""Открытие каталога/файла с обязательным откликом в журнале (DECISIONS D43, D48).

Кнопка «Открыть папку…» не может молчать: файловый менеджер часто переиспользует своё окно,
и без строки в журнале клик выглядит мёртвым. Общий модуль нужен потому, что действие
живёт и на вкладке «Генерация», и в окне «Скрипты», и в диалоге «О программе».
"""

from __future__ import annotations

from typing import Any

from app.strings import t
from app.ui import dialogs


def open_dir_logged(app: Any, path: str) -> None:
    err = dialogs.open_path(path)
    app.log.log_sys(t("open_error", path=path, why=err) if err else t("open_done", path=path))


def open_path_logged(app: Any, path: str) -> None:
    """Открыть файл системным просмотрщиком; результат — в журнале (п. 10.1)."""
    err = dialogs.open_path(path)
    app.log.log_sys(t("open_error", path=path, why=err) if err else t("open_file_done", path=path))
