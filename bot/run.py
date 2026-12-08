#!/usr/bin/env python3
"""NS Piyasa - sanal para bot yarisi.

Her calistiginda:
  1. Gercek piyasa fiyatlarini ceker (doviz, altin, gumus, BIST100, BTC, ETH)
  2. Her bot kendi kuralina gore karar verir (al / sat / bekle)
  3. Her seyi data/ klasorundeki JSON dosyalarina yazar

Sadece Python standart kutuphanesi kullanir.
"""
import json
import math
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TR = ZoneInfo("Europe/Istanbul")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

BASLANGIC_PARA = 100_000.0
BITIS = datetime(2026, 12, 29, 23, 59, tzinfo=TR)

VARLIK_ADLARI = {
    "USD": "Dolar",
    "EUR": "Euro",
    "ALTIN": "Gram Altın",
    "GUMUS": "Gram Gümüş",
    "BIST": "BIST 100",
    "BTC": "Bitcoin",
    "ETH": "Ethereum",
}
# Alim-satimda kesilen komisyon (oran). Doviz/altinda alis-satis farki zaten var.
KOMISYON = {"USD": 0.0, "EUR": 0.0, "ALTIN": 0.0, "GUMUS": 0.0, "BIST": 0.001, "BTC": 0.001, "ETH": 0.001}

UA = {"User-Agent": "NS-Piyasa-Bot/1.0"}


# ----------------------------------------------------------------- yardimcilar
def simdi():
    return datetime.now(TR)


def iso(dt):
    return dt.astimezone(TR).strftime("%Y-%m-%dT%H:%M:%S%z")


def oku(ad, varsayilan):
    yol = os.path.join(DATA, ad)
    if not os.path.exists(yol):
        return varsayilan
    with open(yol, encoding="utf-8") as f:
        return json.load(f)


def yaz(ad, veri):
    os.makedirs(DATA, exist_ok=True)
    yol = os.path.join(DATA, ad)
    tmp = yol + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, yol)


def getir(url, timeout=20, deneme=4):
    """Bozuk/yarim JSON gelirse birkac kez yeniden dener."""
    son = None
    for i in range(deneme):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            son = e
            time.sleep(3 * (i + 1))
    raise son


def tl(x):
    s = f"{x:,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".") + " TL"


# ------------------------------------------------------------------- fiyatlar
def fiyatlari_cek():
    """Her varlik icin {'al': odenen, 'sat': alinan, 'orta': ortalama, 'gunluk': %} (TL)."""
    d = getir("https://finans.truncgil.com/v4/today.json")
    f = {}

    def ekle(kod, anahtar):
        v = d.get(anahtar) or {}
        sat = float(v.get("Buying") or 0)   # biz satarken aldiklari fiyat
        al = float(v.get("Selling") or 0)   # biz alirken odedigimiz fiyat
        if al <= 0 and sat <= 0:
            return
        if al <= 0:
            al = sat
        if sat <= 0:
            sat = al
        f[kod] = {"al": al, "sat": sat, "orta": (al + sat) / 2, "gunluk": float(v.get("Change") or 0)}

    ekle("USD", "USD")
    ekle("EUR", "EUR")
    ekle("ALTIN", "GRA")
    ekle("GUMUS", "GUMUS")
    ekle("BIST", "XU100")
    if "USD" not in f or "ALTIN" not in f:
        raise RuntimeError("Döviz/altın verisi gelmedi")

    usd = f["USD"]["orta"]
    kripto = {}
    try:
        for s in ("BTCUSDT", "ETHUSDT"):
            t = getir(f"https://data-api.binance.vision/api/v3/ticker/24hr?symbol={s}")
            kripto[s[:3]] = (float(t["lastPrice"]) * usd, float(t["priceChangePercent"]))
    except Exception:
        g = getir("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum"
                  "&vs_currencies=try&include_24hr_change=true")
        kripto["BTC"] = (g["bitcoin"]["try"], g["bitcoin"].get("try_24h_change", 0))
        kripto["ETH"] = (g["ethereum"]["try"], g["ethereum"].get("try_24h_change", 0))
    for k, (p, ch) in kripto.items():
        f[k] = {"al": p, "sat": p, "orta": p, "gunluk": round(ch, 2)}
    return f


def mumlar(sembol, aralik="15m", adet=60):
    """Binance mum kapanislari (USDT). Olmazsa None."""
    try:
        k = getir(f"https://data-api.binance.vision/api/v3/klines?symbol={sembol}&interval={aralik}&limit={adet}")
        return [float(x[4]) for x in k]
    except Exception:
        return None


