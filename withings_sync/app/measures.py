"""Übersetzt Withings-Messgruppen in Sensoren."""
from datetime import datetime, timezone

# Typ: (Schlüssel, Name, Einheit, device_class, Nachkommastellen, Icon, aktiv)
TYPES = {
    1: ("gewicht", "Gewicht", "kg", "weight", 1, None, True),
    4: ("groesse", "Größe", "m", "distance", 2, None, True),
    5: ("fettfreie_masse", "Fettfreie Masse", "kg", "weight", 1, None, True),
    6: ("koerperfett", "Körperfett", "%", None, 1, "mdi:percent", True),
    8: ("fettmasse", "Fettmasse", "kg", "weight", 1, None, True),
    11: ("puls", "Puls", "bpm", None, 0, "mdi:heart-pulse", True),
    76: ("muskelmasse", "Muskelmasse", "kg", "weight", 1, None, True),
    77: ("wasser", "Körperwasser", "kg", "weight", 1, None, True),
    88: ("knochenmasse", "Knochenmasse", "kg", "weight", 2, None, True),
    91: ("pulswelle", "Pulswellengeschwindigkeit", "m/s", "speed", 1, None, False),
    130: ("ekg", "EKG-Ergebnis laut Withings", None, "enum", None, "mdi:heart-flash", True),
    155: ("gefaessalter", "Gefäßalter", "Jahre", None, 0, "mdi:heart-cog", True),
    158: ("nerven_links", "Nervenwert linker Fuß", None, None, 0, "mdi:foot-print", False),
    159: ("nerven_rechts", "Nervenwert rechter Fuß", None, None, 0, "mdi:foot-print", False),
    167: ("nerven", "Nervenwert Füße", None, None, 0, "mdi:foot-print", False),
    168: ("wasser_extrazellulaer", "Extrazelluläres Wasser", "kg", "weight", 1, None, True),
    169: ("wasser_intrazellulaer", "Intrazelluläres Wasser", "kg", "weight", 1, None, True),
    170: ("viszeralfett", "Viszeralfett", None, None, 1, "mdi:stomach", True),
    173: ("fettfrei", "Fettfreie Masse", "kg", "weight", 2, None, True),
    174: ("fett", "Fettmasse", "kg", "weight", 2, None, True),
    175: ("muskeln", "Muskelmasse", "kg", "weight", 2, None, True),
    226: ("grundumsatz", "Grundumsatz", "kcal/d", None, 0, "mdi:fire", True),
    227: ("stoffwechselalter", "Stoffwechselalter", "Jahre", None, 0, "mdi:account-clock", True),
}
SEGMENTS = {173, 174, 175}
POSITIONS = {2: ("arm_rechts", "rechter Arm"), 3: ("arm_links", "linker Arm"),
             10: ("bein_links", "linkes Bein"), 11: ("bein_rechts", "rechtes Bein"),
             12: ("rumpf", "Rumpf")}
ECG = {0: "Negativ", 1: "Positiv", 2: "Nicht eindeutig", 3: "Kein Signal", 4: "Andere",
       5: "Rauschen", 6: "Niedrige Herzfrequenz", 7: "Hohe Herzfrequenz",
       8: "Nicht eindeutig", 9: "Negativ, normale Herzfrequenz",
       10: "Negativ, hohe Herzfrequenz", 11: "Positiv, normale Herzfrequenz",
       12: "Positiv, hohe Herzfrequenz", 13: "Keine Diagnose"}
AMBIGUOUS = 1  # Gerät konnte die Messung keiner Person sicher zuordnen


def parse(groups):
    """Neuester Wert je Sensor: {Schlüssel: (Beschreibung, Wert, Messzeitpunkt)}."""
    out, newest = {}, None
    usable = [g for g in groups if g.get("category") == 1 and g.get("attrib") != AMBIGUOUS]
    for group in sorted(usable, key=lambda g: g["date"], reverse=True):
        for m in group["measures"]:
            spec = TYPES.get(m["type"])
            if spec is None:
                continue
            key, name, unit, dclass, digits, icon, enabled = spec
            if m["type"] in SEGMENTS:
                pos = POSITIONS.get(m.get("position"))
                if pos is None:
                    continue
                key, name = f"{key}_{pos[0]}", f"{name} {pos[1]}"
            if key in out:
                continue
            if m["type"] == 130:
                value = ECG.get(m["value"])
                if value is None:
                    continue
            else:
                value = round(m["value"] * 10 ** m["unit"], 3)
            if m["type"] != 4 and newest is None:
                newest = group["date"]
            out[key] = (config(name, unit, dclass, digits, icon, enabled), value, group["date"])
    if "gewicht" in out and out.get("groesse", (0, 0))[1]:
        bmi = round(out["gewicht"][1] / out["groesse"][1] ** 2, 1)
        out["bmi"] = (config("BMI", None, None, 1, "mdi:human", True), bmi, out["gewicht"][2])
    # Eigene Zeitpunkte: Gewicht kommt bei jedem Wiegen, die Analyse nicht immer
    times = [("letzte_messung", "Letzte Messung", newest),
             ("zeit_gewicht", "Letztes Wiegen", out.get("gewicht", (0, 0, None))[2]),
             ("zeit_koerperanalyse", "Letzte Körperanalyse", out.get("koerperfett", (0, 0, None))[2])]
    for key, name, date in times:
        if date is not None:
            out[key] = ({"name": name, "device_class": "timestamp", "force_update": True},
                        datetime.fromtimestamp(date, timezone.utc).isoformat(), date)
    return out


def config(name, unit, dclass, digits, icon, enabled):
    # Gleicher Wert bei einer neuen Messung soll trotzdem als neue Messung zählen
    cfg = {"name": name, "force_update": True}
    if unit:
        cfg["unit_of_measurement"] = unit
    if dclass:
        cfg["device_class"] = dclass
    if dclass == "enum":
        cfg["options"] = sorted(set(ECG.values()))
    else:
        cfg["state_class"] = "measurement"
        cfg["suggested_display_precision"] = digits
    if icon:
        cfg["icon"] = icon
    if not enabled:
        cfg["enabled_by_default"] = False
    return cfg
