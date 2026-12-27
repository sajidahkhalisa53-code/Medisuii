import csv
import hmac
import io
import json
import os
import re
import secrets
import socket
import sqlite3
import threading
import time
import urllib.request
import webbrowser
from datetime import date, datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import db
import prediksi
import tren
from diagnosis_icd import DIAGNOSIS
from simulasi import isi_simulasi

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
PORT_AWAL = 8765
JALUR = "medisuii"  # aplikasi dibuka di http://localhost/medisuii (lewat Apache XAMPP) atau http://127.0.0.1:8765/medisuii

KOLOM_PASIEN = ["id", "nik", "nama", "tanggal_lahir", "jenis_kelamin",
                "golongan_darah", "alamat", "no_telepon", "id_dokter"]
KOLOM_KUNJUNGAN = ["id", "id_pasien", "tanggal_kunjungan", "keluhan",
                   "kode_icd", "tindakan", "catatan", "id_dokter"]

kunci_tulis = threading.Lock()  

MODE_RIIL, MODE_DEMO = "riil", "demo"
LABEL_MODE = {MODE_RIIL: "Mode Operasional Riil", MODE_DEMO: "Mode Demo / RS Coba"}

BAGIKAN = {"aktif": False, "sandi": {}}
SESI = {}


def masuk(sandi):
    for peran in ("pemilik", "tamu"):
        benar = BAGIKAN["sandi"].get(peran, "")
        if benar and hmac.compare_digest(sandi.encode(), benar.encode()):
            token = secrets.token_urlsafe(32)
            SESI[token] = peran
            return token, peran
    time.sleep(1)
    raise ApiError(401, "Kata sandi salah.")


def koneksi(target=None):
    """Koneksi ke basis data sesuai config.ini (MySQL/XAMPP atau SQLite). Lihat db.py."""
    return db.koneksi(target)


def inisialisasi_db(target=None):
    """Buat database, tabel, view, dan isi referensi ICD-10 bila belum ada."""
    if not db.pakai_mysql():
        path = target or db.FILE_SQLITE
        if os.path.exists(path):
            with sqlite3.connect(path) as lama:
                kolom = [r[1] for r in lama.execute("PRAGMA table_info(kunjungan)")]
            if kolom and "kode_icd" not in kolom:
                cadangan = path.replace(".db", f"_versi_lama_{datetime.now():%Y%m%d%H%M%S}.db")
                os.rename(path, cadangan)
                print(f"  [i] Basis data versi lama disimpan sebagai {os.path.basename(cadangan)}")
    db.buat_skema(target, DIAGNOSIS)


def baris_ke_dict(baris):
    return [dict(b) for b in baris]

class ApiError(Exception):
    def __init__(self, status, pesan, **tambahan):
        super().__init__(pesan)
        self.status, self.pesan, self.tambahan = status, pesan, tambahan


def teks(body, kunci):
    return str(body.get(kunci) or "").strip()


def cek_dokter(conn, body, galat, pesan_kosong):
    """Baca id_dokter dari isian form dan pastikan dokternya terdaftar."""
    try:
        id_dokter = int(body.get("id_dokter"))
    except (TypeError, ValueError):
        id_dokter = None
    if not id_dokter:
        galat["id_dokter"] = pesan_kosong
    elif not conn.execute("SELECT 1 FROM dokter WHERE id = ?", (id_dokter,)).fetchone():
        galat["id_dokter"] = "Dokter tidak terdaftar."
    return id_dokter


def cek_tanggal(nilai, label):
    """Kembalikan (tanggal_baku, pesan_error)."""
    if not nilai:
        return None, f"{label} wajib diisi."
    try:
        tgl = datetime.strptime(nilai, "%Y-%m-%d").date()
    except ValueError:
        return None, f"{label} harus berformat YYYY-MM-DD dan ada di kalender."
    if tgl > date.today():
        return None, f"{label} tidak boleh di masa depan."
    return tgl.isoformat(), None


