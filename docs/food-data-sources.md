# SmartChef malzeme verileri

## Kaynak ve lisans

USDA Agricultural Research Service, [FoodData Central](https://fdc.nal.usda.gov/),
[SR Legacy, Nisan 2018 CSV](https://fdc.nal.usda.gov/download-datasets/).
USDA verileri [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)
ile yayımlar. Bilimsel kaynak kodu `usda-fdc` olarak kayıtlıdır.
Arşiv sürümü 2018-04, FDC kaydının yayın tarihi ve yerel aktarım zamanı
ayrı kavramlardır. Kaynak kimliği, FDC detay bağlantısı, orijinal açıklama,
veri türü, sürüm, lisans ve aktarım zamanı her besin kaydında tutulur.

## Kurulum

PowerShell ile repo kökünde çalıştırın. API anahtarı gerekmez. Arşivi açmayın.
Git, kökteki `data/` klasörünü yok sayar. Bu klasör API imajına kopyalanmaz.

```powershell
New-Item -ItemType Directory -Force data | Out-Null
$file = "FoodData_Central_sr_legacy_food_csv_2018-04.zip"
curl.exe --fail --location "https://fdc.nal.usda.gov/fdc-datasets/$file" --output "data/$file"
Get-Item "data/$file" | Select-Object Length
Get-FileHash "data/$file" -Algorithm SHA256
```

30 Aralık 2026'da indirilen ZIP 6.074.592 bayttı. Yerel SHA-256 özeti
`B80817294B8850530AAEDF2E515C02593B1824F763A0FF356E5C2081643E6FD0`.
Bu değer yerel karşılaştırma içindir. Fark varsa resmi sürümü ve şemayı
yeniden kontrol edin.

README'deki ortam değişkenlerini hazırladıktan sonra aşağıdaki adımları uygulayın.

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py seed_ingredients
function Invoke-SmartChefUsda {
    docker compose run --rm --no-deps -T -v "$($PWD.Path)/data:/data:ro" api python manage.py import_usda @args
}
Invoke-SmartChefUsda --help
Invoke-SmartChefUsda --dry-run --limit 600
Invoke-SmartChefUsda --limit 600 --batch-size 250
Invoke-SmartChefUsda --fdc-id 173904 --dry-run
Invoke-SmartChefUsda --fdc-id 173904
```

Deneme veritabanına yazmaz. Varsayılan seçim 500 kayıttır. Tüm SR Legacy
kayıtları için isteğe bağlı olarak `Invoke-SmartChefUsda --all` kullanın.
`--archive /data/dosya.zip` aynı sürümdeki farklı dosya adını destekler.
Bağlama salt okunurdur ve sadece komut süresince geçerlidir.

## Şema ve birimler

[USDA alan tanımları](https://fdc.nal.usda.gov/docs/Download_Field_Descriptions_Oct2020.pdf)
uyarınca `food.csv` ve `food_nutrient.csv` tabloları `fdc_id` ile bağlanır.
`food_nutrient.nutrient_id`, `nutrient.id` ile eşleşir. Miktar 100 g
başına verilir. Birim `nutrient.unit_name` alanından okunur. SR Legacy ve
Foundation Foods ayrı tür tablolarına sahiptir. Okuyucu şimdilik yalnızca
`sr_legacy_food` kabul eder. Foundation için kendi sürümü ve analiz
kurallarını doğrulayan bir okuyucu gerekir. Branded Foods kullanılmadı.

### FDC nutrient ID eşleştirmesi

- kcal için 1008 enerji, yoksa 2048 Atwater spesifik, o da yoksa 2047
  Atwater genel kullanılır. Bunlar toplanmaz. 1062 kJ kullanılmaz.
- Gram cinsinden 1003 protein, 1005 farkla karbonhidrat, 1004 toplam yağ,
  1079 toplam diyet lifi, 2000 toplam şeker, 1235 ilave şeker,
  1258 doymuş yağ asitleri ve 1051 su alınır.
- Miligram cinsinden 1093 sodyum, 1092 potasyum, 1087 kalsiyum, 1089 demir,
  1090 magnezyum, 1091 fosfor, 1095 çinko, 1162 C vitamini, 1109 E vitamini
  (alfa tokoferol), 1175 B6 ve 1253 kolesterol alınır.
- Mikrogram cinsinden 1106 A vitamini (RAE), 1114 D vitamini (D2 + D3),
  1178 B12 ve 1177 toplam folat alınır. IU ve DFE alanları kullanılmaz.

1 g = 1000 mg = 1.000.000 µg. Alan sonundaki `_ug` mikrogramdır.
Veritabanı altı ondalık basamak saklar. Desteklenmeyen hassasiyet,
uyumsuz birim, negatif veya sonlu olmayan miktar ve tekrarlı eşleme hata
verir. Eksik değerler `null` kalır. Sıfır yalnızca kaynakta ölçü olarak
varsa veya bilinen bir değerin miktarı sıfırsa döner. 1063 NLEA toplam
şekeri 2000 ile birleştirilmez. İlave veya serbest şeker tahmin edilmez.

`ingredients.nutrients.calculate_ingredient_nutrition(ingredient, quantity_grams)`
her değeri Decimal ile 100 g başına miktar × gram / 100 olarak hesaplar.
Kemik, kabuk, pişirme kaybı, porsiyon ve hacim dönüşümü uygulanmaz.

## Seçim, güncelleme ve sınırlar

İlk sırada elle seçilen temel gıda kimlikleri, ardından kategori başına
dönüşümlü seçim vardır. Sık kullanılan türler ve sade hazırlamalar
önceliklidir. Kategoriler USDA grubundan, hazırlama durumu İngilizce
açıklamadan atanır. Birden çok işlem varsa yalnızca bir durum gösterilir.
Tam tanım için kaynak açıklamasını okuyun.

Demo kaydında yalnızca `olive-oil` genel zeytinyağıyla (171413) eşleştirildi.
Elma, muz, brokoli, havuç, sarımsak, soğan, ıspanak, domates, yumurta,
tavuk göğsü, nohut, beyaz ve esmer pirinç, yulaf, süt, yer fıstığı, kırmızı
mercimek, somon ve tofu için çeşit, işleme veya hazırlama durumu eksik.
Bu 19 kimlik korunur ve eşdeğerlik varsayılmaz. Kullanıcının bir demo
tercihi tüm USDA çeşitlerine otomatik olarak yayılmaz. Bu katalog
alerjen güvenliği değerlendirmesi yapmaz.

Aynı seçimi yeniden çalıştırırken kaynak adı ve FDC ID ile mevcut besin
kaydı bulunur. Değişmiş besin ve kaynak alanları güncellenir. Değişmeyen
kayıtların aktarım tarihi korunur. Yerel ad, slug, kategori, aktiflik ve
tercihler değiştirilmez. Daha küçük limit eski kayıtları silmez. Tüm ZIP
doğrulandıktan sonra yazma grupları tek transaction içinde çalışır. Hata
durumunda tamamı geri alınır. Yeni bir sürüm için önce sürüm sabitini,
ID ve birimleri, kategori kurallarını ve çevrimdışı testleri inceleyin.
Ardından deneme ve gerçek aktarımı aynı seçimle tekrarlayın.

## İlk doğrulama

Aşama 5.6'da ilk 600 seçiminin sırası korundu. Ayrı FDC seçimiyle
173904 eklendi. [Kapsam raporunda](nutrition-coverage.md) 601 besin kaydı
ve ilave şekerin eksik kalma nedeni yer alır.

7.793 kaynak gıdadan 600'ü seçildi. Bunlardan biri mevcut kayda bağlandı.
17 kategoride toplam 619 yerel malzeme oluştu. Tekrar aktarım 600 kaydı
değişmeden bıraktı. Kaynakla karşılaştırılan 14.400 alanın 1.521'i boştu.
Çiğ pirinç 168877 için 365, pişmiş pirinç 168878 için 130, çiğ domates
170457 için 18 ve zeytinyağı 171413 için 884 kcal/100 g doğrulandı.
