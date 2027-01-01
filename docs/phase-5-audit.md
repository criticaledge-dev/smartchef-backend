# SmartChef Aşama 5.9 — Entegrasyon denetimi

**Merge Ready: YES.** Başlangıç noktası `feature/food-database` dalında `9244bf3`.
Karar, aşağıdaki yerel düzeltmeleri ve regresyon testlerini kapsar.
5.2–5.8 arasındaki katalog, kaynak, tarif, etkileşim, porsiyon, besin,
uyumluluk ve arama kodu denetlendi. Yeni özellik ve şema değişikliği yok.

## Kurulum ve veri bütünlüğü

PostgreSQL 17 ayrı bir Docker ağ alanında, veri dizini tmpfs üzerinde başlatıldı.
API kodu ve USDA arşivi salt okunur bağlandı. Temiz veritabanına tüm migration'lar
uygulandı. Mevcut Compose veritabanında sadece okuma kontrolleri yapıldı.
Yazma gerektiren senaryolar, gerçek HTTP istekleri ve sentetik veri izole ortamda çalıştı.

Boş veritabanında backend dizininden uygulanan sıra aşağıdadır.
USDA arşivi için [veri kaynaklarına](food-data-sources.md) bakın.

```sh
python -m pip check
python manage.py migrate --noinput
python manage.py seed_ingredients
python manage.py import_usda --limit 600
python manage.py import_usda --fdc-id 173904
python manage.py ingredient_translations import
python manage.py seed_recipes
python manage.py review_ingredients
```

Seed ve aktarım dizisinin tekrarı yeni kayıt üretmedi. Birincil anahtara göre
sıralanmış model satırlarının önceki ve sonraki içerik özetleri aynıydı.
Kullanıcı akışlarından sonra tekrarlandığında da sistem ve özel kayıtlar korundu.

| Kontrol | Sonuç |
| --- | --- |
| Malzeme ve katalog | 620 malzeme, 620 Türkçe ve 620 İngilizce ad, 189 alternatif ad |
| USDA | 601 farklı FDC kimliği, 601 kaynak açıklaması eşleşti. 19 yerel kayıtta besin kaydı yok. |
| Sistem tarifleri | 20 aktif tarif, 110 malzeme satırı, 48 adım. Sistemde besin kaydı eksik satır yok. |
| Dönüşümler | İlk 371 ve iki ek satırla 373 benzersiz gıda–birim çifti. 247 FDC kimliği var. |
| Alerjenler | 14 ana grup ve bağımsız buğday seçimi. 620 × 15 = 9.300 bulgu. |
| Kaynaklar | 31 farklı bilimsel referansın HTTPS adresi ve kapsamı kayıtlı. |

373 dönüşümün her birinde porsiyon kimliği, FDC kimliği, miktar ve gram
SR Legacy arşiviyle eşleşti. Adım bağlantılarında tarifler arası yanlış bağ yok.
601 × 24 besin alanını kaynak eşlemesiyle karşılaştırdım. Decimal ve null
değerlerinde fark çıkmadı. 1.522 boş alan korundu. Bunların 601'i ilave şeker.
Hesapta eksik değerlerin toplamı null kalıyor, bilinen kısım ayrı dönüyor.

9.300 bulgu için kimlik kataloğundan sınıflandırma yeniden hesaplandı.
Durum, açıklama, kaynak, bağlantı ve inceleme işareti saklanan değerlerle eşleşti.
182 bulgu içerir, 63 olası, 3.141 bilinmiyor, 5.914 bilinen bileşenlerde
saptanmadı. 81 ürünün bileşimi çözülemedi. Bunlar veri bütünlüğü hatası sayılmadı.
Kaynak ve kural tutarlılığı, üretici formülünün veya çapraz bulaşmanın doğrulandığı
anlamına gelmez. Etiket ve çapraz bulaşma ayrıca kontrol edilmelidir.

## Kullanıcı akışı ve hesaplar

İzole API'nin 8000 portuna JWT ile iki farklı hesap bağlandı. Vegan kullanıcı
ve süt alerjili hepçil kullanıcı kayıt, giriş, profil, beslenme hedefleri, öğün
payları, spor günleri, diyet, malzeme arama, filtreleme, detay, ölçekleme,
besin, uyumluluk, favori, puan, not, pişirme, geçmiş, istatistik ve çıkış
adımlarını tamamladı. Çıkıştan sonra aynı yenileme belirteci 401 döndürdü.

20 tarif × 2 kullanıcı × 2 opsiyonel seçimde 80 hesap karşılaştırıldı.
Varsayılan porsiyon 3'tü. 1 ve 7 porsiyonda kişi başı değerler sabit kaldı.
Bilinen toplamlar 7 katına çıktı (mutlak tolerans 0,000001). Eksik alanlar
null kaldı. GET öncesi ve sonrasında tarif detayları aynıydı.
Ölçekleme tüm satırları içerdiğinden gramlar aynı seçimle, yani
`include_optional=true` ile satır ve toplam düzeyinde karşılaştırıldı.
Üç opsiyonel satır ayrıca konumla seçildi.

Manuel 2.400 kcal ve üç spor gününe 200 kcal ekleme ayarıyla seçilen
spor gününün hedefi 2.600, %40 öğle öğünü 1.040 ve dinlenme günü 2.250 kcal
çıktı. Besin ve uyumluluk karşılaştırmaları eşleşti. Her iki kullanıcının
20 tarifinde porsiyon enerjisi aynı alt ve üst sınırla listede bulundu.
Uyumlu filtre sonucu detaylarla eşleşti. Vegan kullanıcıda 7, süt alerjisi
olan kullanıcıda 10 tarif uyumlu bulundu.