def validasi_pasien(conn, body, id_pasien=None):
    galat, d = {}, {}
    d["nik"] = teks(body, "nik")
    if len(d["nik"]) != 16 or not d["nik"].isdigit():
        galat["nik"] = "NIK harus tepat 16 digit angka (tanpa huruf/spasi)."
    else:
        ada = conn.execute("SELECT id, nama FROM pasien WHERE nik = ? AND id IS NOT ?",
                           (d["nik"], id_pasien)).fetchone()
        if ada:
            galat["nik"] = f"NIK sudah terdaftar atas nama {ada['nama']} (ID {ada['id']})."

    d["nama"] = " ".join(teks(body, "nama").split())
    if not d["nama"]:
        galat["nama"] = "Nama wajib diisi."
    elif len(d["nama"]) > 100:
        galat["nama"] = "Nama maksimal 100 karakter."

    d["tanggal_lahir"], err = cek_tanggal(teks(body, "tanggal_lahir"), "Tanggal lahir")
    if err:
        galat["tanggal_lahir"] = err
    elif id_pasien:  
        pertama = conn.execute("SELECT MIN(tanggal_kunjungan) FROM kunjungan WHERE id_pasien = ?",
                               (id_pasien,)).fetchone()[0]
        if pertama and d["tanggal_lahir"] > pertama:
            galat["tanggal_lahir"] = f"Tanggal lahir tidak boleh setelah kunjungan pertama pasien ({pertama})."

    d["jenis_kelamin"] = teks(body, "jenis_kelamin")
    if d["jenis_kelamin"] not in ("Laki-laki", "Perempuan"):
        galat["jenis_kelamin"] = "Pilih jenis kelamin."

    d["golongan_darah"] = teks(body, "golongan_darah").upper() or "-"
    if d["golongan_darah"] not in ("A", "B", "AB", "O", "-"):
        galat["golongan_darah"] = "Pilihan: A, B, AB, O, atau -."

    d["alamat"] = teks(body, "alamat")
    if len(d["alamat"]) > 255:
        galat["alamat"] = "Alamat maksimal 255 karakter."
    d["no_telepon"] = teks(body, "no_telepon")
    if len(d["no_telepon"]) > 20:
        galat["no_telepon"] = "Nomor telepon maksimal 20 karakter."
    if d["no_telepon"] and not d["no_telepon"].replace("+", "", 1).replace("-", "").replace(" ", "").isdigit():
        galat["no_telepon"] = "Nomor telepon hanya boleh berisi angka."
    d["id_dokter"] = cek_dokter(conn, body, galat, "Pilih dokter penanggung jawab pasien.")

    if galat:
        raise ApiError(400, "Periksa kembali isian yang ditandai.", galat=galat)

    if not body.get("konfirmasi_duplikat"):
        duplikat = conn.execute("""SELECT id, nik, nama, tanggal_lahir FROM pasien
                                   WHERE LOWER(nama) = LOWER(?) AND tanggal_lahir = ? AND id IS NOT ?""",
                                (d["nama"], d["tanggal_lahir"], id_pasien)).fetchall()
        if duplikat:
            raise ApiError(409, "Indikasi duplikasi: sudah ada pasien dengan nama dan tanggal lahir yang sama.",
                           duplikat=baris_ke_dict(duplikat))
    return d


def validasi_kunjungan(conn, body):
    galat, d = {}, {}
    try:
        d["id_pasien"] = int(body.get("id_pasien"))
    except (TypeError, ValueError):
        d["id_pasien"] = None
    pasien = conn.execute("SELECT tanggal_lahir FROM pasien WHERE id = ?", (d["id_pasien"],)).fetchone() \
        if d["id_pasien"] else None
    if not pasien:
        galat["id_pasien"] = "Pasien tidak terdaftar."
    d["tanggal_kunjungan"], err = cek_tanggal(teks(body, "tanggal_kunjungan"), "Tanggal kunjungan")
    if err:
        galat["tanggal_kunjungan"] = err
    elif pasien and d["tanggal_kunjungan"] < pasien["tanggal_lahir"]:
        galat["tanggal_kunjungan"] = f"Tanggal kunjungan tidak boleh sebelum tanggal lahir pasien ({pasien['tanggal_lahir']})."
    d["kode_icd"] = teks(body, "kode_icd").upper()
    if not d["kode_icd"]:
        galat["kode_icd"] = "Pilih diagnosis."
    elif not conn.execute("SELECT 1 FROM diagnosis WHERE kode = ?", (d["kode_icd"],)).fetchone():
        galat["kode_icd"] = f"Kode diagnosis {d['kode_icd']} tidak terdaftar di daftar ICD-10."
    for k in ("keluhan", "tindakan", "catatan"):
        d[k] = teks(body, k)
    d["id_dokter"] = cek_dokter(conn, body, galat, "Pilih dokter pemeriksa.")
    if galat:
        raise ApiError(400, "Periksa kembali isian yang ditandai.", galat=galat)
    return d

POLA_ICD10 = re.compile(r"^[A-Z][0-9]{2}(\.[0-9A-Z]{1,2})?$")


def validasi_diagnosis(conn, body, kode_lama=None):
    """kode_lama diisi saat MENGUBAH diagnosis: kodenya tetap (primary key), hanya nama yang diubah."""
    galat, d = {}, {}
    d["kode"] = kode_lama or teks(body, "kode").upper().replace(" ", "")
    if kode_lama:
        pass  
    elif not d["kode"]:
        galat["kode"] = "Kode ICD-10 wajib diisi."
    elif not POLA_ICD10.match(d["kode"]):
        galat["kode"] = "Format kode ICD-10 salah. Contoh yang benar: I10, K29.7, J06.9."
    else:
        ada = conn.execute("SELECT nama FROM diagnosis WHERE kode = ?", (d["kode"],)).fetchone()
        if ada:
            galat["kode"] = f"Kode {d['kode']} sudah terdaftar sebagai \"{ada['nama']}\"."
    d["nama"] = " ".join(teks(body, "nama").split())
    if not d["nama"]:
        galat["nama"] = "Nama penyakit wajib diisi."
    elif len(d["nama"]) > 100:
        galat["nama"] = "Nama penyakit maksimal 100 karakter."
    else:
        ada = conn.execute("SELECT kode FROM diagnosis WHERE LOWER(nama) = LOWER(?) AND kode <> ?",
                           (d["nama"], d["kode"])).fetchone()
        if ada:
            galat["nama"] = f"Penyakit dengan nama ini sudah ada (kode {ada['kode']}). Pilih dari daftar."
    if galat:
        raise ApiError(400, "Periksa kembali isian yang ditandai.", galat=galat)
    return d


