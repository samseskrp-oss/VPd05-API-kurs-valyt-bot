import os
import re
from dataclasses import dataclass, field
from typing import Optional

import telebot
from telebot import types

from country_currency import resolve_country_to_currency
from current_api import ExchangeAPIError, ExchangeRateClient
from storage import Storage, Trip


def load_dotenv(path: str = ".env") -> None:
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("'").strip('"'))



@dataclass
class CreationState:
    step: str
    from_country: str = ""
    to_country: str = ""
    from_currency: str = ""
    to_currency: str = ""
    api_rate: float = 0.0
    selected_rate: float = 0.0
    initial_api_converted: float = 0.0


@dataclass
class RateEditState:
    trip_id: int


@dataclass
class AppState:
    creating: dict[int, CreationState] = field(default_factory=dict)
    editing_rate: dict[int, RateEditState] = field(default_factory=dict)


def parse_number(raw: str) -> Optional[float]:
    cleaned = raw.strip().replace(",", ".").replace(" ", "")
    if not re.fullmatch(r"\d+(\.\d+)?", cleaned):
        return None
    value = float(cleaned)
    return value if value > 0 else None


def format_amount(value: float) -> str:
    return f"{value:,.2f}".replace(",", " ")


def resolve_currency_candidates(country_or_currency: str) -> list[str]:
    resolved = resolve_country_to_currency(country_or_currency)
    return [resolved] if resolved else []


def main_menu_markup() -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(
        types.InlineKeyboardButton("Создать новое путешествие", callback_data="menu:newtrip"),
        types.InlineKeyboardButton("Мои путешествия", callback_data="menu:trips"),
        types.InlineKeyboardButton("Баланс", callback_data="menu:balance"),
        types.InlineKeyboardButton("История расходов", callback_data="menu:history"),
        types.InlineKeyboardButton("Изменить курс", callback_data="menu:setrate"),
    )
    return kb


def trips_markup(trips: list[Trip]) -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=1)
    for trip in trips:
        label = f"{trip.title} {'(активно)' if trip.is_active else ''}".strip()
        kb.add(types.InlineKeyboardButton(label, callback_data=f"trip:switch:{trip.id}"))
    kb.add(types.InlineKeyboardButton("⬅️ Главное меню", callback_data="menu:root"))
    return kb


def rate_confirm_markup() -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("✅ Подходит", callback_data="create:rate_yes"),
        types.InlineKeyboardButton("❌ Нет", callback_data="create:rate_no"),
    )
    return kb


def expense_confirm_markup(pending_id: int) -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup()
    kb.add(
        types.InlineKeyboardButton("✅ Да", callback_data=f"expense:yes:{pending_id}"),
        types.InlineKeyboardButton("❌ Нет", callback_data=f"expense:no:{pending_id}"),
    )
    return kb


load_dotenv()
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("TELEGRAM_TOKEN", "")
ACCESS_KEY = os.getenv("ACCESS_KEY") or os.getenv("EXCHANGE_API_KEY", "")

if not BOT_TOKEN or not ACCESS_KEY:
    raise RuntimeError(
        "Нужны переменные TELEGRAM_BOT_TOKEN и ACCESS_KEY в .env или окружении."
    )

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
storage = Storage("bot.db")
api = ExchangeRateClient(ACCESS_KEY)
app_state = AppState()


def show_main_menu(chat_id: int, text: str = "Выберите действие:") -> None:
    bot.send_message(chat_id, text, reply_markup=main_menu_markup())


def ensure_active_trip_message(chat_id: int, user_id: int) -> Optional[Trip]:
    trip = storage.get_active_trip(user_id)
    if not trip:
        bot.send_message(
            chat_id,
            "Пока нет активного путешествия. Создадим новое?",
            reply_markup=main_menu_markup(),
        )
        return None
    return trip


def start_trip_creation(chat_id: int, user_id: int) -> None:
    app_state.creating[user_id] = CreationState(step="await_from_country")
    bot.send_message(
        chat_id,
        "Введите страну отправления (или сразу код валюты, например RUB):",
    )


