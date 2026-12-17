# GymStatistics

Трекер тренировок в зале: подходы, прогрессия весов, консольное меню и Telegram-бот.

После подхода бот спрашивает **как прошло** (1–5):

1. сделал на несколько меньше, чем надо  
2. все повторы, но последние были халтурные  
3. все повторы, последние еле-еле  
4. все повторы, в конце небольшое напряжение  
5. все повторы, могу ещё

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

Сценарий: начать/продолжить тренировку → выбрать тренажёр → записать вес/повторы и оценку «как прошло» по подходам → закончить. Незакрытая тренировка хранится в базе. В боте раздел «Записи» показывает последние 8 дат; в базе хранится вся история сессий.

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

## History backup

Канонический бэкап — `data/gym_backup.json` (упражнения + сессии с подходами).  
Человекочитаемый исходник — `GymStatistics_history_final_dates.txt`.  
Пересобрать БД из бэкапа:

```bash
.venv/bin/python scripts/rebuild_history.py
```

Старый `database_backup.txt` больше не SQL-дамп, а указатель на JSON.

## Model

- `Exercises` — тренажёр (тип strength/cardio, normal/assisted, настройки, шаг веса)
- `Sessions` — тренировочный день (`open` / `closed`)
- `Schedule` — порядок упражнений в сессии
- `Workouts` — одна строка = один подход или интервал кардио
