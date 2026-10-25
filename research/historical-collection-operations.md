# Ücretsiz ham fiyat arşivi

**25 Ekim 2026 güncellemesi:** Kullanıcı veri toplamayı Hetzner'den Mac'e taşıdı.
`trading-history.service` uzak sunucuda durdurulmuş ve devre dışı bırakılmıştır.
Güncel çalışma ve Drive aktarım talimatları [Mac/Drive işletim notundadır](history-mac-drive-operations.md).
Aşağıdaki sunucu yolları ilk kurulumun tarihsel kaydıdır; uzak servisi yeniden başlatmayın.

25 Ekim 2026 tarihinde başlatılan toplama aralığı: **2023-10-25 – 2026-10-23**.
Son tarih tamamlanmış son ABD işlem günüdür. Bu sabit tarih aralığı kendiliğinden
ileri kaymaz; başka aralık ayrı arşiv dizinine alınmalıdır.

## Çalışan parçalar

- Kaynak: `deploy/collect-price-history.py`; yalnız Python standart kütüphanesi.
- Sunucu: `trading-history.service`, yeniden başlatmada otomatik devam eder.
- Veri: `/var/lib/trading/history/raw/<provider>/<hash-prefix>/<sha256>.gz`.
- Manifest ve kalıcı iş/kota kuyruğu: `/var/lib/trading/history/manifest.sqlite3`.
- Gizli anahtar: `/etc/trading/flow/historical.env`; Git'e veya istek kayıtlarına yazılmaz.
- Yerel anahtar dosyası: `.env.historical`, Git tarafından dışlanır.

Durum ve günlük:

```sh
python3 /opt/trading/bin/collect-price-history.py --root /var/lib/trading/history --status
journalctl -u trading-history.service -n 30 --no-pager
```

## Toplanan içerik

1. Nasdaq Trader iki güncel sembol dosyası, SEC şirket/sembol/borsa eşlemesi,
   Tiingo desteklenen tarihsel sembol kataloğu. Kaynak dosyalarının tamamı korunur.
   Fiyat kuyruğuna Nasdaq'taki test dışı menkul kıymetler ve Tiingo'da tarih
   aralığına denk gelen, USD cinsinden belirtilmiş ABD borsası Stock/ETF kayıtları girer.
   Kapsam geniş tutulur; varant/imtiyazlı hisse gibi alt türler temizlikte ayrılmalıdır.
2. SEC şirket submissions dosyaları: eski şirket adları, mevcut semboller/borsalar,
   başvuru tarihleri ve belgelerin kimlikleri. Aralığa denk gelen eski submissions
   dosyaları da kuyruğa eklenir. Belgelerin içerikleri ve finansal tablolar bu aşamada
   indirilmez. SEC istekleri en fazla iki saniyede bir yapılır.
3. Yahoo üç yıllık günlük OHLCV, adjusted-close, temettü, bölünme ve varsa dağıtım
   olayları; tek ham cevapta korunur. API resmî bir arşiv hizmeti değildir;
   engel/hız sınırında beklenir. Paywall veya CAPTCHA aşılmaz.
4. Twelve Data dakika OHLCV: 5.000 satırlık geriye sayfalama, UTC zaman damgası,
   normal seans (`prepost=false`), düzeltilmemiş (`adjust=none`) fiyat isteği.
   İlk dağıtılan birkaç sayfada `adjust` parametresi yoktu; manifest istekleri bu
   farkı gösterir. Sağlayıcı intraday veriyi düzeltilmemiş olarak tarif eder.
   Yanlış sembol, USD dışı para birimi veya ABD dışı MIC yanıtı kabul edilmez.
   Mevcut ücretsiz hesapla gerçek 2023 QQQ dakika cevabı ayrıca doğrulandı.
5. Alpaca SIP dakika OHLCV: `feed=sip`, `adjustment=raw`, `asof=-`, UTC,
   sayfa başına en fazla 10.000 bar. Sayfa kısa olsa da `next_page_token` varsa
   devam edilir. Sembol eşlemesi bilerek kapalıdır; eski isimler otomatik olarak
   bugünkü sembolün altına taşınmaz. İlk yanıtta hiç veri yoksa iş `unavailable`
   olur; eksiksiz indirilmiş sayılmaz. Normal seans dışındaki barlar varsa ham
   cevapta korunur; Twelve Data normal seans serisine sessizce eklenmez.
   Ücretsiz paper anahtarıyla QQQ/TQQQ/EWC için 2023-10-25 dakika SIP erişimi
   HTTP 200 ve üç sembolün her birinde altı bar ile doğrulandı.

