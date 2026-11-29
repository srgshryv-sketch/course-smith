# CourseSmith: инструкции для агентов

## Что это за проект

Производство электронных учебных курсов из материалов заказчика. Входы лежат в `референсы/` и `текст для курса/`, результат — валидированный пакет cmi5 + SCORM 1.2 в `dist/`.

## Команды

```bash
python3 tools/build_course.py examples/demo/course.json   # собрать курс
python3 tools/extract_text.py <файл> --out work/sources/<имя>.md
```

## Правила

- Не изменяйте `референсы/` и `текст для курса/` — это входные данные.
- Формат спецификации: `docs/course-spec.md`. Рабочий пример: `examples/demo/course.json`.
- Не выдавайте пакет, если `cmi5 lint` вернул код 2. Смотрите `dist/<slug>-build-report.md`.
- Не используйте `--no-validate` для приёмки.
- Медиа — только локальные файлы в `assets/`. Внешние URL, CDN, шрифты и трекеры запрещены.
- Не выдумывайте факты, цифры и цитаты. Неподтверждённое помечайте `[нужно уточнить]`.
- Производные файлы — только в `work/` и `dist/`.

## Агенты

- `course-smith` — основной процесс.
- `content-architect` — структура и текст `work/course.json`.
- `package-builder` — сборка и проверки.

Запуск: `kimi --agent course-smith` или `kimi --agent-file .kimi-code/agents/course-smith.md`.

Установка на другой машине: `INSTALL.md`; проверка: `bash tools/selfcheck.sh`.