Süt alerjisi, laktoz intoleransı, yasaklı malzeme, kesin ve esnek özel diyetler,
opsiyonel malzemeler ve doğrulanmamış bulgular ayrı sınandı. Uyumlu bir
tarif için bile “bir daha önerme” seçimi öneri uygunluğunu kapattı.
Uyumsuz ve belirsiz sonuçlarda da bu alan false kaldı. Liste için
`compatible_only=true` ile `exclude_do_not_recommend=true` birlikte kullanılabilir.

## Hatalar ve regresyonlar

1. Ölçekleme 50, besin hesabı 60 anlamlı basamak kullanıyordu. Tekrarlayan
   ondalıklarda aynı miktar farklı metinlerle dönüyordu. Ortak hassasiyet
   60 oldu. Testte 100 g girdiyi üç porsiyondan yediye ölçekledim.
2. Ölçekleme bilinmeyen anahtarları sessizce yok sayıyordu. Üç hesaplama
   ucu artık kendi parametre kümesini, tekrarlanan alanları ve çakışan
   dil anahtarlarını ortak doğruluyor. Geçersiz istekler 400 döndürüyor.
3. Muzlu chia tarifindeki uzun ondalık enerji sonucunu kalori filtresine
   vermek 400 üretti. Besin filtreleri en fazla 18 tam ve 60 kesir basamağı
   kabul ediyor. Eşitlik testi yuvarlama yapmadan çalışıyor. Puanlama sınırı değişmedi.

Ayrıca uyumluluk ve öneriye uygunluk ayrımını koruyan “bir daha önerme”
regresyon testi eklendi.

## Güvenlik ve testler

JWT olmadan katalog ve tarif uçları 401 döndürdü. Başkasının özel tarifine,
pasif tarife ve diğer kullanıcının pişirme kaydına erişim 404 verdi.
Sistem tarifine PATCH ve DELETE 403 verdi. Başarısız adım değişikliği tarif
adını değiştirmedi. Aynı anahtar ve gövdeyle eşzamanlı iki pişirme isteği tek
olay oluşturdu. Farklı gövdeyle aynı anahtar 409 verdi. Özel notlar, JWT,
parola ve e-posta adresleri denetim belgesine alınmadı.
Geçersiz UUID, geçersiz ve yinelenen parametreler, hatalı sayfalar, eksik
gram bilgisi, veri aktarımında geri alma ve işlemlerin atomikliği kontrol edildi.

- Django test veritabanında 241 test ve kök dizinde Flask için 1 unittest geçti.
- `pip check`, `manage.py check`, `migrate --check` ve
  `makemigrations --check --dry-run` başarılı. Yeni migration gerekmiyor.

## Performans ve teknik borç

Ana serviste 127.0.0.1:8000 üzerinden ilk istek dışındaki beş isteğin
medyanları sağlık kontrolünde 14,1 ms (200), kimliksiz tarif listesinde
25,9 ms ve malzemelerde 7,3 ms (401) oldu. Mevcut hesaplara yazmamak için
giriş gerektiren ölçümler izole HTTP sunucusunun kendi 8000 portunda yapıldı.
Yerel ölçümler yük altında kapasite garantisi vermez.

| İzole ortam | Süre | SQL |
| --- | ---: | ---: |
| 20 tarif, Türkçe liste | 13,0 ms | 4 |
| 20 tarif, tofu araması | 89,1 ms | 4 |
| 20 tarif, protein alt sınırı, kesin uyum, azalan protein | 54,4 ms | 14 |
| Django regresyonu, tek aday | 44,7 ms | 14 |
| Django regresyonu, 1.001 aday, son sayfa | 447,0 ms | 14 |

İlk üç satır beş sıcak HTTP çağrısının medyanıdır. SQL sayısı aynı istek
için Django sorgu yakalayıcısıyla ayrıca ölçüldü. Son iki satır tek koşudaki
test istemcisi süreleridir. Arama, protein ve uyumluluk birlikte çalıştı.
İzole 1.000 sentetik tarifte üçer satır kullanıldı. İlk ve son sayfadaki
kimlikler eşit protein değerinde UUID sırasını korudu. Aynı 14 sorguyla
ilk sayfa 1.298 ms, son sayfa 548 ms sürdü. Ayrı bir orta sayfa ölçümünde
Python bellek takibinin tepe değeri 10,4 MiB oldu. Bu işlem sunucunun toplam
belleğini ölçmez. Sentetik kayıtlar işlem sonunda geri alındı.

EXPLAIN ANALYZE küçük katalogda aktif ad ve kullanıcı etkileşimi indekslerini,
1.000 ek kayıtta ilk 10 için aktif İngilizce ad indeksini kullandı.
Küçük tabloların bazıları sıralı tarandı. Bu ölçüm her GIN indeksinin
her sorguda seçildiğini göstermiyor. Test edilen yolda N+1 gözlenmedi.

**Açık maliyet:** Besin veya uyumluluk isteyen sorgularda tüm adaylar
sayfalama öncesinde belleğe alınıyor. SQL sayısı sabit kalsa bile satır sayısı,
farklı malzeme sayısı ve eşzamanlı istekler arttıkça bellek ve işlemci maliyeti
artacak. Sentetik tarifler aynı malzemeyi paylaştığından bu ölçüm geniş bir
kataloğun üst sınırı değildir. Büyük katalog öncesinde farklı malzemelerle ve
eşzamanlı isteklerle yeniden ölçülmeli. Şimdilik mevcut hesaplama düzeni korundu.

Denetlenen kapsamda açık birleştirme engeli kalmadı. Bilinmeyen besin ve ürün
bileşimi değerleri korunuyor. Bu karar yalnızca kod ve test hazırlığı içindir.
