"""Бот превращает голосовые и кружки в текст.
Нужен только Python 3 и два ключа: токен бота и бесплатный ключ Groq (console.groq.com).
"""
import json
import os
import time
import urllib.error
import urllib.request
import uuid

TOKEN = ""
GROQ_KEY = ""
MAX_SIZE = 20 * 1024 * 1024  # больше 20 МБ бот скачать из Telegram не может
TYPES = {"voice": "audio.ogg", "video_note": "video.mp4"}


def request(url, body, headers):
    req = urllib.request.Request(url, body, {"User-Agent": "voice-bot/1.0", **headers})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


def api(method, **params):
    answer = request(f"https://api.telegram.org/bot{TOKEN}/{method}",
                     json.dumps(params).encode(), {"Content-Type": "application/json"})
    return json.loads(answer)["result"]


def download(file_id):
    path = api("getFile", file_id=file_id)["file_path"]
    return request(f"https://api.telegram.org/file/bot{TOKEN}/{path}", None, {})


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
    answer = request("https://api.groq.com/openai/v1/audio/transcriptions", body, {
        "Authorization": f"Bearer {GROQ_KEY}",
        "Content-Type": f"multipart/form-data; boundary={boundary}",
    })
    return json.loads(answer)["text"].strip()


def reply(m, text):
    api("sendMessage", chat_id=m["chat"]["id"], text=text,
        reply_parameters={"message_id": m["message_id"]})


def handle(update):
    m = update.get("message")
    if not m:
        return
    kind = next((k for k in TYPES if k in m), None)
    if not kind:
        reply(m, "Пришли голосовое или кружок, и я напишу текст.")
        return
    if m[kind].get("file_size", 0) > MAX_SIZE:
        reply(m, "Файл слишком большой (максимум 20 МБ).")
        return
    try:
        text = transcribe(download(m[kind]["file_id"]), TYPES[kind])
    except urllib.error.HTTPError as e:
        print("Ошибка:", e.code, e.read()[:300])
        if e.code == 429:
            reply(m, "Бесплатный лимит пока исчерпан, попробуй позже.")
        else:
            reply(m, f"Не получилось распознать (ошибка {e.code}).")
        return
    except Exception as e:
        print("Ошибка:", type(e).__name__)
        reply(m, "Не получилось распознать, попробуй ещё раз.")
        return
    text = text or "Не услышал слов."
    for i in range(0, len(text), 4000):  # длинный текст делим на части
        reply(m, text[i:i + 4000])


def setup():
    """Берёт ключи из переменных или спрашивает один раз."""
    global TOKEN, GROQ_KEY
    TOKEN = os.getenv("BOT_TOKEN", "").strip()
    GROQ_KEY = os.getenv("GROQ_KEY", "").strip()
    if TOKEN and GROQ_KEY:
        return
    try:
        with open("voice_settings.json") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        cfg = {"token": input("Токен бота: ").strip(),
               "groq": input("Ключ Groq: ").strip()}
        with open("voice_settings.json", "w") as f:
            json.dump(cfg, f)
    TOKEN, GROQ_KEY = cfg["token"], cfg["groq"]


def main():
    setup()
    offset = 0
    print("Бот запущен", flush=True)
    while True:
        try:
            updates = api("getUpdates", offset=offset, timeout=50,
                          allowed_updates=["message"])
            for u in updates:
                offset = u["update_id"] + 1
                try:
                    handle(u)
                except Exception as e:
                    print("Ошибка:", type(e).__name__)
        except Exception as e:
            print("Нет связи:", type(e).__name__)
            time.sleep(5)


if __name__ == "__main__":
    main()
