"""
Membagikan MediSuii supaya bisa dicoba dari perangkat lain. Laptop ini tetap menjadi server.

  python bagikan.py         -> lewat INTERNET (Cloudflare Tunnel, gratis, tanpa akun):
                               dapat link https://....trycloudflare.com yang bisa dibuka dari mana saja
  python bagikan.py wifi    -> lewat jaringan Wi-Fi/LAN yang sama: http://IP-laptop:8765/medisuii

Setiap orang wajib masuk dengan kata sandi (diatur di config.ini, bagian [bagikan]):
  sandi_pemilik -> akses penuh (Mode Operasional Riil + Mode Demo)
  sandi_tamu    -> hanya Mode Demo / RS Coba (data simulasi), data pasien riil tidak terlihat
Kalau dikosongkan, sandi dibuat acak setiap kali skrip ini dijalankan dan ditampilkan di layar.
"""

import configparser
import os
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import urllib.request

import app

FOLDER = os.path.dirname(os.path.abspath(__file__))
UNDUH = "https://github.com/cloudflare/cloudflared/releases/latest/download/"


def baca_sandi():
    k = configparser.ConfigParser()
    k.read(os.path.join(FOLDER, "config.ini"), encoding="utf-8")
    s = k["bagikan"] if k.has_section("bagikan") else {}
    pemilik, tamu = s.get("sandi_pemilik", "").strip(), s.get("sandi_tamu", "").strip()
    acak = not pemilik or not tamu
    pemilik = pemilik or secrets.token_urlsafe(9)
    tamu = tamu or secrets.token_urlsafe(6)
    if len(pemilik) < 8:
        sys.exit("  [!] sandi_pemilik di config.ini minimal 8 karakter, supaya data riil aman.")
    if pemilik == tamu:
        sys.exit("  [!] sandi_pemilik dan sandi_tamu di config.ini harus berbeda.")
    return pemilik, tamu, acak


def ip_lan():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def nama_cloudflared():
    sistem, mesin = platform.system(), platform.machine().lower()
    if sistem == "Windows":
        return "cloudflared-windows-amd64.exe" if "64" in mesin else "cloudflared-windows-386.exe"
    if sistem == "Linux":
        return "cloudflared-linux-arm64" if mesin in ("aarch64", "arm64") else "cloudflared-linux-amd64"
    return None


def siapkan_cloudflared():
    """Cari cloudflared (program tunnel dari Cloudflare); unduh sekali dari GitHub resmi bila belum ada."""
    ada = shutil.which("cloudflared")
    if ada:
        return ada
    nama = nama_cloudflared()
    if not nama:
        sys.exit("  [!] Pasang cloudflared dulu (Mac: brew install cloudflared), lalu jalankan lagi.")
    lokal = os.path.join(FOLDER, "cloudflared.exe" if nama.endswith(".exe") else "cloudflared")
    if not os.path.exists(lokal):
        print(f"  Mengunduh cloudflared (sekali saja, +/- 60 MB) dari {UNDUH}{nama} ...")
        try:
            urllib.request.urlretrieve(UNDUH + nama, lokal + ".unduh")
        except Exception as e:
            sys.exit(f"  [!] Gagal mengunduh cloudflared ({e}).\n"
                     f"      Unduh manual dari {UNDUH}{nama}, ganti namanya jadi {os.path.basename(lokal)},\n"
                     f"      lalu taruh di folder ini: {FOLDER}")
        os.replace(lokal + ".unduh", lokal)
        os.chmod(lokal, 0o755)
    return lokal


def jalankan_tunnel(port, sandi_info):
    proses = subprocess.Popen([siapkan_cloudflared(), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")

    def baca():
        ketemu = False
        for baris in proses.stdout:
            m = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", baris)
            if m and not ketemu:
                ketemu = True
                tampilkan(m.group(0), "INTERNET (bisa dibuka dari HP/laptop mana saja)", sandi_info)
            elif not ketemu and re.search(r"failed|\bERR\b", baris):
                print("  [cloudflared] " + baris.strip())
        if not ketemu:
            print("\n  [!] Tunnel internet gagal dibuat. Cek koneksi internet laptop, lalu jalankan lagi.\n"
                  "      Sementara itu aplikasi tetap bisa dibagikan lewat Wi-Fi: BAGIKAN_WIFI.bat\n")
    threading.Thread(target=baca, daemon=True).start()
    return proses


def tampilkan(alamat, jalur, sandi_info):
    garis = "=" * 64
    print(f"\n{garis}\n  MediSuii SIAP DIBAGIKAN · {jalur}\n\n  Alamat : {alamat}\n{sandi_info}\n{garis}")
    print("  Bagikan ALAMAT + SANDI TAMU ke teman/penguji.")
    print("  Laptop harus tetap menyala, tidak tidur (sleep), dan jendela ini jangan ditutup.\n")


def main():
    lewat_wifi = len(sys.argv) > 1 and sys.argv[1].lower() in ("wifi", "lan")
    pemilik, tamu, acak = baca_sandi()
    app.BAGIKAN.update(aktif=True, sandi={"pemilik": pemilik, "tamu": tamu})
    sandi_info = (f"  Sandi tamu   : {tamu}   (hanya Mode Demo)\n"
                  f"  Sandi pemilik: {pemilik}   (akses penuh, JANGAN dibagikan)"
                  + ("\n  (sandi dibuat acak untuk sesi ini; atur sendiri di config.ini bagian [bagikan])" if acak else ""))
    port = app.cari_port(app.PORT_AWAL)
    proses = None
    try:
        if lewat_wifi:
            tampilkan(f"http://{ip_lan()}:{port}/{app.JALUR}/", "WI-FI / JARINGAN YANG SAMA", sandi_info)
            print("  Kalau Windows bertanya soal firewall, pilih 'Allow access' (Private networks).\n")
            app.main(host="0.0.0.0", port=port)
        else:
            proses = jalankan_tunnel(port, sandi_info)
            print("  Membuka tunnel internet, tunggu beberapa detik sampai alamat https muncul ...")
            app.main(host="127.0.0.1", port=port)
    finally:
        if proses:
            proses.terminate()


if __name__ == "__main__":
    main()