def ema(seri, n):
    a = 2 / (n + 1)
    e = seri[0]
    for x in seri[1:]:
        e = a * x + (1 - a) * e
    return e


# -------------------------------------------------------------- fiyat gecmisi
class Gecmis:
    def __init__(self, kayitlar):
        self.k = kayitlar  # [{"t": iso, "p": {kod: orta}}]

    def degisim(self, kod, saat, simdiki):
        """Son `saat` saatteki % degisim. Veri yetmezse None."""
        if not self.k:
            return None
        hedef = simdi() - timedelta(hours=saat)
        aday = None
        for r in self.k:
            t = datetime.fromisoformat(r["t"])
            if t <= hedef:
                aday = r
            else:
                break
        if aday is None or kod not in aday["p"]:
            return None
        eski = aday["p"][kod]
        return (simdiki / eski - 1) * 100 if eski else None


# ------------------------------------------------------------------ portfoy
def deger(bot, f):
    t = bot["nakit"]
    for kod, m in bot["varliklar"].items():
        if kod in f:
            t += m * f[kod]["sat"]
    return t


def agirliklar(bot, f):
    toplam = deger(bot, f)
    w = {kod: m * f[kod]["sat"] / toplam for kod, m in bot["varliklar"].items() if kod in f and toplam > 0}
    w["TL"] = bot["nakit"] / toplam if toplam > 0 else 1
    return w


class Islemci:
    def __init__(self, f, zaman, islemler):
        self.f = f
        self.zaman = zaman
        self.islemler = islemler
        self.yeni = 0

    def kaydet(self, bot, tur, kod, miktar, fiyat, tutar, neden):
        self.islemler.append({
            "t": iso(self.zaman), "bot": bot["id"], "tur": tur, "varlik": kod,
            "miktar": round(miktar, 8), "fiyat": round(fiyat, 4), "tutar": round(tutar, 2), "neden": neden,
        })
        bot["islem_sayisi"] = bot.get("islem_sayisi", 0) + 1
        bot["son_islem"] = iso(self.zaman)
        self.yeni += 1

    def al(self, bot, kod, tutar_tl, neden):
        tutar_tl = min(tutar_tl, bot["nakit"])
        if tutar_tl < 50:
            return
        fiyat = self.f[kod]["al"]
        miktar = tutar_tl * (1 - KOMISYON[kod]) / fiyat
        bot["nakit"] -= tutar_tl
        bot["varliklar"][kod] = bot["varliklar"].get(kod, 0) + miktar
        # ortalama giris fiyati
        g = bot.setdefault("giris", {})
        eski_m = bot["varliklar"][kod] - miktar
        g[kod] = ((g.get(kod, fiyat) * eski_m) + fiyat * miktar) / bot["varliklar"][kod]
        self.kaydet(bot, "AL", kod, miktar, fiyat, tutar_tl, neden)

    def sat(self, bot, kod, oran, neden):
        mevcut = bot["varliklar"].get(kod, 0)
        miktar = mevcut * oran
        if miktar <= 0:
            return
        fiyat = self.f[kod]["sat"]
        gelir = miktar * fiyat * (1 - KOMISYON[kod])
        if gelir < 50 and oran < 1:
            return
        bot["nakit"] += gelir
        kalan = mevcut - miktar
        if kalan * fiyat < 1:
            bot["varliklar"].pop(kod, None)
            bot.get("giris", {}).pop(kod, None)
        else:
            bot["varliklar"][kod] = kalan
        self.kaydet(bot, "SAT", kod, miktar, fiyat, gelir, neden)

    def hepsini_sat(self, bot, neden, haric=()):
        for kod in list(bot["varliklar"].keys()):
            if kod not in haric:
                self.sat(bot, kod, 1.0, neden)


def saat_gecti(bot, saat, zaman):
    s = bot.get("son_karar")
    if not s:
        return True
    return zaman - datetime.fromisoformat(s) >= timedelta(hours=saat)


