# Архитектура ThzLab

ThzLab — электронный лабораторный журнал. Страницы бумажного журнала фотографируют,
vision-модель переводит их в Markdown (таблицы GFM, диаграммы Mermaid), метаданные и JSON,
а запись хранит фото оригинала рядом с текстом. Человек проверяет распознанное бок о бок с
фото, и только тогда запись становится частью журнала.

Интерфейс описан в [interface.md](interface.md), идеи на потом — в [backlog.md](backlog.md).

## Принципы

- **Журнал — это папка с обычными файлами.** Источник истины — файлы записей; база SQLite —
  только индекс для поиска, её всегда можно собрать заново. Журнал можно держать в git,
  читать в любом редакторе Markdown (VS Code, Obsidian), а агенты и скрипты читают его
  без программы.
- **Один источник у каждого факта.** Текст, таблицы и диаграммы записи живут в `entry.md`;
  `data.json` выводится из него при каждом сохранении и никогда не правится руками.
- **Ничего не попадает в журнал без человека.** Распознанное — черновик (`status: draft`),
  пока его не приняли на экране проверки.
- **Ядро без Qt, без потоков и без часов в домене.** Окно, командная строка и скрипты —
  клиенты одного и того же ядра. Сервера нет: процессы делят журнал через файлы, индекс —
  SQLite в режиме WAL.

## Журнал на диске

```
<journal>/
  thzlab.toml                        # имя журнала, тетради, инструкции для модели, папка-инбокс
  inbox/                             # фото, ещё не ставшие записями (как сняты: JPEG, HEIC, PNG)
  entries/
    2026-12-08-7f3a9c/               # id записи: дата создания + 6 hex, не меняется никогда
      entry.md                       # YAML-шапка + Markdown: источник истины
      data.json                      # производный: метаданные и таблицы с числами (для скриптов)
      pages/p1.jpg, p2.heic          # оригиналы страниц как сняты (EXIF сохранён)
      digitized.json                 # каждая попытка распознать: модель, сервер, токены, время, ответ или ошибка
      .history/                      # прежние версии entry.md, по одной на сохранение
  .trash/                            # удалённые записи и фото (удаление обратимо)
  .thzlab/                           # производное, не в git: index.sqlite, thumbs/, hashes.json
```

`entry.md`:

```markdown
---
id: 2026-12-08-7f3a9c
title: IV-кривые смесителя №4
date: 2026-12-08                     # дата, написанная на странице
created: 2026-12-08T14:32:10+03:00
updated: 2026-12-08T14:40:02+03:00
status: reviewed                     # digitizing | draft | reviewed | failed
notebook: Журнал 3
pages: [41, 42]                      # номера страниц бумажной тетради
tags: [sis, iv]
devices: [sr830, keithley-2400]
links: []                            # ссылки на измерения ThzDAQ, другие записи (backlog)
images: [pages/p1.jpg, pages/p2.jpg] # порядок страниц
summary: Сняли IV при 4.2 K, щель 2.8 мВ, ток утечки мал.
---

## IV при 4.2 K

| Vb, mV | I, uA |
|-------:|------:|
| 0.5    | 0.1   |
| 2.8    | ⟦?41⟧ |

```mermaid
flowchart LR
  LO --> Mixer --> IF
```
```

- **Сомнения модели** — `⟦?текст⟧` прямо в тексте: окно подсвечивает их и переходит от одного
  к другому, поиск находит `has:doubt`. Принятая запись может их сохранить.
- **Таблицы** — GFM-таблицы в тексте. Заголовок таблицы — ближайший заголовок или строка над ней,
  единицы — в шапке столбца (`Vb, mV` или `Vb (mV)`). Домен разбирает их в типизированные
  таблицы (числа с десятичной запятой тоже) для `data.json`, индекса и вида «Таблицы».
