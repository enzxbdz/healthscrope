# HealthScope

A small desktop app (Python + Tkinter) for recording basic health measurements,
getting a simple Healthy / At Risk / Critical classification with general
advice, and storing the records in local CSV files.

> **Not medical advice.** The classification thresholds were carried over from
> the original prototype and have not been reviewed by a clinician. Use the app
> for learning and demonstration only.

## Features

- Sign up / log in. Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes.
  A "Show password" checkbox helps avoid typos.
- Enter name, age, systolic blood pressure, height, weight and temperature.
  The app calculates BMI, classifies the result and shows it in a result card
  with a colored status badge (the status is always written out as well).
- Each record belongs to the account that saved it. A table lists your own
  records (newest first), can be filtered by name, and a saved record can be
  viewed (select a row) or loaded back into the form for editing (double-click).
- Admin panel (protected by an admin code) to list and delete users and records.
- For At Risk / Critical results, a button opens the Healthway Medical Network
  pre-arranged visit page. Nothing opens until you click it.

### Interface behavior

- Errors and confirmations appear in a status bar at the bottom of the window,
  and the input that caused an error is highlighted in red until you type again.
  Success messages disappear after a few seconds; errors stay until the next
  action.
- Enter moves to the next field; Enter in the last field saves.
- Pop-ups are used only for the admin code prompts, the password confirmation
  at sign-up, and delete confirmations.

## Requirements

- Python 3 with Tkinter. No third-party packages.
- Windows and macOS installers of Python include Tkinter. On Debian/Ubuntu:
  `sudo apt install python3-tk`.
- The automated logic tests were run on Python 3.12.3. Other versions are
  unverified.

## Run

```bash
python main.py
```

Data files are created in a `data/` folder next to `main.py` on first use.

### Admin code

There is no built-in admin code. The first time **Admin** is clicked, the app
offers to create one (minimum 8 characters) and stores only its hash in
`data/admin.hash`. On a fresh install, whoever clicks Admin first sets the code.
To reset a forgotten code, close the app and delete `data/admin.hash`.

## Run the tests

```bash
python -m unittest discover -v
```

- `tests/test_assessment.py`: validation, BMI and status rules.
- `tests/test_storage.py`: password hashing, accounts, admin code, record
  storage, migration from the original file formats.
- `tests/test_gui_smoke.py`: drives the login, health and admin screens with
  dialogs mocked out. It is **skipped automatically** when Tkinter or a display
  is not available.

## Project layout

```
main.py                  entry point
healthscope/
  assessment.py          validation, BMI, status rules (no GUI, no files)
  storage.py             CSV stores, password hashing, admin code
  gui.py                 Tkinter screens
  theme.py               colors, fonts and ttk styles
  errors.py              error type with codes
tests/                   unittest suite
data/                    created at runtime, git-ignored
```

## Data files (in `data/`)

| File | Content |
|------|---------|
| `users.csv` | `Username,PasswordHash` |
| `health_data.csv` | `Owner, Full Name, Age, Blood Pressure, Height, Weight, Temperature, BMI, Health Status, Last Updated` |
| `admin.hash` | hash of the admin code |

All files are UTF-8 and are git-ignored because they contain personal data.
Do not commit them.

Files written by the original prototype are still readable: plain-text
passwords are converted to hashes on the user's first successful login, and
health records without an owner are visible to the admin only.

## Rules the app applies

Input ranges (inclusive): age 0-120, weight 0.5-500 kg, height 0.3-3.0 m,
temperature 30-45 °C, systolic blood pressure 40-300 mmHg.

| Condition | Result |
|-----------|--------|
| BMI >= 30 or BMI < 18.5 (age 18+) | At Risk |
| Systolic BP > 140 (age 18+) | Critical |
| Systolic BP < 90 (age 18+) | At Risk |
| Temperature >= 37.5 °C (any age) | Critical |

The final status is the most severe one triggered. Under 18, BMI and blood
pressure are not classified (adult thresholds do not apply) and the result
shows a note. BMI is rounded to one decimal before it is classified.

## Error codes

| Code | Meaning |
|------|---------|
| E100 | Username and password are both required |
| E101 / E102 | Username or password does not meet the rules |
| E103 | Username already exists |
| E104 | Invalid username or password |
| E105 | Admin code too short or too long |
| E106 | The two password / admin code entries do not match |
| E107 | Invalid admin code |
| E201 | Invalid full name |
| E202 | A field is not a valid number |
| E203-E207 | Age, weight, height, temperature, blood pressure out of range |
| E210 | "Load into form" clicked with no record selected |
| E301 / E303 | No user / no record selected in the admin panel |
| E302 / E304 | Selected user / record no longer exists |
| E305 | The browser could not be opened |
| E900 | The data files could not be read or written |

## Known limitations

- Single-user desktop design: no file locking, so do not run two copies against
  the same `data/` folder.
- No password reset, no login attempt limit, no way for a user to delete their
  own record (the admin can).
- Blood pressure is a single systolic value, as in the original prototype.
- The window layout, colors and fonts have not yet been checked on a real
  display (there is no screenshot in this repo for that reason). Run
  `python main.py` and the GUI smoke test on your machine to confirm.
- Styling uses the `clam` ttk theme so colors look the same on every platform;
  it will not match the native Windows/macOS look.
- There is no keyboard shortcut or screen-reader testing yet.
- The Healthway link was reachable when last checked, but it is a third-party
  page and may change.
