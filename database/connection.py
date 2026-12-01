from sqlalchemy import create_engine
from config import database_url

def connect(): return create_engine(database_url(), pool_pre_ping=True)
