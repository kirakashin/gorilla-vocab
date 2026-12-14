# 🦍 Gorilla — словарь фильма до просмотра

*Windows app: drop a movie or subtitles, get every word, idiom, phrasal verb and slang expression you might not know, translated in context — before you watch.*

Перетаскиваешь фильм или серию — получаешь список всех слов и выражений, которые можешь не знать: с переводом именно в этом контексте, уровнем CEFR и строкой из фильма. Отмечаешь, что знаешь, — и в следующем фильме эти слова уже не всплывут.

## Установка

1. Скачай `Gorilla-…-win64.zip` со страницы [Releases](../../releases).
2. Распакуй куда угодно и запусти `Gorilla.exe`.
3. В ⚙ Настройках выбери провайдера ИИ и вставь API-ключ.

Ничего устанавливать не нужно: Python и ffmpeg уже внутри. Нужна Windows 10/11 (64-bit).

> Windows SmartScreen может предупредить о неизвестном издателе (exe не подписан): «Подробнее → Выполнить в любом случае».

## Что умеет

- **Вход:** `.mkv`, `.mp4` и другие видео со встроенными текстовыми субтитрами, или `.srt`, `.vtt`, `.ass`, `.txt`. Если рядом с видео лежит `.srt` с тем же именем, берётся он.
- **Что ищет:** слова от выбранного уровня (по умолчанию B1+), а также все фразовые глаголы, идиомы, коллокации, сленг и культурные отсылки.
- **Для каждого:** перевод в контексте, короткое значение, CEFR, пометка (грубое / британское / игра слов), строка из фильма.
- **Сортировка:** по сложности (CEFR + частотность слова по [wordfreq](https://github.com/rspeer/wordfreq)), по порядку в фильме, по частоте в фильме, вперемешку.
- **Отметки** `1` знаю · `2` учу · `3` игнор — в списке и в карточках. База общая для всех фильмов.
- **Словари в один клик:** Cambridge, Cambridge EN→RU, Reverso Context, Urban Dictionary, YouGlish, Google Translate.
- **Экспорт:** CSV и импорт в Anki.
- **Кэш:** повторное открытие того же фильма не тратит токены.

## Провайдеры ИИ

Работает с любым из них — нужен только ключ. ★ — рекомендованные модели (цены за 1M токенов на декабрь 2026; фильм ≈ 20K входных + 45K выходных токенов).

| Провайдер | ★ Дёшево | ★ Качество | Фильм обойдётся примерно |
|---|---|---|---|
| OpenAI | `gpt-6-luna` ($0.10 / $0.50) | `gpt-6.1-terra` | $0.02 / $0.24 |
| DeepSeek | `deepseek-flash` | `deepseek-v4-pro` | $0.06 / $0.20 |
| Google Gemini | `gemini-3.1-flash-lite` | `gemini-3.8-flash` | $0.07 / $0.18 |
| Anthropic | `claude-haiku-5-5` | `claude-sonnet-5-5` | $0.02 / $0.49 |
| OpenRouter | `deepseek/deepseek-v4.1-flash` | — | ~$0.02 |
| Qwen (Alibaba) | `qwen3.8-flash` | — | ~$0.02 |
| Kimi (Moonshot) | — | `kimi-k3` | ~$0.37 |
| Ollama (локально) | `gemma4:12b` | — | бесплатно |

Также подходит любой OpenAI-совместимый API: укажи свой Base URL. Модель можно вписать вручную.

**Ollama:** для фрагментов субтитров нужен контекст побольше: `setx OLLAMA_CONTEXT_LENGTH 16384`, затем перезапусти Ollama.

## Приватность

- Текст субтитров отправляется выбранному провайдеру ИИ. Больше никуда.
- API-ключи, настройки и база слов хранятся локально в `%APPDATA%\Gorilla\` (ключи — открытым текстом в `settings.json`).
- Никакой телеметрии.

## Запуск из исходников

```bat
git clone https://github.com/kirakashin/gorilla-vocab
cd gorilla-vocab
run.bat
```

`run.bat` создаёт `.venv` и ставит зависимости (нужен Python 3.11+). Для видео в режиме разработки нужен `ffmpeg` в PATH или `vendor\ffmpeg.exe`.

Сборка релиза: `build.bat` → `dist\Gorilla\` и `dist\Gorilla-<версия>-win64.zip` (сам скачает ffmpeg в `vendor\`).

```
gorilla/
  ui.py          интерфейс (PySide6)
  extractor.py   нарезка на фрагменты, промпт, слияние, сложность
  llm.py         Anthropic SDK + OpenAI-совместимые провайдеры
  subtitles.py   srt/vtt/ass, субтитры из видео через ffmpeg
  storage.py     SQLite: отметки и кэш
  config.py      провайдеры, модели, настройки
```

## Лицензия

MIT. В релизный архив вложен [FFmpeg](https://ffmpeg.org) (LGPL, сборка [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds)) — см. `FFMPEG-LICENSE.txt`.
