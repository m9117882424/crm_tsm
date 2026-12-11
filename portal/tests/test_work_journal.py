import unittest
from datetime import date

from portal.work_journal import day_heading, escape_like, page_of_days


class WorkJournalTest(unittest.TestCase):
    def test_paginates_whole_dates_and_bounds_page(self):
        dates = [date(2026, 12, day) for day in range(11, 0, -1)]
        days, page, total = page_of_days(dates, 100)
        self.assertEqual((page, total), (2, 2))
        self.assertEqual(days, dates[7:])
        self.assertEqual(page_of_days([], 1), ([], 1, 1))

    def test_date_heading_is_unambiguous(self):
        self.assertEqual(day_heading(date(2026, 12, 11)), "Пятница · 11.12.2026")

    def test_search_escapes_like_metacharacters(self):
        self.assertEqual(escape_like(r"A_%\B"), r"A\_\%\\B")
