# SmartChef architecture

The working Flask and SQLite demo is preserved on `prototype` at 4e33cfe. Keep the root demo runnable during migration. Its example nutrition data and single local profile are for demonstration only.

## Local architecture

- The Django REST Framework API serves JSON under /api/v1/ on host loopback port 8000. A future Flutter client can use 10.0.2.2 from the Android emulator.
- PostgreSQL 17 is private to Compose. The API image copies backend sources at build time. Rebuild after changes. Run migrations and seed_ingredients as described in the README.
- accounts handles JWT rotation and blacklisting. Personal requests use the authenticated account. profiles owns physical goals, weight history, dietary choices, kitchen preferences and meal times. ingredients provides a read-only catalog.
- nutrition computes energy, targets, macros, training weeks and meal shares. Profile, dietary and settings writes capture changed calculation inputs in the same transaction. Account locks serialize snapshot creation. GET requests compute current plans without persisting them.
- Water entries use per-account request keys and dated goals. Daily aggregation uses Django local dates. Nutrient references use planned energy. Intake stays unknown until a provider supplies measured totals.
- recipes serves system recipes and private, owner-scoped recipes. Inventory, food logs and ranking remain future work.
- Keep recommendation and nutrition calculations in Django services. Apply exclusions before ranking. Distinguish logged intake from planned totals and show any remaining energy gap.
- Later, a separate Flask service can run image recognition and assistant inference locally. Let users confirm detected ingredients before inventory changes. Core meal planning must work when inference is offline.

## Ingredient catalog

Dietary choices still point to the original Ingredient primary key. Each food
can have one category and one optional nutrition record with an external
source identity. Preparation variants have distinct keys. The offline importer
reads a local archive and writes PostgreSQL in one transaction. The API
requires neither network access nor the archive at runtime. Translations,
aliases and recipe lines share the same local key.
See [data sources](food-data-sources.md).

## Recipes

Recipe UUIDs identify menu selections. The system seed derives stable UUIDs
from recipe keys and resolves USDA references against the local catalog.
User recipes require an owner. Only the owner can edit or deactivate them.
The database enforces mutually exclusive system and user ownership.

RecipeIngredient points to one specific preparation variant. Grams refer
to the entire line for the default yield. Unknown conversions stay null.
RecipeStep links to lines in the same recipe by validated position, allowing
one ingredient to appear in multiple groups. Nested writes lock the parent
on update and commit together. Reads prefetch equipment and detail collections.
Cuisine and equipment reuse profile catalogs. Meal types, categories and tags
are PostgreSQL arrays. Bilingual text is stored on recipes and steps.

