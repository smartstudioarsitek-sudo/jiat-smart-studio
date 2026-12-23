import io
import math

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
from scipy.optimize import brentq

# =========================================================
# 1. KONFIGURASI HALAMAN & STYLING
# =========================================================
G = 9.81  # Percepatan gravitasi (m/s^2)
REQUIRED_COLS = [
    "Nama",
    "STA Awal",
    "STA Akhir",
    "Z Awal",
    "Z Akhir",
    "Lebar b",
    "Talud m",
    "Tinggi H",
]

st.set_page_config(page_title="Smart HEC-RAS Pro v4", layout="wide", page_icon="🏗️")

st.markdown(
    """
<style>
    .header-box {
        padding: 22px;
        background: linear-gradient(135deg, #1e3c72, #2a5298);
        color: white;
        border-radius: 12px;
        text-align: center;
        margin-bottom: 22px;
        box-shadow: 0 4px 15px rgba(0,0,0,0.1);
    }
    .stTabs [data-baseweb="tab-list"] { gap: 8px; }
    .stTabs [data-baseweb="tab"] {
        background-color: #f0f2f6;
        border-radius: 4px 4px 0 0;
        padding: 10px 20px;
    }
    .stTabs [data-baseweb="tab--active"] {
        background-color: #1e3c72 !important;
        color: white !important;
    }
</style>
""",
    unsafe_allow_html=True,
)

# =========================================================
# 2. DATABASE KRITERIA KP-03 (Strickler k = 1/n)
# =========================================================
MATERIAL_PROPS = {
    "Tanah (Earth)": {"k": 40, "n": round(1.0 / 40.0, 4), "v_max": 0.70},
    "Pasangan Batu (Masonry)": {"k": 60, "n": round(1.0 / 60.0, 4), "v_max": 2.00},
    "Beton (Concrete)": {"k": 70, "n": round(1.0 / 70.0, 4), "v_max": 3.00},
}


def get_kp03_freeboard(Q: float) -> float:
    """Menentukan tinggi jagaan minimum (W) berdasarkan Debit Q (m^3/s) sesuai KP-03."""
    if Q < 0.5:
        return 0.40
    elif Q < 1.5:
        return 0.50
    elif Q < 5.0:
        return 0.60
    elif Q < 10.0:
        return 0.75
    return 1.00


# =========================================================
# 3. ENGINE HIDROLIKA CORE (TERVERIFIKASI & MONOTON)
# =========================================================
def get_geom_props(y: float, b: float, m: float, Q: float) -> tuple[float, float, float, float, float]:
    """Menghitung properti geometris basah penampang trapesium."""
    y_eff = max(float(y), 1e-6)
    A = (b + m * y_eff) * y_eff
    P = b + 2.0 * y_eff * math.sqrt(1.0 + m * m)
    R = A / P if P > 0 else 0.0
    T = b + 2.0 * m * y_eff
    hydrostatic = ((y_eff ** 2) / 2.0) * b + ((y_eff ** 3) / 3.0) * m
    M = (Q ** 2) / (G * A) + hydrostatic if A > 0 else 0.0
    return A, P, R, T, M


def get_critical_depth(Q: float, b: float, m: float) -> float:
    """Menghitung kedalaman kritis (yc) secara akurat dengan brentq."""
    if Q <= 0:
        raise ValueError(f"Debit Q harus > 0 m^3/s (diterima: {Q}).")
    if b < 0 or m < 0 or (b == 0 and m == 0):
        raise ValueError(f"Dimensi b={b} m dan m={m} tidak valid.")

    def crit_eq(y: float) -> float:
        A, _, _, T, _ = get_geom_props(y, b, m, Q)
        return G * (A ** 3) - (Q ** 2) * T

    y_low = 1e-5
    y_high = 5.0
    while crit_eq(y_high) < 0 and y_high < 100.0:
        y_high *= 2.0

    return float(brentq(crit_eq, y_low, y_high, xtol=1e-7, maxiter=150))


