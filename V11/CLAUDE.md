# V11: САПР схем ПС и сетей. Памятка для Claude

Цель памятки: тратить меньше токенов. Сначала найди нужное место через grep, потом читай только найденный диапазон строк. Подробности и история изменений лежат в `PROJECT_STRUCTURE.md`: читай из него только нужный раздел, целиком не открывай.

## Что не читать
- `map_tile_cache/`, `_archive/`, `__pycache__/`, `ИД схемы/`, файлы `*.whl`, картинки и скриншоты.
- PDF из `../1. ИД/` целиком не читать. Если нужен эталон, открой одну страницу или вырежи фрагмент: `pdftoppm -f N -l N -r 150 -x -y -W -H`.
- Большие модули, например `render/routing.py` и `ui/window_files.py`, не читать целиком: найди имя через `grep -rn "def имя" grid_substation_cad` и прочитай 40–80 строк вокруг.

## Карта модулей
Код разложен по слоям пакета `grid_substation_cad`; слой обращается только к слоям ниже. Описание по ГОСТ 19.402 в `docs/Описание программы.md`, руководство оператора по ГОСТ 19.505 в `docs/Руководство оператора.md`.
- `grid_substation_cad-v11.py` — только точка входа `main()` и переэкспорт имён слоёв для тестов: `APP.RenderEngine`, `APP.SubstationModel` и другие.
- `paths.py` — `APP_DIR`, папка программы для настроек, справочника, автосохранения и кэша карты. `__file__` для путей не использовать.
- `assets/` — логотипы организаций для графы штампа, список файлов `LOGO_FILES` в `paths.py`.
- `core/` — данные:
  - `constants.py` классы напряжения, `VOLTAGE_COLOR_HEX`, `SCHEMES_CATALOG`, провода;
  - `electrical.py` мощности и обозначения трансформаторов, `line_side`, совместимость напряжений;
  - `models.py` `SubstationModel`, `PowerLineModel`; `project.py` `ProjectModel`;
  - `demo_projects.py` демо `init_demo_20_schemes`; `project_io.py` запись и очистка проекта; `display_settings.py` `DISPLAY`.
- `render/` — отрисовка:
  - `styles.py` `line_width_for`, `bus_width`, `side_colors`, `recolor_sides`, `recolor_shapes`, масштаб шрифтов;
  - `symbol_shapes.py` единые УГО: `scheme_elements` раскладывает примитивы схемы на `Stroke`, `Box`, `Circle`, `Label` и аппараты `Symbol`. По ним рисуют и холст, и DXF и PDF. Новый вид элемента добавлять здесь, а не отдельно на экране и в чертеже;
  - `canvas_drawing.py` вывод на холст `draw_elements_on_canvas`, `draw_scheme_on_canvas`;
  - `geometry.py` `get_scheme_geometry` с кэшем и состояниями выключателей;
  - `routing.py` `get_routing_attachment_ports`, `calculate_line_route`, `calculate_project_line_routes`, `separate_overlapping_routes`, `resolve_substation_canvas_collision`;
  - `engine.py` `RenderEngine` собран из частей geometry, routing, canvas_drawing; методы частей классовые, внутри вызывают `cls.`;
  - `symbols.py` подписи мощности и `primitive_bounds`; `primitive_tools.py` сдвиг, фильтр вида, `drop_unused_ring_ports`.
- `layout/layouts.py` — раскладки `apply_*_layout`, `apply_sheet_layout`; часть `ProjectModel`.
- `export/` — `cad_drawing.py` `build_cad_drawing`, `cad_shapes`, `block_name`, `cad_layout`; `cad_writer.py` лист в мм со штампом, DXF R12, DWG, PDF; `exporters.py` `NativeDXFExporter`, `AutoCADExporter`.
- `ui/` — интерфейс. `main_window.py` `MainWindow` собран из частей:
  - `window_toolbar.py` меню, панели, `arrange_huds`, `show_huds`; `window_files.py` файлы, история, автосохранение, импорт KML и CSV, экспорт DXF и DWG;
  - `schema_view.py` `redraw_canvas`, масштаб, `MIN_ZOOM`; `canvas_events.py` мышь и клавиши; `map_view.py` `redraw_map` и плитки;
  - `sheet_view.py` листы ПС `draw_station_sheet`, `fill_sheet_panel`, `set_sheet_breaker`; `scheme_editor.py` `begin_scheme_edit`, `edit_scheme_click`;
  - `print_settings.py` `open_print_dialog`, настройки отображения; `area_view.py` и `area_filter.py` район и область; `window_actions.py` раскладки и добавление объектов.
  - `map_points.py` выгрузка ПС и ЛЭП в KMZ для Google со схемами картинками и параметрами, обратная загрузка по полям `psnet_sub` и `psnet_line`; `file_type.py` файл проекта `.psnet` и его связь с программой в Windows. Точка с карты без класса напряжения и кода схемы имеет `scheme_described = False`: видна на карте, на схеме и в чертеже нет.
  - `dialogs.py` `SubstationDialog`, `LineDialog`; `theme.py` палитра и `table_cells`; `inner_window.py` `InnerWindow`; `catalog.py` справочник; `design_tools.py` проверка F5, копирование, поиск, справка F1.
