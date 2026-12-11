# Bellhaven CRM sync

Compares the Bellhaven website with the CRM every day and queues the fixes. A person approves each one before it is written.

## Run it

Needs Python 3.10 or newer. There is nothing to install.

1. Copy `.env.example` to `.env` and add your token.
2. `python -m bellhaven.run` scrapes, matches and queues proposals. It never writes to the CRM.
3. `python -m bellhaven.app` opens the review app at http://127.0.0.1:8765.

Tests: `pip install pytest`, then `python -m pytest`. They use a saved copy of the sandbox and no network.

## How it fits together

| File | Job |
|---|---|
| `scraper.py` | Crawls the website from the home page |
| `normalize.py` | Makes streets, names and phones comparable |
| `matcher.py` | Matches locations to accounts and builds proposals |
| `store.py` | Remembers every proposal and decision (SQLite) |
| `app.py` | Review screen |
| `executor.py` | The only code that writes to the CRM |
| `schedule/crontab` | Daily schedule |

## Matching rules

- **Match:** same street and state, plus the same zip or city.
- **Backup match:** same name and city when the CRM street is blank or a PO box, or when the phone or administrator agrees.
- **Not a match:** a shared name alone. Amberly Manor in Colorado is not Amberly Manor in Ohio.
- **Small spelling differences** ("Centre", "Rehab") count as the same name, so they are not proposed as renames.

## What each finding does

| Finding | Action |
|---|---|
| Wrong parent, no revenue or no open AR | Move the account to Bellhaven |
| Wrong parent, revenue and open AR | Leave it alone, create a new account, set `chow_current_account` on the old one |
| Old name or wrong zip | Correct it |
| Second account for a building | Set `duplicate_of_account`, mark Inactive |
| On the website, not in the CRM | Create it |
| Under Bellhaven, not on the website, new owner's account at the same address | Link to that account, following the same billing rule |
| Under Bellhaven, not on the website, owner unknown | Mark Needs Review, keep the parent |
| CRM street is a PO box | Ask the reviewer (low confidence) |

## Why re-runs are safe

- Each proposal's id comes from the account and the exact change. A decided id is never queued again.
- If the facts change (for example a different new name), that is a new change and gets a new proposal.
- Before a write, the account is read again. If it changed since the proposal, the write is refused.
- The billing rule is checked a second time at that moment.
- After a write, the account is read back to confirm it saved.
- If the site looks broken or loses more than 20% of its locations, the run stops and queues nothing.
