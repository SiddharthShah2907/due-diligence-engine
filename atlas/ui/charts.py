"""Plotly figure builders using the ATLAS template."""

from __future__ import annotations

from typing import Optional

import pandas as pd
import plotly.graph_objects as go

from ..core.metrics import METRIC_BY_KEY
from ..core.models import Fundamentals
from . import theme as T

CFG = {"displayModeBar": False, "responsive": True}


def _base(height: int = 300, title: str = "") -> go.Figure:
    fig = go.Figure()
    fig.update_layout(height=height, title=title, template="atlas")
    return fig


def bars_by_period(f: Fundamentals, keys: list[tuple[str, str]], n: int = 10, title: str = "",
                   height: int = 300) -> go.Figure:
    fig = _base(height, title)
    periods = f.periods[-n:]
    x = [p.label for p in periods]
    for i, (k, label) in enumerate(keys):
        ys = [f.value(k, p.end) for p in periods]
        if not any(v is not None for v in ys):
            continue
        fig.add_bar(x=x, y=[None if v is None else v / 1e9 for v in ys], name=label,
                    marker_color=T.SERIES[i % len(T.SERIES)], hovertemplate="%{x}: $%{y:,.2f}bn<extra>" + label + "</extra>")
    fig.update_layout(barmode="group", bargap=0.25, yaxis_title="USD bn")
    return fig


def metric_lines(table, keys: list[str], n: int = 10, title: str = "", height: int = 300,
                 pct: bool = True) -> go.Figure:
    fig = _base(height, title)
    periods = table.periods[-n:]
    x = [p.label for p in periods]
    for i, k in enumerate(keys):
        m = METRIC_BY_KEY[k]
        ys = [table.values[k].get(p.end) for p in periods]
        if not any(v is not None for v in ys):
            continue
        scale = 100 if m.fmt == "pct" else 1
        fig.add_scatter(x=x, y=[None if v is None else v * scale for v in ys], name=m.label, mode="lines+markers",
                        line=dict(width=2, color=T.SERIES[i % len(T.SERIES)]), marker=dict(size=5),
                        connectgaps=False,
                        hovertemplate="%{x}: %{y:,.1f}" + ("%" if m.fmt == "pct" else ("x" if m.fmt == "x" else "")) +
                                      "<extra>" + m.label + "</extra>")
    if pct:
        fig.update_layout(yaxis_ticksuffix="%")
    return fig


def hbar(labels: list[str], values: list[float], title: str = "", height: Optional[int] = None,
         suffix: str = "", color: str = T.ACCENT, text: Optional[list[str]] = None) -> go.Figure:
    fig = _base(height or max(160, 34 * len(labels) + 60), title)
    fig.add_bar(y=labels[::-1], x=values[::-1], orientation="h", marker_color=color,
                text=(text[::-1] if text else None), textposition="outside", cliponaxis=False,
                textfont=dict(family=T.FONT_NUM, size=11, color=T.MUTED),
                hovertemplate="%{y}: %{x:,.2f}" + suffix + "<extra></extra>")
    fig.update_layout(showlegend=False, xaxis_ticksuffix=suffix, margin=dict(l=8, r=40, t=36, b=8))
    return fig


def heatmap(z, x_labels: list[str], y_labels: list[str], title: str = "", fmt: str = "${:,.0f}",
            ref: Optional[float] = None, height: int = 320) -> go.Figure:
    text = [[("n/m" if v is None else fmt.format(v)) for v in row] for row in z]
    zz = [[(None if v is None else (v / ref - 1 if ref else v)) for v in row] for row in z]
    fig = _base(height, title)
    fig.add_heatmap(z=zz, x=x_labels, y=y_labels, text=text, texttemplate="%{text}",
                    textfont=dict(family=T.FONT_NUM, size=12, color=T.TEXT),
                    colorscale=[[0, "#5E2F35"], [0.5, "#16223A"], [1, "#2F5E4A"]], zmid=0 if ref else None,
                    showscale=False, hoverinfo="skip", xgap=2, ygap=2)
    fig.update_layout(xaxis=dict(side="bottom", showgrid=False, type="category"),
                      yaxis=dict(showgrid=False, autorange="reversed", type="category"), margin=dict(l=8, r=8, t=44, b=8))
    return fig


