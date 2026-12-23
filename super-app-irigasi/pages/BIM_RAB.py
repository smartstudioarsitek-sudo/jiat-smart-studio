import hashlib
import json
import math
from io import BytesIO

import pandas as pd
import streamlit as st

# --- 1. KONFIGURASI & STATE MANAGEMENT ---
st.set_page_config(page_title="Pro QS V.13: AHSP SDA Bengkulu", layout="wide", page_icon="🏗️")

if "data_proyek" not in st.session_state:
    st.session_state["data_proyek"] = []
if "loaded_json_hash" not in st.session_state:
    st.session_state["loaded_json_hash"] = None


# --- 2. LIBRARY AHSP & HARGA (DATABASE BENGKULU) ---
class AHSP_Engine:
    """
    Engine Analisa Harga Satuan Pekerjaan (AHSP) Bidang SDA.
    Catatan: Selalu cocokkan koefisien dengan SE Menteri PUPR terbaru
    yang berlaku (mis. SE No. 30/2025) sebelum dipakai untuk dokumen lelang resmi.
    """

    @staticmethod
    def get_analisa_detail(hsp_code: str, prices: dict) -> dict:
        """
        Mengembalikan rincian analisa dengan format item:
        (uraian, satuan, koefisien, harga_satuan)
        """
        u_pekerja = prices["u_pekerja"]
        u_tukang = prices["u_tukang"]
        u_mandor = prices["u_mandor"]
        p_semen = prices["p_semen"]
        p_pasir = prices["p_pasir"]
        p_batu = prices["p_batu"]
        p_split = prices["p_split"]
        p_besi = prices["p_besi"]
        p_kayu = prices["p_kayu"]
        p_paku = prices["p_paku"]
        p_kawat = prices["p_kawat"]
        p_minyak = prices["p_minyak"]

        if hsp_code == "T.06.a.1":
            items = [
                ("Pekerja", "OH", 0.750, u_pekerja),
                ("Mandor", "OH", 0.025, u_mandor),
            ]
            return {"kode": "T.06.a.1", "uraian": "1 m3 Galian Tanah Biasa (Manual)", "items": items}

        elif hsp_code == "T.14.a":
            items = [
                ("Pekerja", "OH", 0.330, u_pekerja),
                ("Mandor", "OH", 0.010, u_mandor),
            ]
            return {"kode": "T.14.a", "uraian": "1 m3 Timbunan Kembali Dipadatkan", "items": items}

        elif hsp_code == "T.15.a":
            items = [
                ("Pekerja", "OH", 2.000, u_pekerja),
                ("Mandor", "OH", 0.100, u_mandor),
            ]
            return {"kode": "T.15.a", "uraian": "1 m3 Bongkaran Pasangan", "items": items}

        elif hsp_code == "P.01.a":
            items = [
                ("Pekerja", "OH", 1.200, u_pekerja),
                ("Tukang Batu", "OH", 0.600, u_tukang),
                ("Mandor", "OH", 0.060, u_mandor),
                ("Batu Kali", "m3", 1.200, p_batu),
                ("Semen (PC)", "kg", 163.000, p_semen),
                ("Pasir Pasang", "m3", 0.520, p_pasir),
            ]
            return {"kode": "P.01.a (SDA)", "uraian": "1 m3 Pasangan Batu Camp. 1:4", "items": items}

        elif hsp_code == "P.04.e":
            items = [
                ("Pekerja", "OH", 0.300, u_pekerja),
                ("Tukang Batu", "OH", 0.150, u_tukang),
                ("Mandor", "OH", 0.015, u_mandor),
                ("Semen (PC)", "kg", 7.776, p_semen),
                ("Pasir Pasang", "m3", 0.024, p_pasir),
            ]
            return {"kode": "P.04.e", "uraian": "1 m2 Plesteran 1:3 + Acian", "items": items}

        elif hsp_code == "P.05.a":
            items = [
                ("Pekerja", "OH", 0.150, u_pekerja),
                ("Tukang Batu", "OH", 0.075, u_tukang),
                ("Mandor", "OH", 0.008, u_mandor),
                ("Semen (PC)", "kg", 6.000, p_semen),
                ("Pasir Pasang", "m3", 0.010, p_pasir),
            ]
            return {"kode": "P.05.a", "uraian": "1 m2 Siaran Camp. 1:2", "items": items}

        elif hsp_code == "B.05.a":
            items = [
                ("Pekerja", "OH", 1.650, u_pekerja),
                ("Tukang Batu", "OH", 0.275, u_tukang),
                ("Mandor", "OH", 0.083, u_mandor),
                ("Semen (PC)", "kg", 371.000, p_semen),
                ("Pasir Beton", "m3", 0.499, p_pasir),
                ("Split/Kerikil", "m3", 0.776, p_split),
            ]
            return {"kode": "B.05.a", "uraian": "1 m3 Beton Mutu K-225 (f'c 19.3 MPa)", "items": items}

        elif hsp_code == "B.17.a":
            items = [
                ("Pekerja", "OH", 0.007, u_pekerja),
                ("Tukang Besi", "OH", 0.007, u_tukang),
                ("Mandor", "OH", 0.0004, u_mandor),
                ("Besi Beton", "kg", 1.050, p_besi),
                ("Kawat Beton", "kg", 0.015, p_kawat),
            ]
            return {"kode": "B.17.a", "uraian": "1 kg Pembesian Besi Polos/Ulir", "items": items}

        elif hsp_code == "B.20.a":
            items = [
                ("Pekerja", "OH", 0.520, u_pekerja),
                ("Tukang Kayu", "OH", 0.260, u_tukang),
                ("Mandor", "OH", 0.026, u_mandor),
                ("Kayu Kelas III", "m3", 0.045, p_kayu),
                ("Paku", "kg", 0.300, p_paku),
                ("Minyak Bekisting", "liter", 0.100, p_minyak),
            ]
            return {"kode": "B.20.a", "uraian": "1 m2 Pasang Bekisting (Kayu Kls III)", "items": items}

        return {"kode": "N/A", "uraian": "Item Tidak Ditemukan", "items": []}

    @staticmethod
    def hitung_harga_satuan(hsp_code: str, prices: dict, overhead_pct: float) -> float:
        analisa = AHSP_Engine.get_analisa_detail(hsp_code, prices)
        total_dasar = sum(item[2] * item[3] for item in analisa["items"])
        return total_dasar * (1.0 + overhead_pct / 100.0)


