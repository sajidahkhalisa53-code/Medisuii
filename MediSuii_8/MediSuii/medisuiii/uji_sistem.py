"""
Skrip pengujian MediSuii sesuai proposal BAB III (pengujian sistem).
Jalankan:  python uji_sistem.py      (hasil juga disimpan ke hasil_pengujian.txt)

Pengujian memakai basis data sementara, jadi data asli tidak tersentuh:
  - MySQL (XAMPP): database uji bernama rekamedis_uji_1, _2, ... dibuat lalu dihapus lagi
  - SQLite        : file sementara
Basis data yang diuji mengikuti config.ini. Untuk memaksa SQLite: python uji_sistem.py sqlite
"""

import os
import random
import sys
import tempfile
from collections import Counter

import math

if len(sys.argv) > 1 and sys.argv[1] in ("sqlite", "mysql"):
    os.environ["REKAMEDIS_DB"] = sys.argv[1]  # harus sebelum modul db dimuat

import app
import db
import prediksi
import tren
from simulasi import KODE_LONJAKAN, MUSIM_HUJAN, POLA, TREN_NAIK, isi_simulasi, poisson

baris_hasil, jumlah = [], Counter()


def catat(teks=""):
    print(teks)
    baris_hasil.append(teks)


def cek(nama, kondisi, detail=""):
    jumlah["LULUS" if kondisi else "GAGAL"] += 1
    catat(f"  [{'LULUS' if kondisi else 'GAGAL'}] {nama}" + (f"  -> {detail}" if detail else ""))


def harap_galat(fungsi, kunci=None, status=400):
    try:
        fungsi()
    except app.ApiError as e:
        return e.status == status and (kunci is None or kunci in e.tambahan.get("galat", {})), e
    return False, None


DB_UJI = []


def db_baru():
    if db.pakai_mysql():
        target = f"rekamedis_uji_{len(DB_UJI) + 1}"
        db.hapus_database(target)
        DB_UJI.append(target)
    else:
        target = os.path.join(tempfile.mkdtemp(), "uji.db")
    app.inisialisasi_db(target)
    c = app.koneksi(target)
    with c:  # dokter id 1: dokter penanggung jawab pasien uji (PASIEN)
        c.execute("INSERT INTO dokter (nama, spesialisasi) VALUES ('dr. Rina Kusuma', 'Dokter Umum')")
    return target, c


PASIEN = dict(nik="3578010101050001", nama="Budi Santoso", tanggal_lahir="2005-01-01",
              jenis_kelamin="Laki-laki", golongan_darah="O", alamat="Surabaya", no_telepon="0812", id_dokter=1)


