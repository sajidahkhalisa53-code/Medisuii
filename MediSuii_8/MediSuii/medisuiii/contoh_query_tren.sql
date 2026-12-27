-- =====================================================================
-- Contoh query TREN PENYAKIT untuk dijalankan di phpMyAdmin (tab SQL)
-- Pilih dulu database "rekamedis" di panel kiri.
-- Semua query hanya MEMBACA data (SELECT/VIEW), tidak mengubah apa pun.
-- Aturan menghitung kasus: kunjungan dobel (pasien, tanggal, dan diagnosis sama)
-- hanya dihitung SEKALI, memakai COUNT(DISTINCT ...) atau SELECT DISTINCT.
-- =====================================================================

-- 1. Jumlah kasus per diagnosis per bulan (memakai view v_kasus_bulanan)
SELECT * FROM v_kasus_bulanan ORDER BY bulan DESC, jumlah_kasus DESC;

-- 2. Tren satu diagnosis, misalnya ISPA (J06.9), per bulan
SELECT bulan, jumlah_kasus
FROM v_kasus_bulanan
WHERE kode_icd = 'J06.9'
ORDER BY bulan;

-- 3. 10 diagnosis terbanyak dalam 12 bulan terakhir
SELECT k.kode_icd, d.nama, COUNT(DISTINCT k.id_pasien, k.tanggal_kunjungan) AS jumlah_kasus
FROM kunjungan k
JOIN diagnosis d ON d.kode = k.kode_icd
WHERE k.tanggal_kunjungan >= DATE_SUB(CURDATE(), INTERVAL 12 MONTH)
GROUP BY k.kode_icd, d.nama
ORDER BY jumlah_kasus DESC
LIMIT 10;

-- 4. Perbandingan bulan lalu dengan bulan sebelumnya + perubahan (%)
SELECT d.kode, d.nama,
       SUM(DATE_FORMAT(k.tanggal_kunjungan, '%Y-%m') = DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m')) AS bulan_lalu,
       SUM(DATE_FORMAT(k.tanggal_kunjungan, '%Y-%m') = DATE_FORMAT(CURDATE() - INTERVAL 2 MONTH, '%Y-%m')) AS dua_bulan_lalu,
       ROUND((SUM(DATE_FORMAT(k.tanggal_kunjungan, '%Y-%m') = DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m'))
            - SUM(DATE_FORMAT(k.tanggal_kunjungan, '%Y-%m') = DATE_FORMAT(CURDATE() - INTERVAL 2 MONTH, '%Y-%m')))
            / NULLIF(SUM(DATE_FORMAT(k.tanggal_kunjungan, '%Y-%m') = DATE_FORMAT(CURDATE() - INTERVAL 2 MONTH, '%Y-%m')), 0) * 100, 1)
            AS perubahan_persen
FROM (SELECT DISTINCT id_pasien, tanggal_kunjungan, kode_icd FROM kunjungan) k
JOIN diagnosis d ON d.kode = k.kode_icd
GROUP BY d.kode, d.nama
ORDER BY bulan_lalu DESC;

-- 5. Penanda lonjakan (aturan yang sama dengan aplikasi):
--    kasus bulan ini >= 2 x rata-rata 3 bulan sebelumnya DAN >= 8 kasus.
--    Memakai fungsi jendela (window function) AVG() OVER, tersedia di MariaDB 10.2 ke atas.
--    Catatan: bulan tanpa kasus tidak muncul di view, jadi untuk diagnosis yang jarang
--    hasilnya bisa berbeda dengan aplikasi (aplikasi mengisi bulan kosong dengan 0).
SELECT bulan, kode_icd, nama_diagnosis, jumlah_kasus, ROUND(rata3, 2) AS rata_rata_3_bulan
FROM (
    SELECT v.*,
           AVG(jumlah_kasus) OVER (PARTITION BY kode_icd ORDER BY bulan
                                   ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING) AS rata3,
           COUNT(*) OVER (PARTITION BY kode_icd ORDER BY bulan
                          ROWS BETWEEN 3 PRECEDING AND 1 PRECEDING) AS n_bulan
    FROM v_kasus_bulanan v
) t
WHERE n_bulan = 3 AND jumlah_kasus >= 2 * rata3 AND jumlah_kasus >= 8
ORDER BY bulan DESC;

-- 6. Sebaran kasus satu diagnosis menurut kelompok umur & jenis kelamin
SELECT CASE
         WHEN umur < 5  THEN '0-4'
         WHEN umur < 15 THEN '5-14'
         WHEN umur < 25 THEN '15-24'
         WHEN umur < 45 THEN '25-44'
         WHEN umur < 60 THEN '45-59'
         ELSE '60+' END AS kelompok_umur,
       SUM(jenis_kelamin = 'Laki-laki') AS laki_laki,
       SUM(jenis_kelamin = 'Perempuan') AS perempuan
FROM (
    SELECT DISTINCT k.id_pasien, k.tanggal_kunjungan,
           TIMESTAMPDIFF(YEAR, p.tanggal_lahir, k.tanggal_kunjungan) AS umur, p.jenis_kelamin
    FROM kunjungan k JOIN pasien p ON p.id = k.id_pasien
    WHERE k.kode_icd = 'J06.9'
) x
GROUP BY kelompok_umur
ORDER BY MIN(umur);

-- 7. Cek kunjungan yang tercatat dobel (pasien, tanggal, dan diagnosis sama)
SELECT id_pasien, tanggal_kunjungan, kode_icd, COUNT(*) AS tercatat
FROM kunjungan
GROUP BY id_pasien, tanggal_kunjungan, kode_icd
HAVING COUNT(*) > 1;

-- 8. Jumlah kunjungan per dokter pemeriksa bulan lalu (LEFT JOIN: dokter tanpa kunjungan tetap tampil)
SELECT dr.nama AS dokter, dr.spesialisasi, COUNT(k.id) AS jumlah_kunjungan
FROM dokter dr
LEFT JOIN kunjungan k ON k.id_dokter = dr.id
     AND DATE_FORMAT(k.tanggal_kunjungan, '%Y-%m') = DATE_FORMAT(CURDATE() - INTERVAL 1 MONTH, '%Y-%m')
GROUP BY dr.id, dr.nama, dr.spesialisasi
ORDER BY jumlah_kunjungan DESC;

-- Prediksi 3 bulan ke depan (SES / Holt-Winters) dihitung oleh aplikasi MediSuii
-- (file prediksi.py) dari data tabel kunjungan yang sama, lalu ditampilkan di menu
-- "Tren & prediksi". Perhitungan itu terlalu rumit untuk ditulis dalam SQL biasa.
