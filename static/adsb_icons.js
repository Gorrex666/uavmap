
window.ADSB_ICONS = {
    helicopter: `
        <path d="
            M0,-15 C-5,-15 -6,-7 -4,1
            L-1.5,8 L-1.5,14
            L-7,14 L-7,17
            L7,17 L7,14
            L1.5,14 L1.5,8 L4,1
            C6,-7 5,-15 0,-15 Z
        "/>
        <path class="line" d="M-15,-12 L15,10
                 M15,-12 L-15,10"/>
        <circle cx="0" cy="-1" r="2"/>
    `,

    light: `
        <path d="
            M0,-15 Q3,-15 3,-10
            L3,-4 L16,-3 L16,1
            L3,2 L2,11
            L8,13 L8,16 L0,14
            L-8,16 L-8,13 L-2,11
            L-3,2 L-16,1 L-16,-3
            L-3,-4 L-3,-10
            Q-3,-15 0,-15 Z
        "/>
    `,

    twin_prop: `
        <path d="
            M0,-17 L3,-12 L3,-4
            L7,-4 L7,-11 L10,-11
            L11,-4 L18,-2 L18,2
            L11,2 L10,7 L7,7 L7,2
            L3,3 L2,12 L9,15 L9,18
            L0,16 L-9,18 L-9,15
            L-2,12 L-3,3 L-7,2
            L-7,7 L-10,7 L-11,2
            L-18,2 L-18,-2 L-11,-4
            L-10,-11 L-7,-11 L-7,-4
            L-3,-4 L-3,-12 Z
        "/>
    `,

    small_jet: `
        <path d="
            M0,-20 Q4,-20 4,-8
            L4,-3 L15,8 L15,11
            L4,6 L2,14 L8,18
            L8,21 L0,18 L-8,21
            L-8,18 L-2,14 L-4,6
            L-15,11 L-15,8 L-4,-3
            L-4,-8 Q-4,-20 0,-20 Z
        "/>
    `,

    airliner: `
        <path d="
            M0,-22 Q5,-22 5,-9
            L5,-3 L19,9 L19,13
            L5,7 L3,16 L10,21
            L10,24 L0,21 L-10,24
            L-10,21 L-3,16 L-5,7
            L-19,13 L-19,9 L-5,-3
            L-5,-9 Q-5,-22 0,-22 Z
        "/>
        <rect x="-11" y="1" width="4"
              height="8" rx="2"/>
        <rect x="7" y="1" width="4"
              height="8" rx="2"/>
    `,

    heavy: `
        <path d="
            M0,-25 Q6,-25 6,-10
            L6,-4 L24,10 L24,14
            L6,8 L4,18 L13,25
            L13,28 L0,25 L-13,28
            L-13,25 L-4,18 L-6,8
            L-24,14 L-24,10 L-6,-4
            L-6,-10 Q-6,-25 0,-25 Z
        "/>
        <rect x="-13" y="1" width="5"
              height="10" rx="2"/>
        <rect x="8" y="1" width="5"
              height="10" rx="2"/>
    `,

    // four-engine propeller (C-130, A400M): high straight wing, four nacelles
    four_prop: `
        <rect x="-23" y="-6" width="46" height="6" rx="1.5"/>
        <rect x="-18.5" y="-11" width="4" height="10" rx="2"/>
        <rect x="-11" y="-11" width="4" height="10" rx="2"/>
        <rect x="7" y="-11" width="4" height="10" rx="2"/>
        <rect x="14.5" y="-11" width="4" height="10" rx="2"/>
        <path d="
            M0,-21 Q3.5,-21 3.5,-14
            L3.5,13 L10,16 L10,19
            L0,17.5 L-10,19 L-10,16
            L-3.5,13 L-3.5,-14
            Q-3.5,-21 0,-21 Z
        "/>
    `,

    // four-engine jet (747, A340, A380): large swept wing, four engines
    quad_jet: `
        <path d="
            M0,-27 Q6,-27 6,-11
            L6,-5 L26,10 L26,14
            L6,8 L4,19 L13,26
            L13,29 L0,26 L-13,29
            L-13,26 L-4,19 L-6,8
            L-26,14 L-26,10 L-6,-5
            L-6,-11 Q-6,-27 0,-27 Z
        "/>
        <rect x="-14.5" y="0" width="4" height="8" rx="2"/>
        <rect x="10.5" y="0" width="4" height="8" rx="2"/>
        <rect x="-21.5" y="5.5" width="4" height="8" rx="2"/>
        <rect x="17.5" y="5.5" width="4" height="8" rx="2"/>
    `,

    // glider: very long thin straight wings, slim body
    glider: `
        <path d="
            M0,-14 Q1.6,-14 1.6,-9
            L1.6,-3 L28,-2 L28,0.5
            L1.6,1.5 L1,14 L6,15
            L6,17 L0,16.5 L-6,17
            L-6,15 L-1,14 L-1.6,1.5
            L-28,0.5 L-28,-2 L-1.6,-3
            L-1.6,-9 Q-1.6,-14 0,-14 Z
        "/>
    `,

    // balloon, seen from above: envelope and basket
    balloon: `
        <circle cx="0" cy="-3" r="11"/>
        <path class="line" d="M-4,6 L-2.5,11 M4,6 L2.5,11"/>
        <rect x="-3.5" y="11" width="7" height="5" rx="1"/>
    `,

    // drone: four arms with rotors
    drone: `
        <path class="line" d="M-10,-10 L10,10 M10,-10 L-10,10"/>
        <circle cx="-11" cy="-11" r="4.5"/>
        <circle cx="11" cy="-11" r="4.5"/>
        <circle cx="-11" cy="11" r="4.5"/>
        <circle cx="11" cy="11" r="4.5"/>
        <rect x="-4.5" y="-5.5" width="9" height="11" rx="2.5"/>
    `,

    // airport ground vehicle, seen from above
    ground_vehicle: `
        <rect x="-5.5" y="-10" width="11" height="20" rx="2.5"/>
        <rect x="-4" y="-6" width="8" height="3.5" rx="1" fill="#665414"/>
    `,

    // type and size not known: a plain plane (not a diamond, as FlightRadar24 does)
    unknown: `
        <path d="
            M0,-14 L2,-11 L2,-4 L12,3 L12,6 L2,2 L2,9 L6,12 L6,14
            L0,11 L-6,14 L-6,12 L-2,9 L-2,2 L-12,6 L-12,3 L-2,-4 L-2,-11 Z
        "/>
    `
};
