"""Бот превращает голосовые и кружки в текст. Нужен только Python 3.

Переменные окружения: BOT_TOKEN (от @BotFather) и GROQ_KEY (console.groq.com).
"""
import html
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

TOKEN = ""
GROQ_KEY = ""
MAX_SIZE = 20 * 1024 * 1024  # больше 20 МБ бот скачать из Telegram не может
TYPES = {  # тип сообщения -> (имя файла для Groq, подпись в ответе)
    "voice": ("audio.ogg", "🎙 Голосовое"),
    "video_note": ("video.mp4", "🎥 Кружок"),
    "audio": ("audio.mp3", "🎵 Аудио"),
}
WELCOME = (
    "✨ <b>Голос в текст</b>\n\n"
    "Пришли или перешли мне:\n"
    "🎙 голосовое\n"
    "🎥 кружок\n"
    "🎵 аудиофайл\n\n"
    "Я напишу, что в нём сказано.\n\n"
    "<i>Запись отправляется на распознавание в сервис Groq.</i>"
)


class Fail(Exception):
    """Ошибка сервиса с кодом и пояснением."""

    def __init__(self, service, code, detail):
        super().__init__(f"{service}: ошибка {code}: {detail}")
        self.service, self.code = service, code


def request(service, url, body=None, headers=None):
    req = urllib.request.Request(url, body, {"User-Agent": "voice-bot/2.0", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        raise Fail(service, e.code, e.read().decode(errors="replace")[:300]) from None


def api(method, **params):
    answer = request("Telegram", f"https://api.telegram.org/bot{TOKEN}/{method}",
                     json.dumps(params).encode(), {"Content-Type": "application/json"})
    return json.loads(answer)["result"]


def download(file_id):
    path = api("getFile", file_id=file_id)["file_path"]
    return request("Telegram", f"https://api.telegram.org/file/bot{TOKEN}/{path}")


def transcribe(data, filename):
    """Отправляет файл в Groq (модель Whisper) и возвращает текст."""
    boundary = uuid.uuid4().hex
    body = b""
    for name, value in (("model", "whisper-large-v3"), ("response_format", "json")):
        body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                 f'name="{name}"\r\n\r\n{value}\r\n').encode()
    body += (f"--{boundary}\r\nContent-Disposition: form-data; "
             f'name="file"; filename="{filename}"\r\n'
             "Content-Type: application/octet-stream\r\n\r\n").encode()
    body += data + f"\r\n--{boundary}--\r\n".encode()
    answer = request("Groq", "https://api.groq.com/openai/v1/audio/transcriptions", body, {
        "Authorization": f"Bearer {GROQ_KEY}",
        "Content-Type": f"multipart/form-data; boundary={boundary}",
    })
    return json.loads(answer)["text"].strip()


def send(chat, text, reply_to=None):
    extra = {"reply_parameters": {"message_id": reply_to}} if reply_to else {}
    return api("sendMessage", chat_id=chat, text=text, parse_mode="HTML", **extra)


def split(text, size=3500):
    """Делит длинный текст по пробелам, не разрывая слова."""
    parts = []
    while len(text) > size:
        cut = text.rfind(" ", 0, size)
        cut = cut if cut > 0 else size
        parts.append(text[:cut])
        text = text[cut:].lstrip()
    return parts + [text]


def explain(error):
    """Понятная причина для пользователя."""
    code = getattr(error, "code", None)
    if getattr(error, "service", "") == "Groq":
        if code == 401:
            return "Ключ Groq неверный. Проверь переменную GROQ_KEY."
        if code == 403:
            return "Groq не пускает с этого сервера (ошибка 403)."
        if code == 429:
            return "Бесплатный лимит исчерпан, попробуй позже."
    return "Не получилось распознать, попробуй ещё раз."


def handle(update):
    m = update.get("message")
    if not m:
        return
    chat, msg_id = m["chat"]["id"], m["message_id"]
    kind = next((k for k in TYPES if k in m), None)
    if not kind:
        send(chat, WELCOME)
        return
    item = m[kind]
    if item.get("file_size", 0) > MAX_SIZE:
        send(chat, "⚠️ Файл слишком большой (максимум 20 МБ).", msg_id)
        return

    wait = send(chat, "⏳ <i>Слушаю...</i>", msg_id)["message_id"]
    filename, title = TYPES[kind]
    try:
        text = transcribe(download(item["file_id"]), filename) or "Слов не слышно."
    except Exception as e:
        print("Ошибка:", e, flush=True)
        api("editMessageText", chat_id=chat, message_id=wait, text="⚠️ " + explain(e))
        return

    seconds = item.get("duration", 0)
    header = f"<b>{title}</b> · {seconds // 60}:{seconds % 60:02d}"
    first, *rest = split(text)
    api("editMessageText", chat_id=chat, message_id=wait, parse_mode="HTML",
        text=f"{header}\n\n<blockquote expandable>{html.escape(first)}</blockquote>")
    for part in rest:
        send(chat, f"<blockquote expandable>{html.escape(part)}</blockquote>")


def read_key(*names):
    """Берёт переменную и убирает случайные пробелы и кавычки."""
    for name in names:
        value = os.getenv(name, "").strip().strip("\"'").strip()
        if value:
            return value
    return ""


def setup():
    global TOKEN, GROQ_KEY
    TOKEN = read_key("BOT_TOKEN", "TELEGRAM_BOT_TOKEN", "TOKEN")
    GROQ_KEY = read_key("GROQ_KEY", "GROQ_API_KEY")
    if sys.stdin and sys.stdin.isatty():  # запуск вручную: можно спросить
        TOKEN = TOKEN or input("Токен бота: ").strip()
        GROQ_KEY = GROQ_KEY or input("Ключ Groq: ").strip()
    missing = [n for n, v in (("BOT_TOKEN", TOKEN), ("GROQ_KEY", GROQ_KEY)) if not v]
    if missing:
        raise SystemExit("НЕТ ПЕРЕМЕННЫХ: " + ", ".join(missing) + ". Добавь их в настройках хостинга.")


def check():
    """Проверяет ключи при запуске и пишет в лог, что не так."""
    try:
        me = api("getMe")
        api("deleteWebhook")  # иначе getUpdates выдаст ошибку 409
        print(f"Telegram: OK (@{me['username']})", flush=True)
    except Exception as e:
        print("Telegram: проверь BOT_TOKEN.", e, flush=True)
    try:
        request("Groq", "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {GROQ_KEY}"})
        print("Groq: OK", flush=True)
    except Exception as e:
        print("Groq:", e, flush=True)


def main():
    setup()
    check()
    offset = 0
    print("Бот запущен, версия 2", flush=True)
    while True:
        try:
            updates = api("getUpdates", offset=offset, timeout=50,
                          allowed_updates=["message"])
            for u in updates:
                offset = u["update_id"] + 1
                try:
                    handle(u)
                except Exception as e:
                    print("Ошибка:", e, flush=True)
        except Exception as e:
            print("Нет связи:", e, flush=True)
            time.sleep(5)


if __name__ == "__main__":
    main()
