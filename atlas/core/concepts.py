"""XBRL concept map: how ATLAS line items are sourced from US-GAAP tags.

Each line item lists candidate concepts in priority order. For every fiscal period the
highest-priority concept *that the company actually reported for that period* is used,
and the chosen concept is recorded on the resulting fact. This handles taxonomy changes
(e.g. ``SalesRevenueNet`` → ``RevenueFromContractWithCustomerExcludingAssessedTax`` after
ASC 606) without silently mixing definitions: the provenance of each year stays visible.

Only *non-dimensional* (consolidated) facts are available from the companyfacts API,
so segment values can never be mistaken for consolidated totals.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class LineItem:
    key: str
    label: str
    statement: str            # "income" | "balance" | "cashflow" | "per_share"
    period_type: str          # "duration" | "instant"
    concepts: tuple[str, ...] = field(default_factory=tuple)
    unit: str = "USD"
    taxonomy: str = "us-gaap"
    note: str = ""


ITEMS: tuple[LineItem, ...] = (
    # ------------------------------------------------------------------ income
    LineItem("revenue", "Revenue", "income", "duration", (
        "Revenues",
        # Banks, brokers and card issuers: the headline total. Ranked above the ASC 606 tag, which for
        # them covers fee revenue only (SoFi, American Express).
        "RevenuesNetOfInterestExpense",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "SalesRevenueServicesNet",
        "TotalRevenuesAndOtherIncome",
    )),
    LineItem("cost_of_revenue", "Cost of revenue", "income", "duration", (
        "CostOfRevenue",
        "CostOfGoodsAndServicesSold",
        "CostOfGoodsSold",
        "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
        "CostOfServices",
    )),
    LineItem("gross_profit", "Gross profit", "income", "duration", ("GrossProfit",)),
    LineItem("rnd", "Research & development", "income", "duration", (
        "ResearchAndDevelopmentExpense",
        "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
    )),
    LineItem("sga", "SG&A", "income", "duration", (
        "SellingGeneralAndAdministrativeExpense",
        "GeneralAndAdministrativeExpense",
    )),
    LineItem("operating_income", "Operating income (EBIT)", "income", "duration", (
        "OperatingIncomeLoss",
    ), note="Reported operating income; used as EBIT. Excludes non-operating items."),
    LineItem("interest_expense", "Interest expense", "income", "duration", (
        "InterestExpense",
        "InterestExpenseNonoperating",
        "InterestExpenseDebt",
        "InterestAndDebtExpense",
        "InterestExpenseNet",
    )),
    LineItem("pretax_income", "Pre-tax income", "income", "duration", (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    )),
    # Components used only to derive pre-tax income when the consolidated line is not tagged
    # (e.g. Deckers tags domestic and foreign pre-tax income separately). Never used alone.
    LineItem("pretax_domestic", "Pre-tax income — domestic", "income", "duration", (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic",
    )),
    LineItem("pretax_foreign", "Pre-tax income — foreign", "income", "duration", (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesForeign",
    )),
    LineItem("net_interest_nonop", "Net non-operating interest income/(expense)", "income", "duration", (
        "InterestIncomeExpenseNonoperatingNet",
    )),
    LineItem("income_tax", "Income tax expense", "income", "duration", (
        "IncomeTaxExpenseBenefit",
    )),
    LineItem("net_income", "Net income (to common)", "income", "duration", (
        "NetIncomeLoss",
        "NetIncomeLossAvailableToCommonStockholdersBasic",
        "ProfitLoss",
    ), note="Net income attributable to the parent where tagged."),
    LineItem("eps_basic", "EPS — basic", "per_share", "duration", (
        "EarningsPerShareBasic",
    ), unit="USD/shares"),
    LineItem("eps_diluted", "EPS — diluted", "per_share", "duration", (
        "EarningsPerShareDiluted",
        "EarningsPerShareBasicAndDiluted",
    ), unit="USD/shares"),
    LineItem("diluted_shares", "Diluted weighted shares", "per_share", "duration", (
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
    ), unit="shares"),
    LineItem("dividends_per_share", "Dividends declared per share", "per_share", "duration", (
        "CommonStockDividendsPerShareDeclared",
        "CommonStockDividendsPerShareCashPaid",
    ), unit="USD/shares"),
    # ---------------------------------------------------------------- cashflow
    LineItem("d_and_a", "Depreciation & amortisation", "cashflow", "duration", (
        "DepreciationDepletionAndAmortization",
        "DepreciationAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
    )),
    LineItem("depreciation", "Depreciation", "cashflow", "duration", (
        "Depreciation",
        "DepreciationNonproduction",
    )),
    LineItem("amortization", "Amortisation of intangibles", "cashflow", "duration", (
        "AmortizationOfIntangibleAssets",
    )),
    LineItem("sbc", "Share-based compensation", "cashflow", "duration", (
        "ShareBasedCompensation",
        "AllocatedShareBasedCompensationExpense",
    )),
    LineItem("ocf", "Cash from operations", "cashflow", "duration", (
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    )),
    LineItem("capex", "Capital expenditure", "cashflow", "duration", (
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
        "PaymentsForCapitalImprovements",
        "PaymentsToAcquireOtherPropertyPlantAndEquipment",
    ), note="Cash paid for PP&E, shown as a positive outflow."),
    LineItem("acquisitions", "Acquisitions (net of cash)", "cashflow", "duration", (
        "PaymentsToAcquireBusinessesNetOfCashAcquired",
    )),
    LineItem("dividends_paid", "Dividends paid", "cashflow", "duration", (
        "PaymentsOfDividends",
        "PaymentsOfDividendsCommonStock",
    )),
    LineItem("buybacks", "Share repurchases", "cashflow", "duration", (
        "PaymentsForRepurchaseOfCommonStock",
    )),
    # ----------------------------------------------------------------- balance
    LineItem("cash", "Cash & equivalents", "balance", "instant", (
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "Cash",
    )),
    LineItem("st_investments", "Short-term investments", "balance", "instant", (
        "ShortTermInvestments",
        "MarketableSecuritiesCurrent",
        "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
    )),
    LineItem("receivables", "Accounts receivable", "balance", "instant", (
        "AccountsReceivableNetCurrent",
        "ReceivablesNetCurrent",
    )),
    LineItem("inventory", "Inventory", "balance", "instant", (
        "InventoryNet",
        "InventoryFinishedGoodsNetOfReserves",
    )),
    LineItem("current_assets", "Total current assets", "balance", "instant", ("AssetsCurrent",)),
    LineItem("ppe", "PP&E, net", "balance", "instant", (
        "PropertyPlantAndEquipmentNet",
        "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization",
    )),
    LineItem("goodwill", "Goodwill", "balance", "instant", ("Goodwill",)),
    LineItem("total_assets", "Total assets", "balance", "instant", ("Assets",)),
    LineItem("payables", "Accounts payable", "balance", "instant", (
        "AccountsPayableCurrent",
        "AccountsPayableTradeCurrent",
    )),
    LineItem("current_liabilities", "Total current liabilities", "balance", "instant", ("LiabilitiesCurrent",)),
    LineItem("total_liabilities", "Total liabilities", "balance", "instant", ("Liabilities",)),
    # Debt components — combined into total_debt by the builder (see fundamentals.py)
    LineItem("debt_current", "Debt — current (total)", "balance", "instant", (
        "DebtCurrent",
        "LongTermDebtAndCapitalLeaseObligationsCurrent",
    )),
    LineItem("ltd_current", "Current portion of long-term debt", "balance", "instant", (
        "LongTermDebtCurrent",
    )),
    LineItem("st_borrowings", "Short-term borrowings", "balance", "instant", (
        "ShortTermBorrowings",
        "CommercialPaper",
        "OtherShortTermBorrowings",
    )),
    LineItem("ltd_noncurrent", "Long-term debt (non-current)", "balance", "instant", (
        "LongTermDebtNoncurrent",
        "LongTermDebtAndCapitalLeaseObligations",
        "LongTermNotesPayable",
    )),
    LineItem("ltd_total", "Long-term debt incl. current portion", "balance", "instant", (
        "LongTermDebt",
    )),
    # Convertible notes, used only when no other long-term debt line is tagged (Cloudflare, Datadog,
    # Zscaler), so a footnote breakdown of convertibles inside LongTermDebt is never counted twice.
    LineItem("conv_current", "Convertible notes — current", "balance", "instant", (
        "ConvertibleDebtCurrent",
        "ConvertibleNotesPayableCurrent",
    )),
    LineItem("conv_noncurrent", "Convertible notes — non-current", "balance", "instant", (
        "ConvertibleDebtNoncurrent",
        "ConvertibleLongTermNotesPayable",
        "ConvertibleSubordinatedDebtNoncurrent",
    )),
    LineItem("equity", "Shareholders' equity", "balance", "instant", (
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    )),
    LineItem("retained_earnings", "Retained earnings (accumulated deficit)", "balance", "instant", (
        "RetainedEarningsAccumulatedDeficit",
    )),
    LineItem("shares_outstanding_bs", "Common shares outstanding (balance sheet)", "balance", "instant", (
        "CommonStockSharesOutstanding",
    ), unit="shares"),
    LineItem("minority_interest", "Non-controlling interest", "balance", "instant", (
        "MinorityInterest",
    )),
)

ITEM_BY_KEY = {i.key: i for i in ITEMS}

# Labels for items that are calculated by ATLAS rather than reported.
CALCULATED_LABELS = {
    "gross_profit": "Gross profit",
    "ebitda": "EBITDA",
    "fcf": "Free cash flow",
    "total_debt": "Total debt",
    "net_debt": "Net debt",
    "d_and_a": "Depreciation & amortisation",
}

ANNUAL_FORMS = ("10-K", "10-K/A", "10-KT", "20-F", "20-F/A", "40-F", "40-F/A")

# SIC → broad sector (SEC division structure, condensed). Used for grouping only.
SIC_SECTORS: tuple[tuple[int, int, str], ...] = (
    (100, 999, "Agriculture"),
    (1000, 1299, "Materials"),
    (1300, 1399, "Energy"),
    (1400, 1499, "Materials"),
    (1500, 1799, "Industrials"),
    (2000, 2199, "Consumer Staples"),
    (2200, 2399, "Consumer Discretionary"),
    (2400, 2799, "Materials"),
    (2800, 2829, "Materials"),
    (2830, 2836, "Health Care"),
    (2837, 2899, "Materials"),
    (2900, 2999, "Energy"),
    (3000, 3299, "Materials"),
    (3300, 3499, "Materials"),
    (3500, 3569, "Industrials"),
    (3570, 3579, "Information Technology"),
    (3580, 3659, "Industrials"),
    (3660, 3699, "Information Technology"),
    (3700, 3799, "Industrials"),
    (3800, 3839, "Information Technology"),
    (3840, 3859, "Health Care"),
    (3860, 3999, "Consumer Discretionary"),
    (4000, 4799, "Industrials"),
    (4800, 4899, "Communication Services"),
    (4900, 4999, "Utilities"),
    (5000, 5199, "Industrials"),
    (5200, 5999, "Consumer Discretionary"),
    (6000, 6499, "Financials"),
    (6500, 6799, "Real Estate"),
    (7000, 7299, "Consumer Discretionary"),
    (7300, 7379, "Information Technology"),
    (7380, 7999, "Industrials"),
    (8000, 8099, "Health Care"),
    (8100, 8999, "Industrials"),
)


# Specific SIC codes whose broad division would mislead (e.g. footwear sits in "rubber & plastics").
SIC_OVERRIDES: dict[int, str] = {
    2833: "Health Care", 2834: "Health Care", 2835: "Health Care", 2836: "Health Care", 8731: "Health Care",
    3021: "Consumer Discretionary",   # rubber & plastics footwear (NIKE)
    2840: "Consumer Staples", 2842: "Consumer Staples", 2844: "Consumer Staples",  # household & personal care
    3711: "Consumer Discretionary", 3714: "Consumer Discretionary", 3751: "Consumer Discretionary",
    3630: "Consumer Discretionary", 3651: "Consumer Discretionary", 3942: "Consumer Discretionary",
    2711: "Communication Services", 2721: "Communication Services", 7812: "Communication Services",
    7841: "Communication Services", 7370: "Information Technology",
}


def sector_for_sic(sic: str | int | None) -> str:
    try:
        code = int(sic)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "Unclassified"
    if code in SIC_OVERRIDES:
        return SIC_OVERRIDES[code]
    for lo, hi, name in SIC_SECTORS:
        if lo <= code <= hi:
            return name
    return "Unclassified"


def is_financial_sic(sic: str | int | None) -> bool:
    """Banks, insurers, brokers: EBITDA / net-debt / current-ratio framing is not meaningful."""
    try:
        code = int(sic)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return (6000 <= code <= 6411) or (6700 <= code <= 6799 and code != 6798)
