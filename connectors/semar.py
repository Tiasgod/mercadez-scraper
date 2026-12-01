from connectors.base import Connector, InvalidSource
class SemarConnector(Connector):
    def fetch(self, store, category, cursor):
        raise InvalidSource("Conector pendente de fonte autorizada e contrato validado")
