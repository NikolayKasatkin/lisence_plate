from app.specnomer.number_parser import extract_number


tests = [
    "Продаю А777АА777",
    "Номер А777АА77 в продаже",
    "Цена за А777АА777 250000",
    "А777**",
    "А777АА***",
    "звоните по телефону 89991234567",
]


for text in tests:

    number = extract_number(text)

    print(
        f"{text:<50} -> {number}"
    )