import hashlib
import io
import json
import math

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
from scipy.optimize import brentq

# --- CONFIG ---
G = 9.81
st.set_page_config(page_title="Smart HEC-RAS Lite v2", layout="wide", page_icon="🌊")

st.markdown(
    """
<style>
    .header-box {
        padding: 20px; background: linear-gradient(90deg, #1e3c72, #2a5298);
        color: white; border-radius: 8px; text-align: center; margin-bottom: 20px;
        box-shadow: 0 4px 6px rgba(0,0,0,0.1);
    }
    .report-box {
        border: 1px solid #ddd; padding: 20px; border-radius: 5px;
        margin-bottom: 20px; background-color: white;
    }
    @media print {
        .stSidebar, header, footer, .stFileUploader, .stButton, .stTabs nav { display: none !important; }
        .block-container { padding-top: 0 !important; }
    }
</style>
""",
    unsafe_allow_html=True,
)

# --- ENGINE HIDROLIKA (BRENTQ - TERVERIFIKASI) ---
def solve_manning_y(Q: float, n: float, b: float, S: float, m: float) -> float:
    """Menghitung kedalaman normal Manning (yn) dengan validasi ketat."""
    if Q <= 0:
        raise ValueError(f"Debit Q harus > 0 m^3/s (diterima: {Q}).")
    if n <= 0:
        raise ValueError(f"Kekasaran Manning n harus > 0 (diterima: {n}).")
    if b < 0 or m < 0 or (b == 0 and m == 0):
        raise ValueError(f"Dimensi b={b} m dan m={m} tidak valid.")
    S_eff = S if S > 1e-6 else 0.0001

    def manning_eq(y: float) -> float:
        A = (b + m * y) * y
        P = b + 2.0 * y * math.sqrt(1.0 + m * m)
        R = A / P if P > 0 else 0.0
        return (1.0 / n) * A * (R ** (2.0 / 3.0)) * math.sqrt(S_eff) - Q

    y_low = 1e-5
    y_high = 5.0
    while manning_eq(y_high) < 0 and y_high < 100.0:
        y_high *= 2.0

    if manning_eq(y_low) * manning_eq(y_high) > 0:
        return np.nan
    return float(brentq(manning_eq, y_low, y_high, xtol=1e-7, maxiter=150))


def solve_critical_y(Q: float, b: float, m: float) -> float:
    """Menghitung kedalaman kritis (yc) presisi tinggi dengan brentq."""
    if Q <= 0:
        raise ValueError(f"Debit Q harus > 0 m^3/s (diterima: {Q}).")
    if b < 0 or m < 0 or (b == 0 and m == 0):
        raise ValueError(f"Dimensi b={b} m dan m={m} tidak valid.")

    def crit_eq(y: float) -> float:
        A = (b + m * y) * y
        T = b + 2.0 * m * y
        return G * (A ** 3) - (Q ** 2) * T

    y_low = 1e-5
    y_high = 5.0
    while crit_eq(y_high) < 0 and y_high < 100.0:
        y_high *= 2.0
    return float(brentq(crit_eq, y_low, y_high, xtol=1e-7, maxiter=150))


# --- MAPPING KOLOM EXCEL AMAN (EXACT + MULTI-CHAR KEYWORD) ---
REQUIRED_COLS = [
    "Nama Segmen",
    "STA Awal (m)",
    "STA Akhir (m)",
    "Elev Awal (m)",
    "Elev Akhir (m)",
    "Lebar b (m)",
    "Talud m",
    "Kekasaran n",
]

COLUMN_ALIASES = {
    "Nama Segmen": ["namasegmen", "nama", "reach", "segmen", "segment"],
    "STA Awal (m)": ["staawal", "stastart", "startsta", "stahulu", "hulu"],
    "STA Akhir (m)": ["staakhir", "stafinish", "endsta", "stahilir", "hilir"],
    "Elev Awal (m)": ["elevawal", "elvawal", "startelv", "zawal", "z1", "bedawal"],
    "Elev Akhir (m)": ["elevakhir", "elvakhir", "endelv", "zakhir", "z2", "bedakhir"],
    "Lebar b (m)": ["lebarb", "lebar", "bottomwidth", "width", "b"],
    "Talud m": ["taludm", "talud", "sideslope", "m"],
    "Kekasaran n": ["kekasarann", "kekasaran", "manningn", "manning", "n"],
}


