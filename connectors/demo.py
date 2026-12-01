from connectors.base import Connector
from models.execution import Page
from models.product import Product
class DemoConnector(Connector):
    def fetch(self, store, category, cursor):
        return Page(store.code, [Product(sku=f"{category}-001", name="Produto ficticio", price="12.90", available=True)], None)
