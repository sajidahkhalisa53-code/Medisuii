"""
Lapisan koneksi basis data MediSuii.

Basis data dipilih lewat config.ini:
  [database]
  jenis = mysql      -> MySQL/MariaDB di XAMPP (data bisa dilihat di phpMyAdmin)
  jenis = sqlite     -> satu file rekamedis.db (tanpa XAMPP)

Kode aplikasi menulis SQL sekali (gaya SQLite: placeholder '?', strftime). Untuk MySQL,
modul ini menerjemahkannya otomatis ke dialek MySQL dan menyamakan bentuk hasilnya, sehingga
tren.py, prediksi.py, dan app.py tidak perlu tahu basis data mana yang dipakai.
"""

import configparser
import datetime
import decimal
import os
import re
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILE_KONFIG = os.path.join(BASE_DIR, "config.ini")
FILE_SQLITE = os.path.join(BASE_DIR, "rekamedis.db")
FILE_SQLITE_DEMO = os.path.join(BASE_DIR, "rekamedis_demo.db")

# Galat integritas (FK, UNIQUE) diseragamkan menjadi sqlite3.IntegrityError
IntegrityError = sqlite3.IntegrityError


def baca_konfig():
    k = configparser.ConfigParser()
    k.read(FILE_KONFIG, encoding="utf-8")
    s = k["database"] if k.has_section("database") else {}
    jenis = (os.environ.get("REKAMEDIS_DB") or s.get("jenis", "sqlite")).strip().lower()
    return {
        "jenis": jenis,
        "host": s.get("host", "127.0.0.1"),
        "port": int(s.get("port", "3306")),
        "user": s.get("user", "root"),
        "password": s.get("password", ""),
        "nama": s.get("nama", "rekamedis"),
        "nama_demo": s.get("nama_demo", "rekamedis_demo"),
    }


KONFIG = baca_konfig()


def pakai_mysql():
    return KONFIG["jenis"] == "mysql"


def target_mode(mode):
    """Mode Operasional Riil -> database utama; Mode Demo -> database terpisah berisi data simulasi.
    Dua database ini tidak pernah saling menyentuh, jadi data riil aman dari reset data demo."""
    if mode == "demo":
        return KONFIG["nama_demo"] if pakai_mysql() else FILE_SQLITE_DEMO
    return None  # None = database utama sesuai config.ini


def keterangan(target=None):
    if pakai_mysql():
        return f"MySQL/MariaDB (XAMPP) - database '{target or KONFIG['nama']}' di {KONFIG['host']}:{KONFIG['port']}"
    return f"SQLite - {target or FILE_SQLITE}"


# =============================================================================
# SKEMA
# =============================================================================

SKEMA_SQLITE = """
CREATE TABLE IF NOT EXISTS dokter (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    nama          TEXT NOT NULL,
    spesialisasi  TEXT
);
CREATE TABLE IF NOT EXISTS pasien (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    nik             TEXT NOT NULL UNIQUE,
    nama            TEXT NOT NULL,
    tanggal_lahir   TEXT NOT NULL,
    jenis_kelamin   TEXT NOT NULL CHECK (jenis_kelamin IN ('Laki-laki', 'Perempuan')),
    golongan_darah  TEXT,
    alamat          TEXT,
    no_telepon      TEXT,
    id_dokter       INTEGER,
    FOREIGN KEY (id_dokter) REFERENCES dokter(id) ON DELETE RESTRICT
);
CREATE TABLE IF NOT EXISTS diagnosis (
    kode  TEXT PRIMARY KEY,
    nama  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kunjungan (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    id_pasien          INTEGER NOT NULL,
    tanggal_kunjungan  TEXT NOT NULL,
    keluhan            TEXT,
    kode_icd           TEXT NOT NULL,
    tindakan           TEXT,
    catatan            TEXT,
    id_dokter          INTEGER,
    FOREIGN KEY (id_pasien) REFERENCES pasien(id) ON DELETE CASCADE,
    FOREIGN KEY (kode_icd)  REFERENCES diagnosis(kode) ON DELETE RESTRICT,
    FOREIGN KEY (id_dokter) REFERENCES dokter(id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_kunjungan_tanggal ON kunjungan(tanggal_kunjungan);
"""

