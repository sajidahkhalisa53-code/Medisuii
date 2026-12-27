"""
Pembangkit DATA SIMULASI untuk pengujian & demonstrasi (bukan data pasien sungguhan).

Pola yang sengaja dirancang (supaya hasil analisis bisa dicek terhadap pola yang sudah diketahui):
  - ISPA (+60%), common cold, faringitis (+30-40%) : naik pada musim hujan (Nov-Mar), tanpa lonjakan tajam
  - Demam dengue / DBD             : lebih banyak pada musim hujan
  - Diare (A09)                    : LONJAKAN yang disisipkan pada bulan lengkap terakhir (>= 3x rata-rata normal)
  - Hipertensi (I10), DM (E11.9)   : tren naik perlahan (+1,5% dan +2% per bulan), tanpa pola musim
  - Diagnosis lain                 : stabil sepanjang tahun
Periode simulasi: 36 bulan lengkap + bulan berjalan (cukup untuk menguji metode musiman Holt-Winters).
Jumlah kasus per bulan diambil dari distribusi Poisson dengan seed tetap, jadi hasilnya selalu sama.
"""

import math
import random
from datetime import date, timedelta

import db
from tren import bulan_lengkap_terakhir, daftar_bulan, kelompok_umur, umur_pada

SEED = 2026
BULAN_SIMULASI = 36
TREN_NAIK = {"I10": 0.015, "E11.9": 0.02}  # pertumbuhan rata-rata per bulan
MUSIM_HUJAN = {11, 12, 1, 2, 3}
KODE_LONJAKAN = "A09"

# kode: (rata-rata kasus/bulan, faktor musim hujan, bobot kelompok umur [0-4,5-14,15-24,25-44,45-59,60+])
POLA = {
    "J06.9": (20, 1.6, [5, 5, 3, 3, 2, 2]),
    "J00":   (8, 1.4, [4, 4, 3, 3, 1, 1]),
    "J02.9": (6, 1.3, [1, 4, 4, 3, 1, 1]),
    "A09":   (6, 1.0, [4, 3, 2, 2, 1, 1]),
    "A90":   (3, 2.5, [1, 4, 4, 2, 1, 1]),
    "A91":   (1, 2.5, [1, 4, 3, 2, 1, 1]),
    "I10":   (12, 1.0, [0, 0, 0, 2, 5, 6]),
    "E11.9": (7, 1.0, [0, 0, 0, 2, 5, 5]),
    "K29.7": (8, 1.0, [0, 1, 4, 5, 3, 1]),
    "K30":   (5, 1.0, [0, 1, 3, 4, 3, 2]),
    "M79.1": (7, 1.0, [0, 0, 2, 5, 4, 3]),
    "M54.5": (4, 1.0, [0, 0, 1, 4, 4, 3]),
    "L30.9": (4, 1.1, [3, 3, 2, 2, 1, 1]),
    "B35.4": (3, 1.2, [1, 3, 3, 3, 1, 1]),
    "N39.0": (3, 1.0, [0, 1, 3, 4, 2, 2]),
    "H10.9": (2, 1.0, [2, 3, 2, 2, 1, 1]),
    "K02.9": (3, 1.0, [2, 5, 3, 2, 1, 1]),
    "R50.9": (3, 1.2, [4, 4, 2, 1, 1, 1]),
    "A01.0": (2, 1.0, [0, 3, 4, 3, 1, 1]),
    "R51":   (2, 1.0, [0, 1, 3, 4, 2, 1]),
}
KELUHAN = {
    "J06.9": "batuk, pilek, nyeri tenggorokan", "J00": "pilek, bersin", "J02.9": "nyeri menelan",
    "A09": "BAB cair lebih dari 3 kali sehari", "A90": "demam tinggi, nyeri sendi",
    "A91": "demam tinggi, bintik merah", "I10": "pusing, tengkuk kaku", "E11.9": "kontrol gula darah",
    "K29.7": "nyeri ulu hati", "K30": "kembung, mual", "M79.1": "pegal-pegal", "M54.5": "nyeri pinggang",
    "L30.9": "gatal kemerahan", "B35.4": "gatal bercak bersisik", "N39.0": "nyeri saat berkemih",
    "H10.9": "mata merah berair", "K02.9": "gigi berlubang, nyeri", "R50.9": "demam",
    "A01.0": "demam lebih dari 5 hari", "R51": "sakit kepala",
}
NAMA_L = ["Agus", "Budi", "Dedi", "Eko", "Fajar", "Hendra", "Joko", "Rizki", "Andi", "Bayu", "Dimas", "Rudi",
          "Yusuf", "Arif", "Fikri", "Ilham", "Teguh", "Wahyu", "Hadi", "Slamet"]