def solve_manning_normal(Q: float, b: float, m: float, n: float, S: float) -> float:
    """Menghitung kedalaman normal Manning (yn) jika slope S > 0."""
    if S <= 1e-6 or Q <= 0 or n <= 0:
        return np.nan

    def manning_eq(y: float) -> float:
        A, P, R, _, _ = get_geom_props(y, b, m, Q)
        return (1.0 / n) * A * (R ** (2.0 / 3.0)) * (S ** 0.5) - Q

    y_low = 1e-5
    y_high = 5.0
    while manning_eq(y_high) < 0 and y_high < 100.0:
        y_high *= 2.0

    if manning_eq(y_low) * manning_eq(y_high) > 0:
        return np.nan
    return float(brentq(manning_eq, y_low, y_high, xtol=1e-7, maxiter=150))


def solve_energy_step(
    y_known: float,
    Q: float,
    n: float,
    Z1: float,
    Z2: float,
    b: float,
    m: float,
    dx: float,
    mode: str = "sub",
) -> float:
    """
    Standard Step Method yang dibatasi secara ketat pada cabang energi monoton:
      - mode='sub' (hilir -> hulu): y2 >= yc (tidak pernah menembus cabang superkritis)
      - mode='sup' (hulu -> hilir): y2 <= yc
    """
    if dx <= 1e-9:
        return max(float(y_known), 1e-4)

    yc = get_critical_depth(Q, b, m)
    y1 = max(float(y_known), yc) if mode == "sub" else min(max(float(y_known), 1e-4), yc)

    A1, _, R1, _, _ = get_geom_props(y1, b, m, Q)
    V1 = Q / A1 if A1 > 0 else 0.0
    H1 = Z1 + y1 + (V1 ** 2) / (2.0 * G)
    Sf1 = ((n * V1) ** 2) / (R1 ** (4.0 / 3.0)) if R1 > 0 else 0.0

    def energy_residual(y2: float) -> float:
        A2, _, R2, _, _ = get_geom_props(y2, b, m, Q)
        V2 = Q / A2 if A2 > 0 else 0.0
        H2 = Z2 + y2 + (V2 ** 2) / (2.0 * G)
        Sf2 = ((n * V2) ** 2) / (R2 ** (4.0 / 3.0)) if R2 > 0 else 0.0
        Sf_avg = 0.5 * (Sf1 + Sf2)
        if mode == "sub":
            return H2 - (H1 + Sf_avg * dx)
        return H1 - (H2 + Sf_avg * dx)

    if mode == "sub":
        y_low = yc
        if energy_residual(y_low) >= 0.0:
            return yc

        y_high = max(y1 * 1.5, yc + 2.0)
        while energy_residual(y_high) < 0.0 and y_high < 100.0:
            y_high *= 2.0

        if energy_residual(y_high) < 0.0:
            return y_high

        return float(brentq(energy_residual, y_low, y_high, xtol=1e-6, maxiter=150))

    y_high = yc
    y_low = 1e-4
    if energy_residual(y_low) * energy_residual(y_high) > 0:
        return yc
    return float(brentq(energy_residual, y_low, y_high, xtol=1e-6, maxiter=150))


def check_compliance_kp03(node: dict, v_max_limit: float) -> dict:
    """Validasi kecepatan minimum (sedimentasi), maksimum (gerusan), dan tinggi jagaan KP-03."""
    msgs = []
    status = "AMAN"

    if node["v"] < 0.60:
        msgs.append("WARNING: V < 0.60 m/s (Potensi Endapan)")
        status = "WARNING"

    if node["v"] > v_max_limit:
        msgs.append(f"BAHAYA: V > {v_max_limit:.2f} m/s (Risiko Gerusan)")
        status = "BAHAYA"

    required_f = get_kp03_freeboard(node["Q"])
    if node["freeboard"] < required_f:
        msgs.append(f"BAHAYA: Freeboard {node['freeboard']:.2f} m < {required_f:.2f} m (KP-03)")
        status = "BAHAYA"

    node["compliance_status"] = status
    node["compliance_msg"] = "; ".join(msgs) if msgs else "OK: Sesuai KP-03"
    return node


