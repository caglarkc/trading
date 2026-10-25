# Mac → Drive tarihsel fiyat toplaması

Kullanıcının 25 Ekim 2026 talimatı: Hetzner'e yeni veri indirme; Mac'te en fazla
50 GB yerel havuz kullan; veriyi parçalar halinde Drive'a yükle; yükleme doğrulanınca
yerel kopyaları sil; tamamlanana kadar izle. Haberler kapsam dışıdır.

## Güncel yerleşim

- Tek kaynak checkout: `/Users/caglarkc/Desktop/GitHub/trading`.
- Ham veri, kuyruk ve manifest: `runtime/historical/archive/` (Git dışında).
- Yerel sağlayıcı anahtarları: `.env.historical`, izin 0600 (Git dışında).
- Drive ayarları: `runtime/historical/drive-config.json`.
- rclone OAuth ayarları ve ilk yetkilendirme günlüğü yalnız `runtime/historical/`
  altında, izin 0600 tutulmalıdır. Bunları Drive'a veya Git'e yüklemeyin.
- rclone ikilisi: `bin/rclone`, resmî v1.75.2 osx-arm64 dağıtımı. ZIP'in SHA256
  özeti resmî `SHA256SUMS` ile karşılaştırılarak kuruldu; ikili Git dışındadır.
- Başlatıcı: `deploy/start-local-history.py`; işleyici: `deploy/run-local-history.py`.
- Paketleme: `deploy/history-drive-batches.py`; aktarım: `deploy/history-drive-uploader.py`.

Mac'e kopyalanan ilk arşivin SQLite bütünlük kontrolü `ok`, **2.027 farklı ham
dosyanın açılmış SHA256 kontrolü hatasız** çıktı. Uzak arşiv yedek olarak korunur;
uzak indirme servisi kapalı kalır. Sekiz cüzdanın `trading-models.service`
servisi değişmedi.

## Başlat / durdur / incele

Komutları proje kökünde, Mac'teki yetkili Codex oturumundan çalıştırın:

```sh
/opt/homebrew/bin/python3 deploy/start-local-history.py
/opt/homebrew/bin/python3 deploy/start-local-history.py --status
/opt/homebrew/bin/python3 deploy/start-local-history.py --stop
# Yalnız kullanıcının yeniden başlatma isteği varsa:
/opt/homebrew/bin/python3 deploy/start-local-history.py --resume
```

Başlatıcı gerçek komutu denetleyen bir PID dosyası kullanır; başka Python
süreçlerini öldürmez. Durdurma yalnız bu işin süreç grubuna SIGTERM gönderir ve
`archive/PAUSE` bırakır. Otomatik gözetim bu işareti kaldırmaz.

launchd üzerinden doğrudan Python başlatmak bu Mac'te Desktop klasörü erişimi
beklettiği için kullanılmadı. Deneme LaunchAgent'i kaldırıldı; ek Desktop izni
verilmedi. İşleyici yetkili masaüstü oturumunun çocuğu olarak çalışır. Mac açık,
çevrimiçi ve Codex çalışırken 30 dakikalık sohbet heartbeat'i durumu kontrol eder
ve kullanıcı durdurmamışsa çöken işleyiciyi yeniden başlatabilir. Uyku/kapanma
sırasında veri toplanmaz; kayıtlı cursor'lardan devam edilir.

`archive/local-state.json` toplama durumunu; `archive/drive-state.json` aktarımı
gösterir. Loglar `runtime/historical/collector.log` ve `collector-error.log`.
Manifesti okurken `sqlite3.connect('file:<absolute-path>?mode=ro', uri=True)`
kullanın. Sadece çalışan PID, gerçekten yeni veri indirildiğinin kanıtı değildir;
`responses` tablosundaki yeni gözlem zamanını ve satır sayısını da kontrol edin.

## Parçalar ve güvenli alan geri kazanımı

