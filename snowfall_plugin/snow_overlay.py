from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

FRAME_INTERVAL_MS = 33

BASE_FALL_SPEED = 92.0

AREA_PER_FLAKE = 11000.0
MIN_FLAKES = 14
MAX_FLAKES = 320

DOT_RADII = (1.5, 2.2, 3.0, 3.8)
STAR_RADII = (4.5, 6.0, 7.5, 9.0)

SPRITE_SUPERSAMPLE = 2.0


@dataclass(slots=True)
class _Flake:
    base_x: float
    y: float
    depth: float
    speed: float
    wind: float
    sway_amp: float
    sway_freq: float
    phase: float
    rotation: float
    spin: float
    alpha: float
    kind: str
    pixmap: QPixmap
    sprite_size: float


class SnowOverlay(QWidget):
    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.setObjectName("SnowfallOverlay")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAutoFillBackground(False)

        self._speed = 1.0
        self._density = 1.0
        self._active = False
        self._disposed = False
        self._flakes: list[_Flake] = []
        self._sprite_cache: dict[tuple[str, float], tuple[QPixmap, float]] = {}
        self._last_tick = time.perf_counter()

        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_INTERVAL_MS)
        self._timer.timeout.connect(self._tick)

        window.installEventFilter(self)
        self.setGeometry(window.rect())
        self._ensure_flake_count()

    def set_speed(self, percent: int | float) -> None:
        self._speed = max(0.01, float(percent) / 100.0)

    def set_density(self, percent: int | float) -> None:
        self._density = max(0.05, float(percent) / 100.0)
        self._ensure_flake_count()

    def start(self) -> None:
        self._active = True
        if not self._timer.isActive():
            self._last_tick = time.perf_counter()
            self._timer.start()

    def stop(self) -> None:
        self._active = False
        self._timer.stop()

    def dispose(self) -> None:
        self._disposed = True
        self.stop()
        parent = self.parentWidget()
        if parent is not None:
            try:
                parent.removeEventFilter(self)
            except RuntimeError:
                pass
        self.hide()
        self.setParent(None)
        self.deleteLater()

    def _resume_animation(self) -> None:
        if self._disposed or not self._active or self._timer.isActive():
            return
        try:
            if not self.isVisible():
                return
        except RuntimeError:
            return
        self._last_tick = time.perf_counter()
        self._timer.start()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parentWidget():
            etype = event.type()
            if etype == QEvent.Type.Resize:
                self.setGeometry(watched.rect())
            elif etype == QEvent.Type.Show:
                self.raise_()
                self._resume_animation()
            elif etype == QEvent.Type.Hide:
                self._timer.stop()
            elif etype == QEvent.Type.WindowStateChange:
                if watched.isMinimized():
                    self._timer.stop()
                else:
                    QTimer.singleShot(0, self._resume_animation)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:
        old = event.oldSize()
        new = event.size()
        if (self._flakes and old.width() > 0 and old.height() > 0
                and new.width() > 0 and new.height() > 0):
            sx = new.width() / old.width()
            sy = new.height() / old.height()
            for flake in self._flakes:
                flake.base_x *= sx
                flake.y *= sy
        self._ensure_flake_count()
        super().resizeEvent(event)

    def _target_count(self) -> int:
        area = max(1, self.width()) * max(1, self.height())
        target = int(round(area / AREA_PER_FLAKE * self._density))
        return max(MIN_FLAKES, min(MAX_FLAKES, target))

    def _ensure_flake_count(self) -> None:
        target = self._target_count()
        while len(self._flakes) > target:
            self._flakes.pop()
        while len(self._flakes) < target:
            self._flakes.append(self._new_flake())

    def _new_flake(self) -> _Flake:
        width = max(1, self.width())
        height = max(1, self.height())
        depth = random.uniform(0.08, 1.0)

        if depth < 0.35:
            kind, radius = "dot", random.choice(DOT_RADII[:2])
        elif depth < 0.60:
            kind, radius = "dot", random.choice(DOT_RADII[1:3])
        elif random.random() < 0.62:
            kind = "star"
            index = 0 if depth < 0.75 else (1 if depth < 0.88 else 2)
            if depth > 0.95 and random.random() < 0.5:
                index = 3
            radius = STAR_RADII[index]
        else:
            kind, radius = "dot", random.choice(DOT_RADII[2:])

        pixmap, sprite_size = self._sprite(kind, radius)
        sway_amp = random.uniform(6.0, 18.0) * (0.35 + 0.85 * depth)
        max_sway = sway_amp + 8.0

        return _Flake(
            base_x=random.uniform(-max_sway, width + max_sway),
            y=random.uniform(-height * 0.15, height),
            depth=depth,
            speed=(BASE_FALL_SPEED * (0.55 + 0.80 * depth)
                   * random.uniform(0.85, 1.12)),
            wind=random.uniform(4.0, 14.0) * (0.4 + 0.8 * depth),
            sway_amp=sway_amp,
            sway_freq=random.uniform(0.6, 1.4) * (0.55 + 0.55 * depth),
            phase=random.uniform(0.0, math.tau),
            rotation=random.uniform(0.0, 360.0) if kind == "star" else 0.0,
            spin=(random.uniform(-28.0, 28.0) * (0.4 + 0.6 * depth)
                  if kind == "star" else 0.0),
            alpha=min(0.98, max(0.28, 0.32 + 0.62 * depth
                                + random.uniform(-0.05, 0.05))),
            kind=kind,
            pixmap=pixmap,
            sprite_size=sprite_size,
        )

    def _respawn(self, flake: _Flake) -> None:
        width = max(1, self.width())
        height = max(1, self.height())
        margin = flake.sway_amp + 8.0
        flake.base_x = random.uniform(-margin, width + margin)
        flake.y = -random.uniform(10.0, max(28.0, height * 0.06))
        flake.phase = random.uniform(0.0, math.tau)
        if flake.kind == "star":
            flake.rotation = random.uniform(0.0, 360.0)

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = now - self._last_tick
        self._last_tick = now
        if dt <= 0.0:
            return
        if dt > 0.08:
            dt = 0.08
        width = self.width()
        height = self.height()
        if width <= 0 or height <= 0 or not self._flakes or not self.isVisible():
            return
        window = self.window()
        if window is not None and window.isMinimized():
            return

        speed_mult = self._speed
        sway_scale = 0.55 + 0.45 * speed_mult
        spin_scale = 0.6 + 0.4 * speed_mult

        for flake in self._flakes:
            flake.y += flake.speed * speed_mult * dt
            flake.phase += flake.sway_freq * sway_scale * dt
            flake.base_x += flake.wind * speed_mult * dt
            if flake.spin:
                flake.rotation += flake.spin * spin_scale * dt

            margin = flake.sway_amp + 6.0
            span = width + margin * 2.0
            if flake.base_x > width + margin:
                flake.base_x -= span
            elif flake.base_x < -margin:
                flake.base_x += span

            if flake.y > height + 24.0:
                self._respawn(flake)

        self.update()

    def paintEvent(self, event) -> None:
        if not self._flakes:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        view = QRectF(event.rect())

        for flake in self._flakes:
            x = flake.base_x + math.sin(flake.phase) * flake.sway_amp
            y = flake.y
            half = flake.sprite_size / 2.0
            if (y + half < view.top() - 4.0 or y - half > view.bottom() + 4.0
                    or x + half < view.left() - 4.0 or x - half > view.right() + 4.0):
                continue

            painter.setOpacity(flake.alpha)
            source = QRectF(0.0, 0.0, flake.pixmap.width(), flake.pixmap.height())
            if flake.kind == "star":
                painter.save()
                painter.translate(x, y)
                painter.rotate(flake.rotation)
                painter.drawPixmap(QRectF(-half, -half, flake.sprite_size,
                                          flake.sprite_size),
                                   flake.pixmap, source)
                painter.restore()
            else:
                painter.drawPixmap(QRectF(x - half, y - half, flake.sprite_size,
                                          flake.sprite_size),
                                   flake.pixmap, source)
        painter.end()

    def _sprite(self, kind: str, radius: float) -> tuple[QPixmap, float]:
        key = (kind, radius)
        cached = self._sprite_cache.get(key)
        if cached is not None:
            return cached

        if kind == "dot":
            logical = max(4.0, radius * 4.0)
        else:
            logical = max(10.0, radius * 2.9)
        pixels = max(4, int(math.ceil(logical * SPRITE_SUPERSAMPLE)))

        pixmap = QPixmap(pixels, pixels)
        pixmap.fill(Qt.transparent)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.scale(pixels / logical, pixels / logical)
        center = logical / 2.0

        if kind == "dot":
            glow_radius = max(1.0, radius * 1.9)
            gradient = QRadialGradient(center, center, glow_radius)
            gradient.setColorAt(0.0, QColor(255, 255, 255, 240))
            gradient.setColorAt(0.35, QColor(240, 248, 255, 200))
            gradient.setColorAt(0.70, QColor(220, 238, 255, 90))
            gradient.setColorAt(1.0, QColor(210, 232, 255, 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(gradient)
            painter.drawEllipse(QPointF(center, center), glow_radius, glow_radius)
            painter.setBrush(QColor(255, 255, 255, 235))
            painter.drawEllipse(QPointF(center, center), radius * 0.72, radius * 0.72)
        else:
            glow_radius = max(radius * 1.35, radius + 1.5)
            gradient = QRadialGradient(center, center, glow_radius)
            gradient.setColorAt(0.0, QColor(225, 242, 255, 135))
            gradient.setColorAt(0.45, QColor(215, 235, 255, 55))
            gradient.setColorAt(1.0, QColor(210, 230, 255, 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(gradient)
            painter.drawEllipse(QPointF(center, center), glow_radius, glow_radius)

            pen = QPen(QColor(250, 253, 255, 245), max(1.0, radius * 0.16))
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            for index in range(6):
                painter.save()
                painter.translate(center, center)
                painter.rotate(index * 60.0)
                painter.drawLine(QPointF(0.0, 0.0), QPointF(0.0, -radius))
                branch_y = -radius * 0.62
                branch_x = radius * 0.26
                painter.drawLine(QPointF(0.0, branch_y),
                                 QPointF(-branch_x, branch_y - branch_x))
                painter.drawLine(QPointF(0.0, branch_y),
                                 QPointF(branch_x, branch_y - branch_x))
                tip_y = -radius * 0.84
                tip_x = radius * 0.16
                painter.drawLine(QPointF(0.0, tip_y),
                                 QPointF(-tip_x, tip_y - tip_x))
                painter.drawLine(QPointF(0.0, tip_y),
                                 QPointF(tip_x, tip_y - tip_x))
                painter.restore()

            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 250))
            painter.drawEllipse(QPointF(center, center), radius * 0.18, radius * 0.18)

        painter.end()
        result = (pixmap, logical)
        self._sprite_cache[key] = result
        return result