def build_nodes_from_df(df: pd.DataFrame, step_m: float, n_val: float, q_val: float) -> list[dict]:
    """
    Membangun daftar node dari tabel segmen TANPA duplikasi STA di titik pertemuan segmen
    dan aman dari ZeroDivisionError pada segmen pendek (L < step_m).
    """
    if step_m <= 0:
        raise ValueError("Interval node (step_m) harus > 0 m.")
    if df is None or df.empty:
        raise ValueError("Tabel geometri saluran kosong.")

    df_sorted = df.dropna(subset=["STA Awal", "STA Akhir", "Z Awal", "Z Akhir", "Lebar b", "Talud m", "Tinggi H"]).copy()
    df_sorted = df_sorted.sort_values("STA Awal").reset_index(drop=True)
    if df_sorted.empty:
        raise ValueError("Tidak ada baris segmen yang lengkap (terdapat nilai kosong/NaN).")

    all_nodes = []
    for _, row in df_sorted.iterrows():
        s1 = float(row["STA Awal"])
        s2 = float(row["STA Akhir"])
        z1 = float(row["Z Awal"])
        z2 = float(row["Z Akhir"])
        b = float(row["Lebar b"])
        m = float(row["Talud m"])
        h_ch = float(row["Tinggi H"])

        L = s2 - s1
        if L <= 0:
            raise ValueError(f"Segmen '{row.get('Nama', '?')}': STA Akhir ({s2}) harus > STA Awal ({s1}).")
        if b < 0 or m < 0 or (b == 0 and m == 0):
            raise ValueError(f"Segmen '{row.get('Nama', '?')}': Dimensi b={b}, m={m} tidak valid.")
        if h_ch <= 0:
            raise ValueError(f"Segmen '{row.get('Nama', '?')}': Tinggi H ({h_ch}) harus > 0 m.")

        steps = max(1, int(math.ceil(L / step_m)))
        dx = L / steps
        z_slope = (z1 - z2) / L

        for i in range(steps + 1):
            curr_x = s1 + i * dx
            curr_z = z1 - i * dx * z_slope

            if all_nodes and abs(curr_x - all_nodes[-1]["x"]) <= 1e-6:
                continue

            all_nodes.append(
                {
                    "x": round(curr_x, 4),
                    "z": curr_z,
                    "b": b,
                    "m": m,
                    "h_ch": h_ch,
                    "slope_bed": z_slope,
                    "n": n_val,
                    "Q": q_val,
                }
            )

    if len(all_nodes) < 2:
        raise ValueError("Minimal dibutuhkan 2 node STA unik untuk perhitungan profil.")
    return all_nodes


def calculate_profiles(nodes: list[dict], boundary_down: float, v_limit: float) -> list[dict]:
    """Menghitung profil muka air subkritis (hilir ke hulu) serta validasi KP-03."""
    if boundary_down <= 0:
        raise ValueError("Kedalaman air hilir harus > 0 m.")

    yc_end = get_critical_depth(nodes[-1]["Q"], nodes[-1]["b"], nodes[-1]["m"])
    nodes[-1]["y_sub"] = max(float(boundary_down), yc_end)

    for i in range(len(nodes) - 2, -1, -1):
        dx = abs(nodes[i + 1]["x"] - nodes[i]["x"])
        nodes[i]["y_sub"] = solve_energy_step(
            y_known=nodes[i + 1]["y_sub"],
            Q=nodes[i]["Q"],
            n=nodes[i]["n"],
            Z1=nodes[i + 1]["z"],
            Z2=nodes[i]["z"],
            b=nodes[i]["b"],
            m=nodes[i]["m"],
            dx=dx,
            mode="sub",
        )

    for node in nodes:
        node["yc"] = get_critical_depth(node["Q"], node["b"], node["m"])
        node["yn"] = solve_manning_normal(
            node["Q"], node["b"], node["m"], node["n"], node.get("slope_bed", 0.0)
        )
        node["y_final"] = max(node["y_sub"], node["yc"])
        node["ws"] = node["z"] + node["y_final"]
        node["bank_elev"] = node["z"] + node["h_ch"]
        node["freeboard"] = node["bank_elev"] - node["ws"]

        A, _, R, T, M = get_geom_props(node["y_final"], node["b"], node["m"], node["Q"])
        node["A"] = A
        node["R"] = R
        node["M"] = M
        node["v"] = node["Q"] / A if A > 0 else 0.0
        D = A / T if T > 0 else 0.0
        node["fr"] = node["v"] / math.sqrt(G * D) if D > 0 else 0.0
        node["egl"] = node["ws"] + (node["v"] ** 2) / (2.0 * G)

        check_compliance_kp03(node, v_limit)

    return nodes


