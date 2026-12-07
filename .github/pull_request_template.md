## What changes for the user

## Why

## How it was checked
- [ ] `ruff check .` clean
- [ ] `pytest -q` (or the affected files, named here)
- [ ] Tried on a machine (say what was fitted and what moved), or not needed because:

## Safety
- [ ] Does not add a way to send laser power, or the new way has a test that it refuses when disarmed, with the door open and with the module unseated
- [ ] Any new motion states its lowest Z and checks its limits before the first move
- [ ] No LAN addresses, host names, home paths or keys in the diff

Closes #
