import json
import re

def parse_voltage_values(value):
    if not value:
        return []
    value = value.lower().replace('kv', '').replace('кв', '').replace(' ', '')
    parts = re.split(r'[;,]+', value)
    voltages = []
    for p in parts:
        try:
            v = int(float(p))
            if v < 1000:
                v *= 1000
            voltages.append(v)
        except:
            continue
    return voltages

def get_max_voltage_str(voltages):
    if not voltages:
        return None
    return f"{max(voltages) // 1000}кВ"

def format_name(voltage_str, old_name=""):
    name_part = old_name.strip().capitalize() if old_name else ""
    return f"ПС {voltage_str} {name_part}".strip()

def main():
    input_file = "all_substations.json"
    output_file = "all_substations_named.json"

    with open(input_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    updated_count = 0

    for el in data.get("elements", []):
        tags = el.setdefault("tags", {})
        voltage_raw = tags.get("voltage", "")
        voltages = parse_voltage_values(voltage_raw)
        voltage_str = get_max_voltage_str(voltages)

        if not voltage_str:
            continue  # Пропускаем объекты без напряжения

        old_name = tags.get("name", "")
        new_name = format_name(voltage_str, old_name)
        if tags.get("name", "") != new_name:
            tags["name"] = new_name
            updated_count += 1

    with open(output_file, "w", encoding="utf-8") as f_out:
        json.dump(data, f_out, ensure_ascii=False, indent=2)

    print(f"✅ Обновлено {updated_count} объектов")
    print(f"💾 Сохранено в {output_file}")

if __name__ == "__main__":
    main()