def uji_1_2_3_4():
    path, c = db_baru()
    with c:
        id1 = app.tambah_pasien(c, PASIEN)["id"]
    id_dr = PASIEN["id_dokter"]

    catat("\n1. PENGUJIAN VALIDASI INPUT")
    for nama, data, kunci in [
        ("NIK kurang dari 16 angka", {**PASIEN, "nik": "35780101"}, "nik"),
        ("NIK mengandung huruf", {**PASIEN, "nik": "357801010105ABCD"}, "nik"),
        ("NIK sudah terdaftar", PASIEN, "nik"),
        ("Format tanggal lahir salah", {**PASIEN, "nik": "3578010101050009", "tanggal_lahir": "01-01-2005"}, "tanggal_lahir"),
        ("Tanggal lahir tidak ada di kalender (30 Feb)", {**PASIEN, "nik": "3578010101050009", "tanggal_lahir": "2005-02-30"}, "tanggal_lahir"),
        ("Tanggal lahir di masa depan", {**PASIEN, "nik": "3578010101050009", "tanggal_lahir": "2099-01-01"}, "tanggal_lahir"),
        ("Pasien tanpa dokter penanggung jawab", {**PASIEN, "nik": "3578010101050009", "id_dokter": ""}, "id_dokter"),
        ("Dokter penanggung jawab tidak terdaftar", {**PASIEN, "nik": "3578010101050009", "id_dokter": 999}, "id_dokter"),
    ]:
        ok, e = harap_galat(lambda: app.tambah_pasien(c, data), kunci)
        cek(nama + " ditolak", ok, e.tambahan["galat"][kunci] if ok else "")
    kj = dict(id_pasien=id1, tanggal_kunjungan="2026-01-10", kode_icd="J06.9", id_dokter=id_dr)
    ok, e = harap_galat(lambda: app.tambah_kunjungan(c, {**kj, "tanggal_kunjungan": "2004-12-31"}), "tanggal_kunjungan")
    cek("Tanggal kunjungan sebelum tanggal lahir ditolak", ok, e.tambahan["galat"]["tanggal_kunjungan"] if ok else "")
    ok, e = harap_galat(lambda: app.tambah_kunjungan(c, {**kj, "kode_icd": "X99.9"}), "kode_icd")
    cek("Kode diagnosis tidak terdaftar ditolak", ok, e.tambahan["galat"]["kode_icd"] if ok else "")
    ok, e = harap_galat(lambda: app.tambah_kunjungan(c, {**kj, "id_dokter": ""}), "id_dokter")
    cek("Kunjungan tanpa dokter pemeriksa ditolak", ok, e.tambahan["galat"]["id_dokter"] if ok else "")
    ok, e = harap_galat(lambda: app.tambah_kunjungan(c, {**kj, "id_dokter": 999}), "id_dokter")
    cek("Dokter yang tidak terdaftar ditolak", ok, e.tambahan["galat"]["id_dokter"] if ok else "")
    ok, e = harap_galat(lambda: app.tambah_dokter(c, {"nama": "   ", "spesialisasi": "Dokter Gigi"}), "nama")
    cek("Dokter baru tanpa nama ditolak", ok, e.tambahan["galat"]["nama"] if ok else "")
    for nama, data, kunci in [
        ("Penyakit baru dengan format kode salah (B8)", {"kode": "B8", "nama": "Skabies"}, "kode"),
        ("Penyakit baru dengan kode yang sudah ada (A09)", {"kode": "A09", "nama": "Diare akut"}, "kode"),
        ("Penyakit baru dengan nama yang sudah ada (beda kode)", {"kode": "K59.1", "nama": "hipertensi  ESENSIAL"}, "nama"),
    ]:
        ok, e = harap_galat(lambda: app.tambah_diagnosis(c, data), kunci)
        cek(nama + " ditolak", ok, e.tambahan["galat"][kunci] if ok else "")
    with c:
        app.tambah_diagnosis(c, {"kode": "b86", "nama": "Skabies"})
        idg = app.tambah_kunjungan(c, {**kj, "kode_icd": "B86"})["id"]
    cek("Penyakit baru (B86 Skabies, diketik huruf kecil) tersimpan dan langsung bisa dipakai di kunjungan", bool(idg))
    ok, e = harap_galat(lambda: app.hapus_diagnosis(c, "B86"), status=409)
    cek("Diagnosis yang sudah dipakai kunjungan tidak bisa dihapus lewat aplikasi", ok, e.pesan if ok else "")
    ok, e = harap_galat(lambda: app.ubah_diagnosis(c, "B86", {"nama": "Hipertensi esensial"}), "nama")
    cek("Ubah nama diagnosis menjadi nama yang sudah dipakai kode lain ditolak", ok)
    with c:
        app.ubah_diagnosis(c, "B86", {"nama": "Skabies (kudis)"})
    cek("Ubah nama diagnosis tersimpan, kodenya tetap",
        c.execute("SELECT nama FROM diagnosis WHERE kode = 'B86'").fetchone()[0] == "Skabies (kudis)")
    with c:
        app.hapus_kunjungan(c, idg)
        app.hapus_diagnosis(c, "B86")
    cek("Setelah kunjungannya dihapus, diagnosis bisa dihapus",
        not c.execute("SELECT 1 FROM diagnosis WHERE kode = 'B86'").fetchone())

    catat("\n2. PENGUJIAN DETEKSI DUPLIKASI IDENTITAS")
    dup = {**PASIEN, "nik": "3578010101050002", "nama": "budi  SANTOSO"}
    ok, e = harap_galat(lambda: app.tambah_pasien(c, dup), status=409)
    cek("Nama + tanggal lahir identik (beda huruf besar/kecil & spasi) memicu peringatan", ok,
        f"{len(e.tambahan['duplikat'])} data mirip ditampilkan" if ok else "")
    with c:
        hasil = app.tambah_pasien(c, {**dup, "konfirmasi_duplikat": True})
    cek("Setelah petugas mengonfirmasi, data tetap bisa disimpan", bool(hasil.get("id")))

    catat("\n3. PENGUJIAN INTEGRITAS RELASI")
    ok, _ = harap_galat(lambda: app.tambah_kunjungan(c, {**kj, "id_pasien": 999}), "id_pasien")
    cek("Kunjungan untuk pasien tidak terdaftar ditolak program", ok)
    try:
        c.execute("INSERT INTO kunjungan (id_pasien, tanggal_kunjungan, kode_icd) VALUES (999, '2026-01-01', 'J06.9')")
        cek("Foreign key basis data menolak id pasien tidak terdaftar", False)
    except db.IntegrityError as e:
        cek("Foreign key basis data menolak id pasien tidak terdaftar", True, str(e))
    c.rollback()
    with c:
        app.tambah_kunjungan(c, kj)
        app.tambah_kunjungan(c, {**kj, "tanggal_kunjungan": "2026-02-10", "kode_icd": "A09"})
    try:
        with c:
            c.execute("DELETE FROM diagnosis WHERE kode = 'J06.9'")
        cek("Kode diagnosis yang sedang dipakai tidak bisa dihapus", False)
    except db.IntegrityError as e:
        cek("Kode diagnosis yang sedang dipakai tidak bisa dihapus", True, str(e))
    nama_dr = c.execute("""SELECT dr.nama FROM kunjungan k JOIN dokter dr ON dr.id = k.id_dokter
                           WHERE k.id_pasien = ? LIMIT 1""", (id1,)).fetchone()
    cek("Kunjungan tersimpan beserta dokter pemeriksanya", nama_dr and nama_dr[0] == "dr. Rina Kusuma")
    nama_dr = c.execute("SELECT dr.nama FROM pasien p JOIN dokter dr ON dr.id = p.id_dokter WHERE p.id = ?", (id1,)).fetchone()
    cek("Pasien tersimpan beserta dokter penanggung jawabnya", nama_dr and nama_dr[0] == "dr. Rina Kusuma")
    ok, e = harap_galat(lambda: app.hapus_dokter(c, id_dr), status=409)
    cek("Dokter yang sudah tercatat di pasien/kunjungan tidak bisa dihapus lewat aplikasi", ok, e.pesan if ok else "")
    with c:
        id_dr3 = app.tambah_dokter(c, {"nama": "dr. Yoga Pratama", "spesialisasi": "Dokter Umum"})["data"]["id"]
        id_p3 = app.tambah_pasien(c, {**PASIEN, "nik": "3578010101050003", "nama": "Citra", "id_dokter": id_dr3})["id"]
    ok, e = harap_galat(lambda: app.hapus_dokter(c, id_dr3), status=409)
    cek("Dokter penanggung jawab pasien (walau belum ada kunjungan) tidak bisa dihapus", ok, e.pesan if ok else "")
    with c:
        app.ubah_pasien(c, id_p3, {**PASIEN, "nik": "3578010101050003", "nama": "Citra", "id_dokter": id_dr})
        app.hapus_dokter(c, id_dr3)
    cek("Setelah dokter pasien diganti, dokter lama bisa dihapus",
        not c.execute("SELECT 1 FROM dokter WHERE id = ?", (id_dr3,)).fetchone())
    try:
        with c:
            c.execute("DELETE FROM dokter WHERE id = ?", (id_dr,))
        cek("Foreign key basis data menolak hapus dokter yang sedang dipakai", False)
    except db.IntegrityError as e:
        cek("Foreign key basis data menolak hapus dokter yang sedang dipakai", True, str(e))

    catat("\n4. PENGUJIAN KOREKSI DATA (UBAH & HAPUS PER DATA)")
    with c:
        app.ubah_pasien(c, id1, {**PASIEN, "nama": "Budi S."})
    cek("Ubah data pasien menyimpan nilai baru", c.execute("SELECT nama FROM pasien WHERE id=?", (id1,)).fetchone()[0] == "Budi S.")
    ok, _ = harap_galat(lambda: app.ubah_pasien(c, id1, {**PASIEN, "nik": "123"}), "nik")
    cek("Ubah data pasien tetap melewati validasi (NIK salah ditolak)", ok)
    idk = c.execute("SELECT id FROM kunjungan WHERE id_pasien=? ORDER BY id LIMIT 1", (id1,)).fetchone()[0]
    with c:
        app.ubah_kunjungan(c, idk, {**kj, "kode_icd": "A09", "keluhan": "Diare 2 hari"})
    baru = c.execute("SELECT kode_icd, keluhan FROM kunjungan WHERE id=?", (idk,)).fetchone()
    cek("Ubah data kunjungan menyimpan diagnosis & keluhan baru", tuple(baru) == ("A09", "Diare 2 hari"))
    with c:
        id_dr2 = app.tambah_dokter(c, {"nama": "drg. Sari Melati", "spesialisasi": "Dokter Gigi"})["data"]["id"]
        app.ubah_kunjungan(c, idk, {**kj, "kode_icd": "A09", "keluhan": "Diare 2 hari", "id_dokter": id_dr2})
        app.ubah_dokter(c, id_dr2, {"nama": "drg. Sari Melati Putri", "spesialisasi": "Dokter Gigi"})
    baru = c.execute("SELECT dr.nama FROM kunjungan k JOIN dokter dr ON dr.id = k.id_dokter WHERE k.id = ?", (idk,)).fetchone()
    cek("Ganti dokter pada kunjungan dan ubah nama dokter tersimpan", baru[0] == "drg. Sari Melati Putri")
    ok, _ = harap_galat(lambda: app.ubah_kunjungan(c, idk, {**kj, "tanggal_kunjungan": "2099-01-01"}), "tanggal_kunjungan")
    cek("Ubah data kunjungan tetap melewati validasi (tanggal masa depan ditolak)", ok)
    n_awal = c.execute("SELECT COUNT(*) FROM kunjungan WHERE id_pasien=?", (id1,)).fetchone()[0]
    with c:
        app.hapus_kunjungan(c, idk)
    n_akhir = c.execute("SELECT COUNT(*) FROM kunjungan WHERE id_pasien=?", (id1,)).fetchone()[0]
    cek("Hapus satu kunjungan hanya menghapus kunjungan itu", n_akhir == n_awal - 1)
    with c:
        app.hapus_pasien(c, id1)
    sisa = c.execute("SELECT COUNT(*) FROM kunjungan WHERE id_pasien=?", (id1,)).fetchone()[0]
    cek("Hapus pasien ikut menghapus kunjungannya (CASCADE)", sisa == 0)
    ok, _ = harap_galat(lambda: app.hapus_pasien(c, id1), status=404)
    cek("Menghapus data yang sudah tidak ada memberi pesan 'tidak ditemukan'", ok)
    c.close()


