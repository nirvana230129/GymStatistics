import pytest
from datetime import date
from src.input import input_date, input_int, input_float, parse_hybrid_values, input_str


class TestInput:
    def test_input_date(self):
        assert input_date('t') == date.today()
        for sep in ['-', ':', ' ', '=', '  ']:
            assert input_date(f"01{sep}01") == date(date.today().year, 1, 1)
            assert input_date(f"1{sep}1") == date(date.today().year, 1, 1)
            assert input_date(f"12{sep}31") == date(date.today().year - 1, 12, 31)
            assert input_date(f"2025{sep}12{sep}31") == date(2025, 12, 31)
        assert input_date("2025-05:05") == date(2025, 5, 5)
        with pytest.raises(ValueError):
            input_date("")
        with pytest.raises(ValueError):
            input_date("qqq")

    def test_input_int(self):
        assert input_int("123") == 123
        assert input_int("-123") == -123
        assert input_int("abc123def") == 123
        with pytest.raises(ValueError):
            input_int("abc")

    def test_input_float(self):
        assert input_float("123.45") == 123.45
        assert input_float("-.5") == -0.5
        with pytest.raises(ValueError):
            input_float("abc")

    def test_input_str_preserves_case(self):
        assert input_str("Подтягивания узкие") == "Подтягивания узкие"
        assert input_str("  Seat 4  ") == "Seat 4"


class TestHybridInput:
    def test_single_value_duplicated_for_multiple_sets(self):
        assert parse_hybrid_values('40', 'float', 3) == [40.0, 40.0, 40.0]
        assert parse_hybrid_values('10', 'int', 2) == [10, 10]

    def test_single_value_for_one_set(self):
        assert parse_hybrid_values('40', 'float', 1) == 40.0
        assert parse_hybrid_values('10', 'int', 1) == 10

    def test_comma_separated_values(self):
        assert parse_hybrid_values('40, 42.5, 45', 'float', 3) == [40.0, 42.5, 45.0]
        assert parse_hybrid_values('10,8,8', 'int', 3) == [10, 8, 8]

    def test_invalid_hybrid_values(self):
        with pytest.raises(ValueError):
            parse_hybrid_values('40, 42.5', 'float', 3)
        with pytest.raises(ValueError):
            parse_hybrid_values('', 'int', 3)
