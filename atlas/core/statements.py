"""Statement layouts shared by the UI and the exports: (item key, label, style)."""

from __future__ import annotations

INCOME = [("revenue", "Revenue", "total"), ("cost_of_revenue", "Cost of revenue", "sub"), ("gross_profit", "Gross profit", ""),
          ("rnd", "Research & development", "sub"), ("sga", "SG&A", "sub"), ("operating_income", "Operating income (EBIT)", "total"),
          ("d_and_a", "Depreciation & amortisation", "sub"), ("ebitda", "EBITDA", ""),
          ("interest_expense", "Interest expense", "sub"), ("pretax_income", "Pre-tax income", ""),
          ("income_tax", "Income tax", "sub"), ("net_income", "Net income", "total"),
          ("eps_basic", "EPS — basic (USD)", "sub"), ("eps_diluted", "EPS — diluted (USD)", "sub"),
          ("diluted_shares", "Diluted shares (m)", "sub"), ("dividends_per_share", "Dividends / share (USD)", "sub")]
BALANCE = [("cash", "Cash & equivalents", ""), ("st_investments", "Short-term investments", "sub"),
           ("receivables", "Accounts receivable", "sub"), ("inventory", "Inventory", "sub"),
           ("current_assets", "Total current assets", "total"), ("ppe", "PP&E, net", "sub"), ("goodwill", "Goodwill", "sub"),
           ("total_assets", "Total assets", "total"), ("payables", "Accounts payable", "sub"),
           ("current_liabilities", "Total current liabilities", "total"), ("debt_current", "Debt — current", "sub"),
           ("ltd_current", "Current portion of LTD", "sub"), ("st_borrowings", "Short-term borrowings", "sub"),
           ("ltd_noncurrent", "Long-term debt (non-current)", "sub"), ("ltd_total", "Long-term debt (incl. current)", "sub"),
           ("conv_current", "Convertible notes — current", "sub"), ("conv_noncurrent", "Convertible notes — non-current", "sub"),
           ("total_debt", "Total debt", ""), ("net_debt", "Net debt", ""),
           ("total_liabilities", "Total liabilities", "total"), ("minority_interest", "Non-controlling interest", "sub"),
           ("equity", "Shareholders' equity", "total")]
CASHFLOW = [("net_income", "Net income", ""), ("d_and_a", "Depreciation & amortisation", "sub"),
            ("sbc", "Share-based compensation", "sub"), ("ocf", "Cash from operations", "total"),
            ("capex", "Capital expenditure (outflow)", "sub"), ("fcf", "Free cash flow", "total"),
            ("acquisitions", "Acquisitions (outflow)", "sub"), ("dividends_paid", "Dividends paid (outflow)", "sub"),
            ("buybacks", "Share repurchases (outflow)", "sub")]
