"""Published financial-strength scores: Piotroski F-score and Altman Z-score.

Both follow their original papers so results can be checked by hand:

* Piotroski, J. (2000), "Value Investing: The Use of Historical Financial Statement Information to
  Separate Winners from Losers", Journal of Accounting Research 38. Nine binary tests comparing the
  latest fiscal year with the prior one. ROA and asset turnover use beginning-of-year total assets;
  leverage uses long-term debt over average total assets. A test whose inputs are not reported is
  "not assessable" and is never counted as a fail, so the score is shown as passed / assessable.
* Altman, E. (1968), "Financial Ratios, Discriminant Analysis and the Prediction of Corporate
  Bankruptcy", Journal of Finance 23 — the original Z for public manufacturers (SIC 2000–3999), and
  Altman's Z″ (1995) for non-manufacturers, which uses book equity and drops the sales term.
  Neither model is meaningful for banks, insurers or other financial firms.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable, Optional

from ..core.fmt import money
from ..core.models import FiscalPeriod, Fundamentals


# --------------------------------------------------------------------------------------------- Piotroski

if TYPE_CHECKING:
    from ..data.xbrl_instance import FinanceArm


@dataclass
class ScoreTest:
    group: str
    name: str
    rule: str
    result: Optional[bool]          # None = not assessable
    detail: str                     # values compared, or what was missing


@dataclass
class PiotroskiResult:
    period_label: str
    tests: list[ScoreTest] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for t in self.tests if t.result is True)

    @property
    def assessable(self) -> int:
        return sum(1 for t in self.tests if t.result is not None)

    @property
    def summary(self) -> str:
        if self.assessable == 0:
            return "Not assessable"
        return f"{self.passed} / {self.assessable}"

    @property
    def reading(self) -> str:
        """Piotroski's own grouping (8–9 high, 0–1 low); only stated when all nine tests are assessable."""
        if self.assessable < 9:
            return f"{9 - self.assessable} test(s) not assessable, so the score is not comparable with a full 0–9 score."
        if self.passed >= 8:
            return "High score (8–9): strong and improving fundamentals in Piotroski's classification."
        if self.passed <= 1:
            return "Low score (0–1): weak and deteriorating fundamentals in Piotroski's classification."
        return "Middle score (2–7): mixed signals."


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _num(x: Optional[float], d: int = 2) -> str:
    return "n/a" if x is None else f"{x:,.{d}f}"


def _ratio(n: Optional[float], d: Optional[float]) -> Optional[float]:
    if n is None or d is None or d == 0:
        return None
    return n / d


