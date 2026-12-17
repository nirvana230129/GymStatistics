from datetime import date
from database.database import Database
from database.tables.exercises import STRENGTH, CARDIO, NORMAL, ASSISTED
from tabulate import tabulate
from input import parse_input, parse_hybrid_list


class Interface:
    """
    User-facing interface for interacting with the database via menus.
    """

    def __init__(self, db: Database, clear: bool = False) -> None:
        self.db = db
        if clear:
            self.db.create()
            self.db.clear()

    def _prompt_exercise_type(self) -> str:
        while True:
            choice = input("Тип упражнения (1 - силовое, 2 - кардио): ").strip()
            if choice == '1':
                return STRENGTH
            if choice == '2':
                return CARDIO
            print("Неверный тип упражнения.")

    def _prompt_weight_type(self) -> str:
        while True:
            choice = input("Тип веса (1 - обычный, 2 - с поддержкой/облегчением): ").strip()
            if choice == '1':
                return NORMAL
            if choice == '2':
                return ASSISTED
            print("Неверный тип веса.")

    def _empty_to_none(self, value: str | None) -> str | None:
        if value is None or value == '':
            return None
        return value

    def _prompt_and_add_exercise(self, exercise_name: str) -> bool:
        alias = self._empty_to_none(parse_input('str', "Введите псевдоним (необязательно)"))
        target_muscle_group = self._empty_to_none(
            parse_input('str', "Введите целевую группу мышц (необязательно)")
        )
        exercise_type = self._prompt_exercise_type()
        weight_type = NORMAL
        weight_step = None
        if exercise_type == STRENGTH:
            weight_type = self._prompt_weight_type()
            weight_step = parse_input('float', "Введите шаг веса (по умолчанию 2.5)")
        machine_settings = self._empty_to_none(
            parse_input('str', "Введите настройки тренажера (необязательно)")
        )
        try:
            self.db.add_exercise(
                exercise_name,
                alias,
                target_muscle_group,
                exercise_type,
                weight_type,
                machine_settings,
                weight_step,
            )
        except Exception as e:
            print(f"Ошибка при добавлении упражнения: {e}")
            return False
        print(f"Упражнение '{exercise_name}' успешно добавлено.")
        return True

    def _show_exercise_settings(self, exercise_name: str) -> None:
        exercise = self.db.get_exercise(exercise_name)
        if exercise and exercise[6]:
            print(f"Настройки тренажера: {exercise[6]}")
        if exercise and exercise[4] == STRENGTH and exercise[7] is not None:
            print(f"Шаг веса: {exercise[7]}")

    def _collect_workout_data(self, exercise_name: str, sets: int) -> dict | None:
        exercise = self.db.get_exercise(exercise_name)
        if exercise is None:
            print(f"Упражнение '{exercise_name}' не найдено.")
            return None

        exercise_type = exercise[4]
        self._show_exercise_settings(exercise_name)

        if exercise_type == STRENGTH:
            weight = parse_hybrid_list(
                'float',
                f'Введите вес(а) для {sets} подход(ов)',
                sets,
            )
            if weight is None:
                return None
            repetitions = parse_hybrid_list(
                'int',
                f'Введите повторения для {sets} подход(ов)',
                sets,
            )
            if repetitions is None:
                return None
            return {
                'weight': weight,
                'repetitions': repetitions,
                'time': None,
                'speed': None,
            }

        time_values = parse_hybrid_list(
            'int',
            f'Введите время в секундах для {sets} интервал(ов)',
            sets,
        )
        if time_values is None:
            return None
        speed = parse_hybrid_list(
            'float',
            f'Введите скорость для {sets} интервал(ов)',
            sets,
        )
        if speed is None:
            return None
        return {
            'weight': None,
            'repetitions': None,
            'time': time_values,
            'speed': speed,
        }

    def add_exercise(self) -> None:
        try:
            exercise_name = parse_input(
                'str',
                "Введите название упражнения (или 'exit' для завершения)",
                can_be_empty=False,
            )
            if exercise_name is None:
                print("Отменено.")
                return
            self._prompt_and_add_exercise(exercise_name)
        except ValueError as e:
            print(f"Ошибка: {e}")

    def edit_exercise_meta(self) -> None:
        self.show_table_data(self.db.get_all_exercises())
        exercise_name = parse_input(
            'str',
            "Введите название упражнения (или 'exit' для завершения)",
            can_be_empty=False,
        )
        if exercise_name is None:
            print("Отменено.")
            return
        exercise = self.db.get_exercise(exercise_name)
        if exercise is None:
            print(f"Упражнение '{exercise_name}' не найдено.")
            return

        print("1. Изменить настройки тренажера")
        print("2. Изменить шаг веса")
        choice = input("Выберите действие: ").strip()
        try:
            if choice == '1':
                settings = self._empty_to_none(
                    parse_input('str', "Новые настройки (пусто = очистить)")
                )
                self.db.update_machine_settings(exercise_name, settings)
                print("Настройки обновлены.")
            elif choice == '2':
                if exercise[4] == CARDIO:
                    print("У кардио нет шага веса.")
                    return
                step = parse_input('float', "Новый шаг веса")
                if step is None:
                    print("Отменено.")
                    return
                self.db.update_weight_step(exercise_name, step)
                print("Шаг веса обновлен.")
            else:
                print("Неверный выбор.")
        except Exception as e:
            print(f"Ошибка: {e}")

    def add_workout_day(self) -> None:
        print("\n=== ВВОД ТРЕНИРОВОЧНОГО ДНЯ ===")
        workout_date = parse_input('date', 'Enter workout date')
        if workout_date is None:
            print("Отменено.")
            return

        try:
            session = self.db.open_session(workout_date)
        except Exception as e:
            print(f"Ошибка при открытии сессии: {e}")
            return

        print(f"\nВводим тренировки на {workout_date}")
        print("\nДоступные упражнения:")
        self.show_table_data(self.db.get_all_exercises())

        while True:
            print("\n" + "-" * 40)
            exercise_name = parse_input(
                'str',
                "Введите название упражнения (или 'exit' для завершения)",
                can_be_empty=False,
            )
            if exercise_name is None:
                break

            if not self.db.get_exercise_id(exercise_name):
                add_new = input(
                    f"Упражнение '{exercise_name}' не найдено. Добавить? (y/n): "
                ).strip().lower()
                if add_new != 'y':
                    continue
                if not self._prompt_and_add_exercise(exercise_name):
                    continue

            print(f"\nВвод данных для упражнения: {exercise_name}")
            sets = parse_input('int', 'Enter sets number')
            if sets is None:
                print("Отменено.")
                continue

            workout_data = self._collect_workout_data(exercise_name, sets)
            if workout_data is None:
                print("Отменено.")
                continue

            feeling = parse_hybrid_list(
                'int',
                (
                    f'Как прошло (1–5) для {sets} подход(ов):\n'
                    '1 меньше плана · 2 халтура в конце · 3 еле-еле · '
                    '4 лёгкое напряжение · 5 могу ещё'
                ),
                sets,
            )
            if feeling is None:
                print("Отменено.")
                continue

            try:
                self.db.add_workout(
                    workout_date=workout_date,
                    exercise_name=exercise_name,
                    order_number=None,
                    sets=sets,
                    feeling=feeling,
                    **workout_data,
                )
                print(f"Тренировка '{exercise_name}' успешно добавлена.")
            except Exception as e:
                print(f"Ошибка: {e}")

        try:
            self.db.close_session(session[0])
        except Exception:
            pass
        print("Тренировочный день завершен.")

    def add_single_exercise(self) -> None:
        print("\n=== ВВОД ОДНОГО УПРАЖНЕНИЯ ===")
        workout_date = parse_input('date', 'Enter workout date')
        if workout_date is None:
            print("Отменено.")
            return

        exercise_name = parse_input(
            'str',
            "Введите название упражнения (или 'exit' для завершения)",
            can_be_empty=False,
        )
        if exercise_name is None:
            print("Отменено.")
            return

        if not self.db.get_exercise_id(exercise_name):
            add_new = input(
                f"Упражнение '{exercise_name}' не найдено. Добавить? (y/n): "
            ).strip().lower()
            if add_new == 'y':
                if not self._prompt_and_add_exercise(exercise_name):
                    return
            else:
                return

        print(f"\nВвод данных для упражнения: {exercise_name} на {workout_date}")

        sets = parse_input('int', 'Enter sets number')
        if sets is None:
            print("Отменено.")
            return

        workout_data = self._collect_workout_data(exercise_name, sets)
        if workout_data is None:
            print("Отменено.")
            return

        feeling = parse_hybrid_list(
            'int',
            (
                f'Как прошло (1–5) для {sets} подход(ов):\n'
                '1 меньше плана · 2 халтура в конце · 3 еле-еле · '
                '4 лёгкое напряжение · 5 могу ещё'
            ),
            sets,
        )
        if feeling is None:
            print("Отменено.")
            return

        try:
            self.db.open_session(workout_date)
            self.db.add_workout(
                workout_date=workout_date,
                exercise_name=exercise_name,
                order_number=None,
                sets=sets,
                feeling=feeling,
                **workout_data,
            )
            print(f"Тренировка '{exercise_name}' успешно добавлена.")
        except Exception as e:
            print(f"Ошибка: {e}")

    def delete_exercise_interactive(self) -> None:
        self.show_table_data(self.db.get_all_exercises())
        if not self.db.get_all_exercises():
            return
        try:
            exercise_name = parse_input(
                'str',
                "Введите название упражнения для удаления (или 'exit' для завершения)",
                can_be_empty=False,
            )
            if exercise_name is None:
                print("Отменено.")
                return
            confirm = input(
                f"Вы уверены, что хотите удалить упражнение '{exercise_name}' "
                f"и все связанные данные? (y/n): "
            ).strip().lower()
            if confirm == 'y':
                self.db.delete_exercise(exercise_name)
                print(f"Упражнение '{exercise_name}' успешно удалено.")
            else:
                print("Удаление отменено.")
        except Exception as e:
            print(f"Ошибка: {e}")

    def delete_workout_by_date_interactive(self) -> None:
        self.show_dates()
        if not self.db.get_all_dates():
            return
        try:
            workout_date = parse_input('date', 'Enter workout date')
            if workout_date is None:
                print("Отменено.")
                return

            self.show_workouts_by_date(workout_date)
            confirm = input(
                f"Вы уверены, что хотите удалить все тренировки на {workout_date}? (y/n): "
            ).strip().lower()
            if confirm == 'y':
                self.db.delete_workout_by_date(workout_date)
                print(f"Все тренировки на {workout_date} успешно удалены.")
            else:
                print("Удаление отменено.")
        except Exception as e:
            print(f"Ошибка: {e}")

    def delete_specific_workout_interactive(self) -> None:
        self.show_dates()
        if not self.db.get_all_dates():
            return
        try:
            workout_date = parse_input('date', 'Enter workout date')
            if workout_date is None:
                print("Отменено.")
                return

            self.show_workouts_by_date(workout_date)
            exercise_name = parse_input(
                'str',
                "Введите название упражнения для удаления (или 'exit' для завершения)",
                can_be_empty=False,
            )
            if exercise_name is None:
                print("Отменено.")
                return

            confirm = input(
                f"Вы уверены, что хотите удалить тренировку '{exercise_name}' "
                f"на {workout_date}? (y/n): "
            ).strip().lower()
            if confirm == 'y':
                self.db.delete_workout(workout_date, exercise_name)
                print(f"Тренировка '{exercise_name}' на {workout_date} успешно удалена.")
            else:
                print("Удаление отменено.")
        except Exception as e:
            print(f"Ошибка: {e}")

    def run_delete_menu(self) -> None:
        while True:
            print("\n" + "=" * 50)
            print("МЕНЮ УДАЛЕНИЯ ДАННЫХ")
            print("=" * 50)
            print("1. Показать все упражнения")
            print("2. Показать все даты с тренировками")
            print("3. Показать тренировки по дате")
            print("4. Удалить упражнение")
            print("5. Удалить все тренировки по дате")
            print("6. Удалить конкретную тренировку")
            print("0. Вернуться в главное меню")

            choice = input("\nВыберите действие (0-6): ").strip()

            if choice == '0':
                print("Возврат в главное меню.")
                break
            if choice == '1':
                self.show_table_data(self.db.get_all_exercises())
            elif choice == '2':
                self.show_dates()
            elif choice == '3':
                try:
                    workout_date = parse_input('date', 'Enter workout date')
                    if workout_date:
                        self.show_workouts_by_date(workout_date)
                except ValueError:
                    print("Ошибка при вводе даты.")
            elif choice == '4':
                self.delete_exercise_interactive()
            elif choice == '5':
                self.delete_workout_by_date_interactive()
            elif choice == '6':
                self.delete_specific_workout_interactive()
            else:
                print("Неверный выбор. Попробуйте снова.")

    def run_main_menu(self) -> None:
        while True:
            print("\n\n" + "=" * 50)
            print("ГЛАВНОЕ МЕНЮ")
            print("=" * 50)
            print("1. Добавить упражнение")
            print("2. Добавить запись одного упражнения")
            print("3. Добавить тренировочный день")
            print("4. Найти тренировку")
            print("5. Показать все упражнения")
            print("6. Показать все расписание")
            print("7. Показать все тренировки")
            print("8. Построить график прогресса")
            print("9. Управление удалением данных")
            print("10. Изменить настройки/шаг упражнения")
            print("0. Выход")

            choice = input("\nВыберите действие (0-10): ").strip()

            if choice == '0':
                print("До свидания!")
                break
            if choice == '1':
                self.add_exercise()
            elif choice == '2':
                self.add_single_exercise()
            elif choice == '3':
                self.add_workout_day()
            elif choice == '4':
                self.find_workout()
            elif choice == '5':
                self.show_table_data(self.db.get_all_exercises())
            elif choice == '6':
                self.show_table_data(self.db.get_all_schedule())
            elif choice == '7':
                self.show_table_data(self.db.get_all_workouts())
            elif choice == '8':
                self.plot_progress()
            elif choice == '9':
                self.run_delete_menu()
            elif choice == '10':
                self.edit_exercise_meta()
            else:
                print("Неверный выбор. Попробуйте снова.")

    def find_workout(self) -> None:
        try:
            workout_date = parse_input('date', 'Enter workout date')
            if workout_date is None:
                print("Отменено.")
                return

            exercise_name = parse_input(
                'str',
                "Введите название упражнения (или 'exit' для завершения)",
                can_be_empty=False,
            )
            if exercise_name is None:
                print("Отменено.")
                return

            result = self.db.find_workout(workout_date, exercise_name)
            if result:
                print(f"\nНайдены тренировки для '{exercise_name}' на {workout_date}:")
                for record in result:
                    print(record)
            else:
                print(f"Тренировки для '{exercise_name}' на {workout_date} не найдены.")
        except Exception as e:
            print(f"Ошибка: {e}")

    def show_dates(self) -> None:
        dates = self.db.get_all_dates()
        if not dates:
            print("В базе данных нет тренировок.")
            return

        print("\nСписок дат с тренировками:")
        print("-" * 30)
        for i, workout_date in enumerate(dates, 1):
            print(f"{i}. {workout_date}")

    def show_workouts_by_date(self, workout_date: date) -> None:
        workouts = self.db.get_workouts_by_date(workout_date)
        if not workouts:
            print(f"На {workout_date} нет тренировок.")
            return
        self.show_table_data(workouts)

    def show_table_data(self, data) -> None:
        print(tabulate(data, headers=self.db.get_columns(), tablefmt="grid"))

    def plot_progress(self) -> None:
        try:
            exercise_name = parse_input(
                'str',
                "Введите название упражнения для построения графика (или 'exit' для завершения)",
                can_be_empty=False,
            )
            if exercise_name is None:
                print("Отменено.")
                return

            metric_choice = input(
                "Метрика (1 - последний подход, 2 - средний вес, 3 - max/min): "
            ).strip()
            if metric_choice == '2':
                metric = 'avg'
            elif metric_choice == '3':
                metric = 'max'
            else:
                metric = 'last'
            self.db.plot_weights(exercise_name, metric=metric)
        except Exception as e:
            print(f"Ошибка: {e}")
