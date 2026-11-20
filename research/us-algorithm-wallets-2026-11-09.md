# ABD cüzdanları: algoritma referanslı ikinci grup

Bu tasarım hazırlanma aşamasındadır; uygulanmış veya kârlılığı kanıtlanmış bir strateji değildir. Mevcut US-FAST, US-EVENT ve US-PATIENT oturumları, bakiyeleri, işlemleri ve talimatları korunur. Beş yeni, bağımsız hesap 100.000 USD başlangıçla açılır; eski beş hesabın geçmişi arşivlenir ve aktif işleyişten çıkarılır.

| Yeni karakter | Karar önceliği | Göstergelerin rolü |
|---|---|---|
| US-ALGO-FAST | Kısa vadeli fırsat ve giriş/çıkış | 5/20 günlük getiri, RSI ve fiyat ortalamaları |
| US-ALGO-EVENT | Bilanço ve beklenti farkı | Fiyatın olay öncesi ve sonrası bağlamı |
| US-ALGO-PATIENT | Şirket kalitesi ve değerleme | Zamanlama ve risk bağlamı |
| US-ALGO-MOMENTUM | Orta vadeli göreli güç ve trend | 20/60 günlük getiri, 20/50 günlük ortalamalar |
| US-ALGO-DEFENSIVE | Dayanıklılık, çeşitlendirme ve risk | 20 günlük geçmiş oynaklık ve trend |

Momentum ve savunmacı faktörler literatürde araştırılmıştır, ancak oradaki uzun/kısa portföyler bu uzun pozisyonlu, küçük ve kısa süreli deneyle aynı değildir; avantaj aktarımı varsayılmaz. Bkz. [momentum araştırması](https://www.aqr.com/insights/research/journal-article/momentum-crashes), [düşük risk araştırması](https://www.aqr.com/Insights/Research/Journal-Article/Low-Risk-Investing-Without-Industry-Bets) ve [faktörlerin zaman içinde değişimi](https://www.aqr.com/Insights/Research/Journal-Article/How-Do-Factor-Premia-Vary-Over-Time-A-Century-of-Evidence).

Teknik referanslar tamamlanmış günlük düzeltilmiş kapanışlarda SMA 20/50, basit 5/20/60 işlem günü getirisi, Wilder RSI 14 ve 20 günlük log getirilerin örnek standart sapmasından yıllıklandırılmış oynaklıktır. Yetersiz gözlem null, erişim sorunu hata olarak verilir; hiçbir çıktı fiyat tahmini veya zorunlu emir değildir. Tek kaynaklı tarihsel veride kapsam, kurumsal eylem düzeltmesi ve bağımsız doğrulama belirsizliği korunur. Gün içi gerçekleşme fiyatı ve tarihsel düzeltilmiş kapanış ayrı ölçülerdir.

Eski cüzdanların veri bütünlüğü için finansal kayıtları silinmeden aktif hesap listesinden çıkarılması tasarlanır. Kesimden hemen önce yeni tutarlı arşiv ve mevcut üç ABD cüzdanının parmak izi alınmalı; eski bekleyen iş ve emirlerin çalışması engellenmeli ve geçiş sonrası üçünün parmak izi karşılaştırılmalıdır. Yeni cüzdanlar ve uygulama gerçek bir emir kaydı oluşana kadar alım yapılmış diye sunulmamalıdır.