- `schemes/_common.py` — `SchemeGraph`: шины, цепочки, провода, проверка схемы, `_drop_spare_disconnectors`, символы трансформаторов `TRANSFORMER_SYMBOLS`.
- `schemes/_layouts.py` — общие ячейки схем.
- `schemes/scheme_<код>.py` — по файлу на каждую типовую схему СТО. Суффикс N в имени файла соответствует коду с Н.
- `tests/` — `test_scheme_topology.py`, `test_project_io.py`, `test_golden.py`. Эталон `tests/golden` снят скриптом `golden_snapshot.py`: геометрия всех схем, трассы, раскладки, DXF, PDF и холсты окна. Если поведение меняется намеренно, пересними эталон: `python tests/golden_snapshot.py tests/golden/core-linux.json` и с ключом `--gui` для `gui-linux.json`.
- `tools/make_check_project.py` — сборка проверочного проекта `check_project.json`.

## Запуск и проверка
- Программа: `python grid_substation_cad-v11.py`.
- Тесты: `python -m unittest discover -s tests`. После ошибки перезапускай только упавшие тесты.
- В облаке без экрана: `xvfb-run -a python ...`. На Windows: обычный запуск.
- Оформление PEP 8: `ruff format .` и `ruff check .`, правила в `pyproject.toml`, строка до 120 знаков.

## Эталоны
- Типовые схемы РУ — СТО 56947007-29.240.30.010-2008, файл `1. ИД/сх пр эл руп 35-750 кВ ...pdf`. Например, 9АН на странице 51.
- Вид общей схемы сети: цвета по классам напряжения, автотрансформатор с дугой ввода ВН — `1. ИД/1 АО-АЖК схема на 01.01.2025г.pdf`.
- УГО — `1. ИД/правило оформление пр эл сх ПС.pdf`, Приложение Д.
- Подробнее: раздел «Источники для оформления схем» в `PROJECT_STRUCTURE.md`.

## Принятые правила
- Цвет элемента задаётся классом напряжения через `VOLTAGE_COLOR_HEX`, палитра заказчика: 110 кВ чёрный, 220 кВ синий, 500 кВ красный, 1150 кВ розовый, ниже 110 кВ зелёный. `MID_SIDE_COLOR` и `LOW_SIDE_COLOR` в геометрии только метки сторон: на экране их перекрашивает `recolor_sides`, в DXF и PDF `recolor_shapes` по напряжению стороны `side_colors`.
- Закрашенный выключатель отключён, пустой включён. Состояние хранится в `sub.switch_states`, в виде `"x:y"` относительно ПС.
- Разъединители рисуются только на ремонтной перемычке, в схемах 4Н, 5Н, 5АН и 6, и к обходной шине ОСШ. Исключение схема 1: блок линия-трансформатор с разъединителем, это её единственный аппарат ВН по СТО. Разъединители выбора между двумя системами шин не рисуются.
- Трассировку ЛЭП правь только в общем алгоритме, например `calculate_line_route` или `separate_overlapping_routes`, а не точечно под одну ПС или ЛЭП. Проверяй все раскладки: ЛЭП не должны пересекать чужие ПС и лежать друг на друге.
- Толщина ЛЭП растёт с классом напряжения, `line_width_for`. Шина ВН всегда толще ЛЭП 1150 кВ, `bus_width`; шины СН и НН на 2 пикселя толще своих проводов. Обмотки трансформатора и выключатели по толщине и цвету своей стороны.
- Текст поверх линий и без подложки, шрифт чертежа задан в пикселях и растёт вместе со схемой. На мелком масштабе мелкие подписи `minor_label` скрываются.
- Цвет и слой по напряжению брать только через `voltage_color` и `voltage_aci` из `core/constants.py`: любое значение из данных, 115 или 6,3 кВ, садится на свой класс. Точный поиск `VOLTAGE_COLOR_HEX.get` в коде запрещён тестом.
- Отпайки трассируются тем же `calculate_line_route`, что и ЛЭП; поиск обхода `find_grid_path` не делает шаг назад по оси.
- Замечания заказчика закреплены в `tests/test_rules_all_schemes.py` на всех схемах, напряжениях, раскладках, режимах и форматах. Новое замечание добавлять туда же общим правилом, а не проверкой одной схемы.
- Интерфейс: без скобок в подписях, цвета называются словами. Кнопки 28–30 пикселей. Формы оформляются таблицами через `theme.table_cells`.
- Логику, функции и данные не удалять и не ломать. Правки ограничивать тем, что просили.
