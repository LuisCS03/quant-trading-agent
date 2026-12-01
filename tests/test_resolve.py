from quant import resolve


def test_underlying_candidates_from_etf_name():
    assert resolve.underlying_candidates("Direxion Daily NFLX Bull 2X Shares") == ["NFLX"]
    assert resolve.underlying_candidates("State Street SPDR S&P 500 ETF Trust") == []
    assert resolve.underlying_candidates("") == []


def _fake_search(table):
    class FakeSearch:
        def __init__(self, query, max_results=8):
            self.quotes = table.get(query, [])

    return FakeSearch


def test_etf_resolves_to_its_underlying_stock_first(monkeypatch):
    table = {
        "NFLX": [
            {"symbol": "NFLX", "quoteType": "EQUITY", "longname": "Netflix, Inc."},
            {"symbol": "NFXL", "quoteType": "ETF"},
        ],
        "NFXL": [{"symbol": "NFXL", "quoteType": "ETF"}],
    }
    monkeypatch.setattr(resolve.yf, "Search", _fake_search(table))
    out = resolve.suggest_stocks("NFXL", {"longName": "Direxion Daily NFLX Bull 2X Shares"})
    assert [(m.symbol, m.reason) for m in out] == [("NFLX", "etf")]


def test_company_name_finds_only_equities(monkeypatch):
    table = {
        "NETFLIX": [
            {"symbol": "NFLX", "quoteType": "EQUITY", "shortname": "Netflix, Inc."},
            {"symbol": "NFXL", "quoteType": "ETF"},
        ]
    }
    monkeypatch.setattr(resolve.yf, "Search", _fake_search(table))
    out = resolve.suggest_stocks("NETFLIX")
    assert [(m.symbol, m.reason) for m in out] == [("NFLX", "name")]


def test_search_failure_returns_nothing(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("sin red")

    monkeypatch.setattr(resolve.yf, "Search", boom)
    assert resolve.suggest_stocks("NFXL", {"longName": "Direxion Daily NFLX Bull 2X Shares"}) == []