def show_balance(chat_id: int, user_id: int) -> None:
    trip = ensure_active_trip_message(chat_id, user_id)
    if not trip:
        return
    text = (
        f"<b>{trip.title}</b>\n"
        f"Курс: 1 {trip.from_currency} = {format_amount(trip.rate_home_to_dest)} {trip.to_currency}\n"
        f"Остаток: {format_amount(trip.balance_dest)} {trip.to_currency} = "
        f"{format_amount(trip.balance_home)} {trip.from_currency}"
    )
    bot.send_message(chat_id, text)


def show_history(chat_id: int, user_id: int) -> None:
    trip = ensure_active_trip_message(chat_id, user_id)
    if not trip:
        return
    expenses = storage.get_expenses(trip.id, limit=15)
    if not expenses:
        bot.send_message(chat_id, f"По путешествию «{trip.title}» пока нет расходов.")
        return
    lines = [f"<b>История расходов: {trip.title}</b>"]
    total_dest = 0.0
    total_home = 0.0
    for e in expenses:
        total_dest += float(e["amount_dest"])
        total_home += float(e["amount_home"])
        lines.append(
            f"• {e['created_at']}: {format_amount(float(e['amount_dest']))} {trip.to_currency} "
            f"= {format_amount(float(e['amount_home']))} {trip.from_currency}"
        )
    lines.append(
        f"\nИтого (последние {len(expenses)}): {format_amount(total_dest)} {trip.to_currency} "
        f"= {format_amount(total_home)} {trip.from_currency}"
    )
    bot.send_message(chat_id, "\n".join(lines))


@bot.message_handler(commands=["start"])
def cmd_start(message: types.Message) -> None:
    storage.ensure_user(message.from_user.id)
    show_main_menu(
        message.chat.id,
        "Привет! Я мини-кошелёк путешественника.\nВсё управление доступно кнопками:",
    )


@bot.message_handler(commands=["newtrip"])
def cmd_newtrip(message: types.Message) -> None:
    start_trip_creation(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["switch"])
def cmd_switch(message: types.Message) -> None:
    trips = storage.get_trips(message.from_user.id)
    if not trips:
        show_main_menu(message.chat.id, "Путешествий пока нет. Создать первое?")
        return
    bot.send_message(
        message.chat.id,
        "Выберите активное путешествие:",
        reply_markup=trips_markup(trips),
    )


@bot.message_handler(commands=["balance"])
def cmd_balance(message: types.Message) -> None:
    show_balance(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["history"])
def cmd_history(message: types.Message) -> None:
    show_history(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["setrate"])
def cmd_setrate(message: types.Message) -> None:
    trip = ensure_active_trip_message(message.chat.id, message.from_user.id)
    if not trip:
        return
    app_state.editing_rate[message.from_user.id] = RateEditState(trip_id=trip.id)
    bot.send_message(
        message.chat.id,
        f"Текущий курс: 1 {trip.from_currency} = {format_amount(trip.rate_home_to_dest)} {trip.to_currency}\n"
        f"Введите новый курс (сколько {trip.to_currency} за 1 {trip.from_currency}):",
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("menu:"))
def on_menu(call: types.CallbackQuery) -> None:
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    action = call.data.split(":", 1)[1]
    bot.answer_callback_query(call.id)

    if action == "root":
        show_main_menu(chat_id)
    elif action == "newtrip":
        start_trip_creation(chat_id, user_id)
    elif action == "trips":
        trips = storage.get_trips(user_id)
        if not trips:
            show_main_menu(chat_id, "Путешествий пока нет. Создать первое?")
            return
        bot.send_message(chat_id, "Выберите активное путешествие:", reply_markup=trips_markup(trips))
    elif action == "balance":
        show_balance(chat_id, user_id)
    elif action == "history":
        show_history(chat_id, user_id)
    elif action == "setrate":
        trip = ensure_active_trip_message(chat_id, user_id)
        if trip:
            app_state.editing_rate[user_id] = RateEditState(trip_id=trip.id)
            bot.send_message(
                chat_id,
                f"Введите новый курс (1 {trip.from_currency} = ? {trip.to_currency}):",
            )


