"""Карта: плитки, пересчёт координат, ПС и ЛЭП на карте."""

import io
import math
import os
import queue
import tkinter as tk
import urllib.request
from tkinter import messagebox

try:
    from PIL import Image, ImageTk

    HAS_PIL = True
except ImportError:
    HAS_PIL = False
    Image = None
    ImageTk = None

from grid_substation_cad.core.constants import voltage_color
from grid_substation_cad.render.styles import MAP_BACKGROUND, line_width_for
from grid_substation_cad.ui import theme


class MapViewMixin:
    """Часть MainWindow. Карта: плитки, пересчёт координат, ПС и ЛЭП на карте."""

    def geo_to_canvas(self, lat, lon):
        if self.project.map_live:
            px, py = self.latlon_to_tile_pixels(lat, lon, self.project.map_zoom)
            cx, cy = self.latlon_to_tile_pixels(
                self.project.map_center["lat"],
                self.project.map_center["lon"],
                self.project.map_zoom,
            )
            cw = self.canvas_map.winfo_width() or 900
            ch = self.canvas_map.winfo_height() or 600
            return cw // 2 + px - cx, ch // 2 + py - cy
        if self.project.map_bounds:
            west = self.project.map_bounds["west"]
            east = self.project.map_bounds["east"]
            south = self.project.map_bounds["south"]
            north = self.project.map_bounds["north"]
            cx = (west + east) / 2
            cy = (south + north) / 2
            half_lon = (east - west) / (2 * self.map_zoom_level)
            half_lat = (north - south) / (2 * self.map_zoom_level)
            min_lon, max_lon = cx - half_lon, cx + half_lon
            min_lat, max_lat = cy - half_lat, cy + half_lat
        elif self.project.substations:
            lats = [s.pos_map["lat"] for s in self.project.substations]
            lons = [s.pos_map["lon"] for s in self.project.substations]
            min_lat, max_lat = min(lats), max(lats)
            min_lon, max_lon = min(lons), max(lons)
            lat_margin = max(0.08, (max_lat - min_lat) * 0.25) / self.map_zoom_level
            lon_margin = max(0.08, (max_lon - min_lon) * 0.25) / self.map_zoom_level
            min_lat -= lat_margin
            max_lat += lat_margin
            min_lon -= lon_margin
            max_lon += lon_margin
        else:
            min_lat, max_lat = 43.138949, 43.338949
            min_lon, max_lon = 76.739709, 77.039709

        cw = self.canvas_map.winfo_width() or 900
        ch = self.canvas_map.winfo_height() or 600
        padding = 70

        lon_span = max_lon - min_lon if max_lon > min_lon else 1.0
        lat_span = max_lat - min_lat if max_lat > min_lat else 1.0

        x = padding + (lon - min_lon) / lon_span * (cw - 2 * padding)
        y = ch - padding - (lat - min_lat) / lat_span * (ch - 2 * padding)

        return x, y

    def canvas_to_geo(self, x, y):
        if self.project.map_live:
            cw = self.canvas_map.winfo_width() or 900
            ch = self.canvas_map.winfo_height() or 600
            cx, cy = self.latlon_to_tile_pixels(
                self.project.map_center["lat"],
                self.project.map_center["lon"],
                self.project.map_zoom,
            )
            px = cx + x - cw // 2
            py = cy + y - ch // 2
            lat, lon = self.tile_pixels_to_latlon(px, py, self.project.map_zoom)
            return round(lat, 6), round(lon, 6)
        if self.project.map_bounds:
            west = self.project.map_bounds["west"]
            east = self.project.map_bounds["east"]
            south = self.project.map_bounds["south"]
            north = self.project.map_bounds["north"]
            cx = (west + east) / 2
            cy = (south + north) / 2
            half_lon = (east - west) / (2 * self.map_zoom_level)
            half_lat = (north - south) / (2 * self.map_zoom_level)
            min_lon, max_lon = cx - half_lon, cx + half_lon
            min_lat, max_lat = cy - half_lat, cy + half_lat
        elif self.project.substations:
            lats = [s.pos_map["lat"] for s in self.project.substations]
            lons = [s.pos_map["lon"] for s in self.project.substations]
            min_lat, max_lat = min(lats), max(lats)
            min_lon, max_lon = min(lons), max(lons)
            lat_margin = max(0.08, (max_lat - min_lat) * 0.25) / self.map_zoom_level
            lon_margin = max(0.08, (max_lon - min_lon) * 0.25) / self.map_zoom_level
            min_lat -= lat_margin
            max_lat += lat_margin
            min_lon -= lon_margin
            max_lon += lon_margin
        else:
            min_lat, max_lat = 43.138949, 43.338949
            min_lon, max_lon = 76.739709, 77.039709

        cw = self.canvas_map.winfo_width() or 900
        ch = self.canvas_map.winfo_height() or 600
        padding = 70

        lon_span = max_lon - min_lon if max_lon > min_lon else 1.0
        lat_span = max_lat - min_lat if max_lat > min_lat else 1.0

        lon = min_lon + (x - padding) / (cw - 2 * padding) * lon_span
        lat = min_lat + (ch - padding - y) / (ch - 2 * padding) * lat_span

        return round(lat, 5), round(lon, 5)

    def latlon_to_tile_pixels(self, lat, lon, zoom):
        lat = max(-85.05112878, min(85.05112878, float(lat)))
        lon = max(-180.0, min(180.0, float(lon)))
        scale = 256 * (2**zoom)
        x = (lon + 180.0) / 360.0 * scale
        lat_rad = math.radians(lat)
        y = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * scale
        return x, y

    def tile_pixels_to_latlon(self, px, py, zoom):
        scale = 256 * (2**zoom)
        lon = px / scale * 360.0 - 180.0
        lat_rad = math.atan(math.sinh(math.pi * (1.0 - 2.0 * py / scale)))
        return math.degrees(lat_rad), lon

    def enable_live_map(self, provider="google_earth", select_tab=True):
        if not HAS_PIL:
            messagebox.showerror(
                "Google Карта",
                "Для живой карты требуется модуль Pillow:\npip install pillow",
            )
            return

        if self.project.substations:
            lats = [s.pos_map["lat"] for s in self.project.substations]
            lons = [s.pos_map["lon"] for s in self.project.substations]
            center_lat = sum(lats) / len(lats)
            center_lon = sum(lons) / len(lons)
        else:
            center_lat = 43.238949
            center_lon = 76.889709

        self.project.map_live = True
        self.project.map_provider = provider
        if hasattr(self, "map_layer_var"):
            self.map_layer_var.set(provider)
        self.project.map_center = {"lat": center_lat, "lon": center_lon}
        self.project.map_zoom = max(3, min(20, int(self.project.map_zoom)))
        self.project.map_image_path = None
        self.map_zoom_level = 1.0
        if select_tab:
            self.notebook.select(self.tab_map)
        self.redraw_map()
        self.set_status("Google карта загружается...")

    def set_map_layer(self, provider):
        """Смена слоя без сдвига: центр и масштаб карты остаются прежними."""
        if not self.project.map_live:
            self.enable_live_map(provider, select_tab=False)
            return
        self.project.map_provider = provider
        self.map_layer_var.set(provider)
        self.redraw_map()

    def get_google_tile_url(self, provider, x, y, zoom):
        # Четыре сервера плиток по очереди: загрузка идёт параллельно и быстрее.
        layer = {"google_satellite": "s", "google_earth": "y"}.get(provider, "m")
        return f"https://mt{(x + y) % 4}.google.com/vt/lyrs={layer}&x={x}&y={y}&z={zoom}"

    def schedule_map_redraw(self, delay=80):
        """Одна перерисовка карты после паузы, если открыта вкладка Карта."""
        if getattr(self, "_map_redraw_job", None):
            self.root.after_cancel(self._map_redraw_job)
        self._map_redraw_job = self.root.after(delay, self._run_map_redraw)

    def _run_map_redraw(self):
        self._map_redraw_job = None
        try:
            on_map = self.notebook.tab(self.notebook.select(), "text") == "Карта"
        except tk.TclError:
            on_map = False
        if on_map and self.canvas_map.winfo_width() > 50:
            self.redraw_map()

    def _poll_map_tiles(self):
        """Забирает плитки из очереди потоков; при автообновлении карта дорисовывается сама."""
        loaded = False
        try:
            while True:
                kind, value = self.map_tile_events.get_nowait()
                if kind == "tile":
                    provider, zoom, x, y = value
                    self.map_last_error = None
                    self._map_retry_delay = 2000
                    with self.map_tile_lock:
                        self.map_tile_pending.discard(value)
                    loaded = loaded or (provider == self.project.map_provider and zoom == self.project.map_zoom)
                else:
                    self.set_status(f"Ошибка плитки карты: {value}")
                    self.map_last_error = value
                    failed = True
        except queue.Empty:
            pass
        # Не загрузившиеся плитки запрашиваются снова через две секунды; пока сети нет,
        # пауза удваивается до минуты, чтобы не засыпать сервер запросами.
        if locals().get("failed") and not getattr(self, "_map_retry_job", None):
            delay = getattr(self, "_map_retry_delay", 2000)
            self._map_retry_delay = min(delay * 2, 60000)

            def retry():
                self._map_retry_job = None
                self.schedule_map_redraw(10)

            self._map_retry_job = self.root.after(delay, retry)
        if loaded and self.map_auto_refresh.get():
            self.set_status("Карта загружена")
            self.schedule_map_redraw(30)
        self.root.after(150, self._poll_map_tiles)

    def map_tile_file(self, key):
        folder = getattr(self, "map_cache_dir", None)
        return os.path.join(folder, "{}_{}_{}_{}.png".format(*key)) if folder else None

    def download_google_tile(self, provider, zoom, x, y):
        key = (provider, zoom, x, y)
        if key in self.map_tile_cache:
            return key, self.map_tile_cache[key]
        cache_file = self.map_tile_file(key)
        if cache_file and os.path.isfile(cache_file):
            try:
                image = Image.open(cache_file).convert("RGB")
                self.map_tile_cache[key] = image
                return key, image
            except Exception:
                pass

        url = self.get_google_tile_url(provider, x, y, zoom)
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "GridSubstation-CAD/1.0",
                "Accept": "image/png,image/jpeg,*/*",
            },
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = response.read()
        image = Image.open(io.BytesIO(payload)).convert("RGB")
        if cache_file:
            try:
                with open(cache_file, "wb") as handle:
                    handle.write(payload)
            except OSError:
                pass
        self.map_tile_cache[key] = image
        return key, image

    def redraw_map(self):
        """Карта: Упрощенный чистый вид — ТОЛЬКО наименование ПС и номер ЛЭП."""
        if hasattr(self, "map_layer_var") and self.map_layer_var.get() != self.project.map_provider:
            self.map_layer_var.set(self.project.map_provider)
        if (
            self.project.map_live
            and not getattr(self, "map_fitted", False)
            and self.canvas_map.winfo_width() > 50
            and self.notebook.select() == str(self.tab_map)
        ):
            # Первое открытие карты в окне настоящего размера: все ПС по центру в подходящем масштабе.
            self.map_fitted = True
            self.center_map_on_substations()
            return
        self.canvas_map.delete("all")
        # Окно просмотра, сдвинутое при перетаскивании, возвращается в начало: всё рисуется заново
        # в координатах окна.
        shift = getattr(self, "_map_view_shift", None)
        if shift and any(shift):
            self.canvas_map.configure(xscrollincrement=1, yscrollincrement=1)
            self.canvas_map.xview_scroll(shift[0], "units")
            self.canvas_map.yview_scroll(shift[1], "units")
        self._map_view_shift = (0, 0)
        # Пока вкладка не показана, ширина равна 1: тогда рисуем по обычному размеру,
        # а точную карту дорисует событие изменения размера.
        cw = self.canvas_map.winfo_width()
        ch = self.canvas_map.winfo_height()
        if cw < 50 or ch < 50:
            cw, ch = 900, 600
        if hasattr(self, "lbl_map_zoom"):
            zoom_text = str(self.project.map_zoom) if self.project.map_live else f"{self.map_zoom_level:.1f}×"
            self.lbl_map_zoom.config(text=f"Масштаб {zoom_text}")

        if self.project.map_live:
            if HAS_PIL:
                zoom = self.project.map_zoom
                cx, cy = self.latlon_to_tile_pixels(
                    self.project.map_center["lat"],
                    self.project.map_center["lon"],
                    zoom,
                )
                # Запас pad по краям: при перетаскивании за окном уже есть карта, а не пустота.
                pad = 256
                left = cx - cw // 2 - pad
                top = cy - ch // 2 - pad
                first_x = int(math.floor(left / 256.0))
                last_x = int(math.floor((left + cw + 2 * pad) / 256.0))
                first_y = int(math.floor(top / 256.0))
                last_y = int(math.floor((top + ch + 2 * pad) / 256.0))
                world_tiles = 2**zoom
                base_image = Image.new("RGBA", (cw + 2 * pad, ch + 2 * pad), (0, 0, 0, 0))
                missing = []
                wanted = set()

                for tx in range(first_x, last_x + 1):
                    for ty in range(first_y, last_y + 1):
                        if ty < 0 or ty >= world_tiles:
                            continue
                        wrapped_tx = tx % world_tiles
                        key = (self.project.map_provider, zoom, wrapped_tx, ty)
                        wanted.add(key)
                        tile = self.map_tile_cache.get(key)
                        if tile is None:
                            # Плитка с диска сразу, без очереди загрузки.
                            cache_file = self.map_tile_file(key)
                            if cache_file and os.path.isfile(cache_file):
                                try:
                                    tile = Image.open(cache_file).convert("RGB")
                                    self.map_tile_cache[key] = tile
                                except Exception:
                                    tile = None

                        if tile is not None:
                            px = tx * 256 - int(left)
                            py = ty * 256 - int(top)
                            base_image.paste(tile, (px, py))
                        else:
                            missing.append((wrapped_tx, ty))
                            # Пока плитка грузится, на её месте растянутая или сжатая плитка
                            # соседнего масштаба из памяти: карта видна сразу, а не пустая.
                            preview = self.map_tile_preview(self.project.map_provider, zoom, wrapped_tx, ty)
                            if preview is not None:
                                base_image.paste(preview, (tx * 256 - int(left), ty * 256 - int(top)))
                # Плитки, ушедшие из окна после смены масштаба или сдвига, больше не грузятся:
                # очередь сразу переходит к нужным.
                self.map_tile_wanted = wanted

                self.map_image_tk = ImageTk.PhotoImage(base_image)
                self.canvas_map.create_image(-pad, -pad, anchor=tk.NW, image=self.map_image_tk)
                error = getattr(self, "map_last_error", None)
                if missing and error:
                    # Причина, по которой плитки не грузятся, видна прямо на карте.
                    self.canvas_map.create_text(
                        16,
                        ch - 70,
                        anchor=tk.SW,
                        fill="#b91c1c",
                        font=("Segoe UI", 10),
                        text=f"Карта не загружается: {error}",
                        tags="map_error",
                    )

                # Все недостающие плитки сразу, от центра окна к краям: карта заполняется
                # целиком, а не одной полосой слева.
                center_tx, center_ty = cx / 256.0, cy / 256.0
                missing.sort(key=lambda t: (t[0] + 0.5 - center_tx) ** 2 + (t[1] + 0.5 - center_ty) ** 2)
                for tx, ty in missing:
                    key = (self.project.map_provider, zoom, tx, ty)
                    with self.map_tile_lock:
                        if key in self.map_tile_pending:
                            continue
                        self.map_tile_pending.add(key)

                    def load_tile(tile_key=key):
                        if tile_key not in getattr(self, "map_tile_wanted", ()):
                            with self.map_tile_lock:
                                self.map_tile_pending.discard(tile_key)
                            return
                        try:
                            loaded_key, image = self.download_google_tile(
                                tile_key[0], tile_key[1], tile_key[2], tile_key[3]
                            )
                            self.map_tile_events.put(("tile", loaded_key))
                        except Exception as e:
                            with self.map_tile_lock:
                                self.map_tile_pending.discard(tile_key)
                            self.map_tile_events.put(("error", str(e)))

                    self.map_tile_executor.submit(load_tile)
            else:
                self.canvas_map.create_text(
                    cw // 2,
                    ch // 2,
                    text="Для живой карты установите Pillow:\npip install pillow",
                    fill="#dc2626",
                    font=("Segoe UI", 11, "bold"),
                    justify=tk.CENTER,
                )

        if self.project.map_image_path and os.path.isfile(self.project.map_image_path):
            try:
                if HAS_PIL:
                    image = Image.open(self.project.map_image_path).convert("RGBA")
                    if self.project.map_bounds:
                        b = self.project.map_bounds
                        x1, y1 = self.geo_to_canvas(b["south"], b["west"])
                        x2, y2 = self.geo_to_canvas(b["north"], b["east"])
                        left, right = sorted((x1, x2))
                        top, bottom = sorted((y1, y2))
                        width, height = max(1, int(right - left)), max(1, int(bottom - top))
                        image = image.resize((width, height), Image.Resampling.LANCZOS)
                        self.map_image_tk = ImageTk.PhotoImage(image)
                        self.canvas_map.create_image(left, top, anchor=tk.NW, image=self.map_image_tk)
                    else:
                        image.thumbnail((cw - 40, ch - 40), Image.Resampling.LANCZOS)
                        self.map_image_tk = ImageTk.PhotoImage(image)
                        self.canvas_map.create_image(cw // 2, ch // 2, anchor=tk.CENTER, image=self.map_image_tk)
                elif self.project.map_image_path.lower().endswith((".png", ".gif")):
                    self.map_image_tk = tk.PhotoImage(file=self.project.map_image_path)
                    self.canvas_map.create_image(cw // 2, ch // 2, anchor=tk.CENTER, image=self.map_image_tk)
            except Exception as e:
                messagebox.showwarning("Карта", f"Не удалось отобразить фон:\n{e}")

        if not self.project.map_live:
            # Рамка и фоновая координатная сетка для обычной и импортированной карты
            self.canvas_map.create_rectangle(10, 10, cw - 10, ch - 10, fill=MAP_BACKGROUND, outline="#b8bec8", width=2)

            for i in range(1, 5):
                gx = 10 + i * (cw - 20) / 5
                gy = 10 + i * (ch - 20) / 5
                self.canvas_map.create_line(gx, 10, gx, ch - 10, fill="#c9ced6", width=1, dash=(2, 4))
                self.canvas_map.create_line(10, gy, cw - 10, gy, fill="#c9ced6", width=1, dash=(2, 4))

            # Роза ветров и масштабная линейка
            cx, cy = cw - 45, 45
            self.canvas_map.create_oval(cx - 18, cy - 18, cx + 18, cy + 18, fill="#ffffff", outline="#94a3b8", width=1)
            self.canvas_map.create_polygon(cx, cy - 16, cx - 4, cy, cx + 4, cy, fill="#dc2626")
            self.canvas_map.create_polygon(cx, cy + 16, cx - 4, cy, cx + 4, cy, fill="#64748b")
            self.canvas_map.create_text(cx, cy - 22, text="С", font=("Helvetica", 8, "bold"), fill="#dc2626")

            self.canvas_map.create_rectangle(30, ch - 35, 130, ch - 18, fill="#ffffff", outline="#cbd5e1")
            self.canvas_map.create_line(40, ch - 25, 120, ch - 25, fill="#0f172a", width=2)
            self.canvas_map.create_text(80, ch - 26, text="Карта местности", font=("Helvetica", 7), fill="#475569")

        # 4. Отрисовка связей ЛЭП (ТОЛЬКО НОМЕР ЛЭП с отступом около 10px!)
        by_id = {line.line_id: line for line in self.project.lines}
        for i, line in enumerate(self.project.lines):
            ends = self.map_line_ends(line, by_id)
            if ends and self.area_shows_line(line, on_map=True):
                (mx1, my1), (mx2, my2) = ends

                line_color = voltage_color(line.voltage_kv, "#64748b")
                line_width = line_width_for(line.voltage_kv) + (1 if line == self.selected_line else 0)
                self.canvas_map.create_line(mx1, my1, mx2, my2, fill=line_color, width=line_width, dash=(6, 3))
                if getattr(line, "tap_line_id", None):
                    # Точка присоединения отпайки к своей ЛЭП.
                    self.canvas_map.create_oval(
                        mx2 - 4, my2 - 4, mx2 + 4, my2 + 4, fill=line_color, outline="#ffffff", width=1
                    )

                # Подписи ЛЭП на карте не показываются, только сама трасса.

        # 5. Отрисовка маркеров ПС (ТОЛЬКО НАИМЕНОВАНИЕ ПС с отступом около 10px!)
        for sub in self.project.substations:
            if not self.area_shows_sub(sub, on_map=True):
                continue
            mx, my = self.geo_to_canvas(sub.pos_map["lat"], sub.pos_map["lon"])
            color_hex = voltage_color(sub.voltage_kv, "#111111")
            if not getattr(sub, "scheme_described", True):
                # Точка без описания схемы: серая, на схеме её нет, пока не заданы параметры.
                color_hex = "#94a3b8"

            if sub == self.selected_substation:
                self.canvas_map.create_oval(mx - 16, my - 16, mx + 16, my + 16, outline="#2563eb", width=2, dash=(3, 3))

            self.canvas_map.create_oval(mx - 10, my - 10, mx + 10, my + 10, fill=color_hex, outline="#ffffff", width=2)

            # Только название ПС!
            self.canvas_map.create_text(mx, my + 18, text=sub.name, font=("Helvetica", 8, "bold"), fill="#0f172a")

    def on_map_zoom(self, event):
        direction = 1 if getattr(event, "delta", 0) > 0 or getattr(event, "num", None) == 4 else -1
        if self.project.map_live:
            anchor_lat, anchor_lon = self.canvas_to_geo(event.x, event.y)
            self.project.map_zoom = max(3, min(20, self.project.map_zoom + direction))
            cw = self.canvas_map.winfo_width() or 900
            ch = self.canvas_map.winfo_height() or 600
            anchor_x, anchor_y = self.latlon_to_tile_pixels(anchor_lat, anchor_lon, self.project.map_zoom)
            center_x = anchor_x - (event.x - cw // 2)
            center_y = anchor_y - (event.y - ch // 2)
            center_lat, center_lon = self.tile_pixels_to_latlon(center_x, center_y, self.project.map_zoom)
            self.project.map_center = {"lat": center_lat, "lon": center_lon}
            self.lbl_map_zoom.config(text=f"Масштаб {self.project.map_zoom}")
            self.set_status(f"Google карта: масштаб {self.project.map_zoom}")
        else:
            self.map_zoom_level = max(0.5, min(3.0, self.map_zoom_level * (1.15 if direction > 0 else 1 / 1.15)))
            self.lbl_map_zoom.config(text=f"Масштаб {self.map_zoom_level:.1f}×")
        # Несколько щелчков колеса подряд дают одну перерисовку, а не по одной на щелчок.
        self.schedule_map_redraw(40)

    def zoom_map(self, direction):
        if self.project.map_live:
            self.project.map_zoom = max(3, min(20, self.project.map_zoom + direction))
            self.lbl_map_zoom.config(text=f"Масштаб {self.project.map_zoom}")
        else:
            factor = 1.15 if direction > 0 else 1 / 1.15
            self.map_zoom_level = max(0.5, min(3.0, self.map_zoom_level * factor))
            self.lbl_map_zoom.config(text=f"Масштаб {self.map_zoom_level:.1f}×")
        self.redraw_map()

    def center_map_on_substations(self):
        shown = [sub for sub in self.project.substations if self.area_shows_sub(sub, on_map=True)] or self.project.substations
        if shown:
            lats = [sub.pos_map["lat"] for sub in shown]
            lons = [sub.pos_map["lon"] for sub in shown]
            center_lat = sum(lats) / len(lats)
            center_lon = sum(lons) / len(lons)
        else:
            center_lat, center_lon = 43.238949, 76.889709

        if self.project.map_live:
            self.project.map_center = {"lat": center_lat, "lon": center_lon}
            if len(shown) > 1:
                # Масштаб, при котором все ПС помещаются в окно с полями.
                cw = max(self.canvas_map.winfo_width(), 400)
                ch = max(self.canvas_map.winfo_height(), 300)
                lats = [sub.pos_map["lat"] for sub in shown]
                lons = [sub.pos_map["lon"] for sub in shown]
                x1, y1 = self.latlon_to_tile_pixels(max(lats), min(lons), 0)
                x2, y2 = self.latlon_to_tile_pixels(min(lats), max(lons), 0)
                span_x, span_y = max(abs(x2 - x1), 1e-9), max(abs(y2 - y1), 1e-9)
                fit = math.log2(min(cw * 0.7 / span_x, ch * 0.7 / span_y))
                self.project.map_zoom = int(max(3, min(18, math.floor(fit))))
                # Середина по габариту ПС, а не по среднему: крайние ПС поровну от краёв окна.
                self.project.map_center = {"lat": (max(lats) + min(lats)) / 2, "lon": (max(lons) + min(lons)) / 2}
        else:
            if self.project.map_bounds is None:
                lats = [sub.pos_map["lat"] for sub in shown] or [center_lat]
                lons = [sub.pos_map["lon"] for sub in shown] or [center_lon]
                lat_margin = max(0.08, (max(lats) - min(lats)) * 0.25)
                lon_margin = max(0.08, (max(lons) - min(lons)) * 0.25)
                self.project.map_bounds = {
                    "west": min(lons) - lon_margin,
                    "east": max(lons) + lon_margin,
                    "south": min(lats) - lat_margin,
                    "north": max(lats) + lat_margin,
                }
        self.map_zoom_level = 1.0
        self.lbl_map_zoom.config(text=f"Масштаб {self.project.map_zoom}" if self.project.map_live else "Масштаб 1.0×")
        self.redraw_map()

    def on_map_double_click(self, event):
        if self.is_dialog_open or self.active_tool != "select":
            return
        for sub in self.project.substations:
            mx, my = self.geo_to_canvas(sub.pos_map["lat"], sub.pos_map["lon"])
            if math.hypot(event.x - mx, event.y - my) <= 18 and self.area_shows_sub(sub, on_map=True):
                self.selected_substation = sub
                self.selected_line = None
                self.map_drag_sub = None
                self.map_pan_start = None
                self.redraw_map()
                self.edit_selected_substation()
                return
        line = self.map_line_at(event.x, event.y)
        if line is not None:
            self.selected_line = line
            self.selected_substation = None
            self.map_drag_sub = None
            self.map_pan_start = None
            self.redraw_map()
            self.edit_selected_line()
            return

    def map_line_ends(self, line, by_id=None):
        """Концы ЛЭП на карте в точках холста. Отпайка идёт от своей ПС к ближайшей точке своей ЛЭП."""
        start = self.project.find_substation(line.from_subsyst)
        if start is None:
            return None
        p1 = self.geo_to_canvas(start.pos_map["lat"], start.pos_map["lon"])
        host_id = getattr(line, "tap_line_id", None)
        if host_id:
            if by_id is None:
                by_id = {item.line_id: item for item in self.project.lines}
            host = by_id.get(host_id)
            host_ends = self.map_line_ends(host, by_id) if host is not None and host is not line else None
            if not host_ends or getattr(host, "tap_line_id", None):
                return None
            return p1, self.nearest_on_route(list(host_ends), *p1)
        end = self.project.find_substation(line.to_subsyst)
        if end is None:
            return None
        return p1, self.geo_to_canvas(end.pos_map["lat"], end.pos_map["lon"])

    def map_sub_at(self, x, y):
        for sub in self.project.substations:
            mx, my = self.geo_to_canvas(sub.pos_map["lat"], sub.pos_map["lon"])
            if math.hypot(x - mx, y - my) <= 18 and self.area_shows_sub(sub, on_map=True):
                return sub
        return None

    def map_line_at(self, x, y):
        """ЛЭП или отпайка на карте не дальше 8 точек от курсора, ближайшая."""
        by_id = {line.line_id: line for line in self.project.lines}
        best = None
        for line in self.project.lines:
            ends = self.map_line_ends(line, by_id)
            if not ends or not self.area_shows_line(line, on_map=True):
                continue
            distance = self.point_to_segment_distance(x, y, *ends[0], *ends[1])
            if distance <= 8 and getattr(line, "tap_line_id", None):
                # Отпайка короче и часто идёт вдоль чужой ЛЭП: при равном расстоянии выбирается она.
                distance -= 3
            if distance <= 8 and (best is None or distance < best[0]):
                best = (distance, line)
        return best[1] if best else None

    def map_link_click(self, event):
        """Инструмент «＋» и отпайка на карте: ПС, затем ПС даёт ЛЭП; ПС и ЛЭП в любом порядке дают отпайку."""
        sub = self.map_sub_at(event.x, event.y)
        host = None if sub is not None else self.map_line_at(event.x, event.y)
        self.map_drag_sub = None
        self.map_pan_start = None if (sub is not None or host is not None) else (event.x, event.y)
        if self.active_tool == "add_tap":
            self.tap_click(sub, event.x, event.y, host=host, on_map=True)
        else:
            self.add_any_click(sub, event.x, event.y, host=host, on_map=True)
        self.update_status_bar()
        self.redraw_map()

    def on_map_motion(self, event):
        """Резиновая линия на карте от первой ПС или от ЛЭП, к которой идёт отпайка."""
        canvas = self.canvas_map
        canvas.delete("map_link_preview")
        if self.active_tool not in ("add_any", "add_tap", "add_line"):
            return
        start = self.line_start_sub
        host = getattr(self, "tap_host_line", None)
        if start is not None:
            x1, y1 = self.geo_to_canvas(start.pos_map["lat"], start.pos_map["lon"])
            color = voltage_color(start.voltage_kv, "#111111")
        elif host is not None:
            ends = self.map_line_ends(host)
            if not ends:
                return
            canvas.create_line(*ends[0], *ends[1], fill=theme.ACCENT, width=5, tags="map_link_preview")
            x1, y1 = self.nearest_on_route(list(ends), event.x, event.y)
            color = voltage_color(host.voltage_kv, "#111111")
        else:
            return
        canvas.create_line(x1, y1, event.x, event.y, fill=color, width=2, dash=(4, 4), tags="map_link_preview")
        hover = self.map_sub_at(event.x, event.y)
        if hover is not None and hover is not start:
            mx, my = self.geo_to_canvas(hover.pos_map["lat"], hover.pos_map["lon"])
            canvas.create_oval(mx - 15, my - 15, mx + 15, my + 15, outline=theme.ACCENT, width=2, tags="map_link_preview")

    def on_map_click(self, event):
        if self.is_dialog_open:
            return
        if getattr(event, "num", 1) == 3 or getattr(event, "button", 1) == 3:
            self.map_pan_start = (event.x, event.y)
            self.map_right_press = (event.x, event.y)
            return
        if self.active_tool in ("add_any", "add_tap", "add_line"):
            self.map_link_click(event)
            return
        for sub in self.project.substations:
            mx, my = self.geo_to_canvas(sub.pos_map["lat"], sub.pos_map["lon"])
            if math.hypot(event.x - mx, event.y - my) <= 18 and self.area_shows_sub(sub, on_map=True):
                self.selected_substation = sub
                self.selected_line = None
                # Выделенную ПС сразу можно тащить, отдельный инструмент переноса не нужен.
                if self.active_tool in ("move", "select"):
                    self.map_drag_sub = sub
                    self.map_pan_start = None
                else:
                    self.map_drag_sub = None
                    self.map_pan_start = (event.x, event.y)
                self.update_status_bar()
                self.redraw_map()
                return

        line = self.map_line_at(event.x, event.y)
        if line is not None:
            self.selected_line = line
            self.selected_substation = None
            self.map_drag_sub = None
            self.map_pan_start = None
            self.update_status_bar()
            self.redraw_map()
            return

        self.map_drag_sub = None
        self.map_pan_start = (event.x, event.y)
        if self.active_tool == "select":
            self.selected_substation = None
            self.selected_line = None
            self.update_status_bar()
            self.redraw_map()

    def on_map_drag(self, event):
        if self.map_drag_sub and self.active_tool in ("move", "select"):
            lat, lon = self.canvas_to_geo(event.x, event.y)
            self.map_drag_sub.pos_map["lat"] = lat
            self.map_drag_sub.pos_map["lon"] = lon
            self.project.update_map_line_lengths()
            # Не чаще раза в 30 мс, но и во время движения: ПС видно, как она едет.
            if not getattr(self, "_map_redraw_job", None):
                self._map_redraw_job = self.root.after(30, self._run_map_redraw)
            self.update_status_bar()
        elif self.map_pan_start:
            dx = event.x - self.map_pan_start[0]
            dy = event.y - self.map_pan_start[1]
            if abs(dx) + abs(dy) < 2:
                return
            if self.project.map_live:
                cx, cy = self.latlon_to_tile_pixels(
                    self.project.map_center["lat"],
                    self.project.map_center["lon"],
                    self.project.map_zoom,
                )
                px = cx - dx
                py = cy - dy
                lat, lon = self.tile_pixels_to_latlon(px, py, self.project.map_zoom)
                if -85.05112878 <= lat <= 85.05112878:
                    self.project.map_center = {"lat": lat, "lon": lon}
            else:
                if self.project.map_bounds is None:
                    lats = [sub.pos_map["lat"] for sub in self.project.substations] or [43.138949, 43.338949]
                    lons = [sub.pos_map["lon"] for sub in self.project.substations] or [76.739709, 77.039709]
                    lat_margin = max(0.08, (max(lats) - min(lats)) * 0.25)
                    lon_margin = max(0.08, (max(lons) - min(lons)) * 0.25)
                    self.project.map_bounds = {
                        "west": min(lons) - lon_margin,
                        "east": max(lons) + lon_margin,
                        "south": min(lats) - lat_margin,
                        "north": max(lats) + lat_margin,
                    }
                bounds = self.project.map_bounds
                visible_lon = (bounds["east"] - bounds["west"]) / self.map_zoom_level
                visible_lat = (bounds["north"] - bounds["south"]) / self.map_zoom_level
                cw = max(1, (self.canvas_map.winfo_width() or 900) - 140)
                ch = max(1, (self.canvas_map.winfo_height() or 600) - 140)
                shift_lon = -dx * visible_lon / cw
                shift_lat = dy * visible_lat / ch
                bounds["west"] += shift_lon
                bounds["east"] += shift_lon
                bounds["south"] += shift_lat
                bounds["north"] += shift_lat
            self.map_pan_start = (event.x, event.y)
            # Пока карту тянут, сдвигается только окно просмотра холста, а не тысячи ПС и ЛЭП:
            # один дешёвый вызов на движение мыши. Подложка нарисована с запасом по краям,
            # поэтому края не пустые. Полная перерисовка после отпускания или долгой паузы.
            canvas = self.canvas_map
            canvas.configure(xscrollincrement=1, yscrollincrement=1)
            sx, sy = getattr(self, "_map_view_shift", (0, 0))
            self._map_view_shift = (sx + int(dx), sy + int(dy))
            canvas.xview_scroll(-int(dx), "units")
            canvas.yview_scroll(-int(dy), "units")
            self.schedule_map_redraw(400)

    def on_map_release(self, event):
        if self.map_drag_sub is not None or self.map_pan_start is not None:
            self.schedule_map_redraw(10)
        self.map_drag_sub = None
        self.map_pan_start = None
        press, self.map_right_press = getattr(self, "map_right_press", None), None
        # Правый щелчок без сдвига по ПС открывает её меню, со сдвигом карта просто едет.
        if press and getattr(event, "num", 1) == 3 and math.hypot(event.x - press[0], event.y - press[1]) < 4:
            sub = next(
                (
                    s
                    for s in self.project.substations
                    if math.hypot(
                        event.x - self.geo_to_canvas(s.pos_map["lat"], s.pos_map["lon"])[0],
                        event.y - self.geo_to_canvas(s.pos_map["lat"], s.pos_map["lon"])[1],
                    )
                    <= 18
                ),
                None,
            )
            if sub is not None:
                self.selected_substation, self.selected_line = sub, None
                self.update_status_bar()
                self.redraw_map()
                menu = tk.Menu(self.root, tearoff=0)
                menu.add_command(label="Открыть схему ПС", command=lambda: self.open_sheet_from_map(sub))
                menu.add_command(label="Параметры ПС", accelerator="Ctrl+1", command=self.edit_selected_substation)
                menu.add_separator()
                self.add_link_menu_items(menu, sub=sub)
                menu.tk_popup(event.x_root, event.y_root)
                menu.grab_release()
                return
            line = self.map_line_at(event.x, event.y)
            if line is not None:
                self.selected_substation, self.selected_line = None, line
                self.update_status_bar()
                self.redraw_map()
                menu = tk.Menu(self.root, tearoff=0)
                menu.add_command(label="Параметры ЛЭП", accelerator="Ctrl+2", command=self.edit_selected_line)
                self.add_link_menu_items(menu, line=line)
                menu.tk_popup(event.x_root, event.y_root)
                menu.grab_release()

    def open_sheet_from_map(self, sub):
        self.show_workspace_tab("schema")
        self.open_station_sheet(sub)

    def map_tile_preview(self, provider, zoom, x, y):
        """Временная плитка: часть плитки мельче масштаба или четыре плитки крупнее, только из памяти."""
        cache = self.map_tile_cache
        for depth in range(1, 5):
            parent = cache.get((provider, zoom - depth, x >> depth, y >> depth))
            if parent is not None:
                size = 256 >> depth
                offset_x = (x - ((x >> depth) << depth)) * size
                offset_y = (y - ((y >> depth) << depth)) * size
                return parent.crop((offset_x, offset_y, offset_x + size, offset_y + size)).resize((256, 256))
        children = [cache.get((provider, zoom + 1, x * 2 + dx, y * 2 + dy)) for dy in (0, 1) for dx in (0, 1)]
        if any(child is not None for child in children):
            image = Image.new("RGB", (256, 256), (226, 232, 240))
            for index, child in enumerate(children):
                if child is not None:
                    image.paste(child.resize((128, 128)), ((index % 2) * 128, (index // 2) * 128))
            return image
        return None