The examples use [FoodSafety.gov cooking temperatures](https://www.foodsafety.gov/food-safety-charts/safe-minimum-internal-temperatures)
for chicken and egg dishes. Oven settings are separate from internal temperatures.

## Verification

[Phase 5 integration audit](phase-5-audit.md) records the clean installation,
API checks and query measurements. Scaling and nutrition share a local Decimal
precision of 60 significant digits. Compare the same lines, units and servings.
Scaling includes every line while nutrition and compatibility omit optional
lines unless explicitly selected.

### Recipe nutrition

The JWT view reuses the scale endpoint's account scope and input validation.
The recipe, selected food variants, nutrient records and translations load
in three queries. One profile lookup checks availability for personalization.
The composition service uses the original line and the Decimal conversion
service before applying the ingredient calculator. It accumulates each
nutrient at base yield and divides once for the requested representation.
Only included positions contribute to coverage and mass.

The comparison layer resolves the selected weekday through the existing
weekly plan, meal allocation and nutrient reference services. It reads the
authenticated account on each request. The endpoint performs no intake,
water, cooking event or calculation snapshot writes. Missing plan inputs
produce warnings alongside the recipe composition.

Migration 0004 scopes the large egg unit to two original system lines by
recipe UUID, position, quantity, source and FDC identity. Milk uses the
specific SR Legacy fluid ounce weight and the NIST volume factor at read
time. Both conversions expose portion IDs. Retrying the seed preserves
existing recipes. See [measurement evidence](scientific-references.md#süt-ve-yumurta-için-kaynak-kontrolü).

### Serving calculations

The authenticated scale view checks recipe visibility and fetches lines,
food records, translations and steps in four queries. Profile fallback
adds one query. The read-only service in `recipes/scaling.py` accepts
the recipe, requested servings, optional profile default, language and
measurement system. Each call starts with the stored quantities. Only the
display layer rounds. Time and temperature are copied from the recipe.
The engine has no consumption or history writes. The sums include optional
ingredients and represent input mass before cooking. Use the original
decimal amounts and serving ratio for downstream calculations.

### Recipe interactions

RecipeInteraction stores one row per account and recipe. Favorites, personal
stars, private notes and recommendation choices have independent lifecycles.
The never value is a hard exclusion for future ranking. API writes lock the
visible active recipe in a transaction to serialize edits and deactivation.
List and detail queries use correlated subqueries for ratings and personal
cooking counts. The query budget stays constant as page size grows.

CookingEvent stores a bilingual snapshot and the owner's event details.
Account locks serialize keyed creates. A unique account/key constraint and
the original request fingerprint allow safe retries across recipe IDs.
Only the owner can read or edit events after recipe deactivation. Statistics
use local midnight for inclusive calendar windows. Intake and calorie records
have their own write paths.

The demo uses port 5003. The API exposes GET /health/ with HTTP 200 for a successful PostgreSQL probe and 503 on connection failure. See the [Phase 4 audit](phase-4-audit.md) for test coverage and limitations.

Cloud hosting is deferred. Local development requires no cloud account.

## Tarif uyumluluğu

`profiles.Allergy` içinde 14 grup ve ayrı buğday seçimi bulunur. Yeni bireysel kodun
bulgusu yoksa API unknown döndürür. `ingredients/identity_review.csv` kaynak kimliği
ve tam ürün adıyla eşleşir. Demo kayıtlarında yerel slug ve ad kullanılır.
`review_ingredients` tek işlemde FoodAssessment ve malzeme/alerjen başına benzersiz
AllergenFinding oluşturur. Yeni kimlikleri benzer adlarla eşleştirmez.
USDA kaydı ürün adının kaynağıdır. Besin miktarları alerjen kanıtı olarak kullanılmaz.

`recipes.compatibility.evaluate` mevcut DietaryPreferences, tarif etkileşimleri ve
besin motorunu okur. HTTP katmanı önce aktif sistem tarifleri ve sahibinin aktif
tarifleriyle sınırlar. İlişkiler toplu yüklenir. Besin ve uyumluluk aynı satırları kullanır.
Tercih eksikliği, tanımlanamayan içerik veya kesin bir kısıt için eksik kanıt
uncertain üretir. Kesin ihlal önceliklidir. Yalnızca compatible sonuçlar ve
kullanıcının öneriye kapatmadığı tarifler aday olabilir. Favoriler, sevilmeyenler,
mutfaklar ve preferred seçimleri kesin kararı değiştirmez. Flexitarian et tüketimini
esnek sinyal olarak bildirir. Helal ve koşer için sertifika doğrulanamazsa kesin
uyum verilmez. Sonuç kullanıcılar arasında önbelleğe alınmamalıdır.

620 kaydın 539'unda kimlik değerlendirmesi tamamlandı. 81 kayıt incelenemeyen
bileşime sahip. Toplam 111 kaydın kökeni belirsiz. 9.300 bulgunun 182'si contains,
63'ü may_contain, 3.141'i unknown ve 5.914'ü not_detected_in_known_ingredients.
Son durum yalnızca bilinen bileşenlerle sınırlıdır. Üretici analizi anlamına gelmez.

## Tarif arama ve filtreleme

RecipeList hem liste hem kişisel liste için visible(user) ile başlar. filters/ seçenekleri de
aynı görünür tariflerden kategori ve etiket çıkarır. PostgreSQL sorgusu süre, tarihçe,
ekipman ve kimlik koşullarını sayfalama öncesinde uygular. Malzeme koşulları EXISTS ile
sınanır. Aynı tarife birden fazla satır eşleşmesi sonuçları çoğaltmaz. TR/EN adlar
normalize edilir. Tam başlık, başlık parçası, malzeme, üst veri, açıklama ve trigram
benzerliği sırasıyla değerlendirilir. Alias ve çeviriler ingredients.search.ranked üzerinden
mevcut pg_trgm indekslerini kullanır. Tarif başlıklarında benzerlik SQL ile hesaplanır.
Etiket, kategori ve öğün için GIN, aktif ad ve UUID için kısmi B-tree indeksleri kullanılır.

Besin ve uyumluluk filtreleri için adayların satırları ve paylaşılan malzeme kayıtları
toplu getirilir. Besin motorunun tek istekte ürettiği porsiyon hesabı evaluate ile paylaşılır.
SearchPolicy aynı istekte profil verisini bir kez alır. İstek parametreleri profilin kesin
kısıtlarını kaldıramaz. Normal liste varsayılan olarak uyumluluk değerlendirmesi yapmaz.
Kullanıcıya özel etkileşim ve pişirme geçmişi görünürlük sorgusundaki kullanıcıya bağlıdır.
Sayfa seçimi bütün adaylar değerlendirildikten sonra yapılır. SQL ile tamamlanabilen
sorgularda veritabanı sayfalaması korunur. Türetilmiş değerler kalıcı olarak saklanmaz.
Hesaplama yoğun isteklerde süre ve bellek aday tarif ve satır sayısıyla artar.

Ölçüm için Django test veritabanında recipes.test_discovery çalıştırılır.
1.001 adaylı senaryoda 1.000 sentetik tarifin her birinde üç satır vardır.
Arama, porsiyon protein alt sınırı, profil kontrolü ve azalan protein sıralamasıyla
son sayfa istenir. Sorgu sayısı tek tarifli başlangıç ölçümüyle karşılaştırılır.
Üretim kataloğuna sentetik tarif eklenmez.

## Kişisel mutfak envanteri (6.1)

`inventory.InventoryItem` bir kullanıcının tek saklama kaydıdır. UUID parti kimliği
olarak da kullanılabilir. Kullanıcı, malzeme ve konum üçlüsü benzersiz değildir.
Böylece farklı paketler veya ileride ayrı son kullanma tarihleri aynı katalog
satırına işaret edebilir. `Ingredient` ilişkisi PROTECT, kullanıcı ilişkisi CASCADE
kullanır. Profil ve mutfak tercihlerinin varlığı giriş için ön koşul değildir.
Kimlik JWT'den alınır. Ayrıntı, kilitleme, liste, özet ve tekrar okuması kullanıcı
ile sınırlandırılır. Silme yalnızca kullanıcının kendi satırına uygulanır.

Miktar Decimal(14,6) veya null olabilir. Sıfır bilinen miktardır. Veritabanı
kısıtları konum, kaynak, birim ve miktar ilişkisini de doğrular. Birim seçenekleri
RecipeIngredient.Unit ile ortaktır. Büyük yumurta için mevcut FDC kimlik koşulu
korunur. Ölçü girilmesi gram dönüşümünün mevcut olduğunu göstermez. Uygulama
miktarları toplamaz veya otomatik dönüştürmez. Bu aşamada kullanıcı yalnızca
manuel kayıt ekleyebilir. Görsel, alışveriş listesi ve barkod kaynakları gelecekteki
işlemler için ayrılmıştır.

Liste, mevcut katalog aramasını ve çeviri tablolarını kullanır. Ad sıralaması
yerelleştirilmiş ada, eşitlikler UUID'ye göre yapılır. Malzeme ve kategori
bilgileri sayfa için topluca getirilir. Tarih, malzeme ve konum indekslerinin
ilk alanı kullanıcıdır. Özet tek toplama sorgusunda sıfır sayılı konumları da döndürür.

POST, PATCH, DELETE ve bulk işlemleri transaction içinde çalışır. PATCH,
mevcut satırı kilitledikten sonra kısmi girdiyi doğrular. Böylece farklı alanlara
yapılan eşzamanlı düzenlemeler korunur. Aynı alanda son başarılı yazım geçerlidir.
Toplu işlem önce sahibi kilitler. Malzeme kimlikleri tutarlı sırada kilitlenir.
BulkReceipt tablosunda kullanıcı ve anahtar birlikte benzersizdir. Doğrulanmış
satırların SHA-256 özeti ve sıralı UUID dizisi aynı işlemde saklanır.
Geçersiz veya başarısız istek anahtar tüketmez. Anahtarlar kullanıcı silinene
kadar korunur. Tekrarlar yeni satır oluşturmaz ve düzenlenmiş kayıtları geri
almaz. Silinmiş bir kaydı yeniden oluşturmamak için bu durumda 409 döner.
Geçmiş işlemlerin kişisel notları makbuza kopyalanmaz. Tekli POST ayrı bir
parti ekler. Toplu işlemdeki tekrar koruması tekli POST için uygulanmaz.

## Aşama 6.2 — Parti bakiyesi ve stok geçmişi

`inventory.stock` tekil ve toplu eklemelerde, kısmi güncellemede, silmede ve
hareket yazımında ortak işlem katmanıdır. Canlı bakiye InventoryItem üzerindedir.
StockMovement kullanıcıya, katalog malzemesine ve yaşadığı sürece partiye bağlıdır.
UUID, malzeme adı, konum, işlem girdisi ile önceki ve sonraki miktar, birim ve
ölçü standardı satırda saklanır. Konum veya not değişikliği tek başına geçmişi
artırmaz. Katalog malzemesi değiştirilirse eski malzemenin kaldırılması ve
yenisinin açılışı aynı işlemde yazılır. Yeni bir parti için bağımsız UUID ile
POST kullanılır. Kaynak alanları ileride pişirme ve alışveriş listesi için
ayrılmıştır. Mevcut API kaynağı sunucuda elle giriş olarak sabitler.

`0002_stock_history` mevcut satırları 500'lü gruplarla okur. Açılış miktarı
o anki miktardır. Önceki miktar null, zaman geçiş anıdır. Bilinmeyen miktarları,
belirsiz mutfak standartlarını veya geçmiş satın almaları varsaymaz.
PostgreSQL ertelenmiş kısıt tetikleyicisi geçmişi korur. Parti silinince
sadece canlı yabancı anahtar null olur. UUID ve diğer alanlar sabit kalır.
Kullanıcı hesabı silindiğinde kişisel verilerin silinmesine izin verilir.
Düzeltme yeni bir kayıtla yapılır. Zaman çizelgesi işlem zamanına, eşitlikte
kayıt zamanı ve UUID'ye göre sıralanır. Muhasebe sırası yazım sırasıdır.

Miktar işleminde `transaction.atomic` ve sahibine göre filtrelenmiş
`SELECT ... FOR UPDATE OF self` kullanılır. Kilit alındıktan sonra bakiye okunur.
Hareket veya makbuz yazılamazsa bakiye de geri alınır. Anahtarlı yazılarda
önce sahip kilidi alınır. BulkReceipt üzerindeki kullanıcı ve anahtar
benzersizliği tüm stok yazılarında ortaktır. Tekil istek parmak izi yöntem,
yol ve sıralı JSON içeriğinden hesaplanır. İlk yanıt aynı kullanıcının
tekrarı için saklanır. Bulk, eski anahtarlar için mevcut ID dizisini kullanır.
Yeni bulk makbuzu miktar alanlarını da saklar. Tekrarlar tekrar stok yazmaz.
Makbuzlar sahip silindiğinde temizlenir. Kişisel yanıt verisi içerebildiklerinden
ham makbuzlar uygulama günlüklerine yazılmamalıdır.

`inventory.conversion` tarif ölçekleme servisinin kütle ve hacim tablolarını,
gıda kimliği, sürüm ve porsiyon doğrulamasını kullanır. Birim başına gram
dönüşümü tarifteki kullanıcıya özel bir ölçümden devralınmaz. Kaynak, FDC,
porsiyon ve varsa yaklaşık değer işareti işlemle saklanır. Ara hesaplama
60 anlamlı basamakla, tek kayıt en fazla altı kesir basamağıyla yapılır.
ROUND_HALF_UP gerektiğinde yuvarlama öncesi değer ve kural kaydedilir. Eksi
bakiye yuvarlamadan önce reddedilir. Pozitif miktarın sıfıra yuvarlanması
ve temsil sınırı aşımı 400 döndürür.

StockThreshold için kullanıcı ve malzeme çifti benzersizdir. Miktarlar,
konumdan bağımsız biçimde önce eşik biriminde, eşik yoksa kütle için gram,
hacim için ml veya ortak sayım biriminde karşılaştırılır. Toplamı hesaplanamayan
gruplar ayrı gösterilir. Eşitlik yeterli kabul edilir. Düşük stok listesi
bilinmeyenleri içermez. Normal özet sayfadaki malzemelerin partilerini ve
eşikleri toplu okur. Düşük stokta durum filtresi sayfalamadan önce çalıştığı
için kullanıcıya ait tüm adayları değerlendirme maliyeti vardır.
Envanter testleri sorgu sayısını, hesap izolasyonunu, iki iş parçacığıyla
eşzamanlı eksiltme ve tekrarları, veritabanı seviyesinde geçmiş korumasını,
açılış migration'ını ve işlem geri almayı denetler.

## Aşama 6.3 — Parti tarihleri ve hatırlatma yaşam döngüsü

Parti modeli etiketteki takvim gününü DateField ile saklar. Saat ve UTC kaydırması
etiketteki günü değiştirmez. Tarih türü ve tarih kaynağı ayrı seçimlerdir. Mevcut
partilerde üç tarih de null, tür ve kaynak bilinmiyor olarak kalır. Gelecekte
etiket okuma süreci, kullanıcı onayından sonra aynı alanları doldurabilir. Bu
aşamada OCR, raf ömrü tahmini veya harici gönderim yoktur.

UserProfile profil oluşturulduktan sonra mevcuttur. Envanter ise hesap açıldığı
andan itibaren kullanılabilir. Bu nedenle ReminderPreference doğrudan hesaba
bağlıdır. IANA saat dilimi seçilirse bu alanda saklanır. Aksi halde etkin Django
saat dilimi kullanılır. Kullanıcıya ait ayar olmaması GET sırasında yazma üretmez.
Takvim günü istek başına bir kez belirlenir. Komut tek bir UTC anını her kullanıcı
için ayrı yerel güne çevirir. Kalan gün, iki takvim tarihi arasındaki işaretli farktır.
Saat değişiminde 23 veya 25 saat süren günler için 24 saatlik bölüm kullanılmaz.

`inventory.expiration` ortak değerlendirmeyi, aktif parti koşulunu, özet
filtrelerini ve tarih sırasını tanımlar. Durum saklanmaz. Eşik yedi gündür.
Bildirim günleri bağımsızdır. Liste ve özet miktarı sıfır olanları ve pasif
malzemeleri dışında tutar. Bilinmeyen miktar sıfıra eşitlenmez. En yakın tarih
önce gelir. Eşitlikte STT, ardından UUID önceliklidir. Mobil istemci parti adı,
kimliği, üretici notu ve konumu birlikte gösterebilir. Tarihleri farklı partiler
asla tek bir malzeme tarihi altında birleştirilmez.

`recommendation_candidates(user, today, days=7)` tarih penceresinde yalnızca
bilinen türde, etiketten girilmiş, pozitif miktarlı aktif partileri verir.
`eligible_for_auto_recommendation` tek partinin tarih ve miktar elemesidir.
Bu alan stok tahsisi veya tüketim izni değildir. Gelecekte tarif, alerji, diyet,
önerme yasağı ve diğer kısıtlar ayrıca değerlendirilmelidir. Geçmiş STT, geçmiş
TETT, belirsiz tür veya kaynak, miktarı veya tarihi bilinmeyen kayıtlar
otomatik aday olamaz. Sonuçlar [etiket kaynaklarına](scientific-references.md#etiket-tarihleri)
bağlıdır. SKT bilgisi hiçbir aşamada kendiliğinden israf hareketine dönüşmez.

### Tekrarlanabilir üretim ve geçersiz kılma

- `generate_expiration_reminders` yönetim komutu aday hesapları akış halinde okur.
  Her hesap kendi atomik işlemini kullanır. Kayıt sırası sahip, UUID sıralı
  partiler ve hatırlatmalar şeklindedir. Aynı sahibin ayar değişikliği ile paralel
  üretim işlemleri sahip kilidi ile sıralanır. Stok hareketleri aynı parti
  kilidini kullanır. Veritabanında parti, malzeme, etiket tarihi, tür, kaynak
  ve gün eşiği birlikte benzersizdir. Bildirim türü ile gün eşiği birbiriyle
  uyumlu olmalıdır. Geçmiş tarih için tek bir −1 işareti kullanılır.
- Bekleyen hatırlatmalar tarih, ürün, tür, kaynak değiştiğinde ya da miktar
  sıfırlandığında stok işlemiyle birlikte geçersiz olur. Parti silinirse bağlı
  hatırlatmalar silinir. StockMovement geçmişi 6.2 kurallarını izler.
  Not veya konum değişirse hatırlatma partinin güncel verisini gösterir.
  Kullanıcı tercihlerini değiştirince geçersiz bekleyen satırlar kaldırılır.
  Yeni eşiklere ilişkin satırları sonraki komut oluşturur. Geri alma parti,
  hareket ve bekleyen bildirim durumunu birlikte korur.
- GET komut çalıştırmaz. Gelen kutusu güncel parti ile sahiplik, malzeme, tarih,
  tür, kaynak ve etkinliği karşılaştırır. Okunmuş uyarılar güncel kayda
  bağlı kaldığı sürece tarihsel olarak listelenebilir. Önceki aşamalardan
  kalan uyarılar okunmamış sayısına katılmaz. Okunma değişikliği sahip filtresi
  ve satır kilidiyle uygulanır. Okunmuş satır tekrar okundu işaretlenirse
  ilk okuma zamanı korunur.
- Tarih özeti filtreli SQL sayımları ve tek okunmamış sayımı kullanır. Konum ve
  malzeme adı için toplu ilişkiler kullanılır. Kullanıcıya özgü tarihler,
  okuma işaretleri veya kişisel tercih sonuçları global olarak önbelleğe alınmaz.
  Testler tek ve 21 partide aynı sorgu sayısını, iki paralel üreticinin tek
  bildirimi, stok yazımında geri almayı ve farklı yerel günleri karşılaştırır.

## Faz 6.4 — Tarif ve parti eşleştirmesi

`recipes/availability_views.py` kullanıcının erişebildiği tarifleri keşif sorgusundan
alır. Malzeme, çeviri, besin, alerjen ve ekipman ilişkilerini toplu yükler.
Profil, mutfak, yerel gün ve kullanıcıya ait aktif partiler istek kapsamında okunur.
`inventory/availability.py` yalnız malzeme kimliğini kullanır. Besin, uyumluluk
ve miktar hesapları aynı tarif satırlarını kullanır. Tekrarlanan kimlikler önce
birleştirilir. İhtiyaçlar doğrulanmış stok dönüşümleriyle ortak birime getirilir.
Tarif satırındaki özel gram değeri başka bir partiye uygulanmaz.

- N benzersiz seçili kimlik, S kesin yeterli kimlik, P stokta görülen kimlik
  sayısıdır. Karşılama yüzdesi 100 × S / N, bulunma yüzdesi 100 × P / N'dir.
  Miktarı bilinmeyen parti yalnız bulunma hesabına katılır.
- Bilinen toplam × temel porsiyon ≥ temel ihtiyaç × istenen porsiyon ise miktar
  yeterlidir. Aksi halde bilinmeyen miktar veya uyumsuz birim kesin açığı belirsiz
  bırakır. Decimal sonuçları API'de metin olarak taşınır.
- Her kimlik için tam porsiyon alt sınırı floor(bilinen toplam × temel porsiyon /
  temel ihtiyaç) ile hesaplanır. Tarif en küçük sonuçla ve 20 ile sınırlanır.
  Fiziksel stok ve tarih denetiminden geçen stok için hesap ayrıdır.
- Tarih servisi yerel günde parti uygunluğunu belirler. Kullanım sırası etiket
  tarihi, eklenme zamanı ve UUID'dir. Süresi geçmiş, tarihi bilinmeyen veya
  tahmini partiler otomatik plana girmez. Plan rezervasyon yapmaz.
- Otomatik öneri için uygun partiler tüm ihtiyacı karşılamalı, uyumluluk
  denetimi olumlu olmalı, kullanıcı tarifi engellememiş olmalı ve ekipman ile
  süre kontrolleri geçmelidir. Kişisel sonuçlar ortak önbellekte tutulmaz.
- Filtreleme ve sıralama sayfalamadan önce uygulanır. Eşitlikte UUID sırası
  korunur. SQL sayısı sabit kalsa da adayların ve parti ayrıntılarının bellekte
  değerlendirilmesi katalog büyüdükçe süre ve bellek maliyeti yaratır.
  Testler izole Django veritabanında 1 ve 1.000 tarifi karşılaştırır.

## Faz 6.5 — Alışveriş listesi ve stok aktarımı

`shopping` kullanıcıya ait listeyi, kalemleri, satın alınan miktarın aktarımlarını
ve yinelenen isteklere verilen yanıtları saklar. Tarif ve eşik seçimleri, bugün
stokla tamamen karşılanan malzemelerin de yarın yeniden hesaplanmasını sağlar.
Kalemin tariflerle çoktan çoğa ilişkisi ve eşik bağlantısı vardır. Hesaplama
anındaki tarif kimlikleri, satırlar, miktarlar ve porsiyonlar ayrıca saklanır.

### İhtiyaç hesabı

1. Görünür ve aktif tariflerin satırlarını toplu yükle. Tarif başına istekteki
   porsiyonu, yoksa profili ve ardından tarif varsayılanını kullan. Opsiyonel
   satırları besin ve uyumluluk değerlendirmesiyle aynı seçimden al.
2. Seçilen satırları malzeme kimliği ve doğrulanmış ortak birime göre grupla.
   Kütleyi gram, hacmi mililitre cinsinden göster. Malzemeye özel dönüşüm
   kanıtı yoksa farklı boyutları ayrı tut. Benzer adlar eşleşme nedeni değildir.
3. Kullanıcının yerel gününde envanter ve tarih servisinin otomatik öneriye
   uygun bulduğu aktif partileri bir kez say. Süresi geçmiş, elle tahmin edilmiş
   veya kontrol bekleyen tarihleri ayrı göster. Belirsiz ölçü açığı değiştirebiliyorsa
   kesin miktar üretme. Bilinen yeterli stok varsa ek alım gerekmez.
4. R tarif toplamı, M minimum eşik, S tarih kontrolünden geçen stok olsun.
   Alınacak miktar `max(0, max(R, M) − S)` olur. Eşik aynı anda sağlanacak
   ikinci hedeftir. Pişirme sonrasına ayrılmış bir rezerv oluşturmaz.
   Toplamı Decimal ile hesapla, yalnız son açığı altı ondalığa yukarı yuvarla.
5. Önizleme kalem üretmez. Onayda kaynak seçimini ve kalemleri aynı işlemde
   güncelle. Tarif kimliğinde tekrar aynı seçimi değiştirir. Manuel satırlar
   bağımsızdır. Notu veya satın alma bilgisi olan eski kalemler korunur.
   Yenilemede aktarılan tutar tarihsel satın alma hedefine geri eklenir.
   Böylece hem mevcut partide hem de bekleyen satın almada ikinci kez düşülmez.
   Aktarılmış ama tarih incelemesi bekleyen partiler otomatik stoktan düşülmez.

### İşlem sınırları

Her yazma işlemi sahiplik denetiminden geçer. Liste satırı, aynı listedeki
işlemleri sıraya koyar. Anahtarlı istekte önce kullanıcı kilitlenir. İstek özeti
yöntemi, yolu ve gövdeyi kapsar. Kullanıcı ve anahtar çifti benzersizdir.
Aynı isteğin tekrarı saklanan yanıtı döndürür. Yeni bir anahtarla yapılan
istekte güncel aktarılabilir bakiye yeniden kontrol edilir.

Aktarım sırasında kalemler kilitlenir. Bir istekte aynı ürün birden fazla partiye
ayrılabilir. Her satırdan sonra kalem biriminde kalan bakiye azalır. Kesin olarak
temsil edilemeyen dönüşümler ve bakiye aşımı reddedilir. Envanter servisi yeni
partileri ve alış hareketlerini `shopping_list` kaynağıyla oluşturur.
`Transfer` özgün kalem birimindeki tutarı hareketle ilişkilendirir. Herhangi bir
hata parti, hareket, bakiye, aktarım ve tekrar kaydını birlikte geri alır.

Silme, listeyi veya kalemi normal sorgulardan gizler. Satın alma bilgileri ve
stok hareketleri korunur. Kategori ve çeviriler toplu alınır. İsim sıralaması
yerelleştirilmiş adları bellekte sıralar. Kategori grupları sayfa kapsamındadır.
Eşzamanlılık testleri ayrı PostgreSQL bağlantılarıyla aynı anahtarın tekrarını,
farklı anahtarların aynı bakiyeyi kullanmasını ve satın alma ile aktarımın
çakışmasını denetler.

## Faz 6.6 — Pişirme kaydı ve stok hareketleri

**Önizleme.** `recipes/cooking_plan.py` tarifi ve kanıtlarını toplu okur.
Porsiyon ve opsiyonel satır seçimi için ölçekleme, miktar birleştirme için
availability, uyarılar için compatibility servisini kullanır. İstekteki gerçek
miktar yalnız bu stok işlemi içindir. Tarif ve yiyecek tüketim kayıtları değişmez.

Her malzeme kimliği için tek ihtiyaç ve parti kümesi vardır. Kullanıcının yerel
günü ve Faz 6.3 tarih kuralları uygulanır. Önce etiketteki tarihi yakın olan,
sonra ekleme zamanı, ardından UUID sırası izlenir. Kullanıcı seçimi uygun olan
partileri daraltabilir. İnceleme gerektiren bir partiyi uygun hale getiremez.
Kalan ihtiyaç, partinin ölçüsüne kanıtlı stok servisiyle çevrilir. Kısmi düşüm
partinin altı ondalık hassasiyetine aşağı yuvarlanır. Kalan açık görünür tutulur.
Farklı standartlarda çevrim kanıtı ve gerçek parti birimi geçmişe yazılır.

**Onay.** Önizlemenin imzalı özeti kullanıcıyı, tarifi, varsa pişirme olayını,
girdileri, tarihi, stok sürümlerini, uyarıları ve kullanım planını bağlar.
Önizleme kalıcı işlem kaydı oluşturmaz. Onayda aynı hesap kilit altında tekrarlanır.
Sürüm veya kullanım planı değişirse istemciye 409 döner.

PostgreSQL işleminde kullanıcı satırı, varsa geçmiş kaydı, tarif ve parti
satırları kilitlenir. Kullanıcıdaki `FOR NO KEY UPDATE` kilidi aynı kullanıcının
tekrar isteklerini sıraya koyarken manuel stok yazıcılarının kullanıcı yabancı
anahtarı için aldığı `KEY SHARE` kilidiyle uyumludur. Parti kilitleri PK sırasında,
kullanım planı tarih sırasında alınır. Alışveriş aktarımında da aynı kullanıcı
kilidi sınıfı kullanılır. Manuel güncelleme ile çakışan onay güncel bakiyeyi görür.

`inventory.stock.post_cooking` her partiye bir kez uygular, bakiyeyi doğrular
ve toplu yazımla her parti için `cooking` kaynaklı bir tüketim hareketi ekler.
Tükenen partilerin okunmamış hatırlatmaları aynı işlemde temizlenir. Geri yüklenen
uygun partiler normal hatırlatma üretiminde tekrar değerlendirilir. Olay, bakiyeler,
hareketler, hatırlatma değişiklikleri, bağlantılar ve tekrar yanıtı birlikte kaydedilir
veya birlikte geri alınır. Hiçbir beslenme günlüğü yazıcısı çağrılmaz.

**Geçmiş ve düzeltme.** `CookingStock` asıl olayın UUID'siyle benzersizdir.
Silmede olay bağlantısı boşalır. Kullanıcı kapsamındaki işlem özeti ve hareket
bağlantıları korunur. Özet satırları onay anındaki tarife aittir. Daha eski bir
geçmiş kaydına ilk kez stok eklerken tarifin güncel ve erişilebilir sürümü
önizlenir. Geçmiş ve istatistik sorguları işlem özetini tek sorguda ilişkilendirir.

`CookingReceipt` kullanıcı ve anahtar çiftini benzersiz tutar. Aynı yol ve aynı
gövde ilk yanıtı tekrarlar. Farklı içerik aynı anahtarla 409 üretir. Eski
`cook/` anahtarlarıyla çakışmalar iki yönde kontrol edilir. Bir olaya ikinci
stok işlemi uygulanamaz. Aynı olay için onay ve düzeltme farklı anahtarlar alır.

Geri almada ilk düşümün parti kimliği, malzemesi, birimi, standardı, son bakiyesi,
güncelleme zamanı, aktiflik durumu ve güncel tarihi denetlenir. Her parti
doğrulanana kadar yazma yapılmaz. Asıl hareketlere dokunulmadan her biri için
`adjustment` türünde, kaynak hareket kimliğini taşıyan yeni bir düzeltme eklenir.
Çakışmada `lots` alanı sorunlu partileri ve nedenlerini verir. Bu işlem stok
muhasebesine özgüdür. Geçmiş ve pişirme istatistikleri bağımsız kalır.