def validasi_dokter(body):
    galat, d = {}, {}
    d["nama"] = " ".join(teks(body, "nama").split())
    if not d["nama"]:
        galat["nama"] = "Nama dokter wajib diisi."
    elif len(d["nama"]) > 100:
        galat["nama"] = "Nama dokter maksimal 100 karakter."
    d["spesialisasi"] = " ".join(teks(body, "spesialisasi").split())
    if len(d["spesialisasi"]) > 100:
        galat["spesialisasi"] = "Spesialisasi maksimal 100 karakter."
    if galat:
        raise ApiError(400, "Periksa kembali isian yang ditandai.", galat=galat)
    return d


def ambil_pasien(conn, id_pasien):
    p = conn.execute("SELECT * FROM pasien WHERE id = ?", (id_pasien,)).fetchone()
    if not p:
        raise ApiError(404, "Pasien tidak ditemukan.")
    return p


def ambil_diagnosis(conn, kode):
    d = conn.execute("SELECT * FROM diagnosis WHERE kode = ?", (kode,)).fetchone()
    if not d:
        raise ApiError(404, "Diagnosis tidak ditemukan.")
    return d


def ambil_dokter(conn, id_dokter):
    d = conn.execute("SELECT * FROM dokter WHERE id = ?", (id_dokter,)).fetchone()
    if not d:
        raise ApiError(404, "Dokter tidak ditemukan.")
    return d


def nama_diagnosis(conn, kode):
    r = conn.execute("SELECT nama FROM diagnosis WHERE kode = ?", (kode,)).fetchone()
    return r[0] if r else kode

def rekap_diagnosis(conn, bulan=None, batas=None):
    sql = """SELECT k.kode_icd AS kode, d.nama, COUNT(*) AS jumlah
             FROM """ + tren.KASUS + """ JOIN diagnosis d ON d.kode = k.kode_icd {where}
             GROUP BY k.kode_icd ORDER BY jumlah DESC, k.kode_icd {limit}"""
    where = "WHERE strftime('%Y-%m', k.tanggal_kunjungan) = ?" if bulan else ""
    limit = f"LIMIT {int(batas)}" if batas else ""
    return baris_ke_dict(conn.execute(sql.format(where=where, limit=limit), (bulan,) if bulan else ()))


def dasbor(conn):
    q = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
    bulan_ini = date.today().strftime("%Y-%m")
    bulan_lengkap = tren.bulan_lengkap_terakhir()
    terbaru = conn.execute("""SELECT k.id, k.tanggal_kunjungan, k.kode_icd, d.nama AS nama_diagnosis,
                                     p.id AS id_pasien, p.nama
                              FROM kunjungan k JOIN pasien p ON p.id = k.id_pasien
                              JOIN diagnosis d ON d.kode = k.kode_icd
                              ORDER BY k.tanggal_kunjungan DESC, k.id DESC LIMIT 6""").fetchall()
    return {
        "total_pasien": q("SELECT COUNT(*) FROM pasien"),
        "laki_laki": q("SELECT COUNT(*) FROM pasien WHERE jenis_kelamin = 'Laki-laki'"),
        "perempuan": q("SELECT COUNT(*) FROM pasien WHERE jenis_kelamin = 'Perempuan'"),
        "total_kunjungan": q("SELECT COUNT(*) FROM kunjungan"),
        "jumlah_diagnosis": q("SELECT COUNT(*) FROM diagnosis"),
        "jumlah_dokter": q("SELECT COUNT(*) FROM dokter"),
        "kunjungan_bulan_ini": q("SELECT COUNT(*) FROM kunjungan WHERE strftime('%Y-%m', tanggal_kunjungan) = ?",
                                 bulan_ini),
        "bulan_lengkap": bulan_lengkap,
        "lonjakan": [r for r in tren.ringkasan(conn, bulan_lengkap) if r["lonjakan"]],
        "top_diagnosis": rekap_diagnosis(conn, batas=5),
        "kunjungan_terbaru": baris_ke_dict(terbaru),
    }


def tambah_pasien(conn, body):
    d = validasi_pasien(conn, body)
    cur = conn.execute("""INSERT INTO pasien (nik, nama, tanggal_lahir, jenis_kelamin,
                          golongan_darah, alamat, no_telepon, id_dokter) VALUES (?,?,?,?,?,?,?,?)""",
                       [d[k] for k in KOLOM_PASIEN[1:]])
    return {"id": cur.lastrowid, "pesan": f"Pasien {d['nama']} tersimpan."}


