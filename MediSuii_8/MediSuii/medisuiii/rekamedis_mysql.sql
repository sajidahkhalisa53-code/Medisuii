-- =====================================================================
-- MediSuii - skema basis data MySQL/MariaDB (XAMPP)
-- Cara pakai: phpMyAdmin > tab Import > pilih file ini > Go
--   atau di Command Prompt: mysql -u root -p < rekamedis_mysql.sql
-- Catatan: aplikasi juga membuat semua ini otomatis saat pertama dijalankan.
-- =====================================================================

CREATE DATABASE IF NOT EXISTS `rekamedis` CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
USE `rekamedis`;

CREATE TABLE IF NOT EXISTS dokter (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    nama          VARCHAR(100) NOT NULL,
    spesialisasi  VARCHAR(100)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS pasien (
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS diagnosis (
    kode  VARCHAR(10) PRIMARY KEY,
    nama  VARCHAR(100) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS kunjungan (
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Database lama yang tabel pasien/kunjungannya belum punya kolom id_dokter: jalankan perintah ini sekali
-- (aplikasi juga melakukannya otomatis saat dijalankan).
-- ALTER TABLE pasien
--     ADD COLUMN id_dokter INT NULL,
--     ADD CONSTRAINT fk_pasien_dokter FOREIGN KEY (id_dokter) REFERENCES dokter(id) ON DELETE RESTRICT;
-- ALTER TABLE kunjungan
--     ADD COLUMN id_dokter INT NULL,
--     ADD CONSTRAINT fk_kunjungan_dokter FOREIGN KEY (id_dokter) REFERENCES dokter(id) ON DELETE RESTRICT;

-- Referensi diagnosis ICD-10 (subset penyakit umum di FKTP)
INSERT IGNORE INTO diagnosis (kode, nama) VALUES
  ('A01.0', 'Demam tifoid'),
  ('A09', 'Diare dan gastroenteritis'),
  ('A15.0', 'Tuberkulosis paru'),
  ('A90', 'Demam dengue'),
  ('A91', 'Demam berdarah dengue'),
  ('B01.9', 'Varisela (cacar air)'),
  ('B35.4', 'Tinea korporis'),
  ('D64.9', 'Anemia'),
  ('E11.9', 'Diabetes melitus tipe 2'),
  ('E78.5', 'Hiperlipidemia'),
  ('G43.9', 'Migrain'),
  ('H10.9', 'Konjungtivitis'),
  ('I10', 'Hipertensi esensial'),
  ('J00', 'Nasofaringitis akut (common cold)'),
  ('J02.9', 'Faringitis akut'),
  ('J06.9', 'ISPA (infeksi saluran pernapasan atas akut)'),
  ('J18.9', 'Pneumonia'),
  ('J45.9', 'Asma'),
  ('K02.9', 'Karies gigi'),
  ('K29.7', 'Gastritis'),
  ('K30', 'Dispepsia'),
  ('K59.0', 'Konstipasi'),
  ('L30.9', 'Dermatitis'),
  ('M54.5', 'Nyeri punggung bawah'),
  ('M79.1', 'Mialgia'),
  ('N39.0', 'Infeksi saluran kemih'),
  ('R50.9', 'Demam'),
  ('R51', 'Sakit kepala'),
  ('T14.1', 'Luka terbuka'),
  ('Z00.0', 'Pemeriksaan kesehatan umum');

-- View jumlah kasus per diagnosis per bulan: dasar analisis tren & prediksi
CREATE OR REPLACE VIEW v_kasus_bulanan AS
SELECT DATE_FORMAT(k.tanggal_kunjungan, '%Y-%m') AS bulan,
       k.kode_icd,
       d.nama AS nama_diagnosis,
       COUNT(DISTINCT k.id_pasien, k.tanggal_kunjungan) AS jumlah_kasus
FROM kunjungan k
JOIN diagnosis d ON d.kode = k.kode_icd
GROUP BY DATE_FORMAT(k.tanggal_kunjungan, '%Y-%m'), k.kode_icd, d.nama;
