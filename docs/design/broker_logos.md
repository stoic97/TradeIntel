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
| 5paisa | letter mark | https://www.5paisa.com/favicon.ico | 22 Dec 2026 | Looked at again: its only site icon (48 × 48) and its 400 × 400 circle image are pictures of a coin, not a flat mark, and its header logos are wide wordmarks; letter mark until 5paisa publishes a square mark |
| Motilal Oswal | motilal.png | https://www.motilaloswal.com/favicon.ico | 22 Dec 2026 | 256 × 256, the square "mo" mark; the site sends the file gzip-encoded, and once decoded (as a browser does) it is a PNG |
| Paytm Money | paytm.svg | https://static.paytmmoney.com/images/web/pml-logo.svg | 18 Dec 2026 | SVG, the mark from paytmmoney.com's header |
| Sharekhan | sharekhan.png | https://www.sharekhan.com/favicon-48x48.ico | 18 Dec 2026 | 48 × 48 |
| Axis Direct | axis.png | https://simplehai.axisdirect.in/templates/axisdirect/favicon.ico | 18 Dec 2026 | 64 × 64 |
| Alice Blue | aliceblue.png | https://aliceblueonline.com/favicon.ico | 18 Dec 2026 | 210 × 148, not square; drawn whole inside the square |
| Nuvama | nuvama.svg | https://www.nuvamawealth.com/favicon.svg | 18 Dec 2026 | SVG |
| Geojit | geojit.svg | https://my.geojit.com/assets/images/Logo/MyGeoJit.loader.logo.svg | 19 Dec 2026 | SVG, the G mark from MyGeojit's own site; geojit.com publishes only a 16 × 16 icon |
| HDFC Securities | letter mark | https://www.hdfcsec.com/favicon.ico | 22 Dec 2026 | Looked at again: hdfcsec.com still publishes only a 16 × 16 icon, and its header SVG is the square mark and the wordmark in one wide file; letter mark until a square mark of at least 32 px is published on its own |
| ICICI Direct | icici.png | https://www.icicidirect.com/Content/images/favicon.ico | 19 Dec 2026 | 48 × 48 (a PNG served under the .ico name) |
| IIFL Securities | iifl.png | https://www.iiflcapital.com/favicon.png | 19 Dec 2026 | 123 × 122 |
| INDmoney | indmoney.png | https://www.indmoney.com/favicon.ico | 19 Dec 2026 | 64 × 64 |
| mStock | mstock.png | https://www.miraeassetmaps.in/favicon.ico | 19 Dec 2026 | 48 × 48; mstock.com redirects to miraeassetmaps.in, mStock's own site |
| SBI Securities | sbi.png | https://www.sbisecurities.in/favicon.ico | 19 Dec 2026 | 32 × 32, the only square mark sbisecurities.in links |

Brand use is each broker's to grant. Before launch, the owner writes to each broker or reads its brand terms, and records the answer here. Until then these files are used only to show a trader his own broker's mark on his own page.
