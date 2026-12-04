"""Сборка assets/kz_regions.json из пакета geokz: районы 2024 года и природные зоны.

Нужны rdata и shapely, файлы kaz_adm2_sf.rda, natural_zones.rda, kaz_adm1_sf.rda, kaz_cnt1_sf.rda
из github.com/arodionoff/geokz, папка data, в /tmp/geo. Запуск: python tools/make_regions_asset.py out.json
"""
import json, sys, warnings
warnings.filterwarnings("ignore")
import rdata
from shapely.geometry import Polygon, MultiPolygon
from shapely.ops import unary_union
def load(n): return rdata.conversion.convert(rdata.parser.parse_file(f"/tmp/geo/{n}.rda"), default_encoding="utf8")[n]
a2 = load("kaz_adm2_sf"); nz = load("natural_zones"); a1 = load("kaz_adm1_sf"); c1 = load("kaz_cnt1_sf")
zp = dict(zip(nz.ADM2_PCODE, nz.ZONE_RU)); zn = dict(zip(nz.ADM2_RU, nz.ZONE_RU))
def geom(g):
    polys=[]
    for poly in g:
        rings=[r for r in poly]
        polys.append(Polygon(rings[0], rings[1:]))
    return MultiPolygon(polys) if len(polys)>1 else polys[0]
REP={"Алматы":"город Алматы","Астана":"город Астана","Чимкент":"город Шымкент","Шымкент":"город Шымкент"}
def oblast(ru):
    ru=str(ru)
    return REP.get(ru) or f"{ru} область"
out=[]
shapes=[]
for _, r in a2.iterrows():
    g = geom(r.geometry); shapes.append((g, r))
kz = unary_union([s for s,_ in shapes])
print("adm2", len(shapes), "adm1", list(a1.ADM1_RU))
by_obl={}
for g, r in shapes:
    by_obl.setdefault(r.ADM1_RU, []).append(zp.get(r.ADM2_PCODE) or zn.get(r.ADM2_RU))
miss=[]
for g, r in shapes:
    kato=str(r.KATO)
    rep = str(r.ADM1_RU) in REP
    name0 = str(r.ADM2_RU)
    city = rep or (kato[2] in "012" and not name0.endswith(("ский", "цкий", "ный", "кий")))
    zone = zp.get(r.ADM2_PCODE) or zn.get(r.ADM2_RU)
    if not zone:
        # соседний район той же области с зоной
        best=None
        for g2, r2 in shapes:
            z2 = zp.get(r2.ADM2_PCODE) or zn.get(r2.ADM2_RU)
            if z2 and r2.ADM1_RU==r.ADM1_RU and g.touches(g2) or (z2 and r2.ADM1_RU==r.ADM1_RU and g.distance(g2)<0.01):
                best=z2; break
        zone = best or max(set(z for z in by_obl[r.ADM1_RU] if z), key=by_obl[r.ADM1_RU].count)
        miss.append((r.ADM2_RU, zone))
    # Городской акимат с большой сельской территорией, например Экибастуз, считается не городом.
    city = city and (rep or g.area <= 0.1)
    s = g.simplify(0.004, preserve_topology=True)
    polys = list(s.geoms) if isinstance(s, MultiPolygon) else [s]
    rings=[[[round(x,4),round(y,4)] for x,y in p.exterior.coords] for p in polys]
    name=str(r.ADM2_RU)
    out.append({"region": oblast(r.ADM1_RU), "district": f"{name} район" if (rep or name.endswith(("ский", "цкий", "ный", "кий"))) else (f"город {name}" if kato[2] in "012" else f"район {name}"),
                "city": city, "zone": zone, "rings": rings})
print("zones filled:", miss)
centers=[{"name":str(r.NAME_RU),"region":oblast(r.ADM1_RU),"lon":round(float(r.geometry[0]),4),"lat":round(float(r.geometry[1]),4)} for _,r in c1.iterrows()]
json.dump({"source":"geokz 2024, ADM2 и природные зоны, упрощено 0.004 градуса","districts":out,"centers":centers}, open(sys.argv[1],"w",encoding="utf-8"), ensure_ascii=False, separators=(",",":"))
