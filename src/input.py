from datetime import date
import re


def parse_input(dtype, msg: str = None, can_be_empty=None):
    """
    Parse data from the user for a given dtype using a type-specific parser.

    :param dtype: 'date' | 'str' | 'int' | 'float'
    :param msg: pre-print message
    :param can_be_empty: flag for string input
    :return: parsed value of requested type or None if user entered 'exit'
    """
    if msg is not None:
        msg = msg.strip()
        if not msg.startswith('\t'):
            msg = '\t' + msg
        if not msg.endswith(':'):
            msg = msg + ':'
        msg += ' '

    input_functions = {
        'date': input_date,
        'str': input_str,
        'int': input_int,
        'float': input_float,
    }

    tips = {
        'date': '\tEnter date in format yyyy-mm-dd or mm-dd (using current or last year) or "t" for today or "exit" to finish: ',
        'str': '\tEnter string: ',
        'int': '\tEnter integer number or "exit" to finish: ',
        'float': '\tEnter float number or "exit" to finish: ',
    }

    kwargs = {
        'date': {},
        'str': {'can_be_empty': can_be_empty},
        'int': {},
        'float': {},
    }

    res = None
    first_time = True
    while res is None:
        tip = msg if msg is not None and first_time else tips[dtype]
        raw = input(tip)
        user_input = raw.strip()
        first_time = False
        if user_input.lower() in ['exit', 'e']:
            break
        try:
            # Keep original case for strings; normalize only command-like inputs elsewhere.
            value = user_input if dtype == 'str' else user_input.lower()
            res = input_functions[dtype](value, **kwargs[dtype])
        except ValueError as e:
            print(f'There was an error during the entering: {e}. Please try again.')
    return res


def input_date(user_input) -> date:
    """
    Parse a date from string.

    Supported formats: yyyy-mm-dd and mm-dd (using current or previous year),
    and a special shortcut 't' for today.
    """
    if user_input == 't':
        return date.today()

    numbers = re.findall(r'\d+', user_input)

    if len(numbers) == 2:  # mm-dd
        month, day = map(int, numbers)
        current_year = date.today().year
        res_date = date(current_year, month, day)

        if res_date > date.today():
            res_date = date(current_year - 1, month, day)
        return res_date

    if len(numbers) == 3:  # yyyy-mm-dd
        year, month, day = map(int, numbers)
        return date(year, month, day)

    raise ValueError('Wrong date format')


def input_int(user_input) -> int:
    """
    Extract the first integer number from a string.
    """
    numbers = re.findall(r'-?\d+', user_input)

    if numbers:
        number = numbers[0]
        if number.endswith('-'):
            number = number[:-1]
        return int(number)
    raise ValueError("No integer number found")


def input_float(user_input) -> float:
    """
    Extract the first floating-point number from a string.
    """
    numbers = re.findall(r'-?\d+\.?\d*|-?\.\d+', user_input)

    if numbers:
        number = numbers[0]
        if number.endswith('-'):
            number = number[:-1]
        return float(number)
    raise ValueError("No floating-point number found")


def parse_hybrid_values(user_input: str, dtype: str, sets: int):
    """
    Parse one value or a comma-separated list for per-set workout input.

    If a single value is provided, it is duplicated for all sets when sets > 1.
    If multiple values are provided, their count must match the number of sets.
    """
    if dtype not in ('int', 'float'):
        raise ValueError("Hybrid list supports only 'int' and 'float'")

    parser = input_int if dtype == 'int' else input_float
    parts = [part.strip() for part in user_input.split(',') if part.strip()]
    if not parts:
        raise ValueError('At least one value is required')

    values = [parser(part) for part in parts]
    if len(values) == 1:
        if sets == 1:
            return values[0]
        return values * sets
    if len(values) != sets:
        raise ValueError(f'Expected 1 or {sets} values, got {len(values)}')
    return values


def parse_hybrid_list(dtype: str, msg: str, sets: int):
    """
    Read per-set values from the user using hybrid list rules.
    """
    if msg is not None:
        msg = msg.strip()
        if not msg.startswith('\t'):
            msg = '\t' + msg
        if not msg.endswith(':'):
            msg = msg + ':'
        msg += ' '

    tip = msg or '\tEnter value(s): '
    hybrid_tip = (
        f'{tip}(one value for all sets or {sets} comma-separated values, '
        f'or "exit" to finish): '
    )

    while True:
        user_input = input(hybrid_tip).strip()
        if user_input.lower() in ['exit', 'e']:
            return None
        try:
            return parse_hybrid_values(user_input, dtype, sets)
        except ValueError as e:
            print(f'There was an error during the entering: {e}. Please try again.')


def input_str(user_input, can_be_empty=True) -> str:
    """
    Process the string from user_input.
    """
    text = user_input.strip()
    if not can_be_empty and not text:
        raise ValueError("The string cannot be empty")
    return text
