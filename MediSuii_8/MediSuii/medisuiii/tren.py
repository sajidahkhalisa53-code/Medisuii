"""
Analisis tren penyakit (proposal BAB III, subbab 3.3).

K(t) = jumlah kunjungan dengan suatu kode diagnosis pada bulan t.
  - Perubahan (%) = [K(t) - K(t-1)] / K(t-1) x 100%     (K(t-1) = 0  ->  "kasus baru")
  - Lonjakan bila  K(t) >= RASIO x rata-rata[K(t-1), K(t-2), K(t-3)]  DAN  K(t) >= MINIMAL
    (hanya dinilai bila data tiga bulan sebelumnya sudah tersedia)
  - Default RASIO = 2,0 dan MINIMAL = 8 dipilih dari uji simulasi 300 kali (lihat uji_sistem.py):
    rata-rata 0,5 penanda palsu per bulan dengan 91% lonjakan sungguhan terdeteksi.
  - Kelompok umur dihitung dari umur pasien pada tanggal kunjungan.
"""

from datetime import date

# Satu KASUS = kombinasi unik (pasien, tanggal kunjungan, kode diagnosis). Kunjungan yang tercatat
# dobel (pasien, tanggal, dan diagnosis sama) hanya dihitung sekali. Ditulis sebagai subquery
# SELECT DISTINCT supaya jalan sama persis di MySQL maupun SQLite.
KASUS = "(SELECT DISTINCT id_pasien, tanggal_kunjungan, kode_icd FROM kunjungan) AS k"

RASIO_DEFAULT = 2.0
MINIMAL_DEFAULT = 8
KELOMPOK_UMUR = [("0-4", 0, 4), ("5-14", 5, 14), ("15-24", 15, 24),
                 ("25-44", 25, 44), ("45-59", 45, 59), ("60+", 60, 200)]


# ---------------------------------------------------------------- bantuan bulan
def geser_bulan(ym, n):
    """'2026-09', -1 -> '2026-08'"""
    th, bl = int(ym[:4]), int(ym[5:7])
    total = th * 12 + (bl - 1) + n
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def daftar_bulan(akhir, n):
    """n bulan berurutan dari yang terlama sampai 'akhir'."""
    return [geser_bulan(akhir, -i) for i in range(n - 1, -1, -1)]


def bulan_lengkap_terakhir(hari_ini=None):
    """Bulan berjalan belum lengkap, jadi analisis default memakai bulan sebelumnya."""
    hari_ini = hari_ini or date.today()
    return geser_bulan(hari_ini.strftime("%Y-%m"), -1)


def umur_pada(tgl_lahir, tgl):
    lahir, t = date.fromisoformat(tgl_lahir), date.fromisoformat(tgl)
    return t.year - lahir.year - ((t.month, t.day) < (lahir.month, lahir.day))


def kelompok_umur(umur):
    for nama, lo, hi in KELOMPOK_UMUR:
        if lo <= umur <= hi:
            return nama
    return KELOMPOK_UMUR[-1][0]


# ---------------------------------------------------------------- perhitungan inti
def bulan_awal_data(conn):
    """Bulan kunjungan paling awal yang tercatat (None bila belum ada data)."""
    return conn.execute("SELECT strftime('%Y-%m', MIN(tanggal_kunjungan)) FROM kunjungan").fetchone()[0]


def baseline_tersedia(bulan, awal):
    """Lonjakan hanya dinilai bila tiga bulan sebelumnya sudah masuk periode pencatatan."""
    return awal is not None and geser_bulan(bulan, -3) >= awal


def hitung_bulanan(conn, bulan_list, kode_list=None):
    """{kode: {bulan: jumlah}} untuk bulan-bulan yang diminta."""
    sql = f"""SELECT kode_icd, strftime('%Y-%m', tanggal_kunjungan) AS bln, COUNT(*) AS n
             FROM {KASUS} WHERE strftime('%Y-%m', tanggal_kunjungan) BETWEEN ? AND ?"""
    args = [bulan_list[0], bulan_list[-1]]
    if kode_list:
        sql += f" AND kode_icd IN ({','.join('?' * len(kode_list))})"
        args += list(kode_list)
    sql += " GROUP BY kode_icd, bln"
    hasil = {}
    for kode, bln, n in conn.execute(sql, args):
        hasil.setdefault(kode, {})[bln] = n
    return hasil


def nilai_lonjakan(kt, sebelumnya, rasio=RASIO_DEFAULT, minimal=MINIMAL_DEFAULT):
    """sebelumnya = [K(t-1), K(t-2), K(t-3)]. Mengembalikan (baseline, apakah_lonjakan)."""
    baseline = sum(sebelumnya) / len(sebelumnya)
    return baseline, (kt >= rasio * baseline and kt >= minimal)


