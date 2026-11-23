"""Trends: ratings per month (Q4) and genre average by release decade (Q10)."""
import datetime as dt

import pandas as pd
import streamlit as st

from charts import genre_decade_heatmap, monthly_line
from db import cached_query, current_size, timing
from queries import QUERIES

size = current_size()
st.header("Trends")

st.subheader("Ratings per month")
st.caption("Workload Q4: a range selection on rated_at, grouped by month.")
q4 = QUERIES["Q4"]
c1, c2 = st.columns(2)
start = c1.date_input("From", dt.date(2015, 1, 1), min_value=dt.date(1995, 1, 1), max_value=dt.date(2024, 1, 1))
end = c2.date_input("To (exclusive)", dt.date(2016, 1, 1), min_value=dt.date(1995, 1, 2),
                    max_value=dt.date(2024, 1, 1))
if start >= end:
    st.warning("'From' must be before 'To'.")
else:
    with st.spinner("Counting ratings..."):
        df, secs = cached_query(q4.sql, q4.params(size, start=str(start), end=str(end)), size)
    if df.empty:
        st.info("No ratings in this period.")
    else:
        df["month"] = pd.to_datetime(df["month"].astype(str), format="%Y%m")
        st.altair_chart(monthly_line(df), width="stretch")
        with st.expander("Table view"):
            st.dataframe(df.assign(month=df["month"].dt.strftime("%Y-%m")), hide_index=True)
    timing(secs, cached=True)

st.subheader("Genre ratings by release decade")
st.caption("Workload Q10: rating ⋈ movie ⋈ movie_genre ⋈ genre grouped by two attributes. "
           "Scans every rating, so it is slow on the full database the first time (then cached).")
min_cell = st.slider("Hide cells with fewer ratings than", 0, 5000 if size == "full" else 200,
                     1000 if size == "full" else 20)
if st.toggle("Compute genre × decade table", value=(size == "small")):
    q10 = QUERIES["Q10"]
    with st.spinner("Joining every rating with its genres..."):
        df, secs = cached_query(q10.sql, q10.params(size), size)
    df["avg_rating"] = df["avg_rating"].astype(float)
    df["decade"] = df["decade"].astype(int)
    df = df[df["n_ratings"] >= min_cell]
    st.altair_chart(genre_decade_heatmap(df), width="stretch")
    with st.expander("Table view"):
        st.dataframe(df, hide_index=True, width="stretch")
    timing(secs, cached=True)
