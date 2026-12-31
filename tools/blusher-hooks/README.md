# blusher-hooks

Local wiring only: this bundle runs [Blusher](https://github.com/StarsExpress/Blusher)'s hooks inside DeepSeek Harness, so a `.py` write is checked while an agent is still working instead of at CI.

It is vendored here rather than taken from Blusher's own `dsh/` folder because the two path-bearing files are machine-specific:

| File | Tracked? | What it is |
|---|---|---|
| `package.json` | yes | the bundle manifest, pinning the bridge and its protocol at `0.3.0-rc.1`; it needs a DSH `0.3.0-rc.1` host exactly |
| `stop.py` | yes | the Stop wrapper: pass stdin to `python -m blusher hook`, return its output and exit code unchanged, and start a `"decision": "block"` reason with the `[contour-gate]` constant from `contour.push_guard` so a style block does not reset the review push count; a failed rewrite still delivers the block as Blusher wrote it |
| `README.md` | yes | this page |
| `hooks.json` | no | generated: the same events Blusher's own bundle registers, with an absolute interpreter; the `Stop` command now runs `stop.py` |
| `cordis.patch.yml` | no | generated: the patch row, with absolute `configPath` and `projectDir` |

Regenerate both with:

```sh
python3 scripts/setup_blusher_hooks.py
```

`hooks.json` is generated, so after a change to it the script must be run again and the bundle reloaded in the profile.

The script refuses to run until `.venv` holds Blusher, because the hook runs `-m blusher` and a hook whose interpreter cannot import Blusher only warns — it never blocks, so a broken install looks like a clean one:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

Then install the bundle into a DSH profile, once:

```sh
dsh plugin --profile web add ./tools/blusher-hooks
```

The `Stop` hook blocks once per distinct set of findings and then only warns, so a session cannot be trapped by a file it is not allowed to fix. The hook acts only where the nearest `pyproject.toml` carries `[tool.blusher]`, which is why installing it profile-wide does not lint repositories that never opted in.