def waterfall(labels: list[str], values: list[float], measures: list[str], title: str = "", height: int = 320) -> go.Figure:
    fig = _base(height, title)
    fig.add_waterfall(x=labels, y=[v / 1e9 for v in values], measure=measures,
                      connector=dict(line=dict(color=T.BORDER_STRONG, width=1)),
                      increasing=dict(marker=dict(color=T.ACCENT_DEEP)), decreasing=dict(marker=dict(color="#7A4B4B")),
                      totals=dict(marker=dict(color=T.ACCENT)),
                      text=[("-" if v < 0 else "") + f"${abs(v) / 1e9:,.1f}bn" for v in values], textposition="outside",
                      textfont=dict(family=T.FONT_NUM, size=10, color=T.MUTED), cliponaxis=False,
                      hovertemplate="$%{y:,.2f}bn<extra></extra>")
    fig.update_layout(showlegend=False, yaxis_title="USD bn", xaxis_tickangle=0, margin=dict(l=8, r=8, t=44, b=8))
    return fig


def lines(series: dict[str, "object"], title: str = "", height: int = 340, pct: bool = False,
          colors: Optional[list[str]] = None) -> go.Figure:
    fig = _base(height, title)
    for i, (name, s) in enumerate(series.items()):
        if s is None:
            continue
        y = s * 100 if pct else s
        fig.add_scatter(x=s.index, y=y, name=name, mode="lines",
                        line=dict(width=1.8, color=(colors or T.SERIES)[i % len(colors or T.SERIES)]),
                        hovertemplate="%{x|%Y-%m-%d}: %{y:,.2f}" + ("%" if pct else "") + f"<extra>{name}</extra>")
    if pct:
        fig.update_layout(yaxis_ticksuffix="%")
    return fig


def beta_scatter(pairs, est, height: int = 260) -> go.Figure:
    """Monthly stock vs benchmark returns with the fitted regression line."""
    fig = _base(height)
    x, y = pairs["x"] * 100, pairs["y"] * 100
    fig.add_scatter(x=x, y=y, mode="markers", name="Monthly returns", showlegend=False,
                    marker=dict(size=6, color=T.ACCENT, opacity=0.7),
                    customdata=[d.strftime("%Y-%m") for d in pairs.index],
                    hovertemplate="%{customdata}<br>Benchmark %{x:.1f}% · Stock %{y:.1f}%<extra></extra>")
    lo, hi = float(x.min()), float(x.max())
    intercept = float(pairs["y"].mean() - est.raw * pairs["x"].mean()) * 100
    fig.add_scatter(x=[lo, hi], y=[intercept + est.raw * lo, intercept + est.raw * hi], mode="lines",
                    name=f"Fit (raw β {est.raw:.2f})", showlegend=False, line=dict(color=T.TEXT, width=1.5),
                    hoverinfo="skip")
    fig.update_layout(xaxis_title=f"{est.benchmark} monthly return", yaxis_title="Stock monthly return",
                      xaxis_ticksuffix="%", yaxis_ticksuffix="%", margin=dict(t=16))
    return fig


