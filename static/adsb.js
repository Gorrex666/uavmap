
window.ADSB = (() => {
    "use strict";

    let layer = null;
    let status = null;      // the small box: status dot, airport, radius, A button
    let dot = null, placeLabel = null, range = null, animButton = null;
    let liveBounds = null;
    let lastRender = null;  // to redraw at once when A is clicked
    let origin = null;      // the drone's position [lat, lon]: labels show the bearing from it
    let freshnessTimer = null;
    let animation = null;   // dead reckoning between updates (live mode)
    let lastFrame = -Infinity;
    let showLead = false;

    const markers = new Map();
    const leadMarkers = new Map();
    const motion = new Map();   // id -> what the animation needs to move that marker
    // id -> the report being glided and the correction still being blended in (smoothing_ms)
    const glides = new Map();
    const SNAP_M = 1000;        // a correction this large is a real jump: no blending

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
            <rect class="line" x="-5" y="-5"
                  width="10" height="10"/>
            <circle cx="0" cy="0" r="2"/>
        `,

        target: `
            <path class="line" d="
                M-11,-5 V-11 H-5
                M5,-11 H11 V-5
                M11,5 V11 H5
                M-5,11 H-11 V5
            "/>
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

    // Leaflet puts markers on whole pixels. A 250 km/h aircraft at zoom 13 crosses only
    // ~4 pixels a second, so it would step a few times a second however often it is moved.
    // Aircraft markers keep the fraction, so the 30 fps movement shows as a glide.
    let newMarker = null;
    function smoothMarkers() {
        if (!L.Marker || typeof L.Marker.extend !== "function") return L.marker;   // test stand-in
        const Smooth = L.Marker.extend({
            update() {
                if (this._icon && this._map) {
                    // latLngToLayerPoint() rounds too: project without it
                    const pos = this._map.project(this._latlng).subtract(this._map.getPixelOrigin());
                    L.DomUtil.setPosition(this._icon, pos);
                    if (this._shadow) L.DomUtil.setPosition(this._shadow, pos);
                    this._zIndex = Math.round(pos.y) + this.options.zIndexOffset;   // z-index must be whole
                    this._resetZIndex();
                }
                return this;
            }
        });
        return (latlng, options) => new Smooth(latlng, options);
    }

    function init(map) {
        if (layer) return;
        newMarker = smoothMarkers();

        layer = L.layerGroup().addTo(map);
        showLead = map.getZoom() >= 17;
        map.on("zoomend", () => {
            const visible = map.getZoom() >= 17;
            if (visible === showLead) return;
            showLead = visible;
            if (lastRender) render(lastRender.data, lastRender.measuredSince);
        });

        const control = L.control({
            position: "topleft"
        });

        control.onAdd = function () {
            status = L.DomUtil.create("div", "adsb-status");
            dot = L.DomUtil.create("span", "adsb-dot", status);
            placeLabel = L.DomUtil.create("span", "adsb-place", status);
            range = L.DomUtil.create("span", "adsb-range", status);
            animButton = L.DomUtil.create("button", "adsb-anim", status);
            animButton.type = "button";
            animButton.textContent = "A";
            L.DomEvent.disableClickPropagation(status);
            placeLabel.onclick = () => {   // the airport: fit the search area on the map
                if (liveBounds) map.fitBounds(liveBounds, { padding: [24, 24], maxZoom: 16 });
            };
            animButton.onclick = toggleAnimation;

            return status;
        };

        control.addTo(map);
    }

    // A: aircraft glide between updates, or jump. Saved in config.ini [adsb] animate_aircraft
    // (every open tab follows at its next update); this tab redraws at once.
    function toggleAnimation() {
        if (!lastRender) return;
        const settings = lastRender.data.settings || {};
        const on = !bool(settings.animate_aircraft ?? "yes");
        const data = { ...lastRender.data, settings: { ...settings, animate_aircraft: on ? "yes" : "no" } };
        render(data, lastRender.measuredSince);
        if (typeof fetch === "function") {
            fetch("/api/adsb", { method: "POST", headers: { "Content-Type": "application/json" },
                                 body: JSON.stringify({ animate: on }) }).catch(() => {});
        }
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

        // bearing from the drone to the aircraft; none without a drone position
        const bearing = Number.isFinite(aircraft.bearing) ? Math.round(aircraft.bearing) % 360 : null;

        // metres above sea level; GND on the ground; ~ = pressure altitude that could not be
        // corrected for the day's pressure (no aircraft nearby sending GNSS altitude)
        const altitude = aircraft.on_ground
            ? "GND"
            : (aircraft.altitude_source === "baro" ? "~" : "")
              + Math.round(number(aircraft.altitude_m, 0));

        const bearingText = bearing === null ? ""
            : String((bearing + 360) % 360).padStart(3, "0") + "°";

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
                        bool(settings.show_bearing) && bearingText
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

    // Where a live aircraft is at time `now`: its reported position moved along its track
    // at its ground speed for the age of that position (age_ms when the snapshot was
    // requested, plus the time since). Without speed or track: the reported position.
    function predict(a, measuredSince, now, settings) {
        const speed = number(a.speed_mps, NaN), track = number(a.track, NaN);
        const age = number(a.age_ms, NaN) + (now - measuredSince);
        if (!bool(settings.animate_aircraft ?? "yes") || !(speed > 0) || !Number.isFinite(track)
                || !Number.isFinite(age)) {
            return { lat: a.lat, lon: a.lon, moving: false };
        }
        return { ...project(a, track, speed * Math.max(0, age) / 1000), moving: true };
    }

    // The page asks the app 4 times a second, but a new report comes about once a second.
    // A new report usually puts the aircraft a few metres (sometimes tens) from where the glide
    // had it: turns, speed changes, the two networks' timing. Instead of jumping there, the
    // difference is blended out over smoothing_ms (smoothstep: no jump in position or speed).
    function fade(elapsed, ms) {
        if (!(ms > 0) || elapsed >= ms) return 0;
        const s = Math.max(0, elapsed) / ms;
        return 1 - s * s * (3 - 2 * s);
    }

    // where the marker is drawn: the glide, plus what is left of the last correction
    function position(m, now) {
        const p = predict(m.a, m.measuredSince, now, m.settings);
        if (!p.moving || !m.fix) return p;
        const w = fade(now - m.fix.start, m.fix.ms);
        if (w <= 0) {
            m.fix = null;
            return p;
        }
        return { lat: p.lat + m.fix.lat * w, lon: p.lon + m.fix.lon * w, moving: true };
    }

    function metres(a, b) {
        const k = Math.PI / 180;
        const x = ((b.lon - a.lon + 540) % 360 - 180) * Math.cos((a.lat + b.lat) / 2 * k);
        return 6371000 * k * Math.hypot(x, b.lat - a.lat);
    }

    // m for a live aircraft: the same report keeps its first time base (no small re-basing on
    // every poll); a new one starts a correction from where the marker is now
    function glide(m, now) {
        const a = m.a;
        const key = [a.lat, a.lon, a.track, a.speed_mps].join(",");
        const before = glides.get(a.id);
        if (before && before.key === key) {
            m.a = { ...a, age_ms: before.age_ms };
            m.measuredSince = before.measuredSince;
            m.fix = before.fix;
        } else {
            m.fix = null;
            const smoothing = Math.max(0, Math.min(5000, number(m.settings.smoothing_ms, 1000)));
            const target = predict(a, m.measuredSince, now, m.settings);
            if (before && smoothing > 0 && target.moving) {
                const was = position({ ...before, settings: m.settings }, now);
                const off = metres(was, target);
                if (off > 0.01 && off < SNAP_M) {
                    m.fix = { lat: was.lat - target.lat, lon: (was.lon - target.lon + 540) % 360 - 180,
                              start: now, ms: smoothing };
                }
            }
        }
        glides.set(a.id, { key, a: m.a, age_ms: m.a.age_ms, measuredSince: m.measuredSince,
                           get fix() { return m.fix; } });
        return m;
    }

    function project(position, track, distance) {
        const d = distance / 6371000;   // metres -> radians on the Earth
        const t = track * Math.PI / 180;
        const lat1 = position.lat * Math.PI / 180, lon1 = position.lon * Math.PI / 180;
        const lat2 = Math.asin(Math.sin(lat1) * Math.cos(d) + Math.cos(lat1) * Math.sin(d) * Math.cos(t));
        const lon2 = lon1 + Math.atan2(Math.sin(t) * Math.sin(d) * Math.cos(lat1),
                                       Math.cos(d) - Math.sin(lat1) * Math.sin(lat2));
        return { lat: lat2 * 180 / Math.PI, lon: ((lon2 * 180 / Math.PI) + 540) % 360 - 180 };
    }

    function leadCoordinates(a, displayed, leadMs) {
        const estimate = project(displayed, a.track, a.speed_mps * leadMs / 1000);
        // Keep both markers in the same copy of the map when a lead crosses the antimeridian.
        const wrap = Math.round((displayed.lon - estimate.lon) / 360) * 360;
        return [estimate.lat, estimate.lon + wrap];
    }

    function removeLead(id) {
        const marker = leadMarkers.get(id);
        if (!marker) return;
        layer.removeLayer(marker);
        leadMarkers.delete(id);
    }

    // Bearing from a point (the drone) to an aircraft, degrees from true north.
    function bearingFrom(center, lat, lon) {
        const r = Math.PI / 180, [clat, clon] = center;
        const y = Math.sin((lon - clon) * r) * Math.cos(lat * r);
        const x = Math.cos(clat * r) * Math.sin(lat * r)
                  - Math.sin(clat * r) * Math.cos(lat * r) * Math.cos((lon - clon) * r);
        return (Math.atan2(y, x) / r + 360) % 360;
    }

    // what the label shows: the bearing from the drone to where the aircraft is drawn
    function labelled(a, p) {
        return { ...a, bearing: origin ? bearingFrom(origin, p.lat, p.lon) : null };
    }

    function setOrigin(position) {
        origin = Array.isArray(position) && position.every(Number.isFinite) ? position : null;
    }

    function place(marker, m, now) {
        const p = position(m, now);
        if (m.lead) m.lead.setLatLng(leadCoordinates(m.a, p, m.leadMs));
        const shown = labelled(m.a, p);
        const previous = marker.getLatLng();
        if (previous.lat !== p.lat || previous.lng !== p.lon) marker.setLatLng([p.lat, p.lon]);
        // between two reports only the bearing in the label changes, in whole degrees: every screen
        // frame comes here, so the label is not put together again for nothing
        const bearing = shown.bearing === null ? null : Math.round(shown.bearing);
        if (bearing !== m.bearing) {
            m.bearing = bearing;
            const appearance = icon(shown, m.settings);
            if (marker.options.icon.options.html !== appearance.html) marker.setIcon(L.divIcon(appearance));
        }
        return p.moving;
    }

    function stopAnimation() {
        if (animation === null) return;
        // the one it is (a screen frame and a timer may have the same number: clearing both could stop another timer)
        if (typeof requestAnimationFrame === "function") cancelAnimationFrame(animation);
        else clearTimeout(animation);
        animation = null;
    }

    function animate() {
        stopAnimation();
        if (!motion.size) return;
        // Every screen frame by default (config.ini [map] aircraft_icon_rate = 0): the aircraft moves a little on
        // each refresh. A lower rate held each position for 2 or more frames: a stutter.
        // Positions use the frame's own time, so the steps stay even.
        const frame = (frameTime) => {
            animation = null;
            const now = Number.isFinite(frameTime) ? frameTime : performance.now();
            const [first] = motion.values();
            const cap = number(first.settings.aircraft_icon_rate, 0);
            const fps = cap > 0 ? Math.max(1, Math.min(240, cap)) : 0;
            if (!fps || now - lastFrame >= 1000 / fps - 2) {
                lastFrame = now;
                for (const [id, m] of motion) {
                    const marker = markers.get(id);
                    if (!marker || !place(marker, m, now)) motion.delete(id);
                }
            }
            if (motion.size) {
                animation = typeof requestAnimationFrame === "function"
                    ? requestAnimationFrame(frame) : setTimeout(frame, fps ? 1000 / fps : 16);
            }
        };
        animation = typeof requestAnimationFrame === "function"
            ? requestAnimationFrame(frame) : setTimeout(frame, 0);
    }

    function render(data, measuredSince = performance.now()) {
        clearTimeout(freshnessTimer);
        lastRender = { data, measuredSince };
        stopAnimation();
        motion.clear();
        if (!layer) return;
        const demo = data.source === "simulation" && data.demo;
        const live = data.live === true || data.source === "adsb.fi";
        if ((!demo && !live) || !data.active) {
            clear();
            return;
        }

        const settings = data.settings || {};
        const leadMs = Math.max(0, number(settings.aircraft_position_lead_ms, 330));
        const aircraft = live || ["fresh", "stale"].includes(data.status)
            ? data.aircraft : [];
        const seen = new Set();
        const now = performance.now();
        const elapsed = now - measuredSince;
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

            const m = { a, measuredSince, settings, leadMs };
            const animated = live && bool(settings.animate_aircraft ?? "yes");
            if (animated) glide(m, now);
            else glides.delete(a.id);
            const p = live ? position(m, now) : { lat: a.lat, lon: a.lon };
            const appearance = icon(labelled(a, p), settings);
            let marker = markers.get(a.id);
            if (p.moving) motion.set(a.id, m);

            if (!marker) {
                marker = newMarker(
                    [p.lat, p.lon],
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
                if (previous.lat !== p.lat || previous.lng !== p.lon) {
                    marker.setLatLng([p.lat, p.lon]);
                }
                if (marker.options.icon.options.html !== appearance.html) {
                    marker.setIcon(L.divIcon(appearance));
                }
                if (marker.options.opacity !== opacity) marker.setOpacity(opacity);
            }

            if (showLead && live && quality === "fresh" && !a.on_ground && opacity > 0 && leadMs > 0
                    && Number.isFinite(a.speed_mps) && a.speed_mps > 0 && Number.isFinite(a.track)) {
                const coordinates = leadCoordinates(a, p, leadMs);
                m.lead = leadMarkers.get(a.id);
                if (m.lead) {
                    m.lead.setLatLng(coordinates);
                    if (m.lead.options.opacity !== opacity) m.lead.setOpacity(opacity);
                } else {
                    m.lead = newMarker(coordinates, {
                        icon: L.divIcon({ className: "adsb-marker", iconSize: [8, 8], iconAnchor: [4, 4],
                            html: '<span class="adsb-lead-diamond" role="img" aria-label="Estimated aircraft position"></span>' }),
                        opacity, interactive: false, keyboard: false, zIndexOffset: 510
                    }).addTo(layer);
                    leadMarkers.set(a.id, m.lead);
                }
            } else {
                removeLead(a.id);
            }
        }

        for (const [id, marker] of markers) {
            if (!seen.has(id)) {
                layer.removeLayer(marker);
                markers.delete(id);
                glides.delete(id);
                removeLead(id);
            }
        }

        if (status) {
            const radius = number(settings.display_radius_km, 10);
            liveBounds = live && Array.isArray(data.center)
                ? L.latLng(data.center).toBounds(Math.max(1, radius * 2000))
                : null;
            status.style.display = live || bool(settings.show_connection_status) ? "" : "none";
            // say what the filters left out, so a quiet map is not a mystery (config.ini [adsb])
            const h = data.hidden || {};
            const hiddenText = [
                h.ground && `${h.ground} on the ground`,
                h.altitude && `${h.altitude} above ${number(settings.max_altitude_m, 3000)} m`,
                h.distance && `${h.distance} outside ${radius} km`,
                h.old && `${h.old} with an old position`
            ].filter(Boolean).join(", ");
            const code = data.airport && /^[A-Z0-9]{3,4}$/.test(data.airport.code || "")
                ? data.airport.code : "";
            let state, label, lines;
            if (live) {
                state = { connected: "ok", waiting: "wait", rate_limited: "wait" }[data.status] || "bad";
                label = code || (Array.isArray(data.center)
                    ? data.center.map(v => Number(v).toFixed(2)).join(", ") : "?");
                const name = data.airport && data.airport.name ? ` (${data.airport.name})` : "";
                // one line per network: "adsb.fi: connected (answer 0.4 s) · airplanes.live: no data"
                const said = { connected: "connected", waiting: "waiting", rate_limited: "limiting requests",
                               unavailable: "no data", refused: "refused (403)" };
                const nets = data.sources && Object.keys(data.sources).length
                    ? data.sources : { [data.source || "adsb.fi"]: data.status };
                // per network: answer time, aircraft it sends that are shown, how many only it sends
                const took = n => {
                    const ms = (data.answer_ms || {})[n], c = (data.source_counts || {})[n];
                    const parts = [];
                    if (nets[n] === "connected" && typeof ms === "number" && ms >= 0) parts.push(`answer ${(ms / 1000).toFixed(1)} s`);
                    if (c && typeof c.shown === "number") parts.push(`${c.shown} aircraft` + (c.only ? `, ${c.only} only here` : ""));
                    const note = (data.source_notes || {})[n];
                    if (note) parts.push(note);
                    return parts.length ? ` (${parts.join(", ")})` : "";
                };
                lines = [
                    data.status === "unknown_airport"
                        ? `Unknown airport code${code ? " " + code : ""}: set config.ini [adsb] airport.`
                        : Object.entries(nets).map(([n, s]) => `${n}: ${said[s] || "waiting"}${took(n)}`).join("\n") + ".",
                    `${label}${name}, within ${radius} km.`,
                    `${markers.size} aircraft shown` + (hiddenText ? ` · hidden: ${hiddenText}.` : "."),
                    `Information only, not for avoiding traffic. Data: ${Object.keys(nets).join(", ")}.`,
                    "Click the airport to fit the area. A: aircraft glide between updates ("
                        + (bool(settings.animate_aircraft ?? "yes") ? "on" : "off") + ")."
                ];
            } else {
                state = { fresh: "ok", stale: "wait" }[data.status] || "bad";
                label = "DEMO";
                lines = [`Fictional aircraft: ${markers.size} shown.`,
                         "Information only, not for avoiding traffic."];
            }
            dot.className = "adsb-dot " + state;
            placeLabel.textContent = label;
            placeLabel.classList.toggle("fits", !!liveBounds);
            range.textContent = live ? `· ${radius} k` : `· ${markers.size}`;
            animButton.hidden = !live;
            animButton.classList.toggle("on", bool(settings.animate_aircraft ?? "yes"));
            status.title = lines.join("\n");
        }
        animate();
        if (Number.isFinite(nextTransition)) {
            const delay = Math.ceil(measuredSince + nextTransition - performance.now());
            freshnessTimer = setTimeout(() => render(data, measuredSince),
                                        Math.max(0, Math.min(delay, 2147483647)));
        }
    }

    function clear() {
        clearTimeout(freshnessTimer);
        stopAnimation();
        lastRender = null;
        motion.clear();
        liveBounds = null;
        if (layer) layer.clearLayers();
        markers.clear();
        leadMarkers.clear();
        glides.clear();

        if (status) {
            status.style.display = "none";
        }
    }

    return {
        init,
        render,
        clear,
        setOrigin
    };
})();
