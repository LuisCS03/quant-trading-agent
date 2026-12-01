class DataUnavailableError(Exception):
    """Un dato externo (precios, opciones, tasas...) no está disponible o llegó inválido."""


class NoStatementsError(DataUnavailableError):
    """El símbolo existe pero no publica estados financieros (ETF, índice...) o no se encontró.
    `info` es lo que Yahoo sabe del símbolo (vacío si no lo encontró)."""

    def __init__(self, message: str, info: dict | None = None):
        super().__init__(message)
        self.info = info or {}