NAMA_P = ["Siti", "Dewi", "Ayu", "Rina", "Sri", "Lestari", "Nur", "Fitri", "Wulan", "Indah", "Maya", "Putri",
          "Ratna", "Yuni", "Dian", "Anisa", "Nabila", "Sinta", "Kartika", "Rahma"]
NAMA_B = ["Santoso", "Wijaya", "Saputra", "Hidayat", "Rahman", "Pratama", "Setiawan", "Kurniawan", "Susanto",
          "Nugroho", "Lestari", "Wahyuni", "Permata", "Utami", "Hasanah", "Maharani", "Firmansyah", "Gunawan"]
DOKTER = [("dr. Andini Prasetya", "Dokter Umum"), ("dr. Bagas Wicaksono", "Dokter Umum"),
          ("dr. Citra Ramadhani", "Dokter Umum"), ("drg. Dimas Arya Putra", "Dokter Gigi")]
KODE_GIGI = {"K02.9"}  # kasus gigi ditangani dokter gigi; kasus lain oleh dokter umum penanggung jawab pasien
GRUP_UMUR = ["0-4", "5-14", "15-24", "25-44", "45-59", "60+"]
UMUR_PASIEN = [(0, 4, 12), (5, 14, 16), (15, 24, 16), (25, 44, 26), (45, 59, 17), (60, 85, 13)]


def poisson(rng, lam):
    batas, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= batas:
            return k
        k += 1


def buat_nik(rng, lahir, jk, terpakai):
    """Struktur NIK: 6 digit wilayah + DDMMYY (tanggal +40 untuk perempuan) + 4 digit urut."""
    dd = lahir.day + (40 if jk == "Perempuan" else 0)
    while True:
        nik = f"357801{dd:02d}{lahir.month:02d}{lahir.year % 100:02d}{rng.randint(1, 9999):04d}"
        if nik not in terpakai:
            terpakai.add(nik)
            return nik


