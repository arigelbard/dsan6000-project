"""Customs Risk Watchlist dashboard (Streamlit): one page per signal (each team's own watchlist) and a
combined watchlist with adjustable weights.

Run from the repo root (so .streamlit/config.toml, the theme, is found):
  DASH_SOURCE=instance uv run streamlit run code/dashboard/app.py     # on the project's EC2 machine
  uv run streamlit run code/dashboard/app.py                          # anywhere, once dashboard/ is public
"""
import streamlit as st

st.set_page_config(page_title="Customs Risk Watchlist", page_icon=":material/policy:", layout="wide")

import data  # noqa: E402
import ui    # noqa: E402

ui.setup()

try:
    doc, months = data.manifest()
except Exception as e:     # bucket unreachable (folder not public yet, or no AWS role)
    st.error(f"Can't read the dashboard data from the bucket: {e}")
    st.stop()
labels = months["label"].tolist()

# Menu across the top: two pages, then two dropdowns (Watchlists, About).
pages = {
    "": [st.Page("views/overview.py", title="Overview", icon=":material/dashboard:", default=True),
         st.Page("views/combined.py", title="Combined", icon=":material/tune:")],
    "Watchlists": [
        st.Page("views/routing.py", title="Routing", icon=":material/route:"),
        st.Page("views/agreement.py", title="Trade agreements", icon=":material/handshake:"),
        st.Page("views/price.py", title="Price", icon=":material/payments:"),
        st.Page("views/city_product.py", title="City–product", icon=":material/location_city:")],
    "About": [st.Page("views/methodology.py", title="Data and methods", icon=":material/menu_book:")],
}
nav = st.navigation(pages, position="top")

with st.sidebar:
    st.markdown('<p class="br-side">Customs Risk Watchlist</p>'
                '<p class="br-side-s">Colombian imports, scored for risk</p>', unsafe_allow_html=True)
    # Settings live in plain session keys ("period", "cutoff"); each widget copies its value there on change,
    # so they survive page switches (Streamlit drops widget state when a page changes).
    ss = st.session_state
    ss.setdefault("period", (labels[max(0, len(labels) - 12)], labels[-1]))
    ss.setdefault("cutoff", 0.5)
    if ss["period"][0] not in labels or ss["period"][1] not in labels:
        ss["period"] = (labels[max(0, len(labels) - 12)], labels[-1])
    st.select_slider("Period", options=labels, value=ss["period"], key="_period",
                     on_change=lambda: ss.update(period=ss["_period"]))
    st.slider("Flag imports", 0.5, 1.0, value=ss["cutoff"], step=0.05, key="_cutoff",
              on_change=lambda: ss.update(cutoff=ss["_cutoff"]),
              help="Imports scoring at or above this are flagged. 0.5 is the team's default.")
    st.markdown('<div class="br-side-note"><b>These two settings apply to every page.</b> The weights on the Combined '
                'page also change the Overview. The search boxes above each list only affect that page.</div>',
                unsafe_allow_html=True)
    st.caption(f"Data through {ui.month_name(labels[-1])}. Updated {doc['updated'][:10]}.")

nav.run()
