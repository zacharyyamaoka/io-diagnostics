#!/usr/bin/env node
// The Computer's sub-parts in the default tree (PEP 0010), in plain Node over the host's own state for the
// tests/test_computer_part_rows.py scene (tests/fixtures/computer-part-rows-state.json, re-made by
// `python tests/test_computer_part_rows.py tests/fixtures/computer-part-rows-state.json`):
//
//   /usr/bin/node /home/bam/io-diagnostics/tests/test_computer_part_rows.js
//
// Zach, 2026-12-10: "make the GPU, CPU, etc show up as a device under the computer? They can be hidden by default". Each part is
// a row under bam-GPU, hidden behind "Show N hidden" like the unclaimed PCI functions; revealed, CPU / memory / GPU / drives / NIC
// are there; the GPU and its PCI function are ONE row (the part's, the PCI function folded into it as its connection). Exits 1 on
// a failure.
'use strict';

const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const V = require(path.join(ROOT, 'io_diagnostics', 'web', 'view', 'core.js'));
for (const id of ['p0', 'p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'p7']) require(path.join(ROOT, 'io_diagnostics', 'web', 'view', 'structure', `${id}.js`));
const VIS = require(path.join(ROOT, 'io_diagnostics', 'web', 'visibility.js'));
const STATE = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests', 'fixtures', 'computer-part-rows-state.json'), 'utf8'));

let failed = 0;
let passed = 0;
function check(name, ok, detail = '') {
  if (ok) passed += 1; else failed += 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? `  ${typeof detail === 'string' ? detail : JSON.stringify(detail)}` : ''}`);
}

const PARTS = ['host/cpu-0', 'host/memory-0', 'host/gpu-0000-01-00-0', 'host/disk-nvme0n1', 'host/disk-sda', 'host/net-enp6s0'];
const GPU_OS = 'host/pci-0000-00/pci-0000-01-00.0';
const flat = (rows) => rows.flatMap((row) => [row, ...flat(row.children || [])]);

for (const structure of ['p6', 'p1']) {
  const built = V.build(STATE, structure, {});
  const [computer] = built.rows;
  check(`${structure}: the top row is the Computer`, computer && computer.entity === 'host', computer && computer.label);
  const direct = computer.children.map((row) => row.entity);
  check(`${structure}: every part is a row directly under the Computer`, PARTS.every((part) => direct.includes(part)), direct);
  check(`${structure}: each part is hidden by default (the same eye-toggle state as an unclaimed PCI function)`,
    PARTS.every((part) => VIS.isHidden(computer.children.find((row) => row.entity === part), {}).hidden),
    PARTS.filter((part) => !VIS.isHidden(computer.children.find((row) => row.entity === part) || {}, {}).hidden));

  // the default sidebar: no part drawn, one "Show N hidden" row under the Computer counting them
  const shown = VIS.arrange(built.rows, { revealed: new Set(), choices: {} });
  const shownComputer = shown[0];
  const visible = flat(shownComputer.children).filter((row) => !row.bundle).map((row) => row.entity);
  check(`${structure}: by default no part shows`, PARTS.every((part) => !visible.includes(part)), visible);
  const bundle = shownComputer.children.find((row) => row.bundle);
  check(`${structure}: the Computer ends in "Show N hidden", the parts counted in it`, bundle && /^Show \d+ hidden$/.test(bundle.label)
    && bundle.hiddenCount >= PARTS.length, bundle && bundle.label);

  // revealed: the parts are there, dimmed like any hidden row
  const revealed = VIS.arrange(built.rows, { revealed: new Set([computer.key]), choices: {} })[0];
  const out = revealed.children.filter((row) => PARTS.includes(row.entity));
  check(`${structure}: "Show hidden" brings CPU, memory, GPU, both drives and the NIC under the Computer`,
    out.length === PARTS.length && out.every((row) => row.dimmed), out.map((row) => row.label));

  // one physical thing, one row: the GPU part IS the PCI function's row; the PCI function is folded into it
  const all = flat(built.rows);
  check(`${structure}: no row for the GPU's PCI function beside the GPU`, !all.some((row) => row.entity === GPU_OS), all.filter((row) => /AD103/.test(row.label)).map((row) => row.entity));
  const gpu = all.find((row) => row.entity === 'host/gpu-0000-01-00-0');
  check(`${structure}: the GPU row carries its PCI function as a folded part`, gpu && gpu.parts.some((part) => part.entity === GPU_OS), gpu && gpu.parts.map((part) => part.entity));
  check(`${structure}: the GPU row's connection is its PCIe slot`, gpu && /^PCIe 0000:01:00\.0/.test(gpu.columns.connection || ''), gpu && gpu.columns);
  const nic = all.find((row) => row.entity === 'host/net-enp6s0');
  check(`${structure}: the network interface row is its NIC's row, the interface name in its connection`,
    nic && /PCIe 0000:06:00\.0/.test(nic.columns.connection || '') && /enp6s0/.test(nic.columns.connection || '')
    && !all.some((row) => row.entity === 'host/pci-0000-00/pci-0000-06-00.0'), nic && nic.columns);
}

// every other structure still builds and draws each part at most once
for (const id of ['p0', 'p2', 'p3', 'p4', 'p5', 'p7']) {
  let result;
  try { result = V.build(STATE, id, {}); } catch (error) { check(`${id}: builds`, false, String(error)); continue; }
  const counts = PARTS.map((part) => flat(result.rows).filter((row) => row.entity === part).length);
  check(`${id}: builds, each part at most once`, counts.every((n) => n <= 1), counts);
}

console.log(`\n${passed}/${passed + failed} checks passed`);
process.exit(failed ? 1 : 0);