def piotroski(f: Fundamentals, period: Optional[FiscalPeriod] = None) -> PiotroskiResult:
    p = period or f.latest_period()
    if p is None:
        return PiotroskiResult(period_label="—")
    q = f.prior_period(p)
    r = f.prior_period(q) if q else None
    v = lambda key, per: f.value(key, per.end) if per else None  # noqa: E731
    res = PiotroskiResult(period_label=p.label)

    def add(group: str, name: str, rule: str, a: Optional[float], b: Optional[float],
            cmp: Callable[[float, float], bool], show: Callable[[Optional[float]], str], missing: str,
            threshold: bool = False) -> None:
        if a is None or b is None:
            res.tests.append(ScoreTest(group, name, rule, None, f"Not assessable: {missing}."))
        else:
            detail = f"{show(a)} (needs > 0)" if threshold else f"{show(a)} vs {show(b)}"
            res.tests.append(ScoreTest(group, name, rule, bool(cmp(a, b)), detail))

    ni, cfo = v("net_income", p), v("ocf", p)
    roa = _ratio(ni, v("total_assets", q))
    roa_prev = _ratio(v("net_income", q), v("total_assets", r))
    add("Profitability", "Positive return on assets", "Net income / beginning total assets > 0",
        roa, 0.0, lambda a, b: a > b, _pct, "net income or prior-year total assets missing", threshold=True)
    add("Profitability", "Positive operating cash flow", "Cash from operations > 0",
        cfo, 0.0, lambda a, b: a > b, money, "operating cash flow missing", threshold=True)
    add("Profitability", "Improving return on assets", "ROA this year > ROA last year",
        roa, roa_prev, lambda a, b: a > b, _pct, "needs three years of total assets and two of net income")
    add("Profitability", "Cash earnings exceed accounting earnings", "Cash from operations / assets > ROA",
        _ratio(cfo, v("total_assets", q)), roa, lambda a, b: a > b, _pct, "operating cash flow or ROA missing")

    def lev(per: Optional[FiscalPeriod], prev: Optional[FiscalPeriod]) -> Optional[float]:
        if per is None or prev is None:
            return None
        ltd = v("ltd_noncurrent", per)
        a1, a0 = v("total_assets", per), v("total_assets", prev)
        if ltd is None or a1 is None or a0 is None:
            return None
        return ltd / ((a1 + a0) / 2)

    add("Leverage & liquidity", "Lower leverage", "Long-term debt / average assets did not rise",
        lev(p, q), lev(q, r), lambda a, b: a <= b, _pct, "long-term debt or three years of total assets missing")
    cr = _ratio(v("current_assets", p), v("current_liabilities", p))
    cr_prev = _ratio(v("current_assets", q), v("current_liabilities", q))
    add("Leverage & liquidity", "Improving liquidity", "Current ratio this year > last year",
        cr, cr_prev, lambda a, b: a > b, lambda x: _num(x) + "x", "current assets or liabilities missing")
    add("Leverage & liquidity", "No dilution", "Diluted share count did not rise",
        v("diluted_shares", p), v("diluted_shares", q), lambda a, b: a <= b,
        lambda x: _num(x / 1e6, 1) + "m" if x and x >= 1e6 else _num(x, 0), "diluted share count missing")

    gm = _ratio(v("gross_profit", p), v("revenue", p))
    gm_prev = _ratio(v("gross_profit", q), v("revenue", q))
    add("Operating efficiency", "Improving gross margin", "Gross margin this year > last year",
        gm, gm_prev, lambda a, b: a > b, _pct, "gross profit or revenue missing")
    at = _ratio(v("revenue", p), v("total_assets", q))
    at_prev = _ratio(v("revenue", q), v("total_assets", r))
    add("Operating efficiency", "Improving asset turnover", "Revenue / beginning assets this year > last year",
        at, at_prev, lambda a, b: a > b, lambda x: _num(x) + "x", "revenue or three years of total assets missing")
    return res


# ------------------------------------------------------------------------------------------------ Altman

@dataclass
class ZComponent:
    name: str
    formula: str
    value: float
    weight: float

    @property
    def contribution(self) -> float:
        return self.value * self.weight


@dataclass
class AltmanResult:
    model: str                      # "Z" (public manufacturer) or "Z″" (non-manufacturer)
    period_label: str
    score: Optional[float] = None
    components: list[ZComponent] = field(default_factory=list)
    note: str = ""
    liabilities_derived: bool = False
    industrial: Optional["AltmanResult"] = None   # same model with a captive finance arm removed

    @property
    def zone(self) -> Optional[str]:
        if self.score is None:
            return None
        safe, distress = (2.99, 1.81) if self.model == "Z" else (2.60, 1.10)
        if self.score > safe:
            return "Safe"
        if self.score < distress:
            return "Distress"
        return "Grey"

    @property
    def thresholds(self) -> str:
        return ("Safe > 2.99 · Grey 1.81–2.99 · Distress < 1.81" if self.model == "Z"
                else "Safe > 2.60 · Grey 1.10–2.60 · Distress < 1.10")


def is_manufacturer(sic: Optional[str]) -> bool:
    try:
        return 2000 <= int(str(sic)) <= 3999
    except (TypeError, ValueError):
        return False


# A finance arm is removed only when it is material: finance receivables >= 10% of total assets and
# receivables plus leased equipment >= 15%. Below that the consolidated score is not distorted much.
FIN_ARM_RECEIVABLES_MIN = 0.10
FIN_ARM_TOTAL_MIN = 0.15