def uji_5():
    catat("\n5. PENGUJIAN KETEPATAN ANALISIS TREN (data simulasi)")
    path, c = db_baru()
    with c:
        info = isi_simulasi(c)
    catat(f"  Data simulasi: {info['pasien']} pasien, {info['kunjungan']} kunjungan, {info['dari']} s.d. {info['sampai']}")
    bulan = info["bulan_lonjakan"]
    # perhitungan manual: hitung ulang dari baris mentah tanpa SQL GROUP BY.
    # Satu kasus = (pasien, tanggal, diagnosis) yang unik; baris dobel dihitung sekali.
    manual = Counter()
    for _, tgl, kode in {tuple(b) for b in c.execute("SELECT id_pasien, tanggal_kunjungan, kode_icd FROM kunjungan")}:
        manual[(kode, tgl[:7])] += 1
    hasil = tren.ringkasan(c, bulan)
    beda = [r["kode"] for r in hasil if r["kt"] != manual[(r["kode"], bulan)]
            or r["kt1"] != manual[(r["kode"], tren.geser_bulan(bulan, -1))]]
    cek(f"Jumlah kasus per diagnosis {bulan} sama dengan hitung manual ({len(hasil)} diagnosis)", not beda, ", ".join(beda))
    salah_persen = []
    for r in hasil:
        if r["kt1"]:
            harap = round((r["kt"] - r["kt1"]) / r["kt1"] * 100, 1)
            if r["perubahan"] != harap:
                salah_persen.append(r["kode"])
    cek("Persentase perubahan sesuai rumus [K(t)-K(t-1)]/K(t-1) x 100%", not salah_persen, ", ".join(salah_persen))
    a = next(r for r in hasil if r["kode"] == KODE_LONJAKAN)
    cek(f"Lonjakan diare yang disisipkan ({bulan}) terdeteksi", a["lonjakan"],
        f"K(t)={a['kt']}, rata-rata 3 bln={a['baseline']}, ambang={a['ambang']}")
    beda = []
    for r in hasil:  # hitung ulang aturan lonjakan secara manual untuk SETIAP diagnosis
        k3 = [manual[(r["kode"], tren.geser_bulan(bulan, -i))] for i in (1, 2, 3)]
        harap = manual[(r["kode"], bulan)] >= tren.RASIO_DEFAULT * sum(k3) / 3 and manual[(r["kode"], bulan)] >= tren.MINIMAL_DEFAULT
        if harap != r["lonjakan"]:
            beda.append(r["kode"])
    lain = [r["kode"] for r in hasil if r["lonjakan"] and r["kode"] != KODE_LONJAKAN]
    cek(f"Keputusan lonjakan {len(hasil)} diagnosis sama dengan perhitungan manual", not beda, ", ".join(beda))
    catat(f"  Diagnosis lain yang ikut ditandai pada {bulan}: {', '.join(lain) if lain else 'tidak ada'}"
          " (penanda karena fluktuasi acak; frekuensinya diukur pada uji parameter di bawah)")
    awal = tren.bulan_awal_data(c)
    cek(f"Bulan tanpa data 3 bulan sebelumnya ({awal}) tidak dinilai", not any(r["lonjakan"] for r in tren.ringkasan(c, awal)))

    # Kunjungan yang tercatat dobel (pasien, tanggal, diagnosis sama) hanya dihitung sekali
    sebelum = {r["kode"]: r["kt"] for r in hasil}
    rekap_sebelum = {r["kode"]: r["jumlah"] for r in app.rekap_diagnosis(c, bulan)}
    contoh = c.execute("""SELECT id_pasien, tanggal_kunjungan, kode_icd FROM kunjungan
                          WHERE strftime('%Y-%m', tanggal_kunjungan) = ? ORDER BY id LIMIT 5""", (bulan,)).fetchall()
    with c:
        for idp, tgl, kode in contoh:
            c.execute("INSERT INTO kunjungan (id_pasien, tanggal_kunjungan, kode_icd) VALUES (?, ?, ?)", (idp, tgl, kode))
    sesudah = {r["kode"]: r["kt"] for r in tren.ringkasan(c, bulan)}
    rekap_sesudah = {r["kode"]: r["jumlah"] for r in app.rekap_diagnosis(c, bulan)}
    cek(f"{len(contoh)} kunjungan yang diinput dobel tidak menambah jumlah kasus (COUNT DISTINCT)",
        sebelum == sesudah and rekap_sebelum == rekap_sesudah)
    if db.pakai_mysql():
        view = {(k, b): n for b, k, n in c.execute(
            "SELECT bulan, kode_icd, jumlah_kasus FROM v_kasus_bulanan WHERE bulan = ?", (bulan,))}
        cek("VIEW v_kasus_bulanan di phpMyAdmin menghasilkan angka yang sama dengan aplikasi",
            all(view.get((k, bulan), 0) == n for k, n in sesudah.items()))
    c.close()