# ------------------------------------------------------------------- botlar
def temkinli(bot, f, g, isl, zaman):
    """Dolar, euro, altin ve TL arasinda; son 24 saatte en iyi gideni tutar."""
    if not saat_gecti(bot, 3, zaman):
        return None
    bot["son_karar"] = iso(zaman)
    evren = ["USD", "EUR", "ALTIN"]
    puan = {}
    for k in evren:
        d = g.degisim(k, 24, f[k]["orta"])
        puan[k] = d if d is not None else f[k]["gunluk"]
    puan["TL"] = 0.0
    eldeki = next(iter(bot["varliklar"]), "TL")
    en_iyi = max(puan, key=puan.get)
    ozet = ", ".join(f"{VARLIK_ADLARI.get(k, k)} %{v:+.2f}" for k, v in puan.items() if k != "TL")
    # Gecis maliyetini (alis-satis farki) karsilamak icin en az %0,4 fark istiyor
    if en_iyi != eldeki and puan[en_iyi] - puan.get(eldeki, 0) >= 0.4:
        isl.hepsini_sat(bot, f"{VARLIK_ADLARI.get(en_iyi, en_iyi)} daha iyi gidiyor")
        if en_iyi != "TL":
            isl.al(bot, en_iyi, bot["nakit"], f"Son 24 saatin en iyisi (%{puan[en_iyi]:+.2f})")
        return f"Değiştirdim → {VARLIK_ADLARI.get(en_iyi, en_iyi)}. ({ozet})"
    ad = VARLIK_ADLARI.get(eldeki, "TL nakit")
    return f"{ad} ile devam, fark masrafa değmez. ({ozet})"


HEDEF_DENGELI = {"ALTIN": 0.30, "USD": 0.20, "BIST": 0.20, "BTC": 0.15, "ETH": 0.15}


def dengeli(bot, f, g, isl, zaman):
    """Sabit dagilim; bir parca hedeften 5 puan saparsa dengeler."""
    hedef = {k: v for k, v in HEDEF_DENGELI.items() if k in f}
    w = agirliklar(bot, f)
    sapma = max(abs(w.get(k, 0) - v) for k, v in hedef.items())
    if w.get("TL", 0) < 0.05 and sapma < 0.05:
        en = max(hedef, key=lambda k: w.get(k, 0) - hedef[k])
        return f"Dağılım yerinde. En çok şişen: {VARLIK_ADLARI[en]} (%{w.get(en, 0) * 100:.1f}, hedef %{hedef[en] * 100:.0f})"
    toplam = deger(bot, f)
    # once fazlalari sat
    for k, v in hedef.items():
        fazla = w.get(k, 0) - v
        if fazla > 0.005 and k in bot["varliklar"]:
            isl.sat(bot, k, fazla / w[k], f"Hedefin üstüne çıktı (%{w[k] * 100:.1f} > %{v * 100:.0f})")
    # sonra eksikleri al
    w2 = agirliklar(bot, f)
    for k, v in hedef.items():
        eksik = v - w2.get(k, 0)
        if eksik > 0.005:
            isl.al(bot, k, eksik * toplam, f"Hedefin altında (%{w2.get(k, 0) * 100:.1f} < %{v * 100:.0f})")
    return "Dengeledim: altın %30, dolar %20, BIST %20, BTC %15, ETH %15"


def kumarbaz(bot, f, g, isl, zaman):
    """Kriptoda trend avcisi: 15 dakikalik EMA9 > EMA21 ise atlar, donunce kacar."""
    sinyal = {}
    for k in ("BTC", "ETH"):
        m = mumlar(k + "USDT")
        if not m:
            continue
        e9, e21 = ema(m[-30:], 9), ema(m[-30:], 21)
        saatlik = (m[-1] / m[-5] - 1) * 100
        sinyal[k] = {"trend": (e9 / e21 - 1) * 100, "saatlik": saatlik}
    if not sinyal:
        return "Kripto mumları gelmedi, bu tur pas."
    eldeki = next((k for k in bot["varliklar"] if k in ("BTC", "ETH")), None)
    ozet = ", ".join(f"{k} trend %{v['trend']:+.2f}, 1sa %{v['saatlik']:+.2f}" for k, v in sinyal.items())

    if eldeki:
        s = sinyal.get(eldeki)
        giris = bot.get("giris", {}).get(eldeki, f[eldeki]["sat"])
        kar = (f[eldeki]["sat"] / giris - 1) * 100
        son = bot.get("son_islem")
        bekledi = (zaman - datetime.fromisoformat(son)) >= timedelta(minutes=30) if son else True
        if kar <= -3:
            isl.sat(bot, eldeki, 1.0, f"Zarar durdur: %{kar:.2f}")
            return f"Ayy {eldeki}'de %{kar:.2f} zarardayım, kaçtım! ({ozet})"
        if s and s["trend"] < 0 and bekledi:
            isl.sat(bot, eldeki, 1.0, f"Trend döndü (kâr/zarar %{kar:+.2f})")
            return f"{eldeki} trendi bozuldu, sattım. Sonuç %{kar:+.2f}. ({ozet})"
        return f"{eldeki}'de bekliyorum, şu an %{kar:+.2f}. ({ozet})"

    adaylar = {k: v for k, v in sinyal.items() if v["trend"] > 0.05 and v["saatlik"] > 0}
    if adaylar:
        sec = max(adaylar, key=lambda k: adaylar[k]["trend"] + adaylar[k]["saatlik"])
        isl.hepsini_sat(bot, "Kriptoya geçiş")
        isl.al(bot, sec, bot["nakit"], f"Yükseliş trendi yakaladım ({ozet})")
        return f"Hepsini {sec}'ye bastım! ({ozet})"
    if "USD" not in bot["varliklar"] and bot["nakit"] > 100:
        isl.al(bot, "USD", bot["nakit"], "Kriptoda trend yok, dolarda bekliyorum")
    return f"Kriptoda trend yok, dolarda pusudayım. ({ozet})"


