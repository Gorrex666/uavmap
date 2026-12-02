
window.ADSB = (() => {
    "use strict";

    let layer = null;
    let status = null;
    let statusMessage = null;
    let areaButton = null;
    let liveBounds = null;
    let freshnessTimer = null;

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

            statusMessage = L.DomUtil.create("span", "", status);
            areaButton = L.DomUtil.create("button", "", status);
            areaButton.type = "button";
            areaButton.textContent = "Show live area";
            areaButton.hidden = true;
            L.DomEvent.disableClickPropagation(status);
            areaButton.onclick = () => {
                if (liveBounds) map.fitBounds(liveBounds, { padding: [24, 24], maxZoom: 16 });
            };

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
            number(aircraft.bearing ?? aircraft.demo_bearing, 0)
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

        return {
            className: "adsb-marker",
            html: html,
            iconSize: [size, size],
            iconAnchor: [size / 2, size / 2]
        };
    }

    function render(data, measuredSince = performance.now()) {
        clearTimeout(freshnessTimer);
        if (!layer) return;
        const demo = data.source === "simulation" && data.demo;
        const live = data.source === "adsb.fi";
        if ((!demo && !live) || !data.active) {
            clear();
            return;
        }

        const settings = data.settings || {};
        const aircraft = live || ["fresh", "stale"].includes(data.status)
            ? data.aircraft : [];
        const seen = new Set();
        const elapsed = performance.now() - measuredSince;
        let nextTransition = Infinity;
        const baseOpacity = Math.max(0, Math.min(1, number(settings.icon_opacity, 1)));
        const staleOpacity = Math.max(0, Math.min(1, number(settings.stale_icon_opacity, 0.35)));

        for (const a of aircraft) {
            let quality = live ? a.quality : data.status;
            if (live) {
                if (elapsed >= a.expire_in_ms) continue;
                if (elapsed >= a.stale_in_ms) quality = "stale";
                const deadline = quality === "fresh" ? a.stale_in_ms : a.expire_in_ms;
                if (Number.isFinite(deadline)) nextTransition = Math.min(nextTransition, deadline);
            }
            if (quality !== "fresh" && quality !== "stale") continue;
            const opacity = quality === "stale" ? baseOpacity * staleOpacity : baseOpacity;
            if (!Number.isFinite(a.lat) ||
                !Number.isFinite(a.lon)) {
                continue;
            }

            if (a.altitude_m >
                number(settings.max_altitude_m, 3000)) {
                continue;
            }

            seen.add(a.id);

            const appearance = icon(a, settings);
            let marker = markers.get(a.id);

            if (!marker) {
                marker = L.marker(
                    [a.lat, a.lon],
                    {
                        icon: L.divIcon(appearance),
                        opacity,
                        interactive: false,
                        keyboard: false,
                        zIndexOffset: 500
                    }
                ).addTo(layer);

                markers.set(a.id, marker);
            } else {
                const previous = marker.getLatLng();
                if (previous.lat !== a.lat || previous.lng !== a.lon) {
                    marker.setLatLng([a.lat, a.lon]);
                }
                if (marker.options.icon.options.html !== appearance.html) {
                    marker.setIcon(L.divIcon(appearance));
                }
                if (marker.options.opacity !== opacity) marker.setOpacity(opacity);
            }
        }

        for (const [id, marker] of markers) {
            if (!seen.has(id)) {
                layer.removeLayer(marker);
                markers.delete(id);
            }
        }

        if (status) {
            liveBounds = live && Array.isArray(data.center)
                ? L.latLng(data.center).toBounds(Math.max(1, number(settings.display_radius_km, 10) * 2000))
                : null;
            areaButton.hidden = !liveBounds;
            status.style.display =
                live || bool(settings.show_connection_status)
                ? "" : "none";

            status.classList.toggle("demo", data.status === "fresh" || data.status === "connected");
            const message = {
                fresh: `${markers.size} aircraft`,
                stale: `${markers.size} aircraft · Stale`,
                expired: "Expired",
                offline: "Waiting for simulation"
            }[data.status] || "Waiting for simulation";
            const code = data.airport && /^[A-Z0-9]{3,4}$/.test(data.airport.code || "")
                ? data.airport.code : "";
            const liveMessage = {
                connected: `${markers.size} aircraft`,
                waiting: "Waiting for data",
                unavailable: "Feed unavailable",
                rate_limited: "Provider rate limit",
                unknown_airport: `Unknown airport code${code ? " " + code : ""}: set config.ini [adsb] airport`
            }[data.status] || "Waiting for data";
            const where = code && data.status !== "unknown_airport" ? ` · ${code}` : "";
            statusMessage.innerHTML = live
                ? `<span class="adsb-status-dot"></span>
                   ADS-B LIVE${where} · ${liveMessage} · Informational · <a href="https://adsb.fi/" target="_blank" rel="noopener">adsb.fi</a>`
                : `<span class="adsb-status-dot"></span> ADS-B DEMO · ${message}`;
        }
        if (Number.isFinite(nextTransition)) {
            const delay = Math.ceil(measuredSince + nextTransition - performance.now());
            freshnessTimer = setTimeout(() => render(data, measuredSince),
                                        Math.max(0, Math.min(delay, 2147483647)));
        }
    }

    function clear() {
        clearTimeout(freshnessTimer);
        liveBounds = null;
        if (layer) layer.clearLayers();
        markers.clear();

        if (status) {
            status.style.display = "none";
        }
    }

    return {
        init,
        render,
        clear
    };
})();
