# Malzeme adları ve arama

## Katalog ve kayıtlar

`backend/ingredients/catalog.csv` yerel, UTF-8 kodlu ad kataloğudur.
USDA satırları [SR Legacy](food-data-sources.md) FDC kimliğiyle, demo
satırları slug ile eşleşir. Zeytinyağında iki anahtar aynı malzemeye
işaret eder. Önce FDC kimliği aranır. Birincil anahtarlar CSV'ye girmez.
İngilizce adlar kaynak ve demo adlarından alınmıştır. Türkçe adlar
üretilmiş taslaklardır. Özgün kaynak metni, ürün adı ve besin değerleri korunur.

Her malzeme ve dil için tek `IngredientTranslation` kaydı vardır.
Görünen ad, arama anahtarı, isteğe bağlı açıklama, kaynak, inceleme durumu
ve zaman damgaları ayrı saklanır. Durumlar `pending`, `reviewed` ve
`verified` değerleridir. Otomatik aktarım yalnızca bekleyen `generated`
ve `imported` kayıtları günceller. `manual`, `curated` veya incelenmiş
adları korur. Modelin save işlemi arama anahtarını yeniler.

`IngredientAlias` için malzeme, dil ve normalize edilmiş takma ad birlikte
benzersizdir. Aynı sözcük farklı hazırlama çeşitlerine bağlanabilir.
CSV'deki dil başına takma adlar virgülle ayrılır. İçeri aktarma eklemelidir.
CSV'den bir adı kaldırmak veritabanındaki karşılığını silmez. Kullanımdan
kaldırmak için ilgili takma adın `is_active` alanını kapatın.

## Kurulum ve bakım

README'deki kurulumla önce migration, demo seed ve 600 kayıtlık USDA
aktarımı yapın. PostgreSQL 17 üzerinde `ingredients.0004_localized_search`
pg_trgm uzantısını ve iki GIN indeksini oluşturur. Veritabanı rolü uzantı
oluşturabilmelidir. Testler boş PostgreSQL test veritabanında çalışır.

```powershell
docker compose exec api python manage.py ingredient_translations import --dry-run
docker compose exec api python manage.py ingredient_translations import
docker compose exec api python manage.py ingredient_translations coverage
docker compose exec api python manage.py ingredient_translations missing
docker compose exec api python manage.py ingredient_translations duplicates
docker compose exec api python manage.py ingredient_translations rebuild --dry-run
docker compose exec api python manage.py ingredient_translations rebuild
```

CSV imajda bulunur. Değiştirdikten sonra `docker compose up -d --build --wait`
çalıştırın. Alternatif olarak konteynerde okunabilen bir dosyayı
`import --catalog /path/catalog.csv` ile belirtin. Eşleşmeyen satırlar
`unmatched` sayısına eklenir. Aktarım bir transaction içinde tamamlanır.
`duplicates` güncel normalizasyonu ham adlara uygular. Kurallar değişirse
çakışmaları inceleyip ardından `rebuild` çalıştırın.

## Dil ve yanıt biçimi

JWT ile `/api/v1/ingredients/` altına GET gönderin. `lang` önceliklidir.
Yoksa Accept-Language içindeki desteklenen diller ağırlık sırasıyla
değerlendirilir. `tr-TR` ve `en-US` temel dile indirgenir. Varsayılan
İngilizcedir. İstenen kayıt yoksa İngilizce ad, o da yoksa orijinal ad
gösterilir. `translation_available` istenen dilde kayıt bulunduğunu
belirtir. İnceleme durumunu `<id>/translations/` üzerinden kontrol edin.

Dil belirtilmeyen liste ve detaylarda eski alanlar korunur. Dil seçilince
`display_name`, `display_language`, `translation_available`,
`localized_preparation_state` ve `localized_category` eklenir.
`categories/?lang=tr` sabit slug ile yerel adı birlikte verir.
Kategori ve hazırlama etiketleri `localization.py` içinde tanımlıdır.

## Arama

Ad ve takma ad anahtarları Unicode NFKD, harf küçültme, noktasız ı → i,
birleşen işaretlerin kaldırılması ve ayraçların tek boşluğa indirgenmesiyle
oluşur. Örneğin `TAVUK GÖĞSÜ` ve `tavuk-gogsu` aynı anahtarı verir.
Özgün ad ve slug ayrıca SQL içinde Türkçe karakter ve ayraç dönüşümüyle
aranır. Arama her iki dili kapsar. Dil seçimi sonuç etiketini belirler.

Öncelik sırası tam ad (`exact`), tam takma ad (`alias`), baştan
eşleşme (`prefix`), içerme (`partial`) ve yaklaşık eşleşmedir (`fuzzy`).
Özgün ad ve slug üzerinde ayrı kelimelerle arama da korunur. Dört
karakterden itibaren ad ve takma ad benzerliği için alt sınır 0,33'tür.
Birden fazla kelimede doğrudan eşleşme varsa yaklaşık öneriler eklenmez.
Bu sayede `rice raw` aramasında hazırlama bilgisi göz ardı edilmez.
Eşit sırada önce kısa etiket, ardından etiket ve yerel ID kullanılır.
Aramada bu sıra `ordering` parametresinden önceliklidir.

`autocomplete/?q=dom&lang=tr` en az iki harf veya rakam ister. Varsayılan
10, üst sınır 20 kayıttır. Yanıt dizisinde orijinal ve görünen ad,
dil, kategori slug'ı, hazırlama kodu, yerel etiketler, `has_nutrition`
ve `match_type` bulunur. Yerelleştirilmiş liste aramasında da eşleşme
türü döner. Yaklaşık sonuçlar otomatik seçim veya tercih aktarımı için
kullanılmamalıdır. Arama, tekilleştirme ve sınırlama PostgreSQL'de yapılır.

## Doğrulama ve sınırlar

5.6 güncellemesinde FDC 173904 eklendi. Katalogda her dilde 620 ad ve
toplam 189 etkin takma ad vardır. `rolled oats` ve `kuru yulaf ezmesi`
aramaları bu kaydı bulur. Demo `oats` ayrı bir sonuçtur.

30 Aralık 2026 tarihinde 619 malzemenin tamamında hem Türkçe hem
İngilizce ad bulundu. 1.238 çevirinin tamamı beklemede. 183 etkin
takma ad, 17 kategori ve 10 hazırlama durumu var. Tekrar aktarım
0 ekleme ve 0 güncelleme yaptı. Eksik ad ve mükerrer takma ad bulunmadı.
Kapsam bu yerel seçime aittir. Tam USDA arşivi için ek çeviri gerekir.

Gerçek API'de 16 sorgunun ilk beş sonucu veya varsa daha azı incelendi.
Domates, tavuk göğsü, yoğurt, soğan, pirinç, nohut ve mercimek için
yazım ve dil varyantları denendi. Çiğ ve pişmiş pirinç ayrı kimliklerde
kaldı. Otomatik testte kimlik doğrulama hariç liste iki, otomatik
tamamlama bir sorgu kullandı. Büyük arşiv yük testi yapılmadı.
Özel tür ve kesim adları insan incelemesi gerektirir. [19 demo
kaydının adayları](ingredient-reconciliation.md) yalnızca öneridir.
