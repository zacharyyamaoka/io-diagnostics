"""Entity-tree type icons: five stock candidates per type and the one picked (Zach, 2026-12-10: "we should at a glance clearly
see exactly what each type is: for each type show 5 choices and pick your favorite one").

Candidates come from two stock icon sets on the same 24-unit stroke grid as the tree (off-the-shelf first):
  L = Lucide (lucide-static, ISC)   T = Tabler outline (@tabler/icons, MIT)   C = the tree's own icon before this round
  X = custom, drawn on Lucide's grid (docs/custom_icons.py) for rows no stock icon fits
Lucide first, so the tree reads as one set (Zach, 2026-12-11: "we're just doing Lucide icons primarily, but then when they
don't fit, then I guess we do something alternative ... it's important that we try to keep like a consistent set of icons").
`docs/build_type_icons.py` renders the choices into a report and writes the picks into web/tree/v6.js's TYPE_ICONS.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IconType:
    key: str  # the API's `icon` value (io_diagnostics.tree.ICONS)
    label: str  # what a person calls it
    examples: str  # rows on bam-GPU that get it
    candidates: tuple[str, ...]  # five "L:name" / "T:name" / "C:name"
    pick: int  # index into candidates
    why: str  # one line: why that one reads best at 16 px
    was: str = ""  # the pick a redraw replaced, shown beside the new candidates for comparison


TYPES: tuple[IconType, ...] = (
    # ----- the computer and its structure
    IconType("host", "Computer", "bam-GPU", ("C:host", "L:monitor", "T:device-desktop", "L:pc-case", "T:devices-pc"), 0,
             "Zach liked it: a screen on a stand is 'a computer' at 16 px; the tower (4) reads as a phone or a document at tree size"),
    IconType("rig", "Rig (a robot or test rack)", "1-DOF test rack", ("C:group", "L:robot-arm", "T:robot", "L:bot", "L:factory"), 1,
             "a rig is an arm on a stand; the arm silhouette says robot, not folder"),
    IconType("group", "Group / folder", "Recently seen", ("C:group", "L:folder", "L:folder-closed", "T:folder", "L:layers"), 1,
             "a plain folder is still the right word for a grouping row"),
    IconType("usb", "USB bus / USB controller", "USB bus 1 · 480 Mb/s, USB controller", ("C:usb", "L:usb", "T:usb", "T:device-usb", "T:topology-bus"), 2,
             "the trident logo printed on every USB port, upright (Lucide's is tilted and thinner at 16 px)"),
    IconType("port", "USB port", "Port 1-2", ("C:port", "L:usb-c-port", "L:hdmi-port", "L:ethernet-port", "T:plug-connected"), 1,
             "Zach's pick, from the report (2026-12-11)"),
    IconType("hub", "USB hub", "USB2.0 HUB", ("C:hub", "T:sitemap", "L:network", "T:topology-star-3", "T:hierarchy-2"), 2,
             "Zach's pick, from the report (2026-12-11)"),
    IconType("pci", "PCI bus", "PCI root bus 0000:00", ("C:pci", "L:circuit-board", "L:microchip", "T:components", "L:cpu"), 2,
             "Zach's pick, from the report (2026-12-11)"),
    IconType("controller", "Chipset / system controller", "IOMMU, SMBus, PSP/CCP, PCI bridges", ("L:microchip", "T:components", "L:cpu", "C:pci", "L:circuit-board"), 0,
             "a chip, not a card: these are functions on the motherboard, nothing you could pull out; narrow, so it never reads as the CPU"),
    # ----- computer parts
    IconType("cpu", "CPU", "AMD Ryzen 9 7900X", ("C:chip", "L:cpu", "T:cpu", "T:cpu-2", "L:microchip"), 1,
             "the square package with pins on all four sides: the universal processor glyph"),
    IconType("memory", "Memory (RAM)", "Memory", ("L:memory-stick", "T:device-sd-card", "C:chip", "L:microchip", "T:stack-2"), 0,
             "a DIMM: long board, chips on top, notched contacts"),
    IconType("gpu", "Graphics card (GPU)", "NVIDIA RTX 4080 SUPER, Raphael", ("L:gpu", "T:gpu", "T:gpu-2", "C:pci", "L:monitor-play"), 0,
             "a card with a fan circle: graphics card, not just any card"),
    IconType("ssd", "SSD (NVMe)", "FIKWOT FN960 4TB", ("L:hard-drive", "T:device-sd-card", "L:memory-stick", "L:card-sim", "T:device-floppy"), 0,
             "a drive bay with status LEDs: storage, kept apart from the spinning HDD"),
    IconType("hdd", "Hard disk (HDD)", "ST12000NT001, ST8000DM004", ("L:disc", "L:disc-3", "L:database", "L:cylinder", "L:hard-drive"), 4,
             "Zach's pick, from the report (2026-12-11)"),
    IconType("storage", "Storage controller", "SATA controller, NVMe controller", ("L:server", "L:database-zap", "T:stack", "L:hard-drive", "L:layers"), 0,
             "drive bays stacked in one box: the thing drives plug into"),
    IconType("ethernet", "Ethernet card", "Realtek RTL8111H", ("L:ethernet-port", "L:network", "T:router", "L:cable", "L:hdmi-port"), 0,
             "the RJ45 socket shape: wired network at a glance"),
    IconType("wifi", "Wi-Fi card", "ASUS PCE-AXE59BT, MT7922", ("L:wifi", "T:wifi", "L:router", "T:antenna", "L:radio-tower"), 2,
             "Zach's pick, from the report (2026-12-11)"),
    IconType("audio", "Audio controller", "HD Audio Controller, Audio device", ("L:audio-lines", "L:speaker", "L:volume-2", "T:device-speaker", "L:headphones"), 1,
             "Zach's pick, from the report (2026-12-11)"),
    IconType("fan", "Fan", "cooling fans", ("L:fan", "T:propeller", "T:car-fan", "L:refresh-cw", "L:wind"), 0,
             "three blades around a hub"),
    # ----- OS nodes a device exposes
    IconType("net", "Network interface", "can0, enp6s0, wlp5s0", ("C:net", "L:network", "L:waypoints", "L:arrow-down-up", "L:signal"), 3,
             "traffic in and out: an interface you send and receive on; the boxes (1, 2) are the same picture as the USB hub"),
    IconType("tty", "Serial port (/dev/tty…)", "/dev/ttyACM0", ("C:tty", "L:square-terminal", "L:terminal", "T:terminal-2", "L:binary"), 1,
             "a terminal prompt in a window: the serial console it opens"),
    IconType("video", "Video node (/dev/video…)", "/dev/video0 · capture", ("C:video", "L:video", "L:film", "L:aperture", "L:scan-eye"), 1,
             "the video-camera glyph: a video stream"),
    # ----- robot hardware
    IconType("adapter", "CAN adapter (fdcanusb)", "fdcanusb 272813EF", ("X:can-stick-pair", "X:can-stick-terminal", "X:usb-sine", "X:usb-to-pair", "X:stick-bus-tap"), 0,
             "a USB stick with a twisted pair out the bottom: USB in, CAN out — the twisted pair is what a CAN bus is", was="T:device-usb"),
    IconType("bus", "CAN bus", "CAN bus", ("C:bus", "T:topology-bus", "L:waypoints", "L:git-commit-horizontal", "L:workflow"), 1,
             "the textbook bus topology: one line, nodes tapped off it"),
    IconType("servo", "Servo controller (moteus)", "moteus · CAN 11", ("X:chip-sine", "X:board-three-phase", "X:driver-to-motor", "X:round-board", "X:board-on-motor"), 0,
             "a driver chip with a sine wave on it: it makes the motor's phase currents — apart from the plain Chipset chip", was="L:circuit-board"),
    IconType("motor", "Motor", "motor jmc-60asm200", ("X:motor-side", "X:motor-cable", "X:motor-face", "X:motor-stator", "X:motor-m"), 0,
             "the side view every motor datasheet draws: a can, a flange and a shaft", was="T:circuit-motor"),
    IconType("joint", "Joint", "can11_hinge", ("X:joint-elbow", "X:joint-links", "X:joint-arc", "X:joint-kinematic", "X:joint-hub-rotate"), 0,
             "two links meeting at one pin, with the angle between them marked: a revolute joint, not a refresh arrow", was="T:rotate-360"),
    IconType("camera", "Camera", "Logi Webcam C920e, RealSense", ("C:camera", "L:camera", "L:webcam", "T:device-computer-camera", "T:device-cctv"), 1,
             "Zach's pick, from the report (2026-12-11)"),
    IconType("webcam", "Webcam", "PTZ / desk webcams", ("C:webcam", "L:webcam", "T:device-computer-camera", "L:camera", "L:scan-face"), 3,
             "Zach's pick, from the report (2026-12-11)"),
    IconType("stream", "Data stream", "a driver's stream rows", ("C:stream", "L:activity", "L:audio-waveform", "T:wave-sine", "L:radio"), 1,
             "a live trace"),
    IconType("keyboard", "Keyboard", "DURGOD Taurus K320", ("L:keyboard", "T:keyboard", "C:hid", "L:keyboard-music", "T:device-gamepad"), 0,
             "keys in rows, nothing else looks like it"),
    IconType("mouse", "Mouse", "G203 LIGHTSYNC Gaming Mouse", ("L:mouse", "T:mouse", "T:mouse-2", "L:mouse-pointer", "L:mouse-pointer-click"), 0,
             "the mouse body with its scroll wheel"),
    IconType("hid", "Other input device", "ITE Device (RGB / keyboard controller)", ("C:hid", "L:joystick", "L:gamepad-2", "T:device-gamepad", "L:keyboard"), 1,
             "an input device that is not a keyboard or mouse: the joystick says 'input' without claiming a type"),
    IconType("check", "Check (a plugin with no device)", "check-dora_obsbot", ("L:stethoscope", "L:activity", "L:list-checks", "L:clipboard-check", "T:heartbeat"), 4,
             "Zach's pick, from the report (2026-12-11)"),
    IconType("device", "Unknown device", "anything not classified", ("C:device", "L:box", "L:package", "T:device-unknown", "L:component"), 3,
             "a device with a question mark: honestly unknown, not a guess"),
)

KEYS = tuple(icon.key for icon in TYPES)
