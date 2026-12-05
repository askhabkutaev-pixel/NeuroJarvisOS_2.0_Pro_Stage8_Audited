from __future__ import annotations

from neurojarvis.domain.models import LearningTask, TestCase


PLACEMENT_QUESTIONS: tuple[dict, ...] = (
    {
        "id": "py-place-vars", "topic": "variables", "difficulty": 1,
        "prompt": "Что выведет код: x = 2; print(x + 3)?",
        "options": {"a": "23", "b": "5", "c": "Ошибка"}, "correct": "b",
    },
    {
        "id": "py-place-if", "topic": "conditions", "difficulty": 1,
        "prompt": "Какую ветку выполнит условие if 5 > 3?",
        "options": {"a": "Условие истинно", "b": "Условие ложно", "c": "Возникнет ошибка"}, "correct": "a",
    },
    {
        "id": "py-place-range", "topic": "loops", "difficulty": 2,
        "prompt": "Какие числа перебирает for i in range(3)?",
        "options": {"a": "1, 2, 3", "b": "0, 1, 2", "c": "0, 1, 2, 3"}, "correct": "b",
    },
    {
        "id": "py-place-list", "topic": "lists", "difficulty": 2,
        "prompt": "Что вернёт [10, 20, 30][1]?",
        "options": {"a": "10", "b": "20", "c": "30"}, "correct": "b",
    },
    {
        "id": "py-place-function", "topic": "functions", "difficulty": 2,
        "prompt": "Для чего в функции обычно используется return?",
        "options": {"a": "Для возврата результата", "b": "Для вывода текста в консоль", "c": "Для запуска цикла"}, "correct": "a",
    },
    {
        "id": "py-place-dict", "topic": "dictionaries", "difficulty": 3,
        "prompt": "Как получить значение по ключу 'name' из словаря user?",
        "options": {"a": "user.name", "b": "user['name']", "c": 'user("name")'}, "correct": "b",
    },
)

LESSONS: tuple[dict, ...] = (
    {
        "id": "py-basics-input-output", "title": "Ввод и вывод данных", "topic": "input_output",
        "level": "beginner", "order_index": 1,
        "content": {
            "summary": "Научись читать данные через input() и выводить результат через print().",
            "objectives": ["Понимать разницу между строкой и числом", "Преобразовывать ввод с помощью int()", "Форматировать простой вывод"],
            "explanation": "input() всегда возвращает строку. Для арифметики преобразуй её, например, в int(input()). print() выводит значение в стандартный вывод.",
            "example": "name = input()\nprint(f'Привет, {name}!')",
        },
    },
    {
        "id": "py-conditions", "title": "Условия if / else", "topic": "conditions",
        "level": "beginner", "order_index": 2,
        "content": {
            "summary": "Научись выбирать поведение программы с помощью условий.",
            "objectives": ["Использовать if, elif и else", "Сравнивать числа", "Комбинировать логические условия"],
            "explanation": "Условие после if должно давать True или False. Для нескольких веток используй elif. Блоки кода выделяются отступами.",
            "example": "number = int(input())\nif number > 0:\n    print('Положительное')\nelif number < 0:\n    print('Отрицательное')\nelse:\n    print('Ноль')",
        },
    },
    {
        "id": "py-loops", "title": "Циклы for и while", "topic": "loops",
        "level": "beginner", "order_index": 3,
        "content": {
            "summary": "Повторяй действия заданное число раз или пока выполняется условие.",
            "objectives": ["Перебирать range() через for", "Использовать while", "Накапливать результат в переменной"],
            "explanation": "for удобен для перебора последовательности. while повторяет блок, пока условие истинно. Следи, чтобы условие while в итоге менялось.",
            "example": "total = 0\nfor number in range(1, 4):\n    total += number\nprint(total)",
        },
    },
    {
        "id": "py-lists", "title": "Списки и обработка данных", "topic": "lists",
        "level": "beginner", "order_index": 4,
        "content": {
            "summary": "Храни несколько значений в списке и обрабатывай их циклом.",
            "objectives": ["Создавать списки", "Обращаться к элементам по индексу", "Использовать sum(), min() и max()"],
            "explanation": "Список хранит упорядоченные элементы. Индексация начинается с нуля. Цикл for позволяет обработать каждый элемент.",
            "example": "numbers = [3, 5, 8]\nfor number in numbers:\n    print(number)",
        },
    },
    {
        "id": "py-strings", "title": "Строки и методы", "topic": "strings",
        "level": "beginner", "order_index": 5,
        "content": {
            "summary": "Работай с текстом: ищи символы, меняй регистр и считай длину.",
            "objectives": ["Использовать lower() и strip()", "Перебирать символы", "Проверять вхождение подстроки"],
            "explanation": "Строка — последовательность символов. Методы lower() и strip() возвращают новые строки, исходная строка не меняется.",
            "example": "word = input().strip().lower()\nprint(len(word))",
        },
    },
    {
        "id": "py-functions", "title": "Функции", "topic": "functions",
        "level": "beginner", "order_index": 6,
        "content": {
            "summary": "Выделяй повторяемые действия в функции с параметрами и return.",
            "objectives": ["Объявлять функции через def", "Передавать аргументы", "Возвращать результат через return"],
            "explanation": "Функция объединяет действия под именем. Параметры принимают входные значения, return возвращает результат вызывающему коду.",
            "example": "def double(number):\n    return number * 2\n\nprint(double(5))",
        },
    },
    {
        "id": "py-dictionaries", "title": "Словари", "topic": "dictionaries",
        "level": "elementary", "order_index": 7,
        "content": {
            "summary": "Храни пары ключ-значение и быстро находи значение по ключу.",
            "objectives": ["Создавать словари", "Получать значения по ключу", "Проверять наличие ключа"],
            "explanation": "Словарь сопоставляет уникальные ключи со значениями. Оператор in проверяет наличие ключа, а get() позволяет задать значение по умолчанию.",
            "example": "prices = {'apple': 3, 'pear': 2}\nproduct = input().strip().lower()\nprint(prices.get(product, 'Не найдено'))",
        },
    },
    {
        "id": "py-combined-practice", "title": "Практика: алгоритмы", "topic": "algorithms",
        "level": "elementary", "order_index": 8,
        "content": {
            "summary": "Соедини циклы, условия и функции в небольшой алгоритмической задаче.",
            "objectives": ["Разбивать условие на случаи", "Проверять граничные значения", "Собирать решение из небольших шагов"],
            "explanation": "Сначала определи порядок проверок, затем запиши алгоритм и проверь его на малых и граничных примерах.",
            "example": "for number in range(1, 6):\n    if number % 2 == 0:\n        print('even')\n    else:\n        print('odd')",
        },
    },
)

