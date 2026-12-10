import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient
from pymongo.errors import PyMongoError

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

logger = logging.getLogger(__name__)

mongo_uri = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
database_name = os.getenv("MONGODB_DATABASE", "terravyn")

client = MongoClient(mongo_uri)
db = client[database_name]


def ensure_indexes() -> None:
    try:
        db["users"].create_index("email", unique=True)
        db["sessions"].create_index([("user_id", 1), ("created_at", -1)])
    except PyMongoError as error:
        logger.warning("Could not ensure MongoDB indexes on startup: %s", error)