Yerel havuzun yapılandırılmış sınırı 50.000.000.000 bayttır. İşleyici yaklaşık
48 GB'da yeni kaynak çağrılarını duraklatır; paket ve kontrol noktaları için pay
bırakır. Diskte 12 GiB altı boş alanda da duraklar. Yükleyici bu sırada hazır
parçaları aktarmaya devam edebilir.

Ham dosyalar zaten gzip'tir; ikinci kez sıkıştırılmadan yaklaşık 1 GB'lık tar
paketlerine alınır. İlk paket daha küçüktür. Çok sayıda küçük dosyada paket
başına 5.000 dosya sınırı nedeniyle daha küçük paketler oluşabilir. Her paket
`bundle-manifest.json` içerir: tarih aralığı, ham dosya yolları ve orijinal SHA256,
gzip SHA256, kaynağın temizlenmiş isteği, gözlem zamanı ve satır sınırları.

SQLite'da `drive_batches` ve `drive_batch_items` paketleri, `cloud_blobs` ise
Drive'da doğrulanmış ham dosyaların konumlarını tutar. Yeni dosyanın tar'a alınması
yerel orijinali silmez. Yükleyici şu sırayı uygular:

1. `rclone copyto --immutable --checksum` ile benzersiz adlı paketi yükler.
2. Drive dosya kimliği ve boyutunu okur.
3. Paketin **tamamını Drive'dan yeniden akıtarak SHA256 ve bayt sayısını** karşılaştırır.
   İndirme bellekte akıtılır; ikinci bir büyük disk kopyası üretilmez.
4. Doğrulama kaydını SQLite'a kalıcı yazar. Yerel dosyaların değişmediğini tekrar
   denetledikten sonra yalnız o pakete ait gzip dosyalarını ve yerel tar'ı siler.
5. Manifestin SQLite backup API ile tutarlı anlık görüntüsünü alır, gzip ile
   Drive'a yükler ve yeniden indirerek doğrular. `latest-cloud-checkpoint.json`
   son doğrulanmış yedeği gösterir. Yedek aktarımı başarısızsa yeniden denenir.

Aktarım hatasında orijinaller korunur. Drive dosyaları otomatik silinmez.
`--sync`, `purge`, genel klasör temizliği veya başka projelerin dosyalarını
silme kullanılmaz. Verilerin tümünün yüklenmesi bitmeden yerel manifest silinmez.

## Drive bağlantısı

Google Drive bağlayıcısı doğru hesabı (`alicaglarkocer@gmail.com`) doğruladı ve
193 baytlık test dosyasını yükleyip geri okudu. Ancak bağlayıcı 137 MB'lık ilk
paketi **100 MiB sınırı** nedeniyle yüklemedi. Bu başarısız denemeden sonra hiçbir
ham dosya silinmedi.

Büyük ve otomatik aktarımlar için resmî rclone bağlandı. Google OAuth kapsamı
`drive.file`: yalnız uygulamayla kullanılan belirli dosyalara erişim. Tüm Drive'a
genel erişim istenmez. Uygulama kendi arşiv klasörünü oluşturabilir. Yeni erişim
izni Google'ın onay ekranında kullanıcıdan ayrıca istendi ve kullanıcı
**“Evet, izin ver ve devam et”** yanıtıyla onayladı. Yetkilendirme tamamlandı.
`drive-state.json` içindeki `awaiting_drive_authorization`, aktarımın henüz
yetkilendirilmediği anlamına gelir; bu durumda indirme yerel alan sınırına kadar
ilerler. Nihai klasör kimliği yetkilendirme sonrası yapılandırmadan okunmalıdır.

OAuth tamamlandıktan sonra `drive-config.json` içinde `rclone_config` (0600 dosya
yolu), `rclone_remote` (uygulamanın arşiv klasörü), `folder_id`, `folder_url`
olmalıdır. İzin token'ı bu JSON'a değil ayrı rclone config dosyasına konur.
Yükleyici ayarları yeniden okuduğundan çalışan işleyici bu bağlantıyı otomatik görür.