def uji_parameter(n=300):
    catat(f"\n   Dasar pemilihan parameter lonjakan (simulasi Monte Carlo {n} kali, 20 diagnosis x 12 bulan):")
    catat("   rasio  minimal | penanda palsu/bulan | lonjakan terdeteksi")
    for rasio, minimal in [(1.5, 5), (1.5, 8), (2.0, 5), (2.0, 8), (2.5, 5)]:
        palsu = deteksi = 0
        for seed in range(n):
            rng = random.Random(seed)
            for kode, (rata, musim, _) in POLA.items():
                nilai = []
                for i in range(15):
                    bl = (i + 9) % 12 + 1
                    lam = rata * (musim if bl in MUSIM_HUJAN else 1) * (3 if kode == KODE_LONJAKAN and i == 14 else 1)
                    nilai.append(poisson(rng, lam))
                for t in range(3, 15):
                    tanda = tren.nilai_lonjakan(nilai[t], nilai[t - 3:t], rasio, minimal)[1]
                    if kode == KODE_LONJAKAN and t == 14:
                        deteksi += tanda
                    else:
                        palsu += tanda
        tanda_default = "  <- default" if (rasio, minimal) == (tren.RASIO_DEFAULT, tren.MINIMAL_DEFAULT) else ""
        catat(f"   {rasio:>4}   {minimal:>4}   | {palsu / n / 12:>10.2f}          | {deteksi / n * 100:>6.0f}%{tanda_default}")


