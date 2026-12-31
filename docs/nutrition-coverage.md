# Tarif besin kapsamı

30 Aralık 2026 tarihli yerel katalogda 620 malzeme, 601 SR Legacy
besin kaydı ve 20 sistem tarifi var. JWT ile 8000 portundaki
`GET /api/v1/recipes/{id}/nutrition/` yanıtları 1, 2, 3, 4, 6 ve 20
kişilik isteklerde karşılaştırıldı. Zorunlu satırlar kullanıldı.
120 istekte kişi başı ve karışımın 100 g değerleri sabit kaldı.
Tüm bilinen toplamlar kişi başı değer × kişi sayısıyla 1e-45
mutlak tolerans içinde eşleşti.

| Alan | complete | partial | unavailable |
|---|---:|---:|---:|
| `energy_kcal` | 20 | 0 | 0 |
| `protein_g` | 20 | 0 | 0 |
| `carbohydrate_g` | 20 | 0 | 0 |
| `fat_g` | 20 | 0 | 0 |
| `dietary_fiber_g` | 20 | 0 | 0 |
| `total_sugars_g` | 12 | 8 | 0 |
| `added_sugars_g` | 0 | 0 | 20 |
| `saturated_fat_g` | 18 | 2 | 0 |
| `sodium_mg` | 20 | 0 | 0 |
| `potassium_mg` | 20 | 0 | 0 |
| `calcium_mg` | 20 | 0 | 0 |
| `iron_mg` | 20 | 0 | 0 |
| `magnesium_mg` | 20 | 0 | 0 |
| `phosphorus_mg` | 20 | 0 | 0 |
| `zinc_mg` | 20 | 0 | 0 |
| `vitamin_a_ug` | 17 | 3 | 0 |
| `vitamin_c_mg` | 20 | 0 | 0 |
| `vitamin_d_ug` | 17 | 3 | 0 |
| `vitamin_e_mg` | 13 | 7 | 0 |
| `vitamin_b6_mg` | 19 | 1 | 0 |
| `vitamin_b12_ug` | 18 | 2 | 0 |
| `folate_ug` | 20 | 0 | 0 |
| `cholesterol_mg` | 18 | 2 | 0 |
| `water_g` | 20 | 0 | 0 |

Kapsam, seçili tüm malzemelerin o besin için değer içerip içermediğini
gösterir. Sayılar tarif adedidir. Ölçülmüş sıfır kapsama dahildir.
Kısmi alanda tam toplam ve yüzdeler null kalır. Hiç veri yoksa bilinen
ara toplam da null olur. Nokta ile ayrılan ondalık metinler kullanılır.

## Tarif bazında eksikler

Bütün tariflerde enerji, protein, karbonhidrat, yağ, lif ve sodyum tamdır.
SR Legacy'nin bu seçiminde 601 besin kaydında da 1235 (Sugars, added)
değeri yoktur. 2000 (Sugars, total) ayrı bir ölçümdür. İlave şeker
için sıfır veya toplam şeker kullanmak kaynakta olmayan bir değer üretir.
Bu nedenle aşağıdaki her satıra ayrıca `added_sugars_g` eksikliği eklenir.

| Sistem tarifi | İlave şeker dışında tam hesaplanamayan alanlar |
|---|---|
| Arugula Feta Toast | Yok |
| Banana Chia Cups | total_sugars_g, vitamin_a_ug, vitamin_d_ug, vitamin_b6_mg |
| Banana Oats | Yok |
| Broccoli with Garlic Yogurt | Yok |
| Cheddar Potato Wedges | total_sugars_g, vitamin_e_mg |
| Chicken and Potatoes | total_sugars_g, vitamin_e_mg |
| Chicken Rice Bowl | Yok |
| Dill Chickpea Salad | total_sugars_g, vitamin_e_mg |
| Lemon Chickpea Spread | Yok |
| Lemon Quinoa and Chickpeas | total_sugars_g, vitamin_e_mg |
| Lentil Pilaf | Yok |
| Menemen | Yok |
| Pepper Tofu | total_sugars_g, saturated_fat_g, vitamin_a_ug, vitamin_d_ug, vitamin_e_mg, vitamin_b12_ug, cholesterol_mg |
| Red Lentil Soup | total_sugars_g, vitamin_e_mg |
| Spicy Broccoli Rice | saturated_fat_g, vitamin_d_ug, vitamin_b12_ug, cholesterol_mg |
| Spinach and Feta Eggs | Yok |
| Spinach Tofu Scramble | total_sugars_g, vitamin_a_ug, vitamin_e_mg |
| Tomato Basil Pasta | Yok |
| Tomato Lentil Stew | Yok |
| Yogurt Bowl | Yok |

## Kuru yulaf

Muzlu Yulaf 1. satırda 100 g, Elmalı Yoğurt Kasesi 3. satırda 50 g
kuru ezme kullanır. Kayıtlar besin tablosu bulunmayan demo `oats`
malzemesini kullanıyordu. Eski 600 kayıtta yulaf yağı, kepekli ürünler
ve ekmek vardı. Uygun kuru ezme seçime girmemişti. İlk tarifte sütle
pişirme ve ikincide tavada kavurma tartımdan sonra yapılır.

[USDA FoodData Central FDC 173904](https://fdc.nal.usda.gov/food-details/173904/nutrients)
SR Legacy 2018-04 arşivinde NDB 8120, kuru, zenginleştirilmemiş normal veya
hızlı pişen yulaf ezmesidir. 100 g için 379 kcal, 13,15 g protein,
67,7 g karbonhidrat, 6,52 g yağ, 10,1 g lif, 6 mg sodyum, 1,11 g doymuş yağ
ve 0,99 g toplam şeker vardır. 24 alandan 23'ü ölçülüdür.
Pişirme öncesi tartım esas alınır. Kullanıcıların demo yulaf tercihi
veya tarif satırı ayrı kalır. [Hesap yöntemi](scientific-references.md).
