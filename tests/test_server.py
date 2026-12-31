import datetime as dt
import json
import os
import sys
import tempfile
import unittest

DATA = {"version": 1, "nights": {
    "2026-12-31": {"status": "allowed", "checked_at": 1798672200},
    "2027-01-02": {"status": "prohibited", "checked_at": 1798845000},
    "2027-01-03": {"status": "unknown", "checked_at": 1798931400},
}}
_tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
json.dump(DATA, _tmp)
_tmp.close()
os.environ["DENEIGEMENT_DATA"] = _tmp.name
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import server  # noqa: E402

TZ = server.TZ


def at(*a):
    return dt.datetime(*a, tzinfo=TZ)


class Tonight(unittest.TestCase):
    def get(self, now):
        code, obj = server.route("/cities/la-prairie/tonight", {}, now)
        self.assertEqual(code, 200)
        return obj

    def test_allowed_during_night(self):
        n = self.get(at(2026, 12, 31, 3, 0))
        self.assertEqual((n["night"], n["status"], n["side"], n["active"]), ("2026-12-31", "allowed", "odd", True))

    def test_pending_before_evening_check(self):
        n = self.get(at(2026, 12, 31, 8, 0))
        self.assertEqual((n["night"], n["status"], n["side"]), ("2027-01-01", "pending", None))
        self.assertEqual(n["next_check_at"], "2026-12-31T18:10:00-05:00")

    def test_retry_time(self):
        self.assertEqual(self.get(at(2026, 12, 31, 18, 20))["next_check_at"], "2026-12-31T18:40:00-05:00")

    def test_unknown_after_deadline(self):
        self.assertEqual(self.get(at(2026, 12, 31, 20, 30))["status"], "unknown")

    def test_prohibited(self):
        n = self.get(at(2027, 1, 1, 21, 0))
        self.assertEqual((n["status"], n["parking_allowed"], n["side"]), ("prohibited", False, None))

    def test_off_season(self):
        n = self.get(at(2027, 7, 1, 12, 0))
        self.assertEqual((n["status"], n["next_check_at"]), ("off_season", None))


class Errors(unittest.TestCase):
    def test_invalid_date(self):
        self.assertEqual(server.route("/cities/la-prairie/nights/2026-02-30", {})[0], 400)

    def test_invalid_limit(self):
        self.assertEqual(server.route("/cities/la-prairie/nights", {"limit": ["0"]})[0], 400)

    def test_unknown_city(self):
        self.assertEqual(server.route("/cities/montreal/tonight", {})[1]["error"]["code"], "city_not_found")

    def test_history_order(self):
        code, obj = server.route("/cities/la-prairie/nights", {}, at(2027, 1, 3, 12, 0))
        self.assertEqual([n["night"] for n in obj["nights"]], ["2027-01-03", "2027-01-02", "2026-12-31"])


class Spec(unittest.TestCase):
    def test_openapi_is_json(self):
        with open(os.path.join(server.WEB, "openapi.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["openapi"], "3.1.0")


if __name__ == "__main__":
    unittest.main()
