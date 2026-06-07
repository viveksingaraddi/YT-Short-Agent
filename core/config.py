import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    YOUTUBE_CLIENT_ID = os.getenv("YOUTUBE_CLIENT_ID")
    YOUTUBE_CLIENT_SECRET = os.getenv("YOUTUBE_CLIENT_SECRET")
    
    DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///data/youtube_factory.db")
    OUTPUT_DIR = os.getenv("OUTPUT_DIR", "output")
    
    EXECUTION_TIME = os.getenv("EXECUTION_TIME", "09:00")
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    
    # Ensure output dir exists
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    os.makedirs("data", exist_ok=True)

config = Config()