def ubah_pasien(conn, id_pasien, body):
    ambil_pasien(conn, id_pasien)  
    d = validasi_pasien(conn, body, id_pasien)
    conn.execute("""UPDATE pasien SET nik=?, nama=?, tanggal_lahir=?, jenis_kelamin=?,
                    golongan_darah=?, alamat=?, no_telepon=?, id_dokter=? WHERE id=?""",
                 [d[k] for k in KOLOM_PASIEN[1:]] + [id_pasien])
    return {"pesan": f"Data {d['nama']} diperbarui."}


def hapus_pasien(conn, id_pasien):
    p = ambil_pasien(conn, id_pasien)
    n = conn.execute("SELECT COUNT(*) FROM kunjungan WHERE id_pasien = ?", (id_pasien,)).fetchone()[0]
    conn.execute("DELETE FROM pasien WHERE id = ?", (id_pasien,))  
    return {"pesan": f"Pasien {p['nama']} dan {n} kunjungannya dihapus."}


def tambah_kunjungan(conn, body):
    d = validasi_kunjungan(conn, body)
    cur = conn.execute("""INSERT INTO kunjungan (id_pasien, tanggal_kunjungan, keluhan, kode_icd,
                          tindakan, catatan, id_dokter) VALUES (?,?,?,?,?,?,?)""",
                       [d[k] for k in KOLOM_KUNJUNGAN[1:]])
    nama = conn.execute("SELECT nama FROM pasien WHERE id = ?", (d["id_pasien"],)).fetchone()[0]
    return {"id": cur.lastrowid, "pesan": f"Kunjungan {nama} tersimpan."}


def ambil_kunjungan(conn, id_kunjungan):
    k = conn.execute("SELECT * FROM kunjungan WHERE id = ?", (id_kunjungan,)).fetchone()
    if not k:
        raise ApiError(404, "Kunjungan tidak ditemukan.")
    return k


def ubah_kunjungan(conn, id_kunjungan, body):
    ambil_kunjungan(conn, id_kunjungan)
    d = validasi_kunjungan(conn, body)
    conn.execute("""UPDATE kunjungan SET id_pasien=?, tanggal_kunjungan=?, keluhan=?, kode_icd=?,
                    tindakan=?, catatan=?, id_dokter=? WHERE id=?""",
                 [d[k] for k in KOLOM_KUNJUNGAN[1:]] + [id_kunjungan])
    return {"pesan": "Data kunjungan diperbarui."}


def tambah_diagnosis(conn, body):
    d = validasi_diagnosis(conn, body)
    conn.execute("INSERT INTO diagnosis (kode, nama) VALUES (?, ?)", (d["kode"], d["nama"]))
    return {"data": d, "pesan": f"Penyakit {d['nama']} ({d['kode']}) ditambahkan ke daftar diagnosis."}


def ubah_diagnosis(conn, kode, body):
    ambil_diagnosis(conn, kode)
    d = validasi_diagnosis(conn, body, kode_lama=kode)
    conn.execute("UPDATE diagnosis SET nama = ? WHERE kode = ?", (d["nama"], kode))
    return {"data": d, "pesan": f"Nama diagnosis {kode} diubah menjadi {d['nama']}."}


def hapus_diagnosis(conn, kode):
    dg = ambil_diagnosis(conn, kode)
    dipakai = conn.execute("SELECT COUNT(*) FROM kunjungan WHERE kode_icd = ?", (kode,)).fetchone()[0]
    if dipakai:  
        raise ApiError(409, f"{dg['nama']} ({kode}) tidak bisa dihapus karena sudah dipakai di {dipakai} kunjungan. "
                            "Ubah atau hapus kunjungan tersebut terlebih dahulu.")
    conn.execute("DELETE FROM diagnosis WHERE kode = ?", (kode,))
    return {"pesan": f"Diagnosis {dg['nama']} ({kode}) dihapus."}


def tambah_dokter(conn, body):
    d = validasi_dokter(body)
    cur = conn.execute("INSERT INTO dokter (nama, spesialisasi) VALUES (?, ?)", (d["nama"], d["spesialisasi"]))
    return {"data": {"id": cur.lastrowid, **d}, "pesan": f"{d['nama']} ditambahkan ke daftar dokter."}


def ubah_dokter(conn, id_dokter, body):
    ambil_dokter(conn, id_dokter)
    d = validasi_dokter(body)
    conn.execute("UPDATE dokter SET nama = ?, spesialisasi = ? WHERE id = ?", (d["nama"], d["spesialisasi"], id_dokter))
    return {"data": {"id": id_dokter, **d}, "pesan": f"Data {d['nama']} diperbarui."}


