import io
import json
import math
from datetime import datetime

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
from scipy.interpolate import interp1d
from scipy.optimize import brentq

# =========================================================
# 1. KONFIGURASI HALAMAN & THEME
# =========================================================
G = 9.81  # Percepatan gravitasi (m/s^2)

st.set_page_config(page_title="JIAT Smart HEC-RAS Ultimate v2", layout="wide")

st.markdown(
    """
    <style>
    .report-text { font-family: 'Arial', sans-serif; font-size: 14px; }
    .stTabs [data-baseweb="tab-list"] { gap: 10px; }
    .stTabs [data-baseweb="tab"] {
        background-color: #f0f2f6;
        border-radius: 5px;
        padding: 8px 14px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# =========================================================
# 2. FUNGSI STANDARISASI & VALIDASI DATA
# =========================================================
def clean_df(df: pd.DataFrame) -> pd.DataFrame:
    """Membersihkan nama kolom dari spasi berlebih dan mengubah ke UPPERCASE."""
    df_clean = df.copy()
    df_clean.columns = df_clean.columns.astype(str).str.strip().str.upper()
    return df_clean


def require_columns(df: pd.DataFrame, required_cols: list[str], label_file: str) -> None:
    """Memvalidasi keberadaan kolom wajib agar tidak terjadi KeyError tanpa konteks."""
    missing = [c for c in required_cols if c not in df.columns]
    if missing:
        raise ValueError(
            f"File {label_file} kekurangan kolom wajib: {missing}. "
            f"Kolom tersedia: {list(df.columns)}"
        )


def load_tabular_file(uploaded_file) -> pd.DataFrame:
    """Membaca file CSV/XLSX secara aman."""
    name = uploaded_file.name.lower()
    if name.endswith((".xlsx", ".xls")):
        return clean_df(pd.read_excel(uploaded_file))
    elif name.endswith(".csv"):
        return clean_df(pd.read_csv(uploaded_file))
    raise ValueError(f"Format file tidak didukung: {uploaded_file.name}")


def recommend_freeboard_kp07(Q: float) -> float:
    """
    Tinggi jagaan (freeboard) minimum saluran tanah/pasangan berdasarkan
    referensi praktis KP-03 / KP-07 berdasarkan kapasitas debit Q (m^3/s).
    User tetap dapat menyesuaikan nilainya secara manual di sidebar.
    """
    if Q <= 0.5:
        return 0.40
    elif Q <= 1.5:
        return 0.50
    elif Q <= 5.0:
        return 0.60
    elif Q <= 10.0:
        return 0.75
    return 1.00


# =========================================================
# 3. SOLVER HIDROLIKA MANNING (BRENTQ - STABIL & TERBATAS)
# =========================================================
def solve_manning(Q: float, b: float, m: float, n: float, S: float) -> dict:
    """
    Menghitung parameter aliran seragam (uniform flow) penampang trapesium
    dengan rumus Manning menggunakan metode brentq (aman dari y < 0).

    Satuan:
        Q : m^3/s
        b : m
        m : - (kemiringan talud horizontal terhadap 1 vertikal)
        n : - (koefisien kekasaran Manning)
        S : m/m (kemiringan memanjang dasar saluran)
    """
    empty_res = {
        "yn": np.nan,
        "A": np.nan,
        "P": np.nan,
        "R": np.nan,
        "T": np.nan,
        "D": np.nan,
        "V": np.nan,
        "Fr": np.nan,
        "status": "❌ Input Tidak Valid",
        "error": None,
    }

    if any(pd.isna(v) for v in (Q, b, m, n, S)):
        empty_res["error"] = "Terdapat parameter kosong/NaN."
        return empty_res
    if Q <= 0:
        empty_res["error"] = f"Debit Q harus > 0 m^3/s (diterima: {Q})."
        return empty_res
    if n <= 0:
        empty_res["error"] = f"Kekasaran Manning n harus > 0 (diterima: {n})."
        return empty_res
    if b < 0 or m < 0 or (b == 0 and m == 0):
        empty_res["error"] = f"Dimensi b={b} m dan m={m} tidak membentuk penampang valid."
        return empty_res
    if S <= 1e-6:
        empty_res["status"] = "⚠️ Genangan / Sangat Datar (S <= 1e-6)"
        empty_res["error"] = f"Slope S={S:.6f} m/m terlalu kecil untuk solver Manning seragam."
        return empty_res

    def manning_residual(y: float) -> float:
        A_y = (b + m * y) * y
        P_y = b + 2.0 * y * math.sqrt(1.0 + m * m)
        R_y = A_y / P_y
        return (1.0 / n) * A_y * (R_y ** (2.0 / 3.0)) * (S ** 0.5) - Q

    try:
        y_low = 1e-6
        y_high = 5.0
        f_low = manning_residual(y_low)
        f_high = manning_residual(y_high)

        # Perluas batas atas secara adaptif jika debit sangat besar atau slope sangat kecil
        while f_high < 0 and y_high < 100.0:
            y_high *= 2.0
            f_high = manning_residual(y_high)

        if f_low * f_high > 0:
            empty_res["status"] = "❌ Solver Tidak Konvergen"
            empty_res["error"] = (
                f"Tidak ditemukan akar yn pada rentang [{y_low}, {y_high}] m "
                f"untuk Q={Q} m^3/s, S={S:.6f} m/m."
            )
            return empty_res

        yn = float(brentq(manning_residual, y_low, y_high, xtol=1e-7, maxiter=200))
        A = (b + m * yn) * yn
        P = b + 2.0 * yn * math.sqrt(1.0 + m * m)
        R = A / P
        T = b + 2.0 * m * yn
        D = A / T
        V = Q / A
        Fr = V / math.sqrt(G * D)

        if Fr >= 1.10:
            status = "⚠️ Super-Kritis (Perlu Peredam/Terjunan)"
        elif Fr >= 0.90:
            status = "⚡ Kritis (Gelombang Tidak Stabil)"
        else:
            status = "✅ Sub-Kritis (Aman)"

        return {
            "yn": yn,
            "A": A,
            "P": P,
            "R": R,
            "T": T,
            "D": D,
            "V": V,
            "Fr": Fr,
            "status": status,
            "error": None,
        }
    except Exception as exc:
        empty_res["status"] = "❌ Error Solver"
        empty_res["error"] = str(exc)
        return empty_res


# =========================================================
# 4. ENGINE DISTRIBUSI ELEVASI & TERJUNAN
# =========================================================
def compute_channel_profile(
    df_g: pd.DataFrame,
    df_t: pd.DataFrame,
    s_awal: float,
    e_awal: float,
    s_akhir: float,
    e_akhir: float,
    Q: float,
    b: float,
    m: float,
    n: float,
    freeboard: float,
    s_min: float = 0.0005,
    step_m: float = 25.0,
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """
    Menghitung profil memanjang saluran dengan kompensasi penuh tinggi terjunan.
    Rumus kemiringan efektif seragam:
        S_eff = ((e_awal - e_akhir) - sum(drop_dalam_rentang)) / (s_akhir - s_awal)
    """
    if s_akhir <= s_awal:
        raise ValueError(f"STA Akhir ({s_akhir} m) harus lebih besar dari STA Awal ({s_awal} m).")
    if step_m <= 0:
        raise ValueError("Interval STA (step) harus > 0 m.")

    require_columns(
        df_g,
        ["STA AWAL (M)", "ELEV AWAL (M)", "STA AKHIR (M)", "ELEV AKHIR (M)"],
        "Data Tanah",
    )
    require_columns(df_t, ["STA", "TERJUNAN (M)"], "Data Terjunan")

    L_total = s_akhir - s_awal

    # Interpolasi elevasi tanah asli
    df_pts = (
        pd.concat(
            [
                df_g[["STA AWAL (M)", "ELEV AWAL (M)"]].rename(
                    columns={"STA AWAL (M)": "STA", "ELEV AWAL (M)": "Z"}
                ),
                df_g[["STA AKHIR (M)", "ELEV AKHIR (M)"]].rename(
                    columns={"STA AKHIR (M)": "STA", "ELEV AKHIR (M)": "Z"}
                ),
            ],
            ignore_index=True,
        )
        .dropna(subset=["STA", "Z"])
        .groupby("STA", as_index=False)["Z"]
        .mean()
        .sort_values("STA")
    )

    if len(df_pts) < 2:
        raise ValueError("Data Tanah harus memiliki minimal 2 titik STA unik untuk interpolasi.")

    get_z_ground = interp1d(df_pts["STA"], df_pts["Z"], kind="linear", fill_value="extrapolate")

    # Bersihkan & agregasi data terjunan (hanya yang berada dalam rentang (s_awal, s_akhir])
    df_t_clean = df_t[["STA", "TERJUNAN (M)"]].copy()
    df_t_clean["STA"] = pd.to_numeric(df_t_clean["STA"], errors="coerce")
    df_t_clean["TERJUNAN (M)"] = pd.to_numeric(df_t_clean["TERJUNAN (M)"], errors="coerce").fillna(0.0)
    df_t_clean = df_t_clean.dropna(subset=["STA"])

    df_t_in = (
        df_t_clean[(df_t_clean["STA"] > s_awal) & (df_t_clean["STA"] <= s_akhir) & (df_t_clean["TERJUNAN (M)"] > 0)]
        .groupby("STA", as_index=False)["TERJUNAN (M)"]
        .sum()
        .sort_values("STA")
    )
    drop_map = dict(zip(df_t_in["STA"], df_t_in["TERJUNAN (M)"]))
    ignored_drops = len(df_t_clean) - len(
        df_t_clean[(df_t_clean["STA"] > s_awal) & (df_t_clean["STA"] <= s_akhir)]
    )

    total_drop = float(df_t_in["TERJUNAN (M)"].sum()) if not df_t_in.empty else 0.0
    total_head = e_awal - e_akhir
    available_head = total_head - total_drop
    s_eff = available_head / L_total

    warnings = []
    if ignored_drops > 0:
        warnings.append(
            f"Terdapat {ignored_drops} baris terjunan di luar rentang ({s_awal}, {s_akhir}] m yang diabaikan."
        )

    if available_head < 0:
        warnings.append(
            f"Total tinggi terjunan ({total_drop:.3f} m) MELEBIHI beda tinggi total "
            f"({total_head:.3f} m). Elevasi akhir desain akan lebih rendah dari target ({e_akhir:.3f} m)."
        )
        slope_use = s_min
    elif s_eff < s_min:
        warnings.append(
            f"Slope efektif ({s_eff:.6f} m/m) lebih landai dari slope minimum ({s_min:.6f} m/m). "
            f"Pertimbangkan mengurangi total terjunan agar tercapai elevasi akhir {e_akhir:.3f} m."
        )
        slope_use = s_eff
    else:
        slope_use = s_eff

    # Susun titik kontrol unik terurut
    control_stas = sorted(set([float(s_awal)] + [float(s) for s in drop_map.keys()] + [float(s_akhir)]))

    # Hitung hidrolika per segmen (uniform Q, b, m, n atau bisa diperluas per-segmen)
    hydro = solve_manning(Q, b, m, n, slope_use)
    if hydro["error"]:
        warnings.append(f"Catatan Solver Manning: {hydro['error']}")

    res_det = []
    res_seg = []
    curr_z = float(e_awal)

    for i in range(len(control_stas) - 1):
        s1 = control_stas[i]
        s2 = control_stas[i + 1]
        L_seg = s2 - s1
        if L_seg <= 1e-9:
            continue

        z_end_before_drop = curr_z - slope_use * L_seg
        drop_val = float(drop_map.get(s2, 0.0))
        z_end_after_drop = z_end_before_drop - drop_val

        res_seg.append(
            {
                "SEGMEN": i + 1,
                "STA_AWAL (m)": round(s1, 3),
                "STA_AKHIR (m)": round(s2, 3),
                "PANJANG_L (m)": round(L_seg, 3),
                "ELEV_AWAL (m)": round(curr_z, 3),
                "ELEV_AKHIR_SBLM_TERJUN (m)": round(z_end_before_drop, 3),
                "TERJUNAN_UJUNG (m)": round(drop_val, 3),
                "SLOPE_I (m/m)": round(slope_use, 6),
                "Q (m3/s)": round(Q, 4),
                "b (m)": round(b, 3),
                "m": round(m, 3),
                "n": round(n, 4),
                "yn (m)": round(hydro["yn"], 3) if pd.notna(hydro["yn"]) else np.nan,
                "FREEBOARD_w (m)": round(freeboard, 3),
                "H_TOTAL (m)": round(hydro["yn"] + freeboard, 3) if pd.notna(hydro["yn"]) else np.nan,
                "A (m2)": round(hydro["A"], 3) if pd.notna(hydro["A"]) else np.nan,
                "P (m)": round(hydro["P"], 3) if pd.notna(hydro["P"]) else np.nan,
                "R (m)": round(hydro["R"], 3) if pd.notna(hydro["R"]) else np.nan,
                "V (m/s)": round(hydro["V"], 3) if pd.notna(hydro["V"]) else np.nan,
                "Fr": round(hydro["Fr"], 3) if pd.notna(hydro["Fr"]) else np.nan,
                "STATUS": hydro["status"],
            }
        )

        # Titik-titik per interval step_m (selalu memuat ujung s1 dan s2)
        n_steps = max(1, int(math.ceil(L_seg / step_m)))
        stas_seg = np.linspace(s1, s2, n_steps + 1)

        for idx_pt, st_val in enumerate(stas_seg):
            # Hindari duplikasi titik awal segmen jika segmen sebelumnya sudah mencatat pasca-terjunan di STA sama
            if i > 0 and idx_pt == 0:
                continue

            z_d = curr_z - slope_use * (st_val - s1)
            z_g = float(get_z_ground(st_val))
            w_l = z_d + hydro["yn"] if pd.notna(hydro["yn"]) else np.nan
            tipe = "SEBELUM_TERJUNAN" if (drop_val > 0 and idx_pt == len(stas_seg) - 1) else "SALURAN"

            res_det.append(
                {
                    "STA (m)": round(float(st_val), 3),
                    "TITIK_TIPE": tipe,
                    "ELEV_TANAH (m)": round(z_g, 3),
                    "ELEV_DESAIN (m)": round(z_d, 3),
                    "MUKA_AIR (m)": round(w_l, 3) if pd.notna(w_l) else np.nan,
                    "GALIAN_TIMBUNAN (m)": round(z_g - z_d, 3),
                    "SLOPE_I (m/m)": round(slope_use, 6),
                    "yn (m)": round(hydro["yn"], 3) if pd.notna(hydro["yn"]) else np.nan,
                    "V (m/s)": round(hydro["V"], 3) if pd.notna(hydro["V"]) else np.nan,
                    "Fr": round(hydro["Fr"], 3) if pd.notna(hydro["Fr"]) else np.nan,
                    "STATUS": hydro["status"],
                }
            )

        # Jika ada terjunan di s2, tambahkan titik pasca-terjunan agar garis vertikal tercetak di grafik & SCR
        if drop_val > 0:
            z_g_s2 = float(get_z_ground(s2))
            w_l_after = z_end_after_drop + hydro["yn"] if pd.notna(hydro["yn"]) else np.nan
            res_det.append(
                {
                    "STA (m)": round(float(s2), 3),
                    "TITIK_TIPE": "SESUDAH_TERJUNAN",
                    "ELEV_TANAH (m)": round(z_g_s2, 3),
                    "ELEV_DESAIN (m)": round(z_end_after_drop, 3),
                    "MUKA_AIR (m)": round(w_l_after, 3) if pd.notna(w_l_after) else np.nan,
                    "GALIAN_TIMBUNAN (m)": round(z_g_s2 - z_end_after_drop, 3),
                    "SLOPE_I (m/m)": round(slope_use, 6),
                    "yn (m)": round(hydro["yn"], 3) if pd.notna(hydro["yn"]) else np.nan,
                    "V (m/s)": round(hydro["V"], 3) if pd.notna(hydro["V"]) else np.nan,
                    "Fr": round(hydro["Fr"], 3) if pd.notna(hydro["Fr"]) else np.nan,
                    "STATUS": hydro["status"],
                }
            )

        curr_z = z_end_after_drop

    meta = {
        "L_total": L_total,
        "total_head": total_head,
        "total_drop": total_drop,
        "available_head": available_head,
        "slope_global_tanpa_drop": total_head / L_total,
        "slope_efektif": slope_use,
        "elev_akhir_aktual": curr_z,
        "selisih_target_akhir": curr_z - e_akhir,
        "hydro": hydro,
        "freeboard": freeboard,
        "warnings": warnings,
    }
    return pd.DataFrame(res_seg), pd.DataFrame(res_det), meta


# =========================================================
# 5. GENERATOR SKRIP AUTOCAD (.SCR) STANDAR BWMS / KP-07
# =========================================================
def _scr_layer_cmd(name: str, color_aci: int) -> str:
    return f"._-LAYER _M {name} _C {color_aci} {name} \n"


def generate_scr_long(
    df_final: pd.DataFrame,
    s_hor: float,
    s_ver: float,
    include_ground: bool = True,
    include_water: bool = True,
) -> str:
    """
    Membuat skrip AutoCAD (.scr) untuk Profil Memanjang (Long Section).
    Distorsi vertikal = s_hor / s_ver (contoh: H 1:1000, V 1:100 -> faktor 10x).
    """
    if s_hor <= 0 or s_ver <= 0:
        raise ValueError("Skala horizontal dan vertikal harus > 0.")

    v_factor = float(s_hor) / float(s_ver)
    lines = [
        "; === JIAT Smart HEC-RAS Ultimate v2 - Long Section ===",
        "; Distorsi Vertikal: " + f"{v_factor:.2f}x (H 1:{s_hor:.0f}, V 1:{s_ver:.0f})",
        "._OSMODE 0",
        _scr_layer_cmd("DASAR_SALURAN", 5).rstrip("\n"),
    ]

    # Polyline Dasar Saluran
    lines.append("._CLAYER DASAR_SALURAN")
    lines.append("._PLINE")
    for _, row in df_final.iterrows():
        x = float(row["STA (m)"])
        y = float(row["ELEV_DESAIN (m)"]) * v_factor
        lines.append(f"{x:.3f},{y:.3f}")
    lines.append("")

    # Polyline Tanah Asli
    if include_ground:
        lines.append(_scr_layer_cmd("TANAH_ASLI", 30).rstrip("\n"))
        lines.append("._CLAYER TANAH_ASLI")
        lines.append("._PLINE")
        for _, row in df_final.iterrows():
            if row["TITIK_TIPE"] == "SESUDAH_TERJUNAN":
                continue
            x = float(row["STA (m)"])
            y = float(row["ELEV_TANAH (m)"]) * v_factor
            lines.append(f"{x:.3f},{y:.3f}")
        lines.append("")

    # Polyline Muka Air
    if include_water and df_final["MUKA_AIR (m)"].notna().any():
        lines.append(_scr_layer_cmd("MUKA_AIR", 4).rstrip("\n"))
        lines.append("._CLAYER MUKA_AIR")
        lines.append("._PLINE")
        for _, row in df_final.dropna(subset=["MUKA_AIR (m)"]).iterrows():
            x = float(row["STA (m)"])
            y = float(row["MUKA_AIR (m)"]) * v_factor
            lines.append(f"{x:.3f},{y:.3f}")
        lines.append("")

    lines.append("._ZOOM _E")
    return "\n".join(lines) + "\n"


def generate_scr_cross(
    b: float,
    yn: float,
    freeboard: float,
    m: float,
    z_dasar: float = 0.0,
    sta_label: str = "STA 0+000",
    scale_equal: bool = True,
    s_hor: float = 100.0,
    s_ver: float = 100.0,
) -> str:
    """
    Membuat skrip AutoCAD (.scr) untuk Potongan Melintang Trapesium (Cross Section)
    lengkap dengan garis muka air (yn) dan tinggi jagaan (freeboard).
    Default skala normal 1:1 (scale_equal=True).
    """
    if pd.isna(yn) or yn <= 0:
        raise ValueError("Tinggi air normal (yn) tidak valid untuk menggambar Cross Section.")
    h_total = yn + freeboard
    v_factor = 1.0 if scale_equal else (float(s_hor) / float(s_ver))

    y_bawah = z_dasar * v_factor
    y_air = (z_dasar + yn) * v_factor
    y_atas = (z_dasar + h_total) * v_factor

    x_kiri_bawah = -b / 2.0
    x_kanan_bawah = b / 2.0
    x_kiri_air = -(b / 2.0 + m * yn)
    x_kanan_air = b / 2.0 + m * yn
    x_kiri_atas = -(b / 2.0 + m * h_total)
    x_kanan_atas = b / 2.0 + m * h_total

    text_h = max(0.12, h_total * 0.08)

    lines = [
        f"; === Cross Section {sta_label} | b={b:.2f}m, yn={yn:.2f}m, w={freeboard:.2f}m, m={m:.2f} ===",
        "._OSMODE 0",
        _scr_layer_cmd("CROSS_SALURAN", 7).rstrip("\n"),
        "._CLAYER CROSS_SALURAN",
        "._PLINE",
        f"{x_kiri_atas:.3f},{y_atas:.3f}",
        f"{x_kiri_bawah:.3f},{y_bawah:.3f}",
        f"{x_kanan_bawah:.3f},{y_bawah:.3f}",
        f"{x_kanan_atas:.3f},{y_atas:.3f}",
        "",
        _scr_layer_cmd("MUKA_AIR", 4).rstrip("\n"),
        "._CLAYER MUKA_AIR",
        "._LINE",
        f"{x_kiri_air:.3f},{y_air:.3f}",
        f"{x_kanan_air:.3f},{y_air:.3f}",
        "",
        _scr_layer_cmd("LABEL_CROSS", 2).rstrip("\n"),
        "._CLAYER LABEL_CROSS",
        f"._-TEXT _J _MC {0.0:.3f},{y_atas + text_h * 2.0:.3f} {text_h:.3f} 0 {sta_label} (b={b:.2f}m, yn={yn:.2f}m, w={freeboard:.2f}m, m={m:.2f})",
        "._ZOOM _E",
    ]
    return "\n".join(lines) + "\n"


# =========================================================
# 6. EXPORT LAPORAN EXCEL & HTML (SIAP CETAK PDF)
# =========================================================
def build_excel_bytes(df_seg: pd.DataFrame, df_det: pd.DataFrame, meta: dict) -> bytes:
    """Membuat workbook Excel multi-sheet dengan lebar kolom rapi."""
    buffer = io.BytesIO()
    df_meta = pd.DataFrame(
        [
            ("Panjang Total Saluran (m)", round(meta["L_total"], 3)),
            ("Beda Tinggi Total (m)", round(meta["total_head"], 3)),
            ("Total Tinggi Terjunan (m)", round(meta["total_drop"], 3)),
            ("Sisa Beda Tinggi untuk Kemiringan (m)", round(meta["available_head"], 3)),
            ("Slope Global Tanpa Terjunan (m/m)", round(meta["slope_global_tanpa_drop"], 6)),
            ("Slope Efektif Terkompensasi (m/m)", round(meta["slope_efektif"], 6)),
            ("Elevasi Akhir Aktual (m)", round(meta["elev_akhir_aktual"], 3)),
            ("Selisih terhadap Target Akhir (m)", round(meta["selisih_target_akhir"], 4)),
            ("Tinggi Jagaan / Freeboard (m)", round(meta["freeboard"], 3)),
        ],
        columns=["PARAMETER", "NILAI"],
    )

    with pd.ExcelWriter(buffer, engine="xlsxwriter") as writer:
        df_meta.to_excel(writer, sheet_name="RINGKASAN_PROYEK", index=False)
        df_seg.to_excel(writer, sheet_name="RINGKASAN_SEGMEN", index=False)
        df_det.to_excel(writer, sheet_name="DATA_DETAIL", index=False)

        for sheet_name, df_sheet in [
            ("RINGKASAN_PROYEK", df_meta),
            ("RINGKASAN_SEGMEN", df_seg),
            ("DATA_DETAIL", df_det),
        ]:
            ws = writer.sheets[sheet_name]
            for col_idx, col_name in enumerate(df_sheet.columns):
                max_len = max(
                    len(str(col_name)),
                    df_sheet[col_name].astype(str).map(len).max() if not df_sheet.empty else 10,
                )
                ws.set_column(col_idx, col_idx, min(max_len + 3, 38))

    return buffer.getvalue()


def build_html_report(df_seg: pd.DataFrame, df_det: pd.DataFrame, meta: dict) -> str:
    """Membuat laporan HTML siap cetak (Ctrl+P -> Save as PDF)."""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    warn_html = ""
    if meta["warnings"]:
        items = "".join(f"<li>{w}</li>" for w in meta["warnings"])
        warn_html = f"<div style='background:#fff4e5;border-left:4px solid #ff9800;padding:10px;margin:12px 0;'><strong>Catatan Validasi:</strong><ul>{items}</ul></div>"

    return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<title>Laporan Desain Hidrolika - JIAT Smart HEC-RAS Ultimate v2</title>
<style>
  body {{ font-family: Arial, sans-serif; margin: 24px; color: #222; }}
  h1, h2 {{ color: #0b4f6c; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 11px; margin-bottom: 18px; }}
  th, td {{ border: 1px solid #ccc; padding: 5px 7px; text-align: right; }}
  th {{ background: #eef4f7; text-align: center; }}
  td:nth-child(2), th:nth-child(2) {{ text-align: left; }}
  @media print {{ button {{ display: none; }} }}
</style>
</head>
<body>
  <button onclick="window.print()" style="padding:8px 14px;cursor:pointer;margin-bottom:12px;">Cetak / Simpan PDF</button>
  <h1>Laporan Perhitungan Hidrolika Saluran</h1>
  <p>Dicetak: {now_str} | Metode: Persamaan Manning (Solver brentq) | Standar Referensi: KP-03 / KP-07</p>
  {warn_html}
  <h2>1. Ringkasan Boundary & Terjunan</h2>
  <ul>
    <li>Panjang Total Saluran: <strong>{meta['L_total']:.2f} m</strong></li>
    <li>Beda Tinggi Total: <strong>{meta['total_head']:.3f} m</strong></li>
    <li>Total Tinggi Terjunan: <strong>{meta['total_drop']:.3f} m</strong></li>
    <li>Slope Efektif Terkompensasi: <strong>{meta['slope_efektif']:.6f} m/m</strong></li>
    <li>Elevasi Akhir Aktual: <strong>{meta['elev_akhir_aktual']:.3f} m</strong> (selisih target: {meta['selisih_target_akhir']:.4f} m)</li>
  </ul>
  <h2>2. Ringkasan Hidrolika Per Segmen</h2>
  {df_seg.to_html(index=False)}
  <h2>3. Data Detail Profil Memanjang</h2>
  {df_det.to_html(index=False)}
</body>
</html>"""


# =========================================================
# 7. STATE MANAGEMENT & SIDEBAR
# =========================================================
DEFAULT_PARAMS = {
    "s_awal": 0.0,
    "e_awal": 320.0,
    "s_akhir": 1150.0,
    "e_akhir": 310.0,
    "s_min": 0.0005,
    "step_m": 25.0,
    "scale_h": 1000,
    "scale_v": 100,
}
for k, v in DEFAULT_PARAMS.items():
    if k not in st.session_state:
        st.session_state[k] = v

with st.sidebar:
    st.header("📂 Project & File (JSON)")
    project_payload = json.dumps(
        {k: st.session_state[k] for k in DEFAULT_PARAMS}, indent=2
    )
    st.download_button(
        "💾 Save Project (.json)",
        data=project_payload,
        file_name="jiat_project_config.json",
        mime="application/json",
    )
    uploaded_proj = st.file_uploader("📂 Open Project (.json)", type=["json"])
    if uploaded_proj is not None:
        try:
            loaded = json.loads(uploaded_proj.getvalue().decode("utf-8"))
            for k in DEFAULT_PARAMS:
                if k in loaded:
                    st.session_state[k] = loaded[k]
            st.success("Konfigurasi proyek berhasil dimuat.")
        except Exception as e:
            st.error(f"Gagal membaca file JSON: {e}")

    st.divider()
    st.header("⚙️ Boundary Condition")
    s_awal = st.number_input("STA Awal (m)", key="s_awal")
    e_awal = st.number_input("Elevasi Awal Dasar (m)", key="e_awal")
    s_akhir = st.number_input("STA Akhir (m)", key="s_akhir")
    e_akhir = st.number_input("Elevasi Akhir Dasar (m)", key="e_akhir")
    s_min = st.number_input(
        "Slope Minimum Teknis (m/m)",
        min_value=0.00001,
        max_value=0.1,
        format="%.5f",
        key="s_min",
    )
    step_m = st.number_input(
        "Interval Titik Profil (m)",
        min_value=1.0,
        max_value=200.0,
        key="step_m",
    )

    L_total_disp = s_akhir - s_awal
    if L_total_disp > 0:
        slope_global = (e_awal - e_akhir) / L_total_disp
        st.info(f"I-Global (tanpa terjunan): {slope_global:.6f} m/m")
    else:
        st.error("STA Akhir harus lebih besar dari STA Awal.")

    st.divider()
    st.header("📐 Skala Plot AutoCAD (Long)")
    scale_h = st.number_input("Skala Horizontal 1:", min_value=1, key="scale_h")
    scale_v = st.number_input("Skala Vertikal 1:", min_value=1, key="scale_v")
    cross_equal = st.checkbox("Cross Section skala normal 1:1 (Disarankan)", value=True)


# =========================================================
# 8. MAIN UI
# =========================================================
st.title("🌊 JIAT Smart HEC-RAS Ultimate v2")
st.caption("Solver Manning (brentq) • Kompensasi Terjunan • Output Lengkap • AutoCAD SCR (BWMS/KP-07)")

with st.expander("📥 Unduh Template CSV (Contoh Format Kolom)"):
    tpl_tanah = pd.DataFrame(
        [
            {
                "STA AWAL (M)": 0,
                "ELEV AWAL (M)": 320.5,
                "STA AKHIR (M)": 500,
                "ELEV AKHIR (M)": 316.0,
                "DEBIT Q (M3/S)": 0.17,
                "LEBAR B (M)": 0.60,
                "TALUD M": 1.0,
                "KEKASARAN N": 0.017,
            },
            {
                "STA AWAL (M)": 500,
                "ELEV AWAL (M)": 316.0,
                "STA AKHIR (M)": 1150,
                "ELEV AKHIR (M)": 310.8,
                "DEBIT Q (M3/S)": 0.17,
                "LEBAR B (M)": 0.60,
                "TALUD M": 1.0,
                "KEKASARAN N": 0.017,
            },
        ]
    )
    tpl_terjun = pd.DataFrame(
        [
            {"STA": 400, "TERJUNAN (M)": 2.0},
            {"STA": 850, "TERJUNAN (M)": 2.5},
        ]
    )
    c_t1, c_t2 = st.columns(2)
    with c_t1:
        st.download_button(
            "Download Template Data Tanah (.csv)",
            tpl_tanah.to_csv(index=False).encode("utf-8"),
            "template_tanah.csv",
            "text/csv",
        )
    with c_t2:
        st.download_button(
            "Download Template Terjunan (.csv)",
            tpl_terjun.to_csv(index=False).encode("utf-8"),
            "template_terjunan.csv",
            "text/csv",
        )

col_u1, col_u2 = st.columns(2)
with col_u1:
    f_tanah = st.file_uploader("Upload Data Tanah (XLSX / CSV)", type=["xlsx", "xls", "csv"])
with col_u2:
    f_terjun = st.file_uploader("Upload Data Terjunan (XLSX / CSV)", type=["xlsx", "xls", "csv"])

if f_tanah and f_terjun:
    try:
        df_g = load_tabular_file(f_tanah)
        df_t = load_tabular_file(f_terjun)

        require_columns(
            df_g,
            ["STA AWAL (M)", "ELEV AWAL (M)", "STA AKHIR (M)", "ELEV AKHIR (M)"],
            "Data Tanah",
        )
        require_columns(df_t, ["STA", "TERJUNAN (M)"], "Data Terjunan")

        # Parameter hidrolika default diambil dari baris pertama jika tersedia
        def get_param(col_name: str, fallback: float) -> float:
            if col_name in df_g.columns and pd.notna(df_g.iloc[0][col_name]):
                return float(df_g.iloc[0][col_name])
            return fallback

        st.subheader("🔧 Parameter Hidrolika Saluran")
        p1, p2, p3, p4, p5 = st.columns(5)
        with p1:
            Q_val = st.number_input("Debit Q (m³/s)", min_value=0.001, value=get_param("DEBIT Q (M3/S)", 0.17), format="%.4f")
        with p2:
            b_val = st.number_input("Lebar Dasar b (m)", min_value=0.0, value=get_param("LEBAR B (M)", 0.60), format="%.3f")
        with p3:
            m_val = st.number_input("Talud m (H:1V)", min_value=0.0, value=get_param("TALUD M", 1.0), format="%.2f")
        with p4:
            n_val = st.number_input("Kekasaran Manning n", min_value=0.005, value=get_param("KEKASARAN N", 0.017), format="%.4f")
        with p5:
            w_val = st.number_input(
                "Tinggi Jagaan w (m)",
                min_value=0.10,
                value=recommend_freeboard_kp07(Q_val),
                format="%.2f",
            )

        df_seg, df_final, meta = compute_channel_profile(
            df_g=df_g,
            df_t=df_t,
            s_awal=s_awal,
            e_awal=e_awal,
            s_akhir=s_akhir,
            e_akhir=e_akhir,
            Q=Q_val,
            b=b_val,
            m=m_val,
            n=n_val,
            freeboard=w_val,
            s_min=s_min,
            step_m=step_m,
        )

        for msg in meta["warnings"]:
            st.warning(f"⚠️ {msg}")

        h = meta["hydro"]
        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("Slope Efektif (m/m)", f"{meta['slope_efektif']:.6f}")
        k2.metric("Total Terjunan (m)", f"{meta['total_drop']:.2f}")
        k3.metric("Tinggi Air Normal yn (m)", f"{h['yn']:.3f}" if pd.notna(h["yn"]) else "NaN")
        k4.metric("Kecepatan V (m/s)", f"{h['V']:.3f}" if pd.notna(h["V"]) else "NaN")
        k5.metric("Froude Fr", f"{h['Fr']:.3f}" if pd.notna(h["Fr"]) else "NaN")

        st.success(f"Perhitungan selesai | Status Aliran: {h['status']}")

        tab_grafik, tab_data, tab_export = st.tabs(
            ["📊 Grafik Profil & Cross", "📑 Tabel Lengkap", "💾 Export Excel / SCR / Cetak"]
        )

        with tab_grafik:
            fig, ax = plt.subplots(figsize=(12, 4.5))
            df_tanah_plot = df_final[df_final["TITIK_TIPE"] != "SESUDAH_TERJUNAN"]
            ax.plot(df_tanah_plot["STA (m)"], df_tanah_plot["ELEV_TANAH (m)"], color="saddlebrown", label="Tanah Asli")
            ax.plot(df_final["STA (m)"], df_final["ELEV_DESAIN (m)"], color="navy", linewidth=2, label="Dasar Saluran")
            if df_final["MUKA_AIR (m)"].notna().any():
                ax.plot(
                    df_final["STA (m)"],
                    df_final["MUKA_AIR (m)"],
                    color="deepskyblue",
                    linestyle="--",
                    linewidth=1.5,
                    label="Muka Air (yn)",
                )
            ax.set_xlabel("STA (m)")
            ax.set_ylabel("Elevasi (m)")
            ax.set_title("Profil Memanjang Saluran (Long Section)")
            ax.grid(True, linestyle=":", alpha=0.6)
            ax.legend()
            st.pyplot(fig)
            plt.close(fig)

            # Pratinjau Cross Section
            if pd.notna(h["yn"]):
                h_tot = h["yn"] + w_val
                xs = [-(b_val / 2 + m_val * h_tot), -b_val / 2, b_val / 2, b_val / 2 + m_val * h_tot]
                ys = [h_tot, 0, 0, h_tot]
                xw = [-(b_val / 2 + m_val * h["yn"]), b_val / 2 + m_val * h["yn"]]
                yw = [h["yn"], h["yn"]]

                fig_c, ax_c = plt.subplots(figsize=(6, 3.2))
                ax_c.plot(xs, ys, color="black", linewidth=2, label="Dinding Saluran")
                ax_c.plot(xw, yw, color="dodgerblue", linestyle="--", linewidth=1.8, label=f"Muka Air (yn={h['yn']:.2f} m)")
                ax_c.set_aspect("equal")
                ax_c.set_title(f"Potongan Melintang (b={b_val:.2f} m, m={m_val:.2f}, w={w_val:.2f} m)")
                ax_c.set_xlabel("Lebar (m)")
                ax_c.set_ylabel("Tinggi (m)")
                ax_c.grid(True, linestyle=":", alpha=0.6)
                ax_c.legend()
                st.pyplot(fig_c)
                plt.close(fig_c)

        with tab_data:
            st.subheader("Ringkasan Hidrolika Per Segmen")
            st.dataframe(df_seg, use_container_width=True)
            st.subheader("Detail Profil Per STA")
            st.dataframe(df_final, use_container_width=True)

            if df_final["Fr"].dropna().ge(0.90).any():
                st.warning(
                    "⚠️ **Rekomendasi Teknik:** Terdeteksi aliran kritis/superkritis (Fr >= 0.90). "
                    "Tambahkan bangunan terjunan untuk memperlandai slope atau perlebar dasar saluran (b)."
                )

        with tab_export:
            st.subheader("🚀 AutoCAD Script (.SCR) Standar BWMS / KP-07")
            col_ex1, col_ex2 = st.columns(2)
            with col_ex1:
                scr_long = generate_scr_long(df_final, scale_h, scale_v, include_ground=True, include_water=True)
                st.download_button(
                    "📥 Download SCR Long Section",
                    scr_long,
                    "Long_Section_v2.scr",
                    "text/plain",
                )
            with col_ex2:
                if pd.notna(h["yn"]):
                    scr_cross = generate_scr_cross(
                        b=b_val,
                        yn=h["yn"],
                        freeboard=w_val,
                        m=m_val,
                        z_dasar=e_awal,
                        sta_label=f"STA {s_awal:.0f}",
                        scale_equal=cross_equal,
                        s_hor=scale_h,
                        s_ver=scale_v,
                    )
                    st.download_button(
                        "📥 Download SCR Cross Section (STA Awal)",
                        scr_cross,
                        "Cross_Section_v2.scr",
                        "text/plain",
                    )
                else:
                    st.info("SCR Cross Section tidak tersedia karena solver yn belum valid.")

            st.subheader("📑 Export Laporan")
            col_rp1, col_rp2 = st.columns(2)
            with col_rp1:
                excel_bytes = build_excel_bytes(df_seg, df_final, meta)
                st.download_button(
                    "💾 Download Full Data (Excel Multi-Sheet)",
                    excel_bytes,
                    "Hasil_Desain_HEC_RAS_v2.xlsx",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            with col_rp2:
                html_rep = build_html_report(df_seg, df_final, meta)
                st.download_button(
                    "🖨️ Download Laporan Siap Cetak (HTML → PDF)",
                    html_rep,
                    "Laporan_Hidrolika_v2.html",
                    "text/html",
                )

    except Exception as e:
        st.error(f"Terjadi Kesalahan: {e}")
        st.info(
            "Pastikan format kolom sesuai template: "
            "Tanah ['STA AWAL (M)', 'ELEV AWAL (M)', 'STA AKHIR (M)', 'ELEV AKHIR (M)'] | "
            "Terjunan ['STA', 'TERJUNAN (M)']."
        )
