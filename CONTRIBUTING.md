# Contributing

OctoBurn moves a gantry and gates a Class 4 laser. Changes are judged first on whether they can make
the machine move or fire when it should not, and only then on everything else.

## Branches

- `main` follows the original project (`chrisns/octoburn`).
- `photogrammetry` is this fork's integration branch. Work lands here first.
- A change meant for the original project goes on its own small branch, `pr/<slug>`, cut from
  `upstream/main`, with its tests, and stays under about 400 changed lines.

## Before you push

```sh
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/ruff check .                      # lint: must be clean
.venv/bin/python -m pytest -q -m "not slow" # quick tests, about a minute
.venv/bin/python -m pytest -q               # everything, about ten minutes
```

`pre-commit install` runs the lint and the quick checks on each commit (see
`.pre-commit-config.yaml`). CI runs the lint, the whole suite and a package build on every push to
`photogrammetry` and on every pull request.

## The build number

The original project's version is a fixed `0.1.0`, and the plugin is installed from a GitHub
archive zip that carries no git history. So that an installed copy can be told from the original
and from the build before it, the fork keeps a build number in
`octoprint_laserheightprobe/_build.py` (`BUILD = "2026.12.07.1"`: the date and a counter within
that day) and the matching version in `pyproject.toml` (`0.1.0+fork.20261207.1`). The tab shows
it at its foot and the status carries it as `build`.

```sh
python tools/bump_build.py         # writes the next number into both files
python tools/bump_build.py --show  # prints the current one
```

- Bump on `photogrammetry`, in the last commit before a push that will be installed on a machine,
  whenever anything the installed plugin is made of has changed: Python, templates, JavaScript,
  CSS, package data.
- Do not bump for changes to the documentation, the tests, the tools or CI alone.
- Do not bump on a feature branch: two branches that both bump change the same two lines and
  collide. Bump once, after the merge.
- A `pr/<slug>` branch for the original project is cut from `upstream/main`, which has no
  `_build.py`: leave its version alone.
- `tests/test_build.py` fails if the two files disagree or the format is wrong, so never edit one
  of them by hand.

## Tests

- Every behaviour change comes with a test. A bug fix comes with a test that fails without the fix.
- Test names are sentences that state the behaviour:
  `test_a_disarm_in_the_middle_of_a_job_ends_it_in_an_alarm`.
- The tests run without OctoPrint installed. `tests/conftest.py` mounts the package under the name
  `lhp_pkg`, and `tests/fakes.py` stands in for the printer, the settings and the plugin manager.
- A module the plugin does not import is not installed with it: it lives in `tools/offline`
  (the offline photogrammetry, the surface simulator, the resume planner). The tests and the
  tools import those under `lhp_pkg` too, and they import the package's modules relatively.
  `tests/test_imports.py` fails if a module of the package imports one of them: move it into
  the package in the commit that first uses it.
- A test that needs more than a few seconds is marked `@pytest.mark.slow`.
- Tests read only files inside the repository. Fixtures live in `tests/data`.
- Give every wait a timeout. A test that can hang will, in CI, at the worst time.

## Safety rules for code

- Software never arms the laser and never starts a burn. Arming is the user's action.
- Laser power is sent only through the paths that check the arm, the door and the seated module.
  A new way to send `M3`, `M4` or a powered `G1` needs a test that shows it refuses when disarmed.
- Every routine that moves the head states its lowest Z and checks it against the settings before
  the first move. API input that becomes a coordinate is range-checked at the API boundary.
- A failed routine leaves the laser off and says what state the machine is in.
- Nothing is sent to the machine from an import, a settings load or a page view.

## Safety rules for testing on a machine

- Stay with the machine. Goggles on, enclosure shut, extinguisher in reach.
- Try new motion high above the bed first and with nothing on it.
- Do not leave the laser armed while you debug.

## Commit messages

One line that says what changed for the user, in plain words, then why if it is not obvious:

```
Bridge: a disarm in the middle of a job ends the job in an alarm
```

## Documentation

- `README.md` is the reference, `docs/USER_GUIDE.md` the workflows. A new setting, button or API
  command is documented in the same change.
- Keep private details out of the repository: no LAN addresses, host names, home paths or keys.

## Reporting problems

Use the issue forms. For anything that could make the laser fire or the head move unasked, follow
[SECURITY.md](SECURITY.md) instead of opening a public issue.