# --- 3. LIBRARY PERHITUNGAN VOLUME (ENGINEERING CORE - V.13) ---
class Calculator:
    # 3.1 SALURAN BETON
    @staticmethod
    def hitung_beton_struktur(h, b, m, panjang, t_cm, dia, jarak_cm, lapis, waste, fc, fy, is_rehab):
        if h <= 0 or panjang <= 0 or jarak_cm <= 0 or t_cm <= 0 or dia <= 0:
            return {"vol_beton": 0.0, "rho_data": {"act": 0.0, "min": 0.0, "max": 0.0, "status": "DATA KOSONG / TIDAK VALID"}}

        gamma_air, selimut_mm = 9.81, 40.0
        t_mm = t_cm * 10.0
        jarak_mm = jarak_cm * 10.0  # Konversi cm -> mm
        d_eff = max(1.0, t_mm - selimut_mm - (dia / 2.0))

        Mu = 1.6 * (1.0 / 6.0) * gamma_air * (h ** 3)
        sisi_miring = h * math.sqrt(1.0 + m ** 2)
        t_rekom = max((Mu / (0.85 * 2000.0)) ** 0.5, sisi_miring / 12.0, 0.10) * 100.0

        As_per_meter = (1000.0 / jarak_mm) * (0.25 * math.pi * dia ** 2) * lapis
        rho_actual = As_per_meter / (1000.0 * d_eff)
        rho_min = 1.4 / fy if fy > 0 else 0.005
        beta1 = 0.85 if fc <= 28 else 0.65
        rho_max = 0.75 * ((0.85 * beta1 * fc / fy) * (600.0 / (600.0 + fy))) if fy > 0 else 0.025

        if rho_actual < rho_min:
            status_rho = "KURANG BESI"
        elif rho_actual > rho_max:
            status_rho = "BOROS BESI"
        else:
            status_rho = "AMAN"

        t_m = t_cm / 100.0
        vol_beton = (b + 2.0 * sisi_miring + 2.0 * t_m) * t_m * panjang
        lebar_bawah_galian = b + 2.0 * t_m * math.sqrt(1.0 + m ** 2) + 0.4
        tinggi_galian = h + t_m + 0.2
        lebar_atas_galian = lebar_bawah_galian + 2.0 * m * tinggi_galian
        vol_galian = 0.5 * (lebar_bawah_galian + lebar_atas_galian) * tinggi_galian * panjang

        return {
            "mu": Mu,
            "t_rekom": t_rekom,
            "rho_data": {"act": rho_actual, "min": rho_min, "max": rho_max, "status": status_rho},
            "vol_beton": vol_beton,
            "vol_galian": vol_galian,
            "vol_timbunan": max(0.0, (vol_galian - vol_beton) * 0.45),
            "berat_besi": (b + 2.0 * sisi_miring) * ((panjang * 100.0 / jarak_cm) + 1.0) * lapis * (0.006165 * dia ** 2) * 1.2 * (1.0 + waste / 100.0),
            "luas_bekisting": (2.0 * sisi_miring * panjang) * 2.0,
            "vol_bongkaran": vol_beton if is_rehab else 0.0,
        }

    # 3.2 SALURAN BATU
    @staticmethod
    def hitung_pasangan_batu(h, b, m, panjang, l_atas, l_bawah, t_lantai, is_rehab):
        if h <= 0 or panjang <= 0:
            return {"vol_batu": 0.0, "rho_data": None}
        vol_batu = ((((l_atas + l_bawah) / 2.0) * h) * 2.0 + (b * t_lantai)) * panjang
        vol_galian = vol_batu * 1.25
        return {
            "mu": 0.0,
            "t_rekom": 0.0,
            "rho_data": None,
            "vol_batu": vol_batu,
            "vol_galian": vol_galian,
            "vol_timbunan": max(0.0, (vol_galian - vol_batu) * 0.35),
            "luas_plester": ((2.0 * h * math.sqrt(1.0 + m ** 2)) + b) * panjang,
            "luas_siaran": (2.0 * l_atas) * panjang,
            "vol_bongkaran": vol_batu if is_rehab else 0.0,
        }

    # 3.3 BOX CULVERT
    @staticmethod
    def hitung_gorong_box_struktur(w, h, p, t_cm, dia, jarak_cm, fc, fy, is_rehab):
        if w <= 0 or h <= 0 or p <= 0 or t_cm <= 0 or jarak_cm <= 0 or dia <= 0:
            return {"vol_beton": 0.0, "t_rekom": 0.0, "rho_data": {"act": 0.0, "min": 0.0, "max": 0.0, "status": "DATA 0"}}

        t_m = t_cm / 100.0
        jarak_mm = jarak_cm * 10.0  # Konversi cm -> mm
        d_eff = max(1.0, (t_cm * 10.0) - 40.0 - (dia / 2.0))

        Mu = (1.0 / 10.0) * ((18.0 * 1.5) + 10.0) * ((w + t_m) ** 2)
        t_rekom = max((Mu / (0.85 * 2000.0)) ** 0.5 * 100.0, (w + t_m) / 12.0 * 100.0, 15.0)

        As_per_meter = (1000.0 / jarak_mm) * (0.25 * math.pi * dia ** 2) * 2.0
        rho_act = As_per_meter / (1000.0 * d_eff)
        rho_min = 1.4 / fy if fy > 0 else 0.0035
        rho_max = 0.025
        if rho_act < rho_min:
            status = "KURANG BESI"
        elif rho_act > rho_max:
            status = "BOROS BESI"
        else:
            status = "AMAN"

        vol_beton = ((w + 2.0 * t_m) * (h + 2.0 * t_m) * p) - (w * h * p)
        return {
            "mu": Mu,
            "t_rekom": t_rekom,
            "rho_data": {"act": rho_act, "min": rho_min, "max": rho_max, "status": status},
            "vol_beton": vol_beton,
            "vol_galian": vol_beton * 5.0,   # Pendekatan awal (taksiran)
            "vol_timbunan": vol_beton * 2.0, # Pendekatan awal (taksiran)
            "berat_besi": 2.0 * ((w + 2.0 * t_m) + (h + 2.0 * t_m)) * 2.0 * ((p * 100.0 / jarak_cm) + 1.0) * (0.006165 * dia ** 2) * 1.2,
            "luas_bekisting": (2.0 * w + 2.0 * h) * p,
            "vol_bongkaran": vol_beton if is_rehab else 0.0,
        }

    # 3.4 TERJUNAN USBR + STABILITAS
    @staticmethod
    def hitung_terjunan_usbr(Q, H_total, H_step, B, t_lantai, t_dinding, qa_tanah, mode_hemat, is_rehab):
        H_step = max(float(H_step), 0.1)
        B = max(float(B), 0.2)
        Q = max(float(Q), 0.01)
        H_total = max(float(H_total), 0.1)

        g = 9.81
        n_steps = math.ceil(H_total / H_step)
        H_real = H_total / n_steps
        q = Q / B
        V1 = math.sqrt(2.0 * g * H_real)
        y1 = q / V1
        Fr1 = V1 / math.sqrt(g * y1)
        y2 = 0.5 * y1 * (math.sqrt(1.0 + 8.0 * Fr1 ** 2) - 1.0)

        if Fr1 < 1.7:
            tipe_usbr, k_length = "Aliran Undular", 4.0
        elif Fr1 < 2.5:
            tipe_usbr, k_length = "USBR Tipe I", 5.0
        elif Fr1 <= 4.5:
            tipe_usbr, k_length = "USBR Tipe IV", 6.0
        else:
            if V1 < 18.0:
                tipe_usbr, k_length = "USBR Tipe III", 2.7
            else:
                tipe_usbr, k_length = "USBR Tipe II", 4.3

        L_kolam_standard = k_length * y2
        L_drop = 4.30 * H_real * ((q ** 2 / (g * H_real ** 3)) ** 0.27)

        is_hemat_active = bool(mode_hemat and (H_real <= 1.2))
        L_kolam_inter = 0.5 if is_hemat_active else L_kolam_standard
        if is_hemat_active:
            tipe_desain = "Mode Hemat (Kolam Hilir Saja)"
            catatan_hemat = ""
        elif mode_hemat and H_real > 1.2:
            tipe_desain = "Standard (Full USBR)"
            catatan_hemat = f"Mode Hemat otomatis nonaktif karena H_real={H_real:.2f} m > 1.20 m."
        else:
            tipe_desain = "Standard (Full USBR)"
            catatan_hemat = ""

        L_kolam_final = L_kolam_standard
        jml_inter = max(0, n_steps - 1)
        L_total_structure_linear = (jml_inter * (L_drop + L_kolam_inter)) + (1 * (L_drop + L_kolam_final))

        gamma_c, gamma_w = 24.0, 9.81
        L_final_segment = L_drop + L_kolam_final
        W_beton = L_final_segment * B * t_lantai * gamma_c
        W_air = 0.5 * (y1 + y2) * L_final_segment * B * gamma_w
        Total_Berat = W_beton + W_air

        head_hulu = y2 + (0.5 * H_real)
        Uplift_Force = 0.5 * (head_hulu + y2) * L_final_segment * B * gamma_w
        SF_uplift = Total_Berat / Uplift_Force if Uplift_Force > 0 else 99.0
        Tekanan_Netto = max(0.0, (Total_Berat - Uplift_Force) / (B * L_final_segment))

        status_uplift = "AMAN" if SF_uplift >= 1.5 else "⚠️ BAHAYA (Mengapung / Tebalkan Lantai)"
        status_tanah = "AMAN" if Tekanan_Netto <= qa_tanah else "⚠️ BAHAYA (Melebihi Daya Dukung Tanah)"

        h_dinding = y2 + 0.6
        vol_lantai = L_total_structure_linear * B * t_lantai
        vol_mercu = n_steps * (B * H_real * 0.4)
        vol_dinding = 2.0 * (L_total_structure_linear * h_dinding * t_dinding)
        vol_beton_total = vol_lantai + vol_mercu + vol_dinding

        ratio_besi = 120.0
        if SF_uplift < 1.5:
            ratio_besi += 10.0
        if "USBR Tipe III" in tipe_usbr:
            ratio_besi += 15.0

        return {
            "info_struktur": f"{tipe_usbr} ({n_steps} Trap) - {tipe_desain}",
            "catatan_hemat": catatan_hemat,
            "detail_usbr": {
                "H_real": H_real,
                "Fr": Fr1,
                "V1": V1,
                "y1": y1,
                "y2": y2,
                "L_drop": L_drop,
                "L_kolam_final": L_kolam_final,
                "L_total": L_total_structure_linear,
            },
            "stabilitas": {
                "sf_uplift": SF_uplift,
                "status_uplift": status_uplift,
                "sigma_tanah": Tekanan_Netto,
                "qa_tanah": qa_tanah,
                "status_tanah": status_tanah,
            },
            "vol_beton": vol_beton_total,
            "vol_batu": 0.0,
            "vol_galian": vol_beton_total * 1.3,
            "vol_timbunan": vol_beton_total * 0.3,
            "berat_besi": vol_beton_total * ratio_besi,
            "luas_bekisting": (2.0 * L_total_structure_linear * h_dinding) + (n_steps * B * H_real),
            "luas_plester": (2.0 * L_total_structure_linear * h_dinding),
            "luas_siaran": 0.0,
            "vol_bongkaran": vol_beton_total if is_rehab else 0.0,
        }


