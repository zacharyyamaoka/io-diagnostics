# Contract pages: one renderer, every part's page from its contract

*2026-12-10. Zach (robot_models PEP 0007, settled that day): "describe the page, don't draw it". First consumer: the Computer
(driver_computer, robot_models COMPUTE and its parts' contracts; PEP 0006). Served by `io_diagnostics/host.py` + `entity_state.py`; drawn by
`web/detail/contract-page.js`; records in `contract/record.py` (`Reading`).*

## Who owns what

| | owner | where |
|---|---|---|
| what data exists | the driver | its `reading` lines: the contract's message as JSON |
| what the page looks like | the contract, once per type | robot_models `interfaces.pages` (`SERVO.page`, `COMPUTE.page`, ...), sent as JSON in the plugin's `describe` |
| how parts connect | RobotDx's tree | the plugin's `entity` lines (`part_of` / `via`) and the OS skeleton (PCIe slot, USB bus); never a page |
| how a page is drawn | RobotDx | ONE renderer per panel kind (`contract-page.js`), never a page per type |

RobotDx never imports robot_models: the page arrives as data. A new contract field shown on its page shows up in RobotDx with
no change here.

## The plugin's side

`describe` adds two keys:

```json
{"contract": "compute", "pages": {"compute": {"schema": "contract-page/0", "title": "Computer", "sections": [...]},
                                  "cpu": {...}, "memory": {...}, "gpu": {...}, "fan": {...}, "disk": {...}, "network_interface": {...}}}
```

A page is `{"title", "sections": [{"title", "panels": [...]}]}`; a panel is `{"kind", "title", "source", "side_effect", ...}`
with `kind` one of `values`, `plot`, `stream`, `link`, `settings_form`, `command_form`, `custom`
(driver_computer `pages.page_json` writes it from robot_models' page; a form with no fields named lists its type's fields,
`"generated": true`).

Each entity with a page gets one `reading` line per run (record revision 0.2 addendum):

```json
{"record": "reading", "path": "gpu-0000-01-00-0", "page": "gpu", "stamp": 1765380000.2,
 "expected_period_s": 1, "value": {"name": "NVIDIA GeForce RTX 4080 SUPER", "temperature": 50.0, "power": 30.3, ...}}
```

`value` is that entity's own contract message (`ComputerState` on the Computer, `GpuState` on a GPU), stored units (SI, degC,
%). `page` is the key of its contract's page, one page per contract (PEP 0006): no sub-pages, and a page never lists another
entity. A reading makes no health claim (no level, no code); health stays in `status` lines. (The first cut's `children` field
is gone; an old line carrying it still reads, the field ignored.)

`value` is the page's `state` source. A panel that reads another source (a `settings_form` reads `settings`) finds it in the
reading's optional `sources`, keyed by that name, each the contract message as JSON (2026-12-10, lane fivebar-wire): driver_moteus
sends `"sources": {"settings": {"max_effort": 3.4, "max_velocity": 50.3, "watchdog_timeout": 0.1}}` from each board's config, so the
servo page's Settings form shows the board's values. A setting the board did not answer is `null` and shows unread. No `sources`,
no values: the form lists its fields' types, as before.

## The host's side

