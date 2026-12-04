# Gözlem paneli

Panel cüzdanları, emirleri ve simüle gerçekleşmeleri gösterir. Node.js 22.12+ kullanın. Yerel API'yi başlatmak için [ana README'deki adımları](../README.md#yerel-kurulum) izleyin.

```sh
npm ci --ignore-scripts
TRADING_OPERATOR_FILE=../runtime/observer.env npm run dev
```

Panel [127.0.0.1:5173](http://127.0.0.1:5173) adresinde açılır. Vite, yalnızca `GET /api/observation` isteklerini yerel API'ye (`127.0.0.1:18880`) iletir. `TRADING_OPERATOR_FILE` ayarlanmazsa proxy `~/.config/trading/operator.env` dosyasını okur. `OPERATOR_TOKEN` sunucu tarafında eklenir. Dosyayı repo dışında veya Git tarafından yok sayılan `runtime/` altında ve yalnızca kendi kullanıcınız okuyabilecek şekilde saklayın.

Uzak bir kurulum için `TRADING_OBSERVER_SSH_TARGET` değişkenine kendi `kullanıcı@sunucu` adresinizi verin. Gözlem paneli bu durumda yerel `18883` portundan uzak API'nin `127.0.0.1:18880` adresine SSH tüneli açar. Sunucu anahtarı SSH tarafından doğrulanmış olmalıdır. Panel kapanınca kendi SSH süreci de kapanır.

`npm run build` tip kontrolünü ve üretim derlemesini çalıştırır. `npm run preview` statik derlemeyi önizler. API proxy'si için `npm run dev` kullanın.