# --- 4. SIDEBAR (AHSP & INPUT HARGA) ---
with st.sidebar:
    st.title("📂 Manajemen Proyek")
    col_save, col_load = st.columns(2)
    json_str = json.dumps(st.session_state["data_proyek"], indent=2)
    col_save.download_button("💾 Save", json_str, "rab_proyek.json", "application/json")
    uploaded_file = st.file_uploader("📂 Open (.json)", type=["json"])
    if uploaded_file is not None:
        raw_bytes = uploaded_file.getvalue()
        file_hash = hashlib.sha256(raw_bytes).hexdigest()
        if file_hash != st.session_state["loaded_json_hash"]:
            try:
                loaded_data = json.loads(raw_bytes.decode("utf-8"))
                if isinstance(loaded_data, list):
                    st.session_state["data_proyek"] = loaded_data
                    st.session_state["loaded_json_hash"] = file_hash
                    st.success("✅ Data proyek berhasil dimuat!")
                    st.rerun()
                else:
                    st.session_state["loaded_json_hash"] = file_hash
                    st.error("Format JSON harus berupa list item proyek.")
            except Exception as exc:
                st.session_state["loaded_json_hash"] = file_hash
                st.error(f"Gagal membaca JSON: {exc}")

    st.markdown("---")
    st.header("💰 Harga Satuan (Bengkulu)")
    st.caption("Referensi: Harga Pasar Prov. Bengkulu (dapat disesuaikan)")

    with st.expander("1. Upah Tenaga Kerja", expanded=True):
        u_pekerja = st.number_input("Pekerja (OH)", value=115000.0)
        u_tukang = st.number_input("Tukang (OH)", value=140000.0)
        u_mandor = st.number_input("Mandor (OH)", value=165000.0)
        overhead = st.number_input("Overhead & Profit (%)", value=15.0)

    with st.expander("2. Bahan Bangunan", expanded=False):
        p_semen = st.number_input("Semen PC (kg)", value=1650.0)
        p_pasir = st.number_input("Pasir Pasang/Beton (m3)", value=215000.0)
        p_batu = st.number_input("Batu Kali (m3)", value=265000.0)
        p_split = st.number_input("Kerikil/Split (m3)", value=325000.0)
        p_besi = st.number_input("Besi Beton (kg)", value=15500.0)
        p_kawat = st.number_input("Kawat Beton (kg)", value=22000.0)
        p_kayu = st.number_input("Kayu Kls III (m3)", value=2850000.0)
        p_paku = st.number_input("Paku (kg)", value=20000.0)
        p_minyak = st.number_input("Minyak Bekisting (liter)", value=25000.0)

    prices_bengkulu = {
        "u_pekerja": u_pekerja,
        "u_tukang": u_tukang,
        "u_mandor": u_mandor,
        "p_semen": p_semen,
        "p_pasir": p_pasir,
        "p_batu": p_batu,
        "p_split": p_split,
        "p_besi": p_besi,
        "p_kayu": p_kayu,
        "p_paku": p_paku,
        "p_kawat": p_kawat,
        "p_minyak": p_minyak,
    }

    hsp_galian = AHSP_Engine.hitung_harga_satuan("T.06.a.1", prices_bengkulu, overhead)
    hsp_timbunan = AHSP_Engine.hitung_harga_satuan("T.14.a", prices_bengkulu, overhead)
    hsp_bongkaran = AHSP_Engine.hitung_harga_satuan("T.15.a", prices_bengkulu, overhead)
    hsp_beton = AHSP_Engine.hitung_harga_satuan("B.05.a", prices_bengkulu, overhead)
    hsp_besi = AHSP_Engine.hitung_harga_satuan("B.17.a", prices_bengkulu, overhead)
    hsp_bekisting = AHSP_Engine.hitung_harga_satuan("B.20.a", prices_bengkulu, overhead)
    hsp_batu = AHSP_Engine.hitung_harga_satuan("P.01.a", prices_bengkulu, overhead)
    hsp_plester = AHSP_Engine.hitung_harga_satuan("P.04.e", prices_bengkulu, overhead)
    hsp_siaran = AHSP_Engine.hitung_harga_satuan("P.05.a", prices_bengkulu, overhead)