HEDEF_TEMBEL = {"ALTIN": 0.25, "USD": 0.25, "BIST": 0.25, "BTC": 0.25}


def tembel(bot, f, g, isl, zaman):
    """Ilk gun alir, bir daha dokunmaz."""
    if bot["nakit"] > 1000:
        toplam = bot["nakit"]
        for k, v in HEDEF_TEMBEL.items():
            if k in f:
                isl.al(bot, k, toplam * v, "İlk gün alımı, artık dokunmam")
        return "Aldım: %25 altın, %25 dolar, %25 BIST, %25 Bitcoin. Şimdi uyuyorum 😴"
    return "Zzz… dokunmuyorum."


BOTLAR = [
    {"id": "temkinli", "ad": "Temkinli", "emoji": "🐢", "renk": "#4caf50",
     "aciklama": "Dolar, euro ve altın arasında gidip gelir. 3 saatte bir bakar, son 24 saatte en iyi gideni tutar.",
     "fn": temkinli},
    {"id": "dengeli", "ad": "Dengeli", "emoji": "⚖️", "renk": "#2196f3",
     "aciklama": "%30 altın, %20 dolar, %20 BIST 100, %15 Bitcoin, %15 Ethereum. Dağılım bozulunca düzeltir.",
     "fn": dengeli},
    {"id": "kumarbaz", "ad": "Kumarbaz", "emoji": "🎰", "renk": "#ff5722",
     "aciklama": "Kriptoda yükseliş trendi kovalar. Trend dönerse ya da %3 zarar ederse kaçar, boşta dolarda bekler.",
     "fn": kumarbaz},
    {"id": "tembel", "ad": "Tembel", "emoji": "😴", "renk": "#9e9e9e",
     "aciklama": "İlk gün %25 altın, %25 dolar, %25 BIST, %25 Bitcoin alır ve bir daha hiç dokunmaz.",
     "fn": tembel},
]


