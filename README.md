# SmartChef / EE471 prototype
Windows'ta Python 3.12 ve py launcher ile Start.cmd çalıştır. İlk kurulum internet ister.
Alternatif olarak sanal ortamda python -m pip install -r requirements.txt, python -m unittest ve python run.py çalıştır.
http://127.0.0.1:5003 adresini aç. Ctrl+C ile durdur.

All profilinde tavuklu yemekleri incele. Vegetarian seçip Update suggestions düğmesine bas.
Öğle yemeğini değiştir, Log meal ile kaydet. Yenileyip Undo ile geri al.
Tek yerel profil ve günün tüketilen öğünleri instance/chef.db içinde kalır. Kaydedilmemiş seçimler yenilemede sıfırlanır.
GET /health/ ve GET /api/day. POST /api/day için JSON örnekleri
- {"slot":"Breakfast","name":"Menemen"}
- {"slot":"Breakfast","name":null}
- {"profile": ...} için GET yanıtındaki profile nesnesini düzenle.

Dinlenme tahmini Mifflin-St Jeor (https://pubmed.ncbi.nlm.nih.gov/2305711/).
Aktivite katsayıları, besin değerleri ve porsiyonlar örnektir. Tıbbi veya alerji kararları için kullanma.
Puanın %55'i stok, %35'i öğün enerji uyumu, %10'u süre. Menü seçiminde ayrıca günlük enerji farkı cezalandırılır.
Eksik ürünler gösterilir. Stok var/yok düzeyinde. Sunucu yerel demo içindir.

## Django REST API ve PostgreSQL

Docker Desktop Linux container modunda çalışırken repo kökünde PowerShell kullanın.
Flask projesi ve SQLite verileri ayrı kalır. API bağımlılıkları Docker içinde kurulur.

İlk kurulumda aşağıdaki komut yalnızca eksikse .env oluşturur (Python 3.13).
Mevcut .env dosyanız varsa .env.example içindeki alanları kontrol edin.
Parolayı, Django ve JWT anahtarlarını paylaşmayın. PostgreSQL parolası ilk volume kurulumunda uygulanır.
Önceki kurulumlarda komut yalnızca eksik JWT satırını ekler. Boş bir JWT_SIGNING_KEY
satırı varsa önce o boş satırı kaldırın. Django ve JWT için farklı anahtarlar kullanın.

```powershell
if (-not (Test-Path .env)) {
    py -3.13 -c "import secrets,pathlib; template=pathlib.Path('.env.example').read_text(); open('.env','x').write(template.replace('DJANGO_SECRET_KEY=', 'DJANGO_SECRET_KEY='+secrets.token_hex(48)).replace('POSTGRES_PASSWORD=', 'POSTGRES_PASSWORD='+secrets.token_hex(32)).replace('JWT_SIGNING_KEY=', 'JWT_SIGNING_KEY='+secrets.token_hex(64)))"
} elseif (-not (Select-String -Path .env -Pattern '^\s*JWT_SIGNING_KEY\s*=' -Quiet)) {
    py -3.13 -c "import secrets; open('.env','a').write('\nJWT_SIGNING_KEY='+secrets.token_hex(64)+'\n')"
}
```

İlk çalıştırmada ve backend kodu değiştiğinde imajı yeniden oluşturun.

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py seed_ingredients
docker compose exec api python manage.py check
curl.exe -i http://127.0.0.1:8000/health/
```

GET /health/ kimlik doğrulaması istemez. PostgreSQL üzerinde SELECT 1 başarılıysa
HTTP 200 ve `{"status":"ok"}`, bağlantı hatasında HTTP 503 ve `{"status":"error"}` döner.
Android emülatöründen http://10.0.2.2:8000/health/ adresini kullanın.

Testleri çalıştırın (Flask testi için kökteki sanal ortam gerekir).

```powershell
docker compose exec api python manage.py test
docker compose exec api python manage.py test core.test_phase_four
.\.venv\Scripts\python.exe -B -m unittest -v
```

Servisleri durdurmak için `docker compose down`, tekrar başlatmak için
`docker compose up -d --wait` çalıştırın. PostgreSQL verileri postgres_data
volume içinde kalır. Verileri korumak için down komutuna -v eklemeyin.

## Kimlik doğrulama ve JWT

Yukarıdaki kurulum ve migration komutlarını çalıştırın. Tüm yollar
`http://127.0.0.1:8000/api/v1/auth/` ile başlar. POST isteklerinde
`Content-Type: application/json` kullanın. Aşağıdaki değerler yer tutucudur.

**POST register/** için en az 8 karakterli, Django doğrulamasından geçen bir parola kullanın.
E-posta adresleri küçük harfe dönüştürülür. Geçersiz veya tekrarlanan kayıt 400 döner.

```json
{"email":"test@example.com","first_name":"Test","last_name":"User","password":"<parola>","password_confirm":"<parola>"}
```

201 yanıtı ve **GET me/** için 200 yanıtı aynı kullanıcı alanlarını içerir.
Me isteğinde `Authorization: Bearer <access>` başlığı zorunludur.

```json
{"id":"<uuid>","email":"test@example.com","first_name":"Test","last_name":"User"}
```

**POST login/** isteği ve başarılı 200 yanıtı aşağıdaki biçimdedir.
Hatalı bilgiler ve pasif hesaplar için 401 döner.

```json
{"email":"test@example.com","password":"<parola>"}
```

```json
{"access":"<access>","refresh":"<refresh>","user":{"id":"<uuid>","email":"test@example.com","first_name":"Test","last_name":"User"}}
```

**POST refresh/** isteğine `{"refresh":"<refresh>"}` gönderin. 200 yanıtında
`{"access":"<yeni access>","refresh":"<yeni refresh>"}` döner. İki değeri de
yenileriyle değiştirin. Eski refresh token kara listeye alınır ve tekrar kullanılırsa 401 döner.
Access token 15 dakika, refresh token 7 gün geçerlidir.

**POST logout/** için `Authorization: Bearer <access>` başlığıyla
`{"refresh":"<güncel refresh>"}` gönderin. Başarılı işlem 204 döner ve gövde içermez.
Başka hesaba ait refresh token 403 ile reddedilir. Çıkış yalnızca gönderilen
refresh tokenı iptal eder. Mevcut access token süresi dolana kadar geçerli
kalabilir. İstemci çıkışta iki tokenı da silmelidir.

Dakikada IP başına kayıt için 5, giriş için 10, yenileme için 30 istek kabul edilir.
Sınır aşıldığında 429 döner. Sayaçlar yerel API sürecinin belleğinde tutulur.
Parolaları ve tokenları loglara veya Git'e eklemeyin.

```powershell
docker compose exec api pip --no-cache-dir check
docker compose exec api python manage.py test accounts
```

## Kullanıcı profili ve kilo geçmişi

Yukarıdaki Docker kurulumuyla API imajını yeniden oluşturun ve `migrate` çalıştırın.
Profil oluşturmak kayıt veya giriş için zorunlu değildir. Aşağıdaki tüm istekler
`Authorization: Bearer <access>` başlığını gerektirir. Kullanıcı JWT ile belirlenir.
Gövdeye `user` veya `user_id` eklemeyin.

**POST /api/v1/profile/** için örnek JSON gövdesi

```json
{
  "birth_date": "2000-06-15",
  "height_cm": "175.50",
  "current_weight_kg": "75.00",
  "target_weight_kg": null,
  "sex": "unspecified",
  "activity_level": "moderate",
  "goal": "maintain",
  "meals_per_day": 3,
  "default_servings": 1
}
```

İlk kayıt 201, ikinci kayıt veya geçersiz veri 400 döner. Doğum tarihi gelecekte
olamaz. Boy ve kilolar pozitif olmalıdır. Hedef kilo isteğe bağlıdır.

- `sex` için `male`, `female` veya `unspecified` kullanın.
- `activity_level` için `sedentary`, `light`, `moderate`, `active` veya `very_active` kullanın.
- `goal` için `lose_weight`, `maintain`, `gain_weight` veya `build_muscle` kullanın.
- `meals_per_day` 2–6 aralığındadır. Varsayılan değer 3'tür.
- `default_servings` yemek hazırlanan kişi sayısıdır. 1–20 aralığındadır ve
  varsayılan değer 1'dir. Kişisel kalori hedeflerini değiştirmez.

**GET /api/v1/profile/** oturum sahibinin profilini döndürür. Profil yanıtlarında
`age` doğum tarihinden hesaplanır. `created_at` ve `updated_at` salt okunurdur.

**PATCH /api/v1/profile/** ile yalnızca değişen alanları gönderin.
Örneğin `{"current_weight_kg":"74.25","default_servings":2}` diğer alanları korur.
Hedef kiloyu kaldırmak için `{"target_weight_kg":null}` gönderin.
GET ve PATCH başarılıysa 200, profil henüz oluşturulmamışsa 404 döner.

**GET /api/v1/profile/weight-history/** en yeni kayıt başta olacak şekilde
`weight_kg`, `recorded_at` ve `created_at` alanlarını içeren bir liste döndürür.
İlk profil kaydı ve her kilo değişikliği geçmişe eklenir. Aynı kilonun tekrar
gönderilmesi yeni kayıt oluşturmaz. Profil ve geçmiş aynı işlemde kaydedilir.

Profil testlerini `docker compose exec api python manage.py test profiles` ile çalıştırın.

## Beslenme tercihleri ve malzeme kataloğu

Repo kökünde, yukarıdaki `.env` kurulumundan sonra şu komutları çalıştırın.

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py seed_ingredients
docker compose exec api python manage.py test profiles.test_dietary
```

Migration, seçenek kataloglarını doldurur. Seed komutu 20 örnek malzemeden yalnızca
eksik olanları slug ile ekler. Tekrar çalıştırmak mevcut adları, ID'leri veya aktiflik
durumunu değiştirmez. Tercihler fiziksel profilden bağımsızdır. Aşağıdaki tüm
isteklerde `Authorization: Bearer <access>` başlığı gerekir.

**GET /api/v1/profile/dietary/options/** ile `diet_types`, `special_diets`,
`special_diet_modes`, `allergies`, `intolerances`, `religious_restrictions` ve
`favorite_cuisines` kod dizilerini alın. Arayüz bu kodlara yerelleştirilmiş
etiketler eşleyebilir. Alerji, intolerans, dini kısıtlama ve mutfak katalogları
ayrı tablolardadır. Kodlar değiştirilmeden yeni seçenekler eklenebilir.

**GET /api/v1/ingredients/?search=rice&page=1** aktif malzemelerin ad ve slug
alanlarında arama yapar. Salt okunur yanıt `count`, `next`, `previous` ve
`results` içerir. Sayfa başına en fazla 10 malzeme döner. Her kayıtta `id`,
`name` ve `slug` bulunur. Örnekteki sayıları kendi kataloğunuzdaki ID'lerle değiştirin.

**POST /api/v1/profile/dietary/** için örnek JSON

```json
{
  "diet_type": "flexitarian",
  "special_diets": [
    {"code": "gluten_free", "mode": "strict"},
    {"code": "high_protein", "mode": "preferred"}
  ],
  "allergies": ["peanuts", "sesame"],
  "intolerances": ["lactose"],
  "religious_restrictions": ["no_pork"],
  "excluded_ingredients": [2],
  "disliked_ingredients": [3],
  "favorite_ingredients": [1],
  "favorite_cuisines": ["turkish", "italian"]
}
```

Yalnızca `diet_type` zorunludur. Başarılı kayıt 201, ikinci kayıt 400 döner.
**GET /api/v1/profile/dietary/** oturum sahibinin tercihlerini oluşturma ve
güncelleme zamanlarıyla döndürür. Kayıt yoksa GET ve PATCH 404 döner.

**PATCH /api/v1/profile/dietary/** yalnızca gönderilen alanları değiştirir.
Gönderilen liste eskisinin tamamının yerini alır. Boş dizi listeyi temizler.
Örneğin `{"favorite_ingredients":[],"disliked_ingredients":[1,3]}` yukarıdaki
favoriyi sevilmeyenlere taşır. Bir malzeme aynı anda yalnızca bir listede olabilir.
Geçersiz, tekrarlı veya çelişkili seçimlerde istek 400 döner ve hiçbir alan değişmez.

`profiles.dietary.split_preferences(preferences)` iki grup döndürür.
`hard` zorunlu beslenme türlerini, strict diyetleri, alerjileri, intoleransları,
dini kısıtlamaları ve hariç tutulan malzemeleri içerir. `soft` preferred diyetleri,
sevilen ve sevilmeyen malzemeleri, favori mutfakları ve varsa flexitarian tercihini
içerir. Flexitarian tam et yasağı getirmez. Omnivore ek kısıt oluşturmaz.

**Eksik alerjen bilgisi bir tarifin güvenli olduğu anlamına gelmez.**
İlerideki öneri motoru eksik bilgiyi güvenli kabul etmemelidir. Bu aşamada
yalnızca tercihler saklanır ve gruplandırılır. Tıbbi güvenlik garantisi verilmez.

## USDA malzeme kataloğu

İlk kurulumda `migrate` ve `seed_ingredients` sonrasında
[SR Legacy arşivini indirin](docs/food-data-sources.md#kurulum).
Arşivi açmadan repo kökünde PowerShell ile çalıştırın.

```powershell
docker compose run --rm --no-deps -T -v "$($PWD.Path)/data:/data:ro" api python manage.py import_usda --dry-run --limit 600
docker compose run --rm --no-deps -T -v "$($PWD.Path)/data:/data:ro" api python manage.py import_usda --limit 600
docker compose exec api python manage.py test ingredients
```

Tüm malzeme yolları salt okunurdur ve JWT gerektirir. Liste biçimi değişmedi.

- `GET /api/v1/ingredients/categories/` aktif kategorileri dizi olarak verir.
- `GET /api/v1/ingredients/?search=rice&category=grains&preparation_state=raw&has_nutrition=true&ordering=name&page=1`
  filtreleri birlikte uygular. Kategori için slug kullanın. Sıralama alanları
  `name`, `slug`, `id` ve başında eksi olan karşılıklarıdır. `has_nutrition=false`
  besin kaydı olmayanları getirir. Parametreyi atlarsanız iki grup da listelenir.
- `GET /api/v1/ingredients/<id>/` kategori, hazırlama durumu, isteğe bağlı
  görsel, `source` ve `nutrition_per_100g` döndürür. Buradaki ID SmartChef
  listesinden alınır. Eksik kaynak, görsel veya besin verisi `null` olabilir.
- `GET /api/v1/ingredients/<id>/nutrition/?grams=150` için varsayılan 100 g'dır.
  `grams` ve `nutrients` içindeki bilinen sayılar ondalık metindir. Negatif,
  sonlu olmayan veya tekrarlı miktar 400 döndürür. Pasif malzeme ya da
  besin kaydı bulunmayan malzemenin besin sorgusu 404 döndürür.

## Türkçe ve İngilizce malzeme arama

Önce yukarıdaki demo ve USDA aktarımlarını tamamlayın. Daha sonra yeni
malzemeler eklerseniz çeviri aktarımını tekrar çalıştırabilirsiniz.

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py ingredient_translations import --dry-run
docker compose exec api python manage.py ingredient_translations import
docker compose exec api python manage.py ingredient_translations coverage
docker compose exec api python manage.py test ingredients
```

JWT ile `GET /api/v1/ingredients/?search=tavuk%20gogsu&lang=tr` çağrısı yapın.
Liste, detay ve kategorilerde `lang=tr`, `lang=en` veya `Accept-Language`
kullanın. `name` orijinal adı korur. Arayüzde `display_name` gösterin.

- `GET /api/v1/ingredients/autocomplete/?q=dom&lang=tr&limit=10` en az iki
  karakter ister. En fazla 20 öneri döner. `fuzzy` sonuçları kullanıcıya onaylatın.
- `GET /api/v1/ingredients/<id>/translations/` kayıtlı adları, kaynakları ve
  doğrulama durumlarını verir.

[Dil seçimi, sıralama ve bakım komutları](docs/ingredient-localization.md)
ile [demo eşleştirme incelemesi](docs/ingredient-reconciliation.md) ayrı belgelenmiştir.

## Tarifler

Yeni kurulumda önce ortamı hazırlayın. Aşağıdaki komutlar repo kökünde
çalışır. USDA komutu için [SR Legacy arşivini indirin](docs/food-data-sources.md#kurulum).
600 kaydı olan mevcut kurulumda migration sonrasında yalnızca aşağıdaki
`--fdc-id 173904` aktarımını, çeviri aktarımını ve tarif seed'ini çalıştırın.
Bu üç komutu aynı sırada tekrarlayabilirsiniz.

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py seed_ingredients
docker compose run --rm --no-deps -T -v "$($PWD.Path)/data:/data:ro" api python manage.py import_usda --limit 600
docker compose run --rm --no-deps -T -v "$($PWD.Path)/data:/data:ro" api python manage.py import_usda --fdc-id 173904
docker compose exec api python manage.py ingredient_translations import
docker compose exec api python manage.py seed_recipes
docker compose exec api python manage.py test recipes
```

Tarifler, kimlik doğrulama, profil ve malzeme kataloğu aynı Django
API'sinde `http://127.0.0.1:8000/api/v1/` altında çalışır. Tüm kişisel
isteklerde aynı oturumun JWT erişim anahtarını kullanabilirsiniz.

20 sistem tarifi malzemeleri FDC kimliğiyle çözer. Eksik veya pasif malzemede
aktarım durur. Seed, Muzlu Yulaf ve Elmalı Yoğurt Kasesi'ndeki özgün demo
yulaf satırlarını kuru ezmeye bağlar. Kullanıcı tarifleri demo kaydını korur.
Menemen ve Pepper Tofu, katalogdaki toz kırmızı biberle uyarlanmıştır.
Etiketler örnek menü sınıflandırmalarıdır. Besin veya alerjen doğrulaması yapılmaz.

### Tarif API'si

Tüm çağrılarda `Authorization: Bearer <access>` kullanın. Dil için `lang=tr`,
`lang=en` veya `Accept-Language` gönderin. Varsayılan İngilizcedir.
Liste menüsünde dönen `id` değerini saklayın ve seçildiğinde ayrıntıyı
bu UUID ile alın. Örneğin Pepper Tofu için aşağıdaki iki GET yolu kullanılabilir.

```text
/api/v1/recipes/?search=Pepper%20Tofu&lang=tr
/api/v1/recipes/d4a10b7e-3dd1-5de4-9158-24de0b1316a8/?lang=tr
```

- `GET /api/v1/recipes/` sistem tariflerini ve kendi özel tariflerinizi
  10'ar kayıtlık sayfalar halinde verir. `?page=2` ile devam edin.
  `GET /api/v1/recipes/mine/` yalnızca sizin tariflerinizi listeler.
- `GET /api/v1/recipes/<uuid>/` iki dilde metinleri, seçilen dilde
  `name`, `description` ve `instruction` alanlarını, sıralı malzemeleri,
  adımları, ekipmanları ve kaynak bilgilerini birlikte döndürür.
- `POST /api/v1/recipes/` özel tarif oluşturur (201). Oluşturan hesabı JWT
  belirler. Örnekteki 123 değerini kataloğunuzdaki **haşlanmış, tuzsuz
  nohut** için dönen yerel `id` ile değiştirin. FDC kimliğini göndermeyin.

```json
{
  "name_tr": "Sade Nohut Ezmesi",
  "name_en": "Plain Chickpea Mash",
  "prep_minutes": 5,
  "cook_minutes": 0,
  "difficulty": "beginner",
  "default_servings": 2,
  "cuisine": "middle_eastern",
  "meal_types": ["afternoon_snack"],
  "categories": ["spread"],
  "tags": ["vegan", "quick"],
  "equipment": [],
  "ingredients": [
    {"position": 1, "ingredient_id": 123, "quantity": "200", "unit": "g"}
  ],
  "steps": [
    {"position": 1, "instruction_tr": "Haşlanmış nohudu çatalla ezin.",
     "instruction_en": "Mash the boiled chickpeas with a fork.", "ingredient_positions": [1]}
  ]
}
```

- `PATCH /api/v1/recipes/<uuid>/` yalnızca gönderilen alanları günceller.
  Gönderilen her liste öncekinin tamamını değiştirir. Bir adımın bağlandığı
  malzeme veya konumu değişirse `steps` listesini de aynı istekte gönderin.
  Hatalı istekte tarif ve ilişkiler korunur. `DELETE` kendi tarifinizi
  pasife alır ve 204 döndürür. Sistem tariflerinde değişiklik 403, başka
  kullanıcının özel tarifine erişim veya pasif tarif 404 döndürür.
- `difficulty` için `beginner`, `intermediate` veya `advanced` kullanın.
  `cuisine`, `meal_types` ve `equipment` mevcut profil katalog kodlarını,
  etiket ve kategoriler slug dizilerini kullanır. Toplam süre hazırlık
  ve pişirme dakikalarının toplamıdır. Görseller isteğe bağlı URL'dir.
- Miktar pozitiftir. Birimler `g`, `ml`, `piece`, `cup`, `tbsp`, `tsp`,
  `pinch` olabilir. Gram biriminde `grams` miktara eşittir. Diğer birimlerde
  bilinmeyen gram karşılığı `null` kalır. `optional`, `note` ve `group`
  alanları isteğe bağlıdır. Her adımda `duration_minutes`, `temperature_c`
  ve `image_url` verilebilir. `ingredient_positions` yalnızca bu tarifin
  satır konumlarına bağlanır. Miktar, gram ve sıcaklık ondalık metin döner.

## Porsiyon ve ölçü dönüşümü

Güncel API imajında `docker compose exec api python manage.py migrate`
çalıştırın. JWT ile `GET /api/v1/recipes/<uuid>/scale/?servings=4&unit_system=tr&language=tr`
isteyin. Kendi tariflerinize ve aktif sistem tariflerine erişebilirsiniz.
Tarifin mevcut detay yanıtı ve kayıtlı miktarlar korunur.

Kişi sayısını önce `servings`, sonra profilin `default_servings` alanı,
son olarak tarif belirler. 1–20 arası tam sayı kullanın. `servings_source`
alanı `request`, `profile` veya `recipe` döner. Geçersiz miktar 400 döner.
Dil için `language` veya `lang` seçin. İkisini birlikte göndermek, bir alanı
tekrarlamak veya tanımsız ölçekleme parametresi kullanmak 400 döndürür.
Dil belirtilmezse Accept-Language kullanılır. Dil ölçüyü değiştirmez.
Scale tüm satırları ölçekler. Toplam gramı besin hesabıyla karşılaştırmak için
nutrition isteğinde aynı porsiyon ve birim sistemiyle `include_optional=true` kullanın.
`unit_system` varsayılan olarak `us` değerini alır. `tr` ve `metric` de seçilebilir.

Tarif satırlarında `mg`, `g`, `kg`, `ml`, `cl`, `L`, `tsp`, `dessert_tsp`,
`tbsp`, `tea_glass`, `water_glass`, `cup`, `piece`, `slice`, `clove` ve `pinch`
kullanılabilir. Hesaplar için `scaled_quantity` ve `scaled_grams` ondalık
metinlerini kullanın. Ekrandaki `display_quantity` ve `display_unit` örneğin
1½ adet veya 1,5 kg gösterebilir. Gramı bilinmeyen satır varsa
`conversion_complete=false` olur. `total_grams` ve `grams_per_serving` null
döner. `missing_grams` satır konumlarını, `warnings` gerekçeleri verir.
[Ölçü kaynakları ve varsayımlar](docs/scientific-references.md#porsiyon-ve-ölçü-dönüşümü)

Yumurta için `large_egg` yalnızca FDC 171287'nin büyük boy kabuksuz
karşılığıdır. Boyut belirsizse `piece` kullanın. %3,25 yağlı FDC 172217
sütünde hacimden hesaplanan gramın yaklaşık olduğunu
`conversion_source.approximate` gösterir. Güncellemede `migrate` iki
sistem tarifindeki yumurta boyutunu belirtir. Ardından `seed_recipes`
komutunu tekrar çalıştırabilirsiniz.

## Tarifin besin değerleri

Ana API imajını güncelledikten sonra `docker compose exec api python manage.py migrate`
çalıştırın. JWT ile `GET /api/v1/recipes/<uuid>/nutrition/?servings=4&meal_type=lunch&date=2026-12-30`
isteği gönderin. Görünür sistem tarifleri ve kendi aktif tarifleriniz desteklenir.
Porsiyon önceliği istek (1–20 tam sayı), profil ve tariftir. Dil ve ölçü
parametreleri scale çağrısıyla aynıdır.

Varsayılan seçim zorunlu satırlardır. Tüm seçenekler için `include_optional=true`
veya seçili ekler için `optional_positions=3,5` kullanın. Sayılar detay
yanıtındaki malzeme `position` alanlarıdır. Menemen için `optional_positions=6`
tuzu ekler. Geçersiz seçimler, tekrarlı alanlar ve boş karışım 400 döndürür.

- `total_nutrition`, `per_serving_nutrition` ve `per_100g_nutrition` 24 alan
  içerir. Sonuncusu pişirme öncesi malzeme karışımına aittir. Ondalık
  metinleri hesaplama sırasında koruyun. Birimleri `data_completeness` verir.
- `ingredient_breakdown` içinde her satırın katkısı, hazırlama durumu,
  gram kaynağı ve varsa FDC bağlantısı bulunur. `missing_data` eksik
  satır konumlarını besin bazında gruplar. Bilinen değerlerin seçilen
  porsiyon sayısındaki toplamı `known_subtotals` içindedir.
- `daily_target_comparison` ve `meal_target_comparison` bir porsiyonu
  karşılaştırır. Porsiyon sayısını artırmak toplamı değiştirir. Profil
  eksikse karşılaştırmalar null olur. Öğün seçimi için profilin öğün
  kodlarını kullanın. `date` mevcut profilin haftalık spor takvimini seçer.
  Öğün programında bulunmayan öğün uyarı verir.
- [Hesap yöntemi](docs/scientific-references.md#tarif-besin-hesabı) ve [24 alanın kapsamı](docs/nutrition-coverage.md)
  eksik alanları ve karşılaştırma sınırlarını açıklar.
  Test komutu `docker compose exec api python manage.py test recipes.test_nutrition`.

## Tarif etkileşimleri ve pişirme geçmişi

`docker compose up -d --build --no-deps --wait api` sonrasında
`docker compose exec api python manage.py migrate` çalıştırın.
Tüm yollar `/api/v1/recipes/` altında JWT gerektirir.
Tarif listesi, detay ve favoriler `is_favorite`, `my_rating`, `average_rating`,
`rating_count`, `recommendation_preference`, `times_cooked` ve
`last_cooked_at` içerir. Puan yoksa ortalama, geçmiş yoksa son zaman null olur.
Sistem tariflerinde puan sayısı ve ortalama tüm değerlendirmeleri kapsar.

Kişisel alanlarda GET ile okuyun, PUT ile oluşturun veya değiştirin ve
DELETE ile temizleyin (204). Aşağıdaki gövdeleri JSON olarak gönderin.

| Yol | PUT gövdesi |
|---|---|
| `<uuid>/favorite/` | `{}` |
| `<uuid>/rating/` | `{"rating":5}` (1–5 tam sayı) |
| `<uuid>/note/` | `{"note":"Limonu en son ekle."}` (1–2000 karakter) |
| `<uuid>/preference/` | `{"recommendation_preference":"never"}` |

Tercihler normal (`normal`), daha sık (`more`), daha az (`less`) ve kesin
dışlama (`never`) olarak saklanır. DELETE normal değere döndürür.
Favori tarihi `added_at`, not tarihleri `created_at` ve `updated_at` alanlarındadır.
Kişisel not bulunmazsa GET 404 döner. `GET favorites/?lang=tr&page=1`
en yeni favorilerden başlayarak 10 tarif döndürür.

`POST <uuid>/cook/` ile pişirme olayı kaydedin. Yalnızca `servings` zorunludur.
Zaman verilmezse sunucu anı kullanılır. Gelecek tarih reddedilir.

```json
{"servings":2,"cooked_at":"2026-12-20T18:00:00+03:00","actual_minutes":18,"meal_type":"dinner","note":"İki porsiyon hazırladım."}
```

Her yeni olayda farklı bir `Idempotency-Key` başlığı kullanın (1–128 karakter).
İlk kayıt 201, aynı hesabın aynı anahtar ve içerikle tekrarı 200, farklı
içerik 409 döner. Anahtar isteğe bağlıdır ve kayıt silinene kadar tutulur.
`GET cooking-history/` en yeni olaydan başlayarak 10 kayıtlık sayfalar verir.
`GET`, `PATCH` ve `DELETE cooking-history/<olay-uuid>/` tek olaya uygulanır.
Tarifin iki dildeki adı, süreleri, zorluğu, türü ve kişi sayısı kayıtta korunur.

`GET statistics/?lang=tr` aktif favori ve puan sayılarını, tüm pişirme
olaylarını, benzersiz tarif sayısını, bugün dahil son 7 ve 30 yerel takvim
gününü gösterir. En sık yapılan ve kişisel puanı en yüksek aktif tarifler
ile son pişirme olayları en fazla beşer kayıttır. Pişirme yalnızca mutfak
geçmişine kaydedilir. Tüketim girişi ayrı bir kullanıcı eylemidir.

## Mutfak tercihleri ve öğün programı

Proje kökünde aşağıdaki komutları çalıştırın. Migration 20 ekipman kodunu ekler.

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py check
docker compose exec api python manage.py test profiles.test_kitchen
```

Tüm isteklerde `Authorization: Bearer <access>` başlığı gerekir. JSON gövdelerinde
kullanıcı kimliği göndermeyin. Aşağıdaki yollar `/api/v1/profile/` altında yer alır.

**GET kitchen/options/** geçerli kodları `cooking_skills`, `equipment`,
`meal_types` ve `currencies` dizilerinde döndürür.

**POST kitchen/** ile tercihleri bir kez oluşturun (201). Yalnızca
`cooking_skill` zorunludur. Değeri `beginner`, `intermediate` veya `advanced` olabilir.

```json
{
  "cooking_skill": "intermediate",
  "max_prep_minutes": 15,
  "max_cooking_minutes": 30,
  "daily_budget": "250.50",
  "currency": "TRY",
  "available_equipment": ["stove", "frying_pan"],
  "student_mode": true,
  "minimal_cleanup": false,
  "meal_prep_enabled": true,
  "meal_prep_days": 3
}
```

**GET kitchen/** kayıtlı tercihleri döndürür. **PATCH kitchen/** yalnızca
gönderilen alanları değiştirir. Kayıt yoksa her iki istek de 404 döner.

- Süreler pozitif tam dakikadır. Bütçe günlük toplam yemek bütçesidir.
  TRY cinsinden pozitif, en fazla iki ondalık basamaklı değer gönderin.
  Kişisel kalori hedefinden bağımsızdır. Süre ve bütçede `null` sınır olmadığını belirtir.
- Ekipman için `null` bilgi verilmediğini, `[]` hiç ekipman olmadığını belirtir.
  Liste gönderildiğinde önceki seçimlerin tamamı değiştirilir.
- Ön hazırlık açıkken gün sayısı 1–7 olabilir. Kapatınca gün sayısı 1 olur.
  Kapalıyken açıkça başka bir gün sayısı gönderilirse istek reddedilir.
- `profiles.kitchen.split_kitchen_preferences` süre, bütçe ve bilinen ekipmanı
  zorunlu kısıtlar olarak ayırır. Beceri, öğrenci modu, az bulaşık ve ön hazırlık
  tercihleri esnektir. Öğrenci modu düşük maliyet, kısa hazırlık, az malzeme,
  az bulaşık, mevcut stok ve toplu pişirme tercihlerini işaretler. Kayıtlı
  seçimleri veya zorunlu beslenme kısıtlarını değiştirmez.

**GET meal-schedule/** konuma göre sıralı programı, program yoksa `[]` döndürür.
**PUT meal-schedule/** programı tek işlemde değiştirir. Üç öğün için örnek gövde

```json
[
  {"position": 1, "meal_type": "breakfast", "scheduled_time": "08:00"},
  {"position": 2, "meal_type": "lunch", "scheduled_time": "12:30"},
  {"position": 3, "meal_type": "dinner", "scheduled_time": "19:00"}
]
```

Boş olmayan program için önce fiziksel profil oluşturun. Öğün sayısı profildeki
`meals_per_day` ile eşleşmelidir (2–6). Öğün türü ve konum (1–6) tekrarlanamaz.
Saatler konuma göre kesin artmalıdır. Hatalı istek mevcut programı korur.
Program varken öğün sayısını değiştirmek 400 döner. Önce `PUT meal-schedule/`
ile açıkça `[]` gönderin, ardından profili güncelleyip yeni programı kaydedin.
Kişi sayısı için profildeki `default_servings` kullanılır.

## Enerji hesaplama ve bilimsel kaynaklar

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py check
docker compose exec api python manage.py test nutrition
```

`/api/v1/nutrition/` altındaki kişisel isteklerde `Authorization: Bearer <access>`
başlığı gerekir. Fiziksel profil oluşturduktan sonra `GET energy/` her istekte
güncel verilerle dinlenme harcamasını, iki günlük tahmini, seçilen sonucu ve
yöntemlerin mutlak farkını kcal/gün cinsinden döndürür. Profil yoksa 404,
hesaplama için uygun değilse 400 döner.

`GET settings/` kayıt oluşturmadan varsayılan `dri_2023` yöntemini veya kayıtlı
tercihi gösterir. `PATCH settings/` için
`{"preferred_energy_method":"mifflin_activity"}` gönderin. Varsayılana dönmek
için aynı alanı `dri_2023` olarak ayarlayın.

`GET methods/`, `GET references/` ve `GET references/<slug>/` herkese açık ve
salt okunurdur. Örneğin `GET /api/v1/nutrition/references/mifflin-1990/`
dinlenme enerjisi denkleminin kaynağını gösterir. Yeni bilimsel hesaplamalarda
aynı kaynak ve formül sürümleme sistemini kullanın.

Standart yetişkin tahminleri gebelik ve emzirme için uygun değildir. Uygulama
bu durumları otomatik saptamaz. [Denklemler, örnekler ve kullanım sınırları](docs/scientific-references.md)
bilimsel kaynaklarla SmartChef varsayımlarını ayrı ayrı açıklar.

## Kalori ve makro hedefleri

Mevcut Docker kurulumunda imajı güncelleyin ve migration’ları uygulayın.

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py check
docker compose exec api python manage.py test nutrition
```

`/api/v1/nutrition/` altında herkese açık `GET macro-presets/` dört hazır
dağılımı ve hedef eşleştirmelerini sunar. Aşağıdaki işlemler için
`Authorization: Bearer <access>` başlığı kullanın.

- `GET targets/` güncel profil ve enerji yönteminden kişisel günlük hedefi hesaplar.
- `GET macros/` buna gramları, yüzdeleri, yeniden hesaplanan enerjiyi ve farkı ekler.
- `GET settings/` kaydedilmiş ayarları veya varsayılanları gösterir.
- `PATCH settings/` gönderilmeyen alanları korur. İki mod da varsayılan olarak
  `automatic` değerini kullanır. Mod değişikliği önceki manuel değerleri silmez.

Her satır ayrı bir JSON PATCH örneğidir.

```jsonl
{"calorie_mode":"manual","manual_calories":"2400.00","macro_mode":"preset","macro_preset":"high_protein"}
{"macro_mode":"custom_percentage","protein_percentage":20,"carbohydrate_percentage":50,"fat_percentage":30}
{"calorie_mode":"manual","manual_calories":2320,"macro_mode":"custom_grams","protein_grams":150,"carbohydrate_grams":250,"fat_grams":80}
{"calorie_mode":"automatic","macro_mode":"automatic"}
```

İlk manuel dağılımda üç değeri birlikte gönderin. Her yüzde 0–100 arasında,
toplam tam 100 olmalıdır. Gramlar pozitif olmalıdır. Profil değişikliğinden
sonra kayıtlı gramlarla günlük hedef arasında 0,10 kcal’den fazla fark oluşursa
`GET macros/` 400 döndürür. Ayarlar korunur. Yeni hedefi `GET targets/` ile
kontrol edip gramları veya modu güncelleyin. Zorunlu diyetle çelişki de 400
döndürür. Kişi ve öğün sayısı günlük hedefi değiştirmez.

[Formüller, kaynaklar ve kapsam sınırları](docs/scientific-references.md)
ürün varsayımlarını ve AMDR uyarılarını açıklar. Gebelik, emzirme ve özel
tıbbi durumlar kapsam dışıdır ve profil tarafından otomatik saptanmaz.

## Öğün dağılımı ve spor günleri

Repo kökünde imajı güncelleyip migration'ı uygulayın.

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py check
docker compose exec api python manage.py test nutrition.test_planning
```

Aşağıdaki yollar `/api/v1/nutrition/` altındadır. Yalnız `GET distribution-presets/`
herkese açıktır. Diğer isteklerde `Authorization: Bearer <access>` kullanın.
PUT istekleri ilgili ayarın tamamını değiştirir. GET istekleri kayıt oluşturmaz.

### Öğün yüzdeleri

`GET meal-distribution/` mevcut dağılımı gösterir. Kayıtlı öğün programı varsa
tür, sıra ve saat bilgileri korunur. Program yoksa fiziksel profildeki öğün
sayısı kullanılır ve saatler `null` döner. Tüm varsayılan dağılımlar doğrudan
%100 eder. Altı öğünde kahvaltı %20, sabah ara öğünü %10, öğle %30, ikindi
%10, akşam %25 ve gece ara öğünü %5 pay alır. Otomatik modda farklı öğün
kombinasyonları %100'e normalize edilir.

Örnek `PUT meal-distribution/` gövdesi

```json
{
  "mode": "custom",
  "meals": [
    {"meal_type": "breakfast", "percentage": 20},
    {"meal_type": "lunch", "percentage": 40},
    {"meal_type": "dinner", "percentage": 40}
  ]
}
```

Her mevcut öğünü bir kez gönderin. Yüzdeler pozitif, en fazla iki ondalık
basamaklı ve toplamı tam 100 olmalıdır. Program veya öğün sayısı değişip
özel dağılım geçersiz olursa dağılım ve plan sorguları 400 döner. Eski
paylar korunur. Güncel öğünleri içeren yeni bir liste gönderin veya
`{"mode":"automatic"}` ile özel payları kaldırın.

### Haftalık spor takvimi

`GET training-schedule/` spor günlerini ve kalori ayarlarını döndürür.
Pazartesi 1, pazar 7'dir. Örnek `PUT training-schedule/` gövdesi

```json
{"training_days":[1,3,5],"calorie_cycling_enabled":true,"training_day_extra_kcal":200}
```

Yalnızca günleri kaydetmek için `{"training_days":[1,3,5]}` gönderin. Bu durumda
kalori dağıtımı kapalıdır. Etkinleştirmek için 1–6 farklı gün ve pozitif
ek kalori gerekir. Sabit gramlar kullanılıyorsa önce `PATCH settings/` ile
`custom_percentage`, `preset` veya `automatic` seçin. Günlerden biri sınırları
aşarsa ek kaloriyi azaltın veya dağıtımı kapatın. Sistem değerleri kırpmaz.

### Günlük ve haftalık sonuçlar

`GET daily-plan/?date=2025-01-01` çarşamba gününü, `GET weekly-plan/?date=2025-01-01`
30 Aralık 2024 pazartesiden 5 Ocak 2025 pazara kadar olan haftayı döndürür.
Tarih verilmezse Django'nun etkin saat diliminde bugünün tarihi kullanılır.
Geçersiz veya tekrarlanan tarih parametresi 400 döner. Tarih, gün seçimidir.
Hesaplama her zaman güncel profili kullanır. GET çağrısı planı kaydetmez.
Geçmiş hedefler için hesaplama kayıtlarını kullanın.

[Hesaplama yöntemi ve yuvarlama kuralları](docs/scientific-references.md#haftalık-dağılım)

## Hesaplama geçmişi ve hedef takibi

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py check
docker compose exec api python manage.py test nutrition.test_history
```

Mevcut profiller için gerekirse `docker compose exec api python manage.py backfill_snapshots`
çalıştırın. Komut yalnızca çalıştırıldığı andaki gerçek profil değerlerini kaydeder.
Aynı girdilerle tekrar çalıştırmak yeni kayıt oluşturmaz. Eski profillerin hedef
dönemi ilk izlenen yazma işlemi veya bu komut sırasında başlar. Daha önceki
ölçümler kilo geçmişinde kalır. Bu ölçümlerden eski hedef başlangıcı veya geçmiş
kalori ve makro sonuçları türetilmez.

Aşağıdaki sekiz işlem `/api/v1/nutrition/` altındadır. Her biri
`Authorization: Bearer <access>` gerektirir. GET istekleri kayıt oluşturmaz.

- `GET history/` ve `GET history/<uuid>/` hesaplama anındaki girdileri,
  sonuçları, sürümleri, uyarıları ve kaynak kodlarını döndürür. Kayıtlar salt
  okunurdur. Başka hesaba ait UUID için 404 döner. JSON içindeki Decimal
  değerler hassasiyeti korumak için metin olarak saklanır.
- `POST history/snapshot/` boş gövdeyle güncel hesabı kaydeder (201).
  Son girdiler ve sürümler aynıysa mevcut kaydı döndürür (200).
  İstemci tarih, hesap veya sonuç gönderemez.
- `GET progress/` son hedef dönemini ve güncel kiloya göre ilerlemeyi verir.
  Hedef türü veya hedef kilo değiştiğinde yeni dönem açılır. Dönem başındaki
  kilo sabit kalır. Tamamlanmış bir dönem sonraki ölçümlerle yeniden açılmaz.
- `GET goals/history/` hedef dönemlerini başlangıç tarihine göre listeler.
- `GET analytics/weight/?range=30` seçilen günlerdeki kilo özetini getirir.
  `measurement_count` ham ölçümleri sayar. Diğer istatistikler her yerel günün
  son ölçümüne dayanır. Haftalar pazartesi, aylar ayın ilk günüyle etiketlenir.
- `GET analytics/trend/` mevcut dönemin son 90 gününü inceler. Tahmin
  üretilemezse `estimated_goal_date` null olur ve `unavailable_reason` nedeni açıklar.
- `GET analytics/charts/?metric=weight&aggregation=weekly&range=90` tarih sıralı
  `data_points` döndürür. Metrikler `weight`, `goal_progress`, `estimated_energy`,
  `calorie_target`, `protein_target`, `carbohydrate_target` ve `fat_target`.
  `daily` günün son değerini, `weekly` ve `monthly` gözlenen günlerin ortalamasını
  kullanır. Kilo ve ilerleme gerçek ölçümlere, enerji ve makro hedefleri günün
  son hesaplama kaydına dayanır. Bunlar tüketim verisi değildir. Eksik günler
  doldurulmaz.

Geçmiş listeleri, kilo özeti ve grafikler için `range=7|30|90|180|365|all`
veya `range=custom&start_date=2026-01-01&end_date=2026-01-31` kullanılabilir.
İki sınır da dahildir. Varsayılan aralık tüm kayıtlardır. Geçmiş listelerinde
`page` ve `page_size` (varsayılan 20, en fazla 100) desteklenir.
Örneğin `history/?ordering=calculated_at` en eski hesaplamayı önce getirir.
Hedef geçmişinde `ordering=-started_at` en yeni dönemi önce gösterir.

Profil, beslenme tercihi ve hesaplama ayarı yazılırken API, hesaplamayı etkileyen
girdileri ve sürümleri son kayıtla karşılaştırır. A → B → A üç ayrı kayıttır.
Program, kişi sayısı, kimlik bilgileri ve doğum tarihi snapshot'a eklenmez.
Tamamlanmış yaş kullanılır. `X-Calculation-Snapshot` başlığı `created`,
`unchanged`, `partial` veya `unavailable` döndürür. Enerji hesaplanamıyorsa
profil kaydedilebilir ancak snapshot oluşturulmaz. Sonraki adımlar başarısızsa
ilgili sonuç null kalır ve nedeni `warnings` içinde bulunur.

[İlerleme, eğilim yöntemi ve tahmin sınırları](docs/scientific-references.md#kilo-eğilimi)

## İçme suyu takibi ve ek besin referansları

```powershell
docker compose up -d --build --wait
docker compose exec api python manage.py migrate
docker compose exec api python manage.py migrate --check
docker compose exec api python manage.py makemigrations --check --dry-run
docker compose exec api python manage.py test nutrition.test_hydration
```

Aşağıdaki yollar `/api/v1/nutrition/` altındadır. Her istek için
`Authorization: Bearer <access>` kullanın. Su takibi fiziksel profil gerektirmez.

### Su ayarları ve kayıtlar

- `GET hydration/settings/` başlangıçta `tracking_enabled=true` ve
  `daily_water_goal_ml=null` döndürür. Hızlı ekleme seçenekleri `quick_add_ml`
  alanında 100, 200, 250, 330, 500, 750 ve 1000 ml olarak sunulur.
- `PATCH hydration/settings/` ile örneğin `{"daily_water_goal_ml":2500}`
  gönderin. Hedefi kaldırmak için `null` kullanın. Aynı yerel günün son seçimi
  o gün ve sonraki günlere uygulanır. Önceki günlerin hedefleri korunur.
  `{"tracking_enabled":false}` yeni kayıt eklemeyi durdurur. Geçmişe erişim,
  düzeltme ve silme işlemleri kullanılabilir.
- `POST hydration/entries/` tek bir tüketim kaydeder. Özel miktarlar dahil
  kayıt başına 1–3000 tam ml kabul edilir. Bu ürün kuralı bir tüketim önerisi
  değildir. `consumed_at` verilmezse sunucu saati kullanılır. Gelecek zaman
  reddedilir. Saat dilimi farkını içeren ISO 8601 zaman damgaları tercih edin.

```json
{"amount_ml":330,"client_request_id":"mobile-example-001","consumed_at":"2026-01-01T12:30:00+03:00"}
```

İlk istekte 201 döner. Her yeni tüketim için farklı bir `client_request_id`
üretin. Ağ hatasında aynı anahtar ve gövdeyle tekrar gönderirseniz mevcut
kayıt 200 ile döner. Aynı kullanıcı için kayıt mevcutken farklı değerlerle
anahtarın tekrar kullanılması 409 döndürür. Anahtar isteğe bağlıdır.

- `GET hydration/entries/?date=2026-01-01` kayıtları en yeniden eskiye listeler.
- `PATCH hydration/entries/<uuid>/` miktarı veya zamanı düzeltir.
  `DELETE hydration/entries/<uuid>/` kaydı kaldırır ve 204 döner.
- `GET hydration/daily/?date=2026-01-01` günlük toplamı, o tarihte geçerli
  hedefi, kalan ve aşan miktarı, ham ve %100 ile sınırlı ilerlemeyi döndürür.
  Kayıtsız günün toplamı ve hedefi olmayan günün ilerlemesi `null` olur.
- `GET hydration/history/?range=30&aggregation=weekly` dönem toplamlarını
  ve seçimin tamamına ait `summary` alanını döndürür. Kayıt ve geçmiş listeleri
  `page`, `page_size`, `date` veya önceki bölümdeki tarih aralıklarını destekler.
- `GET analytics/charts/?metric=water_intake_ml&aggregation=monthly&range=365`
  grafik verisini döndürür. Geçmişte ve grafikte `daily`, `weekly`, `monthly`
  desteklenir. Haftalar pazartesi başlar. Tarihler Django'nun etkin saat
  diliminde değerlendirilir.

`daily_average_ml` toplam kayıtlı miktarın `recorded_days` sayısına bölümüdür.
`calendar_days` kapsanan takvim günlerini belirtir. Açık uçlu sorgularda
eksik başlangıç veya bitiş yerine ilk veya son kayıt günü kullanılır.
`days_with_goal` hedefi ve ölçümü olan günleri, `days_goal_reached` bunlar
içinde hedefine ulaşan günleri sayar. Kayıtsız günler sıfır kabul edilmez.

### Ek besin referansları

`GET nutrients/targets/?date=2026-01-01` ve `GET nutrients/summary/` günlük
planın profil ve diyet kontrollerini kullanır. Tarih verilmemişse bugün seçilir.
Her iki uç da `adjusted_calories` ve altı besin için `nutrients` döndürür.
Özet ayrıca `tracking_available`, `consumed`, `remaining` ve `status` bilgilerini içerir.

Yemek kaydı bağlanana kadar takip kullanılamaz ve tüketim ile kalan değerler
`null` kalır. İleride `NutrientProvider.daily_totals(user_id, day)` yalnızca
eksiksiz günlük toplamları Decimal olarak sağlamalıdır. Bir öğünün sodyum bilgisi
eksikse o günün sodyumu `null` ve durumu `unknown` kalır. Diğer eksiksiz
besinler bağımsız değerlendirilir. Bilinen sıfır, eksik veri anlamına gelmez.

[Su ve besin referansları ile karşılaştırma kuralları](docs/scientific-references.md#su-ve-ek-besinler)

## Mobil istemci için JSON sözleşmesi

- Profil ölçümleri, mutfak bütçesi, kilo geçmişi ve hesaplama ayarlarındaki
  Decimal alanları JSON metnidir. Snapshot içindeki Decimal değerleri de
  metindir ve sondaki sıfırlar atılır. Canlı enerji, plan, makro, ilerleme,
  grafik ve besin hesapları JSON sayısı döndürür. İstemcide alanın türüne
  göre ayrıştırın ve gösterim için yuvarlayın.
- Tarihler `YYYY-MM-DD`, öğün saatleri yerel `HH:MM:SS`, zaman damgaları
  ISO 8601 biçimindedir. Gün sınırı sunucunun etkin saat dilimine bağlıdır
  (mevcut imajda `America/Chicago`). Su kayıtlarında UTC veya açık ofset
  gönderin. Telefonun takvim günü ile sunucunun günü farklı olabilir.
- Eksik ölçümde `null` değerini sıfıra çevirmeyin. Boş listeler `[]` veya
  sayfalı yanıtta `results: []` olarak gelir. Kilo geçmişi sayfasızdır.
  Doğrulama hataları alan sözlüğü, `detail`, `non_field_errors` veya
  mesaj dizisi olabilir. 204 ve çıkıştaki 403 boş gövde dönebilir.
- [Aşama 4 denetimi ve kalan işler](docs/phase-4-audit.md)

## Aşama 5.7 — Kişisel tarif uyumluluğu

Mevcut kataloğu yükledikten sonra `docker compose exec api python manage.py migrate` ve
`docker compose exec api python manage.py review_ingredients` çalıştırın. İkinci komut mevcut değerlendirmeleri korur.
JWT ile `GET /api/v1/ingredients/{id}/allergens/?lang=tr` ve
`GET /api/v1/recipes/{id}/compatibility/?lang=en` kullanılabilir.
Zorunlu malzemeler her zaman dahildir. Tüm ekler için `include_optional=true`,
belirli ekler için `optional_positions=3,5` kullanın. Sonucu değişiklikten sonra yeniden çağırın.
`compatible` yalnızca kaydedilmiş kısıtlar ve bilinen içerik için geçerlidir.
Gıda güvenliği garantisi vermez. Güncel etiketi ve çapraz bulaşma riskini ayrıca kontrol edin.
[Kapsam ve ölçütler](docs/scientific-references.md#alerjenler)

## Aşama 5.8 — Tarif arama

JWT ile önce `GET /api/v1/recipes/filters/?lang=tr` çağrısından seçeneklerin kodlarını alın.
Örnek liste isteği:

```http
GET /api/v1/recipes/?search=tofu&max_calories=600&min_protein=25&max_total_minutes=30&compatible_only=true&ordering=-protein
```

`GET /api/v1/recipes/` ve `mine/` aynı filtreleri kullanır. Sayfa boyutu 10'dur.
`lang=tr|en` veya Accept-Language ile adları seçebilirsiniz. Arama iki dili birlikte tarar.
Filtreler birlikte uygulanır. Listeleri virgülle ayırın. En çok 20 benzersiz değer ve
400 karakter, tekil alanlarda en çok 100 karakter kullanın. Bayraklar `true` veya `false` alır.
Sınırlar dahildir. Tekrarlanan anahtarlar, çelişen sınırlar ve bilinmeyen parametreler HTTP 400 döndürür.

- Tarif için `meal_type,cuisine,category,tags,difficulty` aynı alan içinde herhangi bir seçimle eşleşir.
  `is_system=true` sistem tariflerini, `false` kendi tariflerinizi gösterir.
  `min_prep_minutes,max_prep_minutes,min_cook_minutes,max_cook_minutes,max_total_minutes` süreleri dakikayla sınırlar.
- `include_ingredients=12,34&match_mode=all` iki kimliği de arar. `any` bir tanesini yeterli bulur.
  `exclude_ingredients` listedeki herhangi bir kimliği içeren tarifi eler.
  `include_optional=false` varsayılandır. Opsiyonel satırlar malzeme aramasına, kimlik
  filtrelerine, porsiyon hesabına ve uyumluluğa yalnızca `include_optional=true` ile girer.
- Porsiyon başına enerji için `min_calories,max_calories` (kcal), besinler için
  `min_protein,max_protein,min_carbs,max_carbs,min_fat,max_fat,min_fiber,max_fiber` (g) kullanın.
  `max_sodium` mg, `max_saturated_fat` g alır. Eksik değerler sayısal filtreden geçmez.
  Besin filtreleri en çok 18 tam ve 60 kesir basamağı kabul eder. Porsiyon
  değerini doğrudan kullanacaksanız ondalık metni yuvarlamadan gönderin.
- `compatible_only=true` veya `use_profile_preferences=true` kayıtlı tercihleri uygular.
  Eksik profil, belirsizlik ve kesin ihlal sonuçtan çıkarılır. `diet_type`, `exclude_allergens`
  ve `special_diets` yalnızca bu isteğe kısıt ekler. Eklenen özel diyetler kesin uygulanır.
  Uyum kontrolü güncel etiket ve çapraz bulaşma kontrolünün yerini tutmaz.
- `equipment` listelenen tüm araçları gerektirir. `available_equipment_only` eldeki
  ekipmanın yeterliliğini denetler. Bilinmeyen envanterde sonuç çıkmaz. Bilinen boş
  envanterde araç gerektirmeyen tarifler kalır. `use_profile_time` ve `use_profile_skill`
  kullanıcıya ait süre sınırlarını ve beceri düzeyini uygular.
- `favorites_only,min_average_rating,min_rating_count,min_my_rating,previously_cooked,never_cooked,exclude_do_not_recommend`
  puan ve geçmiş filtreleridir. Genel puan ve oy sayısı tüm değerlendirmeleri kapsar.
- `ordering` için `relevance,name,total_minutes,calories,protein,average_rating,rating_count,times_cooked,created_at`
  değerlerinden birini kullanın. Başına `-` eklemek azalan sıralamayı seçer.
  Arama varsa en alakalı, yoksa yerelleştirilmiş ada göre ilk tarifler gelir.
  Eşitlikler artan kimlikle çözülür. Eksik değerler iki yönde de sonda yer alır.

## Aşama 6.1 — Kişisel mutfak envanteri

API imajını güncelledikten sonra `docker compose exec api python manage.py migrate`
ve `docker compose exec api python manage.py test inventory` çalıştırın.
Tüm isteklerde `Authorization: Bearer <access>` gerekir. Kullanıcı profili oluşturmadan
envantere kayıt yapılabilir. Önce `GET /api/v1/ingredients/?search=tomato` ile
malzemenin yerel `id` değerini alın. Örneklerdeki 12 yerine bu kimliği yazın.

| Yöntem ve yol | Davranış |
| --- | --- |
| GET /api/v1/inventory/storage-locations/?lang=tr | Beş konumun kodu ve TR/EN adları |
| GET /api/v1/inventory/ | Kendi kayıtlarınızı sayfalar |
| POST /api/v1/inventory/ | Tek kayıt oluşturur (201) |
| GET /api/v1/inventory/{id}/ | UUID ile kayıt detayı |
| PATCH /api/v1/inventory/{id}/ | Yalnızca gönderilen alanları değiştirir |
| DELETE /api/v1/inventory/{id}/ | Envanter satırını siler (204). Malzeme katalogda kalır. |
| GET /api/v1/inventory/summary/ | Tüm kişisel envanterin sayıları |
| POST /api/v1/inventory/bulk/ | Tek işlemde 1–100 satır ekler |

Tek kayıt örneği:

```json
{"ingredient_id":12,"storage_location":"refrigerator","quantity":"0.750","unit":"kg","note":"Açılmış paket"}
```

Yalnızca `ingredient_id` zorunludur. Konum belirtilmezse `other` seçilir.
Konum kodları `refrigerator`, `freezer`, `pantry`, `countertop`, `other`.
Miktarı atlamak veya `null` göndermek bilinmeyen miktarı temsil eder.
Sıfır bilinen bir miktardır. Bilinen miktarda birim zorunludur. Tarif malzemeleriyle
aynı birim kodlarını kullanın. Bilinmeyen miktarda birim boş bırakılabilir.
Miktar en fazla 8 tam, 6 kesir basamaklıdır. Ondalık yanıtlar metindir.
`note` en fazla 1.000 karakterdir. PATCH ile miktarı bilinmeyene çevirmek için
`{"quantity":null,"unit":""}` gönderebilirsiniz. Kaynak otomatik olarak `manual` atanır.
Kullanıcı, kaynak, UUID ve zaman damgaları istemciden kabul edilmez.

**Arama örneği:** `GET /api/v1/inventory/?search=domates&lang=tr&quantity_known=true&ordering=name&page=1&page_size=10`

- `search` Türkçe ve İngilizce adları, çevirileri ve alternatif adları tarar.
  Yanıt dili için `lang=tr|en` veya Accept-Language kullanın.
- `category` kategori slug'ını, `storage_location` konum kodunu alır.
  `quantity_known=true|false` sıfır ile bilinmeyen miktarı ayırır.
- `ordering` için `name,-name,added_at,-added_at` kullanılabilir.
  Varsayılan en yeni kayıttır. `page_size` 1–100 arasında, varsayılan 10'dur.
  Yanıtta `count,next,previous,results` yer alır.
- Özet `total_items,unique_ingredients,unknown_quantity_count,by_location` döndürür.
  Aynı malzemenin iki paketi iki kayıt ve bir benzersiz malzeme olarak sayılır.

**Toplu kayıt** için yeni bir işlem anahtarı üretin. Ağ hatasında aynı anahtarı
ve aynı satır sırasını koruyun. Aşağıdaki örnekte iki paket ayrı kaydedilir.

```http
POST /api/v1/inventory/bulk/
Content-Type: application/json
Authorization: Bearer <access>
Idempotency-Key: <bu-işlem-için-üretilen-uuid>

{"items":[{"ingredient_id":12,"storage_location":"pantry"},{"ingredient_id":12,"quantity":0,"unit":"g"}]}
```

İlk yanıt 201'dir. Aynı kullanıcının tekrarı 200 ve aynı UUID'lerle kayıtların
güncel hallerini döndürür. Aynı anahtarda farklı içerik veya silinmiş satır
409 verir. Eksik anahtar, geçersiz satır ya da geçersiz birim 400 verir.
Başka kullanıcıya ait kayıt 404, eksik veya geçersiz JWT 401 döndürür.
Tek bir satır bile geçersizse hiçbir kayıt eklenmez.

## Aşama 6.2 — Stok hareketleri ve minimum stok

Güncel API imajında `docker compose exec api python manage.py migrate` ve
`docker compose exec api python manage.py test inventory` çalıştırın.
Aşağıdaki yollar `/api/v1/inventory/` ile başlar ve JWT gerektirir.
`{id}` envanter satırının UUID'si, `{ingredient_id}` katalogdaki sayısal kimliktir.

| Yöntem ve yol | İşlev |
| --- | --- |
| GET, POST `{id}/movements/` | Partinin geçmişini okuyun veya yeni bir işlem ekleyin. |
| GET `movements/` | Kullanıcının tüm partilerindeki hareketleri okuyun. |
| GET `stock-summary/` | Malzeme bazında konumlar arası bakiyeleri ve eşikleri görün. |
| GET `low-stock/` | Yalnızca doğrulanabilen düşük ve tükenmiş stokları görün. |
| GET `thresholds/` | Kişisel eşikleri listeleyin. |
| GET, PUT, DELETE `thresholds/{ingredient_id}/` | Eşiği okuyun, oluşturun (201), değiştirin (200) veya kaldırın (204). |

Örnek: 1.000 g kayıtlı pirinçten 250 g tüketildiğinde 750 g kalır.

```http
POST /api/v1/inventory/{id}/movements/
Authorization: Bearer <access>
Content-Type: application/json
Idempotency-Key: <işleme-özel-uuid>

{"movement_type":"consumption","quantity":"250","unit":"g","description":"Akşam yemeği"}
```

Başarılı POST 201 ve değiştirilemeyen hareketi döndürür. `quantity` girişteki
miktardır. `previous_quantity`, `new_quantity`, bunlara ait birimler ve
`conversion` dönüşüm kanıtını ve son bakiyeyi gösterir. Hareket sonrası son
durum için parti detayını okuyun. İsteğe bağlı `occurred_at` alanına saat
dilimi içeren ISO 8601 zamanı gönderilebilir. Gelecek tarih kabul edilmez.
`created_at` sunucunun kayıt zamanıdır. Geri tarihli bir kayıt güncel bakiyeye
işlenir, eski hareketler yeniden yazılmaz.

| movement_type | İstek ve sonuç |
| --- | --- |
| `purchase` | Pozitif miktarı ekler. Örneğin 500 g + 1 kg = 1.500 g. |
| `consumption`, `waste` | Pozitif miktarı düşer. Açık oluşursa 400 döner. |
| `measurement` | Ölçülen mutlak miktarı kaydeder. Bilinmeyen miktarı belirlemek için kullanın. |
| `adjustment` | Mutlak yeni değeri kaydeder. `{"movement_type":"adjustment","quantity":null}` miktarı bilinmiyor yapar. |
| `unit_conversion` | Hedef `unit` ve gerekiyorsa `unit_system` gönderin. Miktarı sunucu hesaplar. |
| `initial`, `removal` | Ekleme ve silmede otomatik kaydedilir. İstemci bu türleri doğrudan yazamaz. |

Artış ve düşüşte birim belirtilmezse partinin birimi kullanılır. Bilinmeyen
stokla toplama veya çıkarma 400 döndürür. Sıfır stok kaydı listede kalır.
PATCH ile yalnızca birimi değiştirmek bakiyeyi dönüştürür. Birimle birlikte
miktar da verilirse dönüştürülmüş bakiye ile aynı olmalıdır. Farklı bir ölçüm
için ayrı bir düzeltme gönderin. Not ve konum değişikliği hareket üretmez.

`unit_system` değerleri `tr`, `us` ve `metric` olabilir. Örneğin
`{"movement_type":"unit_conversion","unit":"ml"}` bir yemek kaşığını
TR standardında 10, ABD standardında 15 ml olarak gösterir. Standardı
tanımlanmamış eski bir kaşık miktarı için önce fiziksel miktarı yeniden ölçün.
Malzemeye özgü doğrulanmış gram karşılığı olmayan ağırlık–hacim veya adet
dönüşümleri 400 verir. [Dönüşüm dayanakları](docs/scientific-references.md)

Geçmiş için `?ingredient_id=12&movement_type=waste&start_date=2026-07-01&end_date=2026-07-31&page=1&page_size=10`
örneğini kullanın. Tarih sınırları dahildir. Sonuçlar en yeni işlemden başlar.
Silinen kayıtların geçmişi eski UUID ile okunabilir. Hataları yeni bir
`adjustment` ile düzeltin. Geçmiş üzerinde PATCH veya DELETE yoktur.

Eşik örneği: `PUT thresholds/12/` gövdesi `{"quantity":"750","unit":"g"}`.
Özet ve düşük stok sorgularında `?ingredient_id=12&lang=tr` kullanılabilir.
`known_total` yalnızca ortak birime çevrilebilen bilinen miktarları ifade eder.
`unknown_lot_count` belirsiz partileri sayar. Uyumsuz gruplar ayrı `groups`
satırlarında kalır. 500 g ve 1 kg iki kayıt olarak korunur, toplam 1.500 g olur.
500 g ile bilinmeyen bir parti varsa bilinen ara toplam 500 g, durum `unknown` olur.
Tüm miktarlar sıfırsa `out_of_stock`, tam bakiye eşikten küçükse `low_stock`,
eşit veya üstündeyse `sufficient` döner. Eşiksiz tam pozitif stok yeterlidir.
Partisiz eşik veya eksik ve karşılaştırılamayan veriler `unknown` döndürür.

Yeni hareket, tekil POST, PATCH ve DELETE isteklerinde güvenli tekrar için
`Idempotency-Key` gönderin. Aynı işlemi aynı anahtar ve içerikle tekrarlamak ilk
HTTP sonucunu döndürür. Farklı işlem veya içerik 409 verir. Anahtar yoksa her
istek bağımsızdır. Bulk için anahtar halen zorunludur. 6.1'deki sıra, güncel
notlar ve silinmiş satırda 409 davranışı korunur. Bu sürümden itibaren bulk
tekrarında ilk miktar ve birim değerleri gösterilir. Güncel bakiye için GET kullanın.
Tarif pişirmek kendiliğinden stok, kalori, bildirim veya alışveriş işlemi başlatmaz.

## Aşama 6.3 — Parti tarihleri ve uygulama içi hatırlatmalar

API imajını güncelleyin. Önce `docker compose exec api python manage.py migrate`,
ardından `docker compose exec api python manage.py test inventory` çalıştırın.
Eski partilerin tarihleri boş kalır. Tarif miktarlarından, satın alma veya
açılış tarihinden raf ömrü türetilmez. Her parti ayrı UUID ile izlenir.

İsteklerde JWT kullanın. Aşağıdaki yolların başına `/api/v1/inventory/` ekleyin.
Dil seçimi için `?lang=tr`, `?lang=en` veya `Accept-Language` kullanabilirsiniz.
Takvim gününü dil seçimi değiştirmez.

| Yöntem | Yol | Kullanım |
| --- | --- | --- |
| GET | `expiring/?days=7` | Bugünden başlayarak 7. gün dahil, tarih sırasıyla partiler |
| GET | `expiration-summary/` | Yerel gün, tarih sınıflarındaki parti sayıları ve okunmamış bildirim sayısı |
| GET, PATCH | `reminder-preferences/` | Oturum sahibinin günleri, saat dilimi ve etkinlik ayarları |
| GET | `reminders/?unread_only=true` | Okunmamış uygulama içi hatırlatmalar |
| PATCH | `reminders/{id}/` | Bildirimin UUID'sine `{"is_read":true}` veya `{"is_read":false}` gönderin |

### Tarih girişi

Tekil POST, PATCH ve bulk içindeki her satır aşağıdaki alanları destekler.
Yeni parti için önceki aşamadaki `ingredient_id` zorunludur. Örnek PATCH gövdesi:

```json
{
  "purchased_date": "2026-12-15",
  "opened_date": "2026-12-17",
  "expiration_date": "2027-01-05",
  "expiration_type": "use_by",
  "expiration_date_source": "product_label",
  "manufacturer_storage_instructions": "Etiketteki saklama talimatını buraya girin."
}
```

- Tarihler `YYYY-MM-DD` veya `null` alır. Açılma satın almadan önce olamaz.
  Satın alma ve açılma için gelecekteki tarihler reddedilir. Tarih silmek için
  `{"expiration_date":null}` gönderin. Üretici notu en çok 2.000 karakterdir.
- Tür kodları `use_by` (STT), `best_before` (TETT) ve `unknown`.
  Kaynak kodları `product_label`, `manual_estimate` ve `unknown`.
  Tarihi değiştirirken kaynağı da doğrulayın. Yeni tarih kaynaksız girilirse
  kaynak `unknown` olur. Malzeme değiştirilirse eski etiket alanları yeni ürüne taşınmaz.
- GET yanıtındaki `days_remaining` dün için −1, bugün için 0, yarın için 1,
  bilinmeyen tarih için null olur. `expiration_status` değerleri `expired`,
  `expires_today`, `expiring_soon` (1–7), `upcoming` (8 ve sonrası) ve `unknown`.
  `expiration_warning` ve `expiration_type_label` seçili dilde döner.
- STT geçmişse tüketmeyin. TETT geçmişse kalite, ambalaj ve saklama koşulları
  kontrol edilmelidir. Her ikisi de otomatik öneriden çıkarılır. Bilinmeyen
  veya tahmini tarih için etiket doğrulanmalıdır. Tarih tek başına güvenlik
  garantisi sağlamaz. [Kaynaklar ve sınırlar](docs/scientific-references.md#etiket-tarihleri)

### Filtreler ve sayımlar

`expiring/` varsayılan olarak bugün ve sonraki yedi günle sınırlıdır.
Örneğin `expiring/?expiration_status=expired&expiration_type=best_before` ile
geçmiş TETT kayıtlarına, `expiring/?expiration_status=unknown` ile tarihsiz
partilere ulaşabilirsiniz. Açık durum filtresi varsayılan pencereyi kaldırır.
`days=0..365` gönderilirse bugün ile seçilen gün arasındaki kayıtlar alınır.
`expiration_status`, `expiration_type` ve `storage_location` liste, tarih özeti ve
hatırlatmalarda kullanılabilir. Hatırlatmalarda ayrıca `ingredient_id`,
`reminder_type` ve `unread_only` vardır. Liste yanıtları `page` ve
`page_size` (1–100) kabul eder. Normal envanter listesinde sıfır stok da görülebilir.

Tarih özeti `local_date`, `expired_count`, `expires_today_count`,
`expiring_soon_count`, `upcoming_count`, `unknown_count` ve
`unread_reminder_count` döndürür. Aynı malzemeye ait iki parti iki kez sayılır.
Bilinmeyen miktarlı aktif partiler dahil edilir. Sıfır stok, silinen parti
ve pasif katalog kaydı tarih listesine ve yeni hatırlatmalara girmez.

### Yerel gün ve hatırlatma üretimi

Uygulamada kullanıcının IANA saat dilimini `PATCH reminder-preferences/`
ile gönderin. Örnek aşağıdadır. Varsayılan bildirimler 7, 3, 1 gün önce ve
aynı gündür. Geçmiş tarih bildirimi istenirse `notify_expired` açılır.

```json
{"enabled":true,"days_before":[7,3,1],"same_day":true,"notify_expired":false,"timezone":"Europe/Istanbul"}
```

`days_before` en çok 365 gün öncesine izin verir. 0, `same_day=true` anlamına
gelir. `[]` erken bildirimleri, `enabled=false` bütün yeni bildirimleri kapatır.
Saat dilimi belirtilmemişse sunucunun etkin Django saat dilimi kullanılır.
Saat dilimini profil açmadan da kullanıcı bazında güncelleyebilirsiniz.

```powershell
docker compose exec api python manage.py generate_expiration_reminders
docker compose exec api python manage.py generate_expiration_reminders --user-id <kullanıcı-uuid>
```

Komutu bildirim üretmek istediğinizde çalıştırın. Aynı gün birden fazla kez
çalıştırmak güvenlidir. Geçen tarih için bildirim açıksa etiket başına bir defa
uyarı oluşturulur. GET yalnızca mevcut uyarıları okur. Okuma durumunu PATCH
ile değiştirmek yeniden bildirim üretmez. Veriyi düzeltmek eski bekleyen
hatırlatmayı kaldırır. Yeni güne uygun bildirim bir sonraki komutta oluşturulur.
Bildirimler yalnızca uygulama içindedir. Dış servis veya zamanlayıcı kurulmaz.

Tarihi geçen parti silinmez, miktarı korunur. Kullanıcı atığı mevcut
`POST {id}/movements/` isteğiyle, örneğin `{"movement_type":"waste","quantity":"100","unit":"g"}`
ile kaydeder. Üretim komutu ve tarih alanı güncellemesi tüketim veya kalori kaydı oluşturmaz.

## Faz 6.4 — Envanterle tarif karşılaştırma

JWT ile giriş yaptıktan sonra listeyi veya tek bir tarifi sorgulayın.

- `GET /api/v1/recipes/available/?servings=2&min_match_percentage=50&ordering=-max_servings&lang=tr&page=1`
- `GET /api/v1/recipes/{id}/availability/?servings=3&optional_positions=2,4&unit_system=us&lang=en`

`servings` 1–20 arasındadır. Belirtilmezse önce profil, ardından tarif porsiyonu
kullanılır. `include_optional=true` tüm isteğe bağlı satırları seçer. Tek tarifte
`optional_positions` ile belirli satırlar seçilebilir. İki seçimi birlikte kullanmayın.

Liste, tarif arama filtrelerini destekler. `fully_available_only=true` fiziksel
miktarı yeterli tarifleri getirir. `compatible_only=true` beslenme, mutfak ve
öneri tercihlerini denetler. `max_missing_ingredients` evde bulunmayan benzersiz
malzemeleri sınırlar. `min_match_percentage` 0–100 arasındadır. `ordering` için
`ingredient_coverage_percentage`, `presence_percentage`, `max_servings`,
`missing_ingredient_count`, `sufficient_ingredient_count` veya keşif sıralamaları
kullanılabilir. Azalan sıra için başına `-` koyun.

`ingredients` altında ihtiyaç, stok, açık ve parti ayrıntıları bulunur. İki
kişiye 300 g gereken malzemeden 200 g varsa açık 100 g olur. 900 g ile en çok
6 kişilik yemek hazırlanabilir. `max_servings_uncertain=true` ise sayı doğrulanabilen
alt sınırdır. `date_eligible` tarih kontrolünü geçen partilerle hesabı tekrarlar.
`usage_plan` uygun partilerden karşılanabilen kısmı gösterir.
`eligible_for_auto_recommendation` ayrıca kesin kullanıcı kısıtlarını dikkate alır.
Bu istekler stok miktarını değiştirmez ve tüketim kaydı oluşturmaz.

## Faz 6.5 — Akıllı alışveriş listesi

Django API imajını güncelleyin ve yalnız alışveriş migration'ını uygulayın.

```powershell
docker compose build api
docker compose run --rm -T --no-deps api python manage.py migrate shopping
docker compose up -d --no-deps api
docker compose exec -T api python manage.py test shopping
```

### Listeler ve kalemler

Tüm isteklerde `Authorization: Bearer <access>` kullanılır. Kök adres
`/api/v1/shopping/lists/`. Aşağıdaki göreli yollar liste UUID'siyle başlar.

| İstek | Kullanım |
| --- | --- |
| GET, POST kök adres | Listeleri getir veya `{"name":"Hafta sonu","description":"İki kişi"}` ile oluştur. |
| GET, PATCH, DELETE `{id}/` | Ayrıntı, ad/açıklama/durum güncelleme veya geçmişi koruyarak kaldırma. |
| GET, POST `{id}/items/` | Kalemleri sayfala veya elle kalem ekle. |
| PATCH, DELETE `{id}/items/{item_id}/` | Notu, ihtiyacı veya satın almayı düzenle, kalemi kaldır. |
| POST `{id}/from-recipes/` | Seçili tariflerin ortak ihtiyacını hesapla. |
| POST `{id}/from-low-stock/` | Kullanıcının minimum stok hedeflerini hesaba kat. |
| POST `{id}/transfer/` | Satın alınan miktarın tamamını veya bir bölümünü yeni stok partilerine aktar. |

`active` düzenlenebilir. `completed` listesinde satın alınmış ürünler aktarılabilir.
`archived` listesini düzenlemek için tekrar `active` yapın. Durum değişikliği stok yazmaz.
`lang=tr|en` veya Accept-Language adları yerelleştirir. `page` ve `page_size` (1–100)
ile sayfalayın. Listelerde `status`, `search`, `ordering=-updated_at`, kalemlerde
`source`, `checked`, `category`, `search`, `ordering=name` ve `group_by=category`
desteklenir. Gruplar geçerli sayfadaki kalemleri içerir.

Manuel örnek: `{"ingredient_id":42,"required_quantity":"500","unit":"g","merge":true}`.
Örnek kimlikleri katalogdan seçin. Bilinmeyen ihtiyaç için miktarı atlayın veya
`null` gönderin. `merge` yalnız aynı not ve kimliğe sahip, satın alınmamış, miktarı
bilinen uyumlu manuel satırları birleştirir. Ölçü standardı belirsizse `unit_system`
gönderin. `note` kullanıcıya özeldir.

### Önizleme, yenileme ve onay

Üç hesaplama/aktarım isteği varsayılan olarak önizlemedir. Yazmak için aynı
isteği `"confirm":true` ile gönderin. Önizlemenin `preview_token` değerini gönderirseniz
değişen sonuç veya liste sürümü için 409 alırsınız. Yeniden önizleyin.
Yazma isteklerinde `Idempotency-Key` kullanabilirsiniz. Onaylı stok aktarımında
zorunludur. Her yeni işlem için ayrı anahtar, ağ tekrarı için aynı anahtar ve
aynı gövdeyi kullanın. Anahtarı farklı veriyle kullanmak 409 döndürür.

```json
{
  "recipes": [
    {"recipe_id":"<uuid-a>", "servings":2, "optional_positions":[3], "unit_system":"tr"},
    {"recipe_id":"<uuid-b>", "servings":4, "include_optional":true}
  ]
}
```

Tarifler kimlikleriyle güncellenir. `replace:true` seçimi değiştirir.
`from-low-stock/` için `{}` tüm güncel eşikleri, `{"ingredient_ids":[42]}`
belirli eşikleri seçer. `ingredient_ids:[]` eşik seçimini temizler. Her iki işlem
de listenin tüm otomatik kaynaklarını birlikte hesaplar. `calculation` tarif
satırlarını, eşiği, kullanılabilir stoku ve kontrol gereken partileri gösterir.
İhtiyaç, tariflerin toplamı ve minimum stoktan büyük olanı esas alır. 300 g ve
400 g ihtiyaç, 600 g eşik ve 200 g kullanılabilir stok için sonuç 500 g'dır.
`required_quantity:null` ise belirsiz miktarı veya birimi kontrol edin.
`compatibility` kullanıcı kısıtlarını bildirir.

### Satın alma ve envanter

`PATCH` ile `{"purchased_quantity":"600"}` toplam satın alınan miktarı ayarlar.
1.000 g ihtiyaçta `pending_quantity` 400 g olur. `checked:true` ölçülü kalemin
tam alımını, `checked:false` aktarım öncesi geri almayı sağlar. İşaretleme stok
eklemez. Bilinmeyen alımın aktarımı için önce miktarı ve birimi girin.

```json
{
  "items": [{
    "item_id":"<item-uuid>", "quantity":"200", "unit":"g",
    "storage_location":"pantry", "purchased_date":"2026-12-28",
    "expiration_type":"best_before", "expiration_date":"2027-05-01",
    "expiration_date_source":"product_label"
  }]
}
```

Örnekteki tarih ve türü kendi ürün etiketinizle değiştirin. Tarih bilgilerini
bilmiyorsanız son üç alanı atlayın. Her satır yeni bir parti açar. 600 g alımdan
200 g aktarınca `transferable_quantity` 400 g kalır. Yanıt parti ve stok hareketi
kimliklerini içerir. Ayrıntılar için [mimari belgeye](docs/architecture.md) bakın.

## Faz 6.6 — Pişirme ve mutfak stoğu

Alışveriş aktarımından gelen partiler dahil tüm işlemler kullanıcının kendi
envanterine uygulanır. JWT ve `Content-Type: application/json` kullanın.
Dil için `?lang=tr`, `?lang=en` veya Accept-Language gönderin.

```powershell
docker compose build api
docker compose run --rm -T --no-deps api python manage.py migrate recipes
docker compose up -d --no-deps api
docker compose exec -T api python manage.py test recipes.test_cooking
```

### Hangi isteği kullanmalıyım?

Aşağıdaki yolların başına `/api/v1/recipes/` ekleyin. Tüm işlemler POST kullanır.

| İhtiyaç | Yol |
| --- | --- |
| Yalnız geçmişe kaydet | `{recipe_id}/cook/` |
| Yeni kayıt için stok planını gör | `{recipe_id}/cook/preview/` |
| Yeni kayıt oluştur ve stok düş | `{recipe_id}/cook/confirm/` |
| Kayıtlı pişirme için önizle | `cooking-history/{event_id}/stock/preview/` |
| Aynı geçmiş kaydına stok düşümü ekle | `cooking-history/{event_id}/stock/confirm/` |
| Stok düşümünü düzelt | `cooking-history/{event_id}/stock/reverse/` |

Önizleme örneği. Kimlikleri kendi tarif ve parti kimliklerinizle değiştirin.

```json
{
  "servings": 4,
  "unit_system": "us",
  "optional_positions": [3],
  "usage": [
    {"ingredient_id": 42, "quantity": "200", "unit": "g", "lot_ids": ["<lot-uuid>"]},
    {"ingredient_id": 57, "skip": true}
  ]
}
```

- Tarifin varsayılanları için `{}` gönderin. Yeni pişirmede 1–20 kişilik istek,
  profil ve tarif sırası izlenir. Geçmişteki olaya stok eklenirken kayıtlı porsiyon
  kullanılır. `include_optional:true` ile tüm opsiyonelleri veya `optional_positions`
  ile belirli satırları seçin.
- Aynı malzemenin satırları toplanır. `usage` içindeki miktar seçili malzemenin
  tüm porsiyonlar için gerçekte kullanılan toplamıdır. `lot_ids` listeyi sınırlar,
  uygun partiler arasında önce son tarihi en yakın olan kullanılır. `skip:true`
  o malzemeden stok düşmez. Düzeltme yaptığınızda yeniden önizleyin.
- `ingredients` içinde tarif ihtiyacı, gerçek kullanım hedefi, mevcut, düşülebilen
  ve eksik miktarlar ile tarih uyarıları bulunur. `usage_plan` her partinin önceki
  ve sonraki bakiyesini kendi biriminde gösterir. Örneğin 500 g partiden 200 g
  kullanılırsa kalan 300 g'dır. Bilinmeyen miktarda veya doğrulanamayan dönüşümde
  ilgili parti dışarıda kalır. Son tüketim veya tavsiye edilen tüketim tarihi geçmiş
  partiler, belirsiz tarihler ve manuel tahminler otomatik plana katılmaz.
- `compatibility_status`, `restriction_reasons` ve `warnings` alanlarını inceleyin.
  Kısıt kontrolü seçilen tarif satırlarına dayanır. Miktar düzenlemesi alerjen
  kanıtını ortadan kaldırmaz. Stok planı güvenli tüketim garantisi vermez.

### Açık onay ve geri alma

Önizleme stok ayırmaz. `can_confirm` doğruysa kullanıcıya düşülecek **partileri ve
miktarları** gösterin. Eksik malzeme varsa onay sadece planda görülen kısmı düşer.
Uygun parti yoksa geçmiş kaydı için eski `cook/` yolunu kullanın.

Onay isteğinde aynı gövdeyi, dili ve seçenekleri koruyun. Gövdeye
`"confirm":true` ve `"preview_token":"<önizlemeden gelen değer>"` ekleyin.
`Idempotency-Key` başlığında her işlem için benzersiz, en fazla 128 karakterlik
bir anahtar gönderin. Onay anahtarını yalnız aynı isteğin ağ tekrarında kullanın.
Önizleme 15 dakika geçerlidir. Değişmiş stok veya süresi dolmuş önizleme için
409 alınırsa yeni önizleme ve yeni kullanıcı onayı gerekir.

`GET cooking-history/{event_id}/` yanıtındaki `stock_update_status` alanı
`not_applied`, `applied` veya `reversed` değerini alır. `stock_update` kullanıldığı andaki
tarif satırlarını, gerçek miktarları, parti ve hareket kimliklerini saklar.
Geçmişi düzenlemek veya silmek stok hareketi oluşturmaz.

Geri alma için yeni bir `Idempotency-Key` ve yalnız `{"confirm":true}` gönderin.
Orijinal hareketler korunur. Silinmiş, değişmiş, tarihi geçmiş veya güvenle
doğrulanamayan parti varsa işlem tüm partiler için 409 ile durur. Silinen bir
geçmiş kaydında da orijinal olay kimliğiyle geri alma istenebilir. Bu işlem
envanteri düzeltir. Pişirme sayısını değiştirmez. Kalori ve makro kaydı ayrı tutulur.