def scenario_range(values: dict[str, float], price: Optional[float], weighted: Optional[float],
                   height: int = 150) -> go.Figure:
    """Bear–bull range on one axis, with base, weighted value and current price marked."""
    fig = _base(height)
    lo, hi = values["Bear"], values["Bull"]
    fig.add_scatter(x=[lo, hi], y=[0, 0], mode="lines", line=dict(color=T.BORDER_STRONG, width=10),
                    hoverinfo="skip", showlegend=False)
    colors = {"Bear": T.NEG, "Base": T.ACCENT, "Bull": T.POS}
    for name, v in values.items():
        fig.add_scatter(x=[v], y=[0], mode="markers+text", text=[f"{name}<br>${v:,.2f}"], textposition="top center",
                        marker=dict(size=13, color=colors[name], line=dict(color=T.BG, width=2)),
                        textfont=dict(size=11, color=T.MUTED), hovertemplate=f"{name}: $%{{x:,.2f}}<extra></extra>",
                        showlegend=False)
    if weighted is not None:
        fig.add_scatter(x=[weighted], y=[0], mode="markers", marker=dict(symbol="diamond", size=11, color=T.TEXT),
                        hovertemplate="Weighted: $%{x:,.2f}<extra></extra>", showlegend=False)
    if price:
        fig.add_vline(x=price, line=dict(color=T.WARN, width=1.5, dash="dot"))
        fig.add_annotation(x=price, y=-0.9, text=f"Price ${price:,.2f}", showarrow=False, xanchor="left", xshift=4,
                           font=dict(size=11, color=T.WARN), yanchor="top")
    xs = [lo, hi] + ([price] if price else [])
    pad = (max(xs) - min(xs)) * 0.12 or 1
    fig.update_layout(xaxis=dict(range=[min(xs) - pad, max(xs) + pad], tickprefix="$", showgrid=False),
                      yaxis=dict(visible=False, range=[-1.4, 1.6]), margin=dict(t=8, b=24, l=8, r=8))
    return fig


_EVENT_STYLE = {"10-K": ("diamond", T.WARN), "20-F": ("diamond", T.WARN), "10-Q": ("circle", T.SILVER),
                "8-K": ("triangle-up", T.ACCENT)}


def price_with_events(stock, bench, ticker: str, events: list[dict], bench_name: str = "SPY",
                      height: int = 360) -> go.Figure:
    """Stock and benchmark rebased to 100 at the first common date, with filing dates marked on the stock line."""
    fig = _base(height)
    common = stock.dropna().index.intersection(bench.dropna().index)
    s = stock.loc[common] / stock.loc[common].iloc[0] * 100
    b = bench.loc[common] / bench.loc[common].iloc[0] * 100
    fig.add_scatter(x=b.index, y=b, name=bench_name, mode="lines", line=dict(width=1.4, color=T.FAINT),
                    hovertemplate="%{x|%d %b %Y}: %{y:,.1f}<extra>" + bench_name + "</extra>")
    fig.add_scatter(x=s.index, y=s, name=ticker, mode="lines", line=dict(width=2, color=T.ACCENT),
                    hovertemplate="%{x|%d %b %Y}: %{y:,.1f}<extra>" + ticker + "</extra>")
    for form in ("10-K", "10-Q", "8-K"):
        evs = [e for e in events if (e["form"] == form or (form == "10-K" and e["form"] == "20-F"))]
        xs, ys, texts = [], [], []
        for e in evs:
            d = pd.Timestamp(e["date"])
            after = s[s.index >= d]
            if after.empty:
                continue
            xs.append(after.index[0])
            ys.append(float(after.iloc[0]))
            texts.append(f"{e['form']} filed {e['date']}<br>{e['label']}")
        if xs:
            sym, col = _EVENT_STYLE[form]
            fig.add_scatter(x=xs, y=ys, mode="markers", name=form, text=texts,
                            marker=dict(symbol=sym, size={"10-K": 9, "10-Q": 6, "8-K": 6}[form], color=col,
                                        opacity=0.75 if form == "8-K" else 1.0, line=dict(color=T.BG, width=1)),
                            hovertemplate="%{text}<extra></extra>")
    fig.update_layout(yaxis_title="Rebased to 100", hovermode="closest")
    return fig
