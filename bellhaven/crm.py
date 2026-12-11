"""Small client for the CRM sandbox API."""
import json
import urllib.error
import urllib.parse
import urllib.request


class CrmError(RuntimeError):
    pass


class Crm:
    def __init__(self, base_url, token):
        self.base = base_url + "/api/v1"
        self.token = token

    def _call(self, method, path, body=None):
        request = urllib.request.Request(
            self.base + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise CrmError(f"{method} {path}: HTTP {error.code} {error.read().decode()[:300]}") from error
        except OSError as error:
            raise CrmError(f"{method} {path}: {error}") from error

    def _all(self, resource):
        rows, page = [], 1
        while True:
            result = self._call("GET", f"/{resource}?page={page}&page_size=50")
            rows += result["data"]
            if len(rows) >= result["total"]:
                return rows
            if not result["data"]:
                raise CrmError(f"Got {len(rows)} of {result['total']} {resource}. Not safe to continue.")
            page += 1

    def accounts(self):
        return self._all("accounts")

    def contacts(self):
        return self._all("contacts")

    @staticmethod
    def _record(result):
        # Accept both a bare record and one wrapped in {"data": ...}.
        record = result["data"] if isinstance(result.get("data"), dict) else result
        if "account_id" not in record:
            raise CrmError(f"Unexpected reply from the CRM: {str(result)[:200]}")
        return record

    def get(self, account_id):
        return self._record(self._call("GET", "/accounts/" + urllib.parse.quote(account_id)))

    def create(self, fields):
        return self._record(self._call("POST", "/accounts", fields))

    def update(self, account_id, fields):
        return self._record(self._call("PATCH", "/accounts/" + urllib.parse.quote(account_id), fields))
