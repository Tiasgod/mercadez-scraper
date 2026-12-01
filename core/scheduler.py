from datetime import datetime
from zoneinfo import ZoneInfo

def daily_cycle(): return datetime.now(ZoneInfo('America/Sao_Paulo')).date().isoformat()
