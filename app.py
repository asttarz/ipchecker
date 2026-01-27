import streamlit as st
import pandas as pd
from io import BytesIO
from datetime import datetime, timedelta
import requests
import ipaddress
import json
import re

# --------------------------------------------------------------
# DEFAULT CONFIG
# --------------------------------------------------------------
DEFAULT_CONFIG = {
    "airtel": {
        "ipv6_prefixes": ["2401:"],
        "ipv4_asns": ["45609", "45804"],
        "ipv4_cidrs": [],
        "keywords": ["airtel", "bharti"],
        "time_window_hours": 1.5
    },
    "jio": {
        "ipv6_prefixes": ["2409:"],
        "ipv4_asns": ["55836"],
        "ipv4_cidrs": [],
        "keywords": ["jio", "reliance"],
        "time_window_hours": 1.5
    },
    "vi": {
        "ipv6_prefixes": ["2402:"],
        "ipv4_asns": ["38266", "55644"],
        "ipv4_cidrs": [],
        "keywords": ["vodafone", "idea", "vi"],
        "time_window_hours": 1.5
    }
}

# --------------------------------------------------------------
# Helper Functions
# --------------------------------------------------------------
def parse_raw_data(raw_text: str):
    lines = [ln.strip() for ln in raw_text.split("\n")]
    entries = []
    i = 0
    while i < len(lines):
        if lines[i] == "IP Address" and i + 1 < len(lines):
            ip_port = lines[i + 1]
            ip = ip_port.split("]")[0][1:] if ip_port.startswith("[") else ip_port.split(":")[0]
            i += 2
            explicit_prov = None
            while i < len(lines) and not lines[i].endswith("UTC"):
                match = re.match(r'provider:\s*(airtel|jio|vi)', lines[i], re.IGNORECASE)
                if match:
                    explicit_prov = match.group(1).lower()
                    break
                i += 1
            if i < len(lines):
                ts = lines[i].replace(" UTC", "")
                try:
                    dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
                    entries.append((ip, dt, explicit_prov))
                except:
                    pass
            i += 1
        else:
            i += 1
    return entries

