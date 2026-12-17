# GymStatistics

Трекер тренировок в зале: подходы, прогрессия весов, консольное меню и Telegram-бот.

Ощущения: **1 — тяжело, 3 — в самый раз, 5 — легко**.

## Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Running tests

```bash
python -m pytest tests -v
```

## Console app

```bash
python src/main.py
```

Меню умеет заводить тренажёры, дописывать старые дни пакетом подходов и строить график (по умолчанию — вес последнего подхода).

## Telegram bot

1. Скопируй `env.example` в окружение и заполни значения:

```bash
export TELEGRAM_BOT_TOKEN=...
export TELEGRAM_ALLOWED_USER_ID=...   # свой Telegram user id
export GYM_DB_PATH=src/database/gym_tracker.db
```

2. Запуск:

```bash
python src/bot.py
```

Сценарий: начать/продолжить тренировку → выбрать тренажёр → записать вес/повторы/ощущение по подходам → закончить. Незакрытая тренировка хранится в базе.

## Project structure

```
GymStatistics/
├── src/
│   ├── bot.py
│   ├── database/
│   │   ├── database.py
│   │   ├── suggestion.py
│   │   └── tables/
│   │       ├── exercises.py
│   │       ├── schedule.py
│   │       ├── sessions.py
│   │       ├── table.py
│   │       └── workouts.py
│   ├── input.py
│   ├── main.py
│   └── menu.py
├── tests/
├── env.example
├── requirements.txt
└── README.md
```

## Model

- `Exercises` — тренажёр (тип strength/cardio, normal/assisted, настройки, шаг веса)
- `Sessions` — тренировочный день (`open` / `closed`)
- `Schedule` — порядок упражнений в сессии
- `Workouts` — одна строка = один подход или интервал кардио