Twelve Data en az dokuz saniye arayla, UTC takvim günü başına en fazla 750
istekle kullanılır; 800 kredilik ücretsiz sınırın altında pay bırakılır. Kota
429 cevabında sağlayıcının tüm kuyruğu 24 saat bekler. Kullanım sayacı yeniden
başlatmada korunur. Başka elle yapılan istekler bu yerel sayaca dahil değildir;
sunucu kotası cevabı her zaman önceliklidir. Dakika işiyle günlük/kimlik işleri
farklı kotalarda ilerler. QQQ, TQQQ, EWC ve SPY'nin tarihsel kapsamı önceliklidir;
bu dört sembol kendi aralarında dönüşümlü sayfalanır. Ardından diğer semboller
sıralı turla işlenir; sonradan aynı sembolün bir sonraki eski sayfasına dönülür.

## Güvenilirlik ve sınırlar

Ham baytlar SHA256 ile adlandırılır ve gzip içinde kayıpsız saklanır. Dosya
ve dizin diske senkronlandıktan sonra SQLite işlemi cursor'u ilerletir. Aynı iş
yeniden denenebilir; içerik aynıysa ikinci blob oluşmaz. Manifest gözlem zamanı,
anahtarsız istek, kaynak, HTTP kodu, satır sayısı ve tarih sınırlarını taşır.
Hata yanıt gövdeleri kimlik bilgisi yansıtma ihtimaline karşı saklanmaz.

Beş başarısız denemeden sonra iş `blocked` olarak görünür; eksik tarih otomatik
uydurulmaz veya sıfır hacimle doldurulmaz. İncelenmiş bir işi yeniden denemek için
servisi durdurup yalnız ilgili manifest satırını `pending`, `due=0`, `failures=0`
yapmak gerekir. Kota engeli bütün sağlayıcıya uygulandığından diğer sembollere
geçerek kota aşılmaya çalışılmaz.

Sunucuda 10 GiB'den az yer kalırsa toplama duraklar ve kuyruk korunur. Servis
256 MiB RAM ve tek çekirdeğin %25'i ile sınırlıdır. Veri üç yıllık bütün piyasa
için mevcut diske sığacak diye varsayılmaz; kapasite gerektiğinde ayrıca çözülmelidir.
Bu servis sekiz cüzdanın işlem servislerini veya karar sıklığını değiştirmez.

`done`, o kaynaktaki isteğin/sayfaların tükendiğini belirtir; eksiksiz piyasa
kapsamını kanıtlamaz. Güncel Nasdaq ve SEC listeleri tarihsel evren değildir.
Tiingo kapatılan bazı sembolleri eklese de tüm eski kotasyonları kapsadığı
doğrulanmış değildir. Kaynaklar arasında sembol kimliği doğrulanmadan fiyatlar
birleştirilmez; özellikle isim değiştirme ve sembolün tekrar kullanılması gerekir.
Birleşme/devralma, eski kotasyonlar, tüm borsaların dakika kapsamı ve temettünün
duyuru/ödeme tarihleri henüz tam değildir. Haber toplanmaz.

Alpaca ücretsiz paper hesabının kaydı kullanıcı tarafından tamamlandı. Yeni paper
API anahtarı kullanıcının ayrıca verdiği onayla oluşturuldu, gizli ortam dosyasına
bağlandı. Kod yalnız `data.alpaca.markets` tarihsel bar endpoint'ini çağırır;
emir göndermez ve canlı hesap açmaz. Anahtar paper işlem yetkisi taşıyabilir;
şifre kodda, manifestte veya ortam dosyasında tutulmaz. Alpaca için en az 0,4 saniye
arayla ve kayan 60 saniyede en fazla 180 istek uygulanır. HTTP 429 tüm Alpaca
kuyruğunu 65 saniye, kimlik/erişim hatası 401/403 en az bir saat bekletir.
Eski veri kuyruğu yeni kaynak için otomatik çoğaltılır; diğer kaynakların indirme
noktaları değiştirilmez. Devam eden toplama sonuçları manifestten izlenmelidir.

Sonraki temizlik aşamasında yıl/tarih bölümlü analitik dosyalar üretilebilir;
orijinaller korunur. Günlük fiyatlar ile dakika fiyatları, feed kapsamı ve split
düzeltmeleri farklı olduğundan sessizce birbirinin yerine konmaz. Simülasyonda
gözlem tarihinden önce yayımlanmış veri ile sonradan edinilen katalog/revizyon
bilgisi mutlaka ayrılmalıdır.

Doğrulama: `python3 -m unittest discover -s deploy -p collect_price_history_test.py -v`.

## Sağlayıcı belgeleri

- [Twelve Data intraday düzeltme açıklaması](https://support.twelvedata.com/en/articles/5179064-are-the-prices-adjusted)
- [Twelve Data tarih aralığı ve sayfalama](https://support.twelvedata.com/en/articles/5656039-how-to-get-historical-prices)
- [Twelve Data API parametreleri](https://twelvedata.com/docs)
- [Nasdaq sembol sözlüğü](https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs)
- [SEC API belgeleri](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
- [Alpaca tarihsel barlar ve sembol eşleme parametresi](https://docs.alpaca.markets/us/reference/stockbars)
- [Alpaca SIP/IEX erişimi](https://docs.alpaca.markets/us/docs/market-data-faq)