def _normalize_col(name: str) -> str:
    return (
        str(name)
        .lower()
        .replace("(m)", "")
        .replace("(m3/s)", "")
        .replace("_", "")
        .replace("-", "")
        .replace(".", "")
        .replace(" ", "")
    )


def map_uploaded_columns(df_up: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """
    Memetakan kolom file Excel secara aman:
      1) Exact normalized match terlebih dahulu (termasuk alias 1 huruf seperti 'b', 'm', 'n').
      2) Substring match hanya untuk alias >= 4 karakter agar 'm'/'n' tidak salah cocok ke 'nama'.
      3) Satu kolom sumber tidak boleh dipakai dua kali.
    """
    norm_to_orig = {_normalize_col(c): c for c in df_up.columns}
    used_orig = set()
    mapped = pd.DataFrame()
    missing = []

    for sys_col in REQUIRED_COLS:
        aliases = COLUMN_ALIASES[sys_col]
        matched_orig = None

        # Tahap 1: exact normalized match
        for alias in aliases:
            if alias in norm_to_orig and norm_to_orig[alias] not in used_orig:
                matched_orig = norm_to_orig[alias]
                break

        # Tahap 2: substring match hanya untuk alias panjang (>= 4 huruf)
        if matched_orig is None:
            for alias in aliases:
                if len(alias) < 4:
                    continue
                for norm_col, orig_col in norm_to_orig.items():
                    if orig_col in used_orig:
                        continue
                    if alias in norm_col:
                        matched_orig = orig_col
                        break
                if matched_orig is not None:
                    break

        if matched_orig is not None:
            mapped[sys_col] = df_up[matched_orig]
            used_orig.add(matched_orig)
        else:
            missing.append(sys_col)

    return mapped, missing


# --- 1. INISIALISASI ---
def reset_data() -> pd.DataFrame:
    data = [
        ["S1", 0.0, 50.0, 325.54, 324.95, 0.6, 1.0, 0.017],
        ["S2", 50.0, 64.0, 324.95, 323.54, 0.6, 1.0, 0.017],
    ]
    return pd.DataFrame(data, columns=REQUIRED_COLS)


if "df_segments_sta" not in st.session_state:
    st.session_state["df_segments_sta"] = reset_data()
if "q_global" not in st.session_state:
    st.session_state["q_global"] = 0.24
if "loaded_json_hash" not in st.session_state:
    st.session_state["loaded_json_hash"] = None


# --- 2. HEADER & SIDEBAR ---
st.markdown(
    """
<div class="header-box">
    <h1 style="margin:0; font-size: 32px;">🌊 Smart HEC-RAS Lite v2</h1>
    <p style="margin-top:5px; font-size: 14px; opacity: 0.9;">Steady Uniform Flow Analysis (Manning brentq) & HEC-RAS Style Plot</p>
</div>
""",
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("⚙️ Plan Data")
    st.session_state["q_global"] = st.number_input(
        "Flow (Q) m³/s", 0.001, 100.0, float(st.session_state["q_global"]), 0.01
    )

    st.divider()
    st.subheader("💾 Manajemen File")
    project_data = {
        "q": st.session_state["q_global"],
        "segments": st.session_state["df_segments_sta"].to_dict(orient="records"),
    }
    st.download_button(
        "💾 Simpan Project (.json)",
        json.dumps(project_data, indent=2),
        "hecras_project.json",
        "application/json",
    )

    uploaded_json = st.file_uploader("Buka Project (.json)", type=["json"])
    if uploaded_json is not None:
        raw_bytes = uploaded_json.getvalue()
        file_hash = hashlib.sha256(raw_bytes).hexdigest()
        # Cegah rerun loop: hanya muat & rerun jika file benar-benar baru
        if file_hash != st.session_state["loaded_json_hash"]:
            try:
                loaded = json.loads(raw_bytes.decode("utf-8"))
                st.session_state["q_global"] = float(loaded["q"])
                st.session_state["df_segments_sta"] = pd.DataFrame(loaded["segments"])
                st.session_state["loaded_json_hash"] = file_hash
                st.success("✅ Project JSON berhasil dimuat!")
                st.rerun()
            except Exception as exc:
                st.session_state["loaded_json_hash"] = file_hash
                st.error(f"File JSON tidak valid: {exc}")

    st.divider()
    aspect_ratio_fix = st.slider("📐 Skala Vertikal (Long Section)", 0.1, 10.0, 1.0, 0.1)
    use_manual_zoom = st.checkbox("Manual Scaling", value=False)
    if use_manual_zoom:
        c1, c2 = st.columns(2)
        with c1:
            y_min = st.number_input("Min Elev", 0.0, 1000.0, 318.0)
        with c2:
            y_max = st.number_input("Max Elev", 0.0, 1000.0, 330.0)

    st.divider()
    st.subheader("📥 Excel Import")
    df_temp = pd.DataFrame(
        [["S1", 0.0, 50.0, 100.0, 99.5, 0.6, 1.0, 0.017]], columns=REQUIRED_COLS
    )
    buf_tpl = io.BytesIO()
    with pd.ExcelWriter(buf_tpl, engine="xlsxwriter") as writer:
        df_temp.to_excel(writer, index=False)
    st.download_button(
        "📄 Download Template Excel",
        buf_tpl.getvalue(),
        "Template_HECRAS.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    up_file = st.file_uploader("Upload Excel (.xlsx)", type=["xlsx"])
    if up_file is not None:
        try:
            df_up = pd.read_excel(up_file)
            new_data, missing_cols = map_uploaded_columns(df_up)
            if not missing_cols:
                if st.button("✅ Load Data Excel"):
                    st.session_state["df_segments_sta"] = new_data
                    st.rerun()
            else:
                st.error(
                    f"Kolom wajib belum ditemukan: {', '.join(missing_cols)}. "
                    "Gunakan Template Excel agar nama kolom sesuai."
                )
        except Exception as exc:
            st.error(f"Error membaca Excel: {exc}")

    if st.button("🔄 Reset Data Default"):
        st.session_state["df_segments_sta"] = reset_data()
        st.session_state["loaded_json_hash"] = None
        st.rerun()


# --- 3. MAIN CALCULATION ---
edited_df = st.session_state["df_segments_sta"]
results = []
calc_warnings = []
plot_x, plot_bed, plot_ws, plot_egl, plot_crit = [], [], [], [], []

if not edited_df.empty:
    try:
        num_cols = [
            "STA Awal (m)",
            "STA Akhir (m)",
            "Elev Awal (m)",
            "Elev Akhir (m)",
            "Lebar b (m)",
            "Talud m",
            "Kekasaran n",
        ]
        calc_df = edited_df.copy()
        for c in num_cols:
            if c not in calc_df.columns:
                calc_df[c] = np.nan
            calc_df[c] = pd.to_numeric(calc_df[c], errors="coerce")

        calc_df = calc_df.sort_values(by="STA Awal (m)")
        Q = float(st.session_state["q_global"])

        for idx, row in calc_df.iterrows():
            nama = str(row.get("Nama Segmen", f"S-{idx}"))
            if row[num_cols].isnull().any():
                calc_warnings.append(f"Segmen '{nama}' dilewati karena ada nilai kosong/non-numerik.")
                continue

            sta1 = float(row["STA Awal (m)"])
            sta2 = float(row["STA Akhir (m)"])
            z1 = float(row["Elev Awal (m)"])
            z2 = float(row["Elev Akhir (m)"])
            b = float(row["Lebar b (m)"])
            m = float(row["Talud m"])
            n = float(row["Kekasaran n"])

            L = sta2 - sta1
            if L <= 0:
                calc_warnings.append(f"Segmen '{nama}' dilewati: STA Akhir ({sta2}) harus > STA Awal ({sta1}).")
                continue
            if n <= 0:
                calc_warnings.append(f"Segmen '{nama}' dilewati: Kekasaran Manning n ({n}) harus > 0.")
                continue
            if b < 0 or m < 0 or (b == 0 and m == 0):
                calc_warnings.append(f"Segmen '{nama}' dilewati: Dimensi b={b}, m={m} tidak valid.")
                continue

            S_bed = (z1 - z2) / L
            is_uphill = S_bed <= 0

            yn = solve_manning_y(Q, n, b, S_bed, m)
            yc = solve_critical_y(Q, b, m)

            A = (b + m * yn) * yn
            P = b + 2.0 * yn * math.sqrt(1.0 + m * m)
            R = A / P if P > 0 else 0.0
            TopW = b + 2.0 * m * yn
            V = Q / A if A > 1e-6 else 0.0
            D = A / TopW if TopW > 1e-6 else 0.0
            Fr = V / math.sqrt(G * D) if D > 1e-6 else 0.0

            if is_uphill:
                note = "BACKWATER (Uphill - Elevasi Naik!)"
            else:
                status = "SUPERKRITIS" if Fr > 1.1 else ("SUBKRITIS" if Fr < 0.9 else "KRITIS")
                note = status
                if V > 3.0:
                    note += " (Erosi!)"
                elif V < 0.6:
                    note += " (Endapan)"

            Vel_Head = (V ** 2) / (2.0 * G)
            EGL = (z2 + yn) + Vel_Head
            EG_Slope = ((n * V) ** 2) / (R ** (4.0 / 3.0)) if R > 0 else 0.0

            results.append(
                {
                    "Reach": nama,
                    "Sta Start": sta1,
                    "Sta Finish": sta2,
                    "Q Total": Q,
                    "Min Ch El": z2,
                    "Bed Slope": round(S_bed, 6),
                    "W.S. Elev": z2 + yn,
                    "Crit W.S.": z2 + yc,
                    "E.G. Elev": EGL,
                    "E.G. Slope": round(EG_Slope, 6),
                    "Vel Chnl": V,
                    "Flow Area": A,
                    "Bottom Width": b,
                    "Talud": m,
                    "Top Width": TopW,
                    "Froude # Chl": Fr,
                    "Keterangan": note,
                }
            )

            plot_x.extend([sta1, sta2])
            plot_bed.extend([z1, z2])
            plot_ws.extend([z1 + yn, z2 + yn])
            plot_egl.extend([z1 + yn + Vel_Head, z2 + yn + Vel_Head])
            plot_crit.extend([z1 + yc, z2 + yc])

    except Exception as exc:
        st.error(f"Hitungan Error: {exc}")

for w in calc_warnings:
    st.warning(f"⚠️ {w}")

# --- 4. TABS UI ---
tab1, tab2, tab3, tab4, tab5 = st.tabs(
    ["📝 Geometry", "📈 Profile Plot", "🖼️ Cross Section", "📋 Output Table", "📄 Laporan Teknis"]
)

with tab1:
    st.subheader("Data Geometri Saluran")
    new_df = st.data_editor(st.session_state["df_segments_sta"], num_rows="dynamic", use_container_width=True)
    if not new_df.equals(st.session_state["df_segments_sta"]):
        st.session_state["df_segments_sta"] = new_df
        st.rerun()

with tab2:
    if len(plot_x) > 0:
        fig_h = max(4, 6 * aspect_ratio_fix)
        fig, ax = plt.subplots(figsize=(14, fig_h))
        ax.set_facecolor("white")

        ax.plot(plot_x, plot_bed, "k-", lw=2, marker=".", label="Ground")
        ax.plot(plot_x, plot_ws, "b-", lw=1.5, label="W.S. (Normal Depth)")
        ax.fill_between(plot_x, plot_bed, plot_ws, color="#00FFFF", alpha=0.7)

        clean_crit = [c if (c - w) < 5.0 else np.nan for c, w in zip(plot_crit, plot_ws)]
        ax.plot(plot_x, clean_crit, "r--", lw=1, label="Crit")
        ax.plot(plot_x, plot_egl, "g--", lw=1, label="E.G.")

        ax.set_xlabel("Station (m)")
        ax.set_ylabel("Elevation (m)")
        ax.grid(True, linestyle=":", alpha=0.5)
        ax.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="black")

        if use_manual_zoom:
            ax.set_ylim(y_min, y_max)
        else:
            y_vals = [y for y in plot_bed + plot_ws if not np.isnan(y)]
            if y_vals:
                min_y, max_y = min(y_vals), max(y_vals)
                margin = max((max_y - min_y) * 0.2, 0.5)
                ax.set_ylim(min_y - margin, max_y + margin)

        st.pyplot(fig)
        plt.close(fig)
    else:
        st.info("Belum ada data valid.")

with tab3:
    if len(results) > 0:
        sel = st.selectbox("Pilih Segmen:", [r["Reach"] for r in results])
        d = next(r for r in results if r["Reach"] == sel)

        b, m = d["Bottom Width"], d["Talud"]
        y = d["W.S. Elev"] - d["Min Ch El"]
        yc = d["Crit W.S."] - d["Min Ch El"]
        h_max = max(y, yc) * 1.5 if max(y, yc) > 0 else 1.0
        if h_max > 5:
            h_max = y * 1.5

        x = [-(b / 2 + m * h_max), -b / 2, b / 2, b / 2 + m * h_max]
        y_g = [h_max, 0, 0, h_max]

        fig, ax = plt.subplots(figsize=(10, 6))
        ax.plot(x, y_g, "k-", lw=2, label="Ground")

        top_w = b + 2 * m * y
        ax.fill([-top_w / 2, -b / 2, b / 2, top_w / 2], [y, 0, 0, y], "#00FFFF", alpha=0.8, label="Water")
        ax.plot([-top_w / 2, top_w / 2], [y, y], "b-", lw=1.5)
        ax.text(0, y, "▼", color="blue", ha="center", va="bottom", fontsize=14)

        if yc < h_max:
            ax.hlines(yc, x[0], x[3], "r", "--", label="Crit")

        ax.set_aspect("equal")
        ax.set_title(f"Cross Section: {d['Reach']}")
        ax.set_xlabel("Width (m)")
        ax.grid(True, linestyle=":")
        ax.legend()
        st.pyplot(fig)
        plt.close(fig)

final = None
with tab4:
    if len(results) > 0:
        df_res = pd.DataFrame(results)
        cols = [
            "Reach",
            "Sta Start",
            "Sta Finish",
            "Q Total",
            "Min Ch El",
            "Bed Slope",
            "W.S. Elev",
            "Crit W.S.",
            "E.G. Elev",
            "E.G. Slope",
            "Vel Chnl",
            "Flow Area",
            "Top Width",
            "Froude # Chl",
            "Keterangan",
        ]
        final = df_res[cols].rename(
            columns={
                "Min Ch El": "Min Ch El (m)",
                "W.S. Elev": "W.S. Elev (m)",
                "Crit W.S.": "Crit W.S. (m)",
                "Vel Chnl": "Vel (m/s)",
                "Froude # Chl": "Froude",
            }
        )
        st.dataframe(final, use_container_width=True, hide_index=True)

        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="xlsxwriter") as writer:
            final.to_excel(writer, index=False, sheet_name="Hasil_HEC_RAS")
        st.download_button(
            "💾 Export Excel (.xlsx)",
            buf.getvalue(),
            "Hasil_HEC_RAS_Lite_v2.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
        )

with tab5:
    if len(results) > 0 and final is not None:
        st.markdown(
            f"""
        <div class='report-box'>
            <h2 style='text-align:center;'>LAPORAN ANALISIS HIDROLIS</h2>
            <hr>
            <h3>1. Ringkasan Eksekutif</h3>
            <p>Debit Desain: <b>{st.session_state['q_global']} m³/s</b></p>
            <p>Panjang Saluran: <b>{results[-1]['Sta Finish'] - results[0]['Sta Start']:.1f} m</b></p>
        </div>
        """,
            unsafe_allow_html=True,
        )

        count_super = sum(1 for r in results if r["Froude # Chl"] > 1.1)
        count_uphill = sum(1 for r in results if "Uphill" in r["Keterangan"])

        if count_uphill > 0:
            st.error(f"⛔ PERINGATAN: Ada {count_uphill} segmen yang elevasinya NAIK (Uphill/Backwater). Cek data input!")
        if count_super > 0:
            st.warning(f"⚠️ Terdeteksi {count_super} segmen dengan aliran SUPERKRITIS (Froude > 1.1).")
            st.info("💡 REKOMENDASI: Pasang Kolam Olak (Stilling Basin) di hilir segmen tersebut untuk meredam energi.")
        else:
            st.success("✅ Aliran dominan SUBKRITIS (Tenang). Saluran relatif aman dari gerusan ekstrim.")

        st.markdown("### 2. Tabel Detail")
        st.dataframe(final, use_container_width=True, hide_index=True)

        st.markdown(
            """<button onclick="window.print()" style="background:#28a745; color:white; border:none; padding:10px 20px; border-radius:5px; cursor:pointer;">🖨️ Cetak PDF</button>""",
            unsafe_allow_html=True,
        )