# --------------------------------------------------------------------- ana is
def main():
    zaman = simdi()
    durum = oku("durum.json", None)
    if durum and durum.get("bitti"):
        print("Yarış bitti, bir şey yapmıyorum.")
        return

    try:
        f = fiyatlari_cek()
    except Exception as e:
        print("Fiyat alınamadı, bu tur atlanıyor:", e)
        return

    if durum is None:
        durum = {
            "baslangic": iso(zaman), "bitis": iso(BITIS), "baslangic_para": BASLANGIC_PARA,
            "botlar": [{"id": b["id"], "ad": b["ad"], "emoji": b["emoji"], "renk": b["renk"],
                        "aciklama": b["aciklama"], "nakit": BASLANGIC_PARA, "varliklar": {},
                        "islem_sayisi": 0} for b in BOTLAR],
        }

    fiyat_gecmisi = oku("fiyatlar.json", [])
    g = Gecmis(fiyat_gecmisi)
    islemler = oku("islemler.json", [])
    gunluk = oku("gunluk.json", [])
    gecmis = oku("gecmis.json", {"t": [], "botlar": {}, "fiyat": {}})

    isl = Islemci(f, zaman, islemler)
    fnler = {b["id"]: b["fn"] for b in BOTLAR}
    for bot in durum["botlar"]:
        try:
            not_ = fnler[bot["id"]](bot, f, g, isl, zaman)
        except Exception as e:  # bir bot coktu diye digerleri durmasin
            not_ = f"Bir hata oldu, bu turu pas geçtim ({e})"
        if not_:
            bot["dusunce"] = not_
            bot["dusunce_zamani"] = iso(zaman)
            son = next((x for x in reversed(gunluk) if x.get("bot") == bot["id"] and x["tur"] == "not"), None)
            if not son or son["metin"] != not_:
                gunluk.append({"t": iso(zaman), "bot": bot["id"], "tur": "not", "metin": not_})
        bot["deger"] = round(deger(bot, f), 2)
        bot["kar"] = round(bot["deger"] - BASLANGIC_PARA, 2)
        bot["kar_yuzde"] = round((bot["deger"] / BASLANGIC_PARA - 1) * 100, 3)
        bot["dagilim"] = {k: round(v * 100, 1) for k, v in agirliklar(bot, f).items() if v > 0.001}
        zirve = max(bot.get("zirve", BASLANGIC_PARA), bot["deger"])
        dip = min(bot.get("dip", BASLANGIC_PARA), bot["deger"])
        bot["zirve"], bot["dip"] = round(zirve, 2), round(dip, 2)

    # Gun sonu raporu (gun degistiyse)
    bugun = zaman.strftime("%Y-%m-%d")
    if durum.get("son_gun") and durum["son_gun"] != bugun:
        sira = sorted(durum["botlar"], key=lambda b: -b["deger"])
        satir = " | ".join(f"{b['emoji']} {b['ad']}: {tl(b['deger'])} (%{b['kar_yuzde']:+.2f})" for b in sira)
        gunluk.append({"t": iso(zaman), "bot": None, "tur": "rapor",
                       "metin": f"📅 {durum['son_gun']} gün sonu → {satir}"})
    durum["son_gun"] = bugun

    # Bitti mi?
    if zaman >= BITIS:
        durum["bitti"] = True
        sira = sorted(durum["botlar"], key=lambda b: -b["deger"])
        durum["kazanan"] = sira[0]["id"]
        gunluk.append({"t": iso(zaman), "bot": None, "tur": "rapor",
                       "metin": f"🏆 YARIŞ BİTTİ! Kazanan {sira[0]['emoji']} {sira[0]['ad']}: {tl(sira[0]['deger'])}"})

    durum["guncelleme"] = iso(zaman)
    durum["fiyatlar"] = {k: {"al": round(v["al"], 4), "sat": round(v["sat"], 4), "gunluk": v["gunluk"],
                             "ad": VARLIK_ADLARI[k]} for k, v in f.items()}
    durum["tur_sayisi"] = durum.get("tur_sayisi", 0) + 1

    # Bot icin fiyat gecmisi: son 3 gun, her tur
    fiyat_gecmisi.append({"t": iso(zaman), "p": {k: round(v["orta"], 4) for k, v in f.items()}})
    sinir = zaman - timedelta(days=3)
    fiyat_gecmisi = [r for r in fiyat_gecmisi if datetime.fromisoformat(r["t"]) >= sinir]

    # Uygulama icin grafik gecmisi: en az 15 dakikada bir nokta
    son_t = datetime.fromisoformat(gecmis["t"][-1]) if gecmis["t"] else None
    if son_t is None or zaman - son_t >= timedelta(minutes=14) or durum.get("bitti"):
        gecmis["t"].append(iso(zaman))
        for b in durum["botlar"]:
            gecmis["botlar"].setdefault(b["id"], []).append(round(b["deger"]))
        for k, v in f.items():
            gecmis["fiyat"].setdefault(k, []).append(round(v["orta"], 2))
        # eksik kalan seriler hizalansin
        n = len(gecmis["t"])
        for seri in list(gecmis["botlar"].values()) + list(gecmis["fiyat"].values()):
            while len(seri) < n:
                seri.insert(0, seri[0] if seri else None)

    gunluk = gunluk[-600:]

    yaz("durum.json", durum)
    yaz("fiyatlar.json", fiyat_gecmisi)
    yaz("islemler.json", islemler)
    yaz("gunluk.json", gunluk)
    yaz("gecmis.json", gecmis)

    for b in sorted(durum["botlar"], key=lambda b: -b["deger"]):
        print(f"{b['emoji']} {b['ad']:9s} {tl(b['deger']):>18s}  %{b['kar_yuzde']:+.3f}  | {b.get('dusunce', '')}")
    print(f"Yeni işlem: {isl.yeni}")


if __name__ == "__main__":
    main()
