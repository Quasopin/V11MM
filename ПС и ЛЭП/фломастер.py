import json
import simplekml

# Цветовая карта
VOLTAGE_COLOR_MAP = {
    "1150kV": simplekml.Color.red,
    "500kV": simplekml.Color.red,
    "220kV": simplekml.Color.blue,
    "110kV": simplekml.Color.yellow,
    "35kV": simplekml.Color.green,
    "unknown": simplekml.Color.gray
}

def get_voltage_category(voltage):
    try:
        parts = str(voltage).lower().replace('kv', '').replace('кв', '')
        numbers = [int(float(p)) for p in parts.replace(';', ',').split(',') if p.strip().isdigit()]
        if numbers:
            max_v = max(numbers)
            return f"{max_v // 1000}kV"
    except:
        pass
    return "unknown"

def main():
    input_file = "all_substations_named.json"
    output_file = "substations_colored.kml"

    with open(input_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    kml = simplekml.Kml()
    count = 0

    for el in data.get("elements", []):
        tags = el.get("tags", {})

        # Название — если нет, то прочерк
        name = tags.get("name", "").strip()
        if not name:
            name = "-"
            tags["name"] = name  # При желании можно сохранить обратно

        voltage_raw = tags.get("voltage", "")
        category = get_voltage_category(voltage_raw)
        color = VOLTAGE_COLOR_MAP.get(category, simplekml.Color.white)

        # Определим координаты
        lat = el.get("lat")
        lon = el.get("lon")
        if not lat or not lon:
            center = el.get("center", {})
            lat = center.get("lat")
            lon = center.get("lon")

        if lat and lon:
            pnt = kml.newpoint(name=name, coords=[(lon, lat)])
            pnt.description = f"Напряжение: {voltage_raw or 'не указано'}"
            pnt.style.iconstyle.color = color
            pnt.style.iconstyle.scale = 1.1
            count += 1

    kml.save(output_file)
    print(f"✅ Сохранено {count} точек в файл {output_file}")

if __name__ == "__main__":
    main()