@bot.callback_query_handler(func=lambda call: call.data.startswith("trip:switch:"))
def on_switch_trip(call: types.CallbackQuery) -> None:
    bot.answer_callback_query(call.id)
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    trip_id = int(call.data.split(":")[2])
    if storage.switch_trip(user_id, trip_id):
        trip = storage.get_trip_by_id(user_id, trip_id)
        bot.send_message(chat_id, f"Активировано путешествие «{trip.title}».")
        show_balance(chat_id, user_id)
    else:
        bot.send_message(chat_id, "Не удалось переключить путешествие.")


@bot.callback_query_handler(func=lambda call: call.data.startswith("create:"))
def on_create_callbacks(call: types.CallbackQuery) -> None:
    bot.answer_callback_query(call.id)
    chat_id = call.message.chat.id
    user_id = call.from_user.id
    state = app_state.creating.get(user_id)
    if not state:
        bot.send_message(chat_id, "Сценарий создания не найден. Нажмите «Создать новое путешествие».")
        return

    action = call.data.split(":", 1)[1]
    if action == "rate_yes":
        state.selected_rate = state.api_rate
        state.step = "await_initial_amount"
        bot.send_message(
            chat_id,
            f"Отлично. Введите стартовую сумму в {state.from_currency}:",
        )
    elif action == "rate_no":
        state.step = "await_manual_rate"
        bot.send_message(
            chat_id,
            f"Введите ваш курс (сколько {state.to_currency} за 1 {state.from_currency}):",
        )


@bot.callback_query_handler(func=lambda call: call.data.startswith("expense:"))
def on_expense_confirm(call: types.CallbackQuery) -> None:
    bot.answer_callback_query(call.id)
    user_id = call.from_user.id
    chat_id = call.message.chat.id
    _, action, pending_id_raw = call.data.split(":")
    pending_id = int(pending_id_raw)
    pending = storage.get_pending_conversion(pending_id, user_id)
    if not pending:
        bot.send_message(chat_id, "Эта операция уже обработана или устарела.")
        return

    trip = storage.get_trip_by_id(user_id, int(pending["trip_id"]))
    if not trip:
        storage.mark_pending_handled(pending_id)
        bot.send_message(chat_id, "Путешествие не найдено.")
        return

    amount_dest = float(pending["amount_dest"])
    amount_home = float(pending["amount_home"])
    storage.mark_pending_handled(pending_id)

    if action == "yes":
        storage.apply_expense(trip.id, amount_dest, amount_home)
        updated = storage.get_trip_by_id(user_id, trip.id)
        bot.send_message(
            chat_id,
            "Расход учтён.\n"
            f"Остаток: {format_amount(updated.balance_dest)} {updated.to_currency} = "
            f"{format_amount(updated.balance_home)} {updated.from_currency}",
        )
    else:
        bot.send_message(chat_id, "Понял, расход не записан.")


