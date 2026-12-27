"""
Prediksi tren penyakit (proposal BAB III, subbab 3.4).

Metode (Hyndman & Athanasopoulos, 2021):
  - SES (simple exponential smoothing): level dihaluskan secara eksponensial. Metode utama.
  - Holt-Winters aditif: level + tren + pola musiman 12 bulan. Hanya dipakai bila riwayat
    data >= 36 bulan (24 bulan untuk estimasi awal pola musim + 12 bulan untuk validasi).
  - Naif (bulan depan = bulan ini): hanya sebagai PEMBANDING, tidak dipilih.

Pemilihan metode: validasi silang deret waktu (rolling origin) satu langkah pada 12 bulan
terakhir (6 bulan bila riwayat < 24 bulan). Metode dengan galat absolut rata-rata (MAE)
terkecil dipakai untuk memprediksi 3 bulan ke depan.

Dasar desain (uji simulasi pada uji_sistem.py): untuk jumlah kasus bulanan yang kecil,
SES paling akurat untuk penyakit tidak musiman, Holt-Winters paling akurat untuk penyakit
musiman (ISPA, dengue), sedangkan metode Holt dan naif paling buruk karena terlalu mengikuti
fluktuasi acak.

Rentang prediksi ~95% = prediksi +- 1,96 x RMSE validasi x akar(1 + (k-1) x alfa^2)
(pendekatan dari rumus varians SES; untuk Holt-Winters dipakai sebagai pendekatan).
"""

import math

from tren import bulan_awal_data, daftar_bulan, geser_bulan, hitung_bulanan

MIN_RIWAYAT = 12       # bulan data minimal agar prediksi ditampilkan
MIN_HW = 24            # data latih minimal Holt-Winters (2 musim)
HORIZON = 3            # jumlah bulan yang diprediksi
MUSIM = 12

METODE = {
    "ses": "SES (pemulusan eksponensial sederhana)",
    "hw": "Holt-Winters aditif (dengan pola musiman)",
    "naif": "Naif (sama dengan bulan lalu) - pembanding",
}
DAPAT_DIPILIH = ["ses", "hw"]
GRID_SES = [i / 10 for i in range(1, 10)]
GRID_HW = [(a, b, g) for a in (0.1, 0.2, 0.3, 0.5) for b in (0.01, 0.05, 0.1) for g in (0.1, 0.2, 0.3, 0.5)]


# ------------------------------------------------------------------ SES
def _ses_jalan(y, a):
    level, sse = float(y[0]), 0.0
    for v in y[1:]:
        sse += (v - level) ** 2
        level = a * v + (1 - a) * level
    return level, sse


def model_ses(y):
    a = min(GRID_SES, key=lambda a: _ses_jalan(y, a)[1])
    level = _ses_jalan(y, a)[0]
    return {"alfa": a, "ramal": lambda h: [level] * h}


# ------------------------------------------------------------------ Holt-Winters aditif
def _hw_jalan(y, a, b, g, m=MUSIM):
    level = sum(y[:m]) / m
    tren = (sum(y[m:2 * m]) - sum(y[:m])) / (m * m)
    # indeks musim awal: rata-rata selisih dari level pada dua musim pertama
    musim = [((y[i] - level) + (y[i + m] - (level + m * tren))) / 2 for i in range(m)]
    sse = 0.0
    for i in range(m, len(y)):
        v, s = y[i], musim[i % m]
        sse += (v - (level + tren + s)) ** 2
        level_lama = level
        level = a * (v - s) + (1 - a) * (level + tren)
        tren = b * (level - level_lama) + (1 - b) * tren
        musim[i % m] = g * (v - level) + (1 - g) * s
    return level, tren, musim, sse


def model_hw(y):
    a, b, g = min(GRID_HW, key=lambda p: _hw_jalan(y, *p)[3])
    level, tren, musim, _ = _hw_jalan(y, a, b, g)
    n = len(y)
    return {"alfa": a, "beta": b, "gamma": g,
            "ramal": lambda h: [level + k * tren + musim[(n + k - 1) % MUSIM] for k in range(1, h + 1)]}


def model_naif(y):
    return {"alfa": 1.0, "ramal": lambda h: [float(y[-1])] * h}


MODEL = {"ses": model_ses, "hw": model_hw, "naif": model_naif}
MIN_LATIH = {"ses": 2, "hw": MIN_HW, "naif": 1}


# ------------------------------------------------------------------ evaluasi & pemilihan
def panjang_validasi(n):
    return 12 if n >= 24 else 6


