import os
from dotenv import load_dotenv
load_dotenv()

def database_url():
    url = os.getenv("DATABASE_URL", "sqlite:///mercadez_demo.db")
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql+psycopg2://"):
        return url.replace("postgresql+psycopg2://", "postgresql+psycopg://", 1)
    return url