- **Диаграммы** — блоки ```` ```mermaid ````. Mermaid годится для блок-схем; электрическую схему
  от руки он не передаст: источником истины остаётся фото.

## Пакеты

| пакет | модуль | что в нём | зависит от |
|---|---|---|---|
| `thzlab-core` | `thzlab_core` | журнал на диске, индекс, оцифровка, настройки моделей | msgspec, pyyaml, pillow(+heif), requests, keyring, platformdirs |
| `thzlab-cli` | `thzlab_cli` | команда `thzlab` | core |
| `thzlab-gui` | `thzlab_gui` | окно на PySide6 | core, PySide6 (+QtWebEngine), markdown-it-py, qtawesome |
| `thzlab` | `thzlab` | мета-пакет на PyPI, `from thzlab import open_journal` | core, cli; extras `gui`, `all` |

Зависимости идут в одну сторону: gui → core ← cli. Границы проверяет `uv run lint-imports`
(контракты в корневом `pyproject.toml`).

## Ядро: слои

```
compose.py  →  adapters/  →  application/  →  domain/
```

- **`domain/`** — понятия журнала, чистые функции, ни файлов, ни часов, ни сети:
  - `entry.py`: `Entry` (id, title, date, created, updated, status, notebook, pages, tags,
    devices, links, images, summary, body), `Status`, `EntrySummary` (то, что показывает список);
  - `ids.py`: id записи из времени и случайности, которые передают снаружи;
  - `markdown.py`: разбор тела — таблицы (`Table`: title, columns, units, rows, числа),
    диаграммы (`Diagram`: title, mermaid), сомнения (`⟦?…⟧`), первые строки для списка;
  - `query.py`: язык поиска → `Query` (ниже);
  - `digitized.py`: ответ модели как `msgspec.Struct` (`Digitized`), из него генерируется
    JSON-схема для structured output — схема никогда не пишется руками;
  - `grouping.py`: какие фото инбокса — одна запись (снятые подряд с промежутком меньше N минут);
  - `aggregate.py`: таблицы записей, склеенные по одинаковым столбцам, экспорт CSV / TSV / JSON;
  - `info.py`: что журнал знает о себе (`thzlab.toml`): имя, тетради, инструкции, папка-инбокс,
    сохранённые поиски.
- **`application/`** — сценарии над портами:
  - `ports.py`: `EntryStore` (записи и их файлы), `SearchIndex`, `Digitizer`, `Images`, `Clock`;
  - `errors.py`: `JournalError`, `DigitizeError` (запись стала `failed`), `ProviderError`;
  - `journal.py`: `Journal` — то, что журнал умеет (ниже);
  - `digitizing.py`: страницы записи → картинки для модели → ответ → черновик;
  - `providers.py`: серверы моделей (`Provider`: name, base_url, model, есть ли ключ) и какой выбран;
    его порты `ProviderStore`, `Keys` живут здесь же.
- **`adapters/`** — файлы, SQLite, сеть, картинки:
  - `files.py`: `entry.md` (YAML-шапка), `data.json`, `pages/`, `.history/`, `.trash/`, инбокс;
  - `sqlite_index.py`: индекс SQLite FTS5 (`unicode61 remove_diacritics 2`, кириллица тоже),
    фасеты, таблицы; пересобирается по `mtime` файлов;
  - `openai_digitizer.py`: OpenAI-совместимый `chat/completions` с картинками (base64) и
    `response_format: json_schema`; если сервер схему не принимает — `json_object` и схема в
    промпте; промпт — файл пакета `prompts/digitize.md`;
  - `simulated.py`: модель для `--simulate` и тестов — правдоподобный ответ без сети;
  - `images.py`: Pillow + pillow-heif: поворот по EXIF, миниатюры, JPEG для модели
    (длинная сторона ≤ 2048), sha256 фото против повторного импорта;
  - `config.py`: `thzlab.toml` журнала; настройки программы
    (`platformdirs.user_config_dir("ThzLab")/providers.toml`); ключи — в `keyring`
    (служба `thzlab`), никогда в файлах;
  - `atomic.py`: файлы пишутся целиком (их видят наблюдатели и другие процессы); `clock.py`.
- **`compose.py`** — единственное место, где адаптеры собираются в `Journal`:
  `open_journal(path, *, simulate=False)`, `init_journal(path, name)`, `find_journal(start)`
  (журнал, найденный вверх от папки, как workspace в ThzDAQ).

### Что умеет `Journal`

Все методы синхронны; окно зовёт долгие (`digitize`) в своём пуле потоков.

| метод | что делает |
|---|---|
| `info` | имя, путь, тетради, инструкции для модели |
| `inbox()` / `add_to_inbox(paths)` | фото инбокса; импорт копирует, повторы (sha256) пропускает |
| `suggest_groups(items)` | какие фото инбокса вместе — одна запись |
| `create_entry(items, title="")` | новая запись из фото инбокса (фото переезжают в `pages/`) |
| `new_entry(title)` | пустая запись, набранная руками |
| `digitize(id, provider=None, hint="")` | распознать страницы записи → черновик + попытка в `digitized.json` |
| `propose(id, provider=None, hint="")` | распознать заново, не сохраняя: окно показывает ответ против текущего текста |
| `entry(id)` / `save(entry)` | прочитать / сохранить (прежняя версия — в `.history/`) |
| `accept(id)` | черновик → `reviewed` |
| `delete(id)` / `discard(items)` | в `.trash/`, обратимо |
| `search(query, limit, offset)` | `Hit`: краткое описание записи + фрагмент с совпадением |
| `facets(query)` | счётчики: теги, приборы, тетради, месяцы, статусы |
| `tables(query)` | таблицы найденных записей — для вида «Таблицы» и экспорта CSV |
| `notebook_pages(notebook)` | какие страницы тетради оцифрованы — карта тетради |
| `sync()` | что изменилось на диске с прошлого раза → `Changes(added, changed, removed)` |
| `reindex()` | собрать индекс заново |

### Язык поиска

Строка поиска одна; `Query` разбирает её в домене, индекс строит SQL.

| пишут | значит |
|---|---|
| `смеситель iv` | полнотекстово, последнее слово — как префикс (поиск по мере набора) |
| `"щель 2.8"` | фраза |
| `#sis`, `tag:sis` | тег |
| `@sr830`, `device:sr830` | прибор |
| `notebook:"Журнал 3"` | тетрадь |
| `date:2026-11`, `from:2026-11-01`, `to:2026-11-30` | даты (написанные на странице) |
| `has:table`, `has:diagram`, `has:doubt` | что есть в записи |
| `status:draft` | статус |
| `page:41` | страница тетради |

