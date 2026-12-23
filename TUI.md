# TUI story2video

Терминальный интерфейс (Textual) для просмотра проектов story2video:
состояние артефактов каждого проекта по этапам конвейера.

## Запуск

```sh
./run.sh
```

Требуется интерактивный терминал (TTY). TUI работает внутри контейнера
`app` (образ `olegmilantiev/s2v-app:latest`): `./run.sh` поднимает
контейнер (`docker compose up -d app`) и запускает интерфейс через
`docker exec -it app python /app/tui/app.py`. Код смонтирован как volume
(`./app:/app`), поэтому правки подхватываются без пересборки образа.

Сборка образа: `./app/build.sh [--push]`.

## Интерфейс

- **Слева** — список проектов: папки в `/projects` (внутри контейнера
  это `./projects` хоста). Навигация стрелками ↑/↓ или мышью (клик).
- **Справа** — таблица «Раздел | Статус» с артефактами выбранного
  проекта. `{basename}` — имя папки проекта.
- **Выход** — `Ctrl+Q` (хоткей виден в подвале/Footer).

## Разделы таблицы

Зелёная `✔` — артефакт есть, красная `✘` — нет.

| Раздел | Файл(ы) | Что показывается |
|--------|---------|------------------|
| Входное аудио | `{basename}.mp3` | наличие входного звукового файла |
| Транскрипция | `{basename}-voice.md` | число строк и начальный/конечный тайминг (парсятся строки `[HH:MM:SS.mmm - HH:MM:SS.mmm] …`) |
| Системный промпт | `{basename}-prompt.md` | наличие промпта сегментации |
| Обзор сегментов | `{basename}-000-segment.md` | наличие общего описания |
| Описание сегментов | `{basename}-NNN-segment.md` | количество (без учёта `000`) |
| Промпты сцен | `{basename}-NNN-prompt-image.md` + `-prompt-video.md` | зелёное, если у всех N из «Описания сегментов» есть оба файла; иначе красное с числом сегментов, где чего-то нет |
| Рендер (png+mp4) | `{basename}-NNN.png` + `{basename}-NNN.mp4` | зелёное только если у всех сегментов есть и картинка, и видео; иначе красное с числом недостающих сегментов |
| Черновик | `{basename}-draft.mp4` | наличие черновика монтажа |
| FCPXML | `{basename}.fcpxml` | наличие timeline для Resolve/FCP |

Логика — в `app/tui/app.py`: `build_rows()` (таблица),
`voice_summary()` (сводка по транскрипции), `TuiApp` (виджеты и
навигация).

## Проверка без терминала (headless)

Агент/скрипты могут проверять UI через встроенный тестовый драйвер
Textual (`App.run_test()`):

```sh
docker exec app sh -c 'cd /app/tui && python -c "
import asyncio, app

async def main():
    a = app.TuiApp()
    async with a.run_test(size=(110, 22)) as pilot:
        await pilot.pause()
        # текст кадра построчно
        for line in a.screen._compositor.render_strips():
            print(''.join(seg.text for seg in line).rstrip())
        # эмуляция клавиш
        await pilot.press('down')
        await pilot.press('ctrl+q')

asyncio.run(main())
"'
```

- `run_test(size=(cols, rows))` — размер эмулируемого терминала
  (без него экран узкий, подвал обрезается);
- `pilot.pause()` — дождаться перерисовки;
- `screen._compositor.render_strips()` — приватный API textual 8.x,
  отдаёт строки кадра;
- в конце лучше нажимать `ctrl+q`, а не закрывать контекст принудительно.

Подробности — в `AGENTS.md`, раздел «TUI-приложение (app)».