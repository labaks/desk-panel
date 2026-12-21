# Панель рабочего стола

Небольшое окно на рабочем столе Windows (tkinter): всё нужное одним взглядом.

| Карточка | Что показывает | Модуль |
|---|---|---|
| Сервер | заряд, температура, память домашнего сервера (Домбот, `/api/status`); тревога в Телеграм, если сервер молчит | `panel/server.py` |
| Звук | кнопки устройств вывода, клик — сделать устройством по умолчанию | `panel/audio.py` |
| Мышь | заряд 8BitDo Retro R8 (через 2.4G-адаптер) | `panel/mouse.py` |
| Геймпад | заряд подключённого геймпада: Bluetooth LE (из Windows), DualSense, Pro Controller / Joy-Con, Xbox; видна, только пока он подключён | `panel/gamepad.py` |
| Погода | ряд мини-карточек: сейчас + ближайшие часы, клик — сегодня + следующие дни; подробности в подсказке над каждой (Open-Meteo, без ключа); город — `weather` в `panel.json` | `panel/weather.py` |
| Загрузки Steam | прогресс и скорость, пока Steam что-то качает; клик — загрузки в Steam | `panel/steam.py` |
| Claude | лимиты Claude: 5 часов и неделя | `panel/claude.py` |

Окно и отрисовка — `desk_panel.pyw`, общие цвета и настройки — `panel/common.py`, скруглённые карточки — `panel/ui.py`.

## Запуск

```
pip install -r requirements.txt
pythonw desk_panel.pyw
```

Без аргументов запускается сторож: он держит саму панель (`--child`) и поднимает её после падения.
«Закрыть» в меню закрывает и сторожа. Автозапуск — ярлык «Панель рабочего стола» в папке «Автозагрузка».

Управление: перетаскивание за любое место (позиция запоминается), клик по серверу — сайт,
правый клик — меню (разделы, иконки и видимость кнопок звука, поверх окон).

## Настройки

Папка `%USERPROFILE%\dombot-widget\` (не AppData: приложения из Microsoft Store видят подменённую копию):

- `panel.json` — позиция, скрытые разделы, кнопки звука, город погоды `"weather": {"city": "…", "lat": …, "lon": …}`;
- `config.json` — сервер: `key`, `urls`, `tg_token`, `tg_chat`. Задать:
  `python -m panel.server --set-key KEY`, `--set-urls URL…`, `--set-telegram TOKEN CHAT_ID`;
- `widget.log` — лог, `alert.json` — состояние тревоги.

Карточка Claude берёт данные пакета [claude-usage-widget](https://pypi.org/project/claude-usage-widget/)
и токен Claude Code CLI из `~/.claude`.
