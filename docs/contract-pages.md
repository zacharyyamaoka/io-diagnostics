# Contract pages: one renderer, every part's page from its contract

*2026-12-10. Zach (robot_models PEP 0007, settled that day): "describe the page, don't draw it". First consumer: the Computer
(driver_computer, robot_models COMPUTE). Served by `io_diagnostics/host.py` + `entity_state.py`; drawn by
`web/detail/contract-page.js`; records in `contract/record.py` (`Reading`).*

## Who owns what

| | owner | where |
|---|---|---|
| what data exists | the driver | its `reading` lines: the contract's message as JSON |
| what the page looks like | the contract, once per type | robot_models `interfaces.pages` (`SERVO.page`, `COMPUTE.page`, ...), sent as JSON in the plugin's `describe` |
| how parts nest | RobotDx's tree | the plugin's `entity` lines (`part_of`), from the page's `Children` panels and per-message sections |
| how a page is drawn | RobotDx | ONE renderer per panel kind (`contract-page.js`), never a page per type |

RobotDx never imports robot_models: the page arrives as data. A new contract field shown on its page shows up in RobotDx with
no change here.

## The plugin's side

`describe` adds two keys:

```json
{"contract": "compute", "pages": {"compute": {"schema": "contract-page/0", "title": "Computer", "sections": [...]},
                                  "compute/cpu": {...}, "compute/gpus": {...}, "compute/gpus/item": {...}}}
```

A page is `{"title", "sections": [{"title", "panels": [...]}]}`; a panel is `{"kind", "title", "source", "side_effect", ...}`
with `kind` one of `values`, `plot`, `stream`, `children`, `link`, `settings_form`, `command_form`, `custom`
(driver_computer `pages.page_json` writes it from robot_models' page; a form with no fields named lists its type's fields,
`"generated": true`).

Each entity with a page gets one `reading` line per run (record revision 0.2 addendum):

```json
{"record": "reading", "path": "gpus/nvidia-geforce-rtx-4080-super", "page": "compute/gpus/item", "stamp": 1765380000.2,
 "expected_period_s": 1, "value": {"name": "NVIDIA GeForce RTX 4080 SUPER", "temperature": 50.0, "power": 30.3, ...}}
```

`value` is that entity's slice of the contract message (the whole `ComputerState` on the Computer, one `GpuState` on a GPU),
stored units (SI, degC, %). `children` maps each `Children` field of the page to its items' entity paths, in item order, paths
relative to the device like `path`. A reading makes no health claim (no level, no code); health stays in `status` lines.

## The host's side

- `JobCache.readings` keeps the latest reading per entity, `reading_log` its last `SERIES_MAX_AGE_S` (120 s).
- `GET /api/v1/node` answers `contract_page`: `{id, page, problem, contract, value, stamp, age_s, stale, children}` (children as
  tree paths), or `null` when the entity has no reading (its page keeps the standard tabs).
- `GET /api/v1/reading?path=<entity>&fields=a.b,c[&since=<host time>]`: the latest reading and, per dotted field (what the
  shown section plots), its recent values `[[received, value]]`; an array field gives a list per point (one line per element).
- The Computer's plugin may now own entities below the host row (`host/cpu`, `host/gpus/<name>`, ...); before, the host's
  plugin owned nothing below it (`Host._owning_job`).

## The page's side

- Each Section of the page is a tab, right after Diagnostics. The State tab goes when a page is there: the contract page IS the
  entity's state. Configuration, Log, Utilities and a driver's own tabs (Processes) stay.
- One renderer per panel kind. `values`: a table. `plot`: the field's recent values, one line per array element. `stream`: the
  driver's declared image stream, else a placeholder naming what it would show. `children`: one row per item, linking to the
  child's own page (`data-go`), with its health mark and the first values of its page. `link`: "→ joint j2". Forms: read-only,
  marked with RobotDx's danger class (changes / moves); the page never writes (an act runs from Utilities / Configuration with
  its gates). `custom`: drawn by `IOContractPage.plugins[name]` when RobotDx has it, otherwise **skipped**: the standard panels
  always show.
- Units are converted at display only: rad -> °, rad/s -> °/s, B -> KiB..TiB, B/s, bit/s -> b/s..Gb/s, Hz -> MHz/GHz, s -> a
  duration above two minutes, degC -> °C. A plot converts every point to its field's display unit before drawing; its axis names
  the unit only when every field shares it.
- Live data: while a page tab shows, `/api/v1/reading` once a second for that section's plotted fields.

## The Computer: nested, with a roll-up

The Computer's parts are entities under the host row: CPU, Memory, GPUs > each GPU, Fans > each fan, Disks > each disk,
Interfaces > each NIC, Clock, USB buses > each bus. Each status lands on its part (driver_computer `diagnostics.placer`).

WHY a roll-up: an entity page lists only that entity's own records (this was why the checks were kept flat on the Computer until
2026-12-10, `tests/test_computer_parts.py` history). So the Computer carries `<host>: Parts`: the worst level of its parts'
statuses, one value line per part that is not OK, and `caused_by` naming them, so the chip counts each problem once at its part
and the Computer's row reads as its knock-on. Nothing that warned on the Computer before is invisible there now.

## Tests

```bash
uv run --project /home/bam/io-diagnostics --group dev pytest /home/bam/io-diagnostics/tests/test_contract_pages.py -q
```

```bash
/usr/bin/node /home/bam/io-diagnostics/tests/test_contract_pages.js
```
