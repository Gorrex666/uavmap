
window.ADSB = (() => {
    "use strict";

    let layer = null;
    let status = null;

    const markers = new Map();

    const SYMBOLS = {
        ...window.ADSB_ICONS,
        plane: `
            <path d="
                M 0,-14
                L 2,-11
                L 2,-4
                L 12,3
                L 12,6
                L 2,2
                L 2,9
                L 6,12
                L 6,14
                L 0,11
                L -6,14
                L -6,12
                L -2,9
                L -2,2
                L -12,6
                L -12,3
                L -2,-4
                L -2,-11 Z
            "/>
        `,

        diamond: `
            <path d="M0,-12 L9,0 L0,12 L-9,0 Z"/>
        `,

        triangle: `
            <path d="M0,-12 L10,10 L0,5 L-10,10 Z"/>
        `,

        radar: `
            <rect x="-5" y="-5"
                  width="10" height="10"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"/>
            <circle cx="0" cy="0" r="2"/>
        `,

        target: `
            <path d="
                M-11,-5 V-11 H-5
                M5,-11 H11 V-5
                M11,5 V11 H5
                M-5,11 H-11 V5
            "
            stroke="currentColor"
            stroke-width="2"
            fill="none"/>
            <path d="M0,-7 L5,6 L0,3 L-5,6 Z"/>
        `
    };

    function bool(value) {
        return ["yes", "true", "on", "1"]
            .includes(String(value).toLowerCase());
    }

    function number(value, fallback) {
        const result = Number(value);
        return Number.isFinite(result)
            ? result : fallback;
    }

    function color(value, fallback) {
        return /^#[0-9a-f]{6}$/i.test(value || "")
            ? value : fallback;
    }

    function init(map) {
        if (layer) return;

        layer = L.layerGroup().addTo(map);

        const control = L.control({
            position: "topleft"
        });

        control.onAdd = function () {
            status = L.DomUtil.create(
                "div", "adsb-status demo"
            );

            status.innerHTML = `
                <span class="adsb-status-dot"></span>
                ADS-B · Simulation
            `;

            return status;
        };

        control.addTo(map);
    }

    function icon(aircraft, settings) {
        const aircraftStyle =
            settings.icon_style === "auto"
            ? (aircraft.icon_type || "unknown")
            : settings.icon_style;

        const selectedSize =
            settings[aircraftStyle + "_size_px"]
            || settings.icon_size_px;

        const size = Math.max(
            8,
            Math.min(
                128,
                number(selectedSize, 24) * number(settings.icon_scale, 1.0)
            )
        );

        const fontSize = Math.max(
            8,
            Math.min(
                24,
                number(settings.label_font_size_px, 12)
            )
        );

        const iconColor = color(
            settings.icon_color, "#ffcf68"
        );

        const labelColor = color(
            settings.label_color, "#ffcf68"
        );

        const outline = color(
            settings.label_outline_color, "#000000"
        );

        const shape =
            SYMBOLS[aircraftStyle] ||
            SYMBOLS.plane;

        const track = bool(settings.rotate_icons)
            ? number(aircraft.track, 0)
            : 0;

        const bearing = Math.round(
            number(aircraft.demo_bearing, 0)
        );

        const altitude = Math.round(
            number(aircraft.altitude_m, 0)
        );

        const bearingText =
            String((bearing + 360) % 360)
                .padStart(3, "0") + "°";

        const labelStyle =
            ["plain", "boxed", "atc", "glass"]
                .includes(settings.label_style)
                ? settings.label_style : "plain";

        const labelClass =
            "adsb-label " +
            labelStyle +
            (bool(settings.label_outline)
                ? " outline" : "");

        const html = `
            <div style="
                --adsb-color:${iconColor};
    --adsb-icon-outline:${color(
        settings.icon_outline_color, "#665414"
    )};
    --adsb-icon-outline-width:${
        bool(settings.icon_outline)
        ? Math.max(0, Math.min(4,
            number(settings.icon_outline_width, 1.3)))
        : 0
    };
                --adsb-label-color:${labelColor};
                --adsb-outline:${outline};
                --adsb-font-size:${fontSize}px;
            ">
                <div class="adsb-symbol" style="
                    width:${size}px;
                    height:${size}px;
                ">
                    <svg viewBox="-32 -32 64 64"
                         style="transform:rotate(${track}deg)">
                        ${shape}
                    </svg>
                </div>

                <div class="${labelClass}" style="
                    top:${size + 3}px;
                    font-weight:${
                        bool(settings.label_bold)
                        ? "bold" : "normal"
                    };
                ">
                    ${
                        bool(settings.show_bearing)
                        ? `<div>${bearingText}</div>`
                        : ""
                    }
                    ${
                        bool(settings.show_altitude)
                        ? `<div>${altitude}</div>`
                        : ""
                    }
                </div>
            </div>
        `;

        return L.divIcon({
            className: "adsb-marker",
            html: html,
            iconSize: [size, size],
            iconAnchor: [size / 2, size / 2]
        });
    }

    function renderDemo(data) {
        if (!layer || data.source !== "simulation") {
            return;
        }

        const settings = data.settings || {};
        const aircraft = data.aircraft || [];
        const seen = new Set();

        if (!bool(settings.enabled)) {
            clear();
            return;
        }

        for (const a of aircraft) {
            if (!Number.isFinite(a.lat) ||
                !Number.isFinite(a.lon)) {
                continue;
            }

            if (a.altitude_m >
                number(settings.max_altitude_m, 3000)) {
                continue;
            }

            seen.add(a.id);

            const newIcon = icon(a, settings);
            let marker = markers.get(a.id);

            if (!marker) {
                marker = L.marker(
                    [a.lat, a.lon],
                    {
                        icon: newIcon,
                        interactive: false,
                        keyboard: false,
                        zIndexOffset: 500
                    }
                ).addTo(layer);

                markers.set(a.id, marker);
            } else {
                marker.setLatLng([a.lat, a.lon]);
                marker.setIcon(newIcon);
            }

            marker.setOpacity(
                Math.max(0, Math.min(
                    1, number(settings.icon_opacity, 1)
                ))
            );
        }

        for (const [id, marker] of markers) {
            if (!seen.has(id)) {
                layer.removeLayer(marker);
                markers.delete(id);
            }
        }

        if (status) {
            status.style.display =
                bool(settings.show_connection_status)
                ? "" : "none";

            status.innerHTML = `
                <span class="adsb-status-dot"></span>
                ADS-B DEMO · ${markers.size} aircraft
            `;
        }
    }

    function clear() {
        if (layer) layer.clearLayers();
        markers.clear();

        if (status) {
            status.textContent = "ADS-B · Offline";
        }
    }

    return {
        init,
        renderDemo,
        clear
    };
})();
