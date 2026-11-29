
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
PDF Presenter V0.7-3 DPI/Zoom 修复版
双屏 PDF 同步演示

功能：
    1. 控制窗口与展示窗口独立 PDF 渲染
    2. 双屏同步页面、缩放、平移
    3. 双屏同步鼠标指示点
    4. B 开启/关闭画笔
    5. Esc 退出画笔状态，取消当前未完成笔迹
    6. 松开鼠标自动保存笔迹
    7. JSON 保存，重新打开 PDF 自动恢复
    8. M 根据外接屏状态开关展示窗口（外屏全屏，单屏窗口）
    9. S 快捷键循环切换正常/框选状态
    10. Delete 删除选中的标注，U 撤销，Y 重做
    11. Q 退出程序
    12. 自动检测外接屏并选择展示窗口位置
    13. 操作端全文档缩略图预览，点击缩略图快速跳转页面（P）

依赖：
    PySide6
    PyMuPDF
"""

import argparse
import json
import os
import sys
import subprocess
from pathlib import Path
from collections import OrderedDict
from dataclasses import dataclass

import pymupdf as fitz

from PySide6.QtCore import Qt, QRectF, QPointF, QObject, Signal, QSize, QTimer
from PySide6.QtGui import (
    QAction,
    QColor,
    QImage,
    QPainter,
    QPen,
    QKeySequence,
    QPolygonF,
    QTransform,
    QFont,
    QPixmap,
    QIcon,
    QCursor,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QToolBar,
    QLabel,
    QSpinBox,
    QFileDialog,
    QMessageBox,
    QStatusBar,
    QVBoxLayout,
    QInputDialog,
    QColorDialog,
    QDoubleSpinBox,
    QDockWidget,
    QListWidget,
    QListWidgetItem,
    QDialog,
    QLineEdit,
    QPushButton,
    QHBoxLayout,
)


# ============================================================
# 视图状态
# ============================================================

@dataclass
class ViewState:
    page_index: int = 0
    zoom: float = 1.0
    center_x: float = 0.5
    center_y: float = 0.5
    document_y: float = 0.0


# ============================================================
# 控制器
# ============================================================

class PresentationController(QObject):

    changed = Signal()
    status_changed = Signal(str)

    def __init__(self, document, pdf_path):
        super().__init__()

        self.document = document
        self.pdf_path = str(pdf_path)
        self.page_count = len(document)

        self.state = ViewState()

        self.page_gap = 18.0
        self.page_tops = []

        y = 0.0

        for i in range(self.page_count):
            self.page_tops.append(y)

            page = document.load_page(i)
            y += float(page.rect.height) + self.page_gap

        self.document_height = max(0.0, y - self.page_gap)

        self.state.document_y = (
            float(self.page.rect.height) / 2.0
        )

        # 鼠标指示点
        self.pointer_page = -1
        self.pointer_x = 0.0
        self.pointer_y = 0.0
        self.pointer_visible = False

        # 画笔
        self.pen_enabled = False
        self.pen_color = "#e53935"
        self.pen_width = 2.5
        self.fill_enabled = False

        self.strokes = []
        self.current_stroke = None

        # 笔迹框选
        self.select_mode = False
        self.selected_strokes = set()

        # 形状标注：rect / ellipse / star / line / arrow / number / text
        self.objects = []
        self.selected_objects = set()
        self.active_tool = "select"
        self.object_counter = 0

        # 标注历史：U 撤销，Y 重做
        self.undo_stack = []
        self.redo_stack = []
        self.history_limit = 100

        # 独立批注文件
        self.annotation_path = Path(
            self.pdf_path + ".presenter.json"
        )

        self.load_annotations()

    def replace_document(self, document, pdf_path):
        """在不重建窗口/信号连接的情况下切换当前 PDF。"""
        old_document = self.document
        self.document = document
        self.pdf_path = str(pdf_path)
        self.page_count = len(document)

        self.state = ViewState()
        self.page_tops = []
        y = 0.0
        for i in range(self.page_count):
            self.page_tops.append(y)
            page = document.load_page(i)
            y += float(page.rect.height) + self.page_gap
        self.document_height = max(0.0, y - self.page_gap)
        self.state.document_y = float(self.page.rect.height) / 2.0

        self.pointer_page = -1
        self.pointer_x = 0.0
        self.pointer_y = 0.0
        self.pointer_visible = False
        self.pen_enabled = False
        self.fill_enabled = False
        self.current_stroke = None
        self.select_mode = False
        self.selected_strokes = set()
        self.strokes = []
        self.objects = []
        self.selected_objects = set()
        self.active_tool = "pan"
        self.object_counter = 0
        self.undo_stack = []
        self.redo_stack = []
        self.annotation_path = Path(self.pdf_path + ".presenter.json")
        self.load_annotations()

        try:
            old_document.close()
        except Exception:
            pass
        self.notify(f"已切换文档：{Path(self.pdf_path).name}")

    @property
    def page(self):
        return self.document.load_page(
            self.state.page_index
        )

    @property
    def is_zoomed(self):
        return self.state.zoom > 1.015

    def notify(self, message=None):
        self.changed.emit()

        if message:
            self.status_changed.emit(message)

    # --------------------------------------------------------
    # 页面控制
    # --------------------------------------------------------

    def set_page(self, index):
        index = max(
            0,
            min(self.page_count - 1, int(index))
        )

        if index == self.state.page_index:
            return

        self.state.page_index = index
        self.state.zoom = 1.0
        self.state.center_x = 0.5
        self.state.center_y = 0.5

        self.state.document_y = (
            self.page_tops[index]
            + float(self.page.rect.height) / 2
        )

        self.clear_pointer()
        self.notify(
            f"第 {index + 1} / {self.page_count} 页"
        )

    def next_page(self):
        self.set_page(self.state.page_index + 1)

    def previous_page(self):
        self.set_page(self.state.page_index - 1)

    def fit_page(self):
        self.state.zoom = 1.0
        self.state.center_x = 0.5
        self.state.center_y = 0.5

        self.state.document_y = (
            self.page_tops[self.state.page_index]
            + float(self.page.rect.height) / 2
        )

        self.notify("适合页面")

    def set_zoom(self, zoom):
        zoom = max(1.0, min(6.0, float(zoom)))

        if zoom <= 1.015:
            self.fit_page()
            return

        self.state.zoom = zoom

        self.notify(
            f"缩放：{self.state.zoom:.2f}×"
        )

    def pan_pdf(self, dx, dy):
        self.state.document_y = min(
            self.document_height,
            max(
                0.0,
                self.state.document_y + dy
            )
        )

        new_page = self.page_for_document_y(
            self.state.document_y
        )

        self.state.page_index = new_page

        page = self.page

        self.state.center_x = min(
            1.0,
            max(
                0.0,
                self.state.center_x
                + dx / max(1.0, float(page.rect.width))
            )
        )

        self.changed.emit()

    def pan_screen_pixels(self, dx, dy, scale):
        if scale <= 0:
            return

        self.pan_pdf(
            dx / scale,
            dy / scale
        )

    def page_for_document_y(self, y):
        for i in range(self.page_count):
            page = self.document.load_page(i)

            top = self.page_tops[i]
            bottom = top + float(page.rect.height)

            if y < bottom + self.page_gap / 2:
                return i

        return self.page_count - 1

    def change_page_or_pan(
        self,
        direction,
        viewport_height,
        scale,
        page_fraction=0.12
    ):
        if not self.is_zoomed:
            if direction < 0:
                self.previous_page()
            else:
                self.next_page()
            return

        amount = (
            max(30.0, viewport_height * page_fraction)
            / max(scale, 1e-6)
        )

        self.pan_pdf(
            0,
            direction * amount
        )

    # --------------------------------------------------------
    # 鼠标指示
    # --------------------------------------------------------

    def set_pointer(self, page_index, x, y):
        self.pointer_page = int(page_index)
        self.pointer_x = float(x)
        self.pointer_y = float(y)
        self.pointer_visible = True

        self.changed.emit()

    def clear_pointer(self):
        if self.pointer_visible:
            self.pointer_visible = False
            self.changed.emit()

    # --------------------------------------------------------
    # 画笔
    # --------------------------------------------------------

    def toggle_pen(self):
        self.pen_enabled = not self.pen_enabled

        if self.pen_enabled:
            self.active_tool = "pen"

            self.select_mode = False
            self.selected_strokes.clear()
            self.status_changed.emit("画笔已开启（B）")
        else:
            self.active_tool = "select" if self.select_mode else "pan"
            self.status_changed.emit(
                "画笔已关闭（B），左键恢复平移"
            )

        self.changed.emit()

    def toggle_select_mode(self):
        """
        S：在正常操作与框选状态之间切换。
        重复按 S 即可退出框选，恢复正常操作。
        """
        self.select_mode = not self.select_mode
        self.active_tool = "select" if self.select_mode else "pan"

        if self.select_mode:
            self.pen_enabled = False
            self.current_stroke = None
            self.selected_strokes.clear()
            self.selected_objects.clear()

        self.changed.emit()

    def set_tool(self, tool):
        self.active_tool = tool
        self.pen_enabled = (tool == "pen")
        self.select_mode = (tool == "select")
        self.current_stroke = None
        if tool != "select":
            self.selected_strokes.clear()
            self.selected_objects.clear()
        self.status_changed.emit(f"当前工具：{tool}")
        self.changed.emit()

    def set_pen_color(self, color):
        self.pen_color = QColor(color).name()
        self.changed.emit()

    def set_pen_width(self, width):
        self.pen_width = max(0.5, min(20.0, float(width)))
        self.changed.emit()

    def _annotation_snapshot(self):
        return {
            "strokes": json.loads(json.dumps(self.strokes)),
            "objects": json.loads(json.dumps(self.objects)),
            "object_counter": int(self.object_counter),
        }

    def _push_undo(self):
        self.undo_stack.append(self._annotation_snapshot())
        if len(self.undo_stack) > self.history_limit:
            self.undo_stack.pop(0)
        # 新操作会使原有的重做分支失效
        self.redo_stack.clear()

    def _restore_annotation_snapshot(self, snapshot):
        self.strokes = json.loads(json.dumps(snapshot["strokes"]))
        self.objects = json.loads(json.dumps(snapshot["objects"]))
        self.object_counter = int(snapshot.get("object_counter", 0))
        self.selected_strokes.clear()
        self.selected_objects.clear()
        self.current_stroke = None
        self.save_annotations()
        self.changed.emit()

    def undo_annotation(self):
        if not self.undo_stack:
            self.status_changed.emit("没有可撤销的标注操作（U）")
            return
        self.redo_stack.append(self._annotation_snapshot())
        snapshot = self.undo_stack.pop()
        self._restore_annotation_snapshot(snapshot)
        self.status_changed.emit("已撤销（U）")

    def redo_annotation(self):
        if not self.redo_stack:
            self.status_changed.emit("没有可重做的标注操作（Y）")
            return
        self.undo_stack.append(self._annotation_snapshot())
        if len(self.undo_stack) > self.history_limit:
            self.undo_stack.pop(0)
        snapshot = self.redo_stack.pop()
        self._restore_annotation_snapshot(snapshot)
        self.status_changed.emit("已重做（Y）")

    def add_object(self, obj):
        self._push_undo()
        self.objects.append(obj)
        self.object_counter = max(self.object_counter, int(obj.get("number", 0)))
        self.save_annotations()
        self.changed.emit()

    def update_object(self, index, obj):
        if 0 <= index < len(self.objects):
            self._push_undo()
            self.objects[index] = obj
            self.save_annotations()
            self.changed.emit()

    def clear_selection(self):
        if self.selected_strokes:
            self.selected_strokes.clear()
            self.changed.emit()

    def select_strokes_in_rect(self, page_index, x1, y1, x2, y2):
        """
        按 PDF 页面坐标框选笔迹。
        采用笔迹包围盒与选区相交判断，便于选中细线。
        """
        left, right = sorted((float(x1), float(x2)))
        top, bottom = sorted((float(y1), float(y2)))

        selected = set()

        for index, stroke in enumerate(self.strokes):
            if int(stroke.get("page", -1)) != int(page_index):
                continue

            points = stroke.get("points", [])
            if not points:
                continue

            xs = [float(point[0]) for point in points]
            ys = [float(point[1]) for point in points]

            stroke_left = min(xs)
            stroke_right = max(xs)
            stroke_top = min(ys)
            stroke_bottom = max(ys)

            if (
                stroke_right >= left
                and stroke_left <= right
                and stroke_bottom >= top
                and stroke_top <= bottom
            ):
                selected.add(index)

        self.selected_strokes = selected
        selected_objects = set()
        for index, obj in enumerate(self.objects):
            if int(obj.get("page", -1)) != int(page_index):
                continue
            bounds = object_bounds(obj)
            if bounds is None:
                continue
            l, t, r, b = bounds
            if r >= left and l <= right and b >= top and t <= bottom:
                selected_objects.add(index)
        self.selected_objects = selected_objects
        total = len(selected) + len(selected_objects)
        self.status_changed.emit(f"已选中 {total} 个标注")
        self.changed.emit()

    def delete_selected_strokes(self):
        if not self.selected_strokes and not self.selected_objects:
            self.status_changed.emit("没有选中的标注")
            return

        stroke_count = len(self.selected_strokes)
        object_count = len(self.selected_objects)
        self._push_undo()
        self.strokes = [stroke for index, stroke in enumerate(self.strokes) if index not in self.selected_strokes]
        self.objects = [obj for index, obj in enumerate(self.objects) if index not in self.selected_objects]
        self.selected_strokes.clear()
        self.selected_objects.clear()
        self.save_annotations()
        self.status_changed.emit(f"已删除 {stroke_count + object_count} 个标注")
        self.changed.emit()

    def exit_pen_mode(self):
        """
        Esc：退出画笔/框选模式，取消未完成操作。
        不退出程序。
        """
        had_operation = (
            self.pen_enabled
            or self.select_mode
            or self.current_stroke is not None
        )

        self.current_stroke = None
        self.pen_enabled = False
        self.select_mode = False
        self.selected_strokes.clear()
        self.selected_objects.clear()
        self.active_tool = "pan"

        self.status_changed.emit(
            "已退出绘制/框选状态" if had_operation else "当前没有活动操作"
        )
        self.changed.emit()

    def begin_stroke(self, page_index, x, y):
        self.current_stroke = {
            "page": int(page_index),
            "points": [
                [float(x), float(y)]
            ],
            "color": self.pen_color,
            "width": self.pen_width,
        }

        self.changed.emit()

    def add_stroke_point(self, page_index, x, y):
        if self.current_stroke is None:
            return

        if page_index != self.current_stroke["page"]:
            return

        points = self.current_stroke["points"]

        point = [
            float(x),
            float(y)
        ]

        if points:
            last = points[-1]

            distance2 = (
                (point[0] - last[0]) ** 2
                + (point[1] - last[1]) ** 2
            )

            if distance2 < 1.0:
                return

        points.append(point)
        self.changed.emit()

    def finish_stroke(self):
        if self.current_stroke is None:
            return

        stroke = self.current_stroke
        self.current_stroke = None

        if len(stroke["points"]) >= 2:
            self._push_undo()
            self.strokes.append(stroke)
            self.save_annotations()

        self.changed.emit()

    # --------------------------------------------------------
    # 批注 JSON
    # --------------------------------------------------------

    def load_annotations(self):
        if not self.annotation_path.exists():
            return

        try:
            data = json.loads(
                self.annotation_path.read_text(
                    encoding="utf-8"
                )
            )

            if data.get("version") not in (1, 2):
                raise ValueError("不支持的批注文件版本")

            if data.get("page_count") != self.page_count:
                raise ValueError(
                    "批注文件与 PDF 页数不匹配"
                )

            loaded = []

            for stroke in data.get("strokes", []):
                page_index = int(stroke["page"])

                if not 0 <= page_index < self.page_count:
                    continue

                page = self.document.load_page(
                    page_index
                )

                points = []

                for point in stroke.get("points", []):
                    x = float(point[0])
                    y = float(point[1])

                    if (
                        0 <= x <= page.rect.width
                        and 0 <= y <= page.rect.height
                    ):
                        points.append([x, y])

                if len(points) >= 2:
                    loaded.append({
                        "page": page_index,
                        "points": points,
                        "color": str(
                            stroke.get(
                                "color",
                                "#e53935"
                            )
                        ),
                        "width": max(
                            0.2,
                            min(
                                30.0,
                                float(
                                    stroke.get(
                                        "width",
                                        2.5
                                    )
                                )
                            )
                        ),
                    })

            self.strokes = loaded
            self.objects = []
            for obj in data.get("objects", []):
                try:
                    pg = int(obj["page"])
                    typ = str(obj["type"])
                    pts = [[float(v[0]), float(v[1])] for v in obj.get("points", [])]
                    if not (0 <= pg < self.page_count) or len(pts) < 1:
                        continue
                    self.objects.append({
                        "page": pg, "type": typ, "points": pts,
                        "color": str(obj.get("color", "#e53935")),
                        "width": max(0.2, min(30.0, float(obj.get("width", 2.5)))),
                        "fill": bool(obj.get("fill", False)),
                        "rotation": float(obj.get("rotation", 0.0)),
                        "text": str(obj.get("text", "")),
                        "number": int(obj.get("number", 0)),
                    })
                except Exception:
                    continue
            self.object_counter = max([int(o.get("number", 0)) for o in self.objects] or [0])

            self.status_changed.emit(
                f"已恢复 {len(loaded)} 条笔迹"
            )

        except Exception as exc:
            self.status_changed.emit(
                f"批注加载失败：{exc}"
            )

    def save_annotations(self):
        data = {
            "version": 2,
            "page_count": self.page_count,
            "strokes": self.strokes,
            "objects": self.objects,
        }

        temp_path = Path(
            str(self.annotation_path) + ".tmp"
        )

        try:
            temp_path.write_text(
                json.dumps(
                    data,
                    ensure_ascii=False,
                    indent=2
                ),
                encoding="utf-8"
            )

            os.replace(
                temp_path,
                self.annotation_path
            )

            self.status_changed.emit(
                f"笔迹已保存：{self.annotation_path.name}"
            )

        except Exception as exc:
            self.status_changed.emit(
                f"笔迹保存失败：{exc}"
            )


def object_bounds(obj):
    points = obj.get("points", [])
    if not points:
        return None
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    return min(xs), min(ys), max(xs), max(ys)


# ============================================================
# PDF 显示画布
# ============================================================

class PdfCanvas(QWidget):

    def __init__(self, controller, interactive=True):
        super().__init__()

        self.controller = controller
        self.interactive = interactive

        self.setMinimumSize(320, 240)

        self.setFocusPolicy(
            Qt.StrongFocus
            if interactive
            else Qt.NoFocus
        )

        self.setMouseTracking(True)

        self.setAttribute(
            Qt.WA_OpaquePaintEvent,
            True
        )

        self._dragging = False
        self._drawing = False
        self._selecting = False
        self._selection_start = None
        self._selection_current = None
        self._selection_page = -1
        self._selection_pdf_start = None
        self._last_mouse = QPointF()
        self._drawing_shape = False
        self._moving_object = None
        self._transform_mode = None

        self._tile_cache = OrderedDict()
        self._tile_cache_limit = 64
        self._tile_size_px = 512

        self.controller.changed.connect(
            self.update
        )

    # --------------------------------------------------------
    # 比例与页面几何
    # --------------------------------------------------------

    def fit_scale(self):
        page = self.controller.page

        available_w = max(
            1,
            self.width() - 24
        )

        available_h = max(
            1,
            self.height() - 24
        )

        return min(
            available_w / page.rect.width,
            available_h / page.rect.height
        )

    def current_scale(self):
        return (
            self.fit_scale()
            * self.controller.state.zoom
        )

    def page_geometry(self, page_index):
        controller = self.controller
        state = controller.state

        page = controller.document.load_page(
            page_index
        )

        if not controller.is_zoomed:
            if page_index != state.page_index:
                return None

            scale = self.fit_scale()

            x = (
                self.width()
                - page.rect.width * scale
            ) / 2

            y = (
                self.height()
                - page.rect.height * scale
            ) / 2

        else:
            scale = self.current_scale()

            top = controller.page_tops[page_index]

            x = (
                self.width() / 2
                - state.center_x * page.rect.width * scale
            )

            y = (
                self.height() / 2
                + (top - state.document_y) * scale
            )

        return (
            QRectF(
                x,
                y,
                page.rect.width * scale,
                page.rect.height * scale
            ),
            scale
        )

    def screen_to_pdf(self, pos):
        for page_index in range(
            self.controller.page_count
        ):
            geometry = self.page_geometry(
                page_index
            )

            if geometry is None:
                continue

            rect, scale = geometry

            if rect.contains(pos):
                page = self.controller.document.load_page(
                    page_index
                )

                x = (
                    pos.x() - rect.left()
                ) / scale

                y = (
                    pos.y() - rect.top()
                ) / scale

                x = min(
                    max(0.0, x),
                    page.rect.width
                )

                y = min(
                    max(0.0, y),
                    page.rect.height
                )

                return page_index, x, y

        return None

    # --------------------------------------------------------
    # PDF 绘制
    # --------------------------------------------------------

    def paintEvent(self, event):
        painter = QPainter(self)

        painter.fillRect(
            self.rect(),
            QColor("#17191d")
        )

        controller = self.controller
        state = controller.state

        page = controller.page

        dpr = max(
            1.0,
            self.devicePixelRatioF()
        )

        view_w = float(self.width())
        view_h = float(self.height())

        if not controller.is_zoomed:
            scale = self.fit_scale()

            page_x = (
                view_w - page.rect.width * scale
            ) / 2

            page_y = (
                view_h - page.rect.height * scale
            ) / 2

            self._draw_page(
                painter,
                state.page_index,
                page_x,
                page_y,
                scale,
                dpr
            )

        else:
            scale = self.current_scale()

            center_y = state.document_y

            visible_top = (
                center_y - view_h / 2 / scale
            )

            visible_bottom = (
                center_y + view_h / 2 / scale
            )

            for i in range(controller.page_count):
                pg = controller.document.load_page(i)

                top = controller.page_tops[i]

                bottom = (
                    top + float(pg.rect.height)
                )

                if (
                    bottom < visible_top
                    or top > visible_bottom
                ):
                    continue

                page_x = (
                    view_w / 2
                    - state.center_x
                    * pg.rect.width
                    * scale
                )

                page_y = (
                    view_h / 2
                    + (top - center_y) * scale
                )

                self._draw_page(
                    painter,
                    i,
                    page_x,
                    page_y,
                    scale,
                    dpr
                )

        self.draw_annotations(painter)

    def _draw_page(
        self,
        painter,
        page_index,
        page_x,
        page_y,
        scale,
        dpr
    ):
        page = self.controller.document.load_page(
            page_index
        )

        page_w = float(page.rect.width)
        page_h = float(page.rect.height)

        viewport = QRectF(
            0,
            0,
            self.width(),
            self.height()
        )

        left = max(
            viewport.left(),
            page_x
        )

        top = max(
            viewport.top(),
            page_y
        )

        right = min(
            viewport.right(),
            page_x + page_w * scale
        )

        bottom = min(
            viewport.bottom(),
            page_y + page_h * scale
        )

        if right <= left or bottom <= top:
            return

        device_scale = max(
            0.1,
            scale * dpr
        )

        tile_doc = (
            self._tile_size_px / device_scale
        )

        page_left = max(
            0.0,
            (left - page_x) / scale
        )

        page_top = max(
            0.0,
            (top - page_y) / scale
        )

        page_right = min(
            page_w,
            (right - page_x) / scale
        )

        page_bottom = min(
            page_h,
            (bottom - page_y) / scale
        )

        tx0 = max(
            0,
            int(page_left // tile_doc)
        )

        ty0 = max(
            0,
            int(page_top // tile_doc)
        )

        tx1 = max(
            tx0,
            int(
                max(
                    0.0,
                    page_right - 1e-6
                ) // tile_doc
            )
        )

        ty1 = max(
            ty0,
            int(
                max(
                    0.0,
                    page_bottom - 1e-6
                ) // tile_doc
            )
        )

        scale_key = round(
            device_scale,
            3
        )

        for ty in range(ty0, ty1 + 1):
            for tx in range(tx0, tx1 + 1):

                # 同一 device_scale 在不同显示器 DPR 下，QImage 的逻辑尺寸不同，
                # 因此缓存键必须同时包含 DPR，避免控制屏/展示屏复用错误尺寸的瓦片。
                dpr_key = round(dpr, 3)
                key = (
                    page_index,
                    scale_key,
                    dpr_key,
                    tx,
                    ty
                )

                cached = self._tile_cache.get(key)

                if cached is None:
                    x0 = tx * tile_doc
                    y0 = ty * tile_doc

                    clip = fitz.Rect(
                        max(0.0, x0),
                        max(0.0, y0),
                        min(page_w, x0 + tile_doc),
                        min(page_h, y0 + tile_doc)
                    )

                    if (
                        clip.width <= 0
                        or clip.height <= 0
                    ):
                        continue

                    try:
                        pix = page.get_pixmap(
                            matrix=fitz.Matrix(
                                device_scale,
                                device_scale
                            ),
                            clip=clip,
                            alpha=False,
                            annots=True
                        )

                        image = QImage(
                            pix.samples,
                            pix.width,
                            pix.height,
                            pix.stride,
                            QImage.Format_RGB888
                        ).copy()

                        # PyMuPDF 已按 scale * dpr 渲染为物理像素。
                        # 告诉 Qt 该图像的设备像素比例，避免把物理像素
                        # 误当作逻辑像素绘制，从而造成高 DPI 下页面放大/裁切。
                        image.setDevicePixelRatio(dpr)

                        # pix.x / pix.y 是物理像素坐标。
                        # QImage 设置 DPR 后，drawImage 使用逻辑像素坐标，
                        # 因此瓦片在页面内的偏移应除以 DPR，而不是 device_scale。
                        cached = (
                            image,
                            pix.x / dpr,
                            pix.y / dpr
                        )

                        self._tile_cache[key] = cached

                        while (
                            len(self._tile_cache)
                            > self._tile_cache_limit
                        ):
                            self._tile_cache.popitem(
                                last=False
                            )

                    except Exception as exc:
                        self.controller.status_changed.emit(
                            f"PDF 渲染失败：{exc}"
                        )
                        continue

                else:
                    self._tile_cache.move_to_end(key)

                image, offset_x, offset_y = cached

                painter.drawImage(
                    QPointF(
                        page_x + offset_x,
                        page_y + offset_y
                    ),
                    image
                )

    # --------------------------------------------------------
    # 笔迹及指示点
    # --------------------------------------------------------

    def draw_annotations(self, painter):
        controller = self.controller

        painter.save()
        painter.setRenderHint(
            QPainter.Antialiasing,
            True
        )

        # 形状对象（坐标均为 PDF 页面坐标）
        for index, obj in enumerate(controller.objects):
            geometry = self.page_geometry(int(obj.get("page", -1)))
            if geometry is None:
                continue
            page_rect, scale = geometry
            pts = obj.get("points", [])
            if not pts:
                continue
            kind = obj.get("type", "rect")
            color = QColor(obj.get("color", "#e53935"))
            pen = QPen(color, max(1.0, float(obj.get("width", 2.5)) * scale))
            pen.setJoinStyle(Qt.RoundJoin)
            pen.setCapStyle(Qt.RoundCap)
            painter.save()
            painter.setPen(pen)
            painter.setBrush(color if obj.get("fill", False) else Qt.NoBrush)
            bounds = object_bounds(obj)
            l, t, r, b = bounds if bounds else (pts[0][0], pts[0][1], pts[0][0], pts[0][1])
            center = QPointF(page_rect.left() + (l+r)*0.5*scale, page_rect.top() + (t+b)*0.5*scale)
            painter.translate(center)
            painter.rotate(float(obj.get("rotation", 0.0)))
            w, h = max(1.0, (r-l)*scale), max(1.0, (b-t)*scale)
            local = QRectF(-w/2, -h/2, w, h)
            if kind == "rect":
                painter.drawRect(local)
            elif kind == "ellipse":
                painter.drawEllipse(local)
            elif kind == "star":
                poly = QPolygonF()
                import math
                for k in range(10):
                    a = -math.pi/2 + k*math.pi/5
                    radius = (min(w,h)/2) * (1.0 if k % 2 == 0 else 0.42)
                    poly.append(QPointF(math.cos(a)*radius, math.sin(a)*radius))
                painter.drawPolygon(poly)
            elif kind in ("line", "arrow"):
                # 必须使用用户实际拖动的起点/终点，不能用包围盒推导方向，
                # 否则所有箭头都会被强制画成左下到右上的方向。
                p1 = QPointF((float(pts[0][0]) - (l+r)*0.5) * scale,
                             (float(pts[0][1]) - (t+b)*0.5) * scale)
                p2 = QPointF((float(pts[1][0]) - (l+r)*0.5) * scale,
                             (float(pts[1][1]) - (t+b)*0.5) * scale)
                painter.drawLine(p1, p2)
                if kind == "arrow":
                    import math
                    angle = math.atan2(p2.y()-p1.y(), p2.x()-p1.x())
                    size = max(9.0, 11.0*scale)
                    a1 = angle + math.pi*0.82
                    a2 = angle - math.pi*0.82
                    head = QPolygonF([p2, QPointF(p2.x()+math.cos(a1)*size, p2.y()+math.sin(a1)*size), QPointF(p2.x()+math.cos(a2)*size, p2.y()+math.sin(a2)*size)])
                    painter.setBrush(color)
                    painter.drawPolygon(head)
            elif kind == "number":
                # 数字标由编号圆点 + 按实际起终点方向绘制的箭头组成。
                import math
                p1 = QPointF((float(pts[0][0]) - (l+r)*0.5) * scale,
                             (float(pts[0][1]) - (t+b)*0.5) * scale)
                p2 = QPointF((float(pts[1][0]) - (l+r)*0.5) * scale,
                             (float(pts[1][1]) - (t+b)*0.5) * scale)
                radius = max(10.0, 12.0 * scale)
                painter.setBrush(Qt.NoBrush)
                painter.drawLine(p1, p2)
                angle = math.atan2(p2.y()-p1.y(), p2.x()-p1.x())
                head_size = max(9.0, 11.0 * scale)
                a1, a2 = angle + math.pi*0.82, angle - math.pi*0.82
                head = QPolygonF([p2,
                    QPointF(p2.x()+math.cos(a1)*head_size, p2.y()+math.sin(a1)*head_size),
                    QPointF(p2.x()+math.cos(a2)*head_size, p2.y()+math.sin(a2)*head_size)])
                painter.setBrush(color)
                painter.drawPolygon(head)
                painter.drawEllipse(p1, radius, radius)
                painter.setPen(QPen(QColor("white"), max(1.0, scale)))
                painter.drawText(QRectF(p1.x()-radius, p1.y()-radius, radius*2, radius*2), Qt.AlignCenter, str(obj.get("number", "")))
            elif kind == "text":
                painter.setBrush(Qt.NoBrush)
                # 文字大小随对象高度缩放；初始文字框高 28 PDF 点，
                # 对应约 20 PDF 点字号。调整文字框控制点即可放大/缩小文字。
                font = QFont(painter.font())
                font.setPixelSize(max(8, int(round(h * 0.72))))
                painter.setFont(font)
                painter.drawText(local, Qt.AlignLeft | Qt.AlignVCenter, obj.get("text", "文字"))
            painter.restore()
            if index in controller.selected_objects:
                self._draw_object_handles(painter, obj, page_rect, scale)

        for index, stroke in enumerate(controller.strokes):
            page_index = stroke["page"]

            geometry = self.page_geometry(page_index)
            if geometry is None:
                continue

            rect, scale = geometry
            points = stroke["points"]
            if len(points) < 2:
                continue

            # 被选中的笔迹先绘制青色加粗轮廓
            if index in controller.selected_strokes:
                selected_pen = QPen(QColor("#00d7ff"))
                selected_pen.setWidthF(
                    max(
                        3.5,
                        float(stroke.get("width", 2.5)) * scale + 4.0
                    )
                )
                selected_pen.setCapStyle(Qt.RoundCap)
                selected_pen.setJoinStyle(Qt.RoundJoin)
                painter.setPen(selected_pen)

                for i in range(1, len(points)):
                    p1 = QPointF(
                        rect.left() + points[i - 1][0] * scale,
                        rect.top() + points[i - 1][1] * scale
                    )
                    p2 = QPointF(
                        rect.left() + points[i][0] * scale,
                        rect.top() + points[i][1] * scale
                    )
                    painter.drawLine(p1, p2)

            pen = QPen(
                QColor(stroke.get("color", "#e53935"))
            )
            pen.setWidthF(
                max(
                    1.0,
                    float(stroke.get("width", 2.5)) * scale
                )
            )
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)

            for i in range(1, len(points)):
                p1 = QPointF(
                    rect.left() + points[i - 1][0] * scale,
                    rect.top() + points[i - 1][1] * scale
                )
                p2 = QPointF(
                    rect.left() + points[i][0] * scale,
                    rect.top() + points[i][1] * scale
                )
                painter.drawLine(p1, p2)

        # 正在绘制的临时笔迹
        if controller.current_stroke is not None:
            stroke = controller.current_stroke
            geometry = self.page_geometry(stroke["page"])
            if geometry is not None:
                rect, scale = geometry
                points = stroke["points"]
                pen = QPen(QColor(stroke.get("color", "#e53935")))
                pen.setWidthF(max(1.0, float(stroke.get("width", 2.5)) * scale))
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
                painter.setPen(pen)

                for i in range(1, len(points)):
                    p1 = QPointF(
                        rect.left() + points[i - 1][0] * scale,
                        rect.top() + points[i - 1][1] * scale
                    )
                    p2 = QPointF(
                        rect.left() + points[i][0] * scale,
                        rect.top() + points[i][1] * scale
                    )
                    painter.drawLine(p1, p2)

        # 正在绘制的形状预览
        if getattr(self, "_drawing_shape", False) and getattr(self, "_shape_start", None) and getattr(self, "_shape_current", None):
            pg, x1, y1 = self._shape_start
            _, x2, y2 = self._shape_current
            geometry = self.page_geometry(pg)
            if geometry is not None:
                page_rect, scale = geometry
                preview_rect = QRectF(page_rect.left()+min(x1,x2)*scale, page_rect.top()+min(y1,y2)*scale, max(1,abs(x2-x1)*scale), max(1,abs(y2-y1)*scale))
                painter.setPen(QPen(QColor(self.controller.pen_color), max(1.0,self.controller.pen_width*scale), Qt.DashLine))
                painter.setBrush(QColor(self.controller.pen_color) if self.controller.fill_enabled and self.controller.active_tool in ("rect", "ellipse", "star") else Qt.NoBrush)
                tool = self.controller.active_tool
                if tool == "rect": painter.drawRect(preview_rect)
                elif tool == "ellipse": painter.drawEllipse(preview_rect)
                elif tool == "star":
                    import math
                    poly = QPolygonF()
                    for k in range(10):
                        a = -math.pi/2+k*math.pi/5; rad=min(preview_rect.width(),preview_rect.height())/2*(1 if k%2==0 else .42)
                        poly.append(QPointF(preview_rect.center().x()+math.cos(a)*rad,preview_rect.center().y()+math.sin(a)*rad))
                    painter.drawPolygon(poly)
                else:
                    p1=QPointF(page_rect.left()+x1*scale,page_rect.top()+y1*scale); p2=QPointF(page_rect.left()+x2*scale,page_rect.top()+y2*scale)
                    painter.drawLine(p1,p2)
                    if tool in ("arrow", "number"):
                        import math
                        angle=math.atan2(p2.y()-p1.y(),p2.x()-p1.x())
                        size=max(9.0,11.0*scale)
                        a1=angle+math.pi*0.82; a2=angle-math.pi*0.82
                        painter.setBrush(QColor(self.controller.pen_color))
                        painter.drawPolygon(QPolygonF([p2,QPointF(p2.x()+math.cos(a1)*size,p2.y()+math.sin(a1)*size),QPointF(p2.x()+math.cos(a2)*size,p2.y()+math.sin(a2)*size)]))
                        if tool == "number":
                            radius=max(10.0,12.0*scale)
                            painter.drawEllipse(p1,radius,radius)

        # 正在拖动的矩形框选区域
        if self._selection_start is not None and self._selection_current is not None:
            selection_rect = QRectF(
                self._selection_start,
                self._selection_current
            ).normalized()
            painter.setPen(QPen(QColor("#00d7ff"), 1.5, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(selection_rect)

        # 同步鼠标指示点
        if controller.pointer_visible:
            geometry = self.page_geometry(controller.pointer_page)
            if geometry is not None:
                rect, scale = geometry
                x = rect.left() + controller.pointer_x * scale
                y = rect.top() + controller.pointer_y * scale
                radius = min(10.0, max(5.0, 7.0 * scale))

                painter.setPen(QPen(QColor("#ffffff"), 1.5))
                painter.setBrush(QColor("#ff3030"))
                painter.drawEllipse(
                    QPointF(x, y),
                    radius,
                    radius
                )

        painter.restore()

    def _object_handle_positions(self, obj, page_rect, scale):
        """返回按对象旋转角度变换后的 8 个缩放点和 4 个旋转点。"""
        bounds = object_bounds(obj)
        if bounds is None:
            return None
        l, t, r, b = bounds
        rect = QRectF(page_rect.left()+l*scale, page_rect.top()+t*scale,
                      max(2, (r-l)*scale), max(2, (b-t)*scale))
        center = rect.center()
        angle = __import__("math").radians(float(obj.get("rotation", 0.0)))
        import math
        def rotate(point):
            dx, dy = point.x()-center.x(), point.y()-center.y()
            return QPointF(center.x()+dx*math.cos(angle)-dy*math.sin(angle),
                           center.y()+dx*math.sin(angle)+dy*math.cos(angle))
        resize_local = [rect.topLeft(), QPointF(center.x(), rect.top()), rect.topRight(),
                        QPointF(rect.right(), center.y()), rect.bottomRight(),
                        QPointF(center.x(), rect.bottom()), rect.bottomLeft(),
                        QPointF(rect.left(), center.y())]
        rotate_local = [QPointF(rect.left()-12, rect.top()-12),
                        QPointF(rect.right()+12, rect.top()-12),
                        QPointF(rect.right()+12, rect.bottom()+12),
                        QPointF(rect.left()-12, rect.bottom()+12)]
        return center, [rotate(q) for q in resize_local], [rotate(q) for q in rotate_local]

    def _draw_object_handles(self, painter, obj, page_rect, scale):
        positions = self._object_handle_positions(obj, page_rect, scale)
        if positions is None:
            return
        center, handles, rotate_handles = positions
        painter.save()
        # 关键：边框完全透明，只绘制轮廓线和操作点，不用白色画刷覆盖标识。
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#00bcd4"), 1.5, Qt.DashLine))
        painter.drawLine(handles[0], handles[2])
        painter.drawLine(handles[2], handles[4])
        painter.drawLine(handles[4], handles[6])
        painter.drawLine(handles[6], handles[0])
        painter.setPen(QPen(QColor("#00bcd4"), 1.5))
        painter.setBrush(QColor("#ffffff"))
        for point in handles:
            painter.drawRect(QRectF(point.x()-4, point.y()-4, 8, 8))
        painter.setBrush(QColor("#ffb300"))
        painter.drawEllipse(center, 4, 4)
        painter.setBrush(QColor("#ff7043"))
        for point in rotate_handles:
            painter.drawEllipse(point, 5, 5)
        painter.restore()

# --------------------------------------------------------
    # 鼠标位置缩放
    # --------------------------------------------------------

    def zoom_around(self, new_zoom, cursor):
        controller = self.controller
        state = controller.state

        if float(new_zoom) <= 1.015:
            controller.fit_page()
            return

        old_scale = self.current_scale()
        if old_scale <= 0:
            return

        # 先从当前实际页面几何反算鼠标所在的 PDF 页面坐标。
        # 不能直接把窗口中心当作页面中心：全页模式下 PDF 页面通常
        # 同时有水平/垂直留白，忽略这些留白会在第一次连续缩放时跳位。
        hit = self.screen_to_pdf(cursor)
        if hit is not None:
            anchor_page_index, anchor_x, anchor_y = hit
            anchor_page = controller.document.load_page(anchor_page_index)
        else:
            anchor_page_index = state.page_index
            geometry = self.page_geometry(anchor_page_index)
            if geometry is None:
                return
            page_rect, _ = geometry
            anchor_page = controller.document.load_page(anchor_page_index)
            anchor_x = (cursor.x() - page_rect.left()) / old_scale
            anchor_y = (cursor.y() - page_rect.top()) / old_scale

        # 鼠标位于页面外的留白处时，按当前页坐标外推；水平锚点限制在页内，
        # 纵向则保留跨页连续滚动所需的文档坐标。
        anchor_x = min(max(0.0, anchor_x), float(anchor_page.rect.width))
        anchor_doc_y = controller.page_tops[anchor_page_index] + anchor_y

        controller.set_zoom(new_zoom)
        new_scale = self.current_scale()
        if new_scale <= 0:
            return

        # 让缩放前鼠标指向的 PDF 页面坐标在缩放后仍落在鼠标位置。
        state.page_index = anchor_page_index
        state.document_y = min(
            controller.document_height,
            max(
                0.0,
                anchor_doc_y
                - (cursor.y() - self.height() / 2) / new_scale
            )
        )

        new_page = controller.document.load_page(anchor_page_index)
        state.center_x = min(
            1.0,
            max(
                0.0,
                (
                    anchor_x
                    - (cursor.x() - self.width() / 2) / new_scale
                ) / max(1.0, float(new_page.rect.width))
            )
        )

        # 页面索引应与视口中心对应，而不是鼠标锚点所在页；这样跨页连续
        # 缩放时，页码/渲染范围与实际视口保持一致。
        state.page_index = controller.page_for_document_y(state.document_y)
        controller.notify()

    # --------------------------------------------------------
    # 键盘
    # --------------------------------------------------------

    def keyPressEvent(self, event):
        if not self.interactive:
            event.ignore()
            return

        key = event.key()

        if key == Qt.Key_Escape:
            self._selecting = False
            self._selection_start = None
            self._selection_current = None
            self._selection_pdf_start = None
            self.controller.exit_pen_mode()

        elif key == Qt.Key_U:
            self.controller.undo_annotation()

        elif key == Qt.Key_Y:
            self.controller.redo_annotation()

        elif key == Qt.Key_Delete:
            self.controller.delete_selected_strokes()

        elif key == Qt.Key_S:
            self.controller.toggle_select_mode()
        elif key == Qt.Key_B:
            self.controller.toggle_pen()
        elif key in (Qt.Key_R, Qt.Key_C, Qt.Key_A, Qt.Key_L, Qt.Key_W, Qt.Key_N, Qt.Key_T):
            tool_map = {Qt.Key_R: "rect", Qt.Key_C: "ellipse", Qt.Key_A: "star", Qt.Key_L: "line", Qt.Key_W: "arrow", Qt.Key_N: "number", Qt.Key_T: "text"}
            self.controller.set_tool(tool_map[key])

        elif key == Qt.Key_Q:
            QApplication.instance().quit()

        elif key in (
            Qt.Key_Plus,
            Qt.Key_Equal
        ):
            self.controller.set_zoom(
                self.controller.state.zoom * 1.2
            )

        elif key in (
            Qt.Key_Minus,
            Qt.Key_Underscore
        ):
            self.controller.set_zoom(
                self.controller.state.zoom / 1.2
            )

        elif key == Qt.Key_0:
            self.controller.fit_page()

        elif key == Qt.Key_Home:
            self.controller.set_page(0)

        elif key == Qt.Key_End:
            self.controller.set_page(
                self.controller.page_count - 1
            )

        elif key in (
            Qt.Key_Up,
            Qt.Key_Down
        ):
            direction = (
                -1
                if key == Qt.Key_Up
                else 1
            )

            self.controller.change_page_or_pan(
                direction,
                self.height(),
                self.current_scale(),
                0.10
            )

        elif key in (
            Qt.Key_PageUp,
            Qt.Key_PageDown
        ):
            direction = (
                -1
                if key == Qt.Key_PageUp
                else 1
            )

            self.controller.change_page_or_pan(
                direction,
                self.height(),
                self.current_scale(),
                0.85
            )

        elif (
            key == Qt.Key_Left
            and self.controller.is_zoomed
        ):
            self.controller.pan_screen_pixels(
                70,
                0,
                self.current_scale()
            )

        elif (
            key == Qt.Key_Right
            and self.controller.is_zoomed
        ):
            self.controller.pan_screen_pixels(
                -70,
                0,
                self.current_scale()
            )

        else:
            super().keyPressEvent(event)
            return

        event.accept()

    # --------------------------------------------------------
    # 鼠标操作
    # --------------------------------------------------------

    def mousePressEvent(self, event):
        if not self.interactive:
            event.ignore()
            return

        if event.button() == Qt.LeftButton:
            self.setFocus()

            # 选择模式：优先命中已选对象的变换控制点，其次点选/移动对象，空白处框选
            if self.controller.select_mode:
                result = self.screen_to_pdf(event.position())
                if result is not None:
                    page_index, x, y = result
                    # 已选对象的控制点优先响应：8 个缩放点、4 个旋转点
                    if len(self.controller.selected_objects) == 1:
                        selected_idx = next(iter(self.controller.selected_objects))
                        selected_obj = self.controller.objects[selected_idx]
                        if int(selected_obj.get("page", -1)) == page_index:
                            geom = self.page_geometry(page_index)
                            if geom is not None:
                                page_rect, sc = geom
                                bb = object_bounds(selected_obj)
                                if bb:
                                    positions = self._object_handle_positions(selected_obj, page_rect, sc)
                                    center, handles, rotate_handles = positions
                                    sr = QRectF(page_rect.left()+bb[0]*sc, page_rect.top()+bb[1]*sc,
                                                max(2,(bb[2]-bb[0])*sc), max(2,(bb[3]-bb[1])*sc))
                                    pos = event.position()
                                    for hi,hp in enumerate(handles):
                                        if (pos-hp).manhattanLength() <= 12:
                                            self._transform_mode = "resize"; self._transform_handle = hi; self._transform_index = selected_idx
                                            self._object_original = json.loads(json.dumps(selected_obj)); self._transform_page_rect = page_rect
                                            self.controller._push_undo()
                                            event.accept(); return
                                    for hp in rotate_handles:
                                        if (pos-hp).manhattanLength() <= 12:
                                            self._transform_mode = "rotate"; self._transform_index = selected_idx
                                            self._object_original = json.loads(json.dumps(selected_obj)); self._transform_page_rect = page_rect
                                            self._transform_center = center
                                            self._transform_start_angle = __import__("math").atan2(pos.y()-center.y(),pos.x()-center.x())
                                            self.controller._push_undo()
                                            event.accept(); return
                    hit = None
                    for idx in range(len(self.controller.objects)-1, -1, -1):
                        obj = self.controller.objects[idx]
                        if int(obj.get("page", -1)) == page_index:
                            bb = object_bounds(obj)
                            if bb and bb[0]-5 <= x <= bb[2]+5 and bb[1]-5 <= y <= bb[3]+5:
                                hit = idx
                                break
                    if hit is not None:
                        if hit not in self.controller.selected_objects:
                            self.controller.selected_objects = {hit}
                            self.controller.selected_strokes.clear()
                        self._moving_object = hit
                        self._move_origin = (x, y)
                        self._moving_originals = {i: json.loads(json.dumps(self.controller.objects[i])) for i in self.controller.selected_objects}
                        self._object_original = self._moving_originals[hit]
                        self.controller._push_undo()
                        self.controller.changed.emit()
                        event.accept()
                        return
                    self._selecting = True
                    self._selection_page = page_index
                    self._selection_pdf_start = (x, y)
                    self._selection_start = event.position()
                    self._selection_current = event.position()
                    self.controller.clear_pointer()
                    self.update()
                    event.accept()
                    return

            # 画笔模式
            if self.controller.pen_enabled:
                result = self.screen_to_pdf(
                    event.position()
                )

                if result is not None:
                    page_index, x, y = result

                    self._drawing = True

                    self.controller.begin_stroke(
                        page_index,
                        x,
                        y
                    )

                    self.setCursor(
                        Qt.CrossCursor
                    )

                    event.accept()
                    return

            # 形状工具：按下起点，拖动确定形状范围
            elif self.controller.active_tool in ("rect", "ellipse", "star", "line", "arrow", "number", "text"):
                result = self.screen_to_pdf(event.position())
                if result is not None:
                    self._shape_start = result
                    self._shape_current = result
                    self._shape_page = result[0]
                    self._drawing_shape = True
                    event.accept()
                    return

            # 普通模式：放大后左键平移
            elif self.controller.is_zoomed:
                self._dragging = True

                self._last_mouse = (
                    event.position()
                )

                self.setCursor(
                    Qt.ClosedHandCursor
                )

                event.accept()
                return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not self.interactive:
            event.ignore()
            return

        pos = event.position()

        # 正在缩放/旋转对象
        if getattr(self, "_transform_mode", None):
            idx = self._transform_index
            original = self._object_original
            page_rect = self._transform_page_rect
            scale = self.current_scale()
            obj = json.loads(json.dumps(original))
            if self._transform_mode == "resize":
                result = self.screen_to_pdf(pos)
                if result is not None and result[0] == original["page"]:
                    _, nx, ny = result
                    pts = original["points"]
                    xs=[p[0] for p in pts]; ys=[p[1] for p in pts]
                    l,t,r,b=min(xs),min(ys),max(xs),max(ys)
                    hi=self._transform_handle
                    if hi in (0,6,7): l=nx
                    if hi in (2,3,4): r=nx
                    if hi in (0,1,2): t=ny
                    if hi in (4,5,6): b=ny
                    obj["points"]=[[l,t],[r,b]]
            else:
                import math
                center=self._transform_center
                angle=math.atan2(pos.y()-center.y(),pos.x()-center.x())
                delta=math.degrees(angle-self._transform_start_angle)
                obj["rotation"]=float(original.get("rotation",0.0))+delta
            self.controller.objects[idx]=obj
            self.controller.changed.emit(); event.accept(); return

        # 正在绘制形状
        if getattr(self, "_drawing_shape", False):
            result = self.screen_to_pdf(pos)
            if result is not None and result[0] == self._shape_page:
                self._shape_current = result
            self.update(); event.accept(); return

        # 正在移动对象
        if getattr(self, "_moving_object", None) is not None:
            result = self.screen_to_pdf(pos)
            if result is not None and result[0] == self._object_original["page"]:
                dx = result[1] - self._move_origin[0]
                dy = result[2] - self._move_origin[1]
                for idx, original in self._moving_originals.items():
                    self.controller.objects[idx] = {**original, "points": [[p[0]+dx,p[1]+dy] for p in original["points"]]}
                self.controller.changed.emit()
            event.accept(); return

        # 正在框选
        if self._selecting:
            self._selection_current = pos
            self.update()
            event.accept()
            return

        # 正在绘制
        if self._drawing:
            result = self.screen_to_pdf(pos)

            if result is not None:
                page_index, x, y = result

                self.controller.add_stroke_point(
                    page_index,
                    x,
                    y
                )

            event.accept()
            return

        # 正在平移
        if self._dragging:
            delta = (
                pos - self._last_mouse
            )

            self._last_mouse = pos

            self.controller.pan_screen_pixels(
                -delta.x(),
                -delta.y(),
                self.current_scale()
            )

            result = self.screen_to_pdf(pos)

            if result is not None:
                page_index, x, y = result

                self.controller.set_pointer(
                    page_index,
                    x,
                    y
                )
            else:
                self.controller.clear_pointer()

            event.accept()
            return

        # 普通鼠标移动：同步指示点
        result = self.screen_to_pdf(pos)

        if result is not None:
            page_index, x, y = result

            self.controller.set_pointer(
                page_index,
                x,
                y
            )
        else:
            self.controller.clear_pointer()

        if self.controller.pen_enabled or self.controller.select_mode:
            self.setCursor(Qt.CrossCursor)

        elif self.controller.is_zoomed:
            self.setCursor(Qt.OpenHandCursor)

        else:
            self.setCursor(Qt.ArrowCursor)

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if not self.interactive:
            event.ignore()
            return

        if event.button() == Qt.LeftButton:

            if getattr(self, "_transform_mode", None):
                self._transform_mode = None
                self.controller.save_annotations()
                self.controller.changed.emit()
                event.accept(); return

            if getattr(self, "_drawing_shape", False):
                self._drawing_shape = False
                end = self.screen_to_pdf(event.position()) or self._shape_current or self._shape_start
                pg, x1, y1 = self._shape_start
                _, x2, y2 = end
                tool = self.controller.active_tool
                if tool == "text":
                    text, ok = QInputDialog.getText(self, "添加文字", "文字内容：")
                    if ok and text.strip():
                        x2 = x1 + 120; y2 = y1 + 28
                        self.controller.add_object({"page":pg,"type":"text","points":[[x1,y1],[x2,y2]],"text":text,"color":self.controller.pen_color,"width":self.controller.pen_width,"fill":self.controller.fill_enabled,"rotation":0})
                else:
                    if abs(x2-x1)+abs(y2-y1) <= 2:
                        if tool == "arrow":
                            x2, y2 = x1 + 42.0, y1
                        elif tool == "number":
                            x2, y2 = x1 + 24.0, y1 + 24.0
                        else:
                            x2, y2 = x1 + 1.0, y1 + 1.0
                    number = 0
                    if tool == "number":
                        self.controller.object_counter += 1
                        number = self.controller.object_counter
                    self.controller.add_object({"page":pg,"type":tool,"points":[[x1,y1],[x2,y2]],"color":self.controller.pen_color,"width":self.controller.pen_width,"fill":self.controller.fill_enabled,"rotation":0,"number":number})
                self.update(); event.accept(); return

            if getattr(self, "_moving_object", None) is not None:
                self._moving_object = None
                self._moving_originals = {}
                self.controller.save_annotations(); self.controller.changed.emit()
                event.accept(); return

            if self._selecting:
                self._selecting = False

                end_result = self.screen_to_pdf(event.position())
                if (
                    end_result is not None
                    and end_result[0] == self._selection_page
                    and self._selection_pdf_start is not None
                ):
                    _, x2, y2 = end_result
                    x1, y1 = self._selection_pdf_start
                    self.controller.select_strokes_in_rect(
                        self._selection_page,
                        x1, y1, x2, y2
                    )
                else:
                    self.controller.clear_selection()

                self._selection_start = None
                self._selection_current = None
                self._selection_pdf_start = None
                self.update()
                event.accept()
                return

            if self._drawing:
                self._drawing = False

                self.controller.finish_stroke()

                self.setCursor(
                    Qt.CrossCursor
                    if self.controller.pen_enabled
                    else Qt.ArrowCursor
                )

                event.accept()
                return

            if self._dragging:
                self._dragging = False

                self.setCursor(
                    Qt.ArrowCursor
                )

                event.accept()
                return

        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        if not self.interactive:
            event.ignore()
            return

        delta = event.angleDelta()

        if event.modifiers() & Qt.ControlModifier:
            old_zoom = self.controller.state.zoom

            factor = (
                1.15 ** (delta.y() / 120.0)
            )

            new_zoom = min(
                6.0,
                max(
                    1.0,
                    old_zoom * factor
                )
            )

            if abs(new_zoom - old_zoom) > 1e-4:
                self.zoom_around(
                    new_zoom,
                    event.position()
                )

            event.accept()
            return

        if self.controller.is_zoomed:
            self.controller.pan_screen_pixels(
                -delta.x() * 0.45,
                -delta.y() * 0.45,
                self.current_scale()
            )

        else:
            if delta.y() < 0:
                self.controller.next_page()
            elif delta.y() > 0:
                self.controller.previous_page()

        event.accept()

    def leaveEvent(self, event):
        if not self._drawing:
            self.controller.clear_pointer()

        if not self._dragging:
            self.setCursor(Qt.ArrowCursor)

        super().leaveEvent(event)


# ============================================================
# 展示窗口
# ============================================================

class PresenterWindow(QWidget):

    def __init__(self, controller):
        super().__init__()

        self.controller = controller

        self.setWindowTitle(
            "PDF Presenter - 展示窗口"
        )

        # 展示端只负责显示：映射/显示时不主动抢键盘焦点。
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus, True)

        self.setMinimumSize(400, 300)

        self.setStyleSheet(
            "background:#17191d;"
        )

        self.canvas = PdfCanvas(
            controller,
            interactive=False
        )

        layout = QVBoxLayout(self)

        layout.setContentsMargins(
            0, 0, 0, 0
        )

        layout.addWidget(self.canvas)

    def show_on_screen(self, geometry=None, fullscreen=False, target_screen=None):
        # 双屏时在首次映射前指定目标 QScreen，避免先在控制屏显示再跨屏移动。
        # target_screen 只在本次调用中使用，不保存；热拔插后不会复用旧 QScreen。
        self.hide()
        if target_screen is not None:
            try:
                # 先创建原生窗口句柄，再在 show 之前指定屏幕。
                self.winId()
                handle = self.windowHandle()
                if handle is not None:
                    handle.setScreen(target_screen)
                geometry = target_screen.availableGeometry()
            except RuntimeError:
                # 屏幕恰好在设置期间被拔除，交由后续 niri 输出检查处理。
                target_screen = None
        if geometry is not None and not fullscreen:
            area = geometry
            w = min(1100, max(640, int(area.width() * 0.78)))
            h = min(760, max(420, int(area.height() * 0.78)))
            self.setGeometry(area.x() + (area.width() - w) // 2,
                             area.y() + (area.height() - h) // 2, w, h)
        # 不调用 showNormal()：展示窗口的全屏由 niri 管理。
        # Qt 在每次 hide/show 后发送 normal-state 请求，可能覆盖 niri
        # 随后设置的全屏状态，表现为“先全屏、随后自动退出”。
        self.show()



# ============================================================
# 控制窗口
# ============================================================

class ControlWindow(QMainWindow):

    def __init__(
        self,
        controller,
        pdf_path,
        presenter
    ):
        super().__init__()

        self.controller = controller
        self.pdf_path = pdf_path
        self.presenter = presenter

        self.presenter_visible = False
        # niri 26.04 只有 fullscreen-window 切换动作；不支持后续版本
        # 才加入的 set/unset-window-fullscreen。由本程序跟踪当前全屏状态，
        # 打开时切入全屏，关闭时切回普通状态，避免每次 M 都盲目切换。
        self.presenter_niri_fullscreen = False
        # 记录展示窗口上次成功放置的 niri 输出。隐藏/重新显示时不重复移动，
        # 避免无意义的窗口状态变化；外屏断开时会清空。
        self.presenter_output_name = None
        # 显示器拓扑变化后，即使展示窗口当时隐藏，也要在下次 M 时强制重新迁移。
        self.presenter_needs_rehome = False
        # 每次 M 开关窗口都递增，用于废弃上一次显示周期遗留的延迟任务。
        self.presenter_generation = 0
        self.control_screen_name = None
        self.control_screen_geometry = None
        self.control_output_name = None
        self.control_window_id = None
        self.control_is_fullscreen = False
        self._control_was_maximized = False
        # 所有快捷键统一由控制窗口持有的 QShortcut 管理，不能依赖工具栏是否显示。
        self._shortcuts = []

        self.setWindowTitle(
            f"PDF Presenter - {Path(pdf_path).name if pdf_path else '未打开文档'}"
        )

        self.resize(1100, 760)

        self.canvas = PdfCanvas(
            controller,
            interactive=True
        )

        self.setCentralWidget(
            self.canvas
        )

        # 全文档缩略图预览：仅放在操作端，不影响展示窗口。
        self.preview_dock = QDockWidget("全文档预览", self)
        self.preview_dock.setObjectName("FullDocumentPreviewDock")
        self.preview_dock.setAllowedAreas(
            Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea
        )
        self.preview_list = QListWidget(self.preview_dock)
        self.preview_list.setViewMode(QListWidget.IconMode)
        self.preview_list.setFlow(QListWidget.LeftToRight)
        self.preview_list.setWrapping(True)
        self.preview_list.setResizeMode(QListWidget.Adjust)
        self.preview_list.setMovement(QListWidget.Static)
        self.preview_list.setSelectionMode(QListWidget.SingleSelection)
        self.preview_list.setIconSize(QSize(132, 170))
        self.preview_list.setGridSize(QSize(150, 205))
        self.preview_list.setSpacing(4)
        self.preview_list.setWordWrap(True)
        self.preview_list.setUniformItemSizes(True)
        self.preview_list.setStyleSheet(
            "QListWidget { background:#202329; color:#eeeeee; border:0; }"
            "QListWidget::item { padding:4px; border:1px solid #454a52; }"
            "QListWidget::item:selected { background:#254b46; border:2px solid #00ac89; }"
        )
        self.preview_dock.setWidget(self.preview_list)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.preview_dock)

        self._preview_items = []
        self._preview_loaded = set()
        self._preview_last_page = -1
        for page_no in range(controller.page_count):
            item = QListWidgetItem(f"第 {page_no + 1} 页\n载入预览…")
            item.setData(Qt.UserRole, page_no)
            item.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
            item.setSizeHint(QSize(150, 205))
            self.preview_list.addItem(item)
            self._preview_items.append(item)

        self.preview_list.itemClicked.connect(self._preview_page_clicked)
        self.preview_list.verticalScrollBar().valueChanged.connect(
            lambda _value: self._schedule_preview_load()
        )
        self.preview_list.horizontalScrollBar().valueChanged.connect(
            lambda _value: self._schedule_preview_load()
        )
        self.preview_dock.visibilityChanged.connect(
            lambda _visible: self._schedule_preview_load()
        )
        self._schedule_preview_load()

        toolbar = QToolBar("演示控制")

        toolbar.setMovable(False)

        self.addToolBar(toolbar)

        # O 通过 _add_action() 注册为独立 QShortcut；全屏隐藏工具栏时仍可打开文档。
        self._add_action(toolbar, "文档 O", "O", self.open_pdf_dialog)
        toolbar.addSeparator()

        self.preview_action = self.preview_dock.toggleViewAction()
        self.preview_action.setText("预览 P")
        # P 使用独立 QShortcut；即使工具栏在全屏时隐藏，也能打开/关闭预览。
        self.preview_action.setShortcut(QKeySequence())
        toolbar.addAction(self.preview_action)
        self.preview_shortcut = QShortcut(QKeySequence("P"), self)
        self._shortcuts.append(self.preview_shortcut)
        self.preview_shortcut.setContext(Qt.WindowShortcut)
        self.preview_shortcut.activated.connect(self.toggle_preview_dock)

        self._add_action(toolbar, "返回 U", "U", controller.undo_annotation)
        self._add_action(toolbar, "重做 Y", "Y", controller.redo_annotation)
        toolbar.addSeparator()

        self._add_action(
            toolbar,
            "上一页 K",
            "K",
            controller.previous_page
        )

        self._add_action(
            toolbar,
            "下一页 J",
            "J",
            controller.next_page
        )

        toolbar.addSeparator()

        # 第二行工具栏：将标注、视图及页码控制放在独立一行，避免单行过长。
        toolbar2 = QToolBar("标注与页面控制")
        toolbar2.setMovable(False)
        # 明确创建工具栏换行；仅连续 addToolBar() 在 QMainWindow 中可能并排显示。
        self.addToolBarBreak(Qt.TopToolBarArea)
        self.addToolBar(toolbar2)
        toolbar = toolbar2


        self._add_action(
            toolbar,
            "缩小 X",
            "X",
            lambda: controller.set_zoom(
                controller.state.zoom / 1.2
            )
        )

        self._add_action(
            toolbar,
            "放大 Z",
            "Z",
            lambda: controller.set_zoom(
                controller.state.zoom * 1.2
            )
        )

        self._add_action(
            toolbar,
            "适合页面 V",
            "V",
            controller.fit_page
        )

        toolbar.addSeparator()

        self._add_action(
            toolbar,
            "画笔 B",
            "B",
            controller.toggle_pen
        )

        # 框选标识：按钮只显示在操作栏，S 键重复切换正常/框选状态
        self.select_action = QAction(
            "框选 S",
            self
        )
        self.select_action.setCheckable(True)
        self.select_action.setShortcut(QKeySequence())
        self.select_action.triggered.connect(
            lambda checked=False: controller.toggle_select_mode()
        )
        self._add_shortcut("S", controller.toggle_select_mode)
        toolbar.addAction(self.select_action)

        toolbar.addSeparator()

        # 形状标注快捷键：R/C/A/L/W/N/T
        for title, shortcut, tool in [("矩形 R", "R", "rect"), ("圆形 C", "C", "ellipse"), ("星形 A", "A", "star"), ("直线 L", "L", "line"), ("箭头 W", "W", "arrow"), ("数字标 N", "N", "number"), ("文字 T", "T", "text")]:
            action = QAction(title, self)
            action.triggered.connect(lambda checked=False, t=tool: controller.set_tool(t))
            self._add_shortcut(shortcut, lambda t=tool: controller.set_tool(t))
            toolbar.addAction(action)

        toolbar.addSeparator()

        self.color_action = QAction("颜色", self)
        self.color_action.triggered.connect(self.choose_annotation_color)
        toolbar.addAction(self.color_action)
        self.update_color_action()

        toolbar.addWidget(QLabel("线宽"))
        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(0.5, 20.0)
        self.width_spin.setSingleStep(0.5)
        self.width_spin.setValue(controller.pen_width)
        self.width_spin.setSuffix(" pt")
        self.width_spin.valueChanged.connect(controller.set_pen_width)
        toolbar.addWidget(self.width_spin)

        self.fill_action = QAction("填充 Ctrl+F", self)
        self.fill_action.setCheckable(True)
        self.fill_action.setChecked(False)
        # Ctrl+F 独立于工具栏动作，控制端全屏隐藏工具栏后仍然可用。
        self.fill_action.setShortcut(QKeySequence())
        self.fill_action.toggled.connect(lambda checked: setattr(controller, "fill_enabled", checked))
        toolbar.addAction(self.fill_action)
        self.fill_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self._shortcuts.append(self.fill_shortcut)
        self.fill_shortcut.setContext(Qt.WindowShortcut)
        self.fill_shortcut.activated.connect(self.fill_action.trigger)

        toolbar.addSeparator()

        # M：展示窗口打开/关闭
        self.presenter_action = QAction(
            "展示窗口 M",
            self
        )
        # 展示窗口开关使用独立的应用级快捷键，不能依赖工具栏 QAction。
        # 控制端全屏会隐藏工具栏，但 M 仍必须能够开关外屏展示窗口。
        self.presenter_action.setShortcut(QKeySequence())
        self.presenter_action.triggered.connect(self.toggle_presenter)
        toolbar.addAction(self.presenter_action)
        self.presenter_shortcut = QShortcut(QKeySequence("M"), self)
        self._shortcuts.append(self.presenter_shortcut)
        self.presenter_shortcut.setContext(Qt.ApplicationShortcut)
        self.presenter_shortcut.activated.connect(self.toggle_presenter)

        toolbar.addSeparator()

        self.fullscreen_action = QAction("全屏 F", self)
        # 快捷键独立于工具栏 QAction：隐藏工具栏进入全屏后，F 仍然有效。
        self.fullscreen_action.triggered.connect(self.toggle_control_fullscreen)
        toolbar.addAction(self.fullscreen_action)
        self.fullscreen_shortcut = QShortcut(QKeySequence("F"), self)
        self._shortcuts.append(self.fullscreen_shortcut)
        self.fullscreen_shortcut.setContext(Qt.WindowShortcut)
        self.fullscreen_shortcut.activated.connect(self.toggle_control_fullscreen)

        # 删除选中标注、退出当前工具也不再要求画布本身拥有键盘焦点。
        self._add_shortcut(Qt.Key_Delete, self.controller.delete_selected_strokes)
        self._add_shortcut(Qt.Key_Escape, self.exit_current_tool)

        self._add_action(
            toolbar,
            "退出程序 Q",
            "Q",
            QApplication.instance().quit
        )

        toolbar.addSeparator()

        toolbar.addWidget(
            QLabel(" 页码 ")
        )

        self.page_spin = QSpinBox()

        self.page_spin.setRange(
            1,
            controller.page_count
        )

        self.page_spin.setKeyboardTracking(False)

        self.page_spin.valueChanged.connect(
            lambda value: controller.set_page(
                value - 1
            )
        )

        toolbar.addWidget(
            self.page_spin
        )

        self.page_count_label = QLabel(f" / {controller.page_count} 页 ")
        toolbar.addWidget(self.page_count_label)

        self.setStatusBar(
            QStatusBar()
        )

        controller.changed.connect(
            self.sync_controls
        )
        controller.changed.connect(
            self.sync_preview_selection
        )

        controller.status_changed.connect(
            self.show_message
        )

        self.sync_controls()
        self.sync_preview_selection()
        self.update_presenter_button()

        # 定时读取 niri 输出列表，处理外接屏热插拔；不依赖启动时的屏幕快照。
        self._last_output_signature = self._read_output_signature()
        self._display_monitor = QTimer(self)
        self._display_monitor.setInterval(1200)
        self._display_monitor.timeout.connect(self._check_display_hotplug)
        self._display_monitor.start()
        app = QApplication.instance()
        if app is not None:
            app.screenAdded.connect(self._on_qt_screen_added)
            app.screenRemoved.connect(self._on_qt_screen_removed)

    def open_pdf_dialog(self):
        """直接打开系统文件浏览器；文件对话框的位置栏也可输入完整路径。"""
        current = self.controller.pdf_path
        start_dir = str(Path(current).expanduser().parent) if current else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择 PDF 文档（可用 Ctrl+L 输入路径）",
            start_dir,
            "PDF 文件 (*.pdf);;所有文件 (*)",
        )
        if path:
            self._load_pdf_from_dialog(path, self)

    def toggle_preview_dock(self):
        """切换全文档预览；全屏时也可通过 P 打开并操作缩略图。"""
        visible = not self.preview_dock.isVisible()
        self.preview_dock.setVisible(visible)
        if visible:
            self.preview_dock.raise_()
            self._schedule_preview_load()
        self.preview_action.setChecked(visible)

    def toggle_control_fullscreen(self):
        """切换控制端全屏；全屏时隐藏两行工具栏和状态栏，预览面板仍可用。"""
        if not self.control_is_fullscreen:
            self._control_was_maximized = self.isMaximized()
            self.control_is_fullscreen = True
            for bar in self.findChildren(QToolBar):
                bar.hide()
            self.statusBar().hide()
            self.showFullScreen()
        else:
            self.control_is_fullscreen = False
            # 明确清除 Qt 全屏状态，再恢复原来的最大化/普通窗口状态。
            self.setWindowState(self.windowState() & ~Qt.WindowFullScreen)
            self.showNormal()
            if self._control_was_maximized:
                self.showMaximized()
            for bar in self.findChildren(QToolBar):
                bar.show()
            self.statusBar().show()
        self.canvas.setFocus()

    def _load_pdf_from_dialog(self, path, dialog):
        path = str(Path(path).expanduser().resolve())
        if not Path(path).is_file():
            QMessageBox.critical(self, "无法打开 PDF", f"文件不存在：\n{path}")
            return
        try:
            document = fitz.open(path)
            if document.is_encrypted:
                document.close()
                raise ValueError("PDF 已加密，请先解除密码保护。")
            if len(document) == 0:
                document.close()
                raise ValueError("PDF 没有页面。")
        except Exception as exc:
            QMessageBox.critical(self, "无法打开 PDF", str(exc))
            return

        # 验证成功后才替换当前文档；失败时原文档和展示内容保持不变。
        self.controller.replace_document(document, path)
        self.presenter_action.setEnabled(True)
        self.pdf_path = path
        self.setWindowTitle(f"PDF Presenter - {Path(path).name}")

        # 两个画布都清除旧文档的瓦片缓存，随后由共享控制器同步重绘。
        self.canvas._tile_cache.clear()
        self.presenter.canvas._tile_cache.clear()

        # 重建控制端缩略图列表及页码范围。
        self.preview_list.clear()
        self._preview_items = []
        self._preview_loaded = set()
        self._preview_last_page = -1
        for page_no in range(self.controller.page_count):
            item = QListWidgetItem(f"第 {page_no + 1} 页\n载入预览…")
            item.setData(Qt.UserRole, page_no)
            item.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
            item.setSizeHint(QSize(150, 205))
            self.preview_list.addItem(item)
            self._preview_items.append(item)

        self.page_spin.blockSignals(True)
        self.page_spin.setRange(1, self.controller.page_count)
        self.page_spin.setValue(1)
        self.page_spin.blockSignals(False)
        self.page_count_label.setText(f" / {self.controller.page_count} 页 ")
        self._schedule_preview_load()
        self.sync_controls()
        self.sync_preview_selection()
        self.update_color_action()
        self.canvas.setFocus()
        if isinstance(dialog, QDialog):
            dialog.accept()
        self.show_message(f"已打开：{Path(path).name}")

    def _preview_page_clicked(self, item):
        page_no = item.data(Qt.UserRole)
        if page_no is not None:
            self.controller.set_page(int(page_no))
            self.canvas.setFocus()

    def _schedule_preview_load(self):
        # 合并连续滚动事件，避免滚动时重复渲染缩略图。
        if not hasattr(self, "_preview_load_pending"):
            self._preview_load_pending = False
        if self._preview_load_pending or not self.preview_dock.isVisible():
            return
        self._preview_load_pending = True
        QTimer.singleShot(0, self._load_visible_previews)

    def _load_visible_previews(self):
        self._preview_load_pending = False
        if not self.preview_dock.isVisible():
            return

        viewport = self.preview_list.viewport().rect()
        visible = []
        for index, item in enumerate(self._preview_items):
            rect = self.preview_list.visualItemRect(item)
            if rect.isValid() and rect.intersects(viewport):
                visible.append(index)

        if not visible:
            return

        # 额外预载相邻页面，快速滚动时减少空白缩略图。
        first = max(0, min(visible) - 2)
        last = min(len(self._preview_items) - 1, max(visible) + 2)
        for page_no in range(first, last + 1):
            if page_no in self._preview_loaded:
                continue
            try:
                page = self.controller.document.load_page(page_no)
                rect = page.rect
                thumb_w, thumb_h = 124.0, 160.0
                scale = min(thumb_w / max(1.0, rect.width),
                            thumb_h / max(1.0, rect.height))
                pix = page.get_pixmap(
                    matrix=fitz.Matrix(scale, scale),
                    colorspace=fitz.csRGB,
                    alpha=False
                )
                image = QImage(
                    pix.samples, pix.width, pix.height, pix.stride,
                    QImage.Format_RGB888
                ).copy()
                thumb = QPixmap.fromImage(image).scaled(
                    QSize(132, 170),
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation
                )
                item = self._preview_items[page_no]
                item.setIcon(QIcon(thumb))
                item.setText(f"第 {page_no + 1} 页")
                self._preview_loaded.add(page_no)
            except Exception as exc:
                item = self._preview_items[page_no]
                item.setText(f"第 {page_no + 1} 页\n预览失败")
                item.setToolTip(str(exc))
                self._preview_loaded.add(page_no)

    def sync_preview_selection(self):
        page_no = self.controller.state.page_index
        if not (0 <= page_no < len(self._preview_items)):
            return
        item = self._preview_items[page_no]
        self.preview_list.setCurrentItem(item)
        if page_no != self._preview_last_page:
            self._preview_last_page = page_no
            if self.preview_dock.isVisible():
                self.preview_list.scrollToItem(
                    item, QListWidget.PositionAtCenter
                )
                self._schedule_preview_load()

    def _add_shortcut(self, sequence, callback, context=Qt.WindowShortcut):
        """注册独立于工具栏的快捷键；工具栏隐藏时仍由控制窗口接收。"""
        shortcut = QShortcut(QKeySequence(sequence), self)
        shortcut.setContext(context)
        shortcut.activated.connect(callback)
        self._shortcuts.append(shortcut)
        return shortcut

    def _add_action(
        self,
        toolbar,
        title,
        shortcut,
        callback
    ):
        action = QAction(title, self)
        # QAction 只负责按钮点击；快捷键独立注册，避免工具栏隐藏后失效。
        action.setShortcut(QKeySequence())
        action.triggered.connect(callback)
        toolbar.addAction(action)
        if shortcut:
            self._add_shortcut(shortcut, callback)
        return action

    def exit_current_tool(self):
        """全局 Esc：退出画笔/当前工具，即使焦点在预览面板也有效。"""
        self.canvas._selecting = False
        self.canvas._selection_start = None
        self.canvas._selection_current = None
        self.canvas._selection_pdf_start = None
        self.controller.exit_pen_mode()
        self.canvas.update()

    def update_color_action(self):
        """让操作栏颜色按钮的色块始终反映当前标注颜色。"""
        color = QColor(self.controller.pen_color)
        swatch = QPixmap(18, 18)
        swatch.fill(color)
        self.color_action.setIcon(QIcon(swatch))
        self.color_action.setText(f"颜色 {color.name().upper()}")
        self.color_action.setToolTip(f"当前标注颜色：{color.name().upper()}，点击更改")

    def choose_annotation_color(self):
        color = QColorDialog.getColor(QColor(self.controller.pen_color), self, "选择标注颜色")
        if color.isValid():
            self.controller.set_pen_color(color)
            self.update_color_action()

    # --------------------------------------------------------
    # 展示窗口开关
    # --------------------------------------------------------

    @staticmethod
    def _niri_json(*args):
        try:
            result = subprocess.run(["niri", "msg", "--json", *args],
                                    capture_output=True, text=True, timeout=1.5, check=True)
            return json.loads(result.stdout)
        except Exception:
            return None

    @staticmethod
    def _list_payload(payload, key):
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            value = payload.get(key)
            if isinstance(value, list):
                return value
            if isinstance(value, dict):
                return [dict(v, name=k) if isinstance(v, dict) else v for k, v in value.items()]
        return []

    def _outputs_from_payload(self, payload):
        if isinstance(payload, dict):
            value = payload.get("outputs", payload)
            if isinstance(value, dict):
                return [dict(info, name=name) for name, info in value.items()
                        if isinstance(info, dict)]
            if isinstance(value, list):
                return value
        return self._list_payload(payload, "outputs")

    def _niri_outputs(self):
        return self._outputs_from_payload(self._niri_json("outputs"))

    def _on_qt_screen_added(self, _screen):
        # Qt 通知可能早于 niri IPC 完成输出注册，分阶段重查。
        for delay in (250, 700, 1400):
            QTimer.singleShot(delay, self._check_display_hotplug)

    def _on_qt_screen_removed(self, _screen):
        # 屏幕移除时延迟查询，避免读到 niri 正在更新的中间状态。
        for delay in (250, 700, 1400):
            QTimer.singleShot(delay, self._check_display_hotplug)

    def _read_output_signature(self):
        """读取输出名和逻辑几何；None 表示 niri 查询暂时失败，不能误判为拔屏。"""
        payload = self._niri_json("outputs")
        if payload is None:
            return None
        outputs = self._outputs_from_payload(payload)
        signature = []
        for output in outputs:
            if not isinstance(output, dict):
                continue
            name = output.get("name")
            logical = output.get("logical") or {}
            signature.append((
                name,
                logical.get("x"), logical.get("y"),
                logical.get("width"), logical.get("height"),
            ))
        return tuple(sorted(signature, key=lambda item: str(item[0])))

    def _check_display_hotplug(self):
        """动态监测输出变化；重连时强制重新迁移，避免展示窗留在控制屏。"""
        signature = self._read_output_signature()
        if signature is None:
            return  # IPC 短暂失败时保留上次状态，不把它当作拔屏。

        topology_changed = signature != self._last_output_signature
        if topology_changed:
            self._last_output_signature = signature

        outputs = self._niri_outputs()
        self._refresh_control_output_name(outputs)
        external = self.available_external_output()

        if external is None:
            if topology_changed:
                # 外屏断开后保留“需要重新迁移”标记；即使展示窗口隐藏，
                # 下次 M 打开时也不能沿用断开前的输出记录。
                self.presenter_generation += 1
                self.presenter_needs_rehome = True
                actual_fullscreen = self._sync_presenter_fullscreen_state()
                if self.presenter.isVisible() and (actual_fullscreen is True or
                                                   (actual_fullscreen is None and self.presenter_niri_fullscreen)):
                    self._unset_presenter_fullscreen()
                self.presenter_niri_fullscreen = False
                self.presenter_output_name = None
                if self.presenter.isVisible():
                    self._show_presenter_on_control_screen()
                    self.presenter_visible = True
                    QTimer.singleShot(80, self._restore_control_focus)
                self.show_message("检测到外接屏断开；展示窗口已回到控制屏，可继续用 M 开关")
            return

        # 拔屏期间窗口可能被隐藏；重新接入后仍保留迁移请求，直到实际 IPC 成功。
        needs_rehome = (topology_changed or self.presenter_needs_rehome
                        or self.presenter_output_name != external)
        if self.presenter.isVisible() and needs_rehome:
            self.presenter_generation += 1
            generation = self.presenter_generation
            actual_fullscreen = self._sync_presenter_fullscreen_state()
            if actual_fullscreen is True:
                self._unset_presenter_fullscreen()

            target_screen = self._qt_screen_for_output(external)
            target_geometry = target_screen.availableGeometry() if target_screen else None
            self.presenter.show_on_screen(
                target_geometry, fullscreen=False, target_screen=target_screen
            )
            self.presenter_visible = True
            self.presenter_output_name = None
            self.presenter_needs_rehome = True
            QTimer.singleShot(180, lambda: self._move_presenter_with_niri(
                external, generation=generation, force_move=True
            ))
            self.show_message(f"检测到显示器布局变化，展示窗口正在切换到 {external}")
        elif topology_changed:
            self.presenter_needs_rehome = True
            self.show_message("显示器连接状态已更新；下次打开展示窗口时将重新定位")

    def _focused_output_name(self):
        payload = self._niri_json("focused-output")
        if isinstance(payload, dict):
            value = payload.get("focused_output", payload)
            if isinstance(value, dict):
                return value.get("name")
        return None

    def _qt_screen_for_output(self, output_name):
        """按 niri 输出名查找当前有效的 Qt 屏幕对象；不缓存 QScreen。"""
        app = QApplication.instance()
        if app is None or not output_name:
            return None
        return next((screen for screen in app.screens()
                     if screen.name() == output_name), None)

    def available_external_output(self):
        outputs = self._niri_outputs()
        if len(outputs) < 2:
            return None
        # 每次查找外屏前，按控制窗口当前位置校正控制输出名；
        # 防止断开/单屏操作/重新接入后仍沿用旧输出名。
        control_name = self._refresh_control_output_name(outputs)
        names = [o.get("name") for o in outputs if isinstance(o, dict) and o.get("name")]
        if control_name not in names:
            control_name = self._focused_output_name()
        if control_name not in names:
            control_name = self.control_screen_name
        if control_name not in names and len(names) == 2:
            # 最后兜底：若控制输出无法从窗口几何判断，按 Qt 当前控制屏名称匹配。
            screen = self._live_control_screen()
            if screen is not None and screen.name() in names:
                control_name = screen.name()
        return next((name for name in names if name != control_name), None)

    def _find_niri_window(self, title):
        payload = self._niri_json("windows")
        windows = self._list_payload(payload, "windows")
        if not windows and isinstance(payload, dict):
            windows = [v for v in payload.values() if isinstance(v, dict)]
        for window in windows:
            if isinstance(window, dict) and window.get("title") == title:
                return window
        return None

    def _find_niri_window_id(self, title):
        window = self._find_niri_window(title)
        return window.get("id") if window else None

    def _sync_presenter_fullscreen_state(self, output_name=None):
        """niri 26.04 的 windows JSON 不含 is_fullscreen，改用窗口布局尺寸判断。"""
        window = self._find_niri_window("PDF Presenter - 展示窗口")
        if window is None:
            return None
        actual = window.get("is_fullscreen")
        if isinstance(actual, bool):
            self.presenter_niri_fullscreen = actual
            return actual
        layout = window.get("layout") or {}
        size = layout.get("tile_size") or layout.get("window_size")
        if not (isinstance(size, (list, tuple)) and len(size) >= 2):
            return None
        try:
            ww, wh = float(size[0]), float(size[1])
        except (TypeError, ValueError):
            return None
        if ww <= 0 or wh <= 0:
            return None
        outputs = self._niri_outputs()
        target = next((o for o in outputs if isinstance(o, dict)
                       and o.get("name") == output_name), None) if output_name else None
        for output in ([target] if target else outputs):
            if not isinstance(output, dict):
                continue
            logical = output.get("logical") or {}
            try:
                ow, oh = float(logical.get("width", 0)), float(logical.get("height", 0))
            except (TypeError, ValueError):
                continue
            if ow > 0 and oh > 0 and abs(ww - ow) <= 2 and abs(wh - oh) <= 2:
                self.presenter_niri_fullscreen = True
                return True
        self.presenter_niri_fullscreen = False
        return False

    def _refresh_control_output_name(self, outputs=None):
        """根据控制窗口当前位置刷新控制输出，避免单屏运行后沿用过期屏幕名。"""
        outputs = outputs if outputs is not None else self._niri_outputs()
        if not outputs:
            return self.control_output_name
        geom = self.frameGeometry()
        cx = geom.x() + geom.width() // 2
        cy = geom.y() + geom.height() // 2
        for output in outputs:
            if not isinstance(output, dict):
                continue
            logical = output.get("logical") or {}
            try:
                ox, oy = int(logical.get("x", 0)), int(logical.get("y", 0))
                ow, oh = int(logical.get("width", 0)), int(logical.get("height", 0))
            except (TypeError, ValueError):
                continue
            if ow > 0 and oh > 0 and ox <= cx < ox + ow and oy <= cy < oy + oh:
                self.control_output_name = output.get("name")
                return self.control_output_name
        names = [o.get("name") for o in outputs if isinstance(o, dict) and o.get("name")]
        if self.control_output_name not in names:
            screen = self._live_control_screen()
            if screen is not None:
                match = next((o.get("name") for o in outputs
                              if isinstance(o, dict) and o.get("name") == screen.name()), None)
                if match:
                    self.control_output_name = match
            if self.control_output_name not in names and len(names) == 1:
                self.control_output_name = names[0]
        return self.control_output_name

    def _move_presenter_with_niri(self, output_name, attempt=0, generation=None, force_move=False):
        if generation is None:
            generation = self.presenter_generation
        if generation != self.presenter_generation or not self.presenter.isVisible() or not output_name:
            return
        # 目标屏可能在延迟任务执行前被拔掉；先重新读取 niri 输出，
        # 不对已经消失的输出执行移动/全屏命令。
        live_names = {o.get("name") for o in self._niri_outputs() if isinstance(o, dict)}
        if output_name not in live_names:
            # 外屏拔除后，若 niri 仍保留全屏状态，先切回普通窗口再回退控制屏。
            self.presenter_needs_rehome = True
            if self.presenter_niri_fullscreen:
                self._unset_presenter_fullscreen()
            self.presenter_output_name = None
            self._show_presenter_on_control_screen()
            self.show_message("外接屏已断开，展示窗口已回到控制屏")
            return
        window_id = self._find_niri_window_id("PDF Presenter - 展示窗口")
        if window_id is None:
            if attempt < 20:
                QTimer.singleShot(100, lambda: self._move_presenter_with_niri(
                    output_name, attempt + 1, generation, force_move))
            else:
                self.presenter_needs_rehome = True
                self.show_message("niri 未识别展示窗口，请检查 niri msg --json windows")
            return
        try:
            # 同一输出上隐藏后重新显示，不再重复 move-window-to-monitor。
            # 尤其不要在已经全屏的窗口上反复执行移动动作。
            if force_move or self.presenter_output_name != output_name:
                subprocess.run(["niri", "msg", "action", "move-window-to-monitor",
                                "--id", str(window_id), output_name],
                               capture_output=True, text=True, timeout=2, check=True)
                self.presenter_output_name = output_name
            self.presenter_needs_rehome = False

            # niri 默认会聚焦新建的顶层窗口；如果用户启用了
            # warp-mouse-to-focus，鼠标也会随焦点移动。普通 Wayland 客户端
            # 无法禁止合成器的这项策略，因此在窗口映射并移到目标屏后，
            # 通过 niri IPC 将焦点交还给控制窗口。这里只调用 niri，不调用
            # Qt activateWindow()/setFocus()，避免客户端再次请求激活。
            self._restore_control_focus()

            # 等待 Qt 完成窗口映射、输出迁移及初始状态同步后，再让 niri 全屏。
            # 延迟稍长，避免 Qt 的迟到 normal-state 请求覆盖全屏状态。
            QTimer.singleShot(400, lambda: self._set_presenter_fullscreen(
                window_id, output_name, generation))
        except Exception as exc:
            if attempt < 8:
                # 热插拔后 niri 可能先更新输出列表、稍后才完成窗口/输出布局更新。
                # 对同一代迁移任务做有限重试，避免一次 IPC 竞态就停留在内屏。
                QTimer.singleShot(250, lambda: self._move_presenter_with_niri(
                    output_name, attempt + 1, generation, True))
            else:
                self.presenter_needs_rehome = True
                self.show_message(f"移动展示窗口失败（已重试）：{exc}")

    def _restore_control_focus(self):
        """将焦点交还给控制窗口；不调用 Qt activateWindow/setFocus。"""
        window_id = getattr(self, "control_window_id", None)
        if window_id is None:
            # 启动时若第一次窗口列表查询过早，现场重新按控制窗口标题查找。
            window_id = self._find_niri_window_id(self.windowTitle())
            if window_id is not None:
                self.control_window_id = window_id
        if window_id is None:
            return False
        try:
            result = subprocess.run(
                ["niri", "msg", "action", "focus-window", "--id", str(window_id)],
                capture_output=True, text=True, timeout=1.0, check=True
            )
            return result.returncode == 0
        except Exception:
            return False

    def _live_control_screen(self):
        # 每次回退时重新查询 QApplication.screens()，绝不复用拔插前的 QScreen。
        app = QApplication.instance()
        if app is None:
            return None
        screens = list(app.screens())
        if not screens:
            return None
        selected = next((sc for sc in screens
                         if self.control_screen_name and sc.name() == self.control_screen_name), None)
        if selected is None:
            selected = app.primaryScreen() or screens[0]
        return selected

    def _live_control_geometry(self):
        screen = self._live_control_screen()
        return screen.availableGeometry() if screen is not None else None

    def _show_presenter_on_control_screen(self):
        """将展示窗口绑定到当前有效的控制屏，兼容外屏热拔插后的 Qt 屏幕对象变化。"""
        screen = self._live_control_screen()
        geometry = screen.availableGeometry() if screen is not None else None
        self.presenter.show_on_screen(
            geometry, fullscreen=False, target_screen=screen
        )

    def _set_presenter_fullscreen(self, window_id, output_name, generation=None):
        """仅在首次进入外屏展示时切换全屏；后续 hide/show 保留 niri 状态。"""
        if generation is not None and generation != self.presenter_generation:
            return False
        if not self.presenter.isVisible():
            return False
        # 先同步 niri 实际状态，防止热插拔/单屏期间 compositor 自动调整状态后，
        # 本地布尔值与 niri 不一致，导致 toggle 方向相反。
        actual_fullscreen = self._sync_presenter_fullscreen_state(output_name)
        if actual_fullscreen is True:
            self._restore_control_focus()
            return True
        if actual_fullscreen is None and self.presenter_niri_fullscreen:
            self._restore_control_focus()
            return True
        try:
            subprocess.run(
                ["niri", "msg", "action", "fullscreen-window", "--id", str(window_id)],
                capture_output=True, text=True, timeout=2, check=True
            )
            self._restore_control_focus()
            QTimer.singleShot(500, lambda: self._verify_presenter_fullscreen(
                window_id, output_name, generation))
            self.show_message(f"展示窗口已请求移至 {output_name} 并全屏")
            return True
        except Exception as exc:
            self.show_message(f"设置展示窗口全屏失败：{exc}")
            return False

    def _verify_presenter_fullscreen(self, window_id, output_name, generation=None):
        if generation is not None and generation != self.presenter_generation:
            return
        if not self.presenter.isVisible():
            return
        actual = self._sync_presenter_fullscreen_state(output_name)
        if actual is True:
            self.presenter_niri_fullscreen = True
            self.show_message(f"展示窗口已在 {output_name} 全屏")
        elif actual is False:
            self.presenter_niri_fullscreen = False
            self.presenter_needs_rehome = True
            self.show_message("展示窗口尚未全屏；已校正状态，下次切换时将重新迁移")

    def _unset_presenter_fullscreen(self):
        """通过同一个 toggle 动作退出全屏；niri 26.04 没有 unset 专用动作。"""
        actual_fullscreen = self._sync_presenter_fullscreen_state()
        if actual_fullscreen is False:
            self.presenter_niri_fullscreen = False
            return True
        if actual_fullscreen is None and not self.presenter_niri_fullscreen:
            return True
        window_id = self._find_niri_window_id("PDF Presenter - 展示窗口")
        if window_id is None:
            # 显示器热拔插时，niri 可能已重建/移除窗口记录；清除陈旧标记，
            # 不让后续 M 在单屏模式下被过期的全屏状态卡住。
            self.presenter_niri_fullscreen = False
            self.presenter_output_name = None
            return True
        try:
            subprocess.run(
                ["niri", "msg", "action", "fullscreen-window", "--id", str(window_id)],
                capture_output=True, text=True, timeout=2, check=True
            )
            self.presenter_niri_fullscreen = False
            return True
        except Exception as exc:
            # 外屏变化期间 niri 可能拒绝对已迁移窗口执行 toggle；放弃旧状态，
            # 允许展示窗口回退到控制屏，后续热插拔检测会重新设置全屏。
            self.presenter_niri_fullscreen = False
            self.presenter_output_name = None
            self.show_message(f"显示器变化期间已重置展示窗口全屏状态：{exc}")
            return True

    def show_presenter_window(self, startup=False):
        self.presenter_generation += 1
        generation = self.presenter_generation
        output_name = self.available_external_output()
        if output_name:
            # 关键：在展示窗口首次映射前，先将 Qt 原生窗口指定到外屏。
            # 这样正常情况下窗口从一开始就在外屏，不会先出现在控制屏抢焦点。
            target_screen = self._qt_screen_for_output(output_name)
            target_geometry = target_screen.availableGeometry() if target_screen else None
            self.presenter.show_on_screen(target_geometry, fullscreen=False,
                                           target_screen=target_screen)
            self.presenter_visible = True
            self.update_presenter_button()
            # Qt/Wayland 对 setScreen 的执行因合成器而异；映射后再用 niri
            # IPC 校正输出并全屏。缩短等待，避免窗口在错误输出停留。
            # 每次 M 打开展示窗口都重新用 niri 指定目标输出。
            # hide/show 后 Qt Wayland surface 可能重新映射到控制屏，不能只信任缓存输出名。
            QTimer.singleShot(220, lambda: self._move_presenter_with_niri(
                output_name, generation=generation, force_move=True))
            if startup:
                self.show_message(f"检测到外接屏 {output_name}，正在启动展示窗口")
            return
        if startup:
            # 单屏首次启动时展示端保持隐藏。
            self.presenter.hide()
            self.presenter_visible = False
            self.update_presenter_button()
            return
        # 单屏回退时才需要退出之前在外屏使用的全屏状态。
        if self.presenter_niri_fullscreen:
            if not self._unset_presenter_fullscreen():
                return
        self.presenter_output_name = None
        self.presenter_needs_rehome = True
        self._show_presenter_on_control_screen()
        self.presenter_visible = True
        self.update_presenter_button()
        QTimer.singleShot(40, self._restore_control_focus)
        self.show_message("未检测到外接屏，展示窗口已在控制屏打开")

    def toggle_presenter(self):
        if self.presenter.isVisible():
            # 只隐藏 Qt 窗口，不切换 niri 全屏状态。
            # niri 的 fullscreen-window 是 toggle；若关闭时切回普通状态，
            # 再打开时又必须 toggle，极易因延迟任务/状态不同步而反向切换。
            # 保留当前全屏状态，下一次 show 时复用，不再重复调用 fullscreen-window。
            self.presenter_generation += 1  # 使尚未执行的延迟任务失效
            self.presenter.hide()
            self.presenter_visible = False
            self.show_message("展示窗口已关闭（M）")
            self.update_presenter_button()
            # 隐藏展示窗口后把 niri 焦点交还控制端，确保下一次按 M
            # 仍由控制端接收；不调用 Qt activateWindow，避免额外抢焦点。
            QTimer.singleShot(60, self._restore_control_focus)
        else:
            self.show_presenter_window(startup=False)

    def update_presenter_button(self):
        if self.presenter.isVisible():
            self.presenter_action.setText("关闭展示窗口 M")
        else:
            self.presenter_action.setText("打开展示窗口 M")

    # --------------------------------------------------------
    # 状态栏
    # --------------------------------------------------------

    def show_message(self, message):
        self.statusBar().showMessage(
            message,
            3000
        )

    def sync_controls(self):
        value = (
            self.controller.state.page_index + 1
        )

        if self.page_spin.value() != value:
            self.page_spin.blockSignals(True)

            self.page_spin.setValue(value)

            self.page_spin.blockSignals(False)

        mode = (
            "连续缩放模式"
            if self.controller.is_zoomed
            else "全页模式"
        )

        pen = (
            "画笔开启"
            if self.controller.pen_enabled
            else "画笔关闭"
        )

        zoom = self.controller.state.zoom

        self.setWindowTitle(
            f"PDF Presenter - {Path(self.controller.pdf_path).name if self.controller.pdf_path else '未打开文档'} - "
            f"{value}/{self.controller.page_count} 页 - {zoom:.2f}×"
        )

        self.statusBar().showMessage(
            f"{mode}    "
            f"缩放：{zoom:.2f}×    "
            f"页码：{value}/{self.controller.page_count}    "
            f"{pen}    "
            f"框选：{'开启' if self.controller.select_mode else '关闭'}    "
            f"K上一页 J下一页 Z放大 X缩小 V适合页面    "
            f"M 展示窗口开关    "
            f"B 画笔    R矩形 C圆形 A星形 L直线 W箭头 N数字标 T文字 Ctrl+F填充    "
            f"S框选    Esc退出当前工具    "
            f"Q 退出程序"
        )

        # 同步工具栏按钮的按下状态，不触发二次切换
        self.select_action.blockSignals(True)
        self.select_action.setChecked(
            self.controller.select_mode
        )
        self.select_action.blockSignals(False)

        self.fill_action.blockSignals(True)
        self.fill_action.setChecked(self.controller.fill_enabled)
        self.fill_action.blockSignals(False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._schedule_preview_load()

    def closeEvent(self, event):
        self.presenter.close()
        QApplication.instance().quit()
        event.accept()


# ============================================================
# 启动文档选择界面
# ============================================================

class PdfOpenDialog(QDialog):
    """无命令行参数启动时，允许浏览或直接输入 PDF 路径。"""

    open_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PDF Presenter - 打开文档")
        self.setMinimumWidth(620)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)

        title = QLabel("打开 PDF 文档")
        title.setStyleSheet("font-size:20px;font-weight:600;")
        layout.addWidget(title)

        hint = QLabel("选择本地 PDF 文件，或直接输入 / 粘贴 PDF 文件完整路径。")
        hint.setStyleSheet("color:#888;")
        layout.addWidget(hint)

        path_row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("例如：/home/user/Documents/presentation.pdf")
        self.path_edit.setClearButtonEnabled(True)
        self.path_edit.returnPressed.connect(self._request_open)
        path_row.addWidget(self.path_edit, 1)

        browse_button = QPushButton("浏览…")
        browse_button.clicked.connect(self._browse)
        path_row.addWidget(browse_button)
        layout.addLayout(path_row)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        self.open_button = QPushButton("打开文档")
        self.open_button.setDefault(True)
        self.open_button.clicked.connect(self._request_open)
        self.open_button.setStyleSheet(
            "QPushButton { background:#00ac89; color:white; padding:7px 22px; "
            "border:0; border-radius:4px; font-weight:600; }"
            "QPushButton:hover { background:#009879; }"
        )
        button_row.addWidget(self.open_button)
        layout.addLayout(button_row)

        self.path_edit.setFocus()

    def _browse(self):
        current = self.path_edit.text().strip()
        start_dir = str(Path(current).expanduser().parent) if current else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 PDF 文件", start_dir, "PDF 文件 (*.pdf);;所有文件 (*)"
        )
        if path:
            self.path_edit.setText(path)
            self._request_open()

    def _request_open(self):
        path = self.path_edit.text().strip()
        if not path:
            QMessageBox.information(self, "请选择文档", "请先选择 PDF 文件，或输入文档完整路径。")
            self.path_edit.setFocus()
            return
        self.open_requested.emit(path)


# ============================================================
# 程序入口
# ============================================================

def start_document(pdf_path, app, no_presenter=False, parent=None):
    """打开 PDF 并创建原有双屏演示窗口。失败时保留启动选择界面。"""
    pdf_path = str(Path(pdf_path).expanduser().resolve())

    if not Path(pdf_path).is_file():
        QMessageBox.critical(parent, "无法打开 PDF", f"文件不存在：\n{pdf_path}")
        return False

    try:
        document = fitz.open(pdf_path)

        if document.is_encrypted:
            document.close()
            QMessageBox.critical(parent, "无法打开 PDF", "PDF 已加密，请先解除密码保护。")
            return False

        if len(document) == 0:
            document.close()
            QMessageBox.critical(parent, "无法打开 PDF", "PDF 没有页面。")
            return False

    except Exception as exc:
        QMessageBox.critical(parent, "无法打开 PDF", str(exc))
        return False

    controller = PresentationController(document, pdf_path)
    presenter = PresenterWindow(controller)
    control = ControlWindow(controller, pdf_path, presenter)

    # 控制窗口留在启动屏；展示窗口跨屏由 niri IPC 管理。
    launch_screen = app.screenAt(QCursor.pos()) or app.primaryScreen()
    if launch_screen is not None:
        control.control_screen_name = launch_screen.name()
        control.control_screen_geometry = launch_screen.availableGeometry()
        area = launch_screen.availableGeometry()
        control.move(
            area.x() + max(0, (area.width() - control.width()) // 2),
            area.y() + max(0, (area.height() - control.height()) // 2),
        )
    control.show()

    def capture_control_target():
        # 控制输出由控制窗口当前屏幕确定，避免鼠标恰好位于外屏时误判。
        outputs = control._niri_outputs()
        geom = control.frameGeometry()
        cx = geom.x() + geom.width() // 2
        cy = geom.y() + geom.height() // 2
        for output in outputs:
            logical = output.get("logical") or {}
            ox, oy = logical.get("x", 0), logical.get("y", 0)
            ow, oh = logical.get("width", 0), logical.get("height", 0)
            if ow > 0 and oh > 0 and ox <= cx < ox + ow and oy <= cy < oy + oh:
                control.control_output_name = output.get("name")
                break
        if not control.control_output_name:
            control.control_output_name = control.control_screen_name or control._focused_output_name()
        control.control_window_id = control._find_niri_window_id(control.windowTitle())
        if control.control_window_id is None:
            QTimer.singleShot(180, capture_control_target)

    QTimer.singleShot(180, capture_control_target)

    if not no_presenter:
        QTimer.singleShot(600, lambda: control.show_presenter_window(startup=True))

    control.canvas.setFocus()
    return True


def main():
    parser = argparse.ArgumentParser(description="PDF Presenter V0.7-3")
    parser.add_argument("pdf", nargs="?", help="PDF 文件路径")
    parser.add_argument(
        "--no-presenter", action="store_true", help="启动时不显示展示窗口"
    )
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("PDF Presenter")

    if args.pdf:
        start_document(args.pdf, app, no_presenter=args.no_presenter)
        return app.exec()

    # 不强制启动时选择文档：先进入控制端主界面，再用“文档 O”打开 PDF。
    # 用一页临时空白文档初始化画布；用户打开正式 PDF 后会原位替换它。
    blank = fitz.open()
    blank.new_page(width=595, height=842)
    controller = PresentationController(blank, "")
    presenter = PresenterWindow(controller)
    control = ControlWindow(controller, "", presenter)
    control.presenter_action.setEnabled(False)
    control.show()

    launch_screen = app.screenAt(QCursor.pos()) or app.primaryScreen()
    if launch_screen is not None:
        control.control_screen_name = launch_screen.name()
        control.control_screen_geometry = launch_screen.availableGeometry()
        area = launch_screen.availableGeometry()
        control.move(
            area.x() + max(0, (area.width() - control.width()) // 2),
            area.y() + max(0, (area.height() - control.height()) // 2),
        )

    def capture_empty_control_target():
        outputs = control._niri_outputs()
        geom = control.frameGeometry()
        cx = geom.x() + geom.width() // 2
        cy = geom.y() + geom.height() // 2
        for output in outputs:
            logical = output.get("logical") or {}
            ox, oy = logical.get("x", 0), logical.get("y", 0)
            ow, oh = logical.get("width", 0), logical.get("height", 0)
            if ow > 0 and oh > 0 and ox <= cx < ox + ow and oy <= cy < oy + oh:
                control.control_output_name = output.get("name")
                break
        if not control.control_output_name:
            control.control_output_name = control.control_screen_name or control._focused_output_name()
        control.control_window_id = control._find_niri_window_id(control.windowTitle())
        if control.control_window_id is None:
            QTimer.singleShot(180, capture_empty_control_target)

    QTimer.singleShot(180, capture_empty_control_target)
    control.canvas.setFocus()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

