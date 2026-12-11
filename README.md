# Bellhaven CRM sync

Compares the Bellhaven website with the CRM every day and lists the differences, most certain first. One button syncs them to the CRM.

Three things it protects:

1. **Billing history is never lost.** An account with revenue and open AR never changes parent.
2. **Nothing is written on its own.** The daily job only fills the list. A person clicks Sync to CRM.
3. **Edge cases go to the right place.** Sold facilities, lookalike names and duplicates each have their own rule.

## Run it

Needs Python 3.10 or newer. There is nothing to install.

1. Copy `.env.example` to `.env` and add your token.
2. `python -m bellhaven.run` checks the website and fills the list. It never writes to the CRM.
3. `python -m bellhaven.app` opens the app at http://127.0.0.1:8765.

Tests: `pip install pytest`, then `python -m pytest`. They use a saved copy of the sandbox and no network.

## Files

| File | Job |
|---|---|
| `scraper.py` | Crawls the website from the home page |
| `normalize.py` | Makes streets, names, care labels and phones comparable |
| `matcher.py` | Matches locations to accounts, including the billing rule |
| `ownership.py` | Who an account belongs to, and the steps when that is unclear |
| `veracity.py` | Active, Needs Review or Duplicate for each item |
| `rules.py` | What each field depends on and how often it changes |
| `sync.py` | Typed values, and the order things are written |
| `executor.py` | The only code that writes to the CRM |
| `app.py` | The screen |
| `notes.py` | Why it matters, how it works |
| `static/` | The two diagrams on the Why it matters tab, from my side project |
| `store.py` | Remembers every item and decision (SQLite) |
| `.github/workflows/daily.yml` | Daily schedule on GitHub |
| `schedule/crontab` | Daily schedule on your own machine |

## Matching

- **Normalize first:** "Northwest" and "NW", or "Memory Support" and "Memory Care", become the same before anything is compared.
- **Then compare** the parent, plus the child's name, address and care.
- **Match:** same street and state with the same zip or city, or the same name in the same city.
- **Not a match:** the same name in another city.
- **Mixed-up data stops the run:** one account matching two locations, or two locations at one address.

## Verifying the owner

When the website and the CRM name different parents, the app shows who the account belonged to and how it was used: parent, past revenue, open AR now and contacts. The owner counts as supported when the address and at least one more detail (name, phone or administrator) agree with the website. If only the address agrees, it says to check the owner first and gives the steps, but only for a current client.

The sandbox has no created date, so that step points to Created Date and Account History in Salesforce.

## Customers who moved or left

- **Moved:** the same name and at least two past details (address, phone, administrator or care) still match. The same account is updated instead of creating a second one. If they are a current client, the app says to call first.
- **Left:** a Bellhaven account that is not on the website, with no new owner found. It becomes Needs Review, because missing from a website is not proof they left. A current client gets a call. Anyone else can be archived with Edit, which keeps the name and parent.
- **Light process:** if they are not a current client, or the contact no longer works there, nobody calls and nothing goes to billing now. Only what is already known is changed. So ownership is not left wrong forever, these go on a monthly recheck list: Needs Review accounts, and notes that say "Recheck". Open AR always goes to billing.
- **Current client** means active, with revenue or open AR. The sandbox has no better sign.

Accounts with no parent and no link to Bellhaven are listed but never changed.

## Active, Needs Review or Duplicate

Most accounts still match the website on most of their parent and child data, so each item gets a plain label instead of a percent.

- **Active:** stays or becomes Active.
- **Needs Review:** not on the website and no owner found, or a duplicate that still has open AR.
- **Duplicate:** two CRM accounts for one building. The extra one is marked Inactive and points to the account that is kept with `duplicate_of_account`, so its history stays. Nothing is deleted.

## Syncing

- **Sync to CRM** writes everything on screen. **Sync this one** writes a single item.
- The list can show all items, or only Active, Needs Review or Duplicate.

## What each finding does

| Finding | Action |
|---|---|
| Wrong parent, no revenue or no open AR | Move the account to Bellhaven |
| Wrong parent, revenue and open AR | Leave it alone, create a new account, set `chow_current_account` on the old one |
| Wrong name, address or care type | Correct it. City, state and zip always travel with the street |
| Second account for a building | Set `duplicate_of_account`, mark Inactive |
| On the website, not in the CRM | Create it |
| Under Bellhaven, not on the website, new owner's account at the same address | Link to that account, following the same billing rule |
| Under Bellhaven, not on the website, owner not found | Mark Needs Review, keep the parent. Call current clients. Archive if they left |

## Daily schedule

There are two ways to run it. Both only read the CRM.

- **GitHub Actions** (`.github/workflows/daily.yml`): runs every day at 14:07 UTC and reports the counts on the Actions page. It needs a repository secret named `BELLHAVEN_TOKEN`. Each run starts fresh, so it does not know what was left out in the app, and it cannot compare the community count with the day before.
- **Cron** (`schedule/crontab`): runs at 6 AM on the machine that has the app. This one fills the app's list and remembers every decision.

## Why re-runs are safe

- Synced and left out items are remembered, so they never come back.
- Each account is read again before a write. If it changed since it was listed, the write is refused.
- The billing rule is checked a second time at that moment.
- After a write, the account is read back to confirm it saved and nothing else on it changed.
- If the site looks broken or loses more than 20% of its locations, the run stops and lists nothing.

## New data wins

Address, phone and care type can change. The newest record wins, so the website and the CRM match. Active customers are encouraged to tell us when their address, phone or care type changes, so the newest record is one they confirmed.

- **Phone:** the app compares dates. The website's is when the daily check first saw the number (saved in `website_values`). The CRM's is the account's `updated_at`. The card shows the change and both dates. If the CRM is newer, it is kept and the website is flagged as out of date.
- **Address and care type:** changes come from the website. For a current client, the app says to call and confirm first.
