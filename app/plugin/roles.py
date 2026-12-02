from config import config
from db import DB

admins = DB("admins")


def is_admin(user_id):
    return user_id == config.ADMIN_ID or admins.exist({"user_id": user_id})


def admin_ids():
    return [config.ADMIN_ID, *admins.collection.distinct("user_id")]