def perubahan_persen(kt, kt1):
    if kt1 == 0:
        return None  # kasus baru (bila kt > 0) atau tetap nol
    return (kt - kt1) / kt1 * 100


def status_dari(kt, kt1, lonjakan):
    if lonjakan:
        return "lonjakan"
    if kt1 == 0 and kt > 0:
        return "baru"
    if kt > kt1:
        return "naik"
    if kt < kt1:
        return "turun"
    return "stabil"


def ringkasan(conn, bulan, rasio=RASIO_DEFAULT, minimal=MINIMAL_DEFAULT):
    """Satu baris per diagnosis yang muncul di bulan t s.d. t-3."""
    bl = daftar_bulan(bulan, 4)  # [t-3, t-2, t-1, t]
    data = hitung_bulanan(conn, bl)
    nama = dict(conn.execute("SELECT kode, nama FROM diagnosis"))
    dinilai = baseline_tersedia(bulan, bulan_awal_data(conn))
    baris = []
    for kode, per in data.items():
        kt, kt1, kt2, kt3 = (per.get(b, 0) for b in reversed(bl))
        baseline, lonjak = nilai_lonjakan(kt, [kt1, kt2, kt3], rasio, minimal)
        lonjak = lonjak and dinilai
        baris.append({
            "kode": kode, "nama": nama.get(kode, kode), "kt": kt, "kt1": kt1,
            "baseline": round(baseline, 2), "perubahan": None if perubahan_persen(kt, kt1) is None
            else round(perubahan_persen(kt, kt1), 1),
            "ambang": round(rasio * baseline, 2), "lonjakan": lonjak, "dinilai": dinilai, "status": status_dari(kt, kt1, lonjak),
        })
    urutan = {"lonjakan": 0, "baru": 1, "naik": 2, "stabil": 3, "turun": 4}
    baris.sort(key=lambda r: (urutan[r["status"]], -r["kt"], r["kode"]))
    return baris


def seri_tren(conn, akhir, n=12, kode_list=None, rasio=RASIO_DEFAULT, minimal=MINIMAL_DEFAULT, maks_seri=5):
    """Data grafik tren: n bulan sampai 'akhir', plus penanda lonjakan per titik."""
    bulan = daftar_bulan(akhir, n)
    dengan_baseline = daftar_bulan(akhir, n + 3)
    data = hitung_bulanan(conn, dengan_baseline, kode_list)
    if not kode_list:  # default: diagnosis terbanyak pada jendela waktu
        total = {k: sum(v.get(b, 0) for b in bulan) for k, v in data.items()}
        kode_list = [k for k, _ in sorted(total.items(), key=lambda x: (-x[1], x[0]))[:maks_seri] if total[k] > 0]
    nama = dict(conn.execute("SELECT kode, nama FROM diagnosis"))
    awal = bulan_awal_data(conn)
    seri = []
    for kode in kode_list[:maks_seri]:
        per = data.get(kode, {})
        nilai, tanda = [], []
        for b in bulan:
            kt = per.get(b, 0)
            sebelum = [per.get(geser_bulan(b, -i), 0) for i in (1, 2, 3)]
            nilai.append(kt)
            tanda.append(nilai_lonjakan(kt, sebelum, rasio, minimal)[1] and baseline_tersedia(b, awal))
        seri.append({"kode": kode, "nama": nama.get(kode, kode), "nilai": nilai, "lonjakan": tanda})
    return {"bulan": bulan, "seri": seri, "awal_data": awal}


def demografi(conn, akhir, n=12, kode=None):
    """Jumlah kasus per kelompok umur dan jenis kelamin pada n bulan sampai 'akhir'."""
    bulan = daftar_bulan(akhir, n)
    sql = f"""SELECT p.tanggal_lahir, p.jenis_kelamin, k.tanggal_kunjungan
             FROM {KASUS} JOIN pasien p ON p.id = k.id_pasien
             WHERE strftime('%Y-%m', k.tanggal_kunjungan) BETWEEN ? AND ?"""
    args = [bulan[0], bulan[-1]]
    if kode:
        sql += " AND k.kode_icd = ?"
        args.append(kode)
    hasil = {g: {"Laki-laki": 0, "Perempuan": 0} for g, _, _ in KELOMPOK_UMUR}
    for lahir, jk, tgl in conn.execute(sql, args):
        hasil[kelompok_umur(umur_pada(lahir, tgl))][jk] += 1
    return {"dari": bulan[0], "sampai": bulan[-1],
            "kelompok": [{"kelompok": g, **hasil[g]} for g, _, _ in KELOMPOK_UMUR]}
