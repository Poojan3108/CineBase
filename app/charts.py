"""Altair chart builders using the validated reference palette (dataviz skill).

Single-series marks use categorical slot 1 (blue); magnitude uses one blue ramp;
polarity uses the blue <-> red diverging pair. Every chart has hover tooltips.
"""
from __future__ import annotations

import altair as alt
import pandas as pd

BLUE = "#2a78d6"
RED = "#e34948"
SEQ_BLUE = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
MUTED = "#898781"
GRID = "#e1e0d9"


def _style(chart: alt.Chart) -> alt.Chart:
    # Axis/grid chrome comes from Streamlit's theme (light + dark); data colors are explicit.
    return chart.configure_view(strokeWidth=0)


def rating_histogram(df: pd.DataFrame) -> alt.Chart:
    """df: rating (0.5..5.0), n."""
    c = alt.Chart(df).mark_bar(color=BLUE, cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
        x=alt.X("rating:O", title="Stars", axis=alt.Axis(labelAngle=0)),
        y=alt.Y("n:Q", title="Ratings"),
        tooltip=[alt.Tooltip("rating:O", title="Stars"), alt.Tooltip("n:Q", title="Ratings", format=",")],
    ).properties(height=220)
    return _style(c)


def monthly_line(df: pd.DataFrame) -> alt.Chart:
    """df: month (datetime), n_ratings."""
    base = alt.Chart(df).encode(x=alt.X("month:T", title=None))
    line = base.mark_line(color=BLUE, strokeWidth=2).encode(y=alt.Y("n_ratings:Q", title="Ratings per month"))
    hover = alt.selection_point(fields=["month"], nearest=True, on="pointerover", empty=False)
    points = base.mark_point(color=BLUE, size=70, filled=True).encode(
        y="n_ratings:Q",
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("month:T", title="Month", format="%b %Y"),
                 alt.Tooltip("n_ratings:Q", title="Ratings", format=",")],
    ).add_params(hover)
    rule = base.mark_rule(color=MUTED).encode(
        opacity=alt.condition(hover, alt.value(0.6), alt.value(0))).transform_filter(hover)
    return _style((line + points + rule).properties(height=300))


def genre_decade_heatmap(df: pd.DataFrame) -> alt.Chart:
    """df: genre, decade, avg_rating, n_ratings."""
    c = alt.Chart(df).mark_rect(stroke="white", strokeWidth=2, cornerRadius=2).encode(
        x=alt.X("decade:O", title="Release decade", axis=alt.Axis(labelAngle=0)),
        y=alt.Y("genre:N", title=None),
        color=alt.Color("avg_rating:Q", title="Avg stars",
                        scale=alt.Scale(range=SEQ_BLUE)),
        tooltip=[alt.Tooltip("genre:N", title="Genre"), alt.Tooltip("decade:O", title="Decade"),
                 alt.Tooltip("avg_rating:Q", title="Avg stars", format=".2f"),
                 alt.Tooltip("n_ratings:Q", title="Ratings", format=",")],
    ).properties(height=480)
    return _style(c)


def disagreement_bars(df: pd.DataFrame) -> alt.Chart:
    """df: title, difference (MovieLens*2 - TMDB), movielens_10, tmdb_10."""
    d = df.assign(side=df["difference"].map(lambda v: "MovieLens rates higher" if v > 0 else "TMDB rates higher"))
    c = alt.Chart(d).mark_bar(cornerRadius=3).encode(
        y=alt.Y("title:N", sort=alt.EncodingSortField("difference", order="descending"), title=None,
                  axis=alt.Axis(labelLimit=320, labelOverlap=False)),
        x=alt.X("difference:Q", title="MovieLens score minus TMDB score (0-10 scale)"),
        color=alt.Color("side:N", title=None,
                        scale=alt.Scale(domain=["MovieLens rates higher", "TMDB rates higher"], range=[BLUE, RED]),
                        legend=alt.Legend(orient="top")),
        tooltip=[alt.Tooltip("title:N", title="Movie"),
                 alt.Tooltip("movielens_10:Q", title="MovieLens (x2)", format=".2f"),
                 alt.Tooltip("tmdb_10:Q", title="TMDB", format=".1f"),
                 alt.Tooltip("difference:Q", title="Difference", format="+.2f")],
    ).properties(height=max(240, 28 * len(d)))
    return _style(c)


def timing_bars(df: pd.DataFrame) -> alt.Chart:
    """df: variant, median_s. Experiment comparison."""
    c = alt.Chart(df).mark_bar(color=BLUE, cornerRadiusTopRight=4, cornerRadiusBottomRight=4).encode(
        y=alt.Y("variant:N", sort=None, title=None),
        x=alt.X("median_s:Q", title="Median time (s), log scale", scale=alt.Scale(type="log")),
        tooltip=[alt.Tooltip("variant:N", title="Variant"),
                 alt.Tooltip("median_s:Q", title="Median (s)", format=".4f")],
    ).properties(height=max(120, 34 * len(df)))
    return _style(c)