def _z_components(manuf: bool, ta: float, tl: float, wc: float, re_: float, ebit: float, rev: Optional[float],
                  eq: Optional[float], market_cap: Optional[float], basis: str = "total assets",
                  liab: str = "total liabilities", ebit_label: str = "operating income") -> list[ZComponent]:
    out = [ZComponent("Working capital / total assets", f"(current assets − current liabilities) / {basis}",
                      wc / ta, 1.2 if manuf else 6.56),
           ZComponent("Retained earnings / total assets", f"retained earnings / {basis}", re_ / ta,
                      1.4 if manuf else 3.26),
           ZComponent("EBIT / total assets", f"{ebit_label} / {basis}", ebit / ta, 3.3 if manuf else 6.72)]
    if manuf:
        out += [ZComponent("Market value of equity / total liabilities", f"market capitalisation / {liab}",
                           market_cap / tl, 0.6),
                ZComponent("Sales / total assets", f"revenue / {basis}", rev / ta, 1.0)]
    else:
        out.append(ZComponent("Book equity / total liabilities", f"shareholders' equity / {liab}", eq / tl, 1.05))
    return out


def altman_z(f: Fundamentals, market_cap: Optional[float], sic: Optional[str], is_financial: bool,
             finance_arm: Optional["FinanceArm"] = None) -> AltmanResult:
    p = f.latest_period()
    manuf = is_manufacturer(sic)
    out = AltmanResult(model="Z" if manuf else "Z″", period_label=p.label if p else "—")
    if is_financial:
        out.note = ("Not applicable: Altman's models were built on non-financial companies; a bank or insurer's "
                    "balance sheet makes the ratios meaningless.")
        return out
    if p is None:
        out.note = "No annual financial statements."
        return out
    v = lambda key: f.value(key, p.end)  # noqa: E731
    ta, ca, cl = v("total_assets"), v("current_assets"), v("current_liabilities")
    re_, ebit, rev, eq = v("retained_earnings"), v("operating_income"), v("revenue"), v("equity")
    notes: list[str] = []
    ebit_label = "operating income"
    ebit_fact = f.fact("operating_income", p.end)
    if ebit_fact is not None and ebit_fact.kind != "reported" and ebit_fact.formula:
        ebit_label = "EBIT (calculated)"
        notes.append(f"Operating income not reported; EBIT is calculated ({ebit_fact.formula}).")
    if ebit is None and v("pretax_income") is not None and v("interest_expense") is not None:
        # Altman's X3 is earnings before interest and taxes: build it when operating income isn't reported.
        ebit = v("pretax_income") + abs(v("interest_expense"))
        ebit_label = "(pre-tax income + interest expense)"
        notes.append("Operating income not reported; EBIT = pre-tax income + interest expense.")
    tl = v("total_liabilities")
    if tl is None and ta is not None and eq is not None:
        tl = ta - eq - (v("minority_interest") or 0.0)
        out.liabilities_derived = True
        notes.append("Total liabilities not reported; derived as total assets − equity − non-controlling interest.")
    arm = finance_arm if finance_arm is not None and finance_arm.end == str(p.end) else None
    needed = {"total assets": ta, "current assets": ca, "current liabilities": cl, "retained earnings": re_,
              "operating income (EBIT)": ebit, "total liabilities": tl}
    if manuf:
        needed["revenue"] = rev
    else:
        needed["book equity"] = eq
    missing = [k for k, x in needed.items() if x is None]
    if missing:
        out.note = "Not computed: " + ", ".join(missing) + " not reported for " + p.label + "."
        if ca is None and cl is None and ta is not None:
            out.note += (" The balance sheet is unclassified (no current / non-current split), as is common for "
                         "companies with a large finance arm; Altman's working-capital ratio needs that split, and "
                         "ATLAS does not invent one.")
    elif ta <= 0 or tl <= 0:
        out.note = "Not computed: total assets or total liabilities are not positive."
    elif manuf and not market_cap:
        out.note = ("Not computed: the original Z-score needs the market value of equity, and no share price is "
                    "available. Enter a price in the company strip.")
    else:
        out.components = _z_components(manuf, ta, tl, ca - cl, re_, ebit, rev, eq, market_cap, ebit_label=ebit_label)
        out.score = sum(cmp.contribution for cmp in out.components)
        out.note = " ".join(notes)
    if arm is not None and re_ is not None and (market_cap or not manuf):
        if arm.industrial is not None:
            out.industrial = _industrial_reported(out, arm, manuf, re_, market_cap)
        elif out.score is not None:
            out.industrial = _industrial_only(out, arm, manuf, ta, tl, ca - cl, re_, ebit, rev, eq, market_cap)
    if out.score is None and out.industrial is None and arm is not None and arm.receivables:
        out.note += (f" A captive finance arm was detected (finance receivables {money(arm.receivables)}), but the "
                     "10-K's XBRL does not tag a separate industrial balance sheet with current assets and "
                     "liabilities, so a score excluding the arm cannot be calculated either.")
    return out


