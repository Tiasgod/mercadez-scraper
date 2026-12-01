"""Adapter for a future explicitly authorized feed; not a claimed Nagumo endpoint."""
import os
import time
import math
import httpx
from connectors.base import Connector, AccessDenied, TemporaryFailure, InvalidSource
from models.execution import Page
from models.product import Product
class NagumoAPI(Connector):
    def __init__(self):
        self.url = os.getenv("FEED_URL", "")
        if os.getenv("SOURCE_APPROVED", "").lower() != "true" or not self.url.startswith("https://"):
            raise InvalidSource("Configure uma fonte HTTPS autorizada antes de executar")
        token = os.getenv("FEED_TOKEN", "")
        self.interval = float(os.getenv("FEED_INTERVAL_SECONDS", "3"))
        if not math.isfinite(self.interval) or self.interval < 3: raise InvalidSource("Intervalo invalido")
        self.last_request = 0.0
        self.client = httpx.Client(timeout=30, follow_redirects=False, headers={"Authorization": f"Bearer {token}"} if token else {})
    def fetch(self, store, category, cursor):
        if not store.verified: raise InvalidSource("Filial nao validada")
        time.sleep(max(0, self.interval-(time.monotonic()-self.last_request)))
        self.last_request = time.monotonic()
        try:
            response = self.client.get(self.url, params={"store":store.code,"category":category,"cursor":cursor or ""})
        except httpx.RequestError as exc:
            raise TemporaryFailure("Falha de transporte") from exc
        if response.status_code in (401,403,429):
            raise AccessDenied(f"HTTP {response.status_code}; fonte suspensa; Retry-After={response.headers.get('Retry-After','nao informado')}")
        if response.status_code in (500,502,503,504): raise TemporaryFailure(f"HTTP {response.status_code}")
        if response.status_code != 200: raise InvalidSource(f"HTTP {response.status_code}")
        try:
            data = response.json()
            if str(data['store_code']) != store.code: raise InvalidSource("Filial divergente")
            if 'category' in data and data['category'] != category: raise InvalidSource('Categoria divergente')
            if 'next_cursor' not in data: raise InvalidSource("Paginacao ausente")
            nxt = data['next_cursor']
            if nxt is not None and not isinstance(nxt,str): raise InvalidSource("Cursor invalido")
            return Page(store.code,[Product.model_validate(p) for p in data['products']],nxt, 'feed.store_code=' + store.code)
        except (ValueError, KeyError, TypeError) as exc: raise InvalidSource("Contrato do feed invalido") from exc