def uji_6():
    catat("\n6. PENGARUH KUALITAS DATA TERHADAP TREN")
    path, c = db_baru()
    with c:
        info = isi_simulasi(c)
    bulan = info["bulan_lonjakan"]
    rng = random.Random(7)
    varian = {"A09": ["A09", "Diare", "diare", "GE", "Gastroenteritis", "diare akut"],
              "J06.9": ["J06.9", "ISPA", "ispa", "Infeksi saluran napas atas", "batuk pilek"]}
    bersih, kotor = Counter(), Counter()
    for kode, tgl in c.execute("SELECT kode_icd, tanggal_kunjungan FROM kunjungan"):
        bersih[(kode, tgl[:7])] += 1
        teks = rng.choice(varian[kode]) if kode in varian else kode  # diagnosis diketik bebas
        n = 2 if rng.random() < 0.10 else 1                          # 10% kunjungan tercatat ganda
        kotor[(teks, tgl[:7])] += n
    bln = tren.daftar_bulan(bulan, 4)
    catat(f"  Data kotor: diagnosis diketik bebas (mis. 'Diare', 'diare', 'GE') + 10% kunjungan tercatat ganda.")
    catat(f"  Kasus diare per bulan    : {'  '.join(b for b in bln)}")
    catat(f"    data tervalidasi (A09) : {'  '.join(f'{bersih[(KODE_LONJAKAN, b)]:>7}' for b in bln)}")
    catat(f"    data kotor, teks 'Diare': {' '.join(f'{kotor[('Diare', b)]:>7}' for b in bln)}")
    v_bersih = [bersih[(KODE_LONJAKAN, b)] for b in bln]
    v_kotor = [kotor[("Diare", b)] for b in bln]
    d_bersih = tren.nilai_lonjakan(v_bersih[3], v_bersih[:3])[1]
    d_kotor = tren.nilai_lonjakan(v_kotor[3], v_kotor[:3])[1]
    catat(f"  Lonjakan diare {bulan} terdeteksi?  data tervalidasi: {'YA' if d_bersih else 'TIDAK'}  |  "
          f"data kotor: {'YA' if d_kotor else 'TIDAK'}")
    total_b = sum(v for (k, b), v in bersih.items() if b == bulan)
    total_k = sum(v for (k, b), v in kotor.items() if b == bulan)
    catat(f"  Total kunjungan {bulan}: data tervalidasi {total_b}, data kotor {total_k} "
          f"(selisih +{(total_k - total_b) / total_b * 100:.1f}% akibat pencatatan ganda)")
    pecahan = len({k for (k, b) in kotor if b == bulan}) - len({k for (k, b) in bersih if b == bulan})
    catat(f"  Satu penyakit terpecah menjadi beberapa kategori: +{pecahan} kategori diagnosis 'palsu' pada {bulan}")
    # data kotor memecah satu penyakit ke beberapa label, jadi label 'Diare' hanya menangkap sebagian kecil kasus
    cek("Validasi data membuat lonjakan terbaca utuh, sedangkan data kotor hanya menangkap sebagian",
        d_bersih and v_kotor[3] < v_bersih[3] / 2,
        f"lonjakan {bulan}: data tervalidasi {v_bersih[3]} kasus, label 'Diare' di data kotor {v_kotor[3]} kasus")
    c.close()


