import unittest
from datetime import date

from portal.work_activity import activity_chart


class ActivityChartTest(unittest.TestCase):
    def test_groups_quantities_and_keeps_days_without_work(self):
        chart = activity_chart(date(2026, 12, 1), date(2026, 12, 3), [
            (date(2026, 12, 1), "gps_install", 1),
            (date(2026, 12, 1), "sensors_install", 2),
            (date(2026, 12, 1), "chip_install", 1),
            (date(2026, 12, 1), "other", 9),
            (date(2026, 12, 3), "arvento", 2),
            (date(2026, 12, 3), "tanker", 1),
            (date(2026, 12, 3), "chip_service", 1),
            (date(2026, 12, 3), "gps_service", 1),
            (date(2026, 12, 3), "sensors_service", 2),
        ])
        self.assertEqual(chart.frequency, "По дням")
        self.assertEqual((chart.installations, chart.service), (4, 7))
        self.assertEqual([(p.period.installations, p.period.service) for p in chart.points],
                         [(4, 0), (0, 0), (0, 7)])
        self.assertGreaterEqual(chart.ticks[-1][0], 7)

    def test_weeks_start_monday_and_clip_first_and_last_days(self):
        start, end = date(2026, 12, 30), date(2027, 2, 3)
        chart = activity_chart(start, end, [
            (start, "chip_install", 1),
            (date(2027, 1, 3), "chip_install", 1),
            (date(2027, 1, 4), "gps_service", 1),
            (end, "gps_service", 2),
        ])
        first, second = (point.period for point in chart.points[:2])
        self.assertEqual(chart.frequency, "По неделям")
        self.assertEqual((first.start, first.end, first.installations), (start, date(2027, 1, 3), 2))
        self.assertEqual((second.start, second.service), (date(2027, 1, 4), 1))
        self.assertEqual((chart.points[-1].period.end, chart.points[-1].period.service), (end, 2))

    def test_months_keep_year_and_clipped_boundaries(self):
        start, end = date(2026, 10, 18), date(2027, 5, 1)
        chart = activity_chart(start, end, [(date(2027, 1, 2), "gps_service", 4)])
        self.assertEqual(chart.frequency, "По месяцам")
        self.assertEqual(chart.points[0].period.start, start)
        self.assertEqual(chart.points[3].period.end, date(2027, 1, 31))
        self.assertEqual(chart.points[3].period.service, 4)
        self.assertEqual(chart.points[-1].period.end, end)

    def test_no_bars_for_unrelated_work(self):
        day = date(2026, 12, 10)
        chart = activity_chart(day, day, [(day, "other", 4)])
        self.assertEqual(chart.points, [])
        self.assertEqual((chart.installations, chart.service), (0, 0))

    def test_long_period_caps_number_of_points(self):
        start, end = date(1970, 1, 1), date(2026, 12, 31)
        chart = activity_chart(start, end, [(end, "gps_install", 1)])
        self.assertLessEqual(len(chart.points), 31)
        self.assertEqual(chart.points[-1].period.end, end)
        self.assertEqual(chart.points[-1].period.installations, 1)
