"""Telegram: подписки, меню, избранное и уведомления о новых входах."""
import json
import os
import time
import threading
from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yaml
from dotenv import load_dotenv

LEVELS = ["—", "Базовый", "Хороший", "Отличный", "Топовый"]
BADGES = {"Хороший": "🟢", "Отличный": "🔵", "Топовый": "🏆", "Базовый": "⚪"}
SUBS = Path(".telegram_subscribers.json")
WATCH = Path(".telegram_watchlist.json")
STATE = Path(".telegram_state.json")
ALL, ENTRIES, NEAR = "📊 Все сигналы", "🎯 Входы сейчас", "👀 Ближе к входу"
FAVORITES, HELP, STOP = "⭐ Избранное", "ℹ️ Помощь", "🔕 Отписаться"


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def write_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def credentials():
    load_dotenv(Path(__file__).with_name(".env"))
    token = os.getenv("TG_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Укажите TG_TOKEN в файле .env")
    return token


def subscribers():
    if SUBS.exists():
        return {str(x) for x in read_json(SUBS, [])}
    owner = os.getenv("TG_CHAT", "").strip()
    return {owner} if owner else set()


def keyboard():
    return {"keyboard": [[{"text": ALL}, {"text": ENTRIES}],
                         [{"text": NEAR}, {"text": FAVORITES}],
                         [{"text": HELP}, {"text": STOP}]],
            "resize_keyboard": True, "is_persistent": True}


def send(token, chat, message, markup=None):
    body = {"chat_id": chat, "text": message, "parse_mode": "HTML"}
    if markup is not None:
        body["reply_markup"] = markup
    try:
        response = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                                 json=body, timeout=25)
        if not response.ok or not response.json().get("ok"):
            raise RuntimeError(f"Telegram: HTTP {response.status_code}")
    except requests.RequestException:
        raise RuntimeError("Нет связи с Telegram") from None


def minimum_level():
    value = os.getenv("TG_MIN_LEVEL", "Хороший").strip()
    return value if value in LEVELS[1:] else "Хороший"


def qualified(table):
    levels = LEVELS[LEVELS.index(minimum_level()):]
    return table[table["уровень"].isin(levels)]


def is_entry(row):
    return str(row.get("сигнал", "")).startswith(("купить ", "продать "))


def number(value, digits=2):
    try:
        return f"{float(value):+.{digits}f}" if pd.notna(value) else "—"
    except (ValueError, TypeError):
        return "—"


def pair_key(row):
    return f"{row['a']}/{row['b']}"


def card(row, z_in):
    level = str(row.get("уровень", "—"))
    z = row.get("z_now")
    signal = str(row.get("сигнал", "нет"))
    lines = [f"{BADGES.get(level, '⚪')} <b>{escape(pair_key(row))}</b> · {escape(level)}",
             f"📈 Z-score: <b>{number(z)}</b>"]
    spread, mean = row.get("spread_now"), row.get("spread_mean")
    if pd.notna(spread):
        lines.append(f"📐 Спред (лог.): <b>{number(spread, 6)}</b>")
    if pd.notna(mean):
        lines.append(f"〰️ Средний спред: {number(mean, 6)}")
    if pd.notna(row.get("price_date")):
        lines.append(f"🗓 Свеча: {escape(str(row['price_date']))}")
    if pd.notna(row.get("quote_mode")):
        lines.append(f"📡 Источник цены: {escape(str(row['quote_mode']))}")
    if pd.notna(row.get("quote_a")) and pd.notna(row.get("quote_b")):
        lines.append(f"💰 {escape(str(row['a']))} {float(row['quote_a']):g} ₽ · "
                     f"{escape(str(row['b']))} {float(row['quote_b']):g} ₽")
        lines.append(f"🕒 Время данных МСК {escape(str(row['quote_time_a']))} / "
                     f"{escape(str(row['quote_time_b']))}")
    if is_entry(row):
        lines.append(f"🎯 <b>Точка входа</b>\n↳ {escape(signal)}")
    elif signal == "за стопом":
        lines.append("🛑 За стоповым порогом. Новый вход не отмечен.")
    elif pd.notna(z):
        lines.append(f"⏳ До входа: <b>{max(0, z_in - abs(float(z))):.2f}</b> по |Z|")
    else:
        lines.append("⏳ Значение Z пока недоступно.")
    return "\n".join(lines)


def detail_card(row, z_in):
    lines = [card(row, z_in), "🔎 <b>Статистика пары</b>"]
    for label, field, digits in [
        ("Полураспад, дней", "half_life", 1),
        ("Сделок на тесте", "n_trades", 0),
        ("Средний результат, б.п.", "avg_net_bp", 1),
    ]:
        value = row.get(field)
        if pd.notna(value):
            lines.append(f"• {label}: {number(value, digits).lstrip('+')}")
    reason = row.get("почему_не_выше")
    if pd.notna(reason) and reason:
        lines.append(f"📌 Следующее условие: {escape(str(reason))}")
    return "\n".join(lines)


