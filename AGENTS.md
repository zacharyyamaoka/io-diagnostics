# io-monitor (formerly io-diagnostics) — agent context

<!-- decisions:begin -->
## Record decisions

This package keeps one markdown file per decision in `docs/peps/NNNN-slug.md` — numbered,
append-only, readable as an Obsidian Base (vault `Decisions/BASE - Decisions.base`).

- **When:** a call with a real alternative that lost — an API shape, a dependency, a data
  format, a default, a trade-off Zach stated. Not a bug fix, not a rename. Tiny calls stay as an
  inline `WHY:` comment; a call that must survive a rewrite gets a record.
- **How:** `python3 ~/zach_brain/Settings/Scripts/decisions.py new <this repo> "<the decision as a sentence>"`,
  then fill it in: context (quote Zach verbatim when he made the call), options, decision, consequences.
- **Link it:** `related:` and the body use wikilinks — `[[0003-slug]]` for this repo's records,
  `[[Decisions/<repo>/0001-slug|<repo> 0001]]` for another package's, `[[PROJECT - X]]` for vault notes.
  Point the code at it: `# WHY: <one line> — see docs/peps/NNNN-slug.md`.
- **Never rewrite an old record to match new code.** A reversed call is a new record with
  `supersedes: "[[NNNN-old]]"`; set the old one's `status: superseded` and `superseded_by:`.
- Name the new record in your handoff in one line.
<!-- decisions:end -->

## RobotDx talks to a part only through its like_keras component

Zach, 2026-12-11: "from now on robotdx should only communicate to component via like keras component". A part whose driver has a
like_keras component is declared `kind = "component"` in `plugins.d/` and read by `plugins/component_subscriber.py` from the
component's ports (`current_state`, `current_config`, `diagnostics`) only. Never add or revive a driver's own diagnostics
subprocess for such a driver: `io_diagnostics/plugins.py` refuses it (`COMPONENT_DRIVERS`). When a driver gains a component,
move its declaration over and list it there. How: `docs/component-plugins.md`; why: `docs/peps/0012-robotdx-reaches-a-part-only-through-its-like.md`.

