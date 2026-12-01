from connectors.base import Connector, InvalidSource
class ShibataConnector(Connector):
    def fetch(self, store, category, cursor):
        raise InvalidSource("Conector pendente de fonte autorizada e contrato validado")