def overview(table, cfg, mode, watched=()):
    rows = qualified(table)
    if mode == ENTRIES:
        rows = rows[rows.apply(is_entry, axis=1)] if not rows.empty else rows
        title = "🎯 <b>Входы сейчас</b>"
    elif mode == NEAR:
        rows = rows[~rows.apply(is_entry, axis=1)] if not rows.empty else rows
        rows = rows[rows["сигнал"] == "нет"].copy()
        if not rows.empty:
            rows = rows.assign(distance=(cfg["screener"]["z_in"] - rows["z_now"].abs()).clip(lower=0))
            rows = rows.sort_values("distance").head(10)
        title = "👀 <b>Ближе к входу</b>"
    elif mode == FAVORITES:
        rows = table[[pair_key(r) in watched for _, r in table.iterrows()]]
        title = "⭐ <b>Ваше избранное</b>"
    else:
        title = f"📊 <b>Сигналы от уровня «{escape(minimum_level())}»</b>"
    out = Path(cfg["out_file"])
    if out.exists():
        stamp = datetime.fromtimestamp(out.stat().st_mtime, ZoneInfo("Europe/Moscow"))
        title += f"\n🧮 Расчёт модели: {stamp:%d.%m.%Y %H:%M} МСК"
    if rows.empty:
        hint = " Добавьте пару командой <code>/watch TATN TATNP</code>." if mode == FAVORITES else ""
        return [title + "\n\n🌿 Подходящих пар сейчас нет." + hint]
    cards = [card(r, cfg["screener"]["z_in"]) for _, r in rows.iterrows()]
    chunks, current = [], title
    for item in cards:
        if len(current) + len(item) + 2 > 3500:
            chunks.append(current)
            current = title
        current += "\n\n" + item
    return chunks + [current]


HELP_TEXT = """🤖 <b>Помощь по боту</b>

📊 /signals — пары от заданного уровня
🎯 /entries — пары в зоне входа
👀 /near — десять ближайших к входу
🔎 /pair TATN TATNP — карточка пары
⭐ /watch TATN TATNP — добавить в избранное
➖ /unwatch TATN TATNP — убрать из избранного
📌 /watchlist — показать избранное
🔕 /stop — отключить рассылку
🔔 /start — подписаться снова

Сигналы рассчитываются по дневным данным. Проверяйте условия сделки самостоятельно."""


