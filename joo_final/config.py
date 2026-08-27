import os

class Config:
    SECRET_KEY=os.getenv("QUIZ_SECRET_KEY","development-only-change-me")
    MAX_PLAYERS=int(os.getenv("QUIZ_MAX_PLAYERS","4"))
    TOTAL_ROUNDS=int(os.getenv("QUIZ_TOTAL_ROUNDS","20"))
