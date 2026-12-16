# Агрегированные результаты профилирования 15.11.26

[Подробный справочник всех колонок](COLUMNS.md) — значения, единицы, правила агрегации и подробный разбор восстановления.

Созданы шесть папок. Начните с README.md, затем 01_queries.tsv. Таблицы 01–19 — доступные внутренние метрики, 21–23 — покрытие и полный внешний результат. Файлы all_* содержат все поля агрегатора в длинном виде.

**Все три Wikidata-профиля оборваны посреди строки. Для части запросов внутренних метрик нет; они не заменены нулями. YAGO-профили полные.**

| Папка | Вызовов в профиле | Успешных строк results | Нет профиля | Оборванный профиль |
|---|---:|---:|---:|---:|
| [wiki-shortest-aggregated](wiki-shortest-aggregated/README.md) | 399 | 525 | 127 | 1 |
| [wiki-simple-aggregated](wiki-simple-aggregated/README.md) | 417 | 525 | 109 | 1 |
| [wiki-trails-aggregated](wiki-trails-aggregated/README.md) | 413 | 525 | 113 | 1 |
| [yago-shortest-aggregated](yago-shortest-aggregated/README.md) | 7 | 7 | 0 | 0 |
| [yago-simple-aggregated](yago-simple-aggregated/README.md) | 7 | 7 | 0 | 0 |
| [yago-trails-aggregated](yago-trails-aggregated/README.md) | 7 | 7 | 0 | 0 |

Графики не создавались. Исходные файлы не изменялись. Все времена — мс, MiB = байты / 1048576. Ошибка запроса №205 в каждом Wikidata-прогоне: info=-7001, см. errors-extracted.txt.
