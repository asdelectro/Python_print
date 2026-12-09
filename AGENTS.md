# LabelPrinter

Станция печати этикеток 51×25 мм для приборов Radiacode (RC-102, RC-103, RC-103G, RC-110, RC-410). Работает только в Windows.
Знания о проекте: [.memory-bank/index.md](.memory-bank/index.md). [README.md](README.md) — краткое введение для людей; источник правды — код и Memory Bank. Меняешь поведение, которое описано в README, — обнови и его.

## Вход

| Что | Как |
| --- | --- |
| Установить зависимости | `pip install -r requirements.txt` |
| Запустить окно | `python main.py` |
| Напечатать одну этикетку | `python main.py --serial RC-110-333456` (код возврата 0 или 1) |
| Напечатать список | `PrtSer.bat` (серийники и путь задаются в файле) |
| Собрать exe | `pyinstaller build.spec --noconfirm` (окно без консоли; перед сборкой подними `VERSION` в `version.py`) |
| Проверить | `python -m py_compile main.py print_labels.py hardware.py station.py device_serial.py ui_qt.py panel.py artwork.py version.py` и `ruff check --select F,E9,E7 .` |

Для разработки установи `pip install -r requirements-dev.txt`. Локальные проверки с подставными устройствами и сервисами — `python -m pytest -q`. Реальную печать, прибор и сеть проверяют на станции. Подробнее в [project-commands](.memory-bank/steerings/project-commands.md).

## Карта

| Путь | Что там |
| --- | --- |
| `main.py` | Запуск Qt, CLI, вызов InvenTree |
| `print_labels.py` | Класс `LabelPrinter`: макет этикетки, DataMatrix, выбор печати Acrobat или GDI |
| `hardware.py` | Обёртка `ctypes` над `RCDevices.dll` |
| `station.py` | Ядро цикла и привязка этикетки к прибору |
| `panel.py`, `artwork.py` | Экран оператора, стиль, журнал печати, иллюстрации |
| `ui_qt.py` | Рабочие потоки Qt, настройки принтера |
| `version.py` | Номер версии; время сборки пишет `build.spec`, оба видны в «⚙ Настройки» |
| `conf.toml` | Координаты, принтер, путь к Acrobat |
| `template51x25.pdf` | Фон этикетки (Illustrator) |
| `build.spec` | Сборка PyInstaller |
| `tests/` | Pytest: ядро станции, окно, GDI, CLI, состав сборки |
| `PrtSer.bat` | Пакетная печать по списку серийников |

Не трогать и не считать источником правды: `.venv/`, `__pycache__/`, `build/`, `dist/`, `*.exe`, `*.log`, `web_label.pdf`, `.hg/`.

`RCDevices.dll` и её зависимость `libmysql64.dll` — бинарники производителя. Не правь и не удаляй их: без любой из них станция не запустится (`tests/test_build.py` сверяет их с `build.spec`). `libdmtx-64.dll` берётся из пакета `pylibdmtx`.

## Правила

1. Новую модель добавляй в `MODELS` в `device_serial.py`, метод `_CreateXXXLabel` и ветку в `create_label`. Окно строит кнопки из `MODELS`.
2. Координаты текста задавай в `conf.toml`. Числа в методах `_CreateXXXLabel` — только поправки одной модели.
3. Новую зависимость добавляй в `requirements.txt` и, если нужен скрытый импорт, в `hiddenimports` в `build.spec`.
4. Новый файл данных добавляй в `datas` в `build.spec`.
5. Не добавляй токены и пароли в `.py` и `.toml`.
6. Не добавляй в коммит `*.exe`, `temp_*`, `web_label.pdf`, `__pycache__`.
7. После правки кода запускай `py_compile` и `ruff check --select F,E9,E7 .`. Новые замечания не допускай.
8. Меняй `.memory-bank/` в том же изменении, что и поведение.

## Точки остановки (только с подтверждением человека)

- Печать на реальный принтер и запуск `PrtSer.bat`.
- Любой вызов InvenTree, особенно удаление (`inventree_delete_if_exists`).
- Изменение формата серийного номера, `printer_name`, пути `acrobat` в `conf.toml`.
- Пересборка и замена `LabelPrinter.exe` на станции.
- Новая зависимость.

## Рабочие файлы агента

Планы и отчёты клади в `.agent-docs/` (в `.gitignore`).

## Чего здесь нет

| Знание | Где лежит |
| --- | --- |
| Продукт, роли, словарь, сценарии | [product/](.memory-bank/product/index.md) |
| Контейнеры, интеграции, контракты | [architecture/](.memory-bank/architecture/index.md) |
| Правила, риски, секреты, команды | [steerings/](.memory-bank/steerings/index.md) |
| Сборка, выкладка, диагностика | [ops/](.memory-bank/ops/index.md) |