def _industrial_reported(base: AltmanResult, fa: "FinanceArm", manuf: bool, re_: float,
                         market_cap: Optional[float]) -> Optional[AltmanResult]:
    """The same Z model on the industrial column the company itself reports (e.g. PACCAR's Truck, Parts
    and Other), so no assumption about how the finance arm is funded is needed."""
    col = fa.industrial
    if col.ebit is None or col.assets <= 0 or col.liabilities <= 0 or (manuf and col.revenue is None):
        return None
    out = AltmanResult(model=base.model, period_label=base.period_label)
    out.components = _z_components(manuf, col.assets, col.liabilities, col.current_assets - col.current_liabilities,
                                   re_, col.ebit, col.revenue, col.assets - col.liabilities, market_cap,
                                   basis="industrial assets", liab="industrial liabilities",
                                   ebit_label=col.ebit_basis)
    out.score = sum(cmp.contribution for cmp in out.components)
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", re.sub(r"Member$", "", col.member))
    fin = re.sub(r"([a-z])([A-Z])", r"\1 \2", re.sub(r"Member$", "", fa.finance_member))
    out.note = (f"Industrial column as reported in the 10-K ({name}: assets {money(col.assets)}, liabilities "
                f"{money(col.liabilities)}, current assets {money(col.current_assets)}, current liabilities "
                f"{money(col.current_liabilities)}), excluding the {fin} column. EBIT is the column's "
                f"{col.ebit_basis}; sales are the column's revenue. Retained earnings are not split by column, so "
                "they include the finance arm's; market value of equity is the whole company's.")
    return out


def _industrial_only(base: AltmanResult, fa: "FinanceArm", manuf: bool, ta: float, tl: float, wc: float,
                     re_: float, ebit: float, rev: Optional[float], eq: Optional[float],
                     market_cap: Optional[float]) -> Optional[AltmanResult]:
    """The same Z model with a captive finance arm taken out of the balance sheet.

    Captive lenders fund their loan books with debt of matching size and maturity, so the finance
    arm's receivables and leased equipment are removed from total assets and the same amount from
    total liabilities. Working capital is unchanged under that assumption (equal amounts leave current
    assets and current liabilities). EBIT, sales and retained earnings still include the finance arm.
    """
    if fa.receivables < FIN_ARM_RECEIVABLES_MIN * ta or fa.total < FIN_ARM_TOTAL_MIN * ta:
        return None
    ta2, tl2 = ta - fa.total, tl - fa.total
    if ta2 <= 0 or tl2 <= 0:
        return None
    out = AltmanResult(model=base.model, period_label=base.period_label)
    x1 = ZComponent("Working capital / total assets", "(current assets − current liabilities) / industrial assets",
                    wc / ta2, 1.2 if manuf else 6.56)
    x2 = ZComponent("Retained earnings / total assets", "retained earnings / industrial assets", re_ / ta2,
                    1.4 if manuf else 3.26)
    x3 = ZComponent("EBIT / total assets", "operating income / industrial assets", ebit / ta2, 3.3 if manuf else 6.72)
    if manuf:
        out.components = [x1, x2, x3,
                          ZComponent("Market value of equity / total liabilities",
                                     "market capitalisation / industrial liabilities", market_cap / tl2, 0.6),
                          ZComponent("Sales / total assets", "revenue / industrial assets", rev / ta2, 1.0)]
    else:
        out.components = [x1, x2, x3, ZComponent("Book equity / total liabilities",
                                                 "shareholders' equity / industrial liabilities", eq / tl2, 1.05)]
    out.score = sum(cmp.contribution for cmp in out.components)
    lease = f" and {money(fa.leased_equipment)} of equipment on operating lease" if fa.leased_equipment else ""
    out.note = (f"Finance arm removed: {money(fa.receivables)} of finance receivables{lease} "
                f"({fa.total / ta:.0%} of total assets) taken out of assets, and the same amount out of liabilities, "
                "assuming the loan book is funded with matched debt (captive lenders' stated policy). Working capital "
                "is unchanged under that assumption; EBIT, sales and retained earnings still include the finance arm. "
                f"Source: {fa.basis}.")
    return out
