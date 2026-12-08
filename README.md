# ThzLab — электронный лабораторный журнал

Фотографируете страницы бумажного лабжурнала — модель с компьютерным зрением переводит их в
Markdown (таблицы, диаграммы Mermaid), метаданные и JSON, а запись хранит фото оригинала.
Распознанное проверяется бок о бок с фото и только тогда становится частью журнала. Потом
записи ищут, читают, собирают таблицы за период, смотрят карту тетради.

Журнал — обычная папка с файлами Markdown: её можно держать в git, открывать в любом
редакторе, читать скриптами и агентами.

| Пакет | Что внутри |
|---|---|
| `packages/thzlab-core` | журнал на диске, поисковый индекс, оцифровка страниц (без Qt) |
| `packages/thzlab-cli` | команда `thzlab` |
| `packages/thzlab-gui` | окно (PySide6) |
| `packages/thzlab` | мета-пакет на PyPI |

Устройство — в [docs/architecture.md](docs/architecture.md), интерфейс — в
[docs/interface.md](docs/interface.md).

## Установка

Готовая сборка под Windows — zip на странице
[Releases](https://github.com/yarvod/ThzLab/releases); дальше программа обновляется сама
(Help → Check for updates). Или пакетом с PyPI:

```bash
uv tool install "thzlab[gui]"
```

## Начало

```bash
thzlab init ~/journal --name "SIS lab"
thzlab providers add openai --url https://api.openai.com/v1 --model gpt-4.1 --ask-key --default
thzlab --journal ~/journal gui
```

Подойдёт любой сервер с OpenAI-совместимым API и моделью, которая понимает картинки; ключ
хранится в связке ключей системы. Без ключа можно попробовать на симуляторе: `--simulate`.

Фото с телефона удобнее всего класть в синхронизируемую папку (iCloud Drive, Google Drive,
Syncthing) и указать её в настройках журнала — окно само заберёт новые фото в инбокс.

## Разработка

Нужны Python 3.12 и [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run thzlab init journal --name Demo
uv run thzlab-gui --journal journal --simulate
uv run pytest
```

Правила для разработчиков и агентов — в [AGENTS.md](AGENTS.md).

## Лицензия

MIT