@bot.message_handler(func=lambda m: True, content_types=["text"])
def on_text(message: types.Message) -> None:
    chat_id = message.chat.id
    user_id = message.from_user.id
    text = (message.text or "").strip()

    if user_id in app_state.editing_rate:
        parsed = parse_number(text)
        if not parsed:
            bot.send_message(chat_id, "Нужно положительное число, например 7.35")
            return
        edit = app_state.editing_rate.pop(user_id)
        if storage.update_rate(user_id, edit.trip_id, parsed):
            trip = storage.get_trip_by_id(user_id, edit.trip_id)
            bot.send_message(
                chat_id,
                f"Курс обновлён: 1 {trip.from_currency} = {format_amount(trip.rate_home_to_dest)} {trip.to_currency}",
            )
        else:
            bot.send_message(chat_id, "Не удалось изменить курс.")
        return

    create_state = app_state.creating.get(user_id)
    if create_state:
        if create_state.step == "await_from_country":
            create_state.from_country = text
            candidates = resolve_currency_candidates(text)
            if not candidates:
                bot.send_message(
                    chat_id,
                    "Не удалось определить валюту этой страны. Введите страну понятнее "
                    "или сразу код валюты (например RUB).",
                )
                return
            create_state.from_currency = candidates[0]
            create_state.step = "await_to_country"
            bot.send_message(
                chat_id,
                "Введите страну назначения (или код валюты, например CNY):",
            )
            return

        if create_state.step == "await_to_country":
            create_state.to_country = text
            candidates = resolve_currency_candidates(text)
            if not candidates:
                bot.send_message(
                    chat_id,
                    "Не смог определить валюту страны назначения. "
                    "Введите страну ещё раз или код валюты из 3 букв.",
                )
                return
            create_state.to_currency = candidates[0]
            try:
                api_rate = api.get_rate(create_state.from_currency, create_state.to_currency)
            except ExchangeAPIError as exc:
                bot.send_message(
                    chat_id,
                    f"Не удалось получить курс через API: {exc}\n"
                    "Проверьте данные и попробуйте снова.",
                )
                return
            create_state.api_rate = api_rate
            create_state.step = "await_rate_confirm"
            bot.send_message(
                chat_id,
                f"Текущий курс: 1 {create_state.from_currency} = {format_amount(api_rate)} {create_state.to_currency}\n"
                "Подходит курс?",
                reply_markup=rate_confirm_markup(),
            )
            return

        if create_state.step == "await_manual_rate":
            manual_rate = parse_number(text)
            if not manual_rate:
                bot.send_message(chat_id, "Введите положительное число, например 11.75")
                return
            create_state.selected_rate = manual_rate
            create_state.step = "await_initial_amount"
            bot.send_message(
                chat_id,
                f"Принято. Введите стартовую сумму в {create_state.from_currency}:",
            )
            return

        if create_state.step == "await_initial_amount":
            initial_home = parse_number(text)
            if not initial_home:
                bot.send_message(chat_id, "Введите положительное число, например 1500")
                return

            try:
                api_converted = api.convert(
                    create_state.from_currency,
                    create_state.to_currency,
                    initial_home,
                )
            except ExchangeAPIError as exc:
                bot.send_message(
                    chat_id,
                    f"Не удалось сконвертировать стартовую сумму через API: {exc}"
                )
                return

            chosen_rate = create_state.selected_rate or create_state.api_rate
            balance_dest = initial_home * chosen_rate
            create_state.initial_api_converted = api_converted
            title = f"{create_state.from_country} → {create_state.to_country}"
            trip_id = storage.create_trip(
                tg_user_id=user_id,
                title=title,
                from_country=create_state.from_country,
                to_country=create_state.to_country,
                from_currency=create_state.from_currency,
                to_currency=create_state.to_currency,
                rate_home_to_dest=chosen_rate,
                balance_home=initial_home,
                balance_dest=balance_dest,
            )
            app_state.creating.pop(user_id, None)
            bot.send_message(
                chat_id,
                f"Путешествие создано: <b>{title}</b>\n"
                f"Старт: {format_amount(initial_home)} {create_state.from_currency}\n"
                f"По API это ≈ {format_amount(api_converted)} {create_state.to_currency}\n"
                f"В кошельке учтено по выбранному курсу: {format_amount(balance_dest)} {create_state.to_currency}\n"
                f"(ID: {trip_id})",
            )
            show_balance(chat_id, user_id)
            return

    amount_dest = parse_number(text)
    if amount_dest is None:
        show_main_menu(
            chat_id,
            "Не понял сообщение. Если это расход, отправьте число. "
            "Или используйте меню ниже.",
        )
        return

    trip = ensure_active_trip_message(chat_id, user_id)
    if not trip:
        return
    amount_home = amount_dest / trip.rate_home_to_dest
    pending_id = storage.add_pending_conversion(user_id, trip.id, amount_dest, amount_home)
    bot.send_message(
        chat_id,
        f"{format_amount(amount_dest)} {trip.to_currency} = {format_amount(amount_home)} {trip.from_currency}\n"
        "Учесть как расход?",
        reply_markup=expense_confirm_markup(pending_id),
    )


if __name__ == "__main__":
    print("Bot is running...")
    bot.infinity_polling(skip_pending=True)
