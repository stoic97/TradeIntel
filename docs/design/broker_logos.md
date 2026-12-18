# Broker logos

Each broker's mark on step 1, step 2 and in the header, under `services/production/api/static/img/brokers/`. Every file came from the broker's own website: the square icon the broker publishes for its site (its app icon or favicon), on the date given. None came from another app or an aggregator. Files are as the broker published them, re-saved without metadata; none is recoloured or redrawn.

Where a broker publishes no square mark Scope could use, the page draws a neutral letter mark, and the table says so.

`tests/unit/repo/test_broker_logos.py` checks that every broker in `services/production/api/brokers.py` has a line here, that every file has one, and that no SVG carries a script or reaches outside itself.

| Broker | File | Source | Taken on | Note |
|---|---|---|---|---|
| Zerodha | zerodha.png | https://zerodha.com/static/images/favicon.png | 18 Dec 2026 | 48 × 48, the largest square mark zerodha.com publishes; its SVG is the wordmark |
| Dhan | dhan.png | https://dhan.co/apple-touch-icon.png | 18 Dec 2026 | 180 × 180 |
| Groww | groww.png | https://groww.in/favicon32x32-groww.ico | 18 Dec 2026 | 32 × 32, the only square mark groww.in links; sharp at 20 and 32 px, soft at 40 |
| Upstox | upstox.png | https://upstox.com/marketing-page-assets/favicon/favicon-196x196.png | 18 Dec 2026 | 196 × 196 |
| Angel One | angelone.png | https://www.angelone.in/favicon.ico | 18 Dec 2026 | 96 × 96 frame of the icon |
| Fyers | fyers.png | https://fyers.in/icon.png | 18 Dec 2026 | 192 × 192 |
| Kotak Securities | kotak.svg | https://www.kotaksecurities.com/favicon.svg | 18 Dec 2026 | SVG |
| Sahi | sahi.png | https://www.sahi.com/favicon.ico | 18 Dec 2026 | 48 × 48, the only mark sahi.com links |
| 5paisa | letter mark | https://www.5paisa.com/favicon.ico | 18 Dec 2026 | Its site icon is a picture, not its mark, and its logos are wordmarks; letter mark until 5paisa's own square mark is found |
| Motilal Oswal | letter mark | https://www.motilaloswal.com/favicon.ico | 18 Dec 2026 | The icon file would not open as an image; letter mark until a readable one is taken |
| Paytm Money | paytm.svg | https://static.paytmmoney.com/images/web/pml-logo.svg | 18 Dec 2026 | SVG, the mark from paytmmoney.com's header |
| Sharekhan | sharekhan.png | https://www.sharekhan.com/favicon-48x48.ico | 18 Dec 2026 | 48 × 48 |
| Axis Direct | axis.png | https://simplehai.axisdirect.in/templates/axisdirect/favicon.ico | 18 Dec 2026 | 64 × 64 |
| Alice Blue | aliceblue.png | https://aliceblueonline.com/favicon.ico | 18 Dec 2026 | 210 × 148, not square; drawn whole inside the square |
| Nuvama | nuvama.svg | https://www.nuvamawealth.com/favicon.svg | 18 Dec 2026 | SVG |
| Geojit | letter mark | https://www.geojit.com/ | 19 Dec 2026 | Added to the registry on 19 Dec (TICKET-1305); letter mark until its own square mark is taken from geojit.com |
| HDFC Securities | letter mark | https://www.hdfcsec.com/ | 19 Dec 2026 | Added 19 Dec; letter mark until its own square mark is taken from hdfcsec.com |
| ICICI Direct | letter mark | https://www.icicidirect.com/ | 19 Dec 2026 | Added 19 Dec; letter mark until its own square mark is taken from icicidirect.com |
| IIFL Securities | letter mark | https://www.iiflcapital.com/ | 19 Dec 2026 | Added 19 Dec; letter mark until its own square mark is taken from iiflcapital.com |
| INDmoney | letter mark | https://www.indmoney.com/ | 19 Dec 2026 | Added 19 Dec; letter mark until its own square mark is taken from indmoney.com |
| mStock | letter mark | https://www.mstock.com/ | 19 Dec 2026 | Added 19 Dec; letter mark until its own square mark is taken from mstock.com |
| SBI Securities | letter mark | https://www.sbisecurities.in/ | 19 Dec 2026 | Added 19 Dec; letter mark until its own square mark is taken from sbisecurities.in |

Brand use is each broker's to grant. Before launch, the owner writes to each broker or reads its brand terms, and records the answer here. Until then these files are used only to show a trader his own broker's mark on his own page.
