# ThzLab — электронный лабораторный журнал

Фотографируете страницы бумажного лабжурнала — модель с компьютерным зрением переводит их в
Markdown (таблицы, диаграммы Mermaid), метаданные и JSON, а запись хранит фото оригинала.
Распознанное сразу становится записью журнала, поправить его можно бок о бок с фото. Одна
запись — одна дата: если на фото несколько дат, из него выходит несколько записей, а фото
дня, у которого запись уже есть, добавляются к ней. Фото установки и приборов модель не
читает как страницы, а кладёт к записи отдельно. Потом
записи ищут, читают, собирают таблицы за период; к записи прикладывают папку измерения и
PDF-отчёты и открывают их из неё (отчёт — прямо в окне, папку — в VS Code).

Журнал — обычная папка с файлами Markdown: её можно держать в git, открывать в любом
редакторе, читать скриптами и агентами.

| Пакет | Что внутри |
|---|---|
| `packages/thzlab-core` | журнал на диске, поисковый индекс, оцифровка страниц (без Qt) |
| `packages/thzlab-cli` | команда `thzlab` |
| `packages/thzlab-gui` | окно (PySide6) |
| `packages/thzlab-bot` | бот в Telegram (aiogram): фото страниц → записи журнала |
| `packages/thzlab` | мета-пакет на PyPI |

Устройство — в [docs/architecture.md](docs/architecture.md), интерфейс — в
[docs/interface.md](docs/interface.md).

## Установка

Готовая сборка под Windows — zip на странице
[Releases](https://github.com/yarvod/ThzLab/releases); дальше программа обновляется сама
(Help → Check for updates). Или пакетом с PyPI:

```bash
uv tool install "thzlab[all]"   # окно и бот; "thzlab[gui]" — только окно
```

## Начало

```bash
thzlab init ~/journal --name "SIS lab"
thzlab providers add openai --url https://api.openai.com/v1 --model gpt-4.1 --ask-key --default
thzlab --journal ~/journal gui
```

Подойдёт любой сервер с OpenAI-совместимым API и моделью, которая понимает картинки; ключ
хранится в связке ключей системы. Или Codex — через его адаптер ACP, без ключа (нужен
Node.js; Codex входит вашим аккаунтом):

```bash
codex login
thzlab providers add codex --codex --default
thzlab providers test codex
```

Страницы можно присылать с телефона боту в Telegram: создайте бота у @BotFather, вставьте
токен в Настройки → Telegram и впишите, кому он отвечает (имена пользователей Telegram;
остальным бот не отвечает вовсе). Бот работает, пока открыто окно; на машине без окна —
`thzlab bot token`, `thzlab bot admins @alice`, `thzlab --journal ~/journal bot run`.

Без модели можно попробовать на симуляторе: `--simulate`. Что модели отправлено и что она
ответила — в окне (Справка → Журнал программы; у записи — «Ответы модели») или
`thzlab -v digitize <id>`.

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
