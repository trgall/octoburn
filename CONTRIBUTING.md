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

## Tests

- Every behaviour change comes with a test. A bug fix comes with a test that fails without the fix.
- Test names are sentences that state the behaviour:
  `test_a_disarm_in_the_middle_of_a_job_ends_it_in_an_alarm`.
- The tests run without OctoPrint installed. `tests/conftest.py` mounts the package under the name
  `lhp_pkg`, and `tests/fakes.py` stands in for the printer, the settings and the plugin manager.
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