# =========================================================
# 4. AUTOCAD EXPORT SCRIPT (.SCR) & EXCEL HELPERS
# =========================================================
def generate_cad_script(
    nodes: list[dict],
    mode: str = "LONG",
    scale_v: float = 10.0,
    ds_name: str = "DESAIN",
    cs_interval_m: float = 25.0,
    cs_scale_v: float = 1.0,
) -> str:
    """
    Membuat skrip AutoCAD (.scr) dengan layer terpisah dan OSMODE 0:
      - LONG: Dasar Saluran, Muka Air, Tanggul (distorsi vertikal scale_v).
      - CROSS: Potongan melintang lengkap dengan Muka Air dan Label STA/Dimensi.
    """
    lines = [
        f"; SCR AutoCAD Generated for {ds_name} ({mode})",
        "._OSMODE 0",
    ]

    if mode == "LONG":
        lines.append(f"._-LAYER _M {ds_name}_BED _C 30 {ds_name}_BED ")
        lines.append(f"._CLAYER {ds_name}_BED")
        lines.append("._PLINE")
        for n in nodes:
            lines.append(f"{n['x']:.3f},{n['z'] * scale_v:.3f}")
        lines.append("")

        lines.append(f"._-LAYER _M {ds_name}_WS _C 150 {ds_name}_WS ")
        lines.append(f"._CLAYER {ds_name}_WS")
        lines.append("._PLINE")
        for n in nodes:
            lines.append(f"{n['x']:.3f},{n['ws'] * scale_v:.3f}")
        lines.append("")

        lines.append(f"._-LAYER _M {ds_name}_TOP _C 10 {ds_name}_TOP ")
        lines.append(f"._CLAYER {ds_name}_TOP")
        lines.append("._PLINE")
        for n in nodes:
            lines.append(f"{n['x']:.3f},{n['bank_elev'] * scale_v:.3f}")
        lines.append("")
    else:
        selected = []
        last_sta = None
        for n in nodes:
            if last_sta is None or (n["x"] - last_sta) >= (cs_interval_m - 1e-6):
                selected.append(n)
                last_sta = n["x"]
        if nodes and selected[-1]["x"] != nodes[-1]["x"]:
            selected.append(nodes[-1])

        lines.append(f"._-LAYER _M {ds_name}_CS _C 7 {ds_name}_CS ")
        lines.append(f"._-LAYER _M {ds_name}_CS_WS _C 4 {ds_name}_CS_WS ")
        lines.append(f"._-LAYER _M {ds_name}_CS_TEXT _C 2 {ds_name}_CS_TEXT ")

        max_top_w = max((n["b"] + 2.0 * n["m"] * n["h_ch"]) for n in selected)
        spacing = max(max_top_w * 1.8, 12.0)

        for idx, n in enumerate(selected):
            bx = idx * spacing
            b, m, h, y = n["b"], n["m"], n["h_ch"], n["y_final"]
            tw = b / 2.0 + m * h
            ww = b / 2.0 + m * y
            y_top = h * cs_scale_v
            y_air = y * cs_scale_v
            text_h = max(0.15, h * cs_scale_v * 0.10)

            lines.append(f"._CLAYER {ds_name}_CS")
            lines.append("._PLINE")
            lines.append(f"{bx - tw:.3f},{y_top:.3f}")
            lines.append(f"{bx - b / 2.0:.3f},{0.0:.3f}")
            lines.append(f"{bx + b / 2.0:.3f},{0.0:.3f}")
            lines.append(f"{bx + tw:.3f},{y_top:.3f}")
            lines.append("")

            lines.append(f"._CLAYER {ds_name}_CS_WS")
            lines.append("._LINE")
            lines.append(f"{bx - ww:.3f},{y_air:.3f}")
            lines.append(f"{bx + ww:.3f},{y_air:.3f}")
            lines.append("")

            lines.append(f"._CLAYER {ds_name}_CS_TEXT")
            label_1 = f"STA {n['x']:.1f} m"
            label_2 = f"b={b:.2f}m y={y:.2f}m W={n['freeboard']:.2f}m"
            lines.append(f"._-TEXT _J _MC {bx:.3f},{-text_h * 1.6:.3f} {text_h:.3f} 0 {label_1}")
            lines.append(f"._-TEXT _J _MC {bx:.3f},{-text_h * 3.1:.3f} {text_h * 0.85:.3f} 0 {label_2}")

    lines.append("._ZOOM _E")
    return "\n".join(lines) + "\n"