def uji_mode():
    catat("\n8. PENGUJIAN PEMISAHAN MODE OPERASIONAL RIIL DAN MODE DEMO")
    _, riil = db_baru()
    _, demo = db_baru()
    with riil:
        app.tambah_pasien(riil, PASIEN)
    ok, e = harap_galat(lambda: app.siapkan_demo(riil, app.MODE_RIIL, paksa=True), status=403)
    cek("Data simulasi tidak bisa dimuat di Mode Operasional Riil", ok, e.pesan if ok else "")
    with demo:
        h1 = app.siapkan_demo(demo, app.MODE_DEMO)
    n1 = demo.execute("SELECT COUNT(*) FROM kunjungan").fetchone()[0]
    cek("Masuk Mode Demo pertama kali langsung memuat data simulasi", h1["diisi"] and n1 > 1000, f"{n1} kunjungan")
    n_dr = demo.execute("SELECT COUNT(*) FROM dokter").fetchone()[0]
    tanpa_dr = demo.execute("SELECT COUNT(*) FROM kunjungan WHERE id_dokter IS NULL").fetchone()[0]
    tanpa_dr += demo.execute("SELECT COUNT(*) FROM pasien WHERE id_dokter IS NULL").fetchone()[0]
    sama = demo.execute("""SELECT AVG(CASE WHEN k.id_dokter = p.id_dokter THEN 1.0 ELSE 0 END) FROM kunjungan k
                           JOIN pasien p ON p.id = k.id_pasien""").fetchone()[0]
    cek("Data demo: setiap pasien punya dokter penanggung jawab & setiap kunjungan punya dokter pemeriksa",
        n_dr > 0 and tanpa_dr == 0, f"{n_dr} dokter, {float(sama) * 100:.0f}% kunjungan diperiksa dokter pasien sendiri")
    with demo:
        idp = demo.execute("SELECT id FROM pasien ORDER BY id LIMIT 1").fetchone()[0]
        app.hapus_pasien(demo, idp)  # latihan: hapus satu pasien demo
        h2 = app.siapkan_demo(demo, app.MODE_DEMO)
    cek("Masuk Mode Demo lagi tidak menimpa data latihan (data masih bulan ini)", not h2["diisi"])
    with demo:
        app.siapkan_demo(demo, app.MODE_DEMO, paksa=True)
    n3 = demo.execute("SELECT COUNT(*) FROM kunjungan").fetchone()[0]
    cek("Reset data demo mengembalikan data simulasi awal", n3 == n1, f"{n3} kunjungan")
    n_riil = riil.execute("SELECT COUNT(*) FROM pasien").fetchone()[0]
    cek("Data Mode Operasional Riil tidak tersentuh oleh data/reset demo", n_riil == 1, f"{n_riil} pasien riil")
    riil.close()
    demo.close()