# --- 5. MAIN UI ---
st.title("🏗️ Pro QS V.13: AHSP SDA Bengkulu")
st.caption("Standar: Bidang SDA PUPR | Perbaikan Validasi Struktur, Rasio Besi (cm→mm), Satuan AHSP & Stabilitas USBR")

tab1, tab2, tab3, tab4 = st.tabs(["➕ Input", "📋 List", "📊 RAB Detail", "📑 Analisa Harga (Formulir)"])

# === TAB 1: INPUT ===
with tab1:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("1. Identitas")
        kategori = st.radio("Kategori", ["Saluran (Linear)", "Bangunan Pelengkap (Unit)"], horizontal=True)
        nama_item = st.text_input("Nama Item", placeholder="Cth: Terjunan Km 2+100")
        is_rehab = st.checkbox("🚧 Pekerjaan Rehab?", help="Hitung bongkaran otomatis")

    with col2:
        st.subheader("2. Spesifikasi")
        if kategori == "Saluran (Linear)":
            tipe_kons = st.selectbox("Konstruksi", ["Beton Bertulang", "Pasangan Batu"])
            panjang = st.number_input("Panjang (m')", min_value=0.1, value=50.0)
            if tipe_kons == "Beton Bertulang":
                h = st.number_input("Tinggi H (m)", min_value=0.1, value=0.8)
                b = st.number_input("Lebar B (m)", min_value=0.1, value=0.6)
                m = st.number_input("Talud m (H:1V)", min_value=0.0, value=0.0)
                t_cm = st.number_input("Tebal (cm)", min_value=5.0, value=15.0)
                dia = st.number_input("Dia Besi (mm)", min_value=6.0, value=10.0)
                jarak = st.number_input("Jarak Tulangan (cm)", min_value=5.0, value=15.0)
                calc = Calculator.hitung_beton_struktur(h, b, m, panjang, t_cm, dia, jarak, 2, 5, 20, 280, is_rehab)
                rd = calc["rho_data"]
                st.info(
                    f"Cek Tulangan: ρ aktual = **{rd['act']:.4f}** ({rd['act']*100:.2f}%) | "
                    f"Batas [{rd['min']:.4f} – {rd['max']:.4f}] → **{rd['status']}** | "
                    f"Tebal rekomen: **{calc['t_rekom']:.1f} cm**"
                )
            else:
                h = st.number_input("Tinggi H (m)", min_value=0.1, value=0.8)
                b_batu = st.number_input("Lebar Dasar B (m)", min_value=0.0, value=0.5)
                m_batu = st.number_input("Talud m (H:1V)", min_value=0.0, value=0.2)
                l_atas = st.number_input("Lebar Atas Dinding (m)", min_value=0.1, value=0.3)
                l_bawah = st.number_input("Lebar Bawah Dinding (m)", min_value=0.1, value=0.4)
                t_lantai = st.number_input("Tebal Lantai (m)", min_value=0.05, value=0.2)
                calc = Calculator.hitung_pasangan_batu(h, b_batu, m_batu, panjang, l_atas, l_bawah, t_lantai, is_rehab)
        else:
            jenis_bang = st.selectbox("Jenis", ["Gorong-Gorong Box", "Terjunan USBR (Integrated)"])
            if "Gorong" in jenis_bang:
                w = st.number_input("Lebar (m)", min_value=0.2, value=1.0)
                h_box = st.number_input("Tinggi (m)", min_value=0.2, value=1.0)
                p_box = st.number_input("Panjang (m)", min_value=0.5, value=6.0)
                t_cm = st.number_input("Tebal Beton (cm)", min_value=10.0, value=20.0)
                dia = st.number_input("Dia. Besi (mm)", min_value=8.0, value=13.0)
                jarak = st.number_input("Jarak Tulangan (cm)", min_value=5.0, value=15.0)
                calc = Calculator.hitung_gorong_box_struktur(w, h_box, p_box, t_cm, dia, jarak, 25, 400, is_rehab)
                rd = calc["rho_data"]
                st.info(
                    f"Cek Tulangan Box: ρ aktual = **{rd['act']:.4f}** ({rd['act']*100:.2f}%) | "
                    f"Batas [{rd['min']:.4f} – {rd['max']:.4f}] → **{rd['status']}** | "
                    f"Tebal rekomen: **{calc['t_rekom']:.1f} cm**"
                )
            else:
                mode_hemat = st.checkbox("✅ Aktifkan Mode Hemat (berlaku jika H/trap ≤ 1,2 m)?", value=True)
                c_h1, c_h2, c_h3 = st.columns(3)
                Q_debit = c_h1.number_input("Debit Q (m3/s)", min_value=0.05, value=1.5)
                H_total = c_h2.number_input("Total Tinggi (m)", min_value=0.2, value=3.0)
                H_step = c_h3.number_input("Max Tinggi/Trap (m)", min_value=0.2, value=1.5)
                c_d1, c_d2 = st.columns(2)
                B_terjun = c_d1.number_input("Lebar Saluran B (m)", min_value=0.3, value=1.5)
                qa_tanah = c_d2.number_input("Daya Dukung Tanah (kN/m2)", min_value=20.0, value=150.0)
                t_lantai = st.number_input("Tebal Lantai (m)", min_value=0.10, value=0.25)
                t_dinding = st.number_input("Tebal Dinding (m)", min_value=0.10, value=0.25)

                calc = Calculator.hitung_terjunan_usbr(
                    Q_debit, H_total, H_step, B_terjun, t_lantai, t_dinding, qa_tanah, mode_hemat, is_rehab
                )
                du = calc["detail_usbr"]
                stb = calc["stabilitas"]

                st.divider()
                st.write(f"**Analisa: {calc['info_struktur']}**")
                if calc["catatan_hemat"]:
                    st.caption(f"ℹ️ {calc['catatan_hemat']}")

                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Froude Fr1", f"{du['Fr']:.2f}")
                m2.metric("y1 / y2 (m)", f"{du['y1']:.2f} / {du['y2']:.2f}")
                m3.metric("Panjang Kolam (m)", f"{du['L_kolam_final']:.2f}")
                m4.metric("SF Uplift", f"{stb['sf_uplift']:.2f}")

                if stb["sf_uplift"] < 1.5:
                    st.error(f"Stabilitas Uplift: **{stb['status_uplift']}** (SF = {stb['sf_uplift']:.2f} < 1,50)")
                else:
                    st.success(f"Stabilitas Uplift: **{stb['status_uplift']}** (SF = {stb['sf_uplift']:.2f} ≥ 1,50)")

                if stb["sigma_tanah"] > stb["qa_tanah"]:
                    st.error(
                        f"Daya Dukung Tanah: **{stb['status_tanah']}** "
                        f"({stb['sigma_tanah']:.1f} > {stb['qa_tanah']:.1f} kN/m²)"
                    )
                else:
                    st.success(
                        f"Daya Dukung Tanah: **{stb['status_tanah']}** "
                        f"({stb['sigma_tanah']:.1f} ≤ {stb['qa_tanah']:.1f} kN/m²)"
                    )

    if st.button("Simpan Item", type="primary"):
        if not nama_item.strip():
            st.warning("Isi Nama Item terlebih dahulu!")
        else:
            tipe_final = (
                jenis_bang
                if kategori != "Saluran (Linear)"
                else ("Saluran Beton" if tipe_kons == "Beton Bertulang" else "Saluran Batu")
            )
            nama_save = f"{nama_item.strip()} (REHAB)" if is_rehab else nama_item.strip()
            item_data = {
                "nama": nama_save,
                "tipe": tipe_final,
                "panjang": panjang if kategori == "Saluran (Linear)" else 0.0,
                "vol": calc,
            }
            st.session_state["data_proyek"].append(item_data)
            st.success(f"✅ Item '{nama_save}' tersimpan!")

