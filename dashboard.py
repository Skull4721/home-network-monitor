"""Dashboard for the home network monitor.

Run it in a second terminal while monitor.py is running:
    py -m streamlit run dashboard.py
"""

from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

from analysis import find_outages, uptime_percent
from storage import connect, rename_device

st.set_page_config(page_title="Home Network", page_icon="📡", layout="centered")
st.title("📡 Home Network")

db = connect()

hours = st.segmented_control("Show the last", [1, 24, 168], default=24,
                             format_func=lambda h: "Week" if h == 168
                             else f"{h} hour" + ("s" if h > 1 else ""))
since = (datetime.now() - timedelta(hours=hours or 24)).isoformat(timespec="seconds")

checks = pd.read_sql("SELECT * FROM checks WHERE time >= ? ORDER BY time",
                     db, params=(since,))

if checks.empty:
    st.info("No data yet. Start the monitor in another terminal: "
            "`py monitor.py`")
    st.stop()

# ---------- Right now ----------

latest = checks.iloc[-1]
if latest["internet_up"]:
    st.success(f"🟢 Internet is up ({latest['latency_ms']:.0f} ms) "
               f"as of {latest['time'][11:16]}")
elif latest["router_up"]:
    st.error("🔴 Internet is down, but your router is fine. "
             "The problem is likely your internet provider.")
else:
    st.error("🔴 Internet is down and your router isn't answering. "
             "Try restarting the router.")

col1, col2, col3 = st.columns(3)
col1.metric("Uptime", f"{uptime_percent(checks['internet_up'].astype(bool).tolist())}%")
outages = find_outages(list(zip(checks["time"], checks["internet_up"].astype(bool))))
col2.metric("Outages", len(outages))
avg = checks["latency_ms"].dropna().mean()
col3.metric("Avg speed", f"{avg:.0f} ms" if pd.notna(avg) else "-")

# ---------- Latency over time ----------

st.subheader("Response time")
st.caption("Lower is better. Spikes mean a slow or busy connection.")
chart = checks[["time", "latency_ms"]].copy()
chart["time"] = pd.to_datetime(chart["time"])
st.line_chart(chart, x="time", y="latency_ms", y_label="ms", x_label="")

# ---------- Outages ----------

st.subheader("Outages")
if outages:
    table = pd.DataFrame(
        [{"Started": s[5:16].replace("T", " "),
          "Ended": e[5:16].replace("T", " ") if e else "still down",
          "Minutes": m if m is not None else "-"}
         for s, e, m in reversed(outages)])
    st.dataframe(table, hide_index=True, use_container_width=True)
    st.caption("Useful proof if you need to call your internet provider.")
else:
    st.write("None. 🎉")

# ---------- Devices ----------

st.subheader("Devices on your Wi-Fi")
devices = pd.read_sql(
    "SELECT name, ip, mac, last_seen FROM devices ORDER BY last_seen DESC", db)
if devices.empty:
    st.write("No devices found yet. The first scan runs when the monitor starts.")
else:
    shown = devices.copy()
    shown["name"] = shown["name"].replace("", "❓ unknown")
    shown["last_seen"] = shown["last_seen"].str[5:16].str.replace("T", " ")
    st.dataframe(shown, hide_index=True, use_container_width=True,
                 column_config={"name": "Name", "ip": "IP", "mac": "MAC",
                                "last_seen": "Last seen"})

    with st.expander("Name a device"):
        options = devices["mac"].tolist()
        labels = {row.mac: f"{row.name or 'unknown'} · {row.ip} · {row.mac}"
                  for row in devices.itertuples()}
        mac = st.selectbox("Device", options, format_func=labels.get)
        name = st.text_input("Name", placeholder="e.g. My phone, TV, Laptop")
        if st.button("Save name") and name:
            rename_device(db, mac, name)
            st.rerun()

st.button("🔄 Refresh")