# Skema yang sama untuk MySQL/MariaDB (juga ditulis ke rekamedis_mysql.sql)
SKEMA_MYSQL = [
    """CREATE TABLE IF NOT EXISTS dokter (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    nama          VARCHAR(100) NOT NULL,
    spesialisasi  VARCHAR(100)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS pasien (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    nik             CHAR(16) NOT NULL UNIQUE,
    nama            VARCHAR(100) NOT NULL,
    tanggal_lahir   DATE NOT NULL,
    jenis_kelamin   ENUM('Laki-laki', 'Perempuan') NOT NULL,
    golongan_darah  VARCHAR(2),
    alamat          VARCHAR(255),
    no_telepon      VARCHAR(20),
    id_dokter       INT NULL,
    CONSTRAINT fk_pasien_dokter FOREIGN KEY (id_dokter) REFERENCES dokter(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS diagnosis (
    kode  VARCHAR(10) PRIMARY KEY,
    nama  VARCHAR(100) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS kunjungan (
    id                 INT AUTO_INCREMENT PRIMARY KEY,
    id_pasien          INT NOT NULL,
    tanggal_kunjungan  DATE NOT NULL,
    keluhan            TEXT,
    kode_icd           VARCHAR(10) NOT NULL,
    tindakan           TEXT,
    catatan            TEXT,
    id_dokter          INT NULL,
    INDEX idx_kunjungan_tanggal (tanggal_kunjungan),
    CONSTRAINT fk_kunjungan_pasien FOREIGN KEY (id_pasien) REFERENCES pasien(id) ON DELETE CASCADE,
    CONSTRAINT fk_kunjungan_diagnosis FOREIGN KEY (kode_icd) REFERENCES diagnosis(kode) ON DELETE RESTRICT,
    CONSTRAINT fk_kunjungan_dokter FOREIGN KEY (id_dokter) REFERENCES dokter(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
]

# Database lama (dibuat sebelum ada fitur dokter) belum punya kolom pasien.id_dokter dan kunjungan.id_dokter.
# Kolom ditambahkan otomatis saat aplikasi dijalankan; data lama tetap utuh (dokternya kosong).
MIGRASI_DOKTER_MYSQL = {
    "pasien": """ALTER TABLE pasien
    ADD COLUMN id_dokter INT NULL,
    ADD CONSTRAINT fk_pasien_dokter FOREIGN KEY (id_dokter) REFERENCES dokter(id) ON DELETE RESTRICT""",
    "kunjungan": """ALTER TABLE kunjungan
    ADD COLUMN id_dokter INT NULL,
    ADD CONSTRAINT fk_kunjungan_dokter FOREIGN KEY (id_dokter) REFERENCES dokter(id) ON DELETE RESTRICT""",
}
MIGRASI_DOKTER_SQLITE = "ALTER TABLE {} ADD COLUMN id_dokter INTEGER REFERENCES dokter(id) ON DELETE RESTRICT"

# View untuk dilihat di phpMyAdmin: jumlah kasus per diagnosis per bulan (dasar tren & prediksi).
# COUNT(DISTINCT id_pasien, tanggal_kunjungan): kunjungan dobel (pasien, tanggal, diagnosis sama)
# hanya dihitung sekali, sama dengan aturan di aplikasi (tren.KASUS).
VIEW_MYSQL = """CREATE OR REPLACE VIEW v_kasus_bulanan AS
SELECT DATE_FORMAT(k.tanggal_kunjungan, '%Y-%m') AS bulan,
       k.kode_icd,
       d.nama AS nama_diagnosis,
       COUNT(DISTINCT k.id_pasien, k.tanggal_kunjungan) AS jumlah_kasus
FROM kunjungan k
JOIN diagnosis d ON d.kode = k.kode_icd
GROUP BY DATE_FORMAT(k.tanggal_kunjungan, '%Y-%m'), k.kode_icd, d.nama"""


# =============================================================================
# MySQL: penerjemah dialek + pembungkus koneksi
# =============================================================================

_RE_STRFTIME = re.compile(r"strftime\('([^']*)',\s*((?:[^()]|\([^()]*\))+?)\)")
_RE_IS_NOT = re.compile(r"([\w.]+) IS NOT \?")


def terjemah(sql):
    """SQL gaya SQLite -> MySQL."""
    sql = _RE_STRFTIME.sub(lambda m: f"DATE_FORMAT({m.group(2)}, '{m.group(1)}')", sql)
    sql = _RE_IS_NOT.sub(r"NOT (\1 <=> ?)", sql)       # pembanding yang aman untuk NULL
    sql = sql.replace("COLLATE NOCASE", "")             # kolasi MySQL sudah tidak peka huruf besar/kecil
    sql = sql.replace("INSERT OR IGNORE", "INSERT IGNORE")
    return sql.replace("%", "%%").replace("?", "%s")


def _nilai(v):
    if isinstance(v, (datetime.date, datetime.datetime)):
        return v.isoformat(sep=" ") if isinstance(v, datetime.datetime) else v.isoformat()
    if isinstance(v, decimal.Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    return v


class Baris(tuple):
    """Baris hasil query yang bisa diakses lewat indeks maupun nama kolom (seperti sqlite3.Row)."""

    def __new__(cls, nilai, kolom):
        obj = super().__new__(cls, nilai)
        obj._kolom = kolom
        return obj

    def __getitem__(self, k):
        if isinstance(k, str):
            return tuple.__getitem__(self, self._kolom.index(k))
        return tuple.__getitem__(self, k)

    def keys(self):
        return list(self._kolom)


class KursorMySQL:
    def __init__(self, kursor):
        self._k = kursor
        self.lastrowid = kursor.lastrowid
        self.rowcount = kursor.rowcount
        self._kolom = [d[0] for d in kursor.description] if kursor.description else []

    def _bungkus(self, r):
        return Baris([_nilai(v) for v in r], self._kolom) if r is not None else None

    def fetchone(self):
        return self._bungkus(self._k.fetchone())

    def fetchall(self):
        return [self._bungkus(r) for r in self._k.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class KoneksiMySQL:
    """Meniru antarmuka sqlite3.Connection yang dipakai aplikasi: execute, commit, rollback, with-blok."""

    def __init__(self, nama_db):
        import pymysql
        self._pymysql = pymysql
        try:
            self._c = pymysql.connect(host=KONFIG["host"], port=KONFIG["port"], user=KONFIG["user"],
                                      password=KONFIG["password"], database=nama_db, charset="utf8mb4",
                                      autocommit=False, connect_timeout=5)
        except pymysql.err.OperationalError as e:
            raise GagalTerhubung(e) from e
        self.execute("SET SESSION sql_mode = 'STRICT_TRANS_TABLES,NO_ENGINE_SUBSTITUTION'")

    def execute(self, sql, params=()):
        k = self._c.cursor()
        try:
            k.execute(terjemah(sql), tuple(params))
        except self._pymysql.err.IntegrityError as e:
            raise IntegrityError(f"{e.args[1] if len(e.args) > 1 else e}") from e
        return KursorMySQL(k)

    def executemany(self, sql, daftar):
        k = self._c.cursor()
        k.executemany(terjemah(sql), [tuple(p) for p in daftar])
        return KursorMySQL(k)

    def commit(self):
        self._c.commit()

    def rollback(self):
        self._c.rollback()

    def close(self):
        self._c.close()

    def __enter__(self):
        return self

    def __exit__(self, jenis, nilai, tb):
        if jenis is None:
            self._c.commit()
        else:
            self._c.rollback()
        return False


class GagalTerhubung(Exception):
    def __init__(self, asal):
        super().__init__(
            f"Tidak bisa terhubung ke MySQL di {KONFIG['host']}:{KONFIG['port']} ({asal}).\n"
            "  Pastikan XAMPP Control Panel sudah dibuka dan MySQL sudah di-Start,\n"
            "  serta user/password di config.ini sesuai (bawaan XAMPP: user root, password kosong).")


def _server_mysql():
    import pymysql
    try:
        return pymysql.connect(host=KONFIG["host"], port=KONFIG["port"], user=KONFIG["user"],
                               password=KONFIG["password"], charset="utf8mb4", autocommit=True, connect_timeout=5)
    except pymysql.err.OperationalError as e:
        raise GagalTerhubung(e) from e


# =============================================================================
# API untuk aplikasi
# =============================================================================

def koneksi(target=None):
    """target = path file (SQLite) atau nama database (MySQL); None = sesuai config.ini."""
    if pakai_mysql():
        return KoneksiMySQL(target or KONFIG["nama"])
    conn = sqlite3.connect(target or FILE_SQLITE, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")  # wajib agar FK & CASCADE aktif di SQLite
    return conn


def buat_skema(target=None, data_diagnosis=()):
    """Buat database (MySQL), tabel, view, dan isi tabel referensi diagnosis bila belum ada."""
    if pakai_mysql():
        nama = target or KONFIG["nama"]
        srv = _server_mysql()
        with srv.cursor() as k:
            k.execute(f"CREATE DATABASE IF NOT EXISTS `{nama}` CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci")
        srv.close()
        conn = KoneksiMySQL(nama)
        k = conn._c.cursor()
        for perintah in SKEMA_MYSQL + [VIEW_MYSQL]:
            k.execute(perintah)
        for tabel, perintah in MIGRASI_DOKTER_MYSQL.items():
            k.execute(f"SHOW COLUMNS FROM {tabel} LIKE 'id_dokter'")
            if not k.fetchall():
                k.execute(perintah)
        k.executemany("INSERT IGNORE INTO diagnosis (kode, nama) VALUES (%s, %s)", list(data_diagnosis))
        conn.commit()
        conn.close()
    else:
        with koneksi(target) as conn:
            conn.executescript(SKEMA_SQLITE)
            for tabel in ("pasien", "kunjungan"):
                if "id_dokter" not in [r[1] for r in conn.execute(f"PRAGMA table_info({tabel})")]:
                    conn.execute(MIGRASI_DOKTER_SQLITE.format(tabel))
            conn.executemany("INSERT OR IGNORE INTO diagnosis (kode, nama) VALUES (?, ?)", list(data_diagnosis))


def hapus_database(nama):
    """Khusus MySQL: dipakai skrip pengujian untuk membuang database uji."""
    srv = _server_mysql()
    with srv.cursor() as k:
        k.execute(f"DROP DATABASE IF EXISTS `{nama}`")
    srv.close()


def ulang_nomor_urut(conn, tabel):
    """Mulai lagi AUTO_INCREMENT dari 1 setelah tabel dikosongkan (dipakai pembangkit data simulasi)."""
    if pakai_mysql():
        for t in tabel:
            conn.execute(f"ALTER TABLE {t} AUTO_INCREMENT = 1")  # catatan: ALTER TABLE langsung di-commit MySQL
    else:
        conn.execute(f"DELETE FROM sqlite_sequence WHERE name IN ({','.join('?' * len(tabel))})", list(tabel))


def tulis_file_sql(path, data_diagnosis):
    """Tulis skrip SQL siap-impor ke phpMyAdmin."""
    nama = KONFIG["nama"]
    baris = [
        "-- =====================================================================",
        "-- MediSuii - skema basis data MySQL/MariaDB (XAMPP)",
        "-- Cara pakai: phpMyAdmin > tab Import > pilih file ini > Go",
        "--   atau di Command Prompt: mysql -u root -p < rekamedis_mysql.sql",
        "-- Catatan: aplikasi juga membuat semua ini otomatis saat pertama dijalankan.",
        "-- =====================================================================",
        "",
        f"CREATE DATABASE IF NOT EXISTS `{nama}` CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;",
        f"USE `{nama}`;",
        "",
    ]
    for s in SKEMA_MYSQL:
        baris += [s + ";", ""]
    baris += ["-- Database lama yang tabel pasien/kunjungannya belum punya kolom id_dokter: jalankan perintah ini sekali",
              "-- (aplikasi juga melakukannya otomatis saat dijalankan)."]
    for perintah in MIGRASI_DOKTER_MYSQL.values():
        baris.append("-- " + perintah.replace("\n", "\n-- ") + ";")
    baris.append("")
    baris.append("-- Referensi diagnosis ICD-10 (subset penyakit umum di FKTP)")
    baris.append("INSERT IGNORE INTO diagnosis (kode, nama) VALUES")
    baris.append(",\n".join(f"  ('{k}', '{n.replace(chr(39), chr(39) * 2)}')" for k, n in data_diagnosis) + ";")
    baris += ["", "-- View jumlah kasus per diagnosis per bulan: dasar analisis tren & prediksi", VIEW_MYSQL + ";", ""]
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("\n".join(baris))
