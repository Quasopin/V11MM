import sys, re
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
def rep(a, b, count=1):
    global s
    n = s.count(a); assert n == count, (n, a[:100]); s = s.replace(a, b)
rep('''            else:
                self.schema_drawing_bounds = self.schema_content_bounds
''', '''            else:
                self.schema_drawing_bounds = self.schema_content_bounds
            if getattr(self, "area_view", None) is not None:
                # Показан район или область: «весь чертёж» — только видимые ПС.
                shown = [box for sub, box in zip(self.project.substations, bounds) if self.area_shows_sub(sub)]
                if shown:
                    self.schema_drawing_bounds = (
                        min(b[0] for b in shown) - 40, min(b[1] for b in shown) - 40,
                        max(b[2] for b in shown) + 40, max(b[3] for b in shown) + 40,
                    )
''')
rep('''            self.show_sheet(key)
            if key is None:
                self.redraw_map()
''', '''            self.show_sheet(key)
            if key is None:
                self.zoom_schema_fit()
                if self.project.map_live:
                    self.center_map_on_substations()
                self.redraw_map()
''')
start = s.index("        def center_map_on_substations(self):")
end = s.index("\n        def ", start + 10)
body = s[start:end]
body2 = body.replace("self.project.substations", "shown")
body2 = body2.replace('''        def center_map_on_substations(self):
''', '''        def center_map_on_substations(self):
            shown = [sub for sub in self.project.substations if self.area_shows_sub(sub)] or self.project.substations
''', 1)
s = s[:start] + body2 + s[end:]
open(p, "w", encoding="utf-8").write(s)
print("ok", body.count("self.project.substations"))
