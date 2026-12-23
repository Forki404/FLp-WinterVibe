from __future__ import annotations

import weakref
from typing import Any, List, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QCheckBox, QHBoxLayout, QLabel,
                               QMainWindow, QPushButton, QSlider, QVBoxLayout,
                               QWidget)

try:
    from .snow_overlay import SnowOverlay
except ImportError:
    from snow_overlay import SnowOverlay

DEFAULTS = {"enabled": True, "speed": 100, "density": 100}

SPEED_MIN, SPEED_MAX, SPEED_STEP, SPEED_PAGE = 10, 400, 5, 25
DENSITY_MIN, DENSITY_MAX, DENSITY_STEP, DENSITY_PAGE = 25, 250, 5, 25

SAVE_DELAY_MS = 250
ATTACH_RETRY_MS = 200
ATTACH_MAX_RETRIES = 50


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    return default


def _as_clamped_int(value: Any, minimum: int, maximum: int, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


class SnowSettingsPanel(QWidget):
    def __init__(self, controller: "SnowfallController") -> None:
        super().__init__()
        self._controller = controller
        self._loading = True

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        self.enabled_box = QCheckBox("Включить снегопад")
        self.enabled_box.setCursor(Qt.PointingHandCursor)
        self.enabled_box.setToolTip(
            "Показывать падающие снежинки поверх интерфейса лаунчера")
        self.enabled_box.toggled.connect(self._on_enabled_toggled)
        root.addWidget(self.enabled_box)

        self.speed_slider, self.speed_value = self._add_slider_block(
            root,
            "Скорость",
            SPEED_MIN, SPEED_MAX, SPEED_STEP, SPEED_PAGE,
            "Скорость падения снежинок: 100% — обычный снег, 400% — метель.",
            self._on_speed_changed,
        )
        self.density_slider, self.density_value = self._add_slider_block(
            root,
            "Плотность",
            DENSITY_MIN, DENSITY_MAX, DENSITY_STEP, DENSITY_PAGE,
            "Количество снежинок на экране.",
            self._on_density_changed,
        )

        hint = QLabel(
            "Снежинки рисуются поверх всех страниц лаунчера. Изменения "
            "применяются сразу и сохраняются автоматически.")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        self.reset_button = QPushButton("Сбросить")
        self.reset_button.setCursor(Qt.PointingHandCursor)
        self.reset_button.setToolTip("Вернуть скорость 100% и плотность 100%")
        self.reset_button.clicked.connect(self._on_reset_clicked)
        actions.addWidget(self.reset_button)
        actions.addStretch(1)
        root.addLayout(actions)

        self._loading = False
        self.sync_from_controller()

    def _add_slider_block(self, parent_layout: QVBoxLayout, title: str,
                          minimum: int, maximum: int, step: int, page: int,
                          tooltip: str, slot) -> tuple[QSlider, QLabel]:
        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        caption = QLabel(title)
        caption.setObjectName("Dim")
        value = QLabel("")
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        value.setStyleSheet("font-weight:700; background:transparent;")
        head.addWidget(caption)
        head.addStretch(1)
        head.addWidget(value)
        box.addLayout(head)

        slider = QSlider(Qt.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setSingleStep(step)
        slider.setPageStep(page)
        slider.setMinimumHeight(24)
        slider.setToolTip(tooltip)
        slider.valueChanged.connect(slot)
        box.addWidget(slider)

        parent_layout.addLayout(box)
        return slider, value

    def _on_enabled_toggled(self, checked: bool) -> None:
        if not self._loading:
            self._controller.set_enabled(bool(checked))

    def _on_speed_changed(self, value: int) -> None:
        self.speed_value.setText(f"{int(value)}%")
        if not self._loading:
            self._controller.set_speed(int(value))

    def _on_density_changed(self, value: int) -> None:
        self.density_value.setText(f"{int(value)}%")
        if not self._loading:
            self._controller.set_density(int(value))

    def _on_reset_clicked(self) -> None:
        self._controller.reset_defaults()
        self._controller.api.notify("Настройки снегопада сброшены", "success")

    def sync_from_controller(self) -> None:
        controller = self._controller
        self._loading = True
        try:
            self.enabled_box.setChecked(bool(controller.enabled))
            self.speed_slider.setValue(int(controller.speed))
            self.speed_value.setText(f"{int(controller.speed)}%")
            self.density_slider.setValue(int(controller.density))
            self.density_value.setText(f"{int(controller.density)}%")
            self.reset_button.setEnabled(
                not bool(controller.enabled)
                or int(controller.speed) != DEFAULTS["speed"]
                or int(controller.density) != DEFAULTS["density"])
        finally:
            self._loading = False


class SnowfallController:
    def __init__(self, api) -> None:
        self.api = api
        self.enabled = _as_bool(api.get_setting("enabled", DEFAULTS["enabled"]),
                                DEFAULTS["enabled"])
        self.speed = _as_clamped_int(api.get_setting("speed", DEFAULTS["speed"]),
                                     SPEED_MIN, SPEED_MAX, DEFAULTS["speed"])
        self.density = _as_clamped_int(
            api.get_setting("density", DEFAULTS["density"]),
            DENSITY_MIN, DENSITY_MAX, DEFAULTS["density"])

        self._overlay: Optional[SnowOverlay] = None
        self._window: Optional[QMainWindow] = None
        self._panels: List[weakref.ref] = []
        self._disposed = False
        self._dirty = False

        self._save_timer = QTimer()
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._flush)

        self._attach_timer = QTimer()
        self._attach_timer.setSingleShot(True)
        self._attach_timer.timeout.connect(self._on_attach_timer)
        self._attach_attempts = 0

    def start(self) -> None:
        if self.enabled:
            self._ensure_overlay()

    def shutdown(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        self._save_timer.stop()
        self._attach_timer.stop()
        self._flush()
        overlay = self._overlay
        window = self._window
        self._overlay = None
        self._window = None
        if window is not None:
            try:
                window.destroyed.disconnect(self._on_window_destroyed)
            except (RuntimeError, TypeError):
                pass
        if overlay is not None:
            try:
                overlay.dispose()
            except RuntimeError:
                pass
        self._panels.clear()

    def on_launcher_ready(self, payload: Any = None) -> None:
        if self._disposed or not self.enabled:
            return
        if self._overlay is None:
            self._attach_attempts = 0
            self._ensure_overlay()
        self._raise_overlay()

    def on_page_changed(self, payload: Any = None) -> None:
        if self._disposed or not self.enabled:
            return
        self._raise_overlay()

    def set_enabled(self, value: bool) -> None:
        new_value = bool(value)
        if new_value == self.enabled:
            return
        self.enabled = new_value
        self._schedule_save()
        if new_value:
            self._ensure_overlay()
        else:
            self._hide_overlay()
        self._sync_panels()

    def set_speed(self, value: int | float) -> None:
        try:
            new_value = int(round(float(value)))
        except (TypeError, ValueError):
            return
        new_value = max(SPEED_MIN, min(SPEED_MAX, new_value))
        self.speed = new_value
        if self._overlay is not None:
            try:
                self._overlay.set_speed(new_value)
            except RuntimeError:
                self._overlay = None
        self._schedule_save()

    def set_density(self, value: int | float) -> None:
        try:
            new_value = int(round(float(value)))
        except (TypeError, ValueError):
            return
        new_value = max(DENSITY_MIN, min(DENSITY_MAX, new_value))
        self.density = new_value
        if self._overlay is not None:
            try:
                self._overlay.set_density(new_value)
            except RuntimeError:
                self._overlay = None
        self._schedule_save()

    def reset_defaults(self) -> None:
        self.enabled = DEFAULTS["enabled"]
        self.speed = DEFAULTS["speed"]
        self.density = DEFAULTS["density"]
        self._schedule_save()
        self._ensure_overlay()
        self._sync_panels()

    def toggle_enabled(self) -> None:
        self.set_enabled(not self.enabled)
        self.api.notify("Снегопад включён" if self.enabled else "Снегопад выключен",
                        "success" if self.enabled else "info")

    def build_settings_panel(self) -> QWidget:
        panel = SnowSettingsPanel(self)
        self._panels.append(weakref.ref(panel))
        return panel

    def _sync_panels(self) -> None:
        alive: List[weakref.ref] = []
        for ref in self._panels:
            panel = ref()
            if panel is None:
                continue
            try:
                panel.sync_from_controller()
                alive.append(ref)
            except RuntimeError:
                continue
        self._panels = alive

    def _schedule_save(self) -> None:
        if self._disposed:
            return
        self._dirty = True
        self._save_timer.start(SAVE_DELAY_MS)

    def _flush(self) -> None:
        if not self._dirty:
            return
        self._dirty = False
        if self._save_timer.isActive():
            self._save_timer.stop()
        try:
            self.api.set_setting("enabled", bool(self.enabled))
            self.api.set_setting("speed", int(self.speed))
            self.api.set_setting("density", int(self.density))
        except Exception as exc:
            self.api.log(f"Не удалось сохранить настройки: {exc}", "WARN")

    def _find_window(self) -> Optional[QMainWindow]:
        app = QApplication.instance()
        if app is None:
            return None
        candidates = [w for w in app.topLevelWidgets() if isinstance(w, QMainWindow)]
        if not candidates:
            return None
        visible = [w for w in candidates if w.isVisible()]
        pool = visible or candidates

        def score(window: QMainWindow) -> tuple[int, int]:
            launcher = int(hasattr(window, "plugins") and hasattr(window, "pages"))
            active = int(window.isActiveWindow())
            return launcher, active

        return max(pool, key=score)

    def _ensure_overlay(self) -> None:
        if self._disposed or not self.enabled:
            return
        overlay = self._overlay
        if overlay is not None:
            try:
                overlay.set_speed(self.speed)
                overlay.set_density(self.density)
                overlay.show()
                overlay.raise_()
                overlay.start()
                return
            except RuntimeError:
                self._overlay = None
                self._window = None

        window = self._find_window()
        if window is None:
            self._schedule_attach_retry()
            return
        self._attach_attempts = 0
        try:
            overlay = SnowOverlay(window)
        except Exception as exc:
            self.api.log(f"Не удалось создать слой снегопада: {exc}", "ERROR")
            return
        overlay.set_speed(self.speed)
        overlay.set_density(self.density)
        self._overlay = overlay
        self._window = window
        try:
            window.destroyed.connect(self._on_window_destroyed)
        except Exception:
            pass
        overlay.show()
        overlay.raise_()
        overlay.start()

    def _hide_overlay(self) -> None:
        overlay = self._overlay
        if overlay is None:
            return
        try:
            overlay.stop()
            overlay.hide()
        except RuntimeError:
            self._overlay = None
            self._window = None

    def _raise_overlay(self) -> None:
        overlay = self._overlay
        if overlay is None:
            return
        try:
            overlay.raise_()
        except RuntimeError:
            self._overlay = None
            self._window = None

    def _schedule_attach_retry(self) -> None:
        if self._disposed or self._attach_timer.isActive():
            return
        if self._attach_attempts >= ATTACH_MAX_RETRIES:
            return
        self._attach_attempts += 1
        self._attach_timer.start(ATTACH_RETRY_MS)

    def _on_attach_timer(self) -> None:
        if self._disposed or not self.enabled:
            return
        self._ensure_overlay()

    def _on_window_destroyed(self, *_args: Any) -> None:
        self._overlay = None
        self._window = None


_controller: Optional[SnowfallController] = None


def register(api) -> None:
    global _controller
    if _controller is not None:
        _controller.shutdown()

    controller = SnowfallController(api)
    _controller = controller
    controller.start()

    api.register_home_action(
        "Снегопад: вкл/выкл",
        controller.toggle_enabled,
        tooltip="Включить или выключить падающие снежинки",
        icon="puzzle",
    )
    api.register_settings_section("Снегопад", controller.build_settings_panel)
    api.on("launcher_ready", controller.on_launcher_ready)
    api.on("page_changed", controller.on_page_changed)
    api.on_shutdown(controller.shutdown)
    api.log("Снегопад: плагин загружен")


def unregister() -> None:
    global _controller
    controller = _controller
    _controller = None
    if controller is not None:
        controller.shutdown()
