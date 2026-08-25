from src.analysis.universe import dynamic_tickers, dynamic_universe_summary


def test_dynamic_tickers_is_deterministic_and_preserves_unique_rows():
    rows = [
        {"ticker": "MSFT", "company_name": "Microsoft", "cik": "1", "exchange": "Nasdaq"},
        {"ticker": "AAPL", "company_name": "Apple", "cik": "2", "exchange": "Nasdaq"},
    ]
    assert dynamic_tickers(rows) == ["MSFT", "AAPL"]


def test_dynamic_universe_summary_counts_exchanges():
    rows = [
        {"ticker": "AAPL", "company_name": "Apple", "cik": "1", "exchange": "Nasdaq"},
        {"ticker": "MSFT", "company_name": "Microsoft", "cik": "2", "exchange": "Nasdaq"},
        {"ticker": "IBM", "company_name": "IBM", "cik": "3", "exchange": "NYSE"},
    ]
    summary = dynamic_universe_summary(rows)
    assert summary["n_tickers"] == 3
    assert summary["exchanges"] == {"NYSE": 1, "Nasdaq": 2}
