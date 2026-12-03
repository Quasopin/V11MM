from fastkml import kml
import simplekml
import re

INPUT_FILE = "substations_colored.kml"
OUTPUT_WITH_VOLTAGE = "substations_with_voltage.kml"
OUTPUT_NDI = "substations_NDI.kml"

def parse_kml(filepath):
    with open(filepath, 'rb') as f:
        content = f.read()
    k = kml.KML()
    k.from_string(content)
    return k

def extract_placemarks(kml_obj):
    placemarks = []
    for doc in kml_obj.features:
        for folder in doc.features:
            for pm in folder.features:
                placemarks.append(pm)
    return placemarks

def has_voltage(text):
    if not text:
        return False
    # Расширенное регулярное выражение для всех напряжений (0.4, 10, 35, 110, 500, 1150 и т.д.)
    return bool(re.search(r'\b\d{1,4}(?:[.,]\d{1,2})?\s?к[Вв]\b', text))

def write_kml(placemarks, filename):
    out_kml = simplekml.Kml()
    for pm in placemarks:
        if hasattr(pm, 'geometry') and pm.geometry:
            coords = list(pm.geometry.coords)[0]
            point = out_kml.newpoint(name=pm.name or "Без имени", coords=[coords])
            if pm.description:
                point.description = pm.description
    out_kml.save(filename)

def main():
    kml_data = parse_kml(INPUT_FILE)
    placemarks = extract_placemarks(kml_data)

    with_voltage = []
    without_voltage = []

    for pm in placemarks:
        desc = pm.description or ""
        if has_voltage(desc):
            with_voltage.append(pm)
        else:
            without_voltage.append(pm)

    write_kml(with_voltage, OUTPUT_WITH_VOLTAGE)
    write_kml(without_voltage, OUTPUT_NDI)

    print(f"✔ Готово! С напряжением: {len(with_voltage)} точек, НДИ: {len(without_voltage)}")

if __name__ == "__main__":
    main()