def validasi(y, metode):
    """Rolling origin satu langkah. Kembalikan galat, atau None bila data latih tidak cukup."""
    n = len(y)
    n_uji = panjang_validasi(n)
    if n - n_uji < MIN_LATIH[metode]:
        return None
    galat = []
    for i in range(n - n_uji, n):
        p = max(0.0, MODEL[metode](y[:i])["ramal"](1)[0])
        galat.append(y[i] - p)
    aktual = y[n - n_uji:]
    mae = sum(abs(e) for e in galat) / n_uji
    rmse = math.sqrt(sum(e * e for e in galat) / n_uji)
    return {"mae": mae, "rmse": rmse, "n_uji": n_uji,
            "wape": sum(abs(e) for e in galat) / sum(aktual) * 100 if sum(aktual) else None}


def pilih_dan_ramal(y, h=HORIZON):
    evaluasi = {m: validasi(y, m) for m in METODE}
    layak = [m for m in DAPAT_DIPILIH if evaluasi[m]]
    terpilih = min(layak, key=lambda m: (round(evaluasi[m]["mae"], 9), DAPAT_DIPILIH.index(m)))
    model = MODEL[terpilih](y)
    rmse, a = evaluasi[terpilih]["rmse"], model["alfa"]
    ramalan = []
    for k, p in enumerate(model["ramal"](h), start=1):
        lebar = 1.96 * rmse * math.sqrt(1 + (k - 1) * a * a)
        ramalan.append({"prediksi": max(0.0, p), "bawah": max(0.0, p - lebar), "atas": max(0.0, p + lebar)})
    parameter = {k: v for k, v in model.items() if k != "ramal"}
    return {"terpilih": terpilih, "evaluasi": evaluasi, "ramalan": ramalan, "parameter": parameter}


# ------------------------------------------------------------------ akses data
def deret(conn, kode, akhir):
    """Jumlah kasus bulanan sebuah diagnosis dari bulan pertama pencatatan s.d. 'akhir'."""
    awal = bulan_awal_data(conn)
    if not awal or awal > akhir:
        return [], []
    n = (int(akhir[:4]) - int(awal[:4])) * 12 + int(akhir[5:7]) - int(awal[5:7]) + 1
    bulan = daftar_bulan(akhir, n)
    per = hitung_bulanan(conn, bulan, [kode]).get(kode, {})
    return bulan, [per.get(b, 0) for b in bulan]


def prediksi_diagnosis(conn, kode, akhir, h=HORIZON):
    bulan, y = deret(conn, kode, akhir)
    nama = conn.execute("SELECT nama FROM diagnosis WHERE kode = ?", (kode,)).fetchone()
    dasar = {"kode": kode, "nama": nama[0] if nama else kode, "bulan": bulan, "aktual": y,
             "bulan_prediksi": [geser_bulan(akhir, k) for k in range(1, h + 1)],
             "nama_metode": METODE, "min_riwayat": MIN_RIWAYAT}
    if len(y) < MIN_RIWAYAT:
        return {**dasar, "cukup": False}
    return {**dasar, "cukup": True, "hw_tersedia": len(y) - panjang_validasi(len(y)) >= MIN_HW,
            **pilih_dan_ramal(y, h)}


def ringkasan_prediksi(conn, akhir):
    """Prediksi bulan depan untuk setiap diagnosis yang punya kasus dalam 12 bulan terakhir."""
    kode_aktif = [k for (k,) in conn.execute(
        """SELECT DISTINCT kode_icd FROM kunjungan
           WHERE strftime('%Y-%m', tanggal_kunjungan) BETWEEN ? AND ?""", (geser_bulan(akhir, -11), akhir))]
    baris = []
    for kode in kode_aktif:
        p = prediksi_diagnosis(conn, kode, akhir, 1)
        if not p["cukup"]:
            continue
        r, ev = p["ramalan"][0], p["evaluasi"][p["terpilih"]]
        naif = p["evaluasi"]["naif"]
        baris.append({"kode": kode, "nama": p["nama"], "aktual": p["aktual"][-1],
                      "prediksi": round(r["prediksi"], 1), "bawah": round(r["bawah"], 1), "atas": round(r["atas"], 1),
                      "metode": p["terpilih"], "mae": round(ev["mae"], 2), "mae_naif": round(naif["mae"], 2) if naif else None,
                      "wape": None if ev["wape"] is None else round(ev["wape"], 1)})
    baris.sort(key=lambda r: (-r["prediksi"], r["kode"]))
    return {"bulan_dasar": akhir, "bulan_prediksi": geser_bulan(akhir, 1), "data": baris, "nama_metode": METODE}