# === TAB 2: LIST ===
with tab2:
    if st.session_state["data_proyek"]:
        st.dataframe(pd.DataFrame(st.session_state["data_proyek"])[["nama", "tipe", "panjang"]], use_container_width=True)
        if st.button("Hapus Semua"):
            st.session_state["data_proyek"] = []
            st.rerun()
    else:
        st.info("Belum ada item proyek tersimpan.")

# === TAB 3: RAB DETAIL ===
with tab3:
    st.header("📊 Detail Engineering Estimate (EE)")
    if st.session_state["data_proyek"]:
        excel_rows = []
        summary_rows = []
        grand_total = 0.0

        map_pekerjaan = {
            "vol_bongkaran": ("Bongkaran Pasangan Eksisting", "m3", "T.15.a", hsp_bongkaran),
            "vol_galian": ("Galian Tanah Biasa", "m3", "T.06.a.1", hsp_galian),
            "vol_timbunan": ("Timbunan Kembali Dipadatkan", "m3", "T.14.a", hsp_timbunan),
            "vol_beton": ("Beton K-225 (Struktur)", "m3", "B.05.a", hsp_beton),
            "vol_batu": ("Pasangan Batu Kali 1:4", "m3", "P.01.a", hsp_batu),
            "berat_besi": ("Pembesian Ulir/Polos", "kg", "B.17.a", hsp_besi),
            "luas_bekisting": ("Pasang Bekisting", "m2", "B.20.a", hsp_bekisting),
            "luas_plester": ("Plesteran 1:3 + Acian", "m2", "P.04.e", hsp_plester),
            "luas_siaran": ("Siaran 1:2", "m2", "P.05.a", hsp_siaran),
        }

        for i, item in enumerate(st.session_state["data_proyek"]):
            nama = item["nama"]
            vol_data = item["vol"]

            with st.expander(f"📍 {i+1}. {nama} ({item['tipe']})", expanded=True):
                # Tampilkan ringkasan stabilitas jika item adalah Terjunan USBR
                if "stabilitas" in vol_data and "detail_usbr" in vol_data:
                    stb = vol_data["stabilitas"]
                    du = vol_data["detail_usbr"]
                    st.caption(
                        f"USBR: {vol_data.get('info_struktur', '')} | Fr1={du['Fr']:.2f} | "
                        f"L_total={du['L_total']:.2f} m | SF_uplift={stb['sf_uplift']:.2f} ({stb['status_uplift']}) | "
                        f"σ={stb['sigma_tanah']:.1f} kN/m² ({stb['status_tanah']})"
                    )

                item_rows = []
                for key, val in vol_data.items():
                    if key in map_pekerjaan and isinstance(val, (int, float)) and val > 0.001:
                        uraian, sat, kode_ahsp, harga = map_pekerjaan[key]
                        jumlah = val * harga
                        item_rows.append(
                            {"Kode": kode_ahsp, "Uraian": uraian, "Vol": val, "Sat": sat, "H.Sat": harga, "Total": jumlah}
                        )
                        excel_rows.append(
                            {"No": i + 1, "Item": nama, "Kode": kode_ahsp, "Uraian": uraian, "Vol": val, "Sat": sat, "H.Sat": harga, "Total": jumlah}
                        )

                df_item = pd.DataFrame(item_rows)
                if not df_item.empty:
                    subtotal = float(df_item["Total"].sum())
                    grand_total += subtotal
                    summary_rows.append({"No": i + 1, "Item": nama, "Tipe": item["tipe"], "Subtotal (Rp)": subtotal})
                    st.dataframe(
                        df_item.style.format({"Vol": "{:.3f}", "H.Sat": "{:,.0f}", "Total": "{:,.0f}"}),
                        use_container_width=True,
                    )
                    st.markdown(f"**Subtotal: Rp {subtotal:,.0f}**")

        st.divider()
        ppn = grand_total * 0.11
        st.success(f"### Total Akhir: Rp {grand_total + ppn:,.0f} (Termasuk PPN 11% Rp {ppn:,.0f})")

        def generate_excel() -> bytes:
            output = BytesIO()
            with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
                pd.DataFrame(summary_rows).to_excel(writer, index=False, sheet_name="Rekap_RAB")
                pd.DataFrame(excel_rows).to_excel(writer, index=False, sheet_name="RAB_Detail")
            return output.getvalue()

        st.download_button(
            "📥 Download RAB Excel (.xlsx)",
            generate_excel(),
            "RAB_V13_Bengkulu.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    else:
        st.info("Tambahkan item pekerjaan di Tab Input terlebih dahulu.")

# === TAB 4: FORMULIR ANALISA HARGA ===
with tab4:
    st.header("📑 Rincian Analisa Harga Satuan (AHSP)")
    st.caption("Format Standar Formulir Analisa Harga Satuan - Bidang SDA (satuan akurat per komponen)")

    list_kode = [
        "T.06.a.1",
        "T.14.a",
        "T.15.a",
        "P.01.a",
        "P.04.e",
        "P.05.a",
        "B.05.a",
        "B.17.a",
        "B.20.a",
    ]
    selected_ahsp = st.selectbox("Pilih Analisa:", list_kode)
    detail_ahsp = AHSP_Engine.get_analisa_detail(selected_ahsp, prices_bengkulu)

    st.subheader(f"Analisa: {detail_ahsp['uraian']}")
    st.text(f"Kode: {detail_ahsp['kode']}")

    data_form = []
    total_upah = 0.0
    total_bahan = 0.0

    for uraian, satuan, koef, harga in detail_ahsp["items"]:
        jumlah = koef * harga
        kategori_item = "Upah" if satuan == "OH" else "Bahan"
        if kategori_item == "Upah":
            total_upah += jumlah
        else:
            total_bahan += jumlah

        data_form.append(
            {
                "Uraian": uraian,
                "Koefisien": koef,
                "Satuan": satuan,
                "Harga Satuan (Rp)": harga,
                "Jumlah Harga (Rp)": jumlah,
                "Kategori": kategori_item,
            }
        )

    df_form = pd.DataFrame(data_form)
    st.table(
        df_form.style.format(
            {"Koefisien": "{:.4f}", "Harga Satuan (Rp)": "{:,.2f}", "Jumlah Harga (Rp)": "{:,.2f}"}
        )
    )

    jum_dasar = total_upah + total_bahan
    ovr_val = jum_dasar * (overhead / 100.0)
    jum_final = jum_dasar + ovr_val

    _, c_f2 = st.columns([3, 1])
    with c_f2:
        st.markdown(
            f"""
        | Komponen | Nilai (Rp) |
        | :--- | :--- |
        | **A. Tenaga** | **{total_upah:,.2f}** |
        | **B. Bahan** | **{total_bahan:,.2f}** |
        | **C. Jumlah (A+B)** | **{jum_dasar:,.2f}** |
        | **D. Overhead ({overhead}%)** | **{ovr_val:,.2f}** |
        | **E. Harga Satuan** | **{jum_final:,.2f}** |
        """
        )
