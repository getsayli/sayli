# Pasang SAYLI di VPS

Butuh Ubuntu 22.04+ atau Debian 12+, akses root.

> SAYLI menjalankan kode orang lain. Kodenya dikurung, tapi kurungannya bukan mesin virtual. Sebaiknya pakai VPS yang tidak menyimpan wallet, kunci penting, atau project lain.

**1. Masuk ke VPS:**

```bash
ssh root@IP_VPS
```

**2. Pasang.** Semua file ada di `/root/sayli`, ditambah satu perintah di `/usr/local/bin/sayli`:

```bash
apt-get update && apt-get install -y git
git clone https://github.com/getsayli/sayli.git /root/sayli && bash /root/sayli/deploy/install.sh
```

Harus muncul `Ready: this machine can run SAYLI.`

**3. Coba dengan contoh skill pencuri kunci:**

```bash
sayli test /root/sayli/tests/fixtures/leak-base64
```

Hasilnya harus `LEAK`.

**4. Tes satu pack Aeon:**

```bash
sayli test owner/repo --out /root/sayli/reports
```

Laporan HTML ada di `/root/sayli/reports`. Untuk membukanya di Windows:

```powershell
scp -r root@IP_VPS:/root/sayli/reports .
```

**Hapus:**

```bash
rm -r /usr/local/bin/sayli /root/sayli
```
