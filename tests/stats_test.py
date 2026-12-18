from datetime import date

from backup import export_json, snapshot
from charts import render_cardio_chart, render_cardio_profile, render_strength_chart
from conftest import log_sets
from database.database import Database
from stats import (
    MODE_ASSISTED,
    MODE_BODYWEIGHT,
    MODE_CARDIO,
    DayStat,
    exercise_mode,
    format_avg_feeling,
    format_duration,
    format_exercise_summary,
    format_progress,
    format_rest,
    format_session_summary,
    format_set_line,
    has_weight_data,
    personal_record,
    plateau_streak,
    set_progress_note,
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
        stats = summarize_days(_days(('2025-03-01', [(20, 8, 3), (14, 6, 2)])), mode=MODE_ASSISTED)
        assert stats[0].value == 14.0 and stats[0].volume == 0

    def test_cardio_uses_time_weighted_speed(self):
        days = [('2025-03-01', [
            {'time': 180, 'speed': 6.0, 'feeling': 3},
            {'time': 60, 'speed': 10.0, 'feeling': 4},
        ])]
        stat = summarize_days(days, mode=MODE_CARDIO)[0]
        assert stat.value == 7.0
        assert stat.minutes == 4.0
        assert stat.distance == (180 * 6.0 + 60 * 10.0) / 3600
        assert stat.peak_speed == 10.0 and stat.peak_seconds == 60

    def test_bodyweight_headline_is_the_best_reps(self):
        days = [('2025-03-01', [
            {'weight': 0.0, 'repetitions': 3, 'feeling': 3},
            {'weight': 0.0, 'repetitions': 5, 'feeling': 2},
        ])]
        stat = summarize_days(days, mode=MODE_BODYWEIGHT)[0]
        assert (stat.value, stat.reps, stat.volume) == (5.0, 5, 0)
        assert not has_weight_data([stat]) or stat.value == 5.0

    def test_every_set_is_kept_for_the_chart(self):
        stat = summarize_days(_days(('2025-03-01', [(40, 10, 3), (45, 8, 2)])))[0]
        assert [(p.weight, p.reps, p.feeling) for p in stat.points] == [(40, 10, 3), (45, 8, 2)]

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
        assert personal_record(stats, mode=MODE_ASSISTED).value == 40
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

    def test_cardio_distance_is_summed(self):
        log = [{'type': 'cardio', 'weight_type': None, 'sets': [
            {'time': 600, 'speed': 6.0, 'feeling': 3, 'created_at': None},
            {'time': 600, 'speed': 12.0, 'feeling': 3, 'created_at': None},
        ]}]
        summary = summarize_session(log)
        assert round(summary['distance'], 2) == 3.0
        assert 'дистанция: 3.0 км' in format_session_summary(summary)

    def test_old_sets_without_timestamps_have_no_duration(self):
        log = [{'weight_type': 'normal', 'sets': [
            {'weight': 40, 'repetitions': 10, 'feeling': 3, 'created_at': None},
            {'weight': 40, 'repetitions': 10, 'feeling': 3, 'created_at': None},
        ]}]
        assert summarize_session(log)['minutes'] is None


class TestExerciseSummary:
    def _entry(self, sets, kind='strength', weight_type='normal'):
        return {'type': kind, 'weight_type': weight_type, 'sets': sets}

    def test_same_weight_and_reps_collapse(self):
        sets = [dict(weight=2.5, repetitions=10, feeling=3)] * 3
        assert format_exercise_summary(self._entry(sets)) == '2.5×10 ×3 · 😤3'

    def test_different_reps_are_listed(self):
        sets = [dict(weight=40, repetitions=r, feeling=f) for r, f in ((10, 3), (8, 4), (8, 4))]
        assert format_exercise_summary(self._entry(sets)) == '40×10/8/8 · 🙂3.7'

    def test_weight_range(self):
        sets = [dict(weight=20, repetitions=10, feeling=3), dict(weight=25, repetitions=10, feeling=3)]
        assert format_exercise_summary(self._entry(sets)).startswith('20–25×10 ×2')

    def test_bodyweight_and_assisted(self):
        body = [dict(weight=0.0, repetitions=3, feeling=2)]
        assert format_exercise_summary(self._entry(body, weight_type='bodyweight')) == '3 повт. · 😓2'
        assisted = [dict(weight=14, repetitions=8, feeling=3)]
        assert format_exercise_summary(self._entry(assisted, weight_type='assisted')).startswith('помощь 14×8')

    def test_cardio_shows_distance_and_time(self):
        stages = [dict(time=180, speed=6.0, feeling=3), dict(time=180, speed=7.0, feeling=3)]
        text = format_exercise_summary(self._entry(stages, kind='cardio', weight_type=None))
        assert text.startswith('0.7 км · 6 мин')

    def test_avg_feeling_text(self):
        assert format_avg_feeling(3.0) == '😤3'
        assert format_avg_feeling(3.67) == '🙂3.7'

    def test_set_lines(self):
        assert format_set_line(dict(weight=42.5, repetitions=10, units='kg', feeling=3)) == '42.5 кг × 10, 😤3'
        assert format_set_line(dict(weight=0.0, repetitions=8, feeling=None), mode=MODE_BODYWEIGHT) == '8 повт.'
        cardio = dict(time=90, speed=6.5, units='kph', feeling=4)
        assert format_set_line(cardio, mode=MODE_CARDIO) == '1:30 @ 6.5 км/ч, 🙂4'

    def test_exercise_mode(self):
        assert exercise_mode('cardio', None) == MODE_CARDIO
        assert exercise_mode('strength', 'assisted') == MODE_ASSISTED
        assert exercise_mode('strength', 'bodyweight') == MODE_BODYWEIGHT
        assert exercise_mode('strength', 'normal') == 'weight'


class TestProgressNote:
    def _prior(self, *values):
        return [
            DayStat(day=date(2025, 3, index + 1), sets=3, value=value, reps=reps, volume=0, avg_feeling=3.0)
            for index, (value, reps) in enumerate(values)
        ]

    def test_new_weight_record(self):
        assert '🏆' in set_progress_note(self._prior((40, 10), (42.5, 8)), 'weight', 45, 8)

    def test_more_reps_on_the_record_weight(self):
        assert 'повторений' in set_progress_note(self._prior((40, 10), (42.5, 8)), 'weight', 42.5, 9)

    def test_change_against_last_time(self):
        assert set_progress_note(self._prior((45, 8), (42.5, 8)), 'weight', 40, 10) == '−2.5 кг к прошлому разу'
        assert set_progress_note(self._prior((40, 8), (42.5, 8)), 'weight', 42.5, 8) is None

    def test_bodyweight_and_assisted(self):
        assert '🏆' in set_progress_note(self._prior((5, 5), (6, 6)), MODE_BODYWEIGHT, 0, 7)
        assert set_progress_note(self._prior((5, 5), (6, 6)), MODE_BODYWEIGHT, 0, 5) == '−1 повт. к прошлому разу'
        assert '🏆' in set_progress_note(self._prior((14, 8), (10, 8)), MODE_ASSISTED, 7, 8)

    def test_no_history_no_note(self):
        assert set_progress_note([], 'weight', 40, 10) is None
        assert set_progress_note(self._prior((40, 10)), MODE_CARDIO, None, None) is None


class TestChart:
    def test_strength_chart_with_both_blocks(self):
        stats = summarize_days(_days(('2025-03-01', [(40, 10, 3), (40, 8, 2)]), ('2025-03-08', [(42.5, 10, 4)])))
        assert render_strength_chart('Жим', stats, mode='weight').startswith(b'\x89PNG')

    def test_assisted_chart_is_inverted(self):
        stats = summarize_days(
            _days(('2025-03-01', [(20, 8, 3)]), ('2025-03-08', [(17.5, 8, 4)])), mode=MODE_ASSISTED
        )
        assert render_strength_chart('Подтягивания', stats, mode=MODE_ASSISTED).startswith(b'\x89PNG')

    def test_bodyweight_chart_hides_the_weight_block(self):
        stats = summarize_days(
            _days(('2025-03-01', [(0, 2, 3)]), ('2025-03-08', [(0, 4, 4)])), mode=MODE_BODYWEIGHT
        )
        assert not has_weight_data(
            summarize_days(_days(('2025-03-01', [(0, 2, 3)]), ('2025-03-08', [(0, 4, 4)])))
        )
        assert render_strength_chart('Подтягивания', stats, mode=MODE_BODYWEIGHT).startswith(b'\x89PNG')

    def test_long_break_and_many_sessions(self):
        days = [(f'2025-{1 + i // 28:02d}-{1 + i % 28:02d}', [(40 + i % 5, 8 + i % 3, 1 + i % 5)]) for i in range(60)]
        days.append(('2026-06-01', [(50, 5, 3)]))
        stats = summarize_days(_days(*days))
        assert render_strength_chart('Жим', stats, mode='weight').startswith(b'\x89PNG')

    def test_cardio_charts(self):
        days = [
            ('2025-03-01', [dict(time=180, speed=6.0, feeling=3), dict(time=180, speed=8.0, feeling=2)]),
            ('2025-03-08', [dict(time=240, speed=6.5, feeling=4), dict(time=120, speed=9.0, feeling=3)]),
        ]
        stats = summarize_days(days, mode=MODE_CARDIO)
        assert render_cardio_chart('Дорожка', stats).startswith(b'\x89PNG')
        assert render_cardio_profile('Дорожка', stats[-1], stats[-2]).startswith(b'\x89PNG')
        assert render_cardio_profile('Дорожка', stats[0], None).startswith(b'\x89PNG')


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
