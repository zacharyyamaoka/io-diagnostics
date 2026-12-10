"""Command-tab consoles (docs/command-v1.md): ``tview`` is the shared line parser (stdlib); ``moteus_console.py`` is a
script run in the DRIVER's own env (``uv run --project /home/bam/driver_moteus python .../moteus_console.py``), never
imported by the host, so no moteus dependency enters io-diagnostics."""
