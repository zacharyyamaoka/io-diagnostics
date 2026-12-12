"""Custom type icons for rows no stock set draws well (Zach, 2026-12-11: "we're just doing Lucide icons primarily, but
then when they don't fit ... I do want to make some custom ones" — the CAN adapter, servo controller, motor and joint).

Drawn on Lucide's grid so they sit in the same set: 24-unit viewBox, 2 px stroke, round caps and joins, no fill, ~2 px
padding. Referenced from docs/type_icons.py as "X:<name>"; docs/build_type_icons.py renders them beside the stock ones.
"""

from __future__ import annotations

CUSTOM: dict[str, str] = {
    # ----- CAN adapter (fdcanusb: a USB stick with a CAN pair coming out of it)
    "can-stick-pair": '<path d="M10 2h4v4h-4z" /><rect x="7" y="6" width="10" height="10" rx="2" /><path d="M10 16c0 2 4 2 4 4v2" /><path d="M14 16c0 2-4 2-4 4v2" />',
    "can-stick-terminal": '<path d="M10 2h4v4h-4z" /><rect x="7" y="6" width="10" height="9" rx="2" /><path d="M10 15v2" /><path d="M14 15v2" /><rect x="6" y="17" width="12" height="5" rx="1" /><path d="M10 19.5h.01" /><path d="M14 19.5h.01" />',
    "usb-sine": '<path d="M10 2h4v4h-4z" /><rect x="6" y="6" width="12" height="16" rx="2" /><path d="M9 14c1-2.5 2-2.5 3 0s2 2.5 3 0" />',
    "usb-to-pair": '<path d="M2 9.5h3v5H2" /><rect x="5" y="7" width="8" height="10" rx="2" /><path d="M13 10c2.5 0 2.5 4 5 4h4" /><path d="M13 14c2.5 0 2.5-4 5-4h4" />',
    "stick-bus-tap": '<path d="M10 2h4v3h-4z" /><rect x="7" y="5" width="10" height="9" rx="2" /><path d="M12 14v4" /><path d="M3 18h18" /><path d="M3 22h18" />',
    # ----- servo controller (moteus: a driver board that turns CAN commands into three motor phases)
    "board-three-phase": '<rect x="2" y="4" width="13" height="16" rx="2" /><rect x="5.5" y="9" width="6" height="6" rx="1" /><path d="M15 8h3a2 2 0 0 1 2 2v0" /><path d="M15 12h7" /><path d="M15 16h3a2 2 0 0 0 2-2v0" />',
    "driver-to-motor": '<rect x="2" y="8" width="8" height="8" rx="1.5" /><path d="M10 10h3" /><path d="M10 12h3" /><path d="M10 14h3" /><circle cx="18" cy="12" r="4.5" /><path d="M18 12h.01" />',
    "chip-sine": '<rect x="4" y="4" width="16" height="16" rx="2" /><path d="M2 9h2" /><path d="M2 15h2" /><path d="M20 9h2" /><path d="M20 15h2" /><path d="M9 2v2" /><path d="M15 2v2" /><path d="M9 20v2" /><path d="M15 20v2" /><path d="M7.5 12c1.5-4 3-4 4.5 0s3 4 4.5 0" />',
    "round-board": '<circle cx="12" cy="12" r="10" /><rect x="9" y="9" width="6" height="6" rx="1" /><path d="M6.5 6.5h.01" /><path d="M17.5 6.5h.01" /><path d="M6.5 17.5h.01" /><path d="M17.5 17.5h.01" />',
    "board-on-motor": '<rect x="2" y="3" width="12" height="4" rx="1" /><path d="M5 5h.01" /><path d="M8 7v2" /><rect x="2" y="9" width="12" height="12" rx="2" /><path d="M14 13h2v4h-2" /><path d="M16 15h6" />',
    # three phase holes on one edge (Zach, 2026-12-11: "a board with 3 holes in it on the top edge for the 3 phases (or
    # mabye the bottom edge) try both"), the chip that drives them below/above
    "board-holes-top": '<rect x="3" y="3" width="18" height="18" rx="2" /><circle cx="7.5" cy="7" r="1" /><circle cx="12" cy="7" r="1" /><circle cx="16.5" cy="7" r="1" /><rect x="9" y="12" width="6" height="5" rx="1" />',
    "board-holes-bottom": '<rect x="3" y="3" width="18" height="18" rx="2" /><rect x="9" y="7" width="6" height="5" rx="1" /><circle cx="7.5" cy="17" r="1" /><circle cx="12" cy="17" r="1" /><circle cx="16.5" cy="17" r="1" />',
    "round-board-holes": '<circle cx="12" cy="12" r="10" /><circle cx="7.5" cy="9" r="1" /><circle cx="12" cy="6.5" r="1" /><circle cx="16.5" cy="9" r="1" /><rect x="9.5" y="12.5" width="5" height="4.5" rx="1" />',
    # ----- motor (a BLDC: a can with a shaft, as on the rack)
    "motor-side": '<rect x="2" y="6" width="12" height="12" rx="2" /><path d="M14 8h2v8h-2" /><path d="M16 12h6" /><path d="M6 6v12" />',
    "motor-face": '<circle cx="12" cy="12" r="10" /><circle cx="12" cy="12" r="3" /><path d="M7.8 7.8h.01" /><path d="M16.2 7.8h.01" /><path d="M7.8 16.2h.01" /><path d="M16.2 16.2h.01" />',
    "motor-stator": '<circle cx="12" cy="12" r="10" /><circle cx="12" cy="12" r="2" /><path d="M12 6v2" /><path d="M12 16v2" /><path d="M6 12h2" /><path d="M16 12h2" /><path d="M7.8 7.8l1.4 1.4" /><path d="M14.8 14.8l1.4 1.4" /><path d="M16.2 7.8l-1.4 1.4" /><path d="M9.2 14.8l-1.4 1.4" />',
    "motor-m": '<circle cx="12" cy="12" r="10" /><path d="M8 16V8l4 5 4-5v8" />',
    "motor-cable": '<rect x="5" y="6" width="11" height="12" rx="2" /><path d="M16 9h1.5v6H16" /><path d="M17.5 12H22" /><path d="M9 6v12" /><path d="M12 6v12" /><path d="M5 15H4a2 2 0 0 0-2 2v4" />',
    # ----- joint (a revolute joint: two links turning about one pin)
    "joint-elbow": '<circle cx="11" cy="13" r="2.5" /><path d="M9.2 14.8 3 21" /><path d="M13.2 11.8 21 7.5" /><path d="M17.9 14a7 7 0 0 1-8.2 5.9" />',
    "joint-links": '<circle cx="12" cy="12" r="3" /><path d="M9.9 14.1 4.5 19.5" /><path d="M14.6 10.5 20 7.5" /><circle cx="3.5" cy="20.5" r="1.5" /><circle cx="21" cy="7" r="1.5" />',
    "joint-hub-rotate": '<circle cx="12" cy="12" r="3" /><path d="M21 12a9 9 0 1 1-2.64-6.36" /><path d="M21 3v5h-5" />',
    "joint-kinematic": '<circle cx="12" cy="10" r="3" /><path d="M12 13v5" /><path d="M6 18h12" /><path d="M8 18l-2 3" /><path d="M12 18l-2 3" /><path d="M16 18l-2 3" /><path d="M14.2 7.8 20 3" />',
    "joint-arc": '<circle cx="7" cy="17" r="2.5" /><path d="M9.5 17H22" /><path d="M8.8 15.2 17 5" /><path d="M14 17a7 7 0 0 0-1.6-4.4" />',
}
