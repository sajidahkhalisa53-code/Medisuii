"""
Membuat MediSuii bisa dibuka di Chrome dengan alamat  http://localhost/medisuii
(seperti phpMyAdmin di http://localhost/phpmyadmin).

Caranya: Apache XAMPP (yang memakai port 80 untuk localhost) diberi aturan untuk meneruskan
alamat /medisuii ke aplikasi MediSuii yang berjalan di http://127.0.0.1:8765.
Cukup dipasang sekali.

  python pasang_localhost.py               -> pasang (folder XAMPP dicari otomatis, mis. C:\\xampp)
  python pasang_localhost.py D:\\xampp      -> pasang, folder XAMPP ditentukan sendiri
  python pasang_localhost.py hapus         -> lepas lagi (httpd.conf dikembalikan seperti semula)
"""

import os
import shutil
import sys

import app

NAMA_CONF = "httpd-medisuii.conf"
BARIS_INCLUDE = f'Include "conf/extra/{NAMA_CONF}"'

ISI_CONF = f"""# MediSuii: http://localhost/{app.JALUR} diteruskan ke aplikasi MediSuii (Python) di port {app.PORT_AWAL}.
# Dibuat oleh pasang_localhost.py. Untuk melepas: python pasang_localhost.py hapus

<IfModule !proxy_module>
    LoadModule proxy_module modules/mod_proxy.so
</IfModule>
<IfModule !proxy_http_module>
    LoadModule proxy_http_module modules/mod_proxy_http.so
</IfModule>

RedirectMatch 302 ^/{app.JALUR}$ /{app.JALUR}/
ProxyPass        /{app.JALUR}/ http://127.0.0.1:{app.PORT_AWAL}/{app.JALUR}/ retry=0
ProxyPassReverse /{app.JALUR}/ http://127.0.0.1:{app.PORT_AWAL}/{app.JALUR}/

<Location /{app.JALUR}/>
    ErrorDocument 503 "<h2 style='font-family:sans-serif'>MediSuii belum dijalankan</h2><p style='font-family:sans-serif'>Klik dua kali JALANKAN.bat di folder MediSuii, tunggu sampai jendela hitam menampilkan alamat aplikasi, lalu muat ulang halaman ini.</p>"
</Location>
"""


def cari_xampp():
    if len(sys.argv) > 1 and sys.argv[1].lower() != "hapus":
        calon = [sys.argv[1]]
    else:
        calon = [f"{d}:\\xampp" for d in "CDEF"] + ["/opt/lampp", "/Applications/XAMPP/xamppfiles"]
    for folder in calon:
        if os.path.isfile(os.path.join(folder, "apache", "conf", "httpd.conf")):
            return folder, os.path.join(folder, "apache", "conf")
        if os.path.isfile(os.path.join(folder, "etc", "httpd.conf")):  # XAMPP Linux/Mac
            return folder, os.path.join(folder, "etc")
    while True:
        folder = input("  Folder XAMPP tidak ditemukan. Ketik lokasinya (mis. D:\\xampp), atau Enter untuk batal: ").strip().strip('"')
        if not folder:
            sys.exit("  Dibatalkan.")
        if os.path.isfile(os.path.join(folder, "apache", "conf", "httpd.conf")):
            return folder, os.path.join(folder, "apache", "conf")
        print("  [!] Di folder itu tidak ada apache\\conf\\httpd.conf.")


def baca(path):
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def tulis(path, isi):
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(isi)


def pasang(conf):
    httpd = os.path.join(conf, "httpd.conf")
    os.makedirs(os.path.join(conf, "extra"), exist_ok=True)
    tulis(os.path.join(conf, "extra", NAMA_CONF), ISI_CONF.replace("\n", "\r\n") if os.name == "nt" else ISI_CONF)
    isi = baca(httpd)
    if NAMA_CONF not in isi:
        cadangan = httpd + ".sebelum_medisuii"
        if not os.path.exists(cadangan):
            shutil.copy2(httpd, cadangan)
        akhir = "\r\n" if "\r\n" in isi else "\n"
        tulis(httpd, isi.rstrip("\r\n") + akhir + akhir + "# MediSuii (http://localhost/medisuii)" + akhir + BARIS_INCLUDE + akhir)
    print(f"""
  Berhasil dipasang di {httpd}
  Langkah berikutnya:
    1. Buka XAMPP Control Panel -> pada Apache klik Stop, lalu Start lagi
       (kalau Apache belum jalan, cukup klik Start)
    2. Jalankan MediSuii seperti biasa (JALANKAN.bat)
    3. Buka Chrome: http://localhost/{app.JALUR}
  Kalau Apache gagal Start setelah ini, jalankan: python pasang_localhost.py hapus
""")


def hapus(conf):
    httpd = os.path.join(conf, "httpd.conf")
    isi = baca(httpd)
    baris = [b for b in isi.splitlines(keepends=True)
             if NAMA_CONF not in b and "# MediSuii (http://localhost/medisuii)" not in b]
    tulis(httpd, "".join(baris).rstrip("\r\n") + ("\r\n" if "\r\n" in isi else "\n"))
    path_conf = os.path.join(conf, "extra", NAMA_CONF)
    if os.path.exists(path_conf):
        os.remove(path_conf)
    print("\n  Aturan localhost/medisuii sudah dilepas. Restart Apache di XAMPP Control Panel (Stop lalu Start).\n")


def main():
    folder, conf = cari_xampp()
    print(f"  XAMPP ditemukan di {folder}")
    try:
        if len(sys.argv) > 1 and sys.argv[1].lower() == "hapus":
            hapus(conf)
        else:
            pasang(conf)
    except PermissionError:
        sys.exit("  [!] Tidak punya izin menulis ke folder XAMPP. Klik kanan PASANG_LOCALHOST.bat -> Run as administrator.")


if __name__ == "__main__":
    main()