### Модель и что ей дают

Модель получает страницы записи и контекст журнала: его инструкции (язык, обозначения,
сокращения: «Vb — напряжение смещения»), **уже существующие теги и приборы** (чтобы она
называла их так же, а не плодила синонимы), тетради. Отвечает структурой `Digitized`: title,
date, notebook_pages, tags, devices, summary, markdown (с таблицами, mermaid и `⟦?…⟧`), doubts
(что и почему под сомнением). Ответ целиком сохраняется в `digitized.json` с моделью,
сервером, токенами и временем — запись всегда можно распознать заново другой моделью и сравнить.

## Окно

PySide6, тёмная тема с оранжевым акцентом, как ThzDAQ. Устройство и сценарии — в
[interface.md](interface.md). Внутри: `app.py` → `main_window.py` (только собирает) → виды
(`views/`) → виджеты (`widgets/`) и модели представления (`models/`, QObject на QtCore,
зовут `Journal`) → `theme.py`, `settings.py`. Нижний модуль не импортирует верхний.

Текст записи показывает `QWebEngineView`: Markdown → HTML (`markdown-it-py`), диаграммы —
`mermaid.js` из `web/vendor/` (кладёт `scripts/fetch_web_assets.py` при сборке; без него
диаграмма показывается кодом).

Изменения журнала на диске (git pull, правка в редакторе, команда `thzlab`) окно видит через
`QFileSystemWatcher` и `Journal.sync()`.

## Сборка, релизы, обновления

- `sh build.sh` / `build.bat` — PyInstaller по `ThzLab.spec`: `ThzLab` (окно) и `thzlab-cli`
  (консоль) над одним `_internal`.
- `uv run python release.py X.Y.Z[-beta.N]` ставит одну версию программе и всем пакетам,
  `uv lock`, тег `vX.Y.Z`, push. `.github/workflows/release.yml` тестирует, собирает zip
  под Windows x64, публикует GitHub release и пакеты на PyPI (секрет `PYPI_API_TOKEN`).
- Help → Check for updates берёт последний релиз GitHub (`thzlab_gui/updates.py`) и ставит его
  отдельным `updater.exe` (`thzlab_gui/updater.py`), как в ThzDAQ.