Güncel veri klasörü: [Trading Historical Data Archive 2023-2026](https://drive.google.com/drive/folders/1z9-pPyTx4MYR5TV90pdKmtKV0_YISgTd).
Bağlayıcıyla oluşturulan önceki klasörde yalnız küçük erişim kontrolü dosyası
vardır; asıl veri arşivi yukarıdaki rclone klasörüdür.

İlk gerçek uçtan uca doğrulama 25 Ekim 2026'da tamamlandı: **137.216.000 baytlık**
tar paketi Drive'a yüklendi, tamamı yeniden indirilerek SHA256
`435846b9c27809ad785950725b7adb572b9fcb98075ab98a4063e9b2fedc000c`
ile eşleşti. Drive dosya kimliği `1pjjEGPhunNmrcJv21NP73CwG3mu1kbI1`.
Paket `pruned` durumuna geçti, gzip orijinalleri ve yerel tar için toplam
269.071.922 bayt yer geri kazanıldı. Son SQLite kontrol noktası da Drive'a
aktarılıp tam geri okumayla doğrulandı; konumu `latest-cloud-checkpoint.json` içindedir.
İlk otomatik denemede geçici aktarım hatası olmuş, dosyalar korunmuş ve aynı
aktarımı yeniden deneyerek bu gerçek doğrulama tamamlanmıştır.

Ardından **201.359.360 baytlık ikinci paket**, çalışan işleyicinin yükleyici
döngüsü tarafından otomatik yüklendi, tam geri okumayla doğrulandı ve yerel
kopyaları temizlendi. İki paketin toplamı 338.575.360 bayttır; `cloud_blobs`
5.355 ham dosyayı gösterir. İkinci kontrol noktası da doğrulanıp aktarılmış,
`checkpoint_needed=0` ve yükleyici `idle` olmuştur. Böylece otomatik aktarımın
yalnız hazırlandığı değil, gerçek veriyle çalıştığı da doğrulandı.

rclone başlangıçta paylaşılan Google istemci kimliğinin 2026 içinde kullanımdan
kaldırılacağına ilişkin uyarı verir. Mevcut erişim gerçek transferle çalışıyor;
kimlik kapanırsa yeni bir istemci yapılandırması gerekebilir. Gözetim bunu
aktarılmış veri gibi kabul etmemeli ve erişim hatasını bildirmelidir.

## Gözetim ve tamamlanma

Sohbet heartbeat adı: **Tarihsel veri indirme ve Drive kontrolü**; aralık 30 dakika.
Olağan ilerlemede sessiz kalır; çözülemeyen hata, gerekli kullanıcı eylemi, önemli
dönüm noktası veya tamamlanmada bildirir. Aynı hata için sürekli bildirim üretmez.

`pending=0`, tüm istenen tarihsel verinin elde edildiği anlamına gelmez.
`blocked`/`unavailable`, tarihsel evren ve kurumsal işlem boşlukları ayrıca raporlanır.
Son küçük paketin, bütün veri paketlerinin ve son kontrol noktasının Drive'da
doğrulandığı görülmeden aktarım tamamlandı sayılmaz. Kaynak boşlukları kalırsa
bunlar açıkça bildirilir. Terminal sonuçta heartbeat duraklatılır.

## Testler

```sh
/opt/homebrew/bin/python3 -m unittest discover -s deploy -p '*history*test.py' -v
```

18 test: kalıcı cursor/kota, kayıpsız paket, yanlış/eksik/bozuk yükleme, yanlış
hedef klasör, değişmiş yerel dosya, doğrulanmamış silmeyi engelleme ve güvenli
yerel temizliği kapsar. Bunlar gerçek Drive uçtan uca testinin yerine geçmez.

Kaynaklar: [rclone Drive kapsamları](https://rclone.org/drive/#scopes),
[resmî dağıtım](https://downloads.rclone.org/v1.75.2/),
[Drive devam ettirilebilir yükleme](https://developers.google.com/workspace/drive/api/guides/manage-uploads).