def df_to_excel_bytes(df_out: pd.DataFrame, sheet_name: str = "Sheet1") -> bytes:
    """Export DataFrame ke Excel (.xlsx) dengan lebar kolom otomatis."""
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="xlsxwriter") as writer:
        df_out.to_excel(writer, sheet_name=sheet_name, index=False)
        ws = writer.sheets[sheet_name]
        for col_idx, col_name in enumerate(df_out.columns):
            max_len = max(
                len(str(col_name)),
                df_out[col_name].astype(str).map(len).max() if not df_out.empty else 10,
            )
            ws.set_column(col_idx, col_idx, min(max_len + 3, 42))
    return buffer.getvalue()


# =========================================================
# 5. UI APP
# =========================================================
st.markdown(
    '<div class="header-box"><h1>🏗️ Smart HEC-RAS Pro v4</h1>'
    "<p>Standard Step Method (Branch-Bounded) • Upload/Download Excel • Kriteria KP-03 • AutoCAD SCR</p></div>",
    unsafe_allow_html=True,
)

# Inisialisasi Session State
if "df" not in st.session_state:
    st.session_state.df = pd.DataFrame(
        [
            ["Segmen 1", 0.0, 100.0, 105.0, 104.5, 0.8, 1.0, 1.2],
            ["Segmen 2", 100.0, 250.0, 104.5, 103.0, 0.8, 1.0, 1.2],
        ],
        columns=REQUIRED_COLS,
    )
if "result_df" not in st.session_state:
    st.session_state.result_df = None
if "result_nodes" not in st.session_state:
    st.session_state.result_nodes = None
if "last_run_meta" not in st.session_state:
    st.session_state.last_run_meta = None

with st.sidebar:
    st.header("📋 Parameter Saluran (KP-03)")
    material = st.selectbox("Material Saluran", list(MATERIAL_PROPS.keys()))
    m_data = MATERIAL_PROPS[material]

    n_input = st.number_input(
        "Koefisien Manning (n)",
        min_value=0.008,
        max_value=0.080,
        value=float(m_data["n"]),
        format="%.4f",
        help=f"Referensi KP-03 untuk {material}: k = {m_data['k']} (n ≈ {m_data['n']:.4f})",
    )
    v_max_input = st.number_input(
        "Kecepatan Maksimum V_max (m/s)",
        min_value=0.20,
        max_value=6.00,
        value=float(m_data["v_max"]),
        format="%.2f",
    )
    st.info(
        f"Standar {material} (KP-03):\n"
        f"- Strickler k: {m_data['k']} (n = {m_data['n']:.4f})\n"
        f"- V Max Izin: {m_data['v_max']:.2f} m/s"
    )

    st.divider()
    st.header("📐 Setting Gambar (AutoCAD)")
    v_scale = st.number_input("Skala Vertikal Long Section (Exaggeration)", 1.0, 100.0, 10.0)
    cs_interval_m = st.number_input("Interval Cross Section SCR (m)", 5.0, 200.0, 25.0)
    step_m = st.number_input("Interval Node Perhitungan (m)", 1.0, 50.0, 5.0)

    st.divider()
    q_global = st.number_input("Debit Rencana (Q) m³/s", 0.01, 50.0, 0.50)
    h_hilir = st.number_input("Kedalaman Air Hilir (m)", 0.05, 10.0, 0.45)

    st.divider()
    st.markdown("### 🚀 Kontrol Simulasi")
    run_btn = st.button("JALANKAN SIMULASI", type="primary", use_container_width=True)