def ip_in_cidr(ip: str, cidr: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(cidr, strict=False)
    except:
        return False

@st.cache_data(ttl=3600)
def lookup_ipv4_online(ip: str):
    try:
        r = requests.get(f"https://ipinfo.io/{ip}/json", timeout=5)
        if r.status_code != 200:
            return None, None
        data = r.json()
        org = data.get("org", "")
        
        # Try to get ASN from 'org' string (e.g. "AS45609 Bharti Airtel Ltd")
        asn = ""
        if org:
            match = re.search(r'(AS\d+)', org, re.IGNORECASE)
            if match:
                asn = match.group(1).upper()
        
        # Fallback to 'asn' field if it exists
        if not asn and "asn" in data:
             asn = str(data.get("asn", {}).get("asn", ""))
             
        return org, asn
    except:
        return None, None

def get_provider(ip: str, cfg: dict, use_online: bool, explicit_prov: str = None):
    if explicit_prov:
        if explicit_prov in cfg:
            return explicit_prov, None
        else:
            return "other", explicit_prov # Explicit but unknown provider

    is_v6 = ":" in ip
    if is_v6:
        prefix = ip.split(":")[0] + ":"
        for prov, c in cfg.items():
            if any(prefix.upper().startswith(p.upper()) for p in c["ipv6_prefixes"]):
                return prov, None
        return None, None # IPv6 not matched

    # IPv4 Checks
    for prov, c in cfg.items():
        if any(ip_in_cidr(ip, cidr) for cidr in c["ipv4_cidrs"]):
            return prov, None

    if use_online:
        org, asn = lookup_ipv4_online(ip)
        if org or asn:
            # 1. Check ASN match
            for prov, c in cfg.items():
                if any(a in org or a == asn for a in c["ipv4_asns"]):
                    return prov, org
            
            # 2. Check Keyword match in Org Name
            org_lower = org.lower()
            for prov, c in cfg.items():
                keywords = c.get("keywords", [])
                if any(kw.lower() in org_lower for kw in keywords):
                    return prov, org
            
            # 3. If no match but we have an Org, return as "Other"
            return "other", org

    return None, None

def format_airtel(dt: datetime):
    return dt.strftime("%d/%b/%Y %H:%M:%S")

def format_jio(dt: datetime):
    return dt.strftime("%Y%m%d"), dt.strftime("%H%M%S")

def format_vi(dt: datetime):
    base = datetime(1899, 12, 30)
    midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    serial_date = (midnight - base).days
    frac = (dt - midnight).total_seconds() / 86400.0
    return serial_date, frac

def format_other(dt: datetime):
    return dt.strftime("%Y-%m-%d %H:%M:%S")

# --------------------------------------------------------------
# Streamlit App
# --------------------------------------------------------------
st.set_page_config(page_title="IP Checker", layout="wide")
st.title("🌎 IP Checker by Amardeep ITO")
st.caption("Smart detection: Raw text → Prefix → API (ASN/Keywords) | ± Time in Hours & Minutes")

# Initialize session state
if "provider_cfg" not in st.session_state:
    st.session_state.provider_cfg = {k: v.copy() for k, v in DEFAULT_CONFIG.items()}
if "use_online_ipv4" not in st.session_state:
    st.session_state.use_online_ipv4 = True

# Sidebar
with st.sidebar:
    st.header("Provider Configuration")
    cfg_json = st.text_area("Edit JSON", json.dumps(st.session_state.provider_cfg, indent=2), height=350)
    if st.button("Apply Config"):
        try:
            new_cfg = json.loads(cfg_json)
            for p, c in new_cfg.items():
                for k in ["ipv6_prefixes", "ipv4_asns", "ipv4_cidrs", "keywords", "time_window_hours"]:
                    if k not in c and k != "keywords": # keywords optional for backward compat if needed
                         # But we should enforce it if we rely on it. Let's add it if missing.
                         pass
                
                c["ipv6_prefixes"] = [str(x) for x in c.get("ipv6_prefixes", [])]
                c["ipv4_asns"] = [str(x) for x in c.get("ipv4_asns", [])]
                c["ipv4_cidrs"] = [str(x) for x in c.get("ipv4_cidrs", [])]
                c["keywords"] = [str(x) for x in c.get("keywords", [])]
                c["time_window_hours"] = float(c.get("time_window_hours", 1.5))
            st.session_state.provider_cfg = new_cfg
            st.success("Config updated!")
        except Exception as e:
            st.error(f"Error: {e}")

    st.session_state.use_online_ipv4 = st.checkbox(
        "Use ipinfo.io for IPv4 (fallback only)",
        value=True,
        help="Uncheck to skip API calls entirely"
    )

    st.markdown("**Tip:** Add `Provider: airtel` after any IP to skip API!")
    cidr_file = st.file_uploader("Upload CIDR → Provider CSV", type=["csv"])
    if cidr_file:
        df = pd.read_csv(cidr_file)
        for _, row in df.iterrows():
            cidr, prov = row["cidr"], row["provider"].lower()
            if prov in st.session_state.provider_cfg:
                st.session_state.provider_cfg[prov]["ipv4_cidrs"].append(cidr)
                st.success(f"Added {cidr} → {prov}")

# Main UI
st.markdown("### Paste Raw Log")
raw = st.text_area(
    "Input",
    height=250,
    placeholder="""IP Address
[2409:40d1:200d:5388:8000:0000:0000:0000]:44372
Provider: Jio
Time
2025-10-13 03:27:16 UTC

IP Address
106.205.176.216:38106
Provider: Airtel
Time
2025-10-12 07:21:15 UTC""",
    label_visibility="collapsed"
)

# TIME WINDOW SETTINGS (HOURS + MINUTES)
st.markdown("### Time Window Settings")

col1, col2 = st.columns(2)
with col1:
    st.subheader("IPv6 ±")
    c_h, c_m = st.columns(2)
    with c_h:
        v6_h = st.number_input("Hours", 0, 24, 1, key="v6_h")
    with c_m:
        v6_m = st.number_input("Minutes", 0, 59, 30, key="v6_m")
    v6_total = v6_h + v6_m / 60.0
    st.info(f"Total: **{v6_h}h {v6_m}m** = {v6_total:.2f} hours")

with col2:
    st.subheader("IPv4 ±")
    c_h4, c_m4 = st.columns(2)
    with c_h4:
        v4_h = st.number_input("Hours ", 0, 24, 0, key="v4_h")
    with c_m4:
        v4_m = st.number_input("Minutes ", 0, 59, 15, key="v4_m")
    v4_total = v4_h + v4_m / 60.0
    st.info(f"Total: **{v4_h}h {v4_m}m** = {v4_total:.2f} hours")

if st.button("Process Data", type="primary", use_container_width=True):
    if not raw.strip():
        st.error("Please paste log data.")
    else:
        with st.spinner("Processing..."):
            entries = parse_raw_data(raw)
            if not entries:
                st.error("No valid IP + Time found.")
            else:
                st.success(f"Found {len(entries)} records")
                airtel, jio, vi, other = [], [], [], []
                cfg = st.session_state.provider_cfg

                for ip, utc, explicit in entries:
                    prov, org_name = get_provider(ip, cfg, st.session_state.use_online_ipv4, explicit)
                    
                    if not prov:
                        # Could not identify provider at all
                        continue
                        
                    # Always use UI inputs for time window
                    hours = v6_total if ":" in ip else v4_total
                    ist = utc + timedelta(hours=5, minutes=30)
                    start = ist - timedelta(hours=hours)
                    end = ist + timedelta(hours=hours)
                    
                    row = {
                        "IP_Type": "IPV6" if ":" in ip else "IPV4", 
                        "IP Address": ip,
                        "Detected Org": org_name if org_name else "-"
                    }

                    if prov == "airtel":
                        row["Start Date/Time"] = format_airtel(start)
                        row["End Date/Time"] = format_airtel(end)
                        airtel.append(row)
                    elif prov == "jio":
                        sd, st_t = format_jio(start)
                        ed, et = format_jio(end)
                        row.update({"Start Date": sd, "Start Time": st_t, "Edn Date": ed, "End Time": et})
                        jio.append(row)
                    elif prov == "vi":
                        sd, st_t = format_vi(start)
                        ed, et = format_vi(end)
                        row.update({"Start Date": sd, "Start Time": st_t, "End Date": ed, "End Time": et})
                        vi.append(row)
                    elif prov == "other":
                        row["Start Date/Time"] = format_other(start)
                        row["End Date/Time"] = format_other(end)
                        other.append(row)

                # Display Results
                if airtel:
                    st.subheader("Airtel")
                    st.dataframe(pd.DataFrame(airtel), use_container_width=True)
                if jio:
                    st.subheader("JIO")
                    st.dataframe(pd.DataFrame(jio), use_container_width=True)
                if vi:
                    st.subheader("VI")
                    st.dataframe(pd.DataFrame(vi), use_container_width=True)
                if other:
                    st.subheader("Other / Unknown Provider")
                    st.dataframe(pd.DataFrame(other), use_container_width=True)

                # Excel Export
                output = BytesIO()
                with pd.ExcelWriter(output, engine="openpyxl") as writer:
                    if airtel: pd.DataFrame(airtel).to_excel(writer, "Airtel", index=False)
                    if jio: pd.DataFrame(jio).to_excel(writer, "JIO", index=False)
                    if vi: pd.DataFrame(vi).to_excel(writer, "VI", index=False)
                    if other: pd.DataFrame(other).to_excel(writer, "Other", index=False)
                output.seek(0)
                st.download_button(
                    "Download Excel File",
                    data=output,
                    file_name="IP_Time_Processed.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True
                )

# FOOTER
st.markdown("---")
st.markdown(
    """
    <div style='text-align: center; padding: 20px; color: #666; font-family: monospace;'>
        <strong>Build and Maintained by Amardeep Singh ITO</strong><br>
        For Internal Use | Version 2.1 | January 2026
    </div>
    """,
    unsafe_allow_html=True
)