def uji_migrasi_dokter():
    catat("\n10. PENGUJIAN PEMBARUAN DATABASE LAMA (KOLOM DOKTER)")
    # skema versi sebelum fitur dokter (tanpa tabel dokter dan tanpa kolom id_dokter)
    lama = [
        "CREATE TABLE pasien (id INTEGER PRIMARY KEY AUTOINCREMENT, nik VARCHAR(16) NOT NULL UNIQUE, "
        "nama VARCHAR(100) NOT NULL, tanggal_lahir DATE NOT NULL, jenis_kelamin VARCHAR(10) NOT NULL, "
        "golongan_darah VARCHAR(2), alamat VARCHAR(255), no_telepon VARCHAR(20))",
        "CREATE TABLE diagnosis (kode VARCHAR(10) PRIMARY KEY, nama VARCHAR(100) NOT NULL)",
        "CREATE TABLE kunjungan (id INTEGER PRIMARY KEY AUTOINCREMENT, id_pasien INTEGER NOT NULL, "
        "tanggal_kunjungan DATE NOT NULL, keluhan TEXT, kode_icd VARCHAR(10) NOT NULL, tindakan TEXT, catatan TEXT, "
        "FOREIGN KEY (id_pasien) REFERENCES pasien(id) ON DELETE CASCADE, "
        "FOREIGN KEY (kode_icd) REFERENCES diagnosis(kode) ON DELETE RESTRICT)",
    ]
    if db.pakai_mysql():
        target = f"rekamedis_uji_{len(DB_UJI) + 1}"
        db.hapus_database(target)
        DB_UJI.append(target)
        srv = db._server_mysql()
        with srv.cursor() as k:
            k.execute(f"CREATE DATABASE `{target}`")
            k.execute(f"USE `{target}`")
            for perintah in lama:
                k.execute(perintah.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "INT AUTO_INCREMENT PRIMARY KEY")
                          .replace("INTEGER", "INT") + " ENGINE=InnoDB")
        srv.close()
    else:
        import sqlite3
        target = os.path.join(tempfile.mkdtemp(), "lama.db")
        with sqlite3.connect(target) as conn_lama:
            conn_lama.executescript(";".join(lama) + ";")
    c = app.koneksi(target)
    with c:
        c.execute("INSERT INTO diagnosis (kode, nama) VALUES ('J06.9', 'ISPA')")
        c.execute("""INSERT INTO pasien (nik, nama, tanggal_lahir, jenis_kelamin)
                     VALUES ('3578010101050001', 'Budi Santoso', '2005-01-01', 'Laki-laki')""")
        c.execute("INSERT INTO kunjungan (id_pasien, tanggal_kunjungan, kode_icd) VALUES (1, '2026-01-10', 'J06.9')")
    c.close()
    app.inisialisasi_db(target)
    c = app.koneksi(target)
    ada = all("id_dokter" in c.execute(f"SELECT * FROM {t}").fetchone().keys() for t in ("pasien", "kunjungan"))
    cek("Database lama otomatis mendapat tabel dokter & kolom id_dokter di pasien dan kunjungan", ada)
    utuh = [c.execute(f"SELECT COUNT(*) FROM {t} WHERE id_dokter IS NULL").fetchone()[0] for t in ("pasien", "kunjungan")]
    cek("Data pasien & kunjungan lama tetap utuh (dokternya kosong)", utuh == [1, 1])
    for t in ("pasien", "kunjungan"):
        try:
            with c:
                c.execute(f"UPDATE {t} SET id_dokter = 999")
            cek(f"Kolom {t}.id_dokter hasil pembaruan juga dijaga foreign key", False)
        except db.IntegrityError as e:
            cek(f"Kolom {t}.id_dokter hasil pembaruan juga dijaga foreign key", True, str(e))
    c.close()


def uji_bagikan():
    catat("\n9. PENGUJIAN AKSES BERBAGI (LOGIN PEMILIK & TAMU)")
    app.BAGIKAN.update(aktif=True, sandi={"pemilik": "sandi-pemilik-uji", "tamu": "tamu-uji"})
    ok, e = harap_galat(lambda: app.masuk("sandi-ngawur"), status=401)
    cek("Kata sandi salah ditolak", ok, e.pesan if ok else "")
    token_t, peran_t = app.masuk("tamu-uji")
    cek("Sandi tamu masuk dengan peran tamu (hanya Mode Demo)", peran_t == "tamu" and app.SESI[token_t] == "tamu")
    token_p, peran_p = app.masuk("sandi-pemilik-uji")
    cek("Sandi pemilik masuk dengan peran pemilik (akses penuh)", peran_p == "pemilik" and token_p != token_t)
    app.BAGIKAN.update(aktif=False, sandi={})
    app.SESI.clear()


def deret_simulasi(rng, n):
    """Jumlah kasus bulanan per diagnosis mengikuti pola simulasi (tanpa lonjakan sisipan)."""
    hasil = {}
    for kode, (rata, musim, _) in POLA.items():
        nilai = []
        for i in range(n):
            bl = (i + 10) % 12 + 1  # bulan pertama = Oktober
            nilai.append(poisson(rng, rata * (musim if bl in MUSIM_HUJAN else 1) * (1 + TREN_NAIK.get(kode, 0)) ** i))
        hasil[kode] = nilai
    return hasil