TASKS: tuple[LearningTask, ...] = (
    LearningTask(
        id="py-task-sum-two", lesson_id="py-basics-input-output", title="Сложение двух чисел",
        description="Прочитай два целых числа из двух строк и выведи их сумму.",
        starter_code="# Прочитай два числа и выведи их сумму\n",
        difficulty=1, topic="input_output",
        test_cases=(
            TestCase("sum-1", "Положительные числа", "2\n3\n", "5\n"),
            TestCase("sum-2", "Числа с отрицательным значением", "-4\n9\n", "5\n"),
            TestCase("sum-3", "Нулевые значения", "0\n0\n", "0\n"),
        ),
        hints=("Используй input() два раза.", "Преобразуй каждое значение в int.", "Сложи числа и передай сумму в print()."),
        solution="a = int(input())\nb = int(input())\nprint(a + b)",
    ),
    LearningTask(
        id="py-task-even-odd", lesson_id="py-conditions", title="Чётное или нечётное",
        description="Прочитай целое число. Выведи Чётное, если оно делится на 2 без остатка, иначе выведи Нечётное.",
        starter_code="number = int(input())\n# Добавь проверку условия\n",
        difficulty=1, topic="conditions",
        test_cases=(
            TestCase("eo-1", "Чётное положительное", "8\n", "Чётное\n"),
            TestCase("eo-2", "Нечётное положительное", "7\n", "Нечётное\n"),
            TestCase("eo-3", "Отрицательное чётное", "-4\n", "Чётное\n"),
        ),
        hints=("Оператор % возвращает остаток от деления.", "Для чётного числа выражение number % 2 == 0 истинно.", "Используй if и else с print() в каждой ветке."),
        solution="number = int(input())\nif number % 2 == 0:\n    print('Чётное')\nelse:\n    print('Нечётное')",
    ),
    LearningTask(
        id="py-task-sum-to-n", lesson_id="py-loops", title="Сумма чисел от 1 до N",
        description="Прочитай целое n. С помощью цикла вычисли сумму всех целых чисел от 1 до n включительно. При n = 0 выведи 0.",
        starter_code="n = int(input())\ntotal = 0\n# Добавь цикл\nprint(total)\n",
        difficulty=2, topic="loops",
        test_cases=(
            TestCase("loop-1", "Пять чисел", "5\n", "15\n"),
            TestCase("loop-2", "Один элемент", "1\n", "1\n"),
            TestCase("loop-3", "Ноль", "0\n", "0\n"),
        ),
        hints=("Создай цикл for по range(1, n + 1).", "На каждой итерации добавляй текущее число к total.", "После цикла выведи total."),
        solution="n = int(input())\ntotal = 0\nfor number in range(1, n + 1):\n    total += number\nprint(total)",
    ),
    LearningTask(
        id="py-task-list-sum", lesson_id="py-lists", title="Сумма списка",
        description="В первой строке дано количество чисел n, во второй — n целых чисел через пробел. Выведи их сумму.",
        starter_code="n = int(input())\nnumbers = list(map(int, input().split()))\n# Выведи сумму списка\n",
        difficulty=2, topic="lists",
        test_cases=(
            TestCase("ls-1", "Положительные числа", "3\n1 2 3\n", "6\n"),
            TestCase("ls-2", "Смешанные числа", "4\n-2 5 0 1\n", "4\n"),
            TestCase("ls-3", "Один элемент", "1\n-7\n", "-7\n"),
        ),
        hints=("Встроенная функция sum() принимает итерируемый объект.", "Список numbers уже содержит целые числа.", "Передай sum(numbers) в print()."),
        solution="n = int(input())\nnumbers = list(map(int, input().split()))\nprint(sum(numbers))",
    ),
    LearningTask(
        id="py-task-count-vowels", lesson_id="py-strings", title="Количество гласных",
        description="Прочитай строку и выведи количество английских гласных букв a, e, i, o, u без учёта регистра.",
        starter_code="text = input().lower()\nvowels = 'aeiou'\n# Посчитай гласные\n",
        difficulty=2, topic="strings",
        test_cases=(
            TestCase("str-1", "Обычное слово", "Education\n", "5\n"),
            TestCase("str-2", "Без гласных", "rhythm\n", "0\n"),
            TestCase("str-3", "Верхний регистр", "QUEUE\n", "4\n"),
        ),
        hints=("Перебери символы строки в цикле.", "Для каждого символа проверь условие char in vowels.", "Увеличивай счётчик на 1, когда символ — гласная."),
        solution="text = input().lower()\nvowels = 'aeiou'\ncount = 0\nfor char in text:\n    if char in vowels:\n        count += 1\nprint(count)",
    ),
    LearningTask(
        id="py-task-maximum-three", lesson_id="py-functions", title="Функция максимума",
        description="Прочитай три целых числа, напиши функцию find_max(a, b, c), которая возвращает наибольшее число, и выведи результат её вызова.",
        starter_code="def find_max(a, b, c):\n    # Верни наибольшее число\n    pass\n\na = int(input())\nb = int(input())\nc = int(input())\nprint(find_max(a, b, c))\n",
        difficulty=2, topic="functions",
        test_cases=(
            TestCase("fn-1", "Первое число максимальное", "9\n2\n4\n", "9\n"),
            TestCase("fn-2", "Последнее число максимальное", "-3\n0\n8\n", "8\n"),
            TestCase("fn-3", "Равные числа", "5\n5\n5\n", "5\n"),
        ),
        hints=("Функция должна получить три параметра.", "Сравни числа через if/elif или используй max().", "Верни найденное значение через return."),
        solution="def find_max(a, b, c):\n    return max(a, b, c)\n\na = int(input())\nb = int(input())\nc = int(input())\nprint(find_max(a, b, c))",
    ),
    LearningTask(
        id="py-task-dict-lookup", lesson_id="py-dictionaries", title="Поиск цены в словаре",
        description="Дан словарь цен apple=3 и pear=2. Прочитай название товара в нижнем регистре и выведи его цену. Если ключа нет, выведи Не найдено.",
        starter_code="prices = {'apple': 3, 'pear': 2}\nproduct = input().strip().lower()\n# Найди значение в словаре\n",
        difficulty=3, topic="dictionaries",
        test_cases=(
            TestCase("dict-1", "Первый ключ", "apple\n", "3\n"),
            TestCase("dict-2", "Второй ключ", "pear\n", "2\n"),
            TestCase("dict-3", "Отсутствующий ключ", "banana\n", "Не найдено\n"),
        ),
        hints=("Ключи словаря — строки apple и pear.", "Проверь product in prices или используй prices.get().", "Для отсутствующего ключа выведи строку Не найдено."),
        solution="prices = {'apple': 3, 'pear': 2}\nproduct = input().strip().lower()\nprint(prices.get(product, 'Не найдено'))",
    ),
    LearningTask(
        id="py-task-fizzbuzz", lesson_id="py-combined-practice", title="FizzBuzz",
        description="Прочитай n. Для чисел от 1 до n выведи FizzBuzz, если число делится и на 3, и на 5; Fizz — если только на 3; Buzz — если только на 5; иначе само число. Каждое значение выведи с новой строки.",
        starter_code="n = int(input())\n# Используй цикл и условия\n",
        difficulty=3, topic="algorithms",
        test_cases=(
            TestCase("fb-1", "Первые пять чисел", "5\n", "1\n2\nFizz\n4\nBuzz\n"),
            TestCase("fb-2", "Число кратно обоим", "15\n", "1\n2\nFizz\n4\nBuzz\nFizz\n7\n8\nFizz\nBuzz\n11\nFizz\n13\n14\nFizzBuzz\n"),
        ),
        hints=("Начни цикл с 1 и закончи n включительно.", "Сначала проверь делимость сразу на 3 и 5.", "После общей проверки добавь отдельные ветки для 3 и для 5."),
        solution="n = int(input())\nfor number in range(1, n + 1):\n    if number % 15 == 0:\n        print('FizzBuzz')\n    elif number % 3 == 0:\n        print('Fizz')\n    elif number % 5 == 0:\n        print('Buzz')\n    else:\n        print(number)",
    ),
)
