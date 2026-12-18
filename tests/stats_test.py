from datetime import date

from backup import export_json, snapshot
from charts import render_progress_chart
from conftest import log_sets
from database.database import Database
from stats import (
    DayStat,
    format_duration,
    format_progress,
    format_rest,
    format_session_summary,
    personal_record,
    plateau_streak,
    summarize_days,
    summarize_session,
)


def _days(*items):
    return [(day, [dict(weight=w, repetitions=r, feeling=f) for w, r, f in sets]) for day, sets in items]


class TestSummarizeDays:
    def test_strength_headline_is_the_heaviest_set(self):
        stats = summarize_days(_days(('2025-03-01', [(40, 10, 3), (45, 8, 2), (40, 10, 4)])))
        assert len(stats) == 1
        assert (stats[0].value, stats[0].reps, stats[0].sets) == (45.0, 8, 3)
        assert stats[0].volume == 40 * 10 + 45 * 8 + 40 * 10
        assert stats[0].avg_feeling == 3.0

    def test_assisted_headline_is_the_lightest_assistance_and_has_no_volume(self):
        stats = summarize_days(_days(('2025-03-01', [(20, 8, 3), (14, 6, 2)])), assisted=True)
        assert stats[0].value == 14.0 and stats[0].volume == 0

    def test_cardio_uses_time_weighted_speed(self):
        days = [('2025-03-01', [
            {'time': 180, 'speed': 6.0, 'feeling': 3},
            {'time': 60, 'speed': 10.0, 'feeling': 4},
        ])]
        stat = summarize_days(days, cardio=True)[0]
        assert stat.value == 7.0
        assert stat.minutes == 4.0

    def test_days_without_sets_are_skipped(self):
        assert summarize_days([('2025-03-01', [])]) == []


class TestProgressHelpers:
    def _stats(self, values):
        return [
            DayStat(day=date(2025, 3, index + 1), sets=3, value=value, reps=10, volume=0, avg_feeling=3.0)
            for index, value in enumerate(values)
        ]

    def test_record_for_normal_and_assisted(self):
        stats = self._stats([40, 45, 42.5])
        assert personal_record(stats).value == 45
        assert personal_record(stats, assisted=True).value == 40
        assert personal_record([]) is None

    def test_plateau_streak(self):
        assert plateau_streak(self._stats([40, 45, 45, 45])) == 3
        assert plateau_streak(self._stats([40, 45])) == 1
        assert plateau_streak([]) == 0

    def test_format_progress_text(self):
        text = format_progress('Жим', self._stats([40, 42.5, 42.5, 42.5, 42.5]))
        assert 'Рекорд: 42.5 кг × 10' in text
        assert '4 тренировки подряд' in text
        assert text.index('2025-03-05') < text.index('2025-03-01')

    def test_format_progress_escapes_html(self):
        assert '&lt;b&gt;' in format_progress('<b>', [])

    def test_formatters(self):
        assert format_rest(75) == '1:15'
        assert format_rest(-5) == '0:00'
        assert format_duration(72) == '1 ч 12 мин'
        assert format_duration(45) == '45 мин'


class TestSessionSummary:
    def test_totals_skip_assisted_volume_and_compute_duration(self):
        log = [
            {'weight_type': 'normal', 'sets': [
                {'weight': 40, 'repetitions': 10, 'feeling': 3, 'created_at': '2025-03-01 10:00:00'},
                {'weight': 40, 'repetitions': 10, 'feeling': 5, 'created_at': '2025-03-01 10:03:00'},
            ]},
            {'weight_type': 'assisted', 'sets': [
                {'weight': 14, 'repetitions': 8, 'feeling': 4, 'created_at': '2025-03-01 11:12:00'},
            ]},
            {'weight_type': 'normal', 'sets': []},
        ]
        summary = summarize_session(log)
        assert summary['exercises'] == 2 and summary['sets'] == 3
        assert summary['volume'] == 800
        assert round(summary['avg_feeling'], 2) == 4.0
        assert summary['minutes'] == 72
        text = format_session_summary(summary)
        assert 'объём: 800 кг' in text and '1 ч 12 мин' in text

    def test_old_sets_without_timestamps_have_no_duration(self):
        log = [{'weight_type': 'normal', 'sets': [
            {'weight': 40, 'repetitions': 10, 'feeling': 3, 'created_at': None},
            {'weight': 40, 'repetitions': 10, 'feeling': 3, 'created_at': None},
        ]}]
        assert summarize_session(log)['minutes'] is None


class TestChart:
    def test_renders_a_png(self):
        stats = summarize_days(_days(('2025-03-01', [(40, 10, 3)]), ('2025-03-08', [(42.5, 10, 4)])))
        png = render_progress_chart('Жим', stats, ylabel='кг')
        assert png.startswith(b'\x89PNG')

    def test_renders_inverted_axis_for_assisted(self):
        stats = summarize_days(_days(('2025-03-01', [(20, 8, 3)]), ('2025-03-08', [(17.5, 8, 4)])), assisted=True)
        assert render_progress_chart('Подтягивания', stats, ylabel='кг', invert=True).startswith(b'\x89PNG')


class TestBackup:
    def test_snapshot_keeps_only_the_newest_copies(self, db, tmp_path):
        db.add_exercise('A')
        for _ in range(5):
            snapshot(db, tmp_path, keep=3)
        copies = sorted(tmp_path.glob('gym_*.db'))
        assert len(copies) == 3

        restored = Database(str(copies[-1]))
        try:
            assert [row.name for row in restored.get_all_exercises()] == ['A']
        finally:
            restored.close()

    def test_json_export_contains_exercises_and_sets(self, db):
        db.add_exercise('A', alias='Жим', target_muscle_group='Грудь')
        log_sets(db, date(2025, 3, 1), 'A', [(40, 10, 3), (42.5, 8, 2)])
        data = export_json(db)

        assert data['format'] == 'gymstatistics-backup'
        assert data['exercises'][0]['alias'] == 'Жим'
        session = data['sessions'][0]
        assert session['date'] == '2025-03-01' and session['status'] == 'closed'
        sets = session['entries'][0]['sets']
        assert [(item['weight'], item['repetitions'], item['feeling']) for item in sets] == [(40.0, 10, 3), (42.5, 8, 2)]