def uji_7(n=60, riwayat=36, h=3):
    catat("\n7. PENGUJIAN PREDIKSI TREN PENYAKIT")
    # a. perhitungan metode dibandingkan hitung manual
    lvl, _ = prediksi._ses_jalan([10, 12, 11], 0.5)
    cek("SES dihitung sesuai rumus (y=10,12,11; alfa=0,5 -> level 11)", abs(lvl - 11) < 1e-9, f"level = {lvl}")
    konstan = [7] * 24
    p = prediksi.pilih_dan_ramal(konstan)
    cek("Deret konstan (7 kasus/bulan) diprediksi tepat 7 dengan galat 0",
        all(abs(r["prediksi"] - 7) < 1e-9 for r in p["ramalan"]) and p["evaluasi"][p["terpilih"]]["mae"] < 1e-9)
    musiman = [round(20 + 10 * math.sin(2 * math.pi * i / 12)) for i in range(39)]
    p = prediksi.pilih_dan_ramal(musiman[:36])
    galat = sum(abs(a - r["prediksi"]) for a, r in zip(musiman[36:], p["ramalan"])) / 3
    cek("Deret musiman jelas: Holt-Winters terpilih dan galat prediksi < 2 kasus", p["terpilih"] == "hw" and galat < 2,
        f"metode = {p['terpilih']}, galat rata-rata = {galat:.2f}")
    p = prediksi.pilih_dan_ramal(musiman[:20])
    cek("Riwayat < 36 bulan: Holt-Winters tidak dipakai (data musim belum cukup)", p["evaluasi"]["hw"] is None and p["terpilih"] == "ses")

    # b. akurasi pada data simulasi (prediksi dibandingkan data yang 'belum terjadi')
    catat(f"\n   Akurasi prediksi {h} bulan ke depan ({n} simulasi x 20 diagnosis, riwayat {riwayat} bulan):")
    galat, total, masuk, jumlah_titik = Counter(), 0, 0, 0
    per_metode = Counter()
    for seed in range(n):
        data = deret_simulasi(random.Random(seed), riwayat + h)
        for kode, v in data.items():
            y, nanti = v[:riwayat], v[riwayat:]
            total += sum(nanti)
            hasil = prediksi.pilih_dan_ramal(y, h)
            per_metode[hasil["terpilih"]] += 1
            galat["otomatis (SES/Holt-Winters)"] += sum(abs(a - r["prediksi"]) for a, r in zip(nanti, hasil["ramalan"]))
            for a, r in zip(nanti, hasil["ramalan"]):
                masuk += r["bawah"] <= a <= r["atas"]
                jumlah_titik += 1
            for m in ("ses", "hw", "naif"):
                ramal = [max(0.0, x) for x in prediksi.MODEL[m](y)["ramal"](h)]
                galat[prediksi.METODE[m]] += sum(abs(a - b) for a, b in zip(nanti, ramal))
    catat("   metode                                         | WAPE (makin kecil makin akurat)")
    for m, e in sorted(galat.items(), key=lambda x: x[1]):
        catat(f"   {m:46s} | {e / total * 100:5.1f}%")
    catat(f"   Metode yang terpilih otomatis: SES {per_metode['ses']} kali, Holt-Winters {per_metode['hw']} kali")
    otomatis = galat["otomatis (SES/Holt-Winters)"] / total
    naif = galat[prediksi.METODE["naif"]] / total
    cek("Prediksi otomatis lebih akurat daripada metode naif", otomatis < naif,
        f"WAPE {otomatis * 100:.1f}% vs {naif * 100:.1f}% ({(1 - otomatis / naif) * 100:.0f}% lebih kecil)")
    cakupan = masuk / jumlah_titik * 100
    cek("Rentang prediksi 95% memuat sebagian besar kasus aktual (>= 85%)", cakupan >= 85, f"cakupan {cakupan:.1f}%")


if __name__ == "__main__":
    catat("PENGUJIAN SISTEM MEDISUII (proposal BAB III, Pengujian Sistem)")
    catat(f"Basis data yang diuji: {db.keterangan()}")
    catat("=" * 60)
    uji_1_2_3_4()
    uji_5()
    uji_parameter()
    uji_6()
    uji_7()
    uji_mode()
    uji_bagikan()
    uji_migrasi_dokter()
    for nama in DB_UJI:
        db.hapus_database(nama)
    catat("\n" + "=" * 60)
    catat(f"RINGKASAN: {jumlah['LULUS']} lulus, {jumlah['GAGAL']} gagal")
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hasil_pengujian.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(baris_hasil) + "\n")
