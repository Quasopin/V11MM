"""Показ части сети: район, область или выбранные ПС."""

from grid_substation_cad.ui import area_filter


class AreaViewMixin:
    """Часть MainWindow. Показ части сети: район, область или выбранные ПС."""

    def open_area(self, area):
        """Ярлык района, области или выбранных ПС внизу и показ только этой части сети."""
        key = area_filter.area_key(area)
        if all(area_filter.area_key(a) != key for a in self.area_tabs):
            self.area_tabs.append(area)
        self.refresh_sheet_tabs()
        self.show_sheet_tab(key)

    def area_shows_sub(self, sub, on_map=False):
        """ПС видна в показанной части сети. Точка с карты без описания схемы тоже видна, серым цветом."""
        return area_filter.sub_visible(getattr(self, "area_view", None), sub)

    def area_shows_line(self, line, on_map=False):
        area = getattr(self, "area_view", None)
        if area is None:
            return True
        return area_filter.line_visible(area, line, area_filter.visible_numbers(self.project, area))

    def area_group(self):
        """ПС показанной части сети для печати и экспорта; None, когда видна вся сеть или лист ПС."""
        area = getattr(self, "area_view", None)
        if self.current_sheet is not None:
            return None
        if area is None:
            # Точки с карты без описания схемы в чертёж не идут.
            hidden = [sub for sub in self.project.substations if not area_filter.scheme_described(sub)]
            if not hidden:
                return None
            return area_filter.scheme_substations(self.project) or None
        subs = area_filter.area_substations(self.project, area)
        return [sub for sub in subs if area_filter.scheme_described(sub)] or None
