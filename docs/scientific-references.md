# SmartChef enerji tahminleri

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