- `JobCache.readings` keeps the latest reading per entity, `reading_log` its last `SERIES_MAX_AGE_S` (120 s).
- `GET /api/v1/node` answers `contract_page`: `{id, page, problem, contract, value, stamp, age_s, stale}` (`contract` is the
  page's key: a GPU of the Computer reads `gpu`), or `null` when the entity has no reading (its State shows the live values).
- `GET /api/v1/reading?path=<entity>&fields=a.b,c[&since=<host time>]`: the latest reading and, per dotted field (what the
  shown section plots), its recent values `[[received, value]]`; an array field gives a list per point (one line per element).
- The Computer's plugin may now own entities below the host row (`host/cpu-0`, `host/gpu-0000-01-00-0`, ...); before, the
  host's plugin owned nothing below it (`Host._owning_job`).

## The page's side

- The tab bar is the same five tabs on every part, always: **Diagnostics · State · Configuration · Log · Utilities**
  (docs/peps/0017, superseding 0005's "each Section is a tab"; Zach, 2026-12-11: "we should have the exact same tabs basically for
  each thing, so I always know where to look"). Each Section is a headed block (its title the heading) inside one of them:
  settings forms only → Configuration, above its own rows; command forms only → the Command Panel (`web/command/?path=<part>`,
  opened from Utilities' "Open Command Panel" row, never inline); anything else → State, stacked in page order with a jump list from two
  blocks on, then a driver's own tabs (Processes) as blocks too. A Section of Custom panels only with no RobotDx plugin draws no
  block. Old `?page=page-N` links open State.
- One renderer per panel kind. `values`: a table. `plot`: the field's recent values, one line per array element. `stream`: the
  driver's declared image stream, else a placeholder naming what it would show. `link`: "→ joint j2". Forms: read-only,
  marked with RobotDx's danger class (changes / moves); the page never writes (an act runs from Utilities / Configuration with
  its gates). `custom`: drawn by `IOContractPage.plugins[name]` when RobotDx has it, otherwise **skipped**: the standard panels
  always show.
- Units are converted at display only: rad -> °, rad/s -> °/s, B -> KiB..TiB, B/s, bit/s -> b/s..Gb/s, Hz -> MHz/GHz, s -> a
  duration above two minutes, degC -> °C. A `stamp` field (`header.stamp`, epoch seconds) reads as a local date and time. A plot converts every point to its field's display unit before drawing; its axis names
  the unit only when every field shares it.
- Live data: while State shows, `/api/v1/reading` once a second for the plotted fields of all its blocks (one request: the reading
  is one per entity); each block is patched panel by panel, so a stream's `<img>` is not reconnected every second.

## The Computer: a Part, and each sub-part a Part (PEP 0006)

Zach, 2026-12-10: "the computer is a part just like any of the other parts. and really the computer also has its sub parts, RAM,
GPU, etc each of these are actually their own Part. with their own page and everything." So driver_computer reports, under
the host row (`via: ""` since PEP 0010; `part_of` before), one entity per part, each with its own reading and its own contract's page:

| part | path | `hardware_id` (robot_msgs address) | page |
|---|---|---|---|
| the Computer | `host` | the host name | `compute` (Overview, Clock, Filesystems, Settings) |
| CPU | `host/cpu-0` | `cpu:0` | `cpu` |
| Memory | `host/memory-0` | `memory:0` | `memory` |
| each GPU | `host/gpu-0000-01-00-0` | `pci:0000:01:00.0` | `gpu` |
| each fan | `host/fan-it8689-fan2` | `hwmon:it8689/fan2` | `fan` |
| each drive | `host/disk-nvme0n1` | `block:nvme0n1` | `disk` |
| each interface | `host/net-enp6s0` | `net:enp6s0` | `network_interface` |

- A part with an address of its own may carry that `hardware_id` (record rule relaxed by PEP 0006); its `identity` still
  belongs to the physical parent.
- Every part has a status (a `<part>: Reading` OK line when no check applies), so no part row is level-less.
- USB bandwidth is one status per bus, `usb<N>: USB Bandwidth` with path `usb<N>`: it lands on RobotDx's own OS bus row
  `host/usb<N>`. There is no second "USB buses" part.
- How the parts connect (PCIe slot, fan header, NVMe, NIC) is RobotDx's tree; a contract and its page never encode it.
- Each part is a row under the Computer, hidden by default (`default_hidden`, PEP 0010): the Computer's "Show N hidden" brings
  them back. A part whose address names an OS row (`pci:` the GPU's PCI function, `net:` the NIC behind the interface, an NVMe
  `block:` its controller) takes that row's place and the OS row folds into it: one physical thing, one row.
- No board fans on bam-GPU: its fan controller (ITE IT8689) has no Linux driver loaded, so hwmon has no `fan*_input`; the
  Computer's `Board: Fans` check says so. The GPU's own fans are read through NVML and shown on the GPU's page (duty, %).

WHY a roll-up: an entity page lists only that entity's own records. So the Computer carries `<host>: Parts`: the worst level of
its parts' statuses, one value line per part that is not OK, and `caused_by` naming them, so the chip counts each problem once at
its part and the Computer's row reads as its knock-on. The driver computes it; RobotDx only shows it (it needs nothing from the
pages).

## Tests

```bash
uv run --project /home/bam/io-diagnostics --group dev pytest /home/bam/io-diagnostics/tests/test_contract_pages.py -q
```

```bash
/usr/bin/node /home/bam/io-diagnostics/tests/test_contract_pages.js
```

Against a driver_computer checkout under review (its branch, with a python that imports it and its robot_models / robot_msgs):

```bash
IO_DIAG_DRIVER_COMPUTER=/home/bam/driver_computer/.claude/worktrees/computer-parts IO_DIAG_DRIVER_PYTHON=<python> /usr/bin/node /home/bam/io-diagnostics/tests/test_contract_pages.js
```
