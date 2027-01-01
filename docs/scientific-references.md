# SmartChef enerji tahminleri

## Tarif besin hesabı

[FoodData Central](https://fdc.nal.usda.gov/) ve
[USDA SR Legacy](https://fdc.nal.usda.gov/data-documentation.html#sr-legacy)
kaynakları `usda-fdc` ve `usda-sr-legacy` kodlarıyla izlenir.
[Katalog eşlemeleri](food-data-sources.md) ile aynı 24 alan kullanılır.
Satırın doğrudan bağlı olduğu hazırlama durumunda 100 g başına değer,
satır gramıyla çarpılıp 100'e bölünür. Enerji USDA kaydından gelir.
Tarifin özgün toplamı hedef kişi sayısıyla çarpılıp başlangıç kişi
sayısına bölünür. Kişi başı sonuç özgün toplamın başlangıç kişi sayısına
bölümüdür. Decimal hesaplama hassasiyeti 60 anlamlı basamaktır.

100 g temeli seçilen bileşenlerin tarife girdikleri hallerdeki karışımıdır.
Pişmiş pirinç kendi pişmiş kaydını kullanır. Nihai yemek ağırlığı, su veya
vitamin kaybı ve yağ emilimi tahmin edilmez. Eksik gramda toplam ağırlık
ve 100 g sonuçları null olur. Bilinen ağırlıkta eksik besin yalnızca o
alanı etkiler. `complete` tüm satırların bilindiğini, `partial` bazı
satırların bilindiğini, `unavailable` hiçbirinin bilinmediğini gösterir.
Kapsam satır sayısına dayanır. Ölçülmüş sıfır bilinen değerdir.

Hedef yüzdesi bir porsiyonun tam değeri × 100 / pozitif hedeftir.
Minimum için alt sınıra, maksimum için üst sınıra göre oran verilir.
Katı sınırda eşitlik sınırın altında kalmaz. Günlük makro aralığı
mevcut AMDR ve gram başına enerji katsayılarıyla günlük enerjinin payı
olarak gösterilir. Bilinmeyen miktar veya hedefsiz alanda yüzde null kalır.
Bu karşılaştırmalar günlük tüketim veya kalan bütçe değildir.

20 tarifte enerji ve üç makro tamdır. [Alan ve tarif bazında kapsam](nutrition-coverage.md)
ilave şekerin kaynakta bulunmamasını ve kuru yulaf eşleştirmesini açıklar.

Bağımsız kontrol için Nisan 2018 arşivinin food_nutrient.csv dosyasındaki
1008, 1003, 1005 ve 1004 kodları kullanıldı. Malzeme miktarları ve
kaynak değerleri `recipes/test_nutrition.py` içinde sabittir.
İki kişilik tariflerde her sütunun gramla ağırlıklandırılmış toplamı
200'e bölündü. Servis üç kişiye ölçeklendiğinde aynı kişi başı değerleri verdi.

| Kişi başı | kcal | Protein g | Karbonhidrat g | Yağ g |
|---|---:|---:|---:|---:|
| Menemen | 242,36 | 14,5714 | 10,8694 | 16,0189 |
| Pepper Tofu | 534,52 | 35,9087 | 53,02725 | 22,40815 |
| Mercimek Çorbası | 306,95 | 16,26975 | 48,1665 | 6,5545 |

## Porsiyon ve ölçü dönüşümü

SmartChef her satır için orijinal miktarı hedef kişi sayısıyla çarpar ve
orijinal kişi sayısına böler. Decimal hassasiyeti 50 anlamlı basamaktır.
Devirli oranlarda görünen katsayı tekrar kullanılmaz. Gösterim en fazla
üç ondalığa yuvarlanır, sıfıra düşen küçük değerlerde hassasiyet korunur.
Adet, dilim ve diş için tam çeyrekler ¼, ½ ve ¾ biçiminde gösterilir.

| Ölçü (ml) | us | tr | metric |
|---|---:|---:|---:|
| tsp | 5 | 2,5 | 5 |
| dessert_tsp | 5 | 5 | 5 |
| tbsp | 15 | 10 | 15 |
| tea_glass | 100 | 100 | 100 |
| water_glass | 200 | 200 | 200 |
| cup | 240 | 240 | 250 |

ABD profili [NIST mutfak karşılıklarını](https://www.nist.gov/pml/owm/metric-si/metric-kitchen/metric-kitchen-cooking-measurement-equivalencies)
kullanır (`nist-kitchen`). [Dr. Oetker Türkiye](https://www.droetker.com.tr/fikir/dengeli-beslenme/olcu-tablosu)
bardakları ve Türk yemek ve tatlı kaşıklarını (`tr-kitchen`),
[Lezzet](https://www.lezzet.com.tr/p/mutfak-olculeri) Türk çay kaşığını
(`tr-spoon`) açıklar. Ev ölçüleri değişebilir. Türk profilinde cup
ayrı bir ABD ölçüsüdür. Metric profili için 250 ml bir ürün varsayımıdır.
1 kg = 1000 g, 1 g = 1000 mg, 1 L = 100 cl = 1000 ml.

Tarif satırında verilen gram, satırın tamamı için yazar beyanı olarak
önceliklidir. Eski satırlarda bağımsız doğrulama bilgisi yoktur. Ardından
metrik kütle ve [USDA SR Legacy](food-data-sources.md) porsiyonları gelir.
`recipes/usda_portions.csv` Nisan 2018 food_portion.csv tablosundan
alınmıştır. FDC kimliği, porsiyon kimliği, miktar, birim ve gram ağırlığı
373 satırda arşivle karşılaştırıldı. 600 kaydın 247'sinde seçili ölçü vardır.
İki özel ölçü dışında miktarı 1 olan, ek açıklama veya dipnot içermeyen tekil ölçüler
kullanılır. Kaynak, sürüm, veri türü ve FDC kimliği eşleşmelidir.
Çiğ ve pişmiş kayıtlar aynı isim üzerinden bağlanmaz.

USDA kaşık ve cup karşılıkları yalnızca aynı nominal hacim için kullanılır.
1 ml başına doğrudan gram değeri olan tek kayıt 174158 numaralı sudur.
Bu yoğunluk başka gıdaya aktarılmaz. Boyutsuz yumurta için büyük yumurta
ağırlığı seçilmez. Süt için cup değerinden ml başına gram türetilmez.
Tüm miktarlar girdi ağırlığıdır. Su kaybı ve pişirme verimi hesaba katılmaz.

### Süt ve yumurta için kaynak kontrolü

Dört satırda da FDC bağlantısı doğruydu. SR Legacy Nisan 2018 arşivindeki
food_portion.csv dosyasında ölçü niteleyicileri önceki seçim dışında kalmıştı.

- [Tam yağlı süt](https://fdc.nal.usda.gov/food-details/172217/nutrients)
  %3,25 yağlı, A ve D vitamini eklenmemiş üründür. Porsiyon 90103,
  1 ABD sıvı onsu için 30,5 g verir. [NIST Handbook 130](https://www.nist.gov/system/files/documents/2025/12/23/2026_HB130-IV_A_UPLR-20251215.pdf#page=42)
  karşılığı yaklaşık 29,5735 ml'dir. Muzlu Yulaf için 400 × 30,5 / 29,5735
  ≈ 412,53 g, Muzlu Chia Kupası için 300 × 30,5 / 29,5735 ≈ 309,40 g.
  Yalnız bu kimlikte ml, cl ve L için uygulanır. Kaynak kodları
  `fdc-whole-milk` ve `nist-us-fl-oz`. Sonuç yaklaşık olarak etiketlenir.
- [Çiğ bütün yumurta](https://fdc.nal.usda.gov/food-details/171287/nutrients)
  için porsiyon 88374 büyük boyun kabuksuz yenilebilir kısmını 50 g verir
  (`fdc-egg-large`). Küçük, orta, ekstra büyük ve jumbo sırasıyla 38, 44,
  56 ve 63 g'dır. Menemen ve ıspanaklı yumurtada artık dört büyük boy
  yumurta (200 g) açıkça belirtilir. Boyutsuz `piece` için gram bilinmez.

20 sistem tarifinin 110 satırında 98 tarif gramı, 8 su, 2 süt ve 2 büyük
yumurta dönüşümü vardır. 353 besin kaydı seçili tablonun dışında kalır.
Bir kayıtta tek ölçü bulunması tüm birimleri dönüştürebileceği anlamına gelmez.

`energy-1.0` sürümünde W güncel vücut ağırlığı (kg), H boy (cm), A tamamlanmış
yaş (yıl) anlamına gelir. Bütün sonuçlar kcal/gün birimindedir. Örneklerde
23 yaşında, 178 cm boyunda, 85 kg ağırlığında, `male` ve `light` değerlerini
kullanan tek bir profil ele alınır.

## DRI 2023 ile günlük enerji gereksinimi (EER)

Varsayılan yöntem `dri_2023`, yetişkinin günlük enerji gereksinimini tahmin eder.
[National Academies of Sciences, Engineering, and Medicine (2023), Dietary Reference
Intakes for Energy](https://www.nationalacademies.org/read/26818/chapter/1),
The National Academies Press, Washington, DC, [DOI 10.17226/26818](https://doi.org/10.17226/26818)
bu yöntemin temel kaynağıdır. Kaynak kodu `dri-2023` olarak saklanır.

Sekiz denklem [Health Canada yetişkin tablosuyla](https://www.canada.ca/en/health-canada/services/food-nutrition/healthy-eating/dietary-reference-intakes/tables/equations-estimate-energy-requirement.html)
karşılaştırıldı. Bu kaynağın kodu `health-canada-eer`. Sayfadaki 19 Kasım 2025
tarihinin ilk yayın tarihi olduğu doğrulanamadı. Yayın yılı ve DOI boş bırakıldı.

| Profil | DRI kategorisi | EER (kcal/gün) |
|---|---|---|
| male | inactive | 753.07 − 10.83A + 6.50H + 14.10W |
| male | low_active | 581.47 − 10.83A + 8.30H + 14.94W |
| male | active | 1004.82 − 10.83A + 6.52H + 15.91W |
| male | very_active | −517.88 − 10.83A + 15.61H + 19.11W |
| female | inactive | 584.90 − 7.01A + 5.72H + 11.71W |
| female | low_active | 575.77 − 7.01A + 6.60H + 12.14W |
| female | active | 710.25 − 7.01A + 6.54H + 12.34W |
| female | very_active | 511.83 − 7.01A + 9.07H + 12.56W |

Örnek profil için `light` düzeyi `low_active` kategorisine eşlenir.
581.47 − 10.83 × 23 + 8.30 × 178 + 14.94 × 85 = **3079.68 kcal/gün**.

Bu tabloda 19 yaş ve üzeri yetişkinlerin standart denklemleri kullanılır.
Gebelik ve emzirme için ayrı denklemler gerekir. Profil bu durumları
kaydetmediğinden API her yanıtta uyarı verir. Aktivite sınıfının hatalı seçilmesi
tahmini etkiler. SmartChef fiziksel aktivite düzeyini (PAL) doğrudan ölçmez.

## Mifflin–St Jeor ile dinlenme enerji harcaması (REE)

[Mifflin MD, St Jeor ST, Hill LA, Scott BJ, Daugherty SA, Koh YO (1990)](https://pubmed.ncbi.nlm.nih.gov/2305711/).
*A new predictive equation for resting energy expenditure in healthy individuals*.
The American Journal of Clinical Nutrition, 51(2), 241–247.
[DOI 10.1093/ajcn/51.2.241](https://doi.org/10.1093/ajcn/51.2.241).
Kaynak kodu `mifflin-1990`. Yayıncı alanı [güncel makale kaydındaki](https://www.sciencedirect.com/science/article/pii/S0002916523166986)
Elsevier bilgisini kullanır.

Makaledeki sadeleştirilmiş denklemler dinlenme sırasındaki harcamayı tahmin eder.
Çalışma 19–78 yaş arası 498 sağlıklı katılımcıya dayanır. 78 yaş üzerinde
kullanım için API ayrıca uyarı döndürür.

- `male` için REE = 10W + 6.25H − 5A + 5
- `female` için REE = 10W + 6.25H − 5A − 161

Örnek profil için 10 × 85 + 6.25 × 178 − 5 × 23 + 5 = **1852.5 kcal/gün**.

## Aktivite çarpanıyla toplam günlük enerji harcaması (TDEE)

`mifflin_activity` aynı yetişkin grubunda alternatif bir günlük harcama tahmini
üretir. TDEE = REE × aktivite çarpanı. [Mifflin çalışması](https://pubmed.ncbi.nlm.nih.gov/2305711/)
yalnızca REE adımının kaynağıdır. Aşağıdaki iki sütun da SmartChef varsayımıdır.
Çarpanlar yaklaşık değerlerdir ve kişinin gün içindeki etkinliğini tam yansıtmayabilir.

| Profil aktivitesi | SmartChef DRI eşleştirmesi | SmartChef çarpanı |
|---|---|---|
| sedentary | inactive | 1.20 |
| light | low_active | 1.375 |
| moderate | active | 1.55 |
| active | active | 1.725 |
| very_active | very_active | 1.90 |

Örnek profil için 1852.5 × 1.375 = **2547.1875 kcal/gün**.
İki günlük tahmin arasındaki mutlak fark |3079.68 − 2547.1875| = **532.4925 kcal/gün**.
Bu değer yalnızca yöntemleri karşılaştırır.

## Girdi kontrolleri ve yorumlama

SmartChef otomatik hesaplamayı 19–120 yaş, 100–250 cm ve 25–350 kg ile sınırlar.
Ayrıca W / (H / 100)² değeri 10–90 dışında kalırsa veya bir tahmin pozitif
çıkmazsa girdilerin kontrol edilmesini ister. Bu yazılım sınırları yanlış
birim veya yazım hatalarını yakalamaya yöneliktir. Klinik eşik olarak kullanılamaz
ve bazı gerçek ölçümleri dışarıda bırakabilir. `unspecified` için denklem seçilmez.
Öğün sayısı ve kişi sayısı kişisel sonucu değiştirmez. Ara işlemler Decimal
ile yapılır. Sonuçlar bireysel ölçüm veya tıbbi öneri yerine geçmez.

## Kaynakların izlenmesi

Yeni bilimsel hesaplamalarda kaynakları `ScientificReference` tablosuna veri
migration'ı ile ekleyin. Doğrulanamayan alanları boş bırakın. Sonuçların
`reference_slugs` alanında ilgili kayıtları ayrı ayrı belirtin. Yöntem veya
varsayım değiştiğinde `formula_version` değerini, bu belgeyi ve bağımsız örnek
testlerini birlikte güncelleyin.

## Günlük kalori hedefi (`calorie-target-1.0`)

E, `energy-1.0` servisinin seçtiği günlük enerji tahminidir. Otomatik hedef
T = E × (1 + r) olarak hesaplanır. Aşağıdaki oranlar SmartChef ürün tercihleridir.
Kaynaklar her kullanıcı için bu yüzdelerin uygun olduğunu göstermez.

| Hedef | r | E = 2500 kcal/gün için T | Otomatik makro profili |
|---|---:|---:|---|
| lose_weight | −%10 | 2250 | balanced |
| maintain | %0 | 2500 | balanced |
| gain_weight | +%10 | 2750 | balanced |
| build_muscle | +%5 | 2625 | high_protein |

Manuel modda T doğrudan kullanıcının girdiği günlük değerdir. İki modda da
`adjustment_kcal` = T − E. Manuel moddaki yüzde fark 100 × (T − E) / E
ile açıklanır. GET sonuçları kaydetmez. Profil, tercih veya ayar yazımı
ve manuel kayıt sırasında hesaplanan hedef geçmiş snapshot'ında saklanabilir.

### Kaynakların kapsamı ve ürün kontrolleri

- [NICE NG246, Overweight and obesity management (2025)](https://www.nice.org.uk/guidance/ng246)
  ve [öneri 1.16.8](https://www.nice.org.uk/guidance/ng246/resources/overweight-and-obesity-management-pdf-66143959958725#page=76)
  düşük enerjili diyetlerde (800–1200 kcal/gün) uzman desteği ve kapsamlı bir
  yaklaşım öngörür. SmartChef, kendi kapsamı gereği günlük 1200,01–6000 kcal
  dışındaki hedefleri reddeder. Bu aralık içinde kalmak güvenlik garantisi vermez.
- [NHS, Healthy ways to gain weight](https://www.nhs.uk/live-well/healthy-weight/managing-your-weight/healthy-ways-to-gain-weight/)
  yetişkinlerde kademeli kilo alımını ele alır. NHS sayfasındaki son inceleme
  tarihi ilk yayın yılı olarak kaydedilmedi.
- [Slater GJ, Dieter BP, Marsh DJ, Helms ER, Shaw G, Iraki J (2019)](https://doi.org/10.3389/fnut.2019.00131),
  *Frontiers in Nutrition* 6:131. Direnç antrenmanı bağlamında kas gelişimi için
  ideal enerji fazlası belirsizdir. +%5 oranı bu derlemenin bulgusu değildir.

SmartChef otomatik kilo değişimini 19–78 yaşla sınırlar. Kilo verme modunda
mevcut ağırlık / boy² (kg/m²) 18,5 veya altındaysa ya da girilmiş hedefin
karşılığı 18,5'in altındaysa otomatik hedef üretilmez. [NICE yetişkin
sınıflandırmasındaki](https://www.nice.org.uk/guidance/ng246/resources/overweight-and-obesity-management-pdf-66143959958725#page=36)
referans değerin bu şekilde kullanılması bir ürün seçimidir. Kişinin tıbbi
durumunu veya vücut bileşimini değerlendirmez. Kilo değişimi yönüyle çelişen
hedef kilo otomatik hesaplamayı durdurur. Koruma ve manuel modda uyarı verilir.
Gebelik, emzirme ve özel tıbbi durumlar kapsam dışıdır. Profil bu bilgileri
toplamaz ve durumları kendiliğinden saptayamaz. Sonuçlar tıbbi öneri değildir.

## Makro dağılımları (`macros-1.0`)

[USDA National Agricultural Library, FNIC](https://www.nal.usda.gov/programs/fnic)
genel enerji dönüşümleri için protein ve karbonhidratta 4, yağda 9 kcal/g
verir. Her makronun günlük gramı T × yüzde / 100 / dönüşüm katsayısıdır.
Ters hesaplama 4P + 4K + 9Y ile yapılır. P, K ve Y sırasıyla günlük protein,
karbonhidrat ve yağ gramlarıdır.

| SmartChef profili | Protein | Karbonhidrat | Yağ |
|---|---:|---:|---:|
| balanced | %20 | %50 | %30 |
| high_protein | %30 | %45 | %25 |
| low_fat | %25 | %55 | %20 |
| high_carb | %20 | %60 | %20 |

2400 kcal için balanced dağılımı 120, 300 ve 80 g verir. high_protein aynı
enerjide 180, 270 ve 66,666… g verir. API son değeri 66,67 g gösterir.
Hesaplamalar Decimal ile yapılır. Enerji yeniden hesaplanırken gösterim
yuvarlaması uygulanmaz. Manuel 150, 250 ve 80 g toplam 2320 kcal eder.
Manuel gramların yüzdeleri makrolardan bulunan toplam enerjiye göre hesaplanır.
Enerji farkı bu toplamdan T çıkarılarak bulunur. Üç gram değerinin 0,01 g
hassasiyete yuvarlanması en fazla (4 + 4 + 9) × 0,005 = 0,085 kcal fark
yaratabilir. SmartChef bu yüzden mutlak fark için 0,10 kcal tolerans kullanır.

[Health Canada 2017 rehberi, bölüm 2.1.5](https://www.canada.ca/en/health-canada/services/food-nutrition/food-nutrition-surveillance/health-nutrition-surveys/canadian-community-health-survey-cchs/reference-guide-understanding-using-data-2015.html)
AMDR kavramını açıklar. [Health Canada makro besin tablosunda](https://www.canada.ca/en/health-canada/services/food-nutrition/healthy-eating/dietary-reference-intakes/tables/reference-values-macronutrients.html)
19 yaş ve üzeri için enerji payları proteinde %10–35, karbonhidratta %45–65,
yağda %20–35 olarak verilir. Bu aralıklar uyarı amaçlıdır. Kişisel tıbbi
güvenlik sınırı veya hazır dağılımların onayı olarak yorumlanamaz.
NHS, FNIC ve makro besin tablosunun ilk yayın yılları doğrulanamadığı için
boş bırakıldı. Yeni kaynaklardan yalnızca Slater makalesinde DOI doğrulandı.

SmartChef, high_protein için en az %30 protein ve low_fat için en fazla %20
yağ koşulunu kullanır. Bunlar hazır dağılımlardan türetilen uygulama kurallarıdır.
Zorunlu koşullarla çelişen makrolar ve desteklenmeyen zorunlu ketogenic veya
low_carb seçimleri hata döndürür. Tercih düzeyindeki uyumsuzluklar uyarı üretir.
Makrolar tek başına diğer özel diyetlere uygunluğu doğrulayamaz. Alerjiler,
intoleranslar ve dini kısıtlamalar kalori hesabına çarpan olarak girmez.

## Haftalık dağılım

`weekly-plan-1.0` mevcut enerji, kalori hedefi ve makro servislerini kullanır.
DRI seçildiğinde [DRI 2023](https://doi.org/10.17226/26818) ve
[Health Canada](https://www.canada.ca/en/health-canada/services/food-nutrition/healthy-eating/dietary-reference-intakes/tables/equations-estimate-energy-requirement.html)
yalnızca temel günlük tahminin kaynaklarıdır. Profil aktivitesinin DRI
kategorisine eşlenmesi, öğün ağırlıkları ve haftalık dağıtım SmartChef
kararlarıdır. Haftalık dağıtımın bilimsel üstünlüğü olduğu varsayılmaz.

### Öğün payları

| Öğün sayısı | Kahvaltı | Sabah ara | Öğle | İkindi | Akşam | Gece ara |
|---|---:|---:|---:|---:|---:|---:|
| 2 | — | — | 50 | — | 50 | — |
| 3 | 30 | — | 35 | — | 35 | — |
| 4 | 25 | — | 35 | 10 | 30 | — |
| 5 | 25 | 10 | 30 | 10 | 25 | — |
| 6 | 20 | 10 | 30 | 10 | 25 | 5 |

Her varsayılan satır normalizasyondan önce %100 eder. Otomatik modda farklı
bir öğün kombinasyonu seçilirse standart satırda bulunmayan öğünlerin ağırlığı
altı öğün satırından alınır. Her ağırlık seçili öğünlerin toplam ağırlığına
bölünerek paylar %100'e tamamlanır. Manuel dağılımda kullanıcının girdiği
yüzdelerin toplamı tam %100 olmalıdır.

Enerji ve makrolar, yuvarlanmamış günlük değerler ve paylarla dağıtılır.
Her öğünün gösterim biriminden küçük kalanı ayrılır. Eksik birimler en büyük
kalandan başlanarak dağıtılır. Eşitlikte önceki öğün önceliklidir. Yüzde ve
gram gösterim birimi 0,01'dir. Kalori için en az iki ondalık basamak kullanılır,
temel hedef daha hassassa bu hassasiyet korunur. Haftalık makrolar gösterilen
günlük gramların toplamıdır. Kişi sayısı bu işlemlerde kullanılmaz.

### Haftalık enerjinin korunması

Günlük temel hedef B, spor günü sayısı N, kullanıcının seçtiği ek enerji D
olsun. Dağıtım kapalıyken her gün B kullanılır. Açıkken 1 ≤ N ≤ 6 ve D > 0
olmalıdır. Spor gününde B + D, dinlenme gününde B − N × D / (7 − N)
uygulanır. Böylece haftalık toplam 7 × B olarak kalır. Dinlenme günlerine
bölünemeyen son birimler ISO gün sırasıyla dağıtılır. Örneğin 2400 kcal
temel hedef, üç spor günü ve 200 kcal farkla spor günleri 2600, diğer günler
2250 ve haftalık toplam 16800 kcal olur.

Aktivite çarpanı yeniden uygulanmaz ve egzersiz enerjisi tahmin edilmez.
Temel hedef değişmez. Günlük makrolar aynı yüzdelerle yeniden hesaplanır.
Sabit gram modu bu dağıtımla birlikte kullanılamaz. Mevcut enerji sınırları,
zorunlu diyet kontrolleri ve AMDR uyarıları geçerlidir.

## Kilo eğilimi

[Hall KD, Sacks G, Chandramohan D, Chow CC, Wang YC, Gortmaker SL, Swinburn BA
(2011), Quantification of the effect of energy imbalance on bodyweight](https://pubmed.ncbi.nlm.nih.gov/21872751/).
*The Lancet* 378(9793), 826–837. [DOI 10.1016/S0140-6736(11)60812-X](https://doi.org/10.1016/S0140-6736%2811%2960812-X).
Kaynak kodu `hall-2011`. Çalışma, enerji harcamasının zamanla uyum sağlaması
nedeniyle kilo değişiminin doğrusal ilerlemeyebileceğini açıklar. Bu kaynak
tahminin sınırlarını açıklar. SmartChef, Hall modelini uygulamaz ve kalori
açığını sabit bir katsayıyla kiloya dönüştürmez.

### SmartChef ilerleme kuralları

Başlangıç kilosu S, güncel kilo K, hedef kilo H olsun. Kilo verme için
100 × (S − K) / (S − H), kilo alma için 100 × (K − S) / (H − S) kullanılır.
Ham ilerleme negatif olabilir veya 100'ü aşabilir. Gösterim 0–100 aralığında
tutulur. Örneğin 85 kg'dan 75 kg'a giderken 81 kg %40, 87 kg ham −%20 ve
74 kg ham %110 verir. 60 kg'dan 70 kg'a giderken 64 kg %40 eder.
Hedef yoksa, yön çelişiyorsa veya payda sıfırsa yüzde üretilmez. Kilo
koruma ve kas geliştirme için bu yüzde kullanılmaz. Ölçülen kilo değişimi
tek başına kas kazanımını göstermez.

### SmartChef tarih tahmini

Yalnızca aktif kilo alma veya verme döneminin son 90 takvim günündeki
ölçümler kullanılır. Aynı yerel günde birden fazla ölçüm varsa sonuncusu
seçilir. En az 7 ölçüm günü ve ilk ölçümle son ölçüm arasında en az 21 gün
gerekir. Ölçümsüz günler için değer eklenmez.

En küçük kareler doğrusu y = a + bx için x, ilk gözlemden itibaren geçen
takvim günü, y ise kg'dır. Haftalık eğim 7b olur. Örneğin 24 gün boyunca
dört günde bir 0,4 kg azalan yedi gözlemde eğim −0,7 kg/haftadır.
Hedefle kesişim (H − a) / b gün olarak bulunur ve bir sonraki tam güne
yuvarlanır. Haftalık mutlak eğim 0,01 kg'ın altındaysa, eğilim ters yöndeyse,
hedefe ulaşılmışsa, kesişim bugün veya daha önceyse ya da 730 günden fazla
ilerideyse tarih verilmez.

Günlük eğim N/D biçiminde tutulur. n ölçüm için kesişim günü
((nH − Σy)D + Σx N) / (nN) olarak hesaplanır. Böylece günlük eğimin
ara yuvarlaması tam güne denk gelen kesişimi ertesi güne taşımaz.

Doğrusal yöntem, eşikler, gün seçimi ve gösterim kuralları SmartChef ürün
kararlarıdır. Geçmiş eğilimin süreceği garanti edilemez. Gösterilen tarih
tıbbi bir öngörü veya kişisel kilo değişimi önerisi değildir.

## Su ve ek besinler

[EFSA Panel on Dietetic Products, Nutrition, and Allergies (2010), Scientific
Opinion on Dietary Reference Values for water](https://doi.org/10.2903/j.efsa.2010.1459),
*EFSA Journal* 8(3), 1459, `efsa-water-2010`. Toplam su, içme suyunun yanı sıra
diğer içeceklerden ve yiyeceklerden gelen suyu içerir. Referansın sıcaklık
ve fiziksel aktivite koşulları vardır. SmartChef yalnızca girilen içme suyu
miktarlarını toplar ve EFSA değerinden kişisel hedef üretmez.

Kullanıcının günlük hedefi H ve kayıtlı su toplamı T ise ham yüzde 100 × T / H,
kalan miktar max(0, H − T), aşım max(0, T − H) şeklinde hesaplanır. Gösterilen
yüzde en fazla 100 olur. Örneğin 2500 ml hedef ve 1330 ml kayıt %53,2 ve
1170 ml kalan miktar verir. 2000 ml hedef ve 2250 ml kayıtta ham oran %112,5,
gösterim %100 ve aşım 250 ml olur. Bunlar uygulama örnekleridir.

### Yetişkin besin referansları

[WHO, Healthy diet (26 Ocak 2026)](https://www.who.int/news-room/fact-sheets/detail/healthy-diet)
lif, sodyum, doymuş yağ ve serbest şeker referanslarını destekler.
[FDA, Added Sugars on the Nutrition Facts Label](https://www.fda.gov/food/nutrition-facts-label/added-sugars-nutrition-facts-label)
ilave ve toplam şeker ayrımını ve ilave şeker için enerji payını açıklar.
FDA sayfasının ilk yayın yılı doğrulanamadığından boş bırakıldı.

`additional-nutrients-1.0` sürümünde E, seçilen günün spor veya dinlenme
dağılımından sonraki planlanan kişisel enerjisidir (kcal/gün). Yüzdeye dayalı
sınırlar için planlanan enerjinin kullanılması SmartChef varsayımıdır.
Gram dönüşümleri [USDA FNIC](https://www.nal.usda.gov/programs/fnic)
katsayılarını kullanır. Kişi sayısı bu sonuçları değiştirmez.

| Günlük değer | Karşılaştırma | Referans | Kaynak kodu |
|---|---|---|---|
| Gıdalardaki doğal lif | minimum | ≥ 25 g | who-healthy-diet |
| Sodyum | strict_maximum | < 2000 mg | who-healthy-diet |
| Doymuş yağ | maximum | ≤ E × 0,10 / 9 g | who-healthy-diet |
| Serbest şeker | strict_maximum | < E × 0,10 / 4 g | who-healthy-diet |
| İlave şeker | strict_maximum | < E × 0,10 / 4 g | fda-added-sugars |
| Toplam şeker | informational | Sınır atanmaz | fda-added-sugars |

2400 kcal için doymuş yağ sınırı 26,666… g, serbest ve ilave şekerin her
birinin sınırı 60 g olur. 1800 kcal için karşılıkları 20 g ve 45 g'dır.
Karşılaştırma gösterimden önce Decimal ile yapılır. Doymuş yağda eşitlik
kabul edilirken katı üst sınırlarda eşitlik sınırın altında sayılmaz.
Üst sınıra kalan fark, tüketilmesi gereken miktar olarak yorumlanmamalıdır.

Sodyum miktarı tuz miktarından farklıdır. Serbest şeker tanımı bal ve meyve
sularında doğal olarak bulunan şekerleri de kapsar. Toplam şeker doğal ve
ilave şekerleri içerir. Üç kavram örtüşebildiği için değerler toplanmaz,
eşitlenmez ve biri diğerinden türetilmez. Eksik bilgi bilinmeyen olarak kalır.

## Malzeme bileşimi

USDA Agricultural Research Service, [FoodData Central](https://fdc.nal.usda.gov/),
SR Legacy (Nisan 2018), kaynak kodu `usda-fdc`, CC0 1.0. Malzeme değerleri
100 g içindir. Girilen miktar için aynı hazırlama durumundaki değer gramla
çarpılıp 100'e bölünür. [Birimler, eşleştirmeler ve sınırlar](food-data-sources.md)
ayrı belgelenmiştir. Katalog tek başına kullanıcının ne tükettiğini göstermez.

## Alerjenler

### Ürün kimliği ve belirsizlik

USDA SR Legacy'deki [Sriracha 171186](https://fdc.nal.usda.gov/food-details/171186/nutrients)
Pepper Tofu ve Spicy Broccoli Rice tariflerinde kullanılır. Üretici reçetesi yoktur.
Genel bileşik ürün sınıfı, belirli bir alerjenin varlığı veya olası bulaşma için kanıt sağlamaz.
[Kuru zenginleştirilmiş makarna 169736](https://fdc.nal.usda.gov/food-details/169736/nutrients)
Tomato Basil Pasta'da kullanılır. [21 CFR 139.110(a)(1)](https://www.law.cornell.edu/cfr/text/21/139.110)
yumurta akına izin verir. Ürünün kesin formülü bilinmediğinden vegan sonucu belirsizdir.
Bu taramadaki may_contain, ürün sınıfına bağlı olası bileşeni gösterir.
Üretici tarafından doğrulanmış iz miktar bildirimi değildir.
601 FDC kaydı ürün kimliğine, kalan 19 kayıt yerel demo adına dayanır.
Kaynak ve kural eşleşmesi tek başına etiket veya laboratuvar doğrulaması sağlamaz.

- [Tarım ve Orman Bakanlığı etiketleme kılavuzu](https://ordu.tarimorman.gov.tr/Belgeler/G%C4%B1da%20ve%20Yem/GIDA%20ET%C4%B0KETLEME%20VE%20T%C3%9CKET%C4%B0C%C4%B0LER%C4%B0%20B%C4%B0LG%C4%B0LEND%C4%B0RME%20Y%C3%96NETMEL%C4%B0%C4%9E%C4%B0%20HAKKINDA%20KILAVUZ.pdf) ve [AB 1169/2011 Ek II ve XIV](https://eur-lex.europa.eu/eli/reg/2011/1169/oj/eng) 14 grubu, istisnaları ve enerji katsayılarını açıklar. Sülfit eşiği ürün analizi gerektirir. Kaynak belgesi incelemesi ürün doğrulaması değildir.
- [AB 828/2014](https://eur-lex.europa.eu/eli/reg_impl/2014/828/oj) uyarınca glutensiz beyanı için nihai üründe en çok 20 mg/kg ve yulafta ayrıca üretim kontrolleri gerekir. Buğday seçimi bağımsızdır. [Süt proteini ve laktoz](https://www.cuh.nhs.uk/patient-information/milk-allergy/) ayrı değerlendirilir.
- [AB 1924/2006 eki](https://eur-lex.europa.eu/eli/reg/2006/1924/oj) temelinde protein enerjisi toplam enerjinin en az %20'si (4 kcal/g), katı gıda için yağ en çok 3 g/100 g. Yağ ölçütü pişirme öncesi katı karışım ön taramasıdır. İçecekler, pişmiş ürün veya etiket beyanı için kullanmayın. Eksik değerler belirsiz kalır.
- [Beslenme örüntüleri](https://www.mayoclinic.org/healthy-lifestyle/nutrition-and-healthy-eating/in-depth/vegetarian-diet/art-20046446) için tek tarif günlük programı doğrulamaz. Keto, düşük karbonhidrat, Akdeniz ve paleo seçimlerinde tek tariften kesin karar çıkmaz. Kişisel günlük ve öğün hedefleri ayrı karşılaştırılır.
- [Yoğurt](https://www.law.cornell.edu/cfr/text/21/131.200) ve [makarna](https://www.law.cornell.edu/cfr/text/21/139.110) standartları ürün kimliğine yardımcı olur. [HAK](https://www.hak.gov.tr/akredite-kuruluslar) ve [OU](https://oukosher.org/blog/news/kosher-sensitive-ingredients-in-the-dairy-industry/) kaynakları belge kapsamı ve katkıların kökeniyle sınırlıdır. Etiketi ve çapraz bulaşmayı ayrıca kontrol edin.

## Etiket tarihleri

Mobil istemci API'deki `reference_slugs` dizisini alır. Her kod
`GET /api/v1/nutrition/references/{slug}/` yoluyla okunabilir. Kaynaklar
`inventory.0004_expiration_references` veri migration'ında kayıtlıdır.
Tam liste için `GET /api/v1/nutrition/references/` kullanılır.

- `tgk-date-marking` — [Türk Gıda Kodeksi Gıda Etiketleme ve Tüketicileri Bilgilendirme Yönetmeliği](https://isparta.tarimorman.gov.tr/Belgeler/Haber/2019/G%C4%B1da%20Etiketleme%20Y%C3%B6netmeli%C4%9Fi%20Bilgilendirme%20Toplant%C4%B1s%C4%B1%20D%C3%BCzenlendi/T%C3%BCrk%20G%C4%B1da%20Kodeksi%20G%C4%B1da%20Etiketleme%20ve%20T%C3%BCketicileri%20Bilgilendirme%20Y%C3%B6netmeli%C4%9Fi.pdf).
  Madde 27, mikrobiyolojik açıdan kolay bozulabilen gıdalarda son tüketim
  tarihini ayırır ve bu tarih aşıldığında ürünü güvenilir olmayan gıda kabul
  eder. Madde 28 muhafaza ve kullanım koşullarını, Ek-7 tarih gösterimini açıklar.
- `ministry-stt-tett` — [Tarım ve Orman Bakanlığı, Kırklareli İl Müdürlüğü: STT ve TETT farkı](https://kirklareli.tarimorman.gov.tr/Haber/2079/Gida-Etiketlerinin-Onemi-Israfa-Karsi-Stt-Ve-Tett-Kavramlarinin-Farki).
  Son tüketim tarihi (STT, use by) geçmiş ürünü tüketmeyin. Tavsiye edilen
  tüketim tarihi (TETT, best before), belirtilen koşullarda kalite özelliklerinin
  korunmasıyla ilgilidir. Geçmiş TETT için uygulama kullanıcı kontrolü ister.
  Ürünün durumu, saklama talimatı ve ambalaj bütünlüğü ayrıca değerlendirilmelidir.
- `eu-date-marking` — [Regulation (EU) No 1169/2011, Articles 24–25 and Annex X](https://eur-lex.europa.eu/eli/reg/2011/1169/2025-04-01/eng/pdf#page=18).
  Use by and best before have different meanings. Check storage conditions
  and the manufacturer's instructions after opening. An unexpired date by
  itself cannot guarantee safety.

Her iki geçmiş tarih de otomatik öneri adaylarından çıkarılır. Tarih türü
bilinmiyorsa temkinli davranılır. Kayıt kaynağı manuel tahmin ise kullanıcının
girdiği tarih gösterilir. Satın alma, açma, malzeme kategorisi, besin kaydı
ve saklama konumu kullanılarak tarih hesaplanmaz. Ay veya yıl düzeyindeki
etikete varsayımsal gün eklenmez. Geçerli bir tam tarih yoksa gün farkı null kalır.

Yedi günlük liste penceresi ve 7, 3, 1, 0 gün bildirim ayarları uygulama
varsayılanlarıdır. Ürüne özgü saklama süresi ya da mevzuat eşiği olarak
kullanılmaz. Etiketteki tarih kullanıcı tarafından girilir. Üretici etiketi
kaynağı seçildiğinde uygulama etiketi bağımsız olarak doğrulamış olmaz.
