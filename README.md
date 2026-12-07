# NS Piyasa 🏁

Sanal 100.000 TL ile 4 botun gerçek piyasa fiyatlarında yarışı. Bitiş: **29 Aralık 2026 23:59**.

| Bot | Kural |
|---|---|
| 🐢 Temkinli | Dolar, euro, altın arasında; 3 saatte bir son 24 saatin en iyisini tutar |
| ⚖️ Dengeli | %30 altın, %20 dolar, %20 BIST 100, %15 BTC, %15 ETH; bozulunca dengeler |
| 🎰 Kumarbaz | Kriptoda 15 dk trend kovalar, %3 zararda kaçar, boşta dolarda bekler |
| 😴 Tembel | İlk gün %25 altın/dolar/BIST/BTC alır, hiç dokunmaz |

- Fiyatlar: finans.truncgil.com (döviz, altın, gümüş, BIST 100), Binance (BTC, ETH)
- Bot GitHub Actions ile ~5 dakikada bir çalışır (`bot/run.py`), sonuçlar `data/` klasöründe.
- Alırken satış fiyatından, satarken alış fiyatından işlem yapar; BIST ve kriptoda %0,1 komisyon.
- `app/` klasöründe NS Piyasa Android uygulaması var.

Tamamen sanal para, eğlencesine bir deney. Yatırım tavsiyesi değildir.