def isi_simulasi(conn, hari_ini=None, seed=SEED, jumlah_pasien=600):
    """Hapus semua data lalu isi data simulasi 36 bulan lengkap + bulan berjalan. conn harus dalam transaksi."""
    hari_ini = hari_ini or date.today()
    rng = random.Random(seed)
    conn.execute("DELETE FROM kunjungan")
    conn.execute("DELETE FROM pasien")
    conn.execute("DELETE FROM dokter")
    db.ulang_nomor_urut(conn, ["pasien", "kunjungan", "dokter"])

    # ---- dokter (diacak dengan generator terpisah agar data pasien & kunjungan tetap sama seperti sebelumnya)
    rng_dokter = random.Random(seed + 1)
    dokter_umum, dokter_gigi = [], []
    for nama, spesialisasi in DOKTER:
        cur = conn.execute("INSERT INTO dokter (nama, spesialisasi) VALUES (?, ?)", (nama, spesialisasi))
        (dokter_gigi if spesialisasi == "Dokter Gigi" else dokter_umum).append(cur.lastrowid)

    # ---- pasien
    terpakai, pasien = set(), []
    bobot = [b for _, _, b in UMUR_PASIEN]
    for _ in range(jumlah_pasien):
        lo, hi, _ = rng.choices(UMUR_PASIEN, bobot)[0]
        umur_hari = rng.randint(lo * 365 + 30, hi * 365 + 364)
        lahir = hari_ini - timedelta(days=umur_hari + BULAN_SIMULASI * 31 + 40)  # sudah lahir sejak awal periode
        jk = rng.choice(["Laki-laki", "Perempuan"])
        nama = f"{rng.choice(NAMA_L if jk == 'Laki-laki' else NAMA_P)} {rng.choice(NAMA_B)}"
        nik = buat_nik(rng, lahir, jk, terpakai)
        dokter_pasien = rng_dokter.choice(dokter_umum)  # dokter penanggung jawab pasien
        cur = conn.execute("""INSERT INTO pasien (nik, nama, tanggal_lahir, jenis_kelamin, golongan_darah, alamat, no_telepon,
                              id_dokter) VALUES (?,?,?,?,?,?,?,?)""",
                           (nik, nama, lahir.isoformat(), jk, rng.choice(["A", "B", "AB", "O", "-"]),
                            f"Jl. Simulasi No. {rng.randint(1, 120)}, Surabaya", f"08{rng.randint(1000000000, 9999999999)}",
                            dokter_pasien))
        pasien.append((cur.lastrowid, lahir.isoformat(), dokter_pasien))

    # ---- kunjungan
    akhir = bulan_lengkap_terakhir(hari_ini)
    bulan = daftar_bulan(akhir, BULAN_SIMULASI) + [hari_ini.strftime("%Y-%m")]
    total = 0
    riwayat_lonjakan = []  # jumlah kasus diagnosis lonjakan per bulan, untuk menghitung besar lonjakan
    for urutan, bln in enumerate(bulan):
        th, bl = int(bln[:4]), int(bln[5:7])
        hari_akhir = hari_ini.day if bln == hari_ini.strftime("%Y-%m") else \
            (date(th + bl // 12, bl % 12 + 1, 1) - timedelta(days=1)).day
        porsi = hari_akhir / 30 if bln == hari_ini.strftime("%Y-%m") else 1.0
        tengah = f"{bln}-15"
        per_grup = {}
        for p in pasien:  # kelompok umur tiap pasien pada bulan ini (dihitung sekali per bulan)
            if p[1] < f"{bln}-01":
                per_grup.setdefault(kelompok_umur(umur_pada(p[1], tengah)), []).append(p)
        semua = [p for g in per_grup.values() for p in g]
        for kode, (rata, musim, bobot_umur) in POLA.items():
            lam = rata * (musim if bl in MUSIM_HUJAN else 1.0) * porsi * (1 + TREN_NAIK.get(kode, 0)) ** urutan
            jumlah = poisson(rng, lam)
            if kode == KODE_LONJAKAN and bln == akhir:
                # lonjakan yang disisipkan: 3x rata-rata normal, dan minimal 2,5x rata-rata 3 bulan
                # sebelumnya yang benar-benar terjadi, supaya selalu melewati ambang 2x walau bulan
                # sebelumnya kebetulan tinggi (data acak) atau ada kunjungan acak yang tercatat dobel
                jumlah = max(round(rata * 3), -(-25 * sum(riwayat_lonjakan[-3:]) // 30))
            if kode == KODE_LONJAKAN:
                riwayat_lonjakan.append(jumlah)
            for _ in range(jumlah):
                tgl = date(th, bl, rng.randint(1, hari_akhir)).isoformat()
                grup = rng.choices(GRUP_UMUR, bobot_umur)[0]
                pid, _, dokter_pasien = rng.choice(per_grup.get(grup) or semua)
                # biasanya diperiksa dokternya sendiri; kasus gigi ke dokter gigi; sesekali dokter lain (jaga/cuti)
                if kode in KODE_GIGI:
                    dokter = rng_dokter.choice(dokter_gigi)
                elif rng_dokter.random() < 0.1:
                    dokter = rng_dokter.choice(dokter_umum)
                else:
                    dokter = dokter_pasien
                conn.execute("""INSERT INTO kunjungan (id_pasien, tanggal_kunjungan, keluhan, kode_icd, tindakan, catatan,
                                id_dokter) VALUES (?,?,?,?,?,?,?)""",
                             (pid, tgl, KELUHAN.get(kode, ""), kode, "Terapi simtomatik, edukasi", "Data simulasi", dokter))
                total += 1
    return {"pasien": jumlah_pasien, "dokter": len(DOKTER), "kunjungan": total, "dari": bulan[0], "sampai": bulan[-1],
            "bulan_lonjakan": akhir, "kode_lonjakan": KODE_LONJAKAN}