def hapus_dokter(conn, id_dokter):
    dk = ambil_dokter(conn, id_dokter)
    pasien = conn.execute("SELECT COUNT(*) FROM pasien WHERE id_dokter = ?", (id_dokter,)).fetchone()[0]
    kunjungan = conn.execute("SELECT COUNT(*) FROM kunjungan WHERE id_dokter = ?", (id_dokter,)).fetchone()[0]
    if pasien or kunjungan:
        dipakai = " dan ".join(x for x in (f"dokter penanggung jawab {pasien} pasien" if pasien else "",
                                           f"pemeriksa di {kunjungan} kunjungan" if kunjungan else "") if x)
        raise ApiError(409, f"{dk['nama']} tidak bisa dihapus karena tercatat sebagai {dipakai}. "
                            "Ganti dokternya di data tersebut terlebih dahulu.")
    conn.execute("DELETE FROM dokter WHERE id = ?", (id_dokter,))
    return {"pesan": f"{dk['nama']} dihapus dari daftar dokter."}


def hapus_kunjungan(conn, id_kunjungan):
    ambil_kunjungan(conn, id_kunjungan)
    conn.execute("DELETE FROM kunjungan WHERE id = ?", (id_kunjungan,))
    return {"pesan": "Kunjungan dihapus."}


def wajib_mode_demo(mode):
    if mode != MODE_DEMO:
        raise ApiError(403, "Data simulasi hanya tersedia di Mode Demo / RS Coba, supaya data riil tidak pernah terhapus.")


def perlu_isi_demo(conn):
    """Isi ulang bila database demo masih kosong atau data simulasinya dibuat pada bulan sebelumnya
    (data simulasi selalu dibuat sampai bulan berjalan agar grafik tren & prediksi tetap mutakhir)."""
    terakhir = conn.execute("SELECT strftime('%Y-%m', MAX(tanggal_kunjungan)) FROM kunjungan").fetchone()[0]
    return terakhir is None or terakhir < date.today().strftime("%Y-%m")


def siapkan_demo(conn, mode, paksa=False):
    """Dipanggil saat pengguna masuk Mode Demo. paksa=True untuk tombol 'Reset data demo'."""
    wajib_mode_demo(mode)
    if not paksa and not perlu_isi_demo(conn):
        return {"diisi": False, "pesan": "Data demo siap."}
    info = isi_simulasi(conn)
    return {"diisi": True, "info": info,
            "pesan": f"Data simulasi dimuat: {info['pasien']} pasien, {info['kunjungan']} kunjungan ({info['dari']} s.d. {info['sampai']})."}


def buat_csv(conn, jenis):
    if jenis == "pasien":
        kolom = KOLOM_PASIEN + ["nama_dokter"]
        baris = conn.execute("""SELECT p.*, dr.nama AS nama_dokter FROM pasien p
                                LEFT JOIN dokter dr ON dr.id = p.id_dokter ORDER BY p.id""").fetchall()
    else:
        kolom = ["id", "id_pasien", "nik", "nama", "tanggal_kunjungan", "keluhan", "kode_icd",
                 "nama_diagnosis", "tindakan", "catatan", "id_dokter", "nama_dokter"]
        baris = conn.execute("""SELECT k.*, p.nik, p.nama, d.nama AS nama_diagnosis, dr.nama AS nama_dokter
                                FROM kunjungan k JOIN pasien p ON p.id = k.id_pasien
                                JOIN diagnosis d ON d.kode = k.kode_icd LEFT JOIN dokter dr ON dr.id = k.id_dokter
                                ORDER BY k.tanggal_kunjungan, k.id""").fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(kolom)
    w.writerows([[b[k] for k in kolom] for b in baris])
    return buf.getvalue().encode("utf-8-sig")  

def ambil_q(query, nama, bawaan=""):
    return (query.get(nama) or [bawaan])[0].strip()


def bulan_dari(query, nama="bulan"):
    nilai = ambil_q(query, nama)
    if not nilai:
        return tren.bulan_lengkap_terakhir()
    try:
        return datetime.strptime(nilai, "%Y-%m").strftime("%Y-%m")
    except ValueError:
        raise ApiError(400, "Format bulan harus YYYY-MM.")


def parameter_lonjakan(query):
    try:
        rasio = float(ambil_q(query, "rasio", str(tren.RASIO_DEFAULT)).replace(",", "."))
        minimal = int(ambil_q(query, "minimal", str(tren.MINIMAL_DEFAULT)))
    except ValueError:
        raise ApiError(400, "Rasio dan minimal kasus harus berupa angka.")
    if not (1 <= rasio <= 10) or not (1 <= minimal <= 1000):
        raise ApiError(400, "Rasio harus 1-10 dan minimal kasus 1-1000.")
    return rasio, minimal


