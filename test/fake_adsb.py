
#!/usr/bin/env python3

import json

SETTINGS = {
    "enabled": "yes",
    "icon_style": "plane",
    "icon_size_px": "24",
    "icon_color": "#ffcf68",
    "icon_opacity": "1.0",
    "rotate_icons": "yes",
    "show_bearing": "yes",
    "show_altitude": "yes",
    "label_font_size_px": "12",
    "label_color": "#ffcf68",
    "label_bold": "yes",
    "label_outline": "yes",
    "label_outline_color": "#000000",
    "label_style": "plain",
    "max_altitude_m": "3000",
    "prediction_enabled": "off",
    "show_connection_status": "yes",
}

AIRCRAFT = [
    {
        "id": "demo01",
        "lat": 0.020,
        "lon": -0.017,
        "altitude_m": 1250,
        "demo_bearing": 320,
        "track": 160,
    },
    {
        "id": "demo02",
        "lat": -0.014,
        "lon": 0.017,
        "altitude_m": 840,
        "demo_bearing": 130,
        "track": 55,
    },
    {
        "id": "demo03",
        "lat": 0.018,
        "lon": 0.026,
        "altitude_m": 2350,
        "demo_bearing": 55,
        "track": 280,
    },
    {
        "id": "demo04",
        "lat": -0.030,
        "lon": -0.010,
        "altitude_m": 4500,
        "demo_bearing": 198,
        "track": 90,
    },
]

if __name__ == "__main__":
    print(json.dumps({
        "source": "simulation",
        "status": "demo",
        "settings": SETTINGS,
        "aircraft": AIRCRAFT,
    }, indent=2))
