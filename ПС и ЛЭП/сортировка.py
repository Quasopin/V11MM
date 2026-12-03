import json

def main():
    input_file = "all_substations.json"
    output_file = "substations_with_voltage.json"

    with open(input_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    elements = data.get("elements", [])
    filtered_elements = []

    for el in elements:
        tags = el.get("tags", {})
        voltage = tags.get("voltage", "").strip()

        if voltage:
            filtered_elements.append(el)

    print(f"Всего объектов: {len(elements)}")
    print(f"Объектов с напряжением: {len(filtered_elements)}")

    data["elements"] = filtered_elements

    with open(output_file, "w", encoding="utf-8") as f_out:
        json.dump(data, f_out, ensure_ascii=False, indent=2)

    print(f"Файл с объектами с напряжением сохранён как {output_file}")

if __name__ == "__main__":
    main()