class Handler(BaseHTTPRequestHandler):
    server_version = "MediSuii/2.0"

    def log_message(self, fmt, *args):
        pass  # jendela terminal dibuat tenang

    def kirim_json(self, status, data, header=()):
        isi = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        for nama, nilai in header:
            self.send_header(nama, nilai)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(isi)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(isi)

    def alihkan(self, tujuan):
        self.send_response(302)
        self.send_header("Location", tujuan)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def kirim_file(self, path, tipe):
        with open(path, "rb") as f:
            isi = f.read()
        self.send_response(200)
        self.send_header("Content-Type", tipe)
        self.send_header("Content-Length", str(len(isi)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(isi)

    def baca_body(self):
        panjang = int(self.headers.get("Content-Length") or 0)
        if not panjang:
            return {}
        try:
            return json.loads(self.rfile.read(panjang).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "Format data tidak valid.")

    def kue(self):
        return SimpleCookie(self.headers.get("Cookie") or "")

    def peran(self):
        if not BAGIKAN["aktif"]:
            return "pemilik"
        kue = self.kue()
        return SESI.get(kue["medisuii_sesi"].value) if "medisuii_sesi" in kue else None

    def mode(self):
        """Mode dibaca dari cookie yang dipasang sakelar di tampilan; bawaannya Mode Operasional Riil.
        Tamu (akses lewat link bagikan) selalu di Mode Demo, jadi tidak bisa melihat data pasien riil."""
        if self.peran() == "tamu":
            return MODE_DEMO
        kue = self.kue()
        return MODE_DEMO if "rekamedis_mode" in kue and kue["rekamedis_mode"].value == MODE_DEMO else MODE_RIIL

    def id_dari(self, teks_id):
        if not teks_id.isdigit():
            raise ApiError(404, "Alamat tidak ditemukan.")
        return int(teks_id)

    def do_GET(self):
        self.proses("GET")

    def do_POST(self):
        self.proses("POST")

    def do_PUT(self):
        self.proses("PUT")

    def do_DELETE(self):
        self.proses("DELETE")

    def proses(self, metode):
        url = urlparse(self.path)
        bagian = [unquote(p) for p in url.path.strip("/").split("/") if p]
        if not bagian or bagian[0] != JALUR or url.path == "/" + JALUR:
            if metode == "GET" and (not bagian or bagian[0] != "api"):
                return self.alihkan(f"/{JALUR}/")  # alamat tanpa /medisuii/ diarahkan ke halaman utama
            return self.kirim_json(404, {"ok": False, "pesan": "Alamat tidak ditemukan."})
        bagian = bagian[1:]
        try:
            if bagian[:2] == ["api", "sehat"]:
                return self.kirim_json(200, {"ok": True, "aplikasi": "MediSuii"})
            if bagian[:2] == ["api", "masuk"] and metode == "POST":
                token, peran = masuk(teks(self.baca_body(), "sandi"))
                return self.kirim_json(200, {"ok": True, "peran": peran}, [("Set-Cookie",
                    f"medisuii_sesi={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=43200")])
            if bagian[:2] == ["api", "keluar"] and metode == "POST":
                kue = self.kue()
                if "medisuii_sesi" in kue:
                    SESI.pop(kue["medisuii_sesi"].value, None)
                return self.kirim_json(200, {"ok": True}, [("Set-Cookie", "medisuii_sesi=; Path=/; Max-Age=0")])
            if self.peran() is None:
                if bagian and bagian[0] == "api":
                    raise ApiError(401, "Silakan masuk dulu.", perlu_masuk=True)
                return self.kirim_file(os.path.join(STATIC_DIR, "masuk.html"), "text/html; charset=utf-8")
            if not bagian or bagian[0] != "api":
                return self.layani_statis(metode, bagian)
            hasil = self.layani_api(metode, bagian[1:], parse_qs(url.query))
            if hasil is not None:
                self.kirim_json(200, {"ok": True, **hasil})
        except ApiError as e:
            self.kirim_json(e.status, {"ok": False, "pesan": e.pesan, **e.tambahan})
        except Exception as e:  
            self.kirim_json(500, {"ok": False, "pesan": f"Terjadi kesalahan: {e}"})

    def layani_statis(self, metode, bagian):
        if metode != "GET":
            raise ApiError(405, "Metode tidak didukung.")
        nama = "/".join(bagian) or "index.html"
        path = os.path.normpath(os.path.join(STATIC_DIR, nama))
        if not path.startswith(STATIC_DIR) or not os.path.isfile(path):
            path = os.path.join(STATIC_DIR, "index.html")
        tipe = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
                ".svg": "image/svg+xml", ".woff2": "font/woff2"}.get(os.path.splitext(path)[1], "application/octet-stream")
        self.kirim_file(path, tipe)

    def layani_api(self, metode, b, query):
        sumber = b[0] if b else ""
        mode = self.mode()
        conn = koneksi(db.target_mode(mode))
        try:
            if metode == "GET":
                return self.api_baca(conn, sumber, b, query, mode)
            body = self.baca_body() if metode in ("POST", "PUT") else {}
            with kunci_tulis, conn:  # setiap perubahan dalam satu transaksi
                if metode == "POST" and sumber == "pasien" and len(b) == 1:
                    hasil = tambah_pasien(conn, body)
                elif metode == "PUT" and sumber == "pasien" and len(b) == 2:
                    hasil = ubah_pasien(conn, self.id_dari(b[1]), body)
                elif metode == "DELETE" and sumber == "pasien" and len(b) == 2:
                    hasil = hapus_pasien(conn, self.id_dari(b[1]))
                elif metode == "POST" and sumber == "kunjungan" and len(b) == 1:
                    hasil = tambah_kunjungan(conn, body)
                elif metode == "PUT" and sumber == "kunjungan" and len(b) == 2:
                    hasil = ubah_kunjungan(conn, self.id_dari(b[1]), body)
                elif metode == "DELETE" and sumber == "kunjungan" and len(b) == 2:
                    hasil = hapus_kunjungan(conn, self.id_dari(b[1]))
                elif metode == "POST" and sumber == "diagnosis" and len(b) == 1:
                    hasil = tambah_diagnosis(conn, body)
                elif metode == "PUT" and sumber == "diagnosis" and len(b) == 2:
                    hasil = ubah_diagnosis(conn, b[1].upper(), body)
                elif metode == "DELETE" and sumber == "diagnosis" and len(b) == 2:
                    hasil = hapus_diagnosis(conn, b[1].upper())
                elif metode == "POST" and sumber == "dokter" and len(b) == 1:
                    hasil = tambah_dokter(conn, body)
                elif metode == "PUT" and sumber == "dokter" and len(b) == 2:
                    hasil = ubah_dokter(conn, self.id_dari(b[1]), body)
                elif metode == "DELETE" and sumber == "dokter" and len(b) == 2:
                    hasil = hapus_dokter(conn, self.id_dari(b[1]))
                elif metode == "POST" and sumber == "demo" and b[1:] == ["siapkan"]:
                    hasil = siapkan_demo(conn, mode)
                elif metode == "POST" and sumber == "demo" and b[1:] == ["reset"]:
                    hasil = siapkan_demo(conn, mode, paksa=True)
                else:
                    raise ApiError(404, "Alamat API tidak ditemukan.")
            return hasil
        finally:
            conn.close()

    def api_baca(self, conn, sumber, b, query, mode=MODE_RIIL):
        if sumber == "dasbor":
            return {"data": dasbor(conn)}
        if sumber == "diagnosis":
            baris = conn.execute("""SELECT d.kode, d.nama, COUNT(k.id) AS jumlah_kunjungan
                                    FROM diagnosis d LEFT JOIN kunjungan k ON k.kode_icd = d.kode
                                    GROUP BY d.kode, d.nama ORDER BY d.nama""")
            return {"data": baris_ke_dict(baris)}
        if sumber == "dokter":
            baris = conn.execute("""SELECT dr.id, dr.nama, dr.spesialisasi,
                                    (SELECT COUNT(*) FROM pasien p WHERE p.id_dokter = dr.id) AS jumlah_pasien,
                                    (SELECT COUNT(*) FROM kunjungan k WHERE k.id_dokter = dr.id) AS jumlah_kunjungan
                                    FROM dokter dr ORDER BY dr.nama""")
            return {"data": baris_ke_dict(baris)}
        if sumber == "pasien" and len(b) == 1:
            kata = ambil_q(query, "q")
            baris = conn.execute("""SELECT p.*, dr.nama AS nama_dokter,
                                    (SELECT COUNT(*) FROM kunjungan k WHERE k.id_pasien = p.id) AS jumlah_kunjungan
                                    FROM pasien p LEFT JOIN dokter dr ON dr.id = p.id_dokter
                                    WHERE p.nama LIKE ? OR p.nik LIKE ? OR dr.nama LIKE ?
                                    ORDER BY p.nama COLLATE NOCASE""",
                                 (f"%{kata}%", f"%{kata}%", f"%{kata}%")).fetchall()
            return {"data": baris_ke_dict(baris)}
        if sumber == "pasien" and len(b) == 2:
            p = ambil_pasien(conn, self.id_dari(b[1]))
            dr = conn.execute("SELECT nama, spesialisasi FROM dokter WHERE id = ?", (p["id_dokter"],)).fetchone()
            kunjungan = conn.execute("""SELECT k.*, d.nama AS nama_diagnosis, dr.nama AS nama_dokter
                                        FROM kunjungan k JOIN diagnosis d ON d.kode = k.kode_icd
                                        LEFT JOIN dokter dr ON dr.id = k.id_dokter WHERE k.id_pasien = ?
                                        ORDER BY k.tanggal_kunjungan DESC, k.id DESC""", (p["id"],)).fetchall()
            return {"data": {**dict(p), "nama_dokter": dr["nama"] if dr else None,
                             "spesialisasi_dokter": dr["spesialisasi"] if dr else None},
                    "kunjungan": baris_ke_dict(kunjungan)}
        if sumber == "kunjungan":
            baris = conn.execute("""SELECT k.*, p.nama, p.nik, d.nama AS nama_diagnosis, dr.nama AS nama_dokter
                                    FROM kunjungan k JOIN pasien p ON p.id = k.id_pasien
                                    JOIN diagnosis d ON d.kode = k.kode_icd LEFT JOIN dokter dr ON dr.id = k.id_dokter
                                    ORDER BY k.tanggal_kunjungan DESC, k.id DESC LIMIT 200""").fetchall()
            total = conn.execute("SELECT COUNT(*) FROM kunjungan").fetchone()[0]
            return {"data": baris_ke_dict(baris), "total": total}
        if sumber == "laporan":
            bulan = ambil_q(query, "bulan")
            if bulan:
                bulan = bulan_dari(query)
            data = rekap_diagnosis(conn, bulan or None)
            return {"data": data, "bulan": bulan, "total": sum(r["jumlah"] for r in data)}
        if sumber == "tren":
            rasio, minimal = parameter_lonjakan(query)
            bulan = bulan_dari(query)
            jenis = b[1] if len(b) > 1 else "seri"
            if jenis == "ringkasan":
                return {"bulan": bulan, "rasio": rasio, "minimal": minimal,
                        "data": tren.ringkasan(conn, bulan, rasio, minimal)}
            if jenis == "demografi":
                return {"data": tren.demografi(conn, bulan, 12, ambil_q(query, "kode") or None)}
            if jenis == "prediksi":
                kode = ambil_q(query, "kode")
                if not kode:
                    raise ApiError(400, "Pilih diagnosis yang akan diprediksi.")
                return {"data": prediksi.prediksi_diagnosis(conn, kode, bulan)}
            if jenis == "prediksi-ringkasan":
                return {"data": prediksi.ringkasan_prediksi(conn, bulan)}
            kode = [k for k in ambil_q(query, "kode").split(",") if k]
            return {"data": tren.seri_tren(conn, bulan, 12, kode or None, rasio, minimal)}
        if sumber == "info":
            return {"bulan_lengkap": tren.bulan_lengkap_terakhir(), "hari_ini": date.today().isoformat(),
                    "mode": mode, "label_mode": LABEL_MODE[mode],
                    "peran": self.peran(), "bagikan": BAGIKAN["aktif"],
                    "basis_data": db.keterangan(db.target_mode(mode)),
                    "rasio": tren.RASIO_DEFAULT, "minimal": tren.MINIMAL_DEFAULT,
                    "total_kunjungan": conn.execute("SELECT COUNT(*) FROM kunjungan").fetchone()[0]}
        if sumber == "ekspor" and len(b) == 2 and b[1] in ("pasien.csv", "kunjungan.csv"):
            jenis = b[1].split(".")[0]
            isi = buat_csv(conn, jenis)
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{jenis}_{datetime.now():%Y%m%d_%H%M}.csv"')
            self.send_header("Content-Length", str(len(isi)))
            self.end_headers()
            self.wfile.write(isi)
            return None
        raise ApiError(404, "Alamat API tidak ditemukan.")


def alamat_browser(url_langsung, port):
    """Buka http://localhost/medisuii bila Apache XAMPP sudah meneruskannya ke aplikasi ini; selain itu alamat langsung."""
    if port != PORT_AWAL:
        return url_langsung
    try:
        pembuka = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with pembuka.open(f"http://localhost/{JALUR}/api/sehat", timeout=2) as r:
            if json.loads(r.read().decode("utf-8")).get("aplikasi") == "MediSuii":
                return f"http://localhost/{JALUR}/"
    except Exception:
        pass
    return url_langsung


def cari_port(awal):
    for port in range(awal, awal + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise SystemExit("Tidak ada port kosong untuk menjalankan aplikasi.")


def main(host="127.0.0.1", port=None, buka_browser=True, judul=None):
    try:
        inisialisasi_db()                              
        target_demo = db.target_mode(MODE_DEMO)
        inisialisasi_db(target_demo)                   
        conn = koneksi(target_demo)
        if perlu_isi_demo(conn):
            print("  Menyiapkan data simulasi untuk Mode Demo / RS Coba ...")
            with conn:
                siapkan_demo(conn, MODE_DEMO, paksa=True)
        conn.close()
    except db.GagalTerhubung as e:
        print("\n  [!] " + str(e) + "\n")
        raise SystemExit(1)
    port = port or cari_port(PORT_AWAL)
    server = ThreadingHTTPServer((host, port), Handler)
    url = f"http://127.0.0.1:{port}/{JALUR}/"
    print("=" * 56)
    print("  MediSuii - Rekam Medis & Prediksi Tren Penyakit")
    print("=" * 56)
    print(f"  Aplikasi berjalan di : {url}")
    print(f"  Alamat localhost     : http://localhost/{JALUR}  (perlu Apache XAMPP + PASANG_LOCALHOST.bat)")
    if port != PORT_AWAL:
        print(f"  [!] Port {PORT_AWAL} sedang dipakai, jadi alamat localhost/{JALUR} belum mengarah ke sini.")
    print(f"  Mode Riil            : {db.keterangan()}")
    print(f"  Mode Demo / RS Coba  : {db.keterangan(db.target_mode(MODE_DEMO))}")
    if judul:
        print(judul)
    if buka_browser and not os.environ.get("REKAMEDIS_TANPA_BROWSER"):
        print("  Browser akan terbuka otomatis.")
    print("  JANGAN tutup jendela ini selama aplikasi dipakai.")
    print("  Tekan Ctrl+C (atau tutup jendela) untuk berhenti.")
    print("=" * 56)
    if buka_browser and not os.environ.get("REKAMEDIS_TANPA_BROWSER"):
        threading.Timer(1.0, lambda: webbrowser.open(alamat_browser(url, port))).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nAplikasi dihentikan. Data riil tersimpan di", db.keterangan())
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
