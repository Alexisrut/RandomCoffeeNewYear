import logging
import time
from datetime import datetime, timedelta, timezone
from html import escape

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.errors import PyMongoError
from requests.exceptions import RequestException
from telebot import apihelper, types

from db import DB
from plugin.bot_instance import bot, original_send_message
from plugin.roles import is_admin
from plugin.user import User

jobs = DB("broadcasts").collection
logger = logging.getLogger(__name__)
LEASE_DURATION = timedelta(minutes=2)


def enqueue(admin_id, message_id, text, send_at=None, attendance=False):
    jobs.update_one(
        {"_id": f"{admin_id}:{message_id}"},
        {
            "$setOnInsert": {
                "admin_id": admin_id,
                "text": text,
                "send_at": send_at or datetime.now(timezone.utc),
                "attendance": attendance,
                "sent": 0,
                "failed": 0,
            }
        },
        upsert=True,
    )


@bot.callback_query_handler(func=lambda call: call.data == "confirm_appearance")
def confirm_appearance(call):
    if not call.message or call.message.chat.id != call.from_user.id:
        return
    if is_admin(call.from_user.id):
        bot.answer_callback_query(call.id, "Эта кнопка доступна участникам.")
    elif User.mark_appearance(call.from_user.id):
        bot.answer_callback_query(call.id, "Отметили, что ты пришёл!")
    else:
        bot.answer_callback_query(call.id, "Сначала отправь /start.")


def deliver_due_broadcast():
    now = datetime.now(timezone.utc)
    lease_id = ObjectId()
    job = jobs.find_one_and_update(
        {
            "send_at": {"$lte": now},
            "completed_at": None,
            "$or": [
                {"lease_until": {"$exists": False}},
                {"lease_until": {"$lte": now}},
            ],
        },
        {"$set": {"lease_id": lease_id, "lease_until": now + LEASE_DURATION}},
        sort=[("send_at", 1), ("_id", 1)],
        return_document=ReturnDocument.AFTER,
    )
    if job is None:
        return False

    owned = {"_id": job["_id"], "lease_id": lease_id}
    if "pending" not in job:
        job["pending"] = User.private_chat_ids()
        jobs.update_one(owned, {"$set": {"pending": job["pending"]}})

    markup = None
    if job["attendance"]:
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton("я пришёл", callback_data="confirm_appearance"))
    text = escape(job["text"])
    counts = {"sent": job["sent"], "failed": job["failed"], "skipped": job.get("skipped", 0)}

    for chat_id in job["pending"]:
        outcome = "skipped"
        if not is_admin(chat_id):
            try:
                original_send_message(bot, chat_id, text, reply_markup=markup, timeout=15)
                outcome = "sent"
            except apihelper.ApiTelegramException as error:
                if error.error_code == 429:
                    retry_after = error.result_json.get("parameters", {}).get("retry_after", 1)
                    jobs.update_one(
                        owned,
                        {"$set": {"lease_until": datetime.now(timezone.utc) + timedelta(seconds=retry_after)}},
                    )
                    return True
                outcome = "failed"
            except (apihelper.ApiException, RequestException):
                outcome = "failed"
        counts[outcome] += 1

        result = jobs.update_one(
            owned,
            {
                "$pop": {"pending": -1},
                "$inc": {outcome: 1},
                "$set": {"lease_until": datetime.now(timezone.utc) + LEASE_DURATION},
            },
        )
        if result.matched_count == 0:
            return True
        if outcome != "skipped":
            time.sleep(0.06)

    if jobs.update_one(
        owned,
        {
            "$set": {"completed_at": datetime.now(timezone.utc)},
            "$unset": {"pending": "", "lease_id": "", "lease_until": "", "text": ""},
        },
    ).matched_count:
        bot.send_message(
            job["admin_id"],
            f"Рассылка завершена. Отправлено: {counts['sent']}. Не доставлено: {counts['failed']}.",
        )
    return True


def run_scheduler():
    jobs.create_index([("completed_at", 1), ("send_at", 1), ("_id", 1)])
    while True:
        try:
            if deliver_due_broadcast():
                continue
        except PyMongoError:
            logger.exception("Could not process scheduled messages")
        time.sleep(2)
