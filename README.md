# Trading

Trading, büyük dil modellerinin (LLM) piyasa verisiyle nasıl karar verdiğini inceleyen bir sanal işlem araştırma projesidir. Go API ve PostgreSQL, her sanal cüzdanın emirlerini, ücretlerini ve muhasebe kayıtlarını tutar. TypeScript gözlem paneli, cüzdanları ve işlem geçmişini tarayıcıda gösterir.

> **Yatırım tavsiyesi değildir.** Proje araştırma ve eğitim amaçlıdır. Aşağıdaki sayılar sanal işlemlere aittir. Geçmiş simülasyon sonuçları gelecekteki getiriyi garanti etmez. Yazılımı kullanımınızın ve kendi yatırım kararlarınızın sorumluluğu size aittir. Gerçek işlemlerde sermayenizi kaybedebilirsiniz.

## Sanal pilotun en yüksek kârlı üç kapanışı

Sanal pilotun 14 Ekim–19 Kasım 2026 tarihleri arasındaki 90 kapanış kaydı, işlem masrafları sonrası net USD kârına göre sıralandı. Simülatör, gerçekleşme fiyatlarında gözlemlenen piyasa verilerini kullandı. Tabloda yalnızca ilk üç kapanış yer alır. Tarih ve saatler ABD Doğu saatine göredir.

| Sıra | Tarih ve saat | Sanal cüzdan | Enstrüman | Satılan pay | Net kâr | Satılan payların maliyetine göre net getiri |
| --- | --- | --- | --- | ---: | ---: | ---: |
| 1 | 28 Ekim 2026, 10.05 | TQQQ-FAST | TQQQ | 500 | +1.704,25 USD | +%5,01 |
| 2 | 4 Kasım 2026, 12.03 | TQQQ-FAST | TQQQ | 600 | +1.013,21 USD | +%2,76 |
| 3 | 4 Kasım 2026, 15.03 | TQQQ-FAST | TQQQ | 600 | +695,21 USD | +%1,89 |

Net kâr, sanal muhasebe defterinin ilgili satış için kaydettiği tutardır. Yüzde, yuvarlama öncesi net kârın satılan paylara tahsis edilen maliyete bölünmesiyle hesaplanır. Tablo seçili kapanışları gösterir. Toplam portföy getirisi, risk veya stratejinin genel başarısı bu üç işlemden çıkarılamaz.

## Yerel kurulum

Go 1.27.1, PostgreSQL sunucusu ve istemci araçları, Node.js 22.12+ ve OpenSSL gerekir. Komutları repo kökünde, yönetici yetkiniz olan ayrı bir yerel PostgreSQL örneğine karşı çalıştırın. Bu örnekte PostgreSQL'in `127.0.0.1:5432` üzerinde çalıştığı ve komut satırı araçlarının kendi yerel yönetici hesabınızla bağlanabildiği varsayılır.

Önce veritabanını ve uygulama rollerini oluşturun. İlk kurulumda aşağıdaki rol adlarının yerel PostgreSQL örneğinde kullanılabilir olması gerekir.

```sh
createdb trading_local
export POSTGRES_USER="$(id -un)" POSTGRES_DB=trading_local
export OWNER_PASSWORD="$(openssl rand -hex 24)"
export AGENT_PASSWORD="$(openssl rand -hex 24)"
export WORKER_PASSWORD="$(openssl rand -hex 24)"
export OPERATOR_PASSWORD="$(openssl rand -hex 24)"
sh deploy/init-roles.sh
```

Migration'ları çalıştırın, örnek cüzdanları oluşturun ve API'yi başlatın.

```sh
export DATABASE_OWNER_URL="postgresql://trading_owner:${OWNER_PASSWORD}@127.0.0.1:5432/trading_local?sslmode=disable"
export DATABASE_AGENT_URL="postgresql://trading_agent:${AGENT_PASSWORD}@127.0.0.1:5432/trading_local?sslmode=disable"
export DATABASE_OPERATOR_URL="postgresql://trading_operator:${OPERATOR_PASSWORD}@127.0.0.1:5432/trading_local?sslmode=disable"
export AGENT_SIGNING_SECRET="$(openssl rand -hex 32)"
export OPERATOR_TOKEN="$(openssl rand -hex 32)"
(umask 077 && mkdir -p runtime && printf 'OPERATOR_TOKEN=%s\n' "$OPERATOR_TOKEN" > runtime/observer.env)

ASSETS_FILE=config/assets.json go run ./cmd/api --migrate
CALENDAR_FILE=config/calendar.json FEES_FILE=config/fees.json \
  API_LISTEN=127.0.0.1:18880 EXECUTION_ENABLED=false go run ./cmd/api
```

İkinci terminalde önce `curl -fsS http://127.0.0.1:18880/health` ile API'yi kontrol edin. Ardından paneli açın.

```sh
cd web
npm ci --ignore-scripts
TRADING_OPERATOR_FILE=../runtime/observer.env npm run dev
```

[Gözlem paneli](http://127.0.0.1:5173) yerel örnek cüzdanları gösterir. Örnek veritabanı boş işlem geçmişiyle başlar. Bu kurulum gözlem amaçlıdır ve bir model sağlayıcısı hesabı gerektirmez.

## Kod ve testler

- `cmd/api` cüzdan ve gözlem API'si. [OpenAPI şeması](contracts/openapi.yaml)
- `cmd/worker` piyasa kaynakları ve araştırma işleri. `cmd/runner` model oturumları ve karar işleri.
- `config/` enstrümanlar, cüzdan tanımları, seans takvimi ve simüle ücretler.
- `web/` gözlem paneli. [Panel ve uzak bağlantı seçenekleri](web/README.md)

Go testleri için `go test ./...` çalıştırın. Panelin tip kontrolü ve derlemesi için `web/` dizininde `npm run build` çalıştırın.
