from unittest import TestCase
from scripts.import_access import parse, views


def line(path, agent="Mozilla/5.0", second="00", status=200):
    return f'8.8.8.8 - - [28/Dec/2026:17:00:{second} +0800] "GET {path} HTTP/2.0" {status} 23 "-" "{agent}"'


class ImportTests(TestCase):
    def test_poll_scanner_and_missing_data(self):
        for logs in [
            [line("/"), line("/api/status")],
            [line("/"), line("/api/state", status=503)],
            [
                line("/", "Mozilla/5.0 HeadlessChrome"),
                line("/api/state", "Mozilla/5.0 HeadlessChrome"),
            ],
        ]:
            self.assertEqual(list(views(parse(logs)[1])), [])

    def test_one_state_can_confirm_only_one_visit(self):
        rows, activity = parse(
            [
                line("/?token=secret"),
                line("/"),
                line("/api/state?view=discover", second="10"),
            ]
        )
        self.assertNotIn("secret", str(rows))
        self.assertEqual(len(list(views(activity))[0][2]), 1)
