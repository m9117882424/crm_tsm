import sqlite3
import tempfile
import unittest
from pathlib import Path

from portal.contact import display_time
from portal.contact_sync import export_snapshot, surname_from_source


class ContactProjectionTest(unittest.TestCase):
    def test_uses_surname_from_both_supported_name_orders(self):
        self.assertEqual(surname_from_source("Demo SAMPLE", ""), "SAMPLE")
        self.assertEqual(surname_from_source("Demo SAMPLE", "Образцов Имя Отчество"), "Образцов")

    def test_projection_excludes_other_employee_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.sqlite"
            with sqlite3.connect(path) as source:
                source.executescript("""
                CREATE TABLE people(pass_id, full_name, name_ru, phone, department, kimlik, source_personnel);
                INSERT INTO people VALUES ('500001', 'Demo SAMPLE', '', '05330000000', 'Отдел', 'ignored', 'internal');
                CREATE TABLE calls(id, number, pass_id, event, result, ts, updated_at);
                CREATE TABLE appeals(id, pass_id, body, created_at, author);
                CREATE TABLE events(event_id, received_at);
                """)
            self.assertEqual(export_snapshot(path, True)["people"], [
                {"pass_id": "500001", "surname": "SAMPLE", "phone": "+905330000000", "department": "Отдел"},
            ])
            self.assertEqual(export_snapshot(path, False)["people"], [])

    def test_converts_utc_to_istanbul(self):
        self.assertEqual(display_time("2026-12-10T10:15:00Z"), "10.12.2026 13:15")