tab1, tab2, tab3 = st.tabs(["📝 Input & Edit", "📊 Hasil Analisis Hidrolika", "💾 Ekspor Output"])

with tab1:
    st.subheader("Manajemen Data Geometri (Excel)")
    col_up, col_down = st.columns(2)

    with col_up:
        uploaded_file = st.file_uploader("📂 Buka File Excel (.xlsx)", type=["xlsx"])
        if uploaded_file is not None:
            try:
                df_uploaded = pd.read_excel(uploaded_file)
                missing = [c for c in REQUIRED_COLS if c not in df_uploaded.columns]
                if not missing:
                    st.session_state.df = df_uploaded[REQUIRED_COLS].copy()
                    st.success("✅ File Excel berhasil dimuat!")
                else:
                    st.error(
                        f"❌ Kolom kurang: {', '.join(missing)}. "
                        f"Kolom wajib: {', '.join(REQUIRED_COLS)}"
                    )
            except Exception as exc:
                st.error(f"Error membaca file Excel: {exc}")

    with col_down:
        geom_excel = df_to_excel_bytes(st.session_state.df, sheet_name="Data Saluran")
        st.download_button(
            label="💾 Simpan Data Geometri ke Excel (.xlsx)",
            data=geom_excel,
            file_name="Data_Geometri_Saluran.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )

    st.divider()
    st.subheader("Edit Geometri Saluran")
    st.info("💡 Klik tombol **'JALANKAN SIMULASI'** di Sidebar setelah mengubah data atau parameter.")
    edited_df = st.data_editor(st.session_state.df, num_rows="dynamic", use_container_width=True)
    st.session_state.df = edited_df

# --- PERHITUNGAN (HANYA DIJALANKAN SAAT KLIK TOMBOL RUN) ---
if run_btn:
    with st.spinner("Sedang menghitung profil muka air..."):
        try:
            all_nodes = build_nodes_from_df(
                st.session_state.df,
                step_m=step_m,
                n_val=n_input,
                q_val=q_global,
            )
            res_nodes = calculate_profiles(
                all_nodes,
                boundary_down=h_hilir,
                v_limit=v_max_input,
            )
            res_df = pd.DataFrame(res_nodes)

            st.session_state.result_nodes = res_nodes
            st.session_state.result_df = res_df
            st.session_state.last_run_meta = {
                "material": material,
                "n": n_input,
                "v_max": v_max_input,
                "Q": q_global,
                "h_hilir": h_hilir,
                "nodes": len(res_df),
            }
            st.success(f"✅ Perhitungan selesai ({len(res_df)} node unik, 0 duplikat STA).")
        except Exception as exc:
            st.error(f"Terjadi kesalahan perhitungan: {exc}")

with tab2:
    if st.session_state.result_df is not None:
        res_df = st.session_state.result_df
        meta = st.session_state.last_run_meta
        if meta:
            st.caption(
                f"Hasil simulasi aktif: {meta['material']} | n={meta['n']:.4f} | "
                f"V_max={meta['v_max']:.2f} m/s | Q={meta['Q']:.3f} m³/s | "
                f"y_hilir={meta['h_hilir']:.2f} m | {meta['nodes']} node"
            )

        col_l, col_r = st.columns([2, 1])

        with col_l:
            st.subheader("Profil Memanjang (Long Section)")
            fig, ax = plt.subplots(figsize=(10, 4.2))
            ax.plot(res_df["x"], res_df["z"], color="saddlebrown", lw=2.5, label="Dasar Saluran")
            ax.plot(res_df["x"], res_df["ws"], color="dodgerblue", lw=2, label="Muka Air (y_sub)")
            ax.plot(res_df["x"], res_df["egl"], color="crimson", ls=":", lw=1.2, label="Garis Energi (EGL)")
            ax.plot(res_df["x"], res_df["bank_elev"], color="black", ls="--", label="Puncak Tanggul")
            ax.fill_between(res_df["x"], res_df["z"], res_df["ws"], color="skyblue", alpha=0.3)
            ax.set_xlabel("STA (m)")
            ax.set_ylabel("Elevasi (m)")
            ax.grid(True, linestyle=":", alpha=0.6)
            ax.legend()
            st.pyplot(fig)
            plt.close(fig)

        with col_r:
            st.subheader("Status KP-03")
            status_counts = res_df["compliance_status"].value_counts()
            st.write(status_counts)
            if "BAHAYA" in status_counts:
                st.error("⚠️ Ada segmen saluran yang tidak memenuhi kriteria KP-03!")
            elif "WARNING" in status_counts:
                st.warning("⚠️ Ada potensi pengendapan (V < 0.60 m/s).")
            else:
                st.success("✅ Seluruh segmen aman sesuai KP-03.")

        disp_cols = [
            "x",
            "z",
            "yn",
            "yc",
            "y_final",
            "ws",
            "v",
            "fr",
            "freeboard",
            "compliance_status",
            "compliance_msg",
        ]
        st.dataframe(
            res_df[disp_cols].style.highlight_max(axis=0, subset=["v", "fr", "freeboard"]),
            use_container_width=True,
        )
    else:
        st.info("👋 Silakan klik tombol **'JALANKAN SIMULASI'** di Sidebar untuk melihat hasil analisis.")

with tab3:
    if st.session_state.result_nodes is not None and st.session_state.result_df is not None:
        st.subheader("📥 Download Hasil Pekerjaan")
        c1, c2, c3 = st.columns(3)

        res_nodes = st.session_state.result_nodes
        res_df = st.session_state.result_df

        with c1:
            scr_long = generate_cad_script(res_nodes, mode="LONG", scale_v=v_scale)
            st.download_button(
                "📐 AutoCAD Long Section (.scr)",
                scr_long,
                "LongSection_Design_v4.scr",
                "text/plain",
            )
            st.caption(f"Skala vertikal {v_scale:.1f}x — gunakan perintah 'SCRIPT' di AutoCAD.")

        with c2:
            scr_cross = generate_cad_script(
                res_nodes,
                mode="CROSS",
                cs_interval_m=cs_interval_m,
                cs_scale_v=1.0,
            )
            st.download_button(
                "📐 AutoCAD Cross Section (.scr)",
                scr_cross,
                "CrossSection_Design_v4.scr",
                "text/plain",
            )
            st.caption(f"Interval tiap {cs_interval_m:.0f} m lengkap dengan muka air & label STA.")

        with c3:
            export_cols = [
                "x",
                "z",
                "slope_bed",
                "yn",
                "yc",
                "y_final",
                "ws",
                "egl",
                "v",
                "fr",
                "freeboard",
                "compliance_status",
                "compliance_msg",
            ]
            excel_bytes = df_to_excel_bytes(res_df[export_cols], sheet_name="HASIL_HIDROLIKA")
            st.download_button(
                "💾 Laporan Excel (.xlsx)",
                excel_bytes,
                "Laporan_Teknis_Irigasi_v4.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
    else:
        st.info("👋 Hasil belum tersedia. Klik **'JALANKAN SIMULASI'** terlebih dahulu.")

st.divider()
st.markdown(
    "💡 **Tips:** Untuk akurasi penuh, pastikan elevasi & kedalaman air hilir sesuai data ukur muka air lapangan."
)
