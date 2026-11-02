# Tarihsel fiyat toplaması: 2 Kasım 2026 durum denetimi

Bu kayıt bir anlık görüntüdür; canlı durum için salt okunur SQLite manifestine
bakılmalıdır. Aralık 2023-10-25–2026-10-23 olarak sabittir. `done`, kaynak
sayfalamasının bittiğini gösterir, tam piyasa veya kesintisiz seans kanıtı değildir.

## İlerleme ve çalışma zamanı

2 Kasım 14:17 UTC civarında Alpaca 8.802 done, 7.826 pending, 133 blocked ve
247 unavailable; Twelve 942 done ve 16.066 pending; Yahoo 12.927 done ve 4.081
pending idi. Alpaca blocked işlerinin 133'ü beş HTTP 400 hatası almıştı;
diğer 1.211 Alpaca işi dördüncü HTTP 400 sonrasındaydı. Yahoo bekleyenlerinin
3.758'i HTTP 404, 321'i boş günlük gözlemler nedeniyle çözümlenmemişti.
Sembol, hata ve deneme sayısı manifestin `jobs` tablosunda tutulur; durumlar
değişebileceğinden bu özet yeniden deneme listesi olarak kullanılmamalıdır.

Mac güç günlüğü 2 Kasım 14:01–16:42 Türkiye saatleri arasında ağırlıkla uyku
ve kısa bakım uyanmaları gösterdi. Uykuda süreç PID'si korunabilir ama toplama
ilerlemez. Açıkken son bir saatte Alpaca yaklaşık 9,7 milyon, Twelve 772 bin
bar kaydetti. Twelve için 16.066 bekleyen iş ve günde en fazla 750 istek,
her işe en az bir istek varsayımıyla yaklaşık 22 günlük istek kapasitesi
gerektirir; çok sayfalama, hatalar ve uyku süreyi uzatır. Bu, bitiş tarihi
veya veri kapsamı tahmini değildir.

Alpaca'nın HTTP 400 örnekleri arasında `AAC-WS`, `AAIC-P-B` ve `ABR$D` gibi
varant/imtiyazlı sembol biçimleri bulunuyor. Yahoo 404 örnekleri arasında
`BTEC`, `AIU`, `USARW` ve `TEN$F` var. Bağımsız salt okunur örnek kontrollerde
Yahoo AAPL için 752 günlük bar döndürürken ZEUS, BTEC, AIU, BAC-P-N ve OXY-W
404 döndürdü. Bu, genel bir Yahoo kesintisini kanıtlamaz; 404'lerin her birinin
nedenini de belirlemez. Yeniden adlandırma veya varlık kimliği doğrulanmadan
sembolleri dönüştürüp geçmişleri birleştirmeyin. Test istekleri arşive eklenmedi.

QQQ, TQQQ, EWC ve SPY için her üç fiyat kaynağında iş `done` ve manifestteki
en erken/en geç gözlemler istenen aralığın başlangıç ve son işlem günlerine
uzanıyor. Bu sınırlar aradaki seans veya barların eksiksiz olduğunu kanıtlamaz.
Alpaca SIP seans dışı barları içerebilir; Twelve normal seans verisidir.

## Drive ve sonraki kontrol

Denetim sırasında 13 paket, toplam 5.702.379.520 bayt, `pruned` durumundaydı;
son checkpoint'in tam geri okuma doğrulaması kayıtlı ve `checkpoint_needed=0`
idi. Bu kayıt yeni bir canlı Drive tam okuması değildir. Ham dosya veya Drive
arşivi bu denetimde silinmedi.

Collector'ı durdurmadan hatalı kuyrukların otomatik denemelerinin sonucunu
izleyin. `blocked` ve `unavailable` kayıtları kaynak/sembol bazında dışa
aktarılıp güvenilir kimlik ve tarihsel liste kaynaklarıyla ayrıca incelenmeli;
kör sembol dönüşümü uygulanmamalıdır. Toplama bittikten sonra son küçük paket
ve checkpoint ayrıca doğrulanmalı, ardından şirket kimliği ve seans bazında
gerçek kapsam denetimi yapılmalıdır.
