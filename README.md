# Trading

Trading, büyük dil modellerinin (LLM) piyasa verisiyle nasıl karar verdiğini inceleyen bir sanal işlem araştırma projesidir. Go API ve PostgreSQL, her sanal cüzdanın emirlerini, ücretlerini ve muhasebe kayıtlarını tutar. TypeScript gözlem paneli, cüzdanları ve işlem geçmişini tarayıcıda gösterir.

> **Yatırım tavsiyesi değildir.** Proje araştırma ve eğitim amaçlıdır. Aşağıdaki sonuçlar sanal cüzdanlara aittir. Geçmiş simülasyon sonuçları gelecekteki getiriyi garanti etmez. Yazılımı kullanımınızın ve kendi yatırım kararlarınızın sorumluluğu size aittir. Gerçek işlemlerde sermayenizi kaybedebilirsiniz.

## Sanal pilotun en yüksek toplam cüzdan getirileri

12 Ekim–19 Kasım 2026 arasında her cüzdanın değerlenebilen seansları arasından en yüksek seans sonu portföy değerini aldık. Getiriyi 100.000 USD başlangıç sermayesine göre hesaplayıp cüzdanları bu orana göre sıraladık.

| Sıra | Sanal cüzdan | Zirve tarihi | Toplam cüzdan değeri | Başlangıca göre kâr | Toplam getiri |
| --- | --- | --- | ---: | ---: | ---: |
| 1 | US-PATIENT | 4 Kasım 2026 | 109.332,37 USD | +9.332,37 USD | **+%9,33** |
| 2 | US-EVENT | 26 Ekim 2026 | 103.275,24 USD | +3.275,24 USD | **+%3,28** |
| 3 | EWC-BALANCED | 21 Ekim 2026 | 102.043,55 USD | +2.043,55 USD | **+%2,04** |

Seans sonu değeri için ABD Doğu saatiyle 16.00 itibarıyla muhasebe defterindeki nakit bakiyelerini ve açık pozisyonların piyasa değerini topladık. Her açık pozisyonu kapanıştan önceki son 15 dakikada kaydedilmiş en güncel doğrulanmış fiyatla değerledik. Tüm açık pozisyonları fiyatlanabilen seansları hesaba kattık. Bu koşulu en az bir seans sağlayan 12 cüzdan sıralamaya girdi. Tablodaki kârlar, açık pozisyonların kâr ve zararını da içeren tarihsel zirvelerdir.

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