def run_telegram_bot(config_path, refresh_callback):
    token = credentials()
    cfg = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    base = f"https://api.telegram.org/bot{token}"
    offset, cached, cached_stamp = None, None, None
    live = {"table": None, "stamp": None, "at": 0}
    live_lock = threading.Lock()
    print("Telegram: бот запущен.", flush=True)

    def update_live():
        from live_quotes import apply_quotes, prepare_models
        path = Path(cfg["out_file"])
        model_stamp, models = None, None
        while True:
            try:
                if path.exists():
                    stamp = path.stat().st_mtime_ns
                    if stamp != model_stamp:
                        table = pd.read_csv(path, encoding="utf-8-sig")
                        models = prepare_models(table, cfg)
                        model_stamp = stamp
                    if models is not None and "live_history" in models:
                        fresh = apply_quotes(models, cfg)
                        if not fresh.empty:
                            with live_lock:
                                live.update(table=fresh, stamp=stamp, at=time.monotonic())
                            notify_signals(fresh, cfg)
            except Exception as exc:
                print(f"Текущие котировки недоступны: {type(exc).__name__}", flush=True)
            time.sleep(30)

    threading.Thread(target=update_live, daemon=True).start()

    def snapshot():
        nonlocal cached, cached_stamp
        path = Path(cfg["out_file"])
        if not path.exists():
            raise FileNotFoundError("Расчёт ещё не создан")
        stamp = path.stat().st_mtime_ns
        with live_lock:
            if live["stamp"] == stamp and time.monotonic() - live["at"] < 90:
                return live["table"]
        if cached is None or stamp != cached_stamp:
            cached = pd.read_csv(path, encoding="utf-8-sig")
            cached_stamp = stamp
        return cached

    while True:
        payload = {"timeout": 25, "allowed_updates": ["message"]}
        if offset is not None:
            payload["offset"] = offset
        try:
            response = requests.post(base + "/getUpdates", json=payload, timeout=35)
            if response.status_code in (401, 409):
                raise RuntimeError("Telegram отклонил запрос: проверьте токен и второй запущенный бот")
            response.raise_for_status()
            updates = response.json().get("result", [])
        except requests.RequestException:
            print("Telegram: связь прервалась, повтор через 5 секунд.", flush=True)
            time.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            message = update.get("message", {})
            chat = str(message.get("chat", {}).get("id", ""))
            if not chat:
                continue
            text = str(message.get("text", "")).strip()
            parts = text.split()
            command = parts[0].split("@", 1)[0].lower() if parts else ""
            try:
                if command == "/start":
                    write_json(SUBS, sorted(subscribers() | {chat}))
                    send(token, chat, "🔔 <b>Подписка включена!</b>\nВыберите раздел в меню ниже.", keyboard())
                elif command == "/stop" or text == STOP:
                    write_json(SUBS, sorted(subscribers() - {chat}))
                    send(token, chat, "🔕 <b>Рассылка отключена.</b> Вернуться: /start", {"remove_keyboard": True})
                elif command == "/help" or text == HELP:
                    send(token, chat, HELP_TEXT, keyboard() if chat in subscribers() else None)
                elif chat not in subscribers():
                    send(token, chat, "👋 Для доступа к меню отправьте /start.")
                elif command in ("/watch", "/unwatch"):
                    if len(parts) != 3:
                        send(token, chat, "💡 Укажите два тикера: <code>/watch TATN TATNP</code>", keyboard())
                        continue
                    wanted = {parts[1].upper(), parts[2].upper()}
                    watch = read_json(WATCH, {})
                    items = set(watch.get(chat, []))
                    if command == "/unwatch":
                        match = next((p for p in items if set(p.split("/")) == wanted), None)
                        if match:
                            items.discard(match)
                            watch[chat] = sorted(items)
                            write_json(WATCH, watch)
                            send(token, chat, f"➖ <b>{escape(match)}</b> удалена из избранного.", keyboard())
                        else:
                            send(token, chat, "⭐ Такой пары нет в вашем избранном.", keyboard())
                        continue
                    table = snapshot()
                    match = next((pair_key(r) for _, r in table.iterrows()
                                  if {str(r["a"]), str(r["b"])} == wanted), None)
                    if not match:
                        send(token, chat, "🔎 Такая пара не найдена в текущем расчёте.", keyboard())
                        continue
                    items.add(match)
                    watch[chat] = sorted(items)
                    write_json(WATCH, watch)
                    send(token, chat, f"⭐ <b>{escape(match)}</b> добавлена в избранное.", keyboard())
                elif command == "/pair":
                    if len(parts) != 3:
                        send(token, chat, "💡 Пример: <code>/pair TATN TATNP</code>", keyboard())
                        continue
                    wanted = {parts[1].upper(), parts[2].upper()}
                    row = next((r for _, r in snapshot().iterrows()
                                if {str(r["a"]), str(r["b"])} == wanted), None)
                    send(token, chat, detail_card(row, cfg["screener"]["z_in"]) if row is not None
                         else "🔎 Пара не найдена в текущем расчёте.", keyboard())
                else:
                    mode = {"/signals": ALL, "/entries": ENTRIES, "/near": NEAR,
                            "/watchlist": FAVORITES, ALL: ALL, ENTRIES: ENTRIES,
                            NEAR: NEAR, FAVORITES: FAVORITES}.get(command if command.startswith("/") else text)
                    if mode:
                        table = snapshot()
                        watched = read_json(WATCH, {}).get(chat, [])
                        for chunk in overview(table, cfg, mode, watched):
                            send(token, chat, chunk, keyboard())
                    else:
                        send(token, chat, "👇 Выберите раздел в меню или отправьте /help.", keyboard())
            except Exception as exc:
                print(f"Telegram: обработка сообщения: {type(exc).__name__}", flush=True)
                try:
                    send(token, chat, "⚠️ <b>Не удалось обновить данные.</b> Попробуйте позже; подробности в журнале бота.")
                except RuntimeError:
                    pass


def notify_signals(table, cfg):
    """Рассылает только новые входы; состояние доставки хранится отдельно для каждого чата."""
    token = credentials()
    chats = subscribers()
    previous = read_json(STATE, {})
    # Старый формат: {пара: направление}. Не повторяем уже отправленные входы.
    if previous and all(isinstance(v, str) for v in previous.values()):
        previous = {chat: dict(previous) for chat in chats}
    active = {pair_key(r): r for _, r in qualified(table).iterrows() if is_entry(r)}
    updated = {}
    for chat in chats:
        old = previous.get(chat, {})
        current = {}
        for key, row in active.items():
            direction = str(row["сигнал"]).split(" (на 1 акцию", 1)[0]
            old_direction = str(old.get(key, "")).rsplit("|", 1)[-1].split(" (на 1 акцию", 1)[0]
            if old_direction != direction:
                try:
                    send(token, chat, "🔔 <b>Новый сигнал на вход</b>\n\n" +
                         card(row, cfg["screener"]["z_in"]))
                except RuntimeError:
                    print("Telegram: доставка одному из подписчиков не удалась.", flush=True)
                    continue
            current[key] = direction
        updated[chat] = current
    write_json(STATE, updated)
