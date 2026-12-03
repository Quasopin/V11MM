import json
import simplekml

def main():
    input_file = "all_substations_named.json"
    output_file = "substations.kml"

    with open(input_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    elements = data.get("elements", [])
    kml = simplekml.Kml()

    count = 0

    for el in elements:
        tags = el.get("tags", {})
        name = tags.get("name", "Без названия")
        voltage = tags.get("voltage", "—")

        # Определим координаты
        lat = el.get("lat")
        lon = el.get("lon")

        # Или для way/relation – использовать центр
        if lat is None or lon is None:
            center = el.get("center")
            if center:
                lat = center.get("lat")
                lon = center.get("lon")

        if lat is None or lon is None:
            continue  # Пропускаем без координат

        pnt = kml.newpoint(name=name, coords=[(lon, lat)])
        pnt.description = f"Напряжение: {voltage}"
        count += 1

    kml.save(output_file)
    print(f"✅ Сохранено {count} точек в {output_file}")

if __name__ == "__main__":
    main()
